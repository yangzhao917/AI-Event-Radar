"use strict";
const $ = (selector) => document.querySelector(selector);
const componentStyles = {
  group: "py-4 space-y-3 [&_strong]:flex [&_strong]:gap-2 [&_strong]:items-center",
  switches: "flex flex-wrap gap-2",
  "filter-heading": "flex items-center justify-between",
  "location-trigger": "w-full justify-between bg-white [&_span]:truncate [&.filtered]:text-primary",
  "location-menu": "du-dropdown-content fixed m-0 p-3 bg-base-100 rounded-box border border-base-300 shadow-xl overflow-auto [&:popover-open]:flex flex-col gap-3 [&_.switches]:overflow-auto",
  "location-toolbar": "flex gap-2 shrink-0",
  "option-search": "du-input du-input-sm min-w-0 w-full",
  "location-done": "du-btn-primary",
  "filter-toggle": "du-btn-ghost text-primary",
  topic: "du-btn-soft du-btn-primary after:content-['×']",
  date: "du-card bg-violet-50 rounded-xl items-center justify-center w-13 shrink-0 py-2 gap-0.5 text-xs sm:text-sm text-violet-950 [&_b]:text-xl sm:[&_b]:text-2xl",
  event: "min-w-0 flex-1 space-y-1.5 wrap-anywhere",
  line: "flex items-start gap-x-2 gap-y-1 flex-wrap pr-8 [&>a]:font-semibold [&>a]:text-base [&>a:hover]:text-primary [&>small]:text-slate-500 [&>small]:text-xs [&>small]:pt-1",
  mark: "du-btn-square absolute top-2 right-2 sm:top-3 sm:right-3 bg-white aria-pressed:text-primary aria-pressed:[&_svg]:fill-current",
  meta: "flex flex-wrap gap-x-3 gap-y-1 text-slate-600 text-xs leading-5 [&_span]:inline-flex [&_span]:items-center [&_span]:gap-1",
  tags: "flex flex-wrap gap-1.5 empty:hidden",
  warning: "text-amber-700",
  empty: "du-alert du-alert-soft justify-center py-10",
  note: "text-xs leading-6 text-slate-500",
  panel: "du-card bg-base-100 border border-base-300 p-5",
  channel: "grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2 border-t border-base-300 pt-3 mt-3",
  heading: "flex justify-between items-center mb-2",
};
const elementStyles = {
  article: "du-card flex-row items-start gap-3 bg-base-100 p-3 sm:p-4 border border-base-300 hover:border-violet-300 transition-colors [&_a]:hover:underline [&_details]:text-xs [&_details]:text-slate-500 [&_details_p]:mt-2 [&_details_p]:leading-6 [&_details_a]:text-primary [&_.meta_a]:text-primary",
  button: "du-btn du-btn-sm font-medium",
  summary: "cursor-pointer hover:text-primary",
};
function node(tag, text = "", cls = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = [cls, elementStyles[tag], componentStyles[cls]].filter(Boolean).join(" ");
  return el;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "size-4 shrink-0");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "/radar.svg#" + name);
  svg.append(use);
  return svg;
}
document
  .querySelectorAll("[data-icon]")
  .forEach((i) => i.replaceWith(icon(i.dataset.icon)));
for (const button of document.querySelectorAll("#suggest button")) {
  const spark = icon("stars");
  spark.classList.add("text-primary");
  button.prepend(spark);
}
sessionStorage.removeItem("radarManager");
if (location.hash.startsWith("#manage="))
  history.replaceState(null, "", location.pathname);
const metrics = window.radarMetrics;
const track = (kind, data) => metrics?.track(kind, data);
function activityAction(item, kind) {
  finishKeywordSearch();
  if (tab === "discover" && !snapshot) metrics?.expose(item.url);
  track(kind, { url: item.url });
}
document
  .querySelector("a.skill")
  ?.addEventListener("click", () => track("skill_entry"));
function countClick(a, item, kind) {
  const hit = () => activityAction(item, kind);
  a.addEventListener("click", hit);
  a.addEventListener("auxclick", (e) => {
    if (e.button === 1) hit();
  });
}
// Match MAX_SEARCH_TERMS in scripts/conversation.py, including aliases.
const maxSearchTerms = 48;
const eventStatuses = ["进行中", "已结束"];
const remoteLocations = new Set(["线上", "在线", "线上+线下"]);
const initialTab = location.hash.slice(1).split("&", 1)[0];
const initialRun = new URLSearchParams(location.search).get("run");
let state,
  tab = ["health", "history", "saved"].includes(initialTab) ? initialTab : "discover",
  snapshot = tab === "discover" && /^[1-9]\d{0,14}$/.test(initialRun) ? Number(initialRun) : null,
  filters = {},
  dates = ["", ""],
  dateShortcut = "all",
  topics = [],
  expandTopics = false,
  periodView = "全部",
  expandedSites = false,
  pageSize = 30,
  exclude = false,
  chatVersion = 0;
const keyword = $(".results input[type=search]"),
  sort = $("select"),
  thread = $("#thread");
