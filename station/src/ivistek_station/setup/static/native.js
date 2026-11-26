/* Service credentials never enter browser storage or API responses. */
const capability = location.hash.slice(1) || sessionStorage.getItem('setup-capability') || '';
if (capability) sessionStorage.setItem('setup-capability', capability);
history.replaceState(null, '', '/');
const form = document.querySelector('#settings');
const field = name => form.elements.namedItem(name);
let revision = '', busy = true, complete = false, verified = false;
const report = (message, error = false) => {
  const el = document.querySelector('#feedback');
  el.textContent = message;
  el.hidden = !message;
  el.classList.toggle('error', error);
};
function controls() {
  document.querySelector('#fields').disabled = busy || complete;
  for (const id of ['test', 'start']) document.querySelector(`#${id}`).disabled = busy || complete;
  document.querySelector('#code-fields').hidden = field('method').value === 'local';
  field('code').closest('label').hidden = field('method').value !== 'code';
  document.querySelector('#local-note').hidden = field('method').value !== 'local';
  document.querySelector('#tls-fields').hidden = !field('tls').checked;
  for (const name of ['ca', 'certificate', 'key']) field(name).required = field('tls').checked;
}
async function api(action, data) {
  const response = await fetch(`/api/${action}`, {
    method: data ? 'POST' : 'GET',
    headers: { 'X-Setup-Token': capability, ...(data ? { 'Content-Type': 'application/json' } : {}) },
    ...(data ? { body: JSON.stringify(data) } : {}),
    signal: AbortSignal.timeout(20000),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || '连接操作失败，请重试。');
  return result;
}
async function action(name) {
  if (busy || complete || !form.reportValidity()) return;
  const settings = {};
  for (const key of ['station_id', 'data_dir', 'local_address', 'platform_id', 'platform_address', 'ca', 'certificate', 'key']) settings[key] = field(key).value.trim();
  settings.tls = field('tls').checked;
  busy = true; controls(); report('正在验证连接…');
  try {
    const result = await api(name, { settings, revision, code: field('code').value.trim(), method: verified ? 'saved' : field('method').value });
    verified = true;
    field('code').value = '';
    complete = result.complete;
    revision = result.revision;
    document.querySelector('#status').textContent = result.message;
    report(complete ? '设置完成，可以关闭此页面。工位在线状态请在平台中确认。' : result.message);
  } catch (error) {
    report(error instanceof TypeError || error.name === 'TimeoutError' ? '连接设置未响应，请检查启动窗口后重试。' : error.message, true);
  } finally { busy = false; controls(); }
}
form.addEventListener('submit', event => { event.preventDefault(); void action('start'); });
document.querySelector('#test').addEventListener('click', () => void action('test'));
form.addEventListener('input', () => { verified = false; controls(); });
async function initialize() {
  try {
    const state = await api('state');
    for (const [name, value] of Object.entries(state.settings)) {
      if (name === 'tls') field(name).checked = value;
      else field(name).value = value;
    }
    revision = state.revision;
    field('station_id').readOnly = state.identity_locked;
    field('platform_id').readOnly = state.identity_locked;
    document.querySelector('#saved-option').hidden = !state.has_token;
    if (state.has_token) field('method').value = 'saved';
    else if (state.settings.tls) field('method').value = 'code';
    document.querySelector('#config-path').textContent = state.config_path;
    document.querySelector('#status').textContent = '等待连接。';
    if (state.error) report(state.error, true);
    busy = false; controls();
  } catch (error) { report('无法读取连接设置，请从启动窗口提供的地址重新打开页面。', true); }
}
void initialize();
