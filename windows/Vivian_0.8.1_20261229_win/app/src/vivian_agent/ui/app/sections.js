import { el, post, toast } from "./api.js";
import { state } from "./store.js";
import { invalidate } from "./panels.js";

const byId = id => document.getElementById(id);

// registerPanel(id, loader) can mount a feature in this container on first visit.
export function sectionHost(id) {
  const host = byId("view-" + id);
  return host?.classList.contains("custom-section") ? host : null;
}

export function syncSection(id) {
  const custom = sectionHost(id);
  document.body.classList.toggle("section-open", Boolean(custom));
  const button = byId("rail-views").querySelector(`[data-view="${id}"]`);
  button?.scrollIntoView({ block: "nearest" });
}

export function initSections(result, titles, navigate, manager, bindCommands) {
  const add = byId("section-add");
  const remove = byId("section-remove");
  const dialog = byId("section-dialog");
  const name = byId("section-name");
  const choice = byId("section-choice");
  const submit = byId("section-submit");
  const error = byId("section-error");
  const cancel = byId("section-cancel");
  const source = byId("section-source");
  const buttons = new Map();
  const optional = new Map(["evolution", "plan", "explore", manager ? "plugins" : "interaction"]
    .filter(id => titles[id]).map(id => [id, titles[id]]));
  let packages = [];
  const hint = el("small", "muted");
  source.after(hint);
  let deleting = false;
  let pending = false;

  function reconcile(items = []) {
    for (const [id, button] of buttons) {
      if (items.some(item => item.id === id)) continue;
      button.remove();
      sectionHost(id)?.remove();
      invalidate(id);
      buttons.delete(id);
      delete titles[id];
    }
    for (const { id, name } of items) {
      if (buttons.has(id)) continue;
      titles[id] = name;
      const button = el("button", null, name);
      button.dataset.view = id;
      button.title = name;
      buttons.set(id, button);
      byId("rail-views").append(button);
      const host = el("section", "view custom-section");
      host.id = "view-" + id;
      host.setAttribute("aria-label", name);
      byId("body").append(host);
    }
  }

  function applySettings(settings) {
    const hidden = new Set(settings.hiddenPages);
    for (const [id, label] of optional) {
      const off = hidden.has(id);
      byId("rail-views").querySelector('[data-view="' + id + '"]').hidden = off;
      if (off) {
        delete titles[id];
        invalidate(id);
        if (id === "explore") byId("radar-frame").removeAttribute("src");
      } else titles[id] = label;
    }
    reconcile(settings.sections);
    refresh();
  }

  function refresh() {
    if (!Object.hasOwn(titles, state.view)) navigate("notes");
    remove.disabled = ![...buttons.keys(), ...optional.keys(), "interaction",
      ...Object.keys(titles).filter(key => key.startsWith("ext-"))].some(id => titles[id]);
    bindCommands();
  }

  const pageKey = item => item.id === "live2d" ? "interaction" : "ext-" + item.id;
  function choices() {
    choice.replaceChildren();
    source.replaceChildren(new Option("新建空白页面", ""));
    for (const [id, button] of buttons) choice.add(new Option(button.title + " · 删除空白页", id));
    for (const [id, label] of optional) {
      (titles[id] ? choice : source).add(new Option(label, id));
    }
    if (!manager) return;
    for (const item of manager.items) {
      if (!item.widgets.length) continue;
      const label = item.id === "live2d" ? "交互 · 鲸语" : item.name;
      (item.enabled ? choice : source).add(new Option(label + " · 插件", pageKey(item)));
    }
    if (!manager.items.some(item => item.id === "live2d")) source.add(new Option("交互 · 恢复鲸语", "interaction"));
  }

  async function discover() {
    const result = await post("/desktop/plugins", {action:"discover"});
    if (!dialog.open || deleting) return;
    if (!result.ok) {
      hint.textContent = "无法读取 pip 页面，仍可添加本地页面。";
      return;
    }
    hint.textContent = result.pages.length ? "已读取 pip 页面。选择组件后点击添加。" :
      "通过 pip 安装的页面会自动出现在这里。";
    packages = result.pages.filter(page => !manager.items.some(row => row.id === page.id));
    for (const item of packages) {
      source.add(new Option(item.name + " · pip " + item.version, pageKey(item)));
    }
  }

  function show(removeMode) {
    if (pending || dialog.open) return;
    deleting = removeMode;
    packages = [];
    choices();
    error.hidden = true;
    byId("section-heading").textContent = deleting ? "移除页面" : "添加页面";
    submit.textContent = deleting ? "确认移除" : "创建";
    submit.classList.toggle("danger", deleting);
    name.hidden = source.hidden = deleting;
    hint.textContent = deleting ? "自建空白页将被删除。组件会停用，可通过 ＋ 恢复。" :
      (manager ? "正在查找 pip 页面…" : "选择空白页或恢复已移除的组件。");
    choice.hidden = !deleting;
    if (deleting && Array.from(choice.options).some(o => o.value === state.view)) choice.value = state.view;
    const used = new Set(Object.values(titles));
    let i = 1;
    while (used.has("分区 " + i)) i++;
    name.value = "分区 " + i;
    dialog.showModal();
    if (deleting) cancel.focus();
    else {
      name.select();
      if (manager) discover();
    }
  }

  source.onchange = () => {
    name.hidden = !!source.value;
    submit.textContent = source.value ? "添加" : "创建";
    error.hidden = true;
  };
  add.onclick = () => show(false);
  remove.onclick = () => show(true);
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (pending) event.preventDefault(); };

  async function changePage(id) {
    if (id === "" || buttons.has(id) || optional.has(id)) {
      const body = optional.has(id) ? { [deleting ? "hidePage" : "showPage"]: id }
        : deleting ? { removeSection: id } : { addSection: name.value.trim() };
      const saved = await post("/api/ui/sidebars", body);
      if (!saved.ok) return saved.error || "保存失败，请重试";
      applySettings(saved.settings);
      if (!deleting) navigate(id || saved.settings.sections.at(-1).id);
    } else {
      const entry = manager?.items.find(item => pageKey(item) === id);
      const manifest = packages.find(item => pageKey(item) === id);
      const action = entry ? (deleting ? "disable" : "enable") : manifest ? "install" : "restore";
      if (!entry && !manifest && id !== "interaction") return "请选择页面";
      if (!await manager.change(action, entry ? {id:entry.id} : {manifest}, error)) {
        return error.textContent || "操作失败，请重试";
      }
      if (!deleting) navigate(id);
    }
    return "";
  }

  dialog.querySelector("form").onsubmit = async event => {
    event.preventDefault();
    if (pending) return;
    error.textContent = "";
    pending = submit.disabled = cancel.disabled = name.disabled = choice.disabled = source.disabled = true;
    try {
      const failure = await changePage(deleting ? choice.value : source.value);
      if (!failure) return dialog.close();
      error.textContent = failure;
      error.hidden = false;
    } finally {
      pending = submit.disabled = cancel.disabled = name.disabled = choice.disabled = source.disabled = false;
    }
  };
  if (!result.ok) return toast("无法读取分区，请重新打开工作台", "error");
  if (manager) manager.refresh = refresh;
  applySettings(result.settings);
  add.disabled = false;
}
