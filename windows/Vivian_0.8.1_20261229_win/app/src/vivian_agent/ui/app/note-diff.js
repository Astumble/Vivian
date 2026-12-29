import {el, clear} from "./api.js";
function diffLines(before, after) {
  const a = before.split("\n");
  const b = after.split("\n");
  const lcs = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const rows = [];
  let i = 0, j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { rows.push([" ", a[i]]); i += 1; j += 1; }
    else if (lcs[i + 1][j] >= lcs[i][j + 1]) { rows.push(["-", a[i]]); i += 1; }
    else { rows.push(["+", b[j]]); j += 1; }
  }
  while (i < a.length) { rows.push(["-", a[i]]); i += 1; }
  while (j < b.length) { rows.push(["+", b[j]]); j += 1; }
  return rows;
}

export function showDiff(changes) {
  const panel = document.getElementById("inline-diff");
  const body = document.getElementById("diff-body");
  clear(body);
  let added = 0, removed = 0;
  changes.forEach(([tab, before, after]) => {
    body.appendChild(el("div", "diff-file", "." + (tab === "task" ? "task.md" : tab === "context" ? "context.md" : "log.md")));
    diffLines(before, after).forEach(([sign, text]) => {
      if (sign === "+") added += 1;
      if (sign === "-") removed += 1;
      if (sign === " " && text === "") return;
      body.appendChild(el("div", "diff-line " + (sign === "+" ? "add" : sign === "-" ? "del" : ""), sign + " " + text));
    });
  });
  document.getElementById("diff-summary").textContent = "外部改动：+" + added + " / -" + removed;
  panel.classList.add("on");
}

