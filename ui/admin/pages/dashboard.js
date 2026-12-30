import { bindReportTabs, restoreSelection, updateSelection } from "../components/report-tabs.js";
import { closeHelp } from "../components/help.js";
import { adminState } from "../stores/dashboard.js";
import { $, format } from "../components/dom.js";
import { createAdminApi } from "../api/admin.js";
import {
  cards,
  table,
  visitors,
  showTrend,
  showBehavior,
  rank,
  duration,
} from "../components/report.js";

bindReportTabs();
const api = createAdminApi(reset);
function reset() {
  closeHelp();
  adminState.sequence++;
  adminState.loadedPeriod = null;
  $("#reportLoading").hidden = true;
  $("#reload").disabled = false;
  $(".breakdown").open = false;
  $("#dashboard").hidden = $("#userPanel").hidden = true;
  $("#adminNav").hidden = $("#logout").hidden = true;
  for (const id of [
    "registrationList",
    "registrationPage",
    "registrationCount",
    "cards",
    "trend",
    "trendTime",
    "trendPv",
    "trendUv",
    "activityRanks",
    "searchRanks",
    "visitorsRanks",
    "models",
    "performance",
    "recent",
    "routes",
    "stamp",
    "activityMetrics",
    "searchMetrics",
    "visitorsMetrics",
    "funnel",
    "beforeSignup",
    "orderedSteps",
    "retention",
    "paths",
    "skill",
    "activities",
  ])
    $("#" + id).replaceChildren();
  $("#login").hidden = false;
  adminState.registrationRequest++;
  adminState.registrationOffset = 0;
  $("#registrationPage").parentElement.hidden = true;
}

function run(fn) {
  return async (e) => {
    e?.preventDefault();
    $("#notice").hidden = true;
    try {
      await fn(e);
    } catch (err) {
      $("#notice").textContent = err.message;
      $("#notice").hidden = false;
    }
  };
}

async function registrations(offset) {
  const token = ++adminState.registrationRequest;
  const data = await api("registrations?offset=" + offset);
  if (token !== adminState.registrationRequest) return;
  adminState.registrationOffset = data.offset;
  cards("#registrationCount", [
    ["累计注册", data.total],
    ["今日新增", data.today],
  ]);
  table(
    "#registrationList",
    ["注册时间", "手机尾号", "账号类型"],
    data.items.map((item) => [
      item.registered,
      item.suffix,
      item.role === "admin" ? "管理员" : "普通用户",
    ]),
  );
  $("#registrationPage").textContent = "第 " + (offset / 20 + 1) + " 页";
  $("#prevUsers").disabled = !offset;
  $("#nextUsers").disabled = !data.hasMore;
  $("#registrationPage").parentElement.hidden = !offset && !data.hasMore;
}

$("#prevUsers").onclick = run(() => registrations(adminState.registrationOffset - 20));

$("#nextUsers").onclick = run(() => registrations(adminState.registrationOffset + 20));

$("#logout").onclick = run(async () => {
  await api("logout", {});
  reset();
  try {
    localStorage.setItem("radarBookmarksChanged", crypto.randomUUID());
  } finally {
    location.replace("/");
  }
});

async function load() {
  const token = ++adminState.sequence;
  const period = adminState.period;
  $("#reload").disabled = true;
  $("#reportLoading").hidden = adminState.loadedPeriod === period;

  updateSelection();
  try {
    const data = await api("stats?period=" + period);
    if (token !== adminState.sequence) return;
    renderReport(data);
    adminState.loadedPeriod = period;
    updateSelection();
  } catch (error) {
    if (token !== adminState.sequence) return;
    if (adminState.loadedPeriod) {
      adminState.period = adminState.loadedPeriod;
      updateSelection();
    }
    throw error;
  } finally {
    if (token === adminState.sequence) {
      $("#reload").disabled = false;
      $("#reportLoading").hidden = true;
    }
  }
}

