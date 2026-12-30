import { bindNavigation, compact } from "../components/navigation.js";
import { icon, $, notify, node } from "../components/dom.js";
import {
  track,
  guard,
  navigate,
  saveSearchState,
  refreshSource,
  restrictedView,
  load,
  reset,
  updateFilters,
  cancelKeywordSearch,
  stopSearch,
  scheduleKeywordSearch,
  render,
  conditionList,
  clearConditions,
  loading,
  bookmarks,
  poll,
} from "./discover.js";
import { PAGE_SIZE, browse } from "../stores/browse.js";
import { api, errorMessage } from "../api/radar.js";
import { keyword, sort, thread } from "../components/controls.js";

import {
  bindDateButtons,
  setDateRange,
  requestedShortcut,
  areaSelections,
  resolvePromotionFilters,
  locationPairs,
  linkedOptions,
} from "../components/filters.js";
import { source } from "../stores/catalog.js";

document.querySelectorAll("[data-icon]").forEach((i) => i.replaceWith(icon(i.dataset.icon)));

for (const button of document.querySelectorAll("#suggest button")) {
  const spark = icon("stars");
  spark.classList.add("text-primary");
  button.prepend(spark);
}

document.querySelector("a.skill")?.addEventListener("click", () => track("skill_entry"));

document
  .querySelectorAll("[data-tab]")
  .forEach((b) => (b.onclick = guard(() => navigate(b.dataset.tab))));

$("#refresh").onclick = guard(() => refreshSource());

$("#interval").onchange = () => {
  $("#at").hidden = $("#interval").value !== "0";
};

$("#timer").onclick = guard(async () => {
  if (!browse.data) return;
  const admin = browse.data.local || (await api("admin/session")).authenticated;
  $("#enabled").checked = browse.data.timer.enabled;
  $("#at").value = browse.data.timer.at;
  const minutes = browse.data.timer.interval_minutes || 0;
  $("#interval").value = String(minutes);
  $("#interval").onchange();
  $("#enabled").disabled = $("#at").disabled = $("#interval").disabled = !admin;
  const frequency = minutes
    ? "每 " + minutes + " 分钟更新一次"
    : "每天 " + browse.data.timer.at + " 更新";
  $("#saveTimer").hidden = !admin;
  $("#timerInfo").textContent =
    (browse.data.timer.enabled ? frequency : "自动更新已关闭") + (admin ? "" : " · 仅管理员可修改");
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

bindNavigation();

function toggleFilters(hidden) {
  $("#filters").hidden = hidden;
  $("#filterTitle").setAttribute("aria-expanded", !hidden);
}

toggleFilters(compact.matches);

compact.onchange = () => toggleFilters(compact.matches);

$("#filterTitle").append(icon("down"));

$("#filterTitle").onclick = () => toggleFilters(!$("#filters").hidden);

function matchOrder() {
  if (browse.manualOrder) return;
  sort.value = keyword.value.trim() || browse.topics.length ? "relevance" : "date";
}

keyword.oninput = () => {
  matchOrder();
  browse.pageSize = PAGE_SIZE;
  saveSearchState();
  cancelKeywordSearch();
  scheduleKeywordSearch();
};

sort.onchange = () => {
  browse.manualOrder = true;
  browse.pageSize = PAGE_SIZE;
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
  if (!browse.data || !question || button.disabled) return;
  if (/^(重置|重新开始|清空条件)$/.test(question)) {
    $("#reset").click();
    input.value = "";
    return;
  }
  const version = ++browse.chatVersion;
  const active = conditionList(true, (key) => browse.data.labels[key]);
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
    const data = await api("chat", {
      question,
      context,
    });
    if (version !== browse.chatVersion) return;
    if (data.reset) clearConditions();
    for (const [k, v] of Object.entries(data.changes)) {
      if (k === "dates") {
        setDateRange(v, requestedShortcut(question));
      } else if (k === "status") {
        if (browse.tab === "discover" && !browse.snapshot) browse.periodView = v;
      } else if (k === "keywords") {
        browse.expandTopics = Boolean(data.topicLabels?.length);
        browse.topics = browse.expandTopics ? data.topicLabels : v;
        keyword.value = "";
        matchOrder();
      } else if (k === "exclude") browse.exclude = v;
      else browse.filters[k] = k === "area" ? areaSelections(v) : v;
    }
    if (
      data.changes.exclude === undefined &&
      (data.changes.value?.includes("商业推广") || data.changes.promotion?.includes("高"))
    )
      browse.exclude = false;
    resolvePromotionFilters();
    // A city refinement should keep its parent area, but switching provinces
    // must not leave a contradictory area in the saved search.
    if (data.changes.city?.length && browse.filters.area?.length && !data.changes.area) {
      const pairs = locationPairs(
        browse.tab === "saved" || browse.snapshot ? source(bookmarks.items) : null,
      );
      const compatible = linkedOptions("city", pairs);
      if (compatible && !browse.filters.city.every((city) => compatible.has(city)))
        browse.filters.area = [];
    }
    const count = await updateFilters(false, "ai");
    if (version !== browse.chatVersion) return;
    if (count == null) {
      answer.textContent = "搜索失败，请重试。";
      return;
    }
    const fallback =
      data.engine === "本地规则" && data.reply?.includes("已用本地规则")
        ? "已切换至基础搜索。"
        : "";
    const result = count ? "找到 " + count + " 场活动。" : "未找到匹配活动。";
    answer.textContent = fallback + result;
  } catch (error) {
    if (version === browse.chatVersion && !input.value) input.value = question;
    answer.textContent = errorMessage(error);
  } finally {
    button.disabled = false;
    thread.scrollTop = thread.scrollHeight;
  }
});
// Pasting another link that only changes the fragment does not reload the page.
window.addEventListener("hashchange", () => location.reload());

bindDateButtons(updateFilters);
loading();

// Load public results immediately. Resolve private views after the session.
const session = bookmarks.start();
if (restrictedView() || browse.tab === "saved" || location.hash === "#admin-login")
  session.finally(poll);
else poll();
