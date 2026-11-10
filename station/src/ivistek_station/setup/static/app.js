/* This local page never persists service credentials in browser storage. */
const capability =
  location.hash.slice(1) || sessionStorage.getItem("setup-capability") || "";
if (capability) sessionStorage.setItem("setup-capability", capability);
history.replaceState(null, "", "/");
const form = document.querySelector("#settings");
const field = (name) => form.elements.namedItem(name);
const feedback = document.querySelector("#feedback");
let revision = "",
  busy = false,
  running = false,
  loaded = false,
  identityLocked = false;
let timer,
  disposed = false,
  requestController;

function report(message, error = false) {
  feedback.textContent = message;
  feedback.classList.toggle("error", error);
  feedback.hidden = !message;
}
function controls() {
  document.querySelector("#fields").disabled = busy || running || !loaded;
  for (const name of ["test", "save", "start"])
    document.querySelector(`#${name}`).disabled = busy || running || !loaded;
  document.querySelector("#stop").hidden = !running;
  document.querySelector("#stop").disabled = busy;
  for (const name of ["station_id", "data_dir"])
    field(name).readOnly = identityLocked;
  document.querySelector("#identity-note").hidden = !identityLocked;
  document.querySelector("#tls-fields").hidden = !field("tls").checked;
  for (const name of ["ca", "certificate", "key"])
    field(name).required = field("tls").checked;
}
function state(value, populate = false) {
  if (populate) {
    for (const [name, content] of Object.entries(value.settings)) {
      if (name === "tls") field(name).checked = content;
      else field(name).value = content;
    }
    revision = value.revision;
    document.querySelector("#config-path").textContent = value.config_path;
    loaded = true;
  }
  running = value.status.running;
  identityLocked = value.identity_locked;
  const status = document.querySelector("#status");
  status.textContent = value.status.message;
  status.classList.toggle("online", value.status.connected);
  field("token").placeholder = value.has_token
    ? "已在当前设置进程中提供，留空继续使用"
    : "与服务端使用相同凭据";
  controls();
}
async function api(path, data) {
  requestController = new AbortController();
  const timeout = setTimeout(() => requestController.abort(), 30000);
  try {
    const response = await fetch(`/api/${path}`, {
      method: data === undefined ? "GET" : "POST",
      headers: {
        "X-Setup-Token": capability,
        ...(data === undefined ? {} : { "Content-Type": "application/json" }),
      },
      ...(data === undefined ? {} : { body: JSON.stringify(data) }),
      signal: requestController.signal,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "操作失败，请重试。");
    return result;
  } catch (error) {
    if (error instanceof TypeError || error.name === "AbortError")
      throw new Error(
        "设置窗口无法连接或响应超时，请检查启动窗口；重新打开页面可确认工位状态。",
      );
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}
function payload() {
  const settings = {};
  for (const name of [
    "station_id",
    "data_dir",
    "local_address",
    "platform_id",
    "platform_address",
    "ca",
    "certificate",
    "key",
  ])
    settings[name] = field(name).value.trim();
  settings.tls = field("tls").checked;
  return { settings, revision, token: field("token").value };
}
function schedule() {
  if (!disposed) timer = setTimeout(poll, 2000);
}
async function poll() {
  if (busy) {
    schedule();
    return;
  }
  busy = true;
  try {
    state(await api("state"), !loaded);
  } catch (error) {
    running = false;
    loaded = false;
    report(error.message, true);
  } finally {
    busy = false;
    controls();
    schedule();
  }
}
async function action(name) {
  if (busy || (name !== "stop" && !form.reportValidity())) return;
  clearTimeout(timer);
  const data = name === "stop" ? {} : payload();
  busy = true;
  controls();
  report("正在处理…");
  try {
    const result = await api(name, data);
    state(result, name === "save" || name === "start");
    if (name === "save" || name === "start") field("token").value = "";
    report(result.message || result.status.message);
  } catch (error) {
    report(error.message, true);
  } finally {
    busy = false;
    controls();
    schedule();
  }
}
form.addEventListener("submit", (event) => {
  event.preventDefault();
  void action("start");
});
for (const name of ["test", "save", "stop"])
  document
    .querySelector(`#${name}`)
    .addEventListener("click", () => void action(name));
field("tls").addEventListener("change", controls);
window.addEventListener("pagehide", () => {
  disposed = true;
  clearTimeout(timer);
  requestController?.abort();
});
void poll();
