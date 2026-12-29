/**
 * palette.js：Ctrl+K 命令面板（键盘优先，U5）。
 *
 * 命令表由 main.js 注册；这里只负责"过滤 / 上下选择 / Enter 执行 / Esc 关闭"。
 */

import { el } from "./api.js";

let commands = [];
let filtered = [];
let selected = 0;

export function setCommands(list) {
  commands = list;
}

export function isOpen() {
  return document.getElementById("palette").classList.contains("on");
}

export function openPalette() {
  const box = document.getElementById("palette");
  box.classList.add("on");
  const input = document.getElementById("palette-input");
  input.value = "";
  filtered = commands.slice();
  selected = 0;
  render();
  input.focus();
}

export function closePalette() {
  document.getElementById("palette").classList.remove("on");
}

function render() {
  const list = document.getElementById("palette-list");
  list.innerHTML = "";
  filtered.forEach((command, index) => {
    const item = el("li", index === selected ? "sel" : "");
    item.appendChild(el("span", null, command.label));
    item.appendChild(el("span", "k", command.keys || ""));
    item.onclick = () => run(command);
    list.appendChild(item);
  });
  if (!filtered.length) list.appendChild(el("li", "muted", "没有匹配的命令，试试 工作台 / 笔记 / 新建"));
}

function run(command) {
  closePalette();
  command.run();
}

export function initPalette() {
  const input = document.getElementById("palette-input");
  input.addEventListener("input", () => {
    const query = input.value.trim().toLowerCase();
    filtered = commands.filter((command) => command.label.toLowerCase().includes(query));
    selected = 0;
    render();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") { selected = Math.min(selected + 1, filtered.length - 1); render(); event.preventDefault(); }
    else if (event.key === "ArrowUp") { selected = Math.max(selected - 1, 0); render(); event.preventDefault(); }
    else if (event.key === "Enter" && filtered[selected]) run(filtered[selected]);
    else if (event.key === "Escape") closePalette();
  });
  document.getElementById("palette").addEventListener("mousedown", (event) => {
    if (event.target.id === "palette") closePalette();
  });
}
