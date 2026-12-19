from typing import Optional, Tuple
from sqlalchemy.orm import Session
from models import Host, VM

def host_usage(db: Session, host: Host) -> Tuple[int, int]:
    active_vms = [vm for vm in host.vms if vm.status == "Running"]
    used_vcpu = sum(vm.vcpu for vm in active_vms)
    used_ram = sum(vm.ram_gb for vm in active_vms)
    return used_vcpu, used_ram

def can_fit(db: Session, host: Host, vcpu: int, ram_gb: int) -> Tuple[bool, Optional[str]]:
    used_vcpu, used_ram = host_usage(db, host)
    free_vcpu = host.virtual_vcpu_capacity - used_vcpu
    free_ram = host.ram_gb - used_ram
    if free_ram < ram_gb:
        return False, f"no host has {ram_gb} GB free RAM"
    if free_vcpu < vcpu:
        return False, f"no host has {vcpu} free vCPU"
    return True, None

def select_host(
    db: Session,
    policy: str,
    vcpu: int,
    ram_gb: int,
    exclude_host_id: Optional[int] = None,
) -> Tuple[Optional[Host], str]:
    hosts = db.query(Host).order_by(Host.id.asc()).all()
    candidates = []
    reasons = []

    for h in hosts:
        if exclude_host_id is not None and h.id == exclude_host_id:
            continue
        ok, reason = can_fit(db, h, vcpu, ram_gb)
        if ok:
            candidates.append(h)
        else:
            reasons.append(reason)

    if not candidates:
        if any("RAM" in (r or "") for r in reasons):
            return None, f"no host has {ram_gb} GB free RAM"
        return None, f"no host has {vcpu} free vCPU"

    if policy == "First-Fit":
        # Prefer already powered-on hosts first
        powered = [h for h in candidates if h.powered_on]
        return (powered[0] if powered else candidates[0]), "OK"

    # Best-Fit: minimize leftover RAM (tie-break by leftover vCPU, then powered_on)
    def score(h: Host):
        used_vcpu, used_ram = host_usage(db, h)
        leftover_ram = (h.ram_gb - used_ram) - ram_gb
        leftover_vcpu = (h.virtual_vcpu_capacity - used_vcpu) - vcpu
        off_penalty = 0 if h.powered_on else 10000
        return (off_penalty + leftover_ram, leftover_vcpu, h.id)

    candidates.sort(key=score)
    return candidates[0], "OK"
