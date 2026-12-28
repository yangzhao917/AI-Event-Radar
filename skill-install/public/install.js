"use strict";
const promptBox = document.querySelector("#prompt");
const instruction = promptBox.textContent.trim();
const codex = document.querySelector("#codex");
codex.href = "codex://threads/new?prompt=" + encodeURIComponent(instruction);
codex.hidden = false;
function enableCopy(button, source, result, message) {
  document.querySelector(button).onclick = async () => {
    const status = document.querySelector(result);
    try {
      await navigator.clipboard.writeText(source.textContent.trim());
      status.textContent = message;
    } catch {
      const range = document.createRange();
      range.selectNodeContents(source);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = "浏览器未允许自动复制。请手动复制选中的指令。";
    }
  };
}
enableCopy(
  "#copy",
  promptBox,
  "#status",
  "已复制。粘贴到 Agent 对话中并发送，按提示确认安装。",
);
enableCopy(
  "#copy-cli",
  document.querySelector("code"),
  "#cli-status",
  "已复制。请在终端或 Agent 中执行。",
);
