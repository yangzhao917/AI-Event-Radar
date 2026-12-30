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
  registrationRequest++;
  registrationOffset = 0;
  $("#registrationPage").parentElement.hidden = true;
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
    throw Error("请使用管理员账号登录");
  }
  const data = await response.json().catch(() => ({}));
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
let registrationOffset = 0, registrationRequest = 0;
async function registrations(offset) {
  const token = ++registrationRequest;
  const data = await api("registrations?offset=" + offset);
  if (token !== registrationRequest) return;
  registrationOffset = data.offset;
  cards("#registrationCount", [
    ["累计注册", data.total],
    ["今日新增", data.today],
  ]);
  table("#registrationList", ["注册时间", "手机尾号", "账号类型"],
    data.items.map((item) => [item.registered, item.suffix, item.role === "admin" ? "管理员" : "普通用户"]));
  $("#registrationPage").textContent = "第 " + (offset / 20 + 1) + " 页";
  $("#prevUsers").disabled = !offset;
  $("#nextUsers").disabled = !data.hasMore;
  $("#registrationPage").parentElement.hidden = !offset && !data.hasMore;
}
$("#prevUsers").onclick = run(() => registrations(registrationOffset - 20));
$("#nextUsers").onclick = run(() => registrations(registrationOffset + 20));
$("#logout").onclick = run(async () => {
  await api("logout", {});
  reset();
  try {
    localStorage.setItem("radarBookmarksChanged", crypto.randomUUID());
  } finally {
    location.replace("/");
  }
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
  if (!items.length) a.append(el("p", "暂无记录"));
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
  const host = $(id);
  host.classList.add("report-table");
  if (!rows.length) {
    host.replaceChildren(el("p", "暂无记录"));
    return;
  }
  const table = el("table");
  table.className = "du-table du-table-sm du-table-zebra";
  if (head.length >= 4) table.classList.add("wide-report");
  const header = table.createTHead().insertRow();
  for (const label of head) {
    const cell = el("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    values.forEach((value, index) => {
      const cell = row.insertCell();
      cell.textContent = value;
      if (index && head.length >= 4) {
        const label = el("span", head[index]);
        label.className = "metric-label";
        label.setAttribute("aria-hidden", "true");
        cell.prepend(label);
      }
    });
  }
  host.replaceChildren(table);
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
function showTrend(points, range) {
  const chart = $("#trend");
  const previous = chart.dataset.period === range
    ? chart.querySelector('[aria-pressed="true"]:not(:last-child)')?.value
    : null;
  chart.dataset.period = range;
  // Today's hourly series includes empty buckets through midnight.
  if (range === "today") {
    const hour = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Shanghai", hour: "2-digit", hourCycle: "h23",
    }).format(new Date());
    points = points.slice(0, Number(hour) + 1);
  }
  const max = Math.max(1, ...points.map((x) => x.pv));
  const bars = points.map((point, index) => {
    const bar = el("button");
    bar.type = "button";
    bar.value = point.label;
    bar.className = "flex flex-col items-center flex-1 min-w-13 gap-2 rounded-lg py-2 text-xs text-slate-600 tabular-nums hover:bg-base-200 aria-pressed:bg-violet-100 aria-pressed:text-violet-800 focus-visible:outline-offset-[-2px]";
    bar.setAttribute("aria-label", point.label + "，浏览量 " + format(point.pv) +
      "，独立访客 " + visitors(point));
    const pair = el("span");
    pair.className = "flex gap-1 justify-center h-24 [&_progress]:[writing-mode:vertical-lr] [&_progress]:rotate-180 [&_progress]:h-24 [&_progress]:w-2";
    pair.setAttribute("aria-hidden", "true");
    const uv = meter(point.uv, max);
    uv.classList.replace("du-progress-primary", "du-progress-accent");
    pair.append(meter(point.pv, max), uv);
    bar.append(pair, el("span", point.label));
    bar.onclick = () => select(index);
    bar.onkeydown = (event) => {
      const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: bars.length - 1 }[event.key];
      if (next == null) return;
      event.preventDefault();
      if (bars[next]) {
        bars[next].focus({ preventScroll: true });
        select(next);
      }
    };
    return bar;
  });
  function select(index) {
    const point = points[index];
    bars.forEach((button, i) => button.setAttribute("aria-pressed", i === index));
    const label = range === "today" ? "今日 " : range === "yesterday" ? "昨日 " : "";
    $("#trendTime").textContent = label + point.label;
    $("#trendPv").textContent = format(point.pv);
    $("#trendUvLabel").textContent = point.legacy_uv ? "估算访客 UV" : "独立访客 UV";
    $("#trendUv").textContent = visitors(point);
    const rect = bars[index].getBoundingClientRect();
    const viewport = chart.getBoundingClientRect();
    if (rect.left < viewport.left || rect.right > viewport.right)
      chart.scrollLeft += rect.left - viewport.left - (viewport.width - rect.width) / 2;
  }
  chart.replaceChildren(...bars);
  if (!bars.length) {
    $("#trendTime").textContent = "暂无数据";
    $("#trendPv").textContent = $("#trendUv").textContent = "—";
    return;
  }
  const selected = points.findIndex((point) => point.label === previous);
  select(selected < 0 ? bars.length - 1 : selected);
}

function duration(ms) {
  return ms == null ? "—" : ms + " ms";
}
async function load() {
  const token = ++sequence;
  const d = await api("stats?period=" + period);
  if (token !== sequence) return;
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
  showTrend(d.trend, period);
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
    " 次。按峰谷价估算，仅含已返回用量的调用，以账单为准。";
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
const links = document.querySelectorAll("#adminNav a");
function showSection() {
  const users = location.hash === "#users";
  $("#dashboard").hidden = users;
  $("#userPanel").hidden = !users;
  for (const link of links) {
    const active = link.hash === (users ? "#users" : "#stats");
    link.classList.toggle("du-tab-active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  return users ? registrations(registrationOffset) : load();
}
$("#reload").onclick = run(load);
$("#reloadUsers").onclick = run(() => registrations(registrationOffset));
window.addEventListener("hashchange", run(async () => {
  if (!$("#adminNav").hidden) await showSection();
}));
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