const bookmarkButtons = new WeakMap();
const bookmarks = memberBookmarks({
  api, notify, sourceUrls, errorMessage,
  redraw: async () => {
    if (!state) return;
    if (tab === "saved") {
      stopSearch();
      replaceCards();
      $("output").textContent = "";
      state.items = [];
      await load();
    } else if (tab === "discover") {
      // Keep pagination, scroll position and expanded details intact.
      const saved = bookmarks.items();
      for (const button of document.querySelectorAll("#rows .mark"))
        bookmarkButtons.get(button)?.(saved);
    }
  },
});
const favorites = bookmarks.items;
const fmt = (iso) => iso.slice(0, 16).replace("T", " ");
function notify(message = "") {
  $("#alert").hidden = !message;
  $("#alert").textContent = message;
}
async function api(path, body, signal, extraHeaders = {}) {
  const headers = { "Content-Type": "application/json", ...extraHeaders };

  const options = body
    ? { method: "POST", headers, body: JSON.stringify(body), signal }
    : { signal };
  let res = await fetch("/api/" + path, options);
  // Only retry read-only views and filters, never commands or model calls.
  if (res.status === 429 && (path.startsWith("state?") || path === "events")) {
    const wait = Number(res.headers.get("Retry-After"));
    if (!wait || wait <= 3) {
      await new Promise((resolve) =>
        setTimeout(resolve, wait > 0 ? wait * 1000 : 420),
      );
      signal?.throwIfAborted();
      res = await fetch("/api/" + path, options);
    }
  }
  const value = res.ok ? await res.json() : await res.json().catch(() => ({}));
  if (res.status === 413 && path === "member/favorites") throw Error("本机收藏过多，请减少收藏后再同步。");
  if (res.status === 413) throw Error("内容过长，请缩短后重试。");
  if (path === "refresh" && res.status === 409)
    throw Error("活动正在更新，完成后会自动刷新页面。");
  if (path === "chat" && res.status === 503)
    throw Error("AI 搜索暂不可用，请用关键词或筛选。");
  if (!res.ok)
    throw Error(
      value.error ||
        { 403: "请先登录管理员账号再修改设置。", 429: "操作太频繁了，请稍后再试。" }[res.status] ||
        "暂时无法完成操作，请稍后再试。",
    );
  return value;
}
function errorMessage(error) {
  return error instanceof TypeError || error instanceof SyntaxError
    ? "暂时无法连接，请检查网络后重试。"
    : error.message;
}
const guard = (fn) => async (event) => {
  try {
    await fn(event);
  } catch (e) {
    if (e.name !== "AbortError") notify(errorMessage(e));
  }
};
function clearConditions() {
  cancelKeywordSearch();
  filters = {};
  periodView = "全部";
  expandedSites = false;
  dates = ["", ""];
  dateShortcut = "all";
  topics = [];
  expandTopics = false;
  exclude = false;
  keyword.value = "";
  sort.value = "date";
}
function reset() {
  clearConditions();
  thread.replaceChildren();
  thread.hidden = true;
  chatVersion++;
  pageSize = 30;
}
function sourceUrls(item) {
  return [
    ...new Set([
      item.url,
      ...(item.registration ? [item.registration] : []),
      ...(item.sources || []).map((x) => x.url),
      ...(item.signupSources || []).map((x) => x.url),
      ...(item.registrations || []).map((x) => x.url),
    ]),
  ];
}
function savedLocation(row) {
  if (row.tags.area?.includes("中国（含港澳台）") &&
      !row.tags.area.some((area) => ["中国大陆", "港澳台"].includes(area)))
    row = { ...row, tags: { ...row.tags, area: [...row.tags.area, "中国大陆"] } };
  if (row.tags.format) return row;
  const tags = { ...row.tags };
  const remote = tags.city.some((value) => remoteLocations.has(value));
  const hybrid = tags.city.includes("线上+线下");
  tags.city = tags.city.filter((value) => !remoteLocations.has(value));
  tags.area = (tags.area || []).filter((value) => !remoteLocations.has(value));
  tags.format = remote ? ["线上"] : [];
  if (hybrid || tags.city.some((city) => city !== state.unknown)) tags.format.push("线下");
  if (!tags.format.length) tags.format.push(state.unknown);
  return { ...row, tags };
}
function source() {
  if (tab !== "saved") return state.items;
  const current = new Map();
  for (const row of state.items)
    for (const url of sourceUrls(row)) current.set(url, row);
  return [
    ...new Set(
      [...favorites().values()]
        .reverse()
        .map((row) => current.get(row.url) || savedLocation(row)),
    ),
  ];
}
function shortcutDates(range, today) {
  if (range === "all") return ["", ""];
  if (range === "today") return [today, today];
  // The server supplies the Shanghai calendar day. Avoid browser timezone shifts.
  const end = new Date(today + "T00:00:00Z");
  if (range === "month") end.setUTCMonth(end.getUTCMonth() + 1, 0);
  else {
    const daysToSunday = (7 - end.getUTCDay()) % 7;
    end.setUTCDate(end.getUTCDate() + daysToSunday);
    if (range === "nextWeek") {
      end.setUTCDate(end.getUTCDate() + 1);
      const monday = end.toISOString().slice(0, 10);
      end.setUTCDate(end.getUTCDate() + 6);
      return [monday, end.toISOString().slice(0, 10)];
    }
  }
  return [today, end.toISOString().slice(0, 10)];
}
const dateButtons = document.querySelectorAll("#dateShortcuts button");
for (const button of dateButtons) {
  button.onclick = () => {
    dateShortcut = button.dataset.range;
    dates = shortcutDates(dateShortcut, state.today);
    updateFilters();
  };
}
function setDateRange(bounds, preferred) {
  dates = bounds;
  const matches = [...dateButtons]
    .map((button) => button.dataset.range)
    .filter((range) =>
      shortcutDates(range, state.today).every((d, i) => d === dates[i]),
    );
  dateShortcut = matches.includes(preferred) ? preferred : matches[0] || null;
}
function requestedShortcut(question) {
  if (/下个?(周|星期|礼拜)/.test(question)) return "nextWeek";
  if (/(本|这)个?(周|星期|礼拜)/.test(question)) return "week";
  if (/(本|这)个?月/.test(question)) return "month";
  if (/今天|今日/.test(question)) return "today";
}
function syncDateButtons() {
  for (const button of dateButtons) {
    const range = button.dataset.range;
    const bounds = shortcutDates(range, state.today);
    button.title = range === "all" ? "清除日期筛选" : bounds.join(" 至 ");
    button.setAttribute("aria-pressed", range === dateShortcut);
  }
}
// Group missing information for display while keeping source tags for queries.
// Keep the original labels in AI context so follow-ups still recognize prior filters.
const displayLabels = { 活动属性: "活动类型", 准入: "报名要求", 活动价值线索: "活动特点" };
function filterTitle(key) {
  return displayLabels[state.labels[key]] || state.labels[key];
}
function filterLabel(group, value) {
  if (value === state.unknown || value === "其他") return "其他";
  if (group === "area" && value === "其他地区") return "其他";
  if (group === "city" && /^(全国|中国|海外|港澳台|[A-Z]{2})$/.test(value)) return "其他";
  return value;
}
function selectedLabels(group, values) {
  return [...new Set(values.map((value) => filterLabel(group, value)))];
}
function locationPairs(localRows) {
  if (localRows)
    return localRows.flatMap(({ tags }) =>
      (tags?.area || []).map((area) => [area, tags.city || []]),
    );
  return state.citiesByArea ? Object.entries(state.citiesByArea) : null;
}
function linkedOptions(name, pairs) {
  if (!pairs) return null;
  const { area = [], city = [] } = filters;
  if (name === "city" && area.length)
    return new Set(
      pairs.flatMap(([key, names]) => (area.includes(key) ? names : [])),
    );
  if (name === "area" && city.length)
    return new Set(
      pairs
        .filter(([, names]) => names.some((v) => city.includes(v)))
        .map(([key]) => key),
    );
  return null;
}
const supportsPopover = "showPopover" in HTMLElement.prototype;
const rankedFilters = new Set(["city", "site"]);
function areaSelections(values) {
  return [...new Set(values.flatMap((value) =>
    value === "中国（含港澳台）" ? ["中国大陆", "港澳台"] : [value],
  ))];
}

function resolvePromotionFilters() {
  if (!exclude) return;
  if (filters.value) filters.value = filters.value.filter((v) => v !== "商业推广");
  if (filters.promotion) filters.promotion = filters.promotion.filter((v) => v !== "高");
}

function optionSearch(label, buttons) {
  const field = node("label", "", "option-search");
  const input = node("input");
  input.type = "search";
  input.placeholder = "搜索" + label;
  input.setAttribute("aria-label", input.placeholder);
  field.append(icon("search"), input);
  const empty = node("span", "没有匹配的" + label, "note");
  empty.hidden = true;
  const options = [...buttons.children];
  input.oninput = () => {
    const term = input.value.trim().toLowerCase();
    for (const button of options)
      button.hidden = !button.textContent.toLowerCase().includes(term);
    empty.hidden = options.some((button) => !button.hidden);
  };
  buttons.append(empty);
  return field;
}

function positionLocationMenu(menu) {
  const rect = menu.previousElementSibling.getBoundingClientRect();
  const below = innerHeight - rect.bottom;
  const above = below < 300 && rect.top > below;
  const width = Math.min(innerWidth - 24, Math.max(rect.width, 282));
  Object.assign(menu.style, {
    width: width + "px",
    left: Math.max(12, rect.right - width) + "px",
    maxHeight: Math.max(150, (above ? rect.top : below) - 16) + "px",
    top: above ? "auto" : rect.bottom + 5 + "px",
    bottom: above ? innerHeight - rect.top + 5 + "px" : "auto",
  });
}
function repositionLocationMenu(event) {
  if (!supportsPopover) return;
  const menu = document.querySelector(".location-menu:popover-open");
  if (!menu || (event.target instanceof Node && menu.contains(event.target))) return;
  positionLocationMenu(menu);
}
window.addEventListener("resize", repositionLocationMenu);
document.addEventListener("scroll", repositionLocationMenu, true);

