import { el, post, toast } from "./api.js";
import { emit, state } from "./store.js";

const get = id => document.getElementById(id);
const rail = view => document.querySelector('#rail-views [data-view="' + view + '"]');
const demo = {api: 1, id: "focus", version: "1.0.0", name: "专注", accent: "#415298",
  widgets: ["timer", "counter", "new-note"], minutes: 25};
const labels = {live2d: "桌宠与自主动作", timer: "倒计时", counter: "计数器", "new-note": "新建笔记入口"};

function button(text, action, primary = false) {
  const node = el("button", primary ? "btn primary" : "btn", text);
  node.onclick = action;
  return node;
}

function mountTimer(host, {minutes = 25}) {
  const clock = el("div", "plugin-number");
  const row = el("div", "row");
  let left = minutes * 60000, deadline, timer;
  function paint() {
    const seconds = Math.ceil(left / 1000);
    clock.textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }
  function pause() {
    clearInterval(timer);
    timer = null;
    play.textContent = left ? "开始" : "重新开始";
  }
  const play = button("开始", () => {
    if (timer) return pause();
    deadline = Date.now() + (left || minutes * 60000);
    play.textContent = "暂停";
    timer = setInterval(() => {
      left = Math.max(0, deadline - Date.now());
      paint();
      if (!left) {
        pause();
        toast("计时结束");
      }
    }, 200);
  }, true);
  row.append(play, button("重置", () => { left = minutes * 60000; pause(); paint(); }));
  paint();
  host.append(clock, row);
  return pause;
}

const widgets = new Map([
  ["timer", mountTimer],
  ["counter", host => {
    let value = 0;
    const number = el("div", "plugin-number", "0");
    const row = el("div", "row");
    row.append(button("−", () => number.textContent = String(--value)),
      button("+", () => number.textContent = String(++value)),
      button("归零", () => number.textContent = String(value = 0)));
    host.append(number, row);
  }],
  ["new-note", host => { host.append(button("新建笔记", () => emit("new-note", {}))); }],
]);

function mount(item, titles, navigate) {
  const key = "ext-" + item.id;
  const tab = el("button", null, item.name);
  tab.title = item.name + " · 插件";
  tab.dataset.view = key;
  const host = el("section", "view plugin-page");
  host.id = "view-" + key;
  const stack = el("div", "plugin-stack");
  const cleanup = item.widgets.map(type => {
    const card = el("div", "plugin-card");
    card.append(el("span", "muted", labels[type]));
    stack.append(card);
    return widgets.get(type)(card, item);
  });
  host.append(stack);
  get("body").append(host);
  get("rail-views").append(tab);
  titles[key] = item.name;
  return () => {
    if (state.view === key) navigate(titles.plugins ? "plugins" : "notes");
    cleanup.forEach(dispose => dispose?.());
    tab.remove();
    host.remove();
    delete titles[key];
  };
}

function summary(item) {
  return [...item.widgets.map(type => labels[type]), item.accent && "主题色 " + item.accent]
    .filter(Boolean).join(" · ");
}

function review(title, content, submit, apply) {
  const dialog = el("dialog", "minimal-consent");
  const actions = el("div", "row");
  actions.append(button("取消", () => dialog.close()),
    button(submit, async () => {
      if (await apply()) dialog.close();
    }, true));
  dialog.append(el("h2", null, title), content, actions);
  document.body.append(dialog);
  dialog.onclose = () => dialog.remove();
  dialog.showModal();
  return dialog;
}

let offerInstall;
export function appendPluginOffer(row, text) {
  if (!offerInstall || typeof text !== "string" || text.length > 8200 || !text.startsWith("@plugin ")) return;
  const raw = text.slice(8).trim();
  try {
    const proposed = JSON.parse(raw);
    if (proposed?.api !== 1 || typeof proposed.id !== "string") return;
  } catch { return; }
  const offer = button("查看插件建议", () => offerInstall(raw));
  offer.classList.add("plugin-offer");
  row.append(offer);
}

