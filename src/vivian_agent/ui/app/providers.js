import { el, post, toast } from "./api.js";

const endpoint = "/desktop/providers";

export async function initProviders() {
  const trigger = document.getElementById("model-settings");
  const dialog = el("dialog", "minimal-consent");
  dialog.id = "providers";
  dialog.setAttribute("aria-labelledby", "provider-heading");
  dialog.innerHTML = `
    <div class="provider-head"><h2 id="provider-heading">模型设置</h2>
      <button class="btn" id="provider-close" aria-label="关闭">关闭</button></div>
    <p class="muted" id="provider-active"></p>
    <label>服务商<select id="provider-list"></select></label>
    <small class="muted" id="provider-endpoint"></small>
    <label>模型 ID<input id="provider-model" list="provider-models" maxlength="160"
      spellcheck="false" autocomplete="off"></label>
    <datalist id="provider-models"></datalist>
    <label>API Key<input id="provider-secret" type="password" maxlength="2048"
      spellcheck="false" autocomplete="off"></label>
    <small class="muted">仅在本次运行中保留，退出程序后清除。测试只请求模型列表，不发送笔记。</small>
    <output aria-live="polite" id="provider-status"></output>
    <footer><button class="btn forget" id="provider-clear">清除</button>
      <button class="btn" id="provider-test">测试连接</button>
      <button class="btn primary" id="provider-save">保存并启用</button></footer>`;
  document.body.append(dialog);
  const get = id => dialog.querySelector("#provider-" + id);
  const list = get("list"), model = get("model"), secret = get("secret"), status = get("status");
  let items = [], busy = false, refreshId = 0;
  const current = () => items.find(item => item.id === list.value);

  function select() {
    const item = current();
    model.value = item.model;
    get("endpoint").textContent = item.endpoint;
    secret.value = "";
    secret.placeholder = item.saved ? "本次已保存，留空沿用" : "输入此服务商的密钥";
    get("clear").disabled = !item.saved;
    get("models").replaceChildren();
    status.textContent = "";
  }

  function render(result, preferred) {
    items = result.items;
    const active = items.find(i => i.id === result.active);
    trigger.classList.toggle("active", Boolean(active));
    trigger.title = active ? active.name + " · " + active.model : "配置 Minimal 的 API Key";
    trigger.dataset.destination = active ? trigger.title : "";
    get("active").textContent = "Minimal 当前使用 " + (active ? trigger.title : "原有配置");
    list.replaceChildren(...items.map(i => new Option(i.name + (i.saved ? " · 已配置" : ""), i.id)));
    list.value = preferred || result.active || items[0].id;
    select();
  }

  async function run(action) {
    if (busy) return;
    const id = list.value;
    const clearing = action === "clear";
    const body = clearing ? {action, id} : {action, id, model: model.value.trim(), secret: secret.value.trim()};
    busy = true;
    status.className = "muted";
    status.textContent = action === "test" ? "正在请求模型列表…" : "正在更新…";
    const controls = dialog.querySelectorAll("input, select, footer button");
    controls.forEach(node => node.disabled = true);
    const result = await post(endpoint, body);
    busy = false;
    controls.forEach(node => node.disabled = false);
    get("clear").disabled = !current().saved;
    if (!dialog.open) {
      if (action !== "test" && result.ok) render(result, id);
      return;
    }
    if (!result.ok) {
      status.className = "err";
      status.textContent = result.error;
    } else if (action === "test") {
      get("models").replaceChildren(...result.models.map(name => new Option(name, name)));
      status.className = result.available ? "ok" : "warn";
      status.textContent = result.available ? "连接成功，列表中包含该模型。尚未测试生成或工具调用。"
        : "已连接，列表中未找到此模型。请从模型 ID 下拉列表中选择支持工具调用的模型。";
    } else {
      render(result, id);
      status.className = "ok";
      status.textContent = clearing ? "已清除此服务商的会话密钥。" : "已启用。下次 Minimal 模型对话或流程将使用此配置。";
    }
  }

  async function refresh(open) {
    if (busy) return;
    const id = ++refreshId;
    const result = await post(endpoint, {action:"list"});
    if (id !== refreshId || dialog.open) return;
    if (!result.ok) return open && toast(result.error, "error");
    render(result);
    if (open) dialog.showModal();
  }

  list.onchange = select;
  model.oninput = () => { status.textContent = ""; };
  secret.oninput = () => { status.textContent = ""; get("models").replaceChildren(); };
  get("close").onclick = () => dialog.close();
  dialog.onclose = () => { secret.value = ""; };
  for (const action of ["save", "test", "clear"]) get(action).onclick = () => run(action);
  trigger.hidden = false;
  trigger.onclick = () => busy ? toast("正在等待服务商响应，请稍候") : refresh(true);
  await refresh(false);
}
