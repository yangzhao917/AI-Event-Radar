import { browse } from "../stores/browse.js";
import { api, errorMessage } from "../api/radar.js";
import { notify, $, node, fmt } from "../components/dom.js";
import { sourceUrls, source, results } from "../stores/catalog.js";
import { replaceCards, eventCard, eventList, masonry, cardSizes } from "../components/cards.js";
import { keyword, sort, thread } from "../components/controls.js";
import {
  topicLabels,
  saveSearchState as persistSearch,
  topicGroup,
  topicKey,
  restoreSearch,
} from "../stores/search.js";
import {
  syncDateButtons,
  filterTitle,
  selectedLabels,
  filterPanel,
  displayLabels,
  setDateRange,
} from "../components/filters.js";
import { showHealth } from "./health.js";
import { showHistory } from "./history.js";

const metrics = window.radarMetrics;

const track = (kind, data) => metrics?.track(kind, data);

function activityAction(item, kind) {
  finishKeywordSearch();
  if (browse.tab === "discover" && !browse.snapshot) metrics?.expose(item.url);
  track(kind, {
    url: item.url,
  });
}

function countClick(a, item, kind) {
  const hit = () => activityAction(item, kind);
  a.addEventListener("click", hit);
  a.addEventListener("auxclick", (e) => {
    if (e.button === 1) hit();
  });
}
export function saveSearchState() {
  persistSearch(keyword.value, sort.value);
}

const bookmarkButtons = new WeakMap();

const bookmarks = memberBookmarks({
  api,
  notify,
  sourceUrls,
  errorMessage,
  redraw: async () => {
    if (!browse.data) return;
    if (browse.tab === "saved") {
      stopSearch();
      replaceCards();
      $("output").textContent = "";
      browse.data.items = [];
      await load();
    } else if (browse.tab === "discover") {
      // Keep pagination, scroll position and expanded details intact.
      const saved = bookmarks.items();
      for (const button of document.querySelectorAll("#rows .mark"))
        bookmarkButtons.get(button)?.(saved);
    }
  },
});

const favorites = bookmarks.items;
const guard = (fn) => async (event) => {
  try {
    await fn(event);
  } catch (e) {
    if (e.name !== "AbortError") notify(errorMessage(e));
  }
};

const cardActions = {
  countClick,
  bookmarks,
  bookmarkButtons,
  guard,
  activityAction,
  updateFilters,
  metrics,
};

function clearConditions() {
  cancelKeywordSearch();
  browse.filters = {};
  browse.periodView = "全部";
  browse.expandedSites = false;
  browse.dates = ["", ""];
  browse.dateShortcut = "all";
  browse.topics = [];
  browse.expandTopics = false;
  browse.exclude = false;
  keyword.value = "";
  sort.value = "date";
}

function reset() {
  clearConditions();
  thread.replaceChildren();
  thread.hidden = true;
  browse.chatVersion++;
  browse.pageSize = 30;
}

function recordSearch(total, mode) {
  if (browse.tab === "discover" && !browse.snapshot)
    track("search", {
      total,
      mode,
      keyword: keyword.value || topicLabels().join(" "),
      filters: browse.filters,
      period: browse.periodView,
      exclude: browse.exclude,
    });
}

function updateFilters(initial = false, mode = "filter") {
  if (!initial) cancelKeywordSearch();
  syncDateButtons();
  if (!initial) browse.pageSize = 30;
  return render(initial, initial ? null : mode);
}

function conditionList(includeTopics = true, label = filterTitle, groups = browse.filters) {
  const choices = Object.entries(groups)
    .filter(([, v]) => v.length)
    .map(([k, v]) => label(k) + " · " + selectedLabels(k, v).join(" 或 "));
  if (browse.periodView !== "全部") choices.push(browse.periodView);
  if (browse.dates.some(Boolean))
    choices.push((browse.dates[0] || "不限") + " 至 " + (browse.dates[1] || "不限"));
  if (includeTopics && browse.topics.length) choices.push(topicLabels().join(" 或 "));
  if (browse.exclude) choices.push("排除推广");
  return choices;
}

function eventQuery(limit) {
  return {
    filters: browse.filters,
    period: browse.periodView,
    dates: browse.dates,
    topics: browse.topics,
    expandTopics: browse.expandTopics && browse.topics.length > 0,
    exclude: browse.exclude,
    keyword: keyword.value,
    sort: sort.value,
    limit,
  };
}

const more = $("#more");

const progress = $("#more span");

const retry = $("#more button");

let stopPagination;

