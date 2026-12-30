// Keep the first page aligned with DISCOVERY_PAGE_SIZE in scripts/radar_cache.py.
export const PAGE_SIZE = 16;

sessionStorage.removeItem("radarManager");

if (location.hash.startsWith("#manage=")) history.replaceState(null, "", location.pathname);

// Match MAX_SEARCH_TERMS in scripts/conversation.py, including aliases.
const maxSearchTerms = 48;

const eventStatuses = ["进行中", "已结束"];

const remoteLocations = new Set(["线上", "在线", "线上+线下"]);

const initialTab = location.hash.slice(1).split("&", 1)[0];
// Import legacy search links once. Reloads use the current history entry.
if (location.search || location.hash.includes("=")) {
  const params = location.search.slice(1);
  const text = location.hash.slice(1);
  const route = ["saved", "history", "health", "timer"].includes(initialTab)
    ? "#" + initialTab
    : "";
  history.replaceState(
    {
      params,
      text,
    },
    "",
    location.pathname + route,
  );
}

const initialRun = new URLSearchParams(history.state?.params).get("run");

const initialView = ["health", "history", "saved"].includes(initialTab) ? initialTab : "discover";
const browse = {
  data: undefined,
  tab: initialView,
  snapshot:
    initialView === "discover" && /^[1-9]\d{0,14}$/.test(initialRun) ? Number(initialRun) : null,
  filters: {},
  dates: ["", ""],
  dateShortcut: "all",
  topics: [],
  expandTopics: false,
  periodView: "全部",
  expandedSites: false,
  pageSize: PAGE_SIZE,
  exclude: false,
  chatVersion: 0,
};
export { browse, remoteLocations, eventStatuses, maxSearchTerms };
