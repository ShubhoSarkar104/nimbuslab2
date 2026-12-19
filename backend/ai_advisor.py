import re
from config import OS_CATALOGUE

def parse_vm_request(prompt: str) -> dict:
    text = prompt.lower().strip()
    students_match = re.search(r"(\d+)\s*(students|users|learners)", text)
    students = int(students_match.group(1)) if students_match else 0

    if "windows" in text:
        os_image = "Windows Server 2022 Eval"
    elif "rocky" in text or "hpc" in text or "centos" in text:
        os_image = "Rocky Linux 9.4 (HPC/Lab)"
    elif "debian" in text:
        os_image = "Debian 12 Bookworm"
    elif "alpine" in text or "minimal" in text:
        os_image = "Alpine 3.20 Minimal"
    else:
        os_image = "Ubuntu 24.04 LTS Server"

    if students >= 35 or "heavy" in text or "ml" in text or "ai" in text:
        vcpu, ram_gb = 8, 16
    elif students >= 15 or "python" in text or "lab" in text or "db" in text:
        vcpu, ram_gb = 4, 8
    elif "web" in text or "api" in text:
        vcpu, ram_gb = 2, 4
    else:
        vcpu, ram_gb = 2, 4

    # Clamp to single-host safe limits (max 24 vCPU, 32 GB RAM)
    vcpu = min(max(vcpu, 1), 16)
    ram_gb = min(max(ram_gb, 1), 24)

    return {
        "prompt": prompt,
        "recommended_vcpu": vcpu,
        "recommended_ram_gb": ram_gb,
        "recommended_os_image": os_image,
        "rationale": f"Parsed {students or 'standard'} lab demand -> {vcpu} vCPU, {ram_gb} GB RAM on {os_image} (rule-based + HF-ready).",
        "available_images": [x["name"] for x in OS_CATALOGUE],
    }
