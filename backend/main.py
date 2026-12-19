from datetime import datetime, timezone, timedelta
import random
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from config import SYSTEM_PARAMS, OS_CATALOGUE, ROLL_NO, PROBLEM_ID, GIT_COMMIT, DATABASE_URL
from models import Base, User, Host, VM, EventLog, SystemSetting, AutoScalingGroup, TelemetrySnapshot
from auth import hash_password, verify_password, create_token, get_current_user
from scheduler import host_usage, can_fit, select_host
from billing import compute_billing
from ai_advisor import parse_vm_request

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

app = FastAPI(title="NimbusLab IaaS Console API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_policy(db: Session) -> str:
    row = db.query(SystemSetting).filter(SystemSetting.key == "placement_policy").first()
    return row.value if row else SYSTEM_PARAMS["DEFAULT_POLICY"]

def record_telemetry(db: Session):
    hosts = db.query(Host).order_by(Host.id.asc()).all()
    now = datetime.now(timezone.utc)
    for h in hosts:
        used_vcpu, used_ram = host_usage(db, h)
        cpu_pct = 0.0 if not h.powered_on else round(min(100.0, (used_vcpu / max(1, h.virtual_vcpu_capacity)) * 100.0 + random.uniform(2, 8)), 1)
        ram_pct = 0.0 if not h.powered_on else round(min(100.0, (used_ram / max(1, h.ram_gb)) * 100.0), 1)
        db.add(TelemetrySnapshot(host_id=h.id, host_name=h.name, cpu_pct=cpu_pct, ram_pct=ram_pct, recorded_at=now))

@app.on_event("startup")
def startup_seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # Seed default users
        seed_users = [
            ("admin", "admin123", "admin", "ABES Cloud Admin"),
            ("cse1", "lab123", "tenant", "CSE-1 Lab Group"),
            ("cse2", "lab123", "tenant", "CSE-2 Project Group"),
        ]
        for uname, pwd, role, tname in seed_users:
            if not db.query(User).filter(User.username == uname).first():
                db.add(User(username=uname, password_hash=hash_password(pwd), role=role, tenant_name=tname))

        # Seed hosts from config
        existing_hosts = db.query(Host).count()
        if existing_hosts == 0:
            for i in range(1, SYSTEM_PARAMS["PHYSICAL_HOSTS"] + 1):
                db.add(Host(
                    name=f"host-node-0{i}",
                    physical_cores=SYSTEM_PARAMS["HOST_CORES"],
                    ram_gb=SYSTEM_PARAMS["HOST_RAM_GB"],
                    cpu_overcommit=SYSTEM_PARAMS["CPU_OVERCOMMIT"],
                    powered_on=True,
                ))

        # Seed placement policy
        if not db.query(SystemSetting).filter(SystemSetting.key == "placement_policy").first():
            db.add(SystemSetting(key="placement_policy", value=SYSTEM_PARAMS["DEFAULT_POLICY"]))

        # Seed initial telemetry history for heatmap if empty
        if db.query(TelemetrySnapshot).count() == 0:
            hosts = db.query(Host).order_by(Host.id.asc()).all()
            base_time = datetime.now(timezone.utc) - timedelta(hours=6)
            for step in range(12):
                ts = base_time + timedelta(minutes=30 * step)
                for h in hosts:
                    cpu_pct = round(random.uniform(15, 72), 1)
                    ram_pct = round(random.uniform(20, 68), 1)
                    db.add(TelemetrySnapshot(host_id=h.id, host_name=h.name, cpu_pct=cpu_pct, ram_pct=ram_pct, recorded_at=ts))

        db.commit()
    finally:
        db.close()

# --- Schemas ---
class LoginRequest(BaseModel):
    username: str
    password: str

class PolicyRequest(BaseModel):
    policy: str

class CreateVMRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    tenant: Optional[str] = None
    vcpu: int = Field(ge=1, le=24)
    ram_gb: int = Field(ge=1, le=32)
    os_image: str

class MigrateRequest(BaseModel):
    target_host_id: int

class ASGRequest(BaseModel):
    name: str
    os_image: str
    vcpu: int = Field(ge=1, le=16)
    ram_gb: int = Field(ge=1, le=16)
    cpu_threshold_pct: float = Field(ge=10, le=99, default=75.0)
    max_instances: int = Field(ge=1, le=8, default=4)

class AIRequest(BaseModel):
    prompt: str

# --- Health & Config ---
@app.get("/health")
def health():
    return {"roll_no": ROLL_NO, "problem": PROBLEM_ID, "commit": GIT_COMMIT}

@app.get("/config")
def get_config(db: Session = Depends(get_db)):
    return {
        "system_params": SYSTEM_PARAMS,
        "active_policy": get_policy(db),
        "os_catalogue": OS_CATALOGUE,
    }

# --- Auth ---
@app.post("/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_token({"sub": user.username, "role": user.role, "tenant_name": user.tenant_name})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"username": user.username, "role": user.role, "tenant_name": user.tenant_name},
    }

# --- Hosts ---
@app.get("/hosts")
def list_hosts(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    hosts = db.query(Host).order_by(Host.id.asc()).all()
    out = []
    for h in hosts:
        used_vcpu, used_ram = host_usage(db, h)
        running_vms = [vm for vm in h.vms if vm.status == "Running"]
        out.append({
            "id": h.id,
            "name": h.name,
            "powered_on": h.powered_on,
            "physical_cores": h.physical_cores,
            "cpu_overcommit": h.cpu_overcommit,
            "virtual_vcpu_capacity": h.virtual_vcpu_capacity,
            "used_vcpu": used_vcpu,
            "free_vcpu": h.virtual_vcpu_capacity - used_vcpu,
            "ram_gb": h.ram_gb,
            "used_ram_gb": used_ram,
            "free_ram_gb": h.ram_gb - used_ram,
            "running_vm_count": len(running_vms),
        })
    return {"policy": get_policy(db), "hosts": out}

@app.put("/settings/policy")
def set_policy(req: PolicyRequest, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    if req.policy not in ("Best-Fit", "First-Fit"):
        raise HTTPException(status_code=400, detail="Policy must be Best-Fit or First-Fit")
    row = db.query(SystemSetting).filter(SystemSetting.key == "placement_policy").first()
    row.value = req.policy
    db.commit()
    return {"policy": req.policy}

# --- VMs ---
@app.get("/vms")
def list_vms(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    q = db.query(VM)
    if user.get("role") != "admin":
        q = q.filter(VM.owner_username == user["sub"])
    vms = q.order_by(VM.id.desc()).all()
    return [
        {
            "id": vm.id,
            "name": vm.name,
            "owner_username": vm.owner_username,
            "host_id": vm.host_id,
            "host_name": vm.host.name if vm.host else None,
            "vcpu": vm.vcpu,
            "ram_gb": vm.ram_gb,
            "os_image": vm.os_image,
            "status": vm.status,
            "asg_group": vm.asg_group,
            "cpu_util_pct": vm.cpu_util_pct,
            "created_at": vm.created_at.isoformat(),
        }
        for vm in vms
    ]

@app.post("/vms", status_code=201)
def create_vm(req: CreateVMRequest, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    valid_os = {item["name"] for item in OS_CATALOGUE}
    if req.os_image not in valid_os:
        raise HTTPException(status_code=400, detail="OS image not in catalogue")

    owner = req.tenant if (user.get("role") == "admin" and req.tenant) else user["sub"]
    policy = get_policy(db)
    host, reason = select_host(db, policy, req.vcpu, req.ram_gb)
    if not host:
        raise HTTPException(status_code=409, detail=reason)

    host.powered_on = True
    vm = VM(
        name=req.name,
        owner_username=owner,
        host_id=host.id,
        vcpu=req.vcpu,
        ram_gb=req.ram_gb,
        os_image=req.os_image,
        status="Running",
        cpu_util_pct=round(random.uniform(25, 65), 1),
    )
    db.add(vm)
    db.flush()

    now = datetime.now(timezone.utc)
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=owner, host_id=host.id,
        event_type="CREATE", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail=f"Placed on {host.name} using {policy}", timestamp=now
    ))
    record_telemetry(db)
    db.commit()
    db.refresh(vm)
    return {"id": vm.id, "name": vm.name, "host": host.name, "policy": policy, "status": vm.status}

@app.post("/vms/{vm_id}/stop")
def stop_vm(vm_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    vm = db.query(VM).filter(VM.id == vm_id).first()
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    if user.get("role") != "admin" and vm.owner_username != user["sub"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    if vm.status != "Running":
        raise HTTPException(status_code=400, detail=f"VM is already {vm.status}")

    vm.status = "Stopped"
    now = datetime.now(timezone.utc)
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=vm.host_id,
        event_type="STOP", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail=f"Stopped on {vm.host.name if vm.host else 'host'}; resources freed", timestamp=now
    ))
    record_telemetry(db)
    db.commit()
    return {"id": vm.id, "status": vm.status}

@app.post("/vms/{vm_id}/start")
def start_vm(vm_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    vm = db.query(VM).filter(VM.id == vm_id).first()
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    if user.get("role") != "admin" and vm.owner_username != user["sub"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    if vm.status == "Terminated":
        raise HTTPException(status_code=400, detail="Terminated VMs cannot be restarted")
    if vm.status == "Running":
        return {"id": vm.id, "status": vm.status}

    now = datetime.now(timezone.utc)
    current_host = vm.host
    if current_host:
        current_host.powered_on = True
        ok, _ = can_fit(db, current_host, vm.vcpu, vm.ram_gb)
        if ok:
            vm.status = "Running"
            db.add(EventLog(
                vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=current_host.id,
                event_type="START", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
                detail=f"Restarted on {current_host.name}", timestamp=now
            ))
            record_telemetry(db)
            db.commit()
            return {"id": vm.id, "status": vm.status, "host": current_host.name}

    # Try auto-migration to another host
    policy = get_policy(db)
    target, reason = select_host(db, policy, vm.vcpu, vm.ram_gb, exclude_host_id=vm.host_id)
    if not target:
        raise HTTPException(status_code=409, detail=f"Restart rejected: {reason}")

    old_host_name = current_host.name if current_host else "none"
    target.powered_on = True
    vm.host_id = target.id
    vm.status = "Running"
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=target.id,
        event_type="MIGRATE_IN", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail=f"Auto-migrated on restart from {old_host_name} to {target.name}", timestamp=now
    ))
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=target.id,
        event_type="START", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail=f"Started on {target.name}", timestamp=now
    ))
    record_telemetry(db)
    db.commit()
    return {"id": vm.id, "status": vm.status, "migrated_to": target.name}

@app.post("/vms/{vm_id}/terminate")
def terminate_vm(vm_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    vm = db.query(VM).filter(VM.id == vm_id).first()
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    if user.get("role") != "admin" and vm.owner_username != user["sub"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    if vm.status == "Terminated":
        return {"id": vm.id, "status": vm.status}

    vm.status = "Terminated"
    now = datetime.now(timezone.utc)
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=vm.host_id,
        event_type="TERMINATE", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail="VM terminated and resources released", timestamp=now
    ))
    record_telemetry(db)
    db.commit()
    return {"id": vm.id, "status": vm.status}

@app.post("/vms/{vm_id}/migrate")
def migrate_vm(vm_id: int, req: MigrateRequest, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    vm = db.query(VM).filter(VM.id == vm_id).first()
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    if vm.status != "Running":
        raise HTTPException(status_code=400, detail="Only Running VMs can be live-migrated")
    if vm.host_id == req.target_host_id:
        raise HTTPException(status_code=400, detail="VM is already on target host")

    target = db.query(Host).filter(Host.id == req.target_host_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Target host not found")

    ok, reason = can_fit(db, target, vm.vcpu, vm.ram_gb)
    if not ok:
        raise HTTPException(status_code=409, detail=f"Migration failed: {reason}")

    source_name = vm.host.name if vm.host else "unknown"
    source_id = vm.host_id
    target.powered_on = True
    vm.host_id = target.id

    now = datetime.now(timezone.utc)
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=source_id,
        event_type="MIGRATE_OUT", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail=f"Live-migrated {vm.name} from {source_name} to {target.name}", timestamp=now
    ))
    db.add(EventLog(
        vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=target.id,
        event_type="MIGRATE_IN", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
        detail=f"Live-migrated {vm.name} from {source_name} to {target.name}", timestamp=now
    ))
    record_telemetry(db)
    db.commit()
    return {"id": vm.id, "from": source_name, "to": target.name}

# --- Events & Billing ---
@app.get("/events")
def list_events(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    q = db.query(EventLog)
    if user.get("role") != "admin":
        q = q.filter(EventLog.owner_username == user["sub"])
    rows = q.order_by(EventLog.timestamp.desc(), EventLog.id.desc()).limit(150).all()
    return [
        {
            "id": r.id, "vm_id": r.vm_id, "vm_name": r.vm_name,
            "owner_username": r.owner_username, "host_id": r.host_id,
            "event_type": r.event_type, "vcpu_snapshot": r.vcpu_snapshot,
            "ram_gb_snapshot": r.ram_gb_snapshot, "detail": r.detail,
            "timestamp": r.timestamp.isoformat(),
        }
        for r in rows
    ]

@app.get("/billing")
def get_billing(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    owner = None if user.get("role") == "admin" else user["sub"]
    return compute_billing(db, owner_filter=owner)

# --- Bonus Features ---
@app.post("/admin/consolidate")
def consolidate_hosts(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    hosts = db.query(Host).order_by(Host.id.asc()).all()
    running_vms = db.query(VM).filter(VM.status == "Running").order_by(VM.ram_gb.desc(), VM.vcpu.desc()).all()

    before_powered_on = sum(1 for h in hosts if h.powered_on)
    # Reset assignments for running VMs and pack with Best-Fit
    for vm in running_vms:
        vm.host_id = None
    db.flush()

    migrations = 0
    now = datetime.now(timezone.utc)
    for vm in running_vms:
        target, reason = select_host(db, "Best-Fit", vm.vcpu, vm.ram_gb)
        if not target:
            raise HTTPException(status_code=409, detail=f"Consolidation aborted: {reason}")
        target.powered_on = True
        vm.host_id = target.id
        migrations += 1
        db.add(EventLog(
            vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=target.id,
            event_type="MIGRATE_IN", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
            detail=f"Consolidated onto {target.name}", timestamp=now
        ))

    powered_off_hosts = []
    for h in hosts:
        used_vcpu, _ = host_usage(db, h)
        if used_vcpu == 0:
            h.powered_on = False
            powered_off_hosts.append(h.name)

    after_powered_on = sum(1 for h in hosts if h.powered_on)
    saved_hosts = max(0, before_powered_on - after_powered_on)
    estimated_watts_saved = saved_hosts * SYSTEM_PARAMS["HOST_IDLE_POWER_W"]

    record_telemetry(db)
    db.commit()
    return {
        "packed_vms": len(running_vms),
        "migrations_recorded": migrations,
        "powered_off_hosts": powered_off_hosts,
        "estimated_power_saved_watts": estimated_watts_saved,
    }

@app.get("/asg")
def list_asg(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    rows = db.query(AutoScalingGroup).order_by(AutoScalingGroup.id.desc()).all()
    return [
        {
            "id": r.id, "name": r.name, "owner_username": r.owner_username,
            "os_image": r.os_image, "vcpu": r.vcpu, "ram_gb": r.ram_gb,
            "cpu_threshold_pct": r.cpu_threshold_pct, "max_instances": r.max_instances,
            "enabled": r.enabled,
        }
        for r in rows
    ]

@app.post("/asg", status_code=201)
def create_asg(req: ASGRequest, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    grp = AutoScalingGroup(
        name=req.name, owner_username=user["sub"], os_image=req.os_image,
        vcpu=req.vcpu, ram_gb=req.ram_gb, cpu_threshold_pct=req.cpu_threshold_pct,
        max_instances=req.max_instances, enabled=True,
    )
    db.add(grp)
    db.commit()
    db.refresh(grp)
    return {"id": grp.id, "name": grp.name}

@app.post("/asg/{asg_id}/evaluate")
def evaluate_asg(asg_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    grp = db.query(AutoScalingGroup).filter(AutoScalingGroup.id == asg_id).first()
    if not grp:
        raise HTTPException(status_code=404, detail="ASG not found")
    members = db.query(VM).filter(VM.asg_group == grp.name, VM.status == "Running").all()
    avg_cpu = (sum(v.cpu_util_pct for v in members) / len(members)) if members else 90.0

    if avg_cpu >= grp.cpu_threshold_pct and len(members) < grp.max_instances:
        policy = get_policy(db)
        host, reason = select_host(db, policy, grp.vcpu, grp.ram_gb)
        if not host:
            return {"scaled": False, "avg_cpu": avg_cpu, "reason": reason}
        host.powered_on = True
        idx = len(members) + 1
        vm = VM(
            name=f"{grp.name}-node-{idx}", owner_username=grp.owner_username,
            host_id=host.id, vcpu=grp.vcpu, ram_gb=grp.ram_gb,
            os_image=grp.os_image, status="Running", asg_group=grp.name, cpu_util_pct=42.0,
        )
        db.add(vm)
        db.flush()
        db.add(EventLog(
            vm_id=vm.id, vm_name=vm.name, owner_username=vm.owner_username, host_id=host.id,
            event_type="AUTOSCALE", vcpu_snapshot=vm.vcpu, ram_gb_snapshot=vm.ram_gb,
            detail=f"ASG {grp.name} scaled out (avg CPU {avg_cpu:.1f}% >= {grp.cpu_threshold_pct}%)",
        ))
        db.commit()
        return {"scaled": True, "avg_cpu": avg_cpu, "new_vm": vm.name, "host": host.name}
    return {"scaled": False, "avg_cpu": avg_cpu, "reason": "Threshold not exceeded or max instances reached"}

@app.get("/telemetry/heatmap")
def telemetry_heatmap(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    rows = db.query(TelemetrySnapshot).order_by(TelemetrySnapshot.id.desc()).limit(120).all()
    rows.reverse()
    return [
        {
            "host_id": r.host_id, "host_name": r.host_name,
            "cpu_pct": r.cpu_pct, "ram_pct": r.ram_pct,
            "recorded_at": r.recorded_at.isoformat(),
        }
        for r in rows
    ]

@app.post("/ai/recommend-vm")
def ai_recommend_vm(req: AIRequest):
    return parse_vm_request(req.prompt)
