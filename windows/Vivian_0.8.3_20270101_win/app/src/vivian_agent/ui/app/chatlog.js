/**
 * chatlog.js：把 log.md 里由 note_runs.py 追加的对话块解析回 UI 消息（B2）。
 *
 * 为什么需要它：md 是唯一真相（R3），刷新/重开应用后“对话”页签不能是空的；
 * 这里只读 log.md，不引入第二份存储。
 */

/**
 * 解析 log.md 中的对话块。
 *
 * 服务端写入格式（见 note_runs.py）：
 *   ## [对话 2026-...] 真实回合
 *
 *   **用户**：...
 *
 *   **agent**：...
 *
 *   - tokens: ...
 *
 * 返回：[{ role: "user"|"agent", text }]
 */
export function parseConversationLog(text) {
  const source = String(text || "");
  const messages = [];
  const blocks = source.split(/^## \[对话/m).slice(1);
  blocks.forEach((block) => {
    const match = block.match(/\*\*用户\*\*：([\s\S]*?)\n\n\*\*agent\*\*：([\s\S]*?)(?:\n- tokens:|\n## (?:编排报告|\[操作|\[flow )|$)/);
    if (!match) return;
    const run = block.split("\n",1)[0].match(/ · #([a-z0-9-]+)$/)?.[1];
    const user = match[1].trim();
    const [answer, meta] = match[2].split(/\n- 模型: (?=[^\n]+\s*$)/);
    const agent = answer.trim();
    if (user) messages.push({ role: "user", text: user });
    if (agent) messages.push({ role: "agent", text: agent, run, meta: meta?.trim() });
  });
  return messages;
}