function renderReport(d) {
  $("#stamp").textContent = d.start + " 至 " + d.end + " · 北京时间";
  const historical = d.legacy_pv
    ? `含旧日志估算的 ${format(d.legacy_pv)} 次浏览和 ${format(d.legacy_uv)} 名访客。新旧访客无法跨期去重，区间表示完全重叠到完全不重叠的估算范围。旧日志不含行为路径。`
    : null;
  cards("#cards", [
    ["浏览量 PV", d.pv],
    [historical ? "估算访客 UV" : "独立访客 UV", visitors(d), historical],
    ["搜索与筛选", d.searches],
    ["查看活动", d.opens],
    ["报名点击", d.signups],
  ]);
  showTrend(d.trend, adminState.period);
  showBehavior(d);
  const rankings = {
    activity: [
      ["热门活动", "events"],
      ["收藏最多", "favorites"],
      ["热门报名入口", "joins"],
    ],
    search: [
      ["搜索方式", "modes"],
      ["搜索城市", "cities"],
      ["热门关键词", "words"],
      ["热门筛选条件", "filters"],
      ["无结果搜索标签", "misses"],
    ],
    visitors: [
      ["访问来源 · 浏览量", "sources"],
      ["访客所在国家或地区", "regions"],
      ["访问设备", "devices"],
    ],
  };
  for (const [group, entries] of Object.entries(rankings)) {
    $("#" + group + "Ranks").replaceChildren(
      ...entries.map(([title, key]) => rank(title, d[key] || d.behavior[key])),
    );
  }
  cards("#models", [
    ["搜索调用", d.chats],
    ["去重复核", d.calls - d.chats],
    ["输入 Token", d.prompt],
    ["输出 Token", d.completion],
    ["缓存命中 Token", d.cached],
    ["调用失败", d.ai_errors],
    ["未返回用量", d.unpriced],
    [
      "预估费用",
      "¥" + d.cost.toFixed(5),
      "按 DeepSeek 1017 的峰谷价估算，仅包含已返回用量的调用。实际费用以账单为准。",
    ],
  ]);
  cards("#performance", [
    ["总请求", d.requests],
    ["错误率（4xx / 5xx）", (d.requests ? (100 * d.errors) / d.requests : 0).toFixed(2) + "%"],
    ["服务错误", d.failures],
    ["触发限流", d.limited],
    ["平均耗时", duration(d.avg_ms)],
    ["P95 耗时", duration(d.p95)],
  ]);
  table(
    "#routes",
    ["路径", "请求", "错误", "平均耗时"],
    d.routes.map((x) => [x.route, x.n, x.errors, duration(x.ms)]),
  );
  table(
    "#recent",
    ["时间", "路径", "状态", "耗时"],
    d.recent.map((x) => [x.stamp, x.route, x.status, duration(x.ms)]),
  );
}

document.querySelectorAll(".periods button").forEach(
  (b) =>
    (b.onclick = run(async () => {
      if (
        adminState.period === b.value &&
        (adminState.loadedPeriod === b.value || $("#reload").disabled)
      )
        return;
      adminState.period = b.value;
      await load();
    })),
);

const links = document.querySelectorAll("#adminNav a");

function showSection() {
  closeHelp();
  const users = location.hash === "#users";
  $("#dashboard").hidden = users;
  $("#userPanel").hidden = !users;
  for (const link of links) {
    const active = link.hash === (users ? "#users" : "#stats");
    link.classList.toggle("du-tab-active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (users) return registrations(adminState.registrationOffset);
  restoreSelection();
  if (adminState.loadedPeriod !== adminState.period && !$("#reload").disabled) return load();
}

$("#reload").onclick = run(load);

$("#reloadUsers").onclick = run(() => registrations(adminState.registrationOffset));

window.addEventListener(
  "hashchange",
  run(async () => {
    if (!$("#adminNav").hidden) await showSection();
  }),
);

const checkSession = run(async () => {
  if (!(await api("session")).authenticated) return reset();
  if (!$("#adminNav").hidden) return;
  $("#login").hidden = true;
  $("#adminNav").hidden = $("#logout").hidden = false;
  bookmarkImports.resume()?.catch(() => {
    if (!$("#adminNav").hidden) {
      $("#notice").textContent = "本机收藏已保留，可返回前台重试合并。";
      $("#notice").hidden = false;
    }
  });
  await showSection();
});

window.addEventListener("pageshow", checkSession);

window.addEventListener("storage", (event) => {
  if (event.key === "radarBookmarksChanged") checkSession();
});

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) checkSession();
});

window.addEventListener("pagehide", reset);
export { reset };