function locationDropdown(block, name, title, buttons) {
  const labels = selectedLabels(name, filters[name] || []);
  const summary = labels.join("、") || "全部";
  const trigger = node("button", "", "location-trigger");
  trigger.append(node("span", summary), icon("down"));
  trigger.title = summary;
  trigger.setAttribute("aria-label", "选择" + title + "，" + summary);
  trigger.classList.toggle("filtered", !!labels.length);
  const menu = node("div", "", "location-menu");
  menu.id = "location-" + name;
  menu.popover = "auto";
  trigger.popoverTargetElement = menu;
  const search = optionSearch(title, buttons);
  const done = node("button", "完成", "location-done");
  done.onclick = () => menu.hidePopover();
  const toolbar = node("div", "", "location-toolbar");
  toolbar.append(search, done);
  menu.append(toolbar, buttons);
  menu.onbeforetoggle = (e) => {
    if (e.newState === "open") positionLocationMenu(menu);
    else {
      const input = search.querySelector("input");
      input.value = "";
      input.oninput();
      buttons.scrollTop = 0;
    }
  };
  block.append(trigger, menu);
}

function filterName(label, name) {
  const title = node("strong", label);
  title.prepend(icon(name));
  return title;
}
function filterChoice(option) {
  return node("button", option, "bg-white border-base-300 aria-pressed:bg-primary! aria-pressed:text-white! aria-pressed:border-primary!");
}

function filterPanel(facets) {
  const scroll = $("#filters").scrollTop;
  syncDateButtons();
  const panel = $("#filters");
  const activeMenu = supportsPopover ? panel.querySelector(".location-menu:popover-open") : null;
  const searchTerm = activeMenu?.querySelector("input").value;
  const listScroll = activeMenu?.querySelector(".switches").scrollTop;
  const focusedLabel = document.activeElement.getAttribute("aria-label");
  panel.replaceChildren();
  if (tab === "discover" && !snapshot && (facets.status?.length || periodView !== "全部")) {
    const group = node("div", "", "group"),
      choices = node("div", "", "switches");
    const statuses = ["全部", ...eventStatuses];
    for (const option of statuses) {
      if (option !== "全部" && option !== periodView && !facets.status?.includes(option))
        continue;
      const btn = filterChoice(option);
      btn.setAttribute("aria-pressed", periodView === option);
      btn.setAttribute("aria-label", "活动状态 " + option);
      if (option === "进行中") btn.title = "包括即将开始和正在举办的活动，报名可能已截止";
      btn.onclick = () => {
        periodView = option;
        updateFilters();
      };
      choices.append(btn);
    }
    group.append(filterName("活动状态", "status"), choices);
    panel.append(group);
  }
  for (const name of [
    "format",
    "city",
    "fee",
    "day",
    "period",
    "kind",
    "tech",
    "business",
    "access",
    "site",
  ]) {
    if (!state.labels[name]) continue;
    const block = node("div", "", "group"),
      buttons = node("div", "", "switches");
    const choices = filters[name] || [];
    const available = new Set([...(facets[name] || []), ...choices]);
    if (name === "city") {
      for (const city of available)
        if (remoteLocations.has(city) || city === state.unknown ||
            /^(全国|中国|中国大陆|海外|港澳台|台湾|其他|[A-Z]{2})$/.test(city))
          available.delete(city);
    }
    const ranked = rankedFilters.has(name);
    const ordered = ranked ? available : new Set([...(state.options[name] || []), ...available]);
    const options = [...ordered].filter(
      (v) => available.has(v) && filterLabel(name, v) !== "其他",
    );
    const other = [...available].filter((v) => filterLabel(name, v) === "其他");
    const heading = node("div", "", "filter-heading");
    const title = filterTitle(name);
    heading.append(filterName(title, name));
    block.append(heading);
    const addChoice = (option, values = [option]) => {
      const button = filterChoice(option || "全部");
      const selected = option
        ? values.some((v) => choices.includes(v))
        : !choices.length;
      button.setAttribute("aria-pressed", selected);
      button.setAttribute("aria-label", title + " " + button.textContent);
      if (option === "其他") button.title = "活动介绍中未说明，或不属于以上类别";
      button.onclick = () => {
        filters[name] = !option
          ? []
          : selected
            ? choices.filter((v) => !values.includes(v))
            : [...choices, ...values];
        updateFilters();
      };
      buttons.append(button);
    };
    addChoice("");
    const locationFilter = name === "city";
    const collapsible = name === "site" && options.length > 4;
    const visible = collapsible && !expandedSites ? options.slice(0, 4) : options;
    for (const option of new Set([...visible, ...choices]))
      if (options.includes(option)) addChoice(option);
    if (other.length) addChoice("其他", other);
    if (locationFilter && supportsPopover) {
      locationDropdown(block, name, title, buttons);
    } else {
      if (collapsible) {
        block.classList.add("ranked-filter");
        const toggle = node("button", expandedSites ? "收起" : "更多（" + options.length + "）", "filter-toggle");
        toggle.setAttribute("aria-label", expandedSites ? "收起来源" : "更多来源");
        toggle.setAttribute("aria-expanded", expandedSites);
        toggle.onclick = () => {
          expandedSites = !expandedSites;
          syncSearchUrl();
          filterPanel(facets);
          panel.querySelector(".filter-toggle")?.focus({ preventScroll: true });
        };
        heading.append(toggle);
        if (expandedSites) block.append(optionSearch(title, buttons));
      }
      block.append(buttons);
    }
    // Missing location tags are valid for online events. Other groups always
    // have at least one tag, so "其他" alone would be identical to "全部".
    const unknownOnly = !locationFilter && !options.length && !choices.length;
    if ((available.size || choices.length) && !unknownOnly)
      panel.append(block);
    if (name === "fee") {
      const range = node("div", "", "group"),
        fields = node("div", "", "switches");
      range.append(filterName("开场日期", "calendar"), fields);
      dates.forEach((v, i) => {
        const input = node("input");
        input.type = "date";
        input.className = "du-input du-input-sm min-w-0 flex-1 px-1";
        input.value = v;
        input.setAttribute("aria-label", i ? "结束日期" : "开始日期");
        input.onchange = () => {
          dates[i] = input.value;
          setDateRange(dates);
          syncDateButtons();
          pageSize = 30;
          render();
        };
        fields.append(input);
      });
      panel.append(range);
    }
  }
  const label = node("label"),
    check = node("input");
  check.type = "checkbox";
  check.className = "du-checkbox du-checkbox-sm du-checkbox-primary";
  check.checked = exclude;
  check.onchange = () => {
    exclude = check.checked;
    resolvePromotionFilters();
    pageSize = 30;
    render();
  };
  label.append(check, " 隐藏疑似商业推广的活动");
  label.hidden = !exclude && facets.promotionFilter?.length !== 2;
  panel.append(label);
  panel.scrollTop = scroll;
  // A selection refreshes all facets. Keep the open list usable for multi-select.
  const menu = activeMenu && document.getElementById(activeMenu.id);
  if (menu) {
    const input = menu.querySelector("input");
    input.value = searchTerm;
    input.oninput();
    menu.showPopover();
    const list = menu.querySelector(".switches");
    list.scrollTop = listScroll;
    const focused = [...list.children].find((b) => b.getAttribute("aria-label") === focusedLabel);
    (focused || input).focus({ preventScroll: true });
  }
}
// New links store only user labels. Legacy topic= links and literal queries
// already contain exact search terms, so never broaden those on restore.
function topicKey(word) {
  return word.normalize("NFKC").toLowerCase().trim().replace(/\s+/g, " ");
}
function topicGroup(label) {
  const key = topicKey(label);
  return state.topicGroups?.find((group) =>
    group.some((term) => topicKey(term) === key),
  );
}
function topicLabels() {
  const labels = new Map();
  for (const topic of topics) {
    const key = topicGroup(topic) || topicKey(topic);
    if (!labels.has(key)) labels.set(key, topic);
  }
  return [...labels.values()];
}
function recordSearch(total, mode) {
  if (tab === "discover" && !snapshot)
    track("search", {
      total,
      mode,
      keyword: keyword.value || topicLabels().join(" "),
      filters,
      period: periodView,
      exclude,
    });
}
// URLs contain applied filters, never the original chat or bookmarked events.
// Keep free text in the fragment so it is not sent with the page request.
function syncSearchUrl() {
  if (!state || !["discover", "saved"].includes(tab)) return;
  const params = new URLSearchParams();
  const text = new URLSearchParams();
  if (snapshot) params.set("run", snapshot);
  for (const key of Object.keys(state.labels))
    for (const value of filters[key] || []) params.append(key, value);
  if (periodView !== "全部") params.set("status", periodView);
  if (dates[0]) params.set("from", dates[0]);
  if (dates[1]) params.set("to", dates[1]);
  if (dateShortcut && dateShortcut !== "all") params.set("range", dateShortcut);
  if (exclude) params.set("exclude", "1");
  if (sort.value !== "date") params.set("sort", sort.value);
  if (keyword.value) text.set("q", keyword.value);
  for (const topic of topics) text.append(expandTopics ? "subject" : "topic", topic);
  const fragment = [tab === "saved" ? "saved" : "", text.toString()]
    .filter(Boolean)
    .join("&");
  const url =
    location.pathname +
    (params.size ? "?" + params : "") +
    (fragment ? "#" + fragment : "");
  // Keep presentation local to this history entry, out of shared links.
  const previous = history.state;
  if (
    url !== location.pathname + location.search + location.hash ||
    previous?.pageSize !== pageSize ||
    previous?.expandedSites !== expandedSites
  )
    history.replaceState({ pageSize, expandedSites }, "", url);
}
function restoreSearch() {
  const view = history.state;
  if (Number.isInteger(view?.pageSize) && view.pageSize >= 30 &&
      view.pageSize <= 50000 && view.pageSize % 30 === 0)
    pageSize = view.pageSize;
  expandedSites = view?.expandedSites === true;
  const params = new URLSearchParams(location.search);
  const text = new URLSearchParams(location.hash.slice(1));
  const localRows = tab === "saved" || snapshot ? source() : [];
  for (const key of Object.keys(state.labels)) {
    if (!params.has(key)) continue;
    const supported = new Set(state.options[key] || []);
    for (const row of localRows)
      for (const value of row.tags?.[key] || []) supported.add(value);
    if (key === "area")
      for (const area of state.knownAreas || []) supported.add(area);
    if (key === "site")
      state.health.forEach((page) => supported.add(page.site));
    supported.add(state.unknown);
    // City choices come from the current snapshot. An older link may refer to
    // a city with no current events. Dropping it would broaden the search.
    const values = [...new Set(params.getAll(key))]
      .filter((value) => supported.has(value) ||
        (key === "city" && /^[\p{L}\p{M} ·-]{1,40}$/u.test(value) && value.trim()))
      .slice(0, 500);
    if (values.length) filters[key] = key === "area" ? areaSelections(values) : values;
  }
  // Migrate old online-only location links to the format filter.
  for (const key of ["area", "city"]) {
    if (!params.getAll(key).some((value) => remoteLocations.has(value))) continue;
    filters[key] = (filters[key] || []).filter((value) => !remoteLocations.has(value));
    if (!filters[key].length && !filters.format?.length) filters.format = ["线上"];
  }
  const rawStatus = params.get("status");
  const status = rawStatus === "近30天已结束" ? "已结束" : rawStatus === "未结束" ? "进行中" : rawStatus;
  if (tab === "discover" && !snapshot && eventStatuses.includes(status))
    periodView = status;
  const bounds = ["from", "to"].map((key) => {
    const value = params.get(key);
    if (!/^[1-9]\d{3}-\d{2}-\d{2}$/.test(value)) return "";
    const day = new Date(value + "T00:00:00Z");
    return Number.isFinite(day.getTime()) && day.toISOString().startsWith(value) ? value : "";
  });
  setDateRange(bounds, params.get("range"));
  exclude = params.get("exclude") === "1";
  resolvePromotionFilters();
  const order = params.get("sort");
  sort.value = [...sort.options].some((o) => o.value === order) ? order : "date";
  keyword.value = (text.get("q") || "").slice(0, 500);
  expandTopics = text.has("subject");
  const names = text.getAll(expandTopics ? "subject" : "topic");
  topics = [...new Set(names.filter(Boolean))].slice(0, expandTopics ? 12 : maxSearchTerms)
    .map((topic) => [...topic].slice(0, 500).join(""));
}

