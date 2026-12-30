import { $, el } from "./dom.js";

const help = $("#metricHelp");

function closeHelp() {
  help.close();
  $("#helpText").textContent = "";
  $("#helpTitle").textContent = "";
}

function addHelp(heading, explanation) {
  const title = heading.textContent;
  const button = el("button", "ⓘ");
  button.type = "button";
  button.className = "du-btn du-btn-ghost du-btn-circle du-btn-sm text-base text-slate-500";
  button.setAttribute("aria-label", title + "说明");
  button.setAttribute("aria-haspopup", "dialog");
  button.onclick = () => {
    $("#helpTitle").textContent = title;
    $("#helpText").textContent = explanation;
    help.showModal();
  };
  heading.classList.add("flex", "items-center", "justify-between", "gap-1");
  heading.append(button);
}

const exposure = "卡片至少一半可见满 1 秒，或有主动操作，即计曝光。同页同场只计一次。";

const clickRate = "打开原文或报名入口的曝光次数 ÷ 总曝光次数。重复点击只计一次。";

addHelp(
  $("#retention").previousElementSibling,
  "留存率 = 首访后第 N 天回访人数 ÷ 首访人数。按回访日筛选，只统计已结束的自然日。",
);

addHelp($("#activities").previousElementSibling, exposure + "点击率为" + clickRate);

addHelp(
  $("#paths").previousElementSibling,
  "每次会话展示前六步，连续相同操作合并。间隔超过 30 分钟另计一次会话。",
);

addHelp(
  $("#funnel").previousElementSibling,
  "报名点击只代表打开入口。按首次点击前的行为分组，可重叠。完整路径按顺序统计，查看、收藏和报名须为同一场活动。",
);

addHelp(
  $("#skill").previousElementSibling,
  "文件请求含直接访问和自动工具，只统计成功响应，无法确认安装结果。",
);
export { closeHelp, addHelp, exposure, clickRate };