function watchNextPage(rows, total, remote) {
  const loaded = Math.min(browse.pageSize, rows.length);
  if (loaded >= total || !loaded) return;
  const request = new AbortController();
  const params = remote ? structuredClone(eventQuery(30)) : null;
  let offset = loaded;
  let lastUrl = rows[offset - 1].url;
  let busy = false;
  const observer = new IntersectionObserver(
    ([entry]) => {
      if (entry.isIntersecting && retry.hidden) appendPage();
    },
    {
      rootMargin: "0px 0px 480px",
    },
  );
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
        const page = await api(
          "events",
          {
            ...params,
            offset,
          },
          request.signal,
        );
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
      const cards = items.map((item) => eventCard(item, saved, cardActions));
      eventList.append(...cards);
      masonry?.appended(cards);
      for (const card of cards) cardSizes.observe(card);
      offset += items.length;
      lastUrl = items.at(-1).url;
      browse.pageSize = Math.ceil(offset / 30) * 30;
      saveSearchState();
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

export function scheduleKeywordSearch() {
  stopSearch();
  typingTimer = setTimeout(() => render(false, "keyword"), 160);
}
function stopSearch() {
  stopPagination?.();
  stopPagination = null;
  clearTimeout(typingTimer);
  searchRequest?.abort();
  $(".results").removeAttribute("aria-busy");
}

async function render(initial = false, mode = null) {
  if (!browse.data || browse.tab === "history" || browse.tab === "health") return;
  stopSearch();
  saveSearchState();
  const remote = browse.tab === "discover" && !browse.snapshot;
  let rows, total, alternatives, facets;
  if (remote) {
    let page = browse.data;
    if (
      !initial ||
      browse.periodView !== "全部" ||
      Object.values(browse.filters).some((v) => v.length) ||
      keyword.value ||
      sort.value !== "date" ||
      browse.dates.some(Boolean) ||
      browse.topics.length ||
      browse.exclude ||
      browse.pageSize > 30
    ) {
      const request = (searchRequest = new AbortController());
      $(".results").setAttribute("aria-busy", "true");
      try {
        page = await api("events", eventQuery(browse.pageSize), request.signal);
      } catch (e) {
        if (e.name !== "AbortError") notify("没能更新列表，暂时显示上次的结果。" + errorMessage(e));
        return;
      } finally {
        if (request === searchRequest) $(".results").removeAttribute("aria-busy");
      }
      if (request.signal.aborted) return;
    }
    rows = page.items;
    total = page.total;
    alternatives = page.alternatives;
    facets = page.facets || browse.data.options;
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
    ({ rows, facets } = results(favorites, keyword.value, sort.value));
    total = rows.length;
  }
  filterPanel(facets, { updateFilters, render, saveSearchState });
  const saved = favorites();
  const intro = $("#intro");
  intro.hidden = browse.tab !== "saved" || bookmarks.loggedIn() || !saved.size;
  $("output").textContent = total;
  metrics?.clear();
  replaceCards(rows.slice(0, browse.pageSize).map((row) => eventCard(row, saved, cardActions)));
  if (!rows.length) {
    const hint = alternatives?.length
      ? alternatives
          .map(({ label, count }) => `去掉「${displayLabels[label] || label}」可看 ${count} 场`)
          .join("，或") + "。"
      : conditionList().length || keyword.value.trim()
        ? "试试减少筛选条件。"
        : "";
    const empty = node("div", "", "empty");
    if (browse.tab === "saved" && !saved.size) {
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
  const visible = {
    ...browse.filters,
  };
  const extra = [];
  for (const key of ["value", ...Object.keys(browse.data.ratings)]) {
    const values = visible[key];
    if (!values?.length) continue;
    delete visible[key];
    const label = filterTitle(key) + " · " + selectedLabels(key, values).join(" 或 ");
    const remove = node("button", label, "topic");
    remove.setAttribute("aria-label", "取消筛选 " + label);
    remove.onclick = () => {
      delete browse.filters[key];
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
      browse.topics = browse.topics.filter((word) =>
        group ? topicGroup(word) !== group : topicKey(word) !== topicKey(label),
      );
      updateFilters();
    };
    chosen.append(remove);
  });
  if (browse.filters.area?.length) {
    const clearArea = node("button", "取消地区限制");
    clearArea.onclick = () => {
      browse.filters.area = [];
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

function busy(active) {
  $("#refresh").disabled = active;
  document.querySelectorAll("#health button").forEach((b) => (b.disabled = active));
  const label = active ? "更新中…" : "立即刷新";
  $("#refresh span").textContent = label;
  $("#refresh").setAttribute("aria-label", label);
}

let pageRequest,
  firstView = true;

function highlight() {
  for (const button of document.querySelectorAll("[data-tab]")) {
    const selected = button.dataset.tab === browse.tab;
    button.classList.toggle("active", selected);
    if (selected) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

function loading() {
  highlight();
  $("#browse").hidden = $("#history").hidden = $("#health").hidden = true;
  $("#loading").textContent = browse.snapshot
    ? "正在加载活动…"
    : "正在加载" + $("nav .active").textContent.trim() + "…";
  $("#loading").hidden = false;
}

async function load() {
  pageRequest?.abort();
  const request = (pageRequest = new AbortController());
  const view = browse.tab === "saved" && favorites().size ? "bookmarks" : browse.tab;
  const path = browse.snapshot ? "state?run=" + browse.snapshot : "state?view=" + view;
  let data;
  try {
    data = await api(path, null, request.signal);
  } catch (e) {
    if (request.signal.aborted) return;
    $("#loading").hidden = true;
    throw e;
  }
  if (request.signal.aborted) return;
  browse.data = data;
  if (firstView && ["discover", "saved"].includes(browse.tab)) {
    const restored = restoreSearch(() => source(favorites), setDateRange);
    sort.value = [...sort.options].some((o) => o.value === restored.order)
      ? restored.order
      : "date";
    keyword.value = restored.keyword;
  } else setDateRange(browse.dates, browse.dateShortcut);
  firstView = false;
  const entering = !$("#loading").hidden;
  $("#loading").hidden = true;
  busy(browse.data.busy);
  $("#history").hidden = browse.tab !== "history";
  $("#browse").hidden = browse.tab === "history" || browse.tab === "health";
  $("#health").hidden = browse.tab !== "health";
  const stale = browse.data.health.filter((p) => p.stale).length;
  const failed = browse.data.health.filter((p) => p.error).length;
  $("#freshness").hidden =
    !!browse.snapshot ||
    browse.tab !== "discover" ||
    !(failed || browse.data.expired || browse.data.dedup);
  $("#freshness").textContent =
    [
      browse.data.dedup ? "全站进行中 " + browse.data.liveCount + " 场" : "",
      failed ? failed + " 个页面更新失败" : "",
      stale ? stale + " 个页面显示上次结果" : "",
      browse.data.expired ? "近 30 天已结束 " + browse.data.expired + " 场" : "",
    ]
      .filter(Boolean)
      .join(" · ") + "　";
  const check = node("button", "查看来源", "du-btn-link du-btn-xs");
  check.onclick = guard(() => navigate("health"));
  $("#freshness").append(check);
  $("#listTitle").textContent =
    browse.tab === "saved" ? "我的收藏" : browse.snapshot ? "当时收录" : "活动列表";
  const run = browse.data.history.find((r) => r.id === browse.data.active) || {
    checked: browse.data.activeChecked,
  };
  $("#stamp").textContent = run.checked ? "更新于 " + fmt(run.checked).slice(5) : "暂无更新";
  $("#savedLogin").hidden =
    browse.tab !== "saved" || bookmarks.loggedIn() || $("#memberButton").hidden;
  $("#snapshot").hidden = !browse.snapshot;
  if (browse.snapshot) {
    const back = node("button", "查看最新活动");
    back.onclick = guard(() => navigate("discover"));
    $("#snapshot").replaceChildren(fmt(run.checked) + " 收录 · 可能有重复", back);
  }
  if (location.hash === "#timer") {
    history.replaceState(null, "", location.pathname);
    $("#timer").click();
  }
  if (browse.tab === "health") showHealth(guard, refreshSource);
  else if (browse.tab === "history") showHistory(guard, navigate, () => pageRequest);
  else updateFilters(true);
  if (entering && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const panel =
      browse.tab === "history"
        ? $("#history")
        : browse.tab === "health"
          ? $("#health")
          : $("#browse");
    panel.animate(
      [
        {
          opacity: 0.6,
          transform: "translateY(3px)",
        },
        {
          opacity: 1,
          transform: "none",
        },
      ],
      {
        duration: 150,
        easing: "ease-out",
      },
    );
  }
  if (
    !browse.snapshot &&
    browse.data.history.length &&
    browse.data.active !== browse.data.history[0].id
  )
    notify("未获取到活动，已显示上次结果。");
}

async function navigate(target, id = null) {
  if (browse.data && target === browse.tab && id === browse.snapshot) return;
  stopSearch();
  browse.data = null;
  cancelKeywordSearch();
  metrics?.clear();
  replaceCards();
  $("#history").replaceChildren();
  $("#health").replaceChildren();
  $("output").textContent = "";
  browse.tab = target;
  history.replaceState(null, "", location.pathname + (target === "discover" ? "" : "#" + target));
  browse.snapshot = id;
  reset();
  notify();
  loading();
  window.scrollTo(0, 0);
  await load();
}

async function refreshSource(site) {
  busy(true);
  try {
    await api(
      "refresh",
      site
        ? {
            site,
          }
        : {},
    );
    notify("正在更新活动…");
    if (browse.data) browse.data.busy = true;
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
    if (!browse.data) {
      if (!pageRequest || $("#loading").hidden) await load();
      return;
    }
    const currentPage = pageRequest;
    const status = await api("status");
    if (!browse.data || currentPage !== pageRequest) return;
    if (status.busy) {
      browse.data.busy = true;
      busy(true);
      return;
    }
    if (
      status.latest !== (browse.data.history[0]?.id ?? null) ||
      browse.data.busy !== status.busy
    ) {
      await load();
      if (!status.busy && browse.data?.history[0]?.count)
        notify("活动已更新，全站有 " + browse.data.liveCount + " 场进行中的活动。");
    }
  } catch (e) {
    notify("连接暂时中断，正在重试…");
  } finally {
    pollTimer = setTimeout(poll, browse.data?.busy ? 2200 : 30000);
  }
}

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
export {
  track,
  favorites,
  updateFilters,
  render,
  bookmarks,
  guard,
  refreshSource,
  navigate,
  load,
  reset,
  cancelKeywordSearch,
  stopSearch,
  conditionList,
  clearConditions,
  loading,
  poll,
};