let copyTimer;
const copySearch = $("#copySearch");
copySearch.onclick = async () => {
  syncSearchUrl();
  try {
    await navigator.clipboard.writeText(location.href);
    $("#copySearch svg").replaceWith(icon("check"));
    $("#copySearch span").textContent = "已复制";
    clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      $("#copySearch svg").replaceWith(icon("link"));
      $("#copySearch span").textContent = "复制链接";
    }, 1800);
  } catch {
    window.prompt("请复制筛选链接", location.href);
  }
};
function updateFilters(initial = false, mode = "filter") {
  if (!initial) cancelKeywordSearch();
  syncDateButtons();
  if (!initial) pageSize = 30;
  return render(initial, initial ? null : mode);
}
function conditionList(includeTopics = true, label = filterTitle, groups = filters) {
  const choices = Object.entries(groups)
    .filter(([, v]) => v.length)
    .map(([k, v]) => label(k) + " · " + selectedLabels(k, v).join(" 或 "));
  if (periodView !== "全部") choices.push(periodView);
  if (dates.some(Boolean))
    choices.push((dates[0] || "不限") + " 至 " + (dates[1] || "不限"));
  if (includeTopics && topics.length) choices.push(topicLabels().join(" 或 "));
  if (exclude) choices.push("排除推广");
  return choices;
}
function startMinutes(item) {
  const clock = /^(\d{1,2}):(\d{2})/.exec(item.time || "");
  return clock ? Number(clock[1]) * 60 + Number(clock[2]) : -1;
}
function latestFirst(a, b) {
  if (!a.date || !b.date) return Number(!!b.date) - Number(!!a.date);
  return b.date.localeCompare(a.date) || startMinutes(b) - startMinutes(a);
}
function exchangePriority(a, b) {
  const domestic = (row) => Number(!!row.tags.area?.includes("中国（含港澳台）"));
  return (
    Number(!!a.ended) - Number(!!b.ended) ||
    domestic(b) - domestic(a) ||
    (a.ended ? 0 : (b.priority ?? 0) - (a.priority ?? 0))
  );
}
function results() {
  // Saved events and history snapshots are filtered locally.
  const terms = expandTopics
    ? topics.flatMap((label) => topicGroup(label) || [label])
    : topics;
  const words = keyword.value.toLowerCase().trim().split(/\s+/);
  const active = Object.entries(filters).filter(([, values]) => values.length);
  const facets = {};
  function include(key, values) {
    const counts = (facets[key] ??= new Map());
    for (const value of values) counts.set(value, (counts.get(value) || 0) + 1);
  }
  const rows = source().filter((item) => {
    if (
      (dates[0] && (!item.date || item.date < dates[0])) ||
      (dates[1] && (!item.date || item.date > dates[1]))
    ) return false;
    const text = [
      item.text,
      item.title,
      item.organizer,
      item.venue,
      ...(item.variants || []),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    if (terms.length && !terms.some((word) => text.includes(word.toLowerCase())))
      return false;
    if (!words.every((word) => text.includes(word))) return false;

    const promoted = item.tags.value?.includes("商业推广") ||
      item.tags.promotion?.includes("高");
    const failed = active.filter(([key, values]) =>
      !values.some((value) => item.tags[key]?.includes(value)),
    );
    if (!failed.length) include("promotionFilter", [promoted ? "推广" : "非推广"]);
    if (exclude && promoted) return false;
    if (failed.length === 1) {
      const key = failed[0][0];
      include(key, item.tags[key] || []);
    }
    if (failed.length) return false;
    for (const [key, values] of Object.entries(item.tags)) include(key, values);
    return true;
  });
  rows.sort(latestFirst);
  if (sort.value === "priority") rows.sort(exchangePriority);
  else if (sort.value === "new")
    rows.sort(
      (a, b) => Number(b.change === "新增") - Number(a.change === "新增"),
    );
  return {
    rows,
    facets: Object.fromEntries(Object.entries(facets).map(([key, counts]) => {
      const values = [...counts.keys()];
      if (rankedFilters.has(key))
        values.sort((a, b) => counts.get(b) - counts.get(a) || (a < b ? -1 : a > b ? 1 : 0));
      return [key, values];
    })),
  };
}
// Masonry positions cards visually without changing their reading or tab order.
const eventList = $("#rows");
let masonry;
const cardSizes = new ResizeObserver(() => masonry?.layout());
function replaceCards(cards = []) {
  cardSizes.disconnect();
  eventList.replaceChildren(...cards);
  if (!cards.length) {
    masonry?.destroy();
    masonry = null;
    eventList.classList.remove("cascade");
    return;
  }
  if (!window.Masonry) return;
  eventList.classList.add("cascade");
  if (!masonry) {
    masonry = new Masonry(eventList, {
      itemSelector: "article",
      gutter: 12,
      transitionDuration: 0,
      resize: false,
    });
  } else {
    masonry.reloadItems();
    masonry.layout();
  }
  for (const card of cards) cardSizes.observe(card);
}

function eventCard(item, saved) {
  const card = node("article"),
    date = node("div", "", "date"),
    event = node("div", "", "event"),
    line = node("div", "", "line");
  if (item.date)
    date.append(
      node("span", Number(item.date.slice(5, 7)) + " 月"),
      node("b", item.date.slice(8)),
      node("span", "周" + "日一二三四五六"[new Date(item.date + "T00:00:00Z").getUTCDay()]),
    );
  else date.append(icon("calendar"), node("span", "待定"));
  const link = node("a", item.title || item.text.slice(0, 65));
  link.href = item.url;
  countClick(
    link,
    item,
    ["活动行", "Luma"].includes(item.tags.site[0]) ? "signup" : "open",
  );
  link.target = "_blank";
  link.rel = "noreferrer";
  const mark = node("button", "", "mark");
  function updateMark(collection) {
    const saved = bookmarks.matches(item, collection);
    mark.setAttribute("aria-pressed", saved);
    mark.title = saved ? "取消收藏" : "收藏活动";
    mark.setAttribute("aria-label", mark.title);
  }
  updateMark(saved);
  bookmarkButtons.set(mark, updateMark);
  mark.append(icon("bookmark"));
  mark.onclick = guard(async () => {
    mark.disabled = true;
    try {
      const isSaved = mark.getAttribute("aria-pressed") === "true";
      const all = await bookmarks.toggle(item, isSaved);
      activityAction(item, isSaved ? "unsave" : "save");
      if (tab === "saved") await updateFilters(true);
      else updateMark(all);
    } finally {
      mark.disabled = false;
    }
  });
  line.append(
    link,
    node("small", "来源 · " + item.tags.site.join(" · ")),
    mark,
  );
  const meta = node("div", "", "meta");
  function detail(name, text) {
    const part = node("span");
    part.append(icon(name), " " + text);
    meta.append(part);
  }
  if (item.tags.site.includes("Kaggle") && item.start) {
    detail("clock", "开赛 " + fmt(item.start));
    if (item.kaggleEntryDeadline)
      detail("clock", "Kaggle 报名截止 " + fmt(item.kaggleEntryDeadline));
    if (item.end) detail("clock", "提交截止 " + fmt(item.end));
  } else if (item.date)
    detail("clock", [item.date, item.time].filter(Boolean).join(" "));
  if (item.registrationDeadline)
    detail("clock", "魔搭报名截止 " + fmt(item.registrationDeadline));
  const place = item.text.match(
    /[^\s·]{2,10}·[^¥，。]{1,36}?(?= 免费| ¥|$| 待定| No)/,
  );
  const location = item.tags.city[0] || item.tags.format?.join("+") || "地点待定";
  detail(
    "pin",
    item.venue
      ? item.venue.startsWith(location) ? item.venue : location + " · " + item.venue
      : item.tags.city.length ? place?.[0] || location : location,
  );
  if (item.organizer) meta.append(node("span", "主办方 · " + item.organizer));
  const signups =
    item.registrations ||
    (item.registration
      ? [
          {
            url: item.registration,
            name: item.tags.site.includes("活动行") ? "活动行" : "Luma",
            stale: item.signupStale,
            checked: item.linkChecked,
          },
        ]
      : []);
  for (const [i, entry] of signups.entries()) {
    const signup = node(
      "a",
      entry.name + "报名" + (signups.length > 1 ? " " + (i + 1) : "") + " ↗",
    );
    if (entry.stale)
      meta.append(
        node("span", "报名链接上次更新于 " + fmt(entry.checked), "warning"),
      );
    signup.href = entry.url;
    countClick(signup, item, "signup");
    signup.target = "_blank";
    signup.rel = "noreferrer";
    if (entry.checked)
      signup.title = "报名链接更新于 " + fmt(entry.checked);
    meta.append(signup);
  }
  const tags = node("div", "", "tags");
  const values = ["tech", "business", "kind", "fee", "access"]
    .flatMap((k) => k === "fee" && item.tags.fee.includes("免费") && item.tags.fee.includes("收费")
      ? ["有免费和收费票"] : item.tags[k])
    .filter((v) => v !== state.unknown);
  if (item.priority >= 12 && item.reasons?.length)
    values.unshift("推荐理由 · " + item.reasons.join(" / "));
  if (item.ended) meta.append(node("span", "已结束", "warning"));
  if (item.stale)
    meta.append(
      node("span", "信息更新于 " + fmt(item.lastSuccess) + "，请向主办方确认", "warning"),
    );
  else if (item.change) values.unshift(item.change);
  for (const v of values.slice(0, 6)) tags.append(
    node("span", v, "du-badge du-badge-sm du-badge-soft rounded-full h-auto min-h-6 whitespace-normal " +
      (v === "免费" ? "du-badge-success text-emerald-800" : item.tags.kind.includes(v) ? "du-badge-primary text-violet-800" : "du-badge-ghost text-slate-600")),
  );
  const details = node("details");
  details.append(
    node("summary", "活动详情"),
    node("p", item.text),
  );
  for (const text of item.variants || []) details.append(node("p", text));
  const refs = item.sources || item.signupSources || [];
  const sources = node("details");
  sources.append(
    node(
      "summary",
      "全部来源（" +
        refs.length +
        "） · " +
        (item.mergeMethod || "相同报名链接"),
    ),
  );
  for (const source of refs) {
    const ref = node("a", source.name + " 原文 ↗");
    ref.href = source.url;
    countClick(ref, item, "open");
    ref.target = "_blank";
    ref.rel = "noreferrer";
    sources.append(ref, "　");
  }
  if (item.via) details.append(node("p", "信息来自 " + item.via));
  const evidence = Object.entries(item.evidence)
    .map(([k, v]) => k + "（" + v + "）")
    .join("、");
  details.append(node("p", evidence || "报名要求见原文。"));
  event.append(line, meta, tags);
  if (refs.length > 1) event.append(sources);
  event.append(details);
  card.append(date, event);
  if (tab === "discover" && !snapshot) metrics?.watch(card, item.url);
  return card;
}
function eventQuery(limit) {
  return {
    filters, period: periodView, dates, topics,
    expandTopics: expandTopics && topics.length > 0,
    exclude, keyword: keyword.value, sort: sort.value, limit,
  };
}

const more = $("#more");
const progress = $("#more span");
const retry = $("#more button");
let stopPagination;

function watchNextPage(rows, total, remote) {
  const loaded = Math.min(pageSize, rows.length);
  if (loaded >= total || !loaded) return;
  const request = new AbortController();
  const params = remote ? structuredClone(eventQuery(30)) : null;
  let offset = loaded;
  let lastUrl = rows[offset - 1].url;
  let busy = false;
  const observer = new IntersectionObserver(([entry]) => {
    if (entry.isIntersecting && retry.hidden) appendPage();
  }, { rootMargin: "0px 0px 480px" });

  function stop() {
    observer.disconnect();
    request.abort();
    more.hidden = true;
    retry.onclick = null;
  }

  async function appendPage() {
    if (busy || request.signal.aborted) return;
    busy = true;
    observer.disconnect();
    retry.hidden = true;
    progress.hidden = false;
    try {
      let items;
      if (remote) {
        const page = await api("events", { ...params, offset }, request.signal);
        if (request.signal.aborted) return;
        if (!Object.hasOwn(page, "previousUrl")) throw Error("分页数据不完整");
        if (page.total !== total || page.previousUrl !== lastUrl) {
          // A new snapshot can move rows across pages. Refresh the prefix once.
          return render();
        }
        items = page.items;
      } else {
        items = rows.slice(offset, offset + 30);
      }
      if (!items.length) return stop();
      const saved = favorites();
      const cards = items.map((item) => eventCard(item, saved));
      eventList.append(...cards);
      masonry?.appended(cards);
      for (const card of cards) cardSizes.observe(card);
      offset += items.length;
      lastUrl = items.at(-1).url;
      pageSize = Math.ceil(offset / 30) * 30;
      syncSearchUrl();
      if (offset >= total) stop();
      else observer.observe(more);
    } catch (error) {
      if (!request.signal.aborted) retry.hidden = false;
    } finally {
      if (!request.signal.aborted) progress.hidden = true;
      busy = false;
    }
  }

  stopPagination = stop;
  progress.hidden = retry.hidden = true;
  retry.onclick = appendPage;
  more.hidden = false;
  observer.observe(more);
}

let searchRequest, typingTimer;
function stopSearch() {
  stopPagination?.();
  stopPagination = null;
  clearTimeout(typingTimer);
  searchRequest?.abort();
  $(".results").removeAttribute("aria-busy");
}
async function render(initial = false, mode = null) {
  if (!state || tab === "history" || tab === "health") return;
  stopSearch();
  syncSearchUrl();
  const remote = tab === "discover" && !snapshot;
  let rows, total, alternatives, facets;
  if (remote) {
    let page = state;
    if (
      !initial ||
      periodView !== "全部" ||
      Object.values(filters).some((v) => v.length) ||
      keyword.value ||
      sort.value !== "date" ||
      dates.some(Boolean) ||
      topics.length ||
      exclude ||
      pageSize > 30
    ) {
      const request = (searchRequest = new AbortController());
      $(".results").setAttribute("aria-busy", "true");
      try {
        page = await api(
          "events",
          eventQuery(pageSize),
          request.signal,
        );
      } catch (e) {
        if (e.name !== "AbortError")
          notify("没能更新列表，暂时显示上次的结果。" + errorMessage(e));
        return;
      } finally {
        if (request === searchRequest)
          $(".results").removeAttribute("aria-busy");
      }
      if (request.signal.aborted) return;
    }
    rows = page.items;
    total = page.total;
    alternatives = page.alternatives;
    facets = page.facets || state.options;
    if (mode === "keyword" && keyword.value.trim()) {
      pendingSearch = () => recordSearch(total, mode);
      searchDelay = setTimeout(finishKeywordSearch, 740);
    } else if (
      mode &&
      mode !== "keyword" &&
      (mode === "ai" || conditionList().length || keyword.value.trim())
    )
      recordSearch(total, mode);
  } else {
    ({ rows, facets } = results());
    total = rows.length;
  }
  filterPanel(facets);
  const saved = favorites();
  const intro = $("#intro");
  intro.hidden = tab !== "saved" || bookmarks.loggedIn() || !saved.size;
  $("output").textContent = total;
  metrics?.clear();
  replaceCards(rows.slice(0, pageSize).map((row) => eventCard(row, saved)));
  if (!rows.length) {
    const hint = alternatives?.length
      ? alternatives
          .map(({ label, count }) => `去掉「${displayLabels[label] || label}」可看 ${count} 场`)
          .join("，或") + "。"
      : conditionList().length || keyword.value.trim()
        ? "试试减少筛选条件。"
        : "";
    const empty = node("div", "", "empty");
    if (tab === "saved" && !saved.size) {
      const discover = node("button", "去发现活动", "du-btn-primary");
      discover.onclick = guard(() => navigate("discover"));
      empty.append(node("span", "还没有收藏"), discover);
    } else {
      empty.textContent = "没有符合条件的活动。" + hint;
    }
    $("#rows").append(empty);
  }
  watchNextPage(rows, total, remote);
  const chosen = $("#chosen");
  // A shared link or AI follow-up may still select tags outside the sidebar.
  const visible = { ...filters };
  const extra = [];
  for (const key of ["value", ...Object.keys(state.ratings)]) {
    const values = visible[key];
    if (!values?.length) continue;
    delete visible[key];
    const label = filterTitle(key) + " · " + selectedLabels(key, values).join(" 或 ");
    const remove = node("button", label, "topic");
    remove.setAttribute("aria-label", "取消筛选 " + label);
    remove.onclick = () => {
      delete filters[key];
      updateFilters();
    };
    extra.push(remove);
  }
  const selected = conditionList(false, filterTitle, visible);
  chosen.textContent = selected.join("　＋　");
  topicLabels().forEach((label, index) => {
    if (index) chosen.append(" 或 ");
    else if (selected.length) chosen.append("　＋　");
    const remove = node("button", label, "topic");
    remove.setAttribute("aria-label", "取消主题 " + label);
    remove.onclick = () => {
      const group = topicGroup(label);
      topics = topics.filter((word) =>
        group ? topicGroup(word) !== group : topicKey(word) !== topicKey(label),
      );
      updateFilters();
    };
    chosen.append(remove);
  });
  if (filters.area?.length) {
    const clearArea = node("button", "取消地区限制");
    clearArea.onclick = () => {
      filters.area = [];
      updateFilters();
    };
    chosen.append(clearArea);
  }
  for (const button of extra) {
    if (chosen.hasChildNodes()) chosen.append("　＋　");
    chosen.append(button);
  }
  chosen.hidden = !chosen.hasChildNodes();
  return total;
}
function showHealth() {
  const section = $("#health");
  section.replaceChildren(
    node("h2", "活动来源"),
    node(
      "p",
      "成功率按最近 50 次更新计算。",
      "note",
    ),
  );
  const groups = new Map();
  for (const page of state.health) {
    if (!groups.has(page.site)) groups.set(page.site, []);
    groups.get(page.site).push(page);
  }
  for (const [site, pages] of groups) {
    const panel = node("section", "", "panel");
    const head = node("div", "", "heading");
    const heading = node("h3");
    const openSource = node("a", site + " ↗");
    openSource.href = "/?site=" + encodeURIComponent(site);
    openSource.setAttribute("aria-label", "查看" + site + "活动");
    heading.append(openSource);
    head.append(heading);
    panel.append(head);
    if (
      site === "活动行" &&
      pages.every((p) => p.page?.includes("#huodongxing"))
    )
      panel.append(
        node(
          "p",
          "仅含其他平台收录的活动行报名链接。",
          "note",
        ),
      );
    if (
      site === "Luma" &&
      pages.every((p) => p.page !== "https://luma.com/discover")
    )
      panel.append(
        node(
          "p",
          "公开日历和报名页，含已结束活动。",
          "note",
        ),
      );
    if (!pages[0].page) {
      panel.append(node("p", pages[0].manual, "note"));
    } else {
      const refresh = node("button", "刷新此来源");
      refresh.setAttribute("aria-label", "刷新此来源 " + site);
      refresh.disabled = state.busy;
      refresh.onclick = guard(() => refreshSource(site));
      head.append(refresh);
      for (const page of pages) {
        const row = node("div", "", "channel");
        const label = node("a", page.city || "公开列表");
        label.href = page.page;
        label.target = "_blank";
        label.rel = "noreferrer";
        const status = page.stale
          ? "显示上次结果"
          : page.error
            ? "更新失败"
            : page.lastSuccess
              ? page.attempts === 0
                ? "上次更新"
                : "正常"
              : page.manual
                ? "待确认"
                : "暂无记录";
        const rate = page.total
          ? Math.round((100 * page.successes) / page.total) +
            "%（" +
            page.successes +
            "/" +
            page.total +
            "）"
          : "—";
        const timing =
          page.elapsed != null ? (page.elapsed / 1000).toFixed(1) + " 秒" : "—";
        row.append(
          label,
          node("strong", status, page.error || page.stale ? "warning" : ""),
          node("span", page.lastSuccess ? page.count + " 条" : "—"),
          node("span", "成功率 " + rate),
          node(
            "span",
            "耗时 " +
              timing +
              (page.attempts > 1
                ? " · 重试 " + (page.attempts - 1) + " 次"
                : ""),
          ),
          node(
            "span",
            "上次成功更新 " + (page.lastSuccess ? fmt(page.lastSuccess) : "—"),
          ),
        );
        panel.append(row);
        if (page.error || page.manual)
          panel.append(
            node(
              "p",
              (page.checked ? fmt(page.checked) + " · " : "") +
                (page.error || page.manual),
              "note",
            ),
          );
      }
    }
    section.append(panel);
  }
}

function showHistory() {
  const history = $("#history");
  history.replaceChildren(node("h2", "更新记录"));
  function appendRuns(runs) {
    for (const run of runs) {
      const entry = node("details");
      const issues = run.coverage.filter(
        (p) => p.error || (p.manual && p.matched == null),
      ).length;
      entry.append(
        node(
          "summary",
          [
            fmt(run.checked),
            run.reason,
            run.count + " 条",
            "新增 " + run.added,
            "有变化 " + run.changed,
            issues + " 个页面待确认",
          ].join("　"),
        ),
      );
      entry.ontoggle = () => {
        if (!entry.open) return;
        entry.ontoggle = null;
        for (const p of run.coverage) {
          const page = node("p"),
            title = node(
              p.page ? "a" : "span",
              p.site +
                " · " +
                (p.page
                  ? decodeURI(p.page).split("/").slice(3).join("/") || "首页"
                  : ""),
            );
          if (p.page) {
            title.href = p.page;
            title.target = "_blank";
            title.rel = "noreferrer";
          }
          page.append(
            title,
            "　",
            p.error || "匹配 " + (p.matched ?? 0) + " 条 " + (p.manual || ""),
          );
          entry.append(page);
        }
        if (run.count) {
          const view = node("button", "查看本次收录");
          view.onclick = guard(() => navigate("discover", run.id));
          entry.append(view);
        }
      };
      history.append(entry);
    }
  }
  appendRuns(state.history);
  if (state.more) {
    const older = node("button", "更早的记录");
    older.onclick = guard(async () => {
      older.disabled = true;
      const currentPage = pageRequest;
      try {
        const batch = await api(
          "state?view=history&offset=" +
            history.querySelectorAll("details").length,
        );
        if (currentPage !== pageRequest) return;
        older.remove();
        appendRuns(batch.history);
        if (batch.more) history.append(older);
      } finally {
        older.disabled = false;
      }
    });
    history.append(older);
  }
  if (!state.history.length)
    history.append(node("p", "暂无更新记录"));
  else history.querySelector("details").open = true;
}
function busy(active) {
  $("#refresh").disabled = active;
  document
    .querySelectorAll("#health button")
    .forEach((b) => (b.disabled = active));
  const label = active ? "更新中…" : "立即刷新";
  $("#refresh span").textContent = label;
  $("#refresh").setAttribute("aria-label", label);
}
let pageRequest,
  firstView = true;
function highlight() {
  for (const button of document.querySelectorAll("[data-tab]")) {
    const selected = button.dataset.tab === tab;
    button.classList.toggle("active", selected);
    if (selected) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}
function loading() {
  highlight();
  $("#browse").hidden = $("#history").hidden = $("#health").hidden = true;
  $("#loading").textContent = snapshot
    ? "正在加载活动…"
    : "正在加载" + $("nav .active").textContent.trim() + "…";
  $("#loading").hidden = false;
}
async function load() {
  pageRequest?.abort();
  const request = (pageRequest = new AbortController());
  const view = tab === "saved" && favorites().size ? "bookmarks" : tab;
  const path = snapshot ? "state?run=" + snapshot : "state?view=" + view;
  let data;
  try {
    data = await api(path, null, request.signal);
  } catch (e) {
    if (request.signal.aborted) return;
    $("#loading").hidden = true;
    throw e;
  }
  if (request.signal.aborted) return;
  state = data;
  if (firstView && ["discover", "saved"].includes(tab)) restoreSearch();
  else setDateRange(dates, dateShortcut);
  firstView = false;
  copySearch.hidden = tab !== "discover";
  const entering = !$("#loading").hidden;
  $("#loading").hidden = true;
  busy(state.busy);
  $("#history").hidden = tab !== "history";
  $("#browse").hidden = tab === "history" || tab === "health";
  $("#health").hidden = tab !== "health";
  const stale = state.health.filter((p) => p.stale).length;
  const failed = state.health.filter((p) => p.error).length;
  $("#freshness").hidden =
    !!snapshot ||
    tab !== "discover" ||
    !(failed || state.expired || state.dedup);
  $("#freshness").textContent =
    [
      state.dedup
        ? "全站进行中 " + state.liveCount + " 场"
        : "",
      failed ? failed + " 个页面更新失败" : "",
      stale ? stale + " 个页面显示上次结果" : "",
      state.expired ? "近 30 天已结束 " + state.expired + " 场" : "",
    ]
      .filter(Boolean)
      .join(" · ") + "　";
  const check = node("button", "查看来源", "du-btn-link du-btn-xs");
  check.onclick = guard(() => navigate("health"));
  $("#freshness").append(check);
  $("#listTitle").textContent = tab === "saved" ? "我的收藏" : snapshot ? "当时收录" : "活动列表";
  const run = state.history.find((r) => r.id === state.active) || {
    checked: state.activeChecked,
  };
  $("#stamp").textContent = run.checked
    ? "更新于 " + fmt(run.checked).slice(5)
    : "暂无更新";
  $("#savedLogin").hidden = tab !== "saved" || bookmarks.loggedIn() || $("#memberButton").hidden;
  $("#snapshot").hidden = !snapshot;
  if (snapshot) {
    const back = node("button", "查看最新活动");
    back.onclick = guard(() => navigate("discover"));
    $("#snapshot").replaceChildren(
      fmt(run.checked) + " 收录 · 可能有重复",
      back,
    );
  }
  if (location.hash === "#timer") {
    history.replaceState(null, "", location.pathname);
    $("#timer").click();
  }
  if (tab === "health") showHealth();
  else if (tab === "history") showHistory();
  else updateFilters(true);
  if (entering && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const panel =
      tab === "history"
        ? $("#history")
        : tab === "health"
          ? $("#health")
          : $("#browse");
    panel.animate(
      [
        { opacity: 0.6, transform: "translateY(3px)" },
        { opacity: 1, transform: "none" },
      ],
      { duration: 150, easing: "ease-out" },
    );
  }
  if (!snapshot && state.history.length && state.active !== state.history[0].id)
    notify("未获取到活动，已显示上次结果。");
}
async function navigate(target, id = null) {
  if (state && target === tab && id === snapshot) return;
  stopSearch();
  state = null;
  cancelKeywordSearch();
  metrics?.clear();
  replaceCards();
  $("#history").replaceChildren();
  $("#health").replaceChildren();
  $("output").textContent = "";
  tab = target;
  history.replaceState(
    null,
    "",
    location.pathname + (target === "discover" ? "" : "#" + target),
  );
  snapshot = id;
  reset();
  notify();
  loading();
  window.scrollTo(0, 0);
  await load();
}
document
  .querySelectorAll("[data-tab]")
  .forEach((b) => (b.onclick = guard(() => navigate(b.dataset.tab))));
$("#refresh").onclick = guard(() => refreshSource());
async function refreshSource(site) {
  busy(true);
  try {
    await api("refresh", site ? { site } : {});
    notify("正在更新活动…");
    if (state) state.busy = true;
    clearTimeout(pollTimer);
    pollTimer = setTimeout(poll, 1200);
  } catch (e) {
    busy(false);
    throw e;
  }
}
let pollTimer;
async function poll() {
  try {
    if (!state) {
      if (!pageRequest || $("#loading").hidden) await load();
      return;
    }
    const currentPage = pageRequest;
    const status = await api("status");
    if (!state || currentPage !== pageRequest) return;
    if (status.busy) {
      state.busy = true;
      busy(true);
      return;
    }
    if (
      status.latest !== (state.history[0]?.id ?? null) ||
      state.busy !== status.busy
    ) {
      await load();
      if (!status.busy && state?.history[0]?.count)
        notify(
          "活动已更新，全站有 " + state.liveCount + " 场进行中的活动。",
        );
    }
  } catch (e) {
    notify("连接暂时中断，正在重试…");
  } finally {
    pollTimer = setTimeout(poll, state?.busy ? 2200 : 30000);
  }
}
$("#interval").onchange = () => {
  $("#at").hidden = $("#interval").value !== "0";
};
$("#timer").onclick = guard(async () => {
  if (!state) return;
  const admin = state.local || (await api("admin/session")).authenticated;
  $("#enabled").checked = state.timer.enabled;
  $("#at").value = state.timer.at;
  const minutes = state.timer.interval_minutes || 0;
  $("#interval").value = String(minutes);
  $("#interval").onchange();
  $("#enabled").disabled = $("#at").disabled = $("#interval").disabled = !admin;
  const frequency = minutes
    ? "每 " + minutes + " 分钟更新一次"
    : "每天 " + state.timer.at + " 更新";
  $("#saveTimer").hidden = !admin;
  $("#timerInfo").textContent =
    (state.timer.enabled ? frequency : "自动更新已关闭") +
    (admin ? "" : " · 仅管理员可修改");
  $("dialog").showModal();
});
$("#close").onclick = () => $("dialog").close();
$("#schedule").onsubmit = guard(async (e) => {
  e.preventDefault();
  $("dialog").close();
  await api("timer", {
    enabled: $("#enabled").checked,
    at: $("#at").value,
    interval_minutes: Number($("#interval").value),
  });
  await load();
  notify("自动更新设置已保存。");
});
$("#reset").onclick = () => {
  reset();
  updateFilters();
  $("#filters").scrollTop = 0;
  notify();
};
const compact = matchMedia("(max-width:900px)");
function toggleFilters(hidden) {
  $("#filters").hidden = hidden;
  $("#filterTitle").setAttribute("aria-expanded", !hidden);
}
toggleFilters(compact.matches);
compact.onchange = () => toggleFilters(compact.matches);
$("#filterTitle").append(icon("down"));
$("#filterTitle").onclick = () => toggleFilters(!$("#filters").hidden);
let searchDelay, pendingSearch;
function finishKeywordSearch() {
  if (!pendingSearch) return;
  clearTimeout(searchDelay);
  const send = pendingSearch;
  pendingSearch = null;
  send();
}
function cancelKeywordSearch() {
  clearTimeout(searchDelay);
  pendingSearch = null;
}
keyword.oninput = () => {
  pageSize = 30;
  syncSearchUrl();
  cancelKeywordSearch();

  stopSearch();
  typingTimer = setTimeout(() => render(false, "keyword"), 160);
};
sort.onchange = () => {
  pageSize = 30;
  render();
};
$("#suggest")
  .querySelectorAll("button")
  .forEach(
    (b) =>
      (b.onclick = () => {
        if ($("#chat button").disabled) return;
        reset();
        stopSearch();
        $("#chat input").value = b.textContent.trim();
        $("#chat").requestSubmit();
      }),
  );
$("#chat").onsubmit = guard(async (e) => {
  e.preventDefault();
  const input = $("#chat input"),
    question = input.value.trim(),
    button = $("#chat button");
  if (!state || !question || button.disabled) return;
  if (/^(重置|重新开始|清空条件)$/.test(question)) {
    $("#reset").click();
    input.value = "";
    return;
  }
  const version = ++chatVersion;
  const active = conditionList(true, (key) => state.labels[key]);
  if (keyword.value.trim()) active.push("搜索框关键词 · " + keyword.value.trim());
  const context = active.join("，");
  const answer = node("p", "搜索中…");
  thread.hidden = false;
  const preview = question.length > 600 ? question.slice(0, 600) + "…" : question;
  thread.append(node("p", preview), answer);
  thread.scrollTop = thread.scrollHeight;
  input.value = "";
  button.disabled = true;
  try {
    const data = await api("chat", { question, context });
    if (version !== chatVersion) return;
    if (data.reset) clearConditions();
    for (const [k, v] of Object.entries(data.changes)) {
      if (k === "dates") {
        setDateRange(v, requestedShortcut(question));
      } else if (k === "status") {
        if (tab === "discover" && !snapshot) periodView = v;
      } else if (k === "keywords") {
        expandTopics = Boolean(data.topicLabels?.length);
        topics = expandTopics ? data.topicLabels : v;
        keyword.value = "";
      } else if (k === "exclude") exclude = v;
      else filters[k] = k === "area" ? areaSelections(v) : v;
    }
    if (data.changes.exclude === undefined &&
        (data.changes.value?.includes("商业推广") || data.changes.promotion?.includes("高")))
      exclude = false;
    resolvePromotionFilters();
    // A city refinement should keep its parent area, but switching provinces
    // must not leave a contradictory area in the shared search.
    if (data.changes.city?.length && filters.area?.length && !data.changes.area) {
      const pairs = locationPairs(tab === "saved" || snapshot ? source() : null);
      const compatible = linkedOptions("city", pairs);
      if (compatible && !filters.city.every((city) => compatible.has(city)))
        filters.area = [];
    }
    const count = await updateFilters(false, "ai");
    if (version !== chatVersion) return;
    if (count == null) {
      answer.textContent = "搜索失败，请重试。";
      return;
    }
    const fallback = data.engine === "本地规则" && data.reply?.includes("已用本地规则")
      ? "已切换至基础搜索。" : "";
    const result = count
      ? "找到 " + count + " 场活动。"
      : "未找到匹配活动。";
    answer.textContent = fallback + result;
  } catch (error) {
    if (version === chatVersion && !input.value) input.value = question;
    answer.textContent = errorMessage(error);
  } finally {
    button.disabled = false;
    thread.scrollTop = thread.scrollHeight;
  }
});
// Pasting another link that only changes the fragment does not reload the page.
window.addEventListener("hashchange", () => location.reload());
loading();
bookmarks.start().finally(poll);
