from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

def utcnow():
    return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(80), unique=True, nullable=False, index=True)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(20), nullable=False, default="tenant")  # "admin" or "tenant"
    tenant_name = Column(String(120), nullable=False)

class Host(Base):
    __tablename__ = "hosts"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)
    physical_cores = Column(Integer, nullable=False)
    ram_gb = Column(Integer, nullable=False)
    cpu_overcommit = Column(Float, nullable=False)
    powered_on = Column(Boolean, nullable=False, default=True)
    vms = relationship("VM", back_populates="host")

    @property
    def virtual_vcpu_capacity(self) -> int:
        return int(self.physical_cores * self.cpu_overcommit)

class VM(Base):
    __tablename__ = "vms"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    owner_username = Column(String(80), nullable=False, index=True)
    host_id = Column(Integer, ForeignKey("hosts.id"), nullable=True)
    vcpu = Column(Integer, nullable=False)
    ram_gb = Column(Integer, nullable=False)
    os_image = Column(String(100), nullable=False)
    status = Column(String(20), nullable=False, default="Running")  # Running, Stopped, Terminated
    asg_group = Column(String(80), nullable=True)
    cpu_util_pct = Column(Float, nullable=False, default=35.0)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    host = relationship("Host", back_populates="vms")

class EventLog(Base):
    __tablename__ = "event_logs"
    id = Column(Integer, primary_key=True, index=True)
    vm_id = Column(Integer, ForeignKey("vms.id"), nullable=True)
    vm_name = Column(String(100), nullable=False)
    owner_username = Column(String(80), nullable=False, index=True)
    host_id = Column(Integer, nullable=True)
    event_type = Column(String(30), nullable=False)  # START, STOP, TERMINATE, MIGRATE_IN, MIGRATE_OUT, CREATE, AUTOSCALE
    vcpu_snapshot = Column(Integer, nullable=False)
    ram_gb_snapshot = Column(Integer, nullable=False)
    detail = Column(Text, nullable=True)
    timestamp = Column(DateTime, nullable=False, default=utcnow, index=True)

class SystemSetting(Base):
    __tablename__ = "system_settings"
    key = Column(String(64), primary_key=True)
    value = Column(String(128), nullable=False)

class AutoScalingGroup(Base):
    __tablename__ = "asg_groups"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(80), unique=True, nullable=False)
    owner_username = Column(String(80), nullable=False)
    os_image = Column(String(100), nullable=False)
    vcpu = Column(Integer, nullable=False)
    ram_gb = Column(Integer, nullable=False)
    cpu_threshold_pct = Column(Float, nullable=False, default=75.0)
    min_instances = Column(Integer, nullable=False, default=1)
    max_instances = Column(Integer, nullable=False, default=5)
    enabled = Column(Boolean, nullable=False, default=True)

class TelemetrySnapshot(Base):
    __tablename__ = "telemetry_snapshots"
    id = Column(Integer, primary_key=True, index=True)
    host_id = Column(Integer, ForeignKey("hosts.id"), nullable=False)
    host_name = Column(String(50), nullable=False)
    cpu_pct = Column(Float, nullable=False)
    ram_pct = Column(Float, nullable=False)
    recorded_at = Column(DateTime, nullable=False, default=utcnow, index=True)
