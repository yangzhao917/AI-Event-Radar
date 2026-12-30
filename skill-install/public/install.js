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
      window.radarMetrics?.track(
        button === "#copy" ? "skill_copy" : "skill_cli",
      );
    } catch {
      const range = document.createRange();
      range.selectNodeContents(source);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = "自动复制失败。已选中指令，请手动复制。";
    }
  };
}
enableCopy(
  "#copy",
  promptBox,
  "#status",
  "安装指令已复制。粘贴到 AI 助手的对话框，发送后按提示确认安装。",
);
enableCopy(
  "#copy-cli",
  document.querySelector("code"),
  "#cli-status",
  "已复制。请在终端或 Agent 中执行。",
);

for (const [element, kind] of [
  [codex, "skill_codex"],
  [document.querySelector("a[download]"), "skill_zip"],
  [document.querySelector('a[href="SKILL.md"]'), "skill_read"],
]) {
  element.addEventListener("click", () => window.radarMetrics?.track(kind));
  element.addEventListener("auxclick", (e) => {
    if (e.button === 1) window.radarMetrics?.track(kind);
  });
}
