from datetime import datetime, timezone
from typing import Dict, List
from sqlalchemy.orm import Session
from config import SYSTEM_PARAMS
from models import EventLog, VM

def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def compute_billing(db: Session, owner_filter: str | None = None) -> Dict:
    now = datetime.now(timezone.utc)
    query = db.query(EventLog).order_by(EventLog.timestamp.asc(), EventLog.id.asc())
    if owner_filter:
        query = query.filter(EventLog.owner_username == owner_filter)
    events = query.all()

    vms_query = db.query(VM)
    if owner_filter:
        vms_query = vms_query.filter(VM.owner_username == owner_filter)
    vm_status_map = {vm.id: vm.status for vm in vms_query.all()}

    # Track active running intervals per vm_id
    open_intervals: Dict[int, dict] = {}
    vm_totals: Dict[int, dict] = {}
    tenant_totals: Dict[str, dict] = {}

    def ensure_tenant(tenant: str):
        if tenant not in tenant_totals:
            tenant_totals[tenant] = {
                "tenant": tenant,
                "vcpu_hours": 0.0,
                "ram_gb_hours": 0.0,
                "vcpu_cost_inr": 0.0,
                "ram_cost_inr": 0.0,
                "total_inr": 0.0,
                "vm_count": 0,
            }

    def add_interval(vm_id: int, vm_name: str, tenant: str, vcpu: int, ram_gb: int, start: datetime, end: datetime):
        hours = max(0.0, (_as_utc(end) - _as_utc(start)).total_seconds() / 3600.0)
        vcpu_hr = vcpu * hours
        ram_hr = ram_gb * hours
        vcpu_cost = vcpu_hr * SYSTEM_PARAMS["BILLING_RATE_VCPU_HR"]
        ram_cost = ram_hr * SYSTEM_PARAMS["BILLING_RATE_RAM_GB_HR"]
        total = vcpu_cost + ram_cost

        if vm_id not in vm_totals:
            vm_totals[vm_id] = {
                "vm_id": vm_id,
                "vm_name": vm_name,
                "tenant": tenant,
                "status": vm_status_map.get(vm_id, "Terminated"),
                "vcpu_hours": 0.0,
                "ram_gb_hours": 0.0,
                "total_inr": 0.0,
            }
        vm_totals[vm_id]["vcpu_hours"] += vcpu_hr
        vm_totals[vm_id]["ram_gb_hours"] += ram_hr
        vm_totals[vm_id]["total_inr"] += total

        ensure_tenant(tenant)
        tenant_totals[tenant]["vcpu_hours"] += vcpu_hr
        tenant_totals[tenant]["ram_gb_hours"] += ram_hr
        tenant_totals[tenant]["vcpu_cost_inr"] += vcpu_cost
        tenant_totals[tenant]["ram_cost_inr"] += ram_cost
        tenant_totals[tenant]["total_inr"] += total

    for ev in events:
        if ev.vm_id is None:
            continue
        ts = _as_utc(ev.timestamp)
        if ev.event_type in ("START", "CREATE", "AUTOSCALE"):
            if ev.vm_id not in open_intervals:
                open_intervals[ev.vm_id] = {
                    "start": ts,
                    "vm_name": ev.vm_name,
                    "tenant": ev.owner_username,
                    "vcpu": ev.vcpu_snapshot,
                    "ram_gb": ev.ram_gb_snapshot,
                }
        elif ev.event_type in ("STOP", "TERMINATE"):
            if ev.vm_id in open_intervals:
                iv = open_intervals.pop(ev.vm_id)
                add_interval(ev.vm_id, iv["vm_name"], iv["tenant"], iv["vcpu"], iv["ram_gb"], iv["start"], ts)

    # Close currently running intervals up to now
    for vm_id, iv in open_intervals.items():
        if vm_status_map.get(vm_id) == "Running":
            add_interval(vm_id, iv["vm_name"], iv["tenant"], iv["vcpu"], iv["ram_gb"], iv["start"], now)

    for vm in vm_totals.values():
        ensure_tenant(vm["tenant"])
        tenant_totals[vm["tenant"]]["vm_count"] += 1
        vm["vcpu_hours"] = round(vm["vcpu_hours"], 4)
        vm["ram_gb_hours"] = round(vm["ram_gb_hours"], 4)
        vm["total_inr"] = round(vm["total_inr"], 4)

    tenants_list: List[dict] = []
    for t in tenant_totals.values():
        t["vcpu_hours"] = round(t["vcpu_hours"], 4)
        t["ram_gb_hours"] = round(t["ram_gb_hours"], 4)
        t["vcpu_cost_inr"] = round(t["vcpu_cost_inr"], 4)
        t["ram_cost_inr"] = round(t["ram_cost_inr"], 4)
        t["total_inr"] = round(t["total_inr"], 4)
        tenants_list.append(t)

    return {
        "rates": {
            "vcpu_per_hour_inr": SYSTEM_PARAMS["BILLING_RATE_VCPU_HR"],
            "ram_gb_per_hour_inr": SYSTEM_PARAMS["BILLING_RATE_RAM_GB_HR"],
        },
        "tenants": tenants_list,
        "vms": list(vm_totals.values()),
        "grand_total_inr": round(sum(t["total_inr"] for t in tenants_list), 4),
    }
