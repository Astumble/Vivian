export const style=`
#voice-console {padding:0;border:1px solid var(--line);border-radius:18px;background:var(--panel,#fff);color:var(--fg);width:min(1060px,96vw);height:min(810px,94vh);max-width:98vw;max-height:96vh;font:14px/1.55 "Microsoft YaHei UI",sans-serif;box-shadow:0 28px 88px #0e253236}
#voice-console::backdrop {background:#0b253b55}
#voice-console[open]{display:grid;grid-template-rows:auto auto minmax(0,1fr) auto}
#voice-console *, .ix-floating *{box-sizing:border-box}
#voice-console [hidden],.ix-floating[hidden],.ix-floating [hidden]{display:none!important}
#voice-console :is(header,footer,nav),#voice-console .ix-row,.ix-floating {display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#voice-console :is(header,footer){justify-content:space-between;padding:14px 20px;border-bottom:1px solid var(--line)}
#voice-console header strong {font-size:20px;letter-spacing:.02em}
#voice-console .ix-title{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
#voice-console nav {padding:9px 18px 0;gap:3px;overflow:auto;flex-wrap:nowrap;border-bottom:1px solid var(--line)}
#voice-console nav button{border:none;background:transparent;border-radius:0;padding:9px 13px 11px;color:var(--muted);border-bottom:3px solid transparent}
#voice-console nav button[aria-pressed=true]{border-color:var(--accent);color:var(--accent);font-weight:700}
#voice-console main{display:block;overflow:auto;padding:18px 20px;background:color-mix(in srgb,var(--accent) 4%,var(--panel));min-width:0;line-height:1.6}
#voice-console .ix-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(min(330px,100%),1fr));align-items:start}
#voice-console .ix-box {padding:17px 18px;border-radius:13px;border:1px solid var(--line);background:var(--panel);display:flex;flex-direction:column;gap:12px;min-width:0;overflow-wrap:anywhere}
#voice-console main>*+*,#voice-console .ix-stack>*+*{margin-top:14px}
#voice-console :is(p,h3){margin:0}
#voice-console h3{font-size:16px}
#voice-console p,#voice-console .ix-current,#voice-console footer{font-size:13px;color:var(--muted);overflow-wrap:anywhere}
#voice-console .ix-info{color:var(--accent)}
#voice-console .ix-on,#voice-console .ix-error{color:#bf493d;font-weight:600}
#voice-console button,.ix-floating button {font:inherit;font-size:13px;line-height:1.45;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--fg);padding:7px 12px;white-space:nowrap;cursor:pointer;max-width:100%}
#voice-console button.ix-main{background:var(--accent);border-color:var(--accent);color:white}
#voice-console button.ix-danger,.ix-floating button.ix-danger {background:#b33832;color:white;border-color:#b33832}
#voice-console button:hover:not(:disabled){box-shadow:0 0 0 2px var(--accent-weak);border-color:var(--accent)}
#voice-console button:disabled{opacity:.52;cursor:default}
#voice-console .ix-field{flex:1 1 120px;display:grid;gap:5px;font-size:13px;min-width:0}
#voice-console .ix-check{display:flex;align-items:center;gap:6px;cursor:pointer}
#voice-console :is(input,select,textarea){min-width:0;width:100%;padding:8px;border-radius:7px;font:inherit;border:1px solid var(--line);background:var(--panel);color:var(--fg);accent-color:var(--accent)}
#voice-console input[type=checkbox]{width:16px;height:16px;margin:0}
#voice-console :is(textarea,pre){user-select:text;white-space:pre-wrap;overflow-wrap:anywhere;resize:vertical}
#voice-console pre{font:12px/1.65 Consolas,"Microsoft YaHei UI",monospace;margin:0;border-radius:8px;background:var(--accent-weak);padding:10px 12px;overflow:auto;max-height:240px}
#voice-console footer{padding:10px 20px;border-top:1px solid var(--line);border-bottom:none}
#voice-console .ix-notice{flex:1;max-height:55px;overflow:auto;user-select:text}
#voice-console progress{width:100%;accent-color:var(--accent)}
#voice-console .ix-target {position:relative;width:100%;line-height:0}
#voice-console .ix-target img{width:100%;border:1px solid var(--line);border-radius:6px}
#voice-console .ix-pointer{position:absolute;outline:2px solid #ef6935;background:#ef69351a;pointer-events:none}
#voice-console .ix-pointer:after{content:"";position:absolute;left:50%;top:50%;width:12px;height:12px;border-radius:50%;background:#ef6935;box-shadow:0 0 0 4px #fff9;transform:translate(-50%,-50%)}
#voice-console .ix-split{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap}
.ix-floating{position:fixed;bottom:16px;right:20px;z-index:10000;padding:6px;background:var(--panel);border:1px solid var(--line);border-radius:12px;box-shadow:0 5px 24px #0003;box-sizing:border-box;max-width:calc(100vw - 40px)}
.ix-floating .ix-progress{color:var(--accent);font-size:13px;font-weight:600;font-variant-numeric:tabular-nums;padding:0 8px}
.ix-floating.ix-watching{justify-content:center}
.ix-floating.ix-watching #ix-return{background:var(--accent-weak);color:var(--accent)}
#view-interaction.ix-viewing{position:relative;overflow:hidden}
#view-interaction.ix-viewing .stage-tools{display:none}
#view-interaction.ix-viewing iframe{position:absolute;left:0;top:0;width:100%;height:100%;border:0}
#view-interaction.ix-closeup iframe{
  left:50%;top:-9%;width:min(max(100%,105vh),1300px);height:min(150%,1400px);
  transform:translateX(-50%) scale(1.35);transform-origin:50% 0;
}
@media(max-width:680px){#voice-console :is(header,footer,main){padding:10px}#voice-console .ix-box{padding:12px}#voice-console button{padding:6px 8px}#voice-console nav{padding:0 8px}#voice-console .ix-grid{grid-template-columns:minmax(0,1fr)}}
`;
