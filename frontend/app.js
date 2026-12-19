let token = "";
let currentUser = null;

function baseUrl() {
  return document.getElementById("api-url").value.replace(/\/+$/, "");
}

function headers() {
  return { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) };
}

function setMsg(txt, isErr = false) {
  const el = document.getElementById("msg-box");
  el.textContent = txt;
  el.style.color = isErr ? "#fca5a5" : "#86efac";
}

async function loadConfig() {
  const res = await fetch(`${baseUrl()}/config`);
  if (!res.ok) return;
  const data = await res.json();
  const sel = document.getElementById("vm-os");
  sel.innerHTML = data.os_catalogue.map(o => `<option value="${o.name}">${o.name}</option>`).join("");
  document.getElementById("policy-select").value = data.active_policy;
}

async function login() {
  const username = document.getElementById("username").value;
  const password = document.getElementById("password").value;
  const res = await fetch(`${baseUrl()}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json();
  if (!res.ok) return setMsg(data.detail || "Login failed", true);
  token = data.access_token;
  currentUser = data.user;
  document.getElementById("session-info").textContent = `${currentUser.username} (${currentUser.role})`;
  setMsg(`Signed in as ${currentUser.tenant_name}`);
  await refreshAll();
}

async function refreshAll() {
  await loadConfig();
  if (!token) return;
  await Promise.all([loadHosts(), loadVMs(), loadBilling(), loadEvents(), loadASG(), loadHeatmap()]);
}

async function loadHosts() {
  const res = await fetch(`${baseUrl()}/hosts`, { headers: headers() });
  if (!res.ok) return;
  const data = await res.json();
  document.getElementById("policy-select").value = data.policy;
  const grid = document.getElementById("hosts-grid");
  grid.innerHTML = data.hosts.map(h => `
    <div class="host-card ${h.powered_on ? "" : "off"}">
      <div class="row-between"><strong>${h.name}</strong><span>${h.powered_on ? "ONLINE" : "POWERED OFF"}</span></div>
      <div class="muted">vCPU: ${h.used_vcpu}/${h.virtual_vcpu_capacity} (${h.physical_cores}c × ${h.cpu_overcommit})</div>
      <div class="muted">RAM: ${h.used_ram_gb}/${h.ram_gb} GB (Free: ${h.free_ram_gb} GB)</div>
      <div class="muted">Running VMs: ${h.running_vm_count}</div>
    </div>
  `).join("");
}

async function changePolicy() {
  const policy = document.getElementById("policy-select").value;
  const res = await fetch(`${baseUrl()}/settings/policy`, {
    method: "PUT", headers: headers(), body: JSON.stringify({ policy }),
  });
  const data = await res.json();
  if (!res.ok) return setMsg(data.detail || "Policy update failed", true);
  setMsg(`Placement policy set to ${data.policy}`);
}

async function createVM(e) {
  e.preventDefault();
  const payload = {
    name: document.getElementById("vm-name").value,
    tenant: document.getElementById("vm-tenant").value || null,
    vcpu: Number(document.getElementById("vm-vcpu").value),
    ram_gb: Number(document.getElementById("vm-ram").value),
    os_image: document.getElementById("vm-os").value,
  };
  const res = await fetch(`${baseUrl()}/vms`, { method: "POST", headers: headers(), body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) return setMsg(data.detail || "Create failed", true);
  setMsg(`Created ${data.name} on ${data.host} (${data.policy})`);
  await refreshAll();
}

async function vmAction(id, action) {
  const res = await fetch(`${baseUrl()}/vms/${id}/${action}`, { method: "POST", headers: headers() });
  const data = await res.json();
  if (!res.ok) return setMsg(data.detail || `${action} failed`, true);
  setMsg(`VM #${id} ${action} succeeded`);
  await refreshAll();
}

async function migrateVM(id, targetHostId) {
  if (!targetHostId) return;
  const res = await fetch(`${baseUrl()}/vms/${id}/migrate`, {
    method: "POST", headers: headers(), body: JSON.stringify({ target_host_id: Number(targetHostId) }),
  });
  const data = await res.json();
  if (!res.ok) return setMsg(data.detail || "Migration failed", true);
  setMsg(`Live-migrated VM #${id} from ${data.from} to ${data.to}`);
  await refreshAll();
}

async function loadVMs() {
  const res = await fetch(`${baseUrl()}/vms`, { headers: headers() });
  if (!res.ok) return;
  const vms = await res.json();
  const isAdmin = currentUser?.role === "admin";
  document.getElementById("vms-tbody").innerHTML = vms.map(vm => `
    <tr>
      <td>${vm.id}</td>
      <td>${vm.name}</td>
      <td>${vm.owner_username}</td>
      <td>${vm.host_name || "-"}</td>
      <td>${vm.vcpu} vCPU / ${vm.ram_gb} GB</td>
      <td>${vm.os_image}</td>
      <td>${vm.status}</td>
      <td>
        ${vm.status === "Running" ? `<button onclick="vmAction(${vm.id},'stop')">Stop</button>` : ""}
        ${vm.status === "Stopped" ? `<button onclick="vmAction(${vm.id},'start')">Start</button>` : ""}
        ${vm.status !== "Terminated" ? `<button onclick="vmAction(${vm.id},'terminate')">Terminate</button>` : ""}
        ${isAdmin && vm.status === "Running" ? `
          <select onchange="migrateVM(${vm.id}, this.value)">
            <option value="">Migrate to...</option>
            <option value="1">host-node-01</option>
            <option value="2">host-node-02</option>
            <option value="3">host-node-03</option>
            <option value="4">host-node-04</option>
          </select>` : ""}
      </td>
    </tr>
  `).join("");
}

async function loadBilling() {
  const res = await fetch(`${baseUrl()}/billing`, { headers: headers() });
  if (!res.ok) return;
  const b = await res.json();
  document.getElementById("billing-summary").innerHTML = `
    <p><strong>Grand Total: ₹${b.grand_total_inr.toFixed(4)}</strong></p>
    ${b.tenants.map(t => `<div class="muted">${t.tenant}: ${t.vcpu_hours} vCPU-hr, ${t.ram_gb_hours} GB-hr → ₹${t.total_inr.toFixed(4)}</div>`).join("")}
  `;
}

async function loadEvents() {
  const res = await fetch(`${baseUrl()}/events`, { headers: headers() });
  if (!res.ok) return;
  const rows = await res.json();
  document.getElementById("events-tbody").innerHTML = rows.slice(0, 25).map(r => `
    <tr>
      <td>${new Date(r.timestamp).toLocaleTimeString()}</td>
      <td>${r.event_type}</td>
      <td>${r.vm_name}</td>
      <td>${r.owner_username}</td>
      <td>${r.vcpu_snapshot}/${r.ram_gb_snapshot}GB</td>
      <td>${r.detail || ""}</td>
    </tr>
  `).join("");
}

async function consolidate() {
  const res = await fetch(`${baseUrl()}/admin/consolidate`, { method: "POST", headers: headers() });
  const data = await res.json();
  if (!res.ok) return setMsg(data.detail || "Consolidation failed", true);
  setMsg(`Consolidated ${data.packed_vms} VMs. Powered off: ${data.powered_off_hosts.join(", ") || "none"}. Saved ~${data.estimated_power_saved_watts}W.`);
  await refreshAll();
}

async function createASG(e) {
  e.preventDefault();
  const payload = {
    name: document.getElementById("asg-name").value,
    os_image: document.getElementById("vm-os").value || "Ubuntu 24.04 LTS Server",
    vcpu: 2, ram_gb: 4,
    cpu_threshold_pct: Number(document.getElementById("asg-cpu").value),
    max_instances: Number(document.getElementById("asg-max").value),
  };
  const res = await fetch(`${baseUrl()}/asg`, { method: "POST", headers: headers(), body: JSON.stringify(payload) });
  if (res.ok) { setMsg("ASG created"); await loadASG(); }
}

async function loadASG() {
  const res = await fetch(`${baseUrl()}/asg`, { headers: headers() });
  if (!res.ok) return;
  const list = await res.json();
  document.getElementById("asg-list").innerHTML = list.map(g => `
    <div class="row-between" style="margin-top:8px;">
      <span>${g.name} (threshold ${g.cpu_threshold_pct}%, max ${g.max_instances})</span>
      <button onclick="evalASG(${g.id})">Evaluate</button>
    </div>
  `).join("");
}

async function evalASG(id) {
  const res = await fetch(`${baseUrl()}/asg/${id}/evaluate`, { method: "POST", headers: headers() });
  const data = await res.json();
  setMsg(data.scaled ? `ASG scaled out: ${data.new_vm} on ${data.host}` : `ASG check: ${data.reason}`);
  await refreshAll();
}

async function loadHeatmap() {
  const res = await fetch(`${baseUrl()}/telemetry/heatmap`, { headers: headers() });
  if (!res.ok) return;
  const rows = await res.json();
  document.getElementById("heatmap-grid").innerHTML = rows.slice(-24).map(r => {
    const alpha = Math.min(0.95, Math.max(0.15, r.cpu_pct / 100));
    return `<div class="heat-cell" style="background:rgba(56,189,248,${alpha})">${r.host_name.slice(-2)}<br/>${r.cpu_pct}%</div>`;
  }).join("");
}

async function askAI() {
  const prompt = document.getElementById("ai-prompt").value;
  const res = await fetch(`${baseUrl()}/ai/recommend-vm`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt }),
  });
  const data = await res.json();
  document.getElementById("vm-vcpu").value = data.recommended_vcpu;
  document.getElementById("vm-ram").value = data.recommended_ram_gb;
  document.getElementById("vm-os").value = data.recommended_os_image;
  setMsg(data.rationale);
}

loadConfig();
