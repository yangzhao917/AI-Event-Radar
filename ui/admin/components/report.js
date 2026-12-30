import { $, el, format } from "./dom.js";
import { addHelp, exposure, clickRate } from "./help.js";

function cards(id, data) {
  $(id).replaceChildren(
    ...data.map(([label, value, explanation]) => {
      const a = el("article");
      const heading = el("small", label);
      heading.className = "flex items-center min-h-8";
      if (explanation) addHelp(heading, explanation);
      a.append(heading, el("strong", typeof value === "number" ? format(value) : value));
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

function limitRows(host, rows, title) {
  if (rows.length <= 5) return;
  const button = el("button");
  button.type = "button";
  button.className = "du-btn du-btn-ghost du-btn-sm text-primary self-start";
  const list = el("div");
  list.className = "ranking-list";
  const first = host.querySelector("table") || rows[0];
  first.before(list);
  if (first.tagName === "TABLE") list.append(first);
  else list.append(...rows);

  const extra = rows.slice(5);
  let motion;
  function expand(open, animate = false) {
    const start = animate ? list.getBoundingClientRect().height : 0;
    motion?.cancel();
    for (const row of extra) row.hidden = !open;
    button.setAttribute("aria-expanded", open);
    button.textContent = open ? "收起" : "展开全部（" + rows.length + "）";
    button.setAttribute("aria-label", title + " · " + button.textContent);
    if (!animate || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const end = list.getBoundingClientRect().height;
    // Keep the outgoing rows visible until the clipping edge passes them.
    if (!open) for (const row of extra) row.hidden = false;
    motion = list.animate([{ height: start + "px" }, { height: end + "px" }], {
      duration: 220,
      easing: "cubic-bezier(.2,.7,.2,1)",
    });
    motion.onfinish = () => {
      if (button.getAttribute("aria-expanded") === "false")
        for (const row of extra) row.hidden = true;
    };
  }
  button.onclick = () => expand(button.getAttribute("aria-expanded") !== "true", true);
  expand(false);
  host.append(button);
}

function rank(name, items) {
  const a = el("article");
  a.append(el("h3", name));
  if (!items.length) a.append(el("p", "暂无记录"));
  const rows = [];
  for (const x of items) {
    const line = el("div");
    line.className = "rank flex gap-3 justify-between [&_span]:wrap-anywhere [&_b]:shrink-0";
    line.title = x.label;
    line.append(el("span", x.label), el("b", format(x.n)));
    const row = el("div");
    row.append(line, meter(x.n, items[0].n));
    rows.push(row);
    a.append(row);
  }
  limitRows(a, rows, name);
  return a;
}

function table(id, head, rows, rankingTitle) {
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
  if (rankingTitle) limitRows(host, [...body.rows], rankingTitle);
}

function rate(n, total) {
  return total ? ((100 * n) / total).toFixed(1) + "%" : "—";
}

function showBehavior(d) {
  const b = d.behavior,
    e = b.engagement;
  cards("#activityMetrics", [
    ["活动曝光", d.impressions, exposure],
    ["活动点击率", rate(b.clicks, d.impressions), clickRate],
    ["收藏 / 取消", format(d.saves) + " / " + format(d.unsaves)],
    ["报名点击", d.signups],
  ]);
  cards("#searchMetrics", [
    ["搜索与筛选", d.searches],
    ["无结果搜索", d.empty_searches + " / " + d.measured_searches],
  ]);
  cards("#visitorsMetrics", [
    [
      "平均活跃停留",
      e.measured ? e.avg_seconds + " 秒" : "—",
      "仅统计页面在前台的活跃时间。连续 60 秒无操作后暂停计时。",
    ],
    [
      "平均滚动深度",
      e.measured ? e.avg_depth + "%" : "—",
      `每次浏览取最大滚动比例。共 ${format(e.measured)} 次浏览回传进度，${format(e.half)} 次达到 50%，${format(e.bottom)} 次达到 90%。`,
    ],
  ]);
  const f = b.funnel;
  table(
    "#beforeSignup",
    ["报名前的行为", "访客数"],
    [
      ["搜索或筛选过", f.after_search],
      ["查看过该场原文", f.after_open],
      ["收藏过该场", f.after_save],
      ["未收藏该场", f.without_save],
      ["未搜索、查看或收藏", f.direct],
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
    "常见访问路径",
  );
  table(
    "#skill",
    ["行为", "次数", "访客数"],
    [
      ...b.skill.map((x) => [x.label, x.n, x.uv]),
      ["ZIP 请求", b.downloads.zip, "—"],
      ["SKILL.md 请求", b.downloads.manifest, "—"],
    ],
  );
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
    "活动表现",
  );
}

function visitors(d) {
  const historical = d.legacy_uv || 0;
  const current = d.uv - historical;
  return current && historical ? Math.max(current, historical) + "–" + d.uv : format(d.uv);
}

function showTrend(points, range) {
  const chart = $("#trend");
  const previous =
    chart.dataset.period === range
      ? chart.querySelector('[aria-pressed="true"]:not(:last-child)')?.value
      : null;
  chart.dataset.period = range;
  // Today's hourly series includes empty buckets through midnight.
  if (range === "today") {
    const hour = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Shanghai",
      hour: "2-digit",
      hourCycle: "h23",
    }).format(new Date());
    points = points.slice(0, Number(hour) + 1);
  }
  const max = Math.max(1, ...points.map((x) => x.pv));
  const bars = points.map((point, index) => {
    const bar = el("button");
    bar.type = "button";
    bar.value = point.label;
    bar.className =
      "flex flex-col items-center flex-1 min-w-13 gap-2 rounded-lg py-2 text-xs text-slate-600 tabular-nums hover:bg-base-200 aria-pressed:bg-violet-100 aria-pressed:text-violet-800 focus-visible:outline-offset-[-2px]";
    bar.setAttribute(
      "aria-label",
      point.label + "，浏览量 " + format(point.pv) + "，独立访客 " + visitors(point),
    );
    const pair = el("span");
    pair.className =
      "flex gap-1 justify-center h-24 [&_progress]:[writing-mode:vertical-lr] [&_progress]:rotate-180 [&_progress]:h-24 [&_progress]:w-2";
    pair.setAttribute("aria-hidden", "true");
    const uv = meter(point.uv, max);
    uv.classList.replace("du-progress-primary", "du-progress-accent");
    pair.append(meter(point.pv, max), uv);
    bar.append(pair, el("span", point.label));
    bar.onclick = () => select(index);
    bar.onkeydown = (event) => {
      const next = {
        ArrowLeft: index - 1,
        ArrowRight: index + 1,
        Home: 0,
        End: bars.length - 1,
      }[event.key];
      if (next == null) return;
      event.preventDefault();
      if (bars[next]) {
        bars[next].focus({
          preventScroll: true,
        });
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
export { cards, table, visitors, showTrend, showBehavior, rank, duration };
