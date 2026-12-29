import { post, el } from "./api.js";
import { registerPanel, invalidate } from "./panels.js";
import { consolePanel } from "./live2d.js";
import { openConsole } from "./interaction-console.js";

const command = (action, options = {}) => post("/desktop/jingyu", {action, ...options});

export function initInteraction(desktop) {
  const host = document.getElementById("view-interaction");
  let timer, generation = 0;
  const clear = () => {
    generation++;
    clearTimeout(timer);
    host.replaceChildren();
    invalidate("interaction");
  };

  async function open() {
    clearTimeout(timer);
    const token = ++generation;
    const message = el("div", "interaction-state", "正在连接鲸语…");
    host.replaceChildren(message);
    const result = desktop ? await command("open") : {ok: true, port: 61942};
    if (token !== generation) return;
    if (!result.ok) {
      const retry = el("button", "btn", "重试");
      retry.onclick = open;
      message.replaceChildren(el("span", null, result.error || "无法连接鲸语"), retry);
      if(desktop) message.append(entry());
      invalidate("interaction");
      return;
    }
    const frame = el("iframe");
    frame.title = "鲸语 Live2D 舞台";
    frame.referrerPolicy = "no-referrer";
    frame.setAttribute("sandbox", "allow-same-origin allow-scripts");
    frame.src = "http://127.0.0.1:" + result.port + "/pet.html";
    const tools = el("div", "stage-tools");
    const status = el("span", "stage-status", "模型加载中");
    const pet = el("button", "btn primary", "开启桌宠");
    pet.id = "stage-pet";
    const hint = el("span", "muted");
    const actions = el("div", "row");
    const auto = el("button", "btn", "开启自主动作");
    auto.id = "stage-auto";
    const emotion = el("div", "stage-emotion");
    const head = el("header");
    const title = el("h2", "", "大肥鱼");
    head.append(title, status);
    actions.append(pet, auto);
    tools.append(head, actions, emotion);
    host.replaceChildren(frame, tools);
    if (!desktop) {
      status.textContent = "网页预览 · 请先启动本机鲸语";
      actions.hidden = true;
      return;
    }
    tools.append(entry());
    const update = consolePanel(tools, command, open);
    tools.append(hint);
    let busy = false;
    function paint(row) {
      if (token !== generation) return;
      status.textContent = row.ready ? "舞台已连接" : "模型加载中";
      if (row.port && !frame.src.startsWith("http://127.0.0.1:" + row.port + "/"))
        frame.src = "http://127.0.0.1:" + row.port + "/pet.html";
      if (Object.values(row.clients||{}).some(client=>client.error)) {
        status.textContent = "渲染失败，点击重试";
        status.onclick = () => { frame.src = frame.src; };
      } else status.onclick = null;
      if (row.model) {
        title.textContent = row.model === "fish" ? "大肥鱼" : row.model + " · 预览";
        update(row);
      }
      if (row.auto !== undefined) {
        auto.textContent = row.auto ? "暂停自主动作" : "开启自主动作";
        auto.setAttribute("aria-pressed", String(row.auto));
        auto.onclick = () => run("auto", {enabled: !row.auto});
        emotion.textContent = row.auto ? row.mood + " · " + row.source : "自主动作已暂停";
      }
      pet.textContent = row.pet ? "关闭桌宠" : "开启桌宠";
      hint.textContent = row.through ? "已穿透 · 点桌宠上方的「恢复」即可重新点击模型。" :
        "关闭工作台会同时退出此处开启的桌宠。";
      pet.onclick = () => run("pet", {enabled: !row.pet});
    }
    async function run(action = "status", options) {
      if (busy || token !== generation) return;
      busy = pet.disabled = auto.disabled = true;
      clearTimeout(timer);
      if (action === "pet") status.textContent = options.enabled ? "正在启动桌宠…" : "正在关闭桌宠…";
      const row = await command(action, options);
      if (token !== generation) return;
      busy = pet.disabled = auto.disabled = false;
      if (row.ok) paint(row);
      else {
        status.textContent = row.error || "连接中断，请刷新";
        invalidate("interaction");
        if (!host.querySelector(".stage-retry")) {
          const retry = el("button", "btn stage-retry", "重新连接");
          retry.onclick = open;
          tools.append(retry);
        }
        return;
      }
      timer = setTimeout(run, 2200);
    }
    paint(result);
    timer = setTimeout(run, 1200);
  }
  function entry(){
    const b=el("button","btn primary","本机交互控制台");
    b.id="open-voice-console";b.onclick=openConsole;
    return b;
  }
  registerPanel("interaction", open);
  return clear;
}
