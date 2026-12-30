const $ = (s) => document.querySelector(s);
const el = (tag, text) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  return n;
};
const format = (n) => Number(n).toLocaleString("zh-CN");
let period = "today",
  sequence = 0;
function reset() {
  sequence++;
  $("#dashboard").hidden = $("#logout").hidden = true;
  for (const id of [
    "cards",
    "trend",
    "ranks",
    "models",
    "pricing",
    "performance",
    "recent",
    "routes",
    "stamp",
    "coverage",
    "engagement",
    "depthNote",
    "funnel",
    "beforeSignup",
    "signupSummary",
    "orderedSteps",
    "retention",
    "paths",
    "skill",
    "files",
    "activities",
  ])
    $("#" + id).replaceChildren();
  $("#login").hidden = false;
  $("form").reset();
}
async function api(name, body) {
  const response = await fetch(
    "/api/admin/" + name,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  if (response.status === 401) {
    reset();
    throw Error("请登录后查看统计");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok && data.retryAfter) {
    countdown(data.retryAfter);
    $("#message").textContent = data.error;
    $("#code").focus();
    return data;
  }
  if (!response.ok)
    throw Error(
      data.error ||
        (response.status === 429
          ? "请求过于频繁，请稍后再试"
          : "暂时无法连接，请重试"),
    );
  return data;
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
$("#send").onclick = run(async () => {
  const phone = $("#phone"),
    btn = $("#send");
  if (!phone.reportValidity()) return;
  btn.disabled = true;
  try {
    const sent = await api("send", { phone: phone.value });
    if (sent.retryAfter) return;
  } catch (err) {
    btn.disabled = false;
    throw err;
  }
  $("#message").textContent = "已授权号码将收到验证码，5 分钟内有效。";
  $("#code").focus();
  countdown(60);
});
let resendTimer;
function countdown(seconds) {
  const btn = $("#send");
  btn.disabled = true;
  clearInterval(resendTimer);
  const until = Date.now() + seconds * 1000;
  try {
    sessionStorage.setItem("radarResend", String(until));
  } catch {}
  btn.textContent = seconds + " 秒后重发";
  resendTimer = setInterval(() => {
    seconds = Math.max(0, Math.ceil((until - Date.now()) / 1000));
    btn.textContent = seconds ? seconds + " 秒后重发" : "重新发送";
    if (!seconds) {
      btn.disabled = false;
      clearInterval(resendTimer);
    }
  }, 1000);
}
try {
  const rest = Math.ceil(
    (Number(sessionStorage.getItem("radarResend")) - Date.now()) / 1000,
  );
  if (rest > 0 && rest <= 60) countdown(rest);
} catch {}
$("form").onsubmit = run(async () => {
  const button = $(".primary");
  button.disabled = true;
  try {
    await api("login", { phone: $("#phone").value, code: $("#code").value });
    $("form").reset();
    await load();
  } finally {
    button.disabled = false;
  }
});
$("#logout").onclick = run(async () => {
  await api("logout", {});
  reset();
});
function cards(id, data) {
  $(id).replaceChildren(
    ...data.map(([label, value]) => {
      const a = el("article");
      a.append(
        el("small", label),
        el("strong", typeof value === "number" ? format(value) : value),
      );
      return a;
    }),
  );
}
function meter(n, max) {
  const m = el("progress");
  m.className = "du-progress du-progress-primary w-full";
  m.max = Math.max(1, max);
  m.value = n;
  return m;
}
function rank(name, items) {
  const a = el("article");
  a.append(el("h3", name));
  if (!items.length) a.append(el("p", "这段时间暂无记录"));
  for (const x of items) {
    const line = el("div");
    line.className = "rank flex gap-3 justify-between [&_span]:truncate";
    line.title = x.label;
    line.append(el("span", x.label), el("b", format(x.n)));
    a.append(line, meter(x.n, items[0].n));
  }
  return a;
}
function table(id, head, rows) {
  const table = el("table");
  table.className = "du-table du-table-sm du-table-zebra [&_th]:whitespace-nowrap [&_td]:max-w-sm [&_td]:wrap-anywhere";
  for (const [i, values] of [head, ...rows].entries()) {
    const row = el("tr");
    row.append(...values.map((x) => el(i ? "td" : "th", x)));
    table.append(row);
  }
  $(id).replaceChildren(rows.length ? table : el("p", "这段时间暂无记录"));
}
function rate(n, total) {
  return total ? ((100 * n) / total).toFixed(1) + "%" : "—";
}
function showBehavior(d) {
  const b = d.behavior,
    e = b.engagement;
  cards("#engagement", [
    ["活动曝光", d.impressions],
    ["活动点击率", rate(b.clicks, d.impressions)],
    ["收藏 / 取消", format(d.saves) + " / " + format(d.unsaves)],
    ["无结果搜索", d.empty_searches + " / " + d.measured_searches],
    ["平均活跃停留", e.measured ? e.avg_seconds + " 秒" : "—"],
    ["平均滚动深度", e.measured ? e.avg_depth + "%" : "—"],
  ]);
  $("#depthNote").textContent =
    "已回传进度的 " +
    e.measured +
    " 次首页浏览中，" +
    e.half +
    " 次滚动过半，" +
    e.bottom +
    " 次到达 90%。仅统计前台活跃时间，连续 60 秒无操作后暂停。";
  const f = b.funnel;
  $("#signupSummary").textContent =
    "首次点击报名前，" +
    f.without_save +
    " 人未收藏该活动，其中 " +
    f.direct +
    " 人没有搜索或查看原文，直接点击报名。";
  table(
    "#beforeSignup",
    ["报名前的行为", "访客数"],
    [
      ["搜索或筛选过", f.after_search],
      ["查看过该场原文", f.after_open],
      ["收藏过该场", f.after_save],
      ["未收藏该场", f.without_save],
    ],
  );
  function stages(selector, steps) {
    $(selector).replaceChildren(
      ...steps.map(([name, n], i) => {
        const row = el("div");
        row.className = "stage grid gap-1 mb-3";
        row.append(
          el("span", name),
          meter(n, steps[0][1]),
          el("b", format(n)),
          el("small", i ? rate(n, steps[i - 1][1]) : "上步转化"),
        );
        return row;
      }),
    );
  }
  stages("#funnel", [
    ["访问", f.visits],
    ["报名点击", f.signups],
  ]);
  stages("#orderedSteps", [
    ["访问", b.funnel.visits],
    ["搜索或筛选", b.funnel.searches],
    ["查看原文", b.funnel.opens],
    ["收藏", b.funnel.saves],
    ["报名点击", f.full_path],
  ]);
  table(
    "#retention",
    ["回访日", "首访人数", "回访人数", "留存率"],
    b.retention.map((x) => [
      x.n === 1 ? "次日" : "第 " + x.n + " 天",
      x.eligible,
      x.returned,
      x.eligible ? rate(x.returned, x.eligible) : "待观察",
    ]),
  );
  table(
    "#paths",
    ["行为顺序", "会话数"],
    b.paths.map((x) => [x.label, x.n]),
  );
  table(
    "#skill",
    ["行为", "次数", "访客数"],
    b.skill.map((x) => [x.label, x.n, x.uv]),
  );
  $("#files").textContent =
    "服务器成功响应 ZIP " +
    b.downloads.zip +
    " 次，SKILL.md " +
    b.downloads.manifest +
    " 次，包含直接请求和自动工具。无法确认本地安装是否完成。";
  table(
    "#activities",
    ["活动", "曝光", "去重点击", "点击率", "收藏", "报名点击"],
    b.activities.map((x) => [
      x.label,
      x.impressions,
      x.clicks,
      rate(x.clicks, x.impressions),
      x.saves,
      x.joins,
    ]),
  );
}
function visitors(d) {
  const historical = d.legacy_uv || 0;
  const current = d.uv - historical;
  return current && historical
    ? Math.max(current, historical) + "–" + d.uv
    : format(d.uv);
}
function duration(ms) {
  return ms == null ? "—" : ms + " ms";
}
async function load() {
  const token = ++sequence;
  const d = await api("stats?period=" + period);
  if (token !== sequence) return;
  $("#login").hidden = true;
  $("#dashboard").hidden = $("#logout").hidden = false;
  $("#stamp").textContent = d.start + " 至 " + d.end + " · 北京时间";
  document
    .querySelectorAll(".periods button")
    .forEach((btn) => btn.setAttribute("aria-pressed", btn.value === period));
  $("#coverage").textContent = d.legacy_pv
    ? "含旧日志估算的 " +
      d.legacy_pv +
      " 次浏览、" +
      d.legacy_uv +
      " 个访客标识。旧日志按 IP 和浏览器信息去重，并要求首页打开后 90 秒内成功加载活动数据。2026 年 12 月 29 日 02:27 切换后，本时段另有 " +
      (d.uv - d.legacy_uv) +
      " 个匿名浏览器。两段无法精确去重，区间按完全重叠至完全不重叠计算。搜索、点击、模型用量及耗时仅统计切换后数据。"
    : "";
  cards("#cards", [
    ["浏览量 PV", d.pv],
    [d.legacy_pv ? "估算访客 UV" : "独立访客 UV", visitors(d)],
    ["搜索与筛选", d.searches],
    ["查看活动", d.opens],
    ["报名点击", d.signups],
  ]);
  const max = Math.max(...d.trend.map((x) => x.pv));
  $("#trend").replaceChildren(
    ...d.trend.map((x, i) => {
      const bar = el("div"),
        pair = el("div");
      bar.className = "bar min-w-14 text-center grow space-y-2 [&_progress:last-child]:du-progress-accent";
      pair.className = "flex gap-1 justify-center h-24 [&_progress]:[writing-mode:vertical-lr] [&_progress]:rotate-180 [&_progress]:h-24 [&_progress]:w-2";
      bar.title = x.label + " · PV " + x.pv + " · UV " + visitors(x);
      pair.append(meter(x.pv, max), meter(x.uv, max));
      bar.append(
        pair,
        el("small", i % Math.ceil(d.trend.length / 8) === 0 ? x.label : "　"),
      );
      return bar;
    }),
  );
  showBehavior(d);
  $("#ranks").replaceChildren(
    ...[
      ["访问来源 · 浏览量", "sources"],
      ["搜索方式", "modes"],
      ["无结果搜索标签", "misses"],
      ["收藏最多", "favorites"],
      ["热门活动", "events"],
      ["热门报名入口", "joins"],
      ["搜索城市", "cities"],
      ["热门关键词", "words"],
      ["热门筛选条件", "filters"],
      ["访客所在国家或地区", "regions"],
      ["访问设备", "devices"],
    ].map(([title, key]) => rank(title, d[key] || d.behavior[key])),
  );
  cards("#models", [
    ["搜索调用", d.chats],
    ["去重复核", d.calls - d.chats],
    ["输入 Token", d.prompt],
    ["输出 Token", d.completion],
    ["预估费用", "¥" + d.cost.toFixed(5)],
  ]);
  $("#pricing").textContent =
    "DeepSeek 1017 · 命中缓存 " +
    format(d.cached) +
    " Token · 失败 " +
    d.ai_errors +
    " 次 · 未返回用量 " +
    d.unpriced +
    " 次。按峰谷公开价估算，未返回用量的调用不计入，实际费用以账单为准。";
  cards("#performance", [
    ["总请求", d.requests],
    [
      "错误率（4xx / 5xx）",
      (d.requests ? (100 * d.errors) / d.requests : 0).toFixed(2) + "%",
    ],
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
      period = b.value;
      await load();
    })),
);
$("#reload").onclick = run(load);
window.addEventListener(
  "pageshow",
  run(async () => {
    reset();
    if ((await api("session")).authenticated) await load();
  }),
);
window.addEventListener("pagehide", reset);