export async function initPlugins(titles, navigate, clearStage) {
  titles.plugins = "插件";
  rail("plugins").hidden = false;
  const mounted = new Map();
  const manager = { items: [], change, refresh: null };
  const stack = el("div", "plugin-stack");
  const toolbar = el("div", "row");
  const list = el("div", "plugin-list");
  const file = el("input");
  file.type = "file";
  file.accept = ".json";
  file.hidden = true;
  get("view-plugins").append(stack);
  stack.append(el("h2", null, "工作区插件"), toolbar, file,
    el("div", "muted", "加载 JSON 清单或用侧栏 ＋ 添加 pip 页面。停用即释放组件，移除保留原文件。"), list);
  let busy = false;

  async function change(action, options = {}, errorHost) {
    if (busy) return false;
    busy = true;
    try {
      const result = await post("/desktop/plugins", {action, ...options});
      if (!result.ok) {
        if (errorHost) errorHost.textContent = result.error;
        else toast(result.error, "error");
        return false;
      }
      manager.items = result.items;
      render(result.items);
      manager.refresh?.();
      return true;
    } finally { busy = false; }
  }

  function install(raw) {
    const form = el("div");
    const input = el("textarea");
    input.value = raw;
    input.placeholder = "粘贴插件 JSON，可使用智能体生成的清单";
    const error = el("div", "plugin-error");
    form.append(el("p", null, "检查名称、组件和主题色。确认后立即在本工作区启用。"), input, error);
    review("添加插件", form, "确认安装", () => {
      if (new Blob([input.value]).size > 8192) {
        error.textContent = "清单不能超过 8 KiB";
        return false;
      }
      try { return change("install", {manifest: JSON.parse(input.value)}, error); }
      catch { error.textContent = "请输入有效 JSON"; return false; }
    });
  }
  offerInstall = install;
  file.onchange = async () => {
    const selected = file.files[0];
    file.value = "";
    if (!selected) return;
    if (selected.size > 8192) return toast("清单不能超过 8 KiB", "error");
    try { install(await selected.text()); }
    catch { toast("无法读取文件", "error"); }
  };

  function render(items) {
    const live = items.find(item => item.id === "live2d");
    if (live?.enabled) titles.interaction = "交互";
    else {
      if (state.view === "interaction") navigate(titles.plugins ? "plugins" : "notes");
      if (titles.interaction) clearStage();
      delete titles.interaction;
    }
    rail("interaction").hidden = !live?.enabled;
    const enabled = items.filter(row => row.enabled);
    const color = enabled.filter(row => row.accent).at(-1)?.accent;
    document.documentElement.style.setProperty("--accent", color || "");
    for (const [id, dispose] of mounted) {
      if (!enabled.some(item => item.id === id)) { dispose(); mounted.delete(id); }
    }
    toolbar.replaceChildren(button("导入文件", () => file.click(), true), button("粘贴清单", () => install("")));
    if (!items.some(item => item.id === demo.id)) {
      toolbar.append(button("试用专注插件", () => install(JSON.stringify(demo, null, 2))));
    }
    toolbar.append(button("复制设计提示词", async () => {
      const prompt = "请设计一个 VivianAgent 工作区插件。只回复 @plugin 和一个空格，再写一个 JSON 对象，"
        + "不要使用代码围栏。可以组合 timer、counter、new-note 三种组件，每种最多一次。"
        + "id 使用小写英文开头的 2 到 32 位小写英文、数字或连字符，name 为 1 到 16 个文字。"
        + "可选深色 accent。只有计时器可设置 minutes（1 到 180）。不要添加其他字段。示例 "
        + JSON.stringify(demo) + "。我的需求是";
      try { await navigator.clipboard.writeText(prompt); toast("已复制，粘贴到对话并补充需求"); }
      catch {
        const field = el("textarea");
        field.readOnly = true;
        field.value = prompt;
        review("选中后复制提示词", field, "完成", () => true);
        field.select();
      }
    }));
    if (!live) toolbar.append(button("恢复鲸语", () => change("restore")));
    list.replaceChildren();
    for (const item of items) {
      const {id, enabled, name} = item;
      if (enabled && id !== "live2d" && item.widgets.length && !mounted.has(id)) {
        mounted.set(id, mount(item, titles, navigate));
      }
      const row = el("div", "plugin-row");
      row.dataset.plugin = id;
      const info = el("div");
      info.append(el("strong", null, name), el("span", "muted", "   v" + item.version),
        el("div", "muted", summary(item)));
      row.append(info, button(enabled ? "停用" : "启用", () => change(enabled ? "disable" : "enable", {id})),
        button("移除", () => review("移除「" + name + "」？",
          el("p", null, "将停止此插件并删除本工作区内的插件配置。保留笔记、原始插件和模型文件。"),
          "确认移除", () => change("remove", {id}))));
      list.append(row);
    }
  }
  if (!await change("list")) {
    toolbar.append(button("重新读取", () => change("list")));
  }
  return manager;
}
