import { PAGE_SIZE, browse, remoteLocations, eventStatuses, maxSearchTerms } from "./browse.js";

import { areaSelections, resolvePromotionFilters } from "./filters.js";

// New links store only user labels. Legacy topic= links and literal queries
// already contain exact search terms, so never broaden those on restore.
function topicKey(word) {
  return word.normalize("NFKC").toLowerCase().trim().replace(/\s+/g, " ");
}

function topicGroup(label) {
  const key = topicKey(label);
  return browse.data.topicGroups?.find((group) => group.some((term) => topicKey(term) === key));
}

function topicLabels() {
  const labels = new Map();
  for (const topic of browse.topics) {
    const key = topicGroup(topic) || topicKey(topic);
    if (!labels.has(key)) labels.set(key, topic);
  }
  return [...labels.values()];
}

function saveSearchState(keyword, sort) {
  if (!browse.data || !["discover", "saved"].includes(browse.tab)) return;
  const params = new URLSearchParams();
  const text = new URLSearchParams();
  if (browse.snapshot) params.set("run", browse.snapshot);
  for (const key of Object.keys(browse.data.labels))
    for (const value of browse.filters[key] || []) params.append(key, value);
  if (browse.periodView !== "全部") params.set("status", browse.periodView);
  if (browse.dates[0]) params.set("from", browse.dates[0]);
  if (browse.dates[1]) params.set("to", browse.dates[1]);
  if (browse.dateShortcut && browse.dateShortcut !== "all")
    params.set("range", browse.dateShortcut);
  if (browse.exclude) params.set("exclude", "1");
  if (sort !== "date" || browse.manualOrder) params.set("sort", sort);
  if (keyword) text.set("q", keyword);
  for (const topic of browse.topics) text.append(browse.expandTopics ? "subject" : "topic", topic);
  const view = {
    params: params.toString(),
    text: text.toString(),
    pageSize: browse.pageSize,
    expandedSites: browse.expandedSites,
  };
  const previous = history.state;
  if (Object.keys(view).some((key) => view[key] !== previous?.[key]))
    history.replaceState(view, "");
}

function restoreSearch(getRows, setDateRange) {
  const view = history.state;
  if (
    Number.isInteger(view?.pageSize) &&
    view.pageSize >= PAGE_SIZE &&
    view.pageSize <= 50000 &&
    (view.pageSize % PAGE_SIZE === 0 || view.pageSize % 30 === 0)
  )
    // Restore the visible prefix of older 30-card history entries as whole pages.
    browse.pageSize = Math.ceil(view.pageSize / PAGE_SIZE) * PAGE_SIZE;
  browse.expandedSites = view?.expandedSites === true;
  const params = new URLSearchParams(view?.params);
  const text = new URLSearchParams(view?.text);
  const localRows = browse.tab === "saved" || browse.snapshot ? getRows() : [];
  for (const key of Object.keys(browse.data.labels)) {
    if (!params.has(key)) continue;
    const supported = new Set(browse.data.options[key] || []);
    for (const row of localRows) for (const value of row.tags?.[key] || []) supported.add(value);
    if (key === "area") for (const area of browse.data.knownAreas || []) supported.add(area);
    if (key === "site") browse.data.health.forEach((page) => supported.add(page.site));
    supported.add(browse.data.unknown);
    // City choices come from the current snapshot. An older link may refer to
    // a city with no current events. Dropping it would broaden the search.
    const values = [...new Set(params.getAll(key))]
      .filter(
        (value) =>
          supported.has(value) ||
          (key === "city" && /^[\p{L}\p{M} ·-]{1,40}$/u.test(value) && value.trim()),
      )
      .slice(0, 500);
    if (values.length) browse.filters[key] = key === "area" ? areaSelections(values) : values;
  }
  // Migrate old online-only location links to the format filter.
  for (const key of ["area", "city"]) {
    if (!params.getAll(key).some((value) => remoteLocations.has(value))) continue;
    browse.filters[key] = (browse.filters[key] || []).filter(
      (value) => !remoteLocations.has(value),
    );
    if (!browse.filters[key].length && !browse.filters.format?.length)
      browse.filters.format = ["线上"];
  }
  const rawStatus = params.get("status");
  const status =
    rawStatus === "近30天已结束" ? "已结束" : rawStatus === "未结束" ? "进行中" : rawStatus;
  if (browse.tab === "discover" && !browse.snapshot && eventStatuses.includes(status))
    browse.periodView = status;
  const bounds = ["from", "to"].map((key) => {
    const value = params.get(key);
    if (!/^[1-9]\d{3}-\d{2}-\d{2}$/.test(value)) return "";
    const day = new Date(value + "T00:00:00Z");
    return Number.isFinite(day.getTime()) && day.toISOString().startsWith(value) ? value : "";
  });
  setDateRange(bounds, params.get("range"));
  browse.exclude = params.get("exclude") === "1";
  resolvePromotionFilters();
  const order = params.get("sort");

  const keyword = (text.get("q") || "").slice(0, 500);
  browse.expandTopics = text.has("subject");
  const names = text.getAll(browse.expandTopics ? "subject" : "topic");
  browse.topics = [...new Set(names.filter(Boolean))]
    .slice(0, browse.expandTopics ? 12 : maxSearchTerms)
    .map((topic) => [...topic].slice(0, 500).join(""));
  return { order, keyword };
}
export { saveSearchState, topicLabels, topicGroup, topicKey, restoreSearch };
