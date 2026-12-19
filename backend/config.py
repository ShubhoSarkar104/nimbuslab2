import os

SYSTEM_PARAMS = {
    "PHYSICAL_HOSTS": int(os.getenv("PHYSICAL_HOSTS", "4")),
    "HOST_CORES": int(os.getenv("HOST_CORES", "16")),
    "HOST_RAM_GB": int(os.getenv("HOST_RAM_GB", "32")),
    "CPU_OVERCOMMIT": float(os.getenv("CPU_OVERCOMMIT", "1.5")),
    "RAM_OVERCOMMIT": 1.0,
    "DEFAULT_POLICY": os.getenv("DEFAULT_POLICY", "Best-Fit"),
    "BILLING_RATE_VCPU_HR": float(os.getenv("BILLING_RATE_VCPU_HR", "3.0")),
    "BILLING_RATE_RAM_GB_HR": float(os.getenv("BILLING_RATE_RAM_GB_HR", "0.5")),
    "HOST_IDLE_POWER_W": 120.0,
    "HOST_ACTIVE_POWER_W_PER_VCPU": 12.0,
}

OS_CATALOGUE = [
    {"id": "ubuntu-24-04", "name": "Ubuntu 24.04 LTS Server", "family": "Linux", "default_vcpu": 2, "default_ram_gb": 4},
    {"id": "debian-12", "name": "Debian 12 Bookworm", "family": "Linux", "default_vcpu": 1, "default_ram_gb": 2},
    {"id": "rocky-9", "name": "Rocky Linux 9.4 (HPC/Lab)", "family": "Linux", "default_vcpu": 4, "default_ram_gb": 8},
    {"id": "win-2022", "name": "Windows Server 2022 Eval", "family": "Windows", "default_vcpu": 4, "default_ram_gb": 8},
    {"id": "alpine-3-20", "name": "Alpine 3.20 Minimal", "family": "Linux", "default_vcpu": 1, "default_ram_gb": 1},
]

ROLL_NO = os.getenv("ROLL_NO", "2400320100001")
PROBLEM_ID = 1
GIT_COMMIT = os.getenv("GIT_COMMIT", "local-dev")
JWT_SECRET = os.getenv("JWT_SECRET", "nimbuslab-dev-secret-change-in-prod")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./nimbuslab.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
HF_API_TOKEN = os.getenv("HF_API_TOKEN", "")
