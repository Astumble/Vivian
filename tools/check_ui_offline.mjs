/**
 * tools/check_ui_offline.mjs：前端"零外部资源"与结构自检（M7 验收 8 的可复现命令）。
 *
 * 检查项：
 *   1) ui/ 下任何文件不得出现 http(s)://、CDN 域名、远程字体；
 *   2) 所有 fetch/api() 请求路径必须是以 /api/ 开头的相对路径；
 *   3) <script src> / <link href> 只能指向本服务；
 *   4) JS 里 document.getElementById 引用的 id 必须在 index.html 存在；
 *   5) import 的相对模块必须存在。
 *
 * 用法（本机无 PATH 上的 node 时用工作副本自带的 Node）：
 *   node tools/check_ui_offline.mjs
 * 退出码 0 = 全部通过；1 = 有问题（逐条打印）。
 */

import { readFileSync, existsSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";

const root = resolve(process.cwd(), "vivian_agent", "ui");
const appDir = join(root, "app");
const html = readFileSync(join(root, "index.html"), "utf8");
const css = readFileSync(join(root, "app.css"), "utf8");
const jsFiles = readdirSync(appDir).filter((name) => name.endsWith(".js")).sort();
let problems = 0;

function fail(message) {
  console.log("FAIL " + message);
  problems += 1;
}

const ids = new Set([...html.matchAll(/id="([A-Za-z0-9_-]+)"/g)].map((match) => match[1]));
for (const file of jsFiles) {
  const code = readFileSync(join(appDir, file), "utf8");
  for (const match of code.matchAll(/getElementById\("([A-Za-z0-9_-]+)"\)/g)) {
    if (!ids.has(match[1])) fail(file + " 引用了 index.html 里不存在的 id: " + match[1]);
  }
  for (const match of code.matchAll(/from\s+"(\.\/[a-z0-9-]+\.js)"/g)) {
    if (!existsSync(resolve(appDir, match[1]))) fail(file + " import 了不存在的模块: " + match[1]);
  }
  for (const match of code.matchAll(/(?:fetch|api)\("([^"]+)"/g)) {
    if (!match[1].startsWith("/api/") && !match[1].startsWith("/app/")) fail(file + " 请求了非相对路径: " + match[1]);
  }
}
for (const match of html.matchAll(/(?:src|href)="([^"]+)"/g)) {
  if (!match[1].startsWith("/")) fail("index.html 引用了非本机资源: " + match[1]);
}
const all = [html, css, ...jsFiles.map((file) => readFileSync(join(appDir, file), "utf8"))].join("\n");
for (const match of all.matchAll(/https?:\/\/|cdn\.|unpkg|jsdelivr|fonts\.googleapis|fonts\.gstatic/g)) {
  fail("出现外部地址标记: " + match[0]);
}
const fetchCount = [...all.matchAll(/fetch\(/g)].length;
const apiCount = [...all.matchAll(/\/api\//g)].length;
console.log("检查文件: index.html + app.css + " + jsFiles.length + " 个 ES module");
console.log("相对 API 路径出现次数: " + apiCount + "；fetch( 调用次数: " + fetchCount);
console.log(problems === 0 ? "RESULT: OK（无外部资源；id/import/请求路径全部通过）" : "RESULT: " + problems + " 个问题");
process.exit(problems === 0 ? 0 : 1);
