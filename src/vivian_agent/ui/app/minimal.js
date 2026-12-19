import { el } from "./api.js";

export function isMinimal(id) {
  return id === "minimal" || id === "minimal_demo";
}

export function minimalHint(id, area) {
  const folder = area ? "agent_workspaces/" + area : "agent_workspace";
  return id === "minimal_demo"
    ? "离线演示只列出 " + folder + " 中的文件，不调用模型。"
    : "优先使用「模型设置」中启用的模型，否则使用 Minimal 原配置。文件工具仅访问本项目的 " + folder + "。";
}

export function confirmMinimal(title, followAuto, area) {
  const folder = area ? "agent_workspaces/" + area : "agent_workspace";
  const dialog = el("dialog", "minimal-consent");
  dialog.setAttribute("aria-labelledby", "minimal-confirm-title");
  const heading = el("h2", "", "发送给 Minimal Agent？");
  heading.id = "minimal-confirm-title";
  const cancel = el("button", "btn", "取消");
  const send = el("button", "btn primary", "确认发送");
  const actions = el("div", "row end");
  actions.append(cancel, send);
  const target = document.getElementById("model-settings")?.dataset.destination || "Minimal 原配置中的模型";
  dialog.append(heading, el("p", "", "将向 " + target + " 发送「" + title +
    "」的任务、上下文、本次消息、近期对话和工具结果，可能产生费用。"),
    el("p", "", "允许智能体读取、新建和修改当前项目 " + folder + " 文件夹中的文件。"));
  if (followAuto) dialog.append(el("p", "warn", "已开启自动流转，下游笔记也会使用此模型和各自工作区的文件工具。"));
  dialog.append(actions);
  document.body.append(dialog);
  cancel.onclick = () => dialog.close("cancel");
  send.onclick = () => dialog.close("send");
  return new Promise(resolve => {
    dialog.onclose = () => {
      dialog.remove();
      resolve(dialog.returnValue === "send");
    };
    dialog.showModal();
  });
}

export function minimalWelcome(id) {
  const demo = id === "minimal_demo";
  const panel = el("div", "minimal-welcome");
  panel.append(el("span", "minimal-caption", demo ? "MINIMAL AGENT  /  DEMO" : "MINIMAL AGENT  /  CHAT"),
    el("h2", "", demo ? "试试本地文件工具" : "想让智能体做什么？"),
    el("p", "muted", demo ? "发送任意消息即可查看当前目录。切换到模型对话后可以提问和编辑文件。"
      : "这篇笔记有独立的对话。你可以在「任务」和「上下文」里补充要求。"));
  const examples = demo ? ["看看目录"] : ["列出当前目录的文件", "解释一下智能体如何调用工具",
    "新建一份学习计划，保存为 plan.md"];
  for (const text of examples) {
    const button = el("button", "btn", text);
    button.type = "button";
    button.onclick = () => {
      const input = document.getElementById("chat-input");
      if (!input.value.trim()) input.value = text;
      input.focus();
    };
    panel.append(button);
  }
  return panel;
}
