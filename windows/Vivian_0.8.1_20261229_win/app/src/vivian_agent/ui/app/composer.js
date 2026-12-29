// 输入法候选确认不能触发发送。部分 WebEngine 版本只提供 beforeinput。
export function bindComposer(input, send) {
  let composing = false, shift = false, width = 0;
  const fit = () => {
    if (!input.clientWidth) return;
    input.style.height = "auto";
    input.style.height = (input.scrollHeight + input.offsetHeight - input.clientHeight) + "px";
    input.style.overflowY = input.scrollHeight > input.clientHeight ? "auto" : "hidden";
  };
  input.rows = 1;
  input.addEventListener("input", fit);
  input.addEventListener("focus", fit);
  input.addEventListener("compositionstart", () => { composing = true; });
  input.addEventListener("compositionend", () => { composing = false; });
  input.addEventListener("blur", () => { composing = shift = false; });
  input.addEventListener("keydown", e => {
    shift = e.shiftKey;
    if (shift || composing || e.isComposing || e.keyCode === 229) return;
    if (e.key !== "Enter" && e.code !== "NumpadEnter" && e.keyCode !== 13) return;
    if (document.documentElement.dataset.send==="ctrl" && !e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    if (!e.repeat) send();
  });
  input.addEventListener("keyup", () => { shift = false; });
  input.addEventListener("beforeinput", e => {
    if (shift || composing || e.isComposing || !e.cancelable || document.documentElement.dataset.send==="ctrl") return;
    if (["insertLineBreak","insertParagraph"].includes(e.inputType)) {
      e.preventDefault();
      send();
    }
  });
  new ResizeObserver(() => {
    if (width !== input.clientWidth) { width = input.clientWidth; fit(); }
  }).observe(input);
  window.addEventListener("resize", fit);
  fit();
}

export function setDraft(input, value) {
  input.value = value;
  input.dispatchEvent(new Event("input"));
}
