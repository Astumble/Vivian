import { post, el } from "./api.js";
import { on, state } from "./store.js";
import { registerPanel, invalidate } from "./panels.js";
import { consolePanel } from "./live2d.js";
import { openConsole } from "./interaction-console.js";

const command = (action, options = {}) => post("/desktop/jingyu", {action, ...options});

export function initInteraction(desktop) {
  const host = document.getElementById("view-interaction");
  let timer, generation = 0, syncVisibility=null;
  const visible=()=>state.view==="interaction"&&!document.hidden;
  on("view-changed",()=>syncVisibility?.());
  document.addEventListener("visibilitychange",()=>syncVisibility?.());
  const clear = () => {
    generation++;
    syncVisibility=null;
    clearTimeout(timer);
    host.replaceChildren();
    invalidate("interaction");
  };

  async function open() {
    clearTimeout(timer);
    syncVisibility=null;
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
    const signalVisibility=()=>{
      if(token===generation&&frame.isConnected)frame.contentWindow?.postMessage(
        {type:"vivian-panel-visibility",active:visible()},new URL(frame.src).origin);
    };
    frame.addEventListener("load",signalVisibility);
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
    let busy = false, sequence = 0, petOn = false, autoOn = false;
    const text = (node, value) => {
      if (node.textContent !== value) node.textContent = value;
    };
    const pressed = (button, on) => {
      if (button.getAttribute("aria-pressed") !== String(on)) button.setAttribute("aria-pressed", String(on));
    };
    const reload = () => { frame.src = frame.src; };
    pet.onclick = () => run("pet", {enabled: !petOn});
    auto.onclick = () => run("auto", {enabled: !autoOn});
    function paint(row) {
      if (token !== generation) return;
      const failed = Object.values(row.clients || {}).some(client => client.error);
      text(status, failed ? "渲染失败，点击重试" : row.ready ? "舞台已连接" : "模型加载中");
      status.onclick = failed ? reload : null;
      if (row.port && !frame.src.startsWith("http://127.0.0.1:" + row.port + "/"))
        frame.src = "http://127.0.0.1:" + row.port + "/pet.html";
      if (row.model) {
        text(title, row.model === "fish" ? "大肥鱼" : row.model + " · 预览");
        update(row);
      }
      if (row.auto !== undefined) {
        autoOn = !!row.auto;
        text(auto, autoOn ? "暂停自主动作" : "开启自主动作");
        pressed(auto, autoOn);
        text(emotion, autoOn ? [row.mood, row.source].filter(Boolean).join(" · ") || "自主动作已开启" : "自主动作已暂停");
      }
      if (row.pet !== undefined) {
        petOn = !!row.pet;
        text(pet, petOn ? "关闭桌宠" : "开启桌宠");
        pressed(pet, petOn);
      }
      text(hint, row.through ? "已穿透 · 点桌宠上方的「恢复」即可重新点击模型。" :
        "关闭工作台会同时退出此处开启的桌宠。");
    }
    async function run(action = "status", options) {
      if (busy || token !== generation || (action==="status"&&!visible())) return;
      // 读状态不抢焦点。用户指令可立即发出，并使先前尚未返回的查询失效。
      const request = ++sequence;
      if (action !== "status") busy = pet.disabled = auto.disabled = true;
      clearTimeout(timer);
      if (action === "pet") status.textContent = options.enabled ? "正在启动桌宠…" : "正在关闭桌宠…";
      const row = await command(action, options);
      if (token !== generation || request !== sequence) return;
      if (busy) busy = pet.disabled = auto.disabled = false;
      if (row.ok) {
        tools.querySelector(".stage-retry")?.remove();
        paint(row);
      }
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
      if(visible())timer = setTimeout(run, 2200);
    }
    let active=visible();
    syncVisibility=()=>{
      if(active===visible())return;
      active=visible();
      clearTimeout(timer);
      if(!active&&!busy)sequence++;
      signalVisibility();
      if(active&&!busy)timer=setTimeout(run,0);
    };
    paint(result);
    if(active)timer = setTimeout(run, 1200);
  }
  function entry(){
    const b=el("button","btn primary","本机交互控制台");
    b.id="open-voice-console";b.onclick=openConsole;
    return b;
  }
  registerPanel("interaction", open);
  return clear;
}
