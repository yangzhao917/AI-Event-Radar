import { rankedFilters, areaSelections, resolvePromotionFilters } from "../stores/filters.js";
import { PAGE_SIZE, browse, eventStatuses, remoteLocations } from "../stores/browse.js";
import { node, icon, $ } from "./dom.js";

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

export function bindDateButtons(updateFilters) {
  for (const button of dateButtons) {
    button.onclick = () => {
      browse.dateShortcut = button.dataset.range;
      browse.dates = shortcutDates(browse.dateShortcut, browse.data.today);
      updateFilters();
    };
  }
}
function setDateRange(bounds, preferred) {
  browse.dates = bounds;
  const matches = [...dateButtons]
    .map((button) => button.dataset.range)
    .filter((range) =>
      shortcutDates(range, browse.data.today).every((d, i) => d === browse.dates[i]),
    );
  browse.dateShortcut = matches.includes(preferred) ? preferred : matches[0] || null;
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
    const bounds = shortcutDates(range, browse.data.today);
    button.title = range === "all" ? "清除日期筛选" : bounds.join(" 至 ");
    button.setAttribute("aria-pressed", range === browse.dateShortcut);
  }
}
// Group missing information for display while keeping source tags for queries.
// Keep the original labels in AI context so follow-ups still recognize prior filters.
const displayLabels = {
  活动属性: "活动类型",
  准入: "报名要求",
  活动价值线索: "活动特点",
};

function filterTitle(key) {
  return displayLabels[browse.data.labels[key]] || browse.data.labels[key];
}

function filterLabel(group, value) {
  if (value === browse.data.unknown || value === "其他") return "其他";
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
  return browse.data.citiesByArea ? Object.entries(browse.data.citiesByArea) : null;
}

function linkedOptions(name, pairs) {
  if (!pairs) return null;
  const { area = [], city = [] } = browse.filters;
  if (name === "city" && area.length)
    return new Set(pairs.flatMap(([key, names]) => (area.includes(key) ? names : [])));
  if (name === "area" && city.length)
    return new Set(
      pairs.filter(([, names]) => names.some((v) => city.includes(v))).map(([key]) => key),
    );
  return null;
}

const supportsPopover = "showPopover" in HTMLElement.prototype;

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
    for (const button of options) button.hidden = !button.textContent.toLowerCase().includes(term);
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
  const labels = selectedLabels(name, browse.filters[name] || []);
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
  return node(
    "button",
    option,
    "bg-white border-base-300 aria-pressed:bg-primary! aria-pressed:text-white! aria-pressed:border-primary!",
  );
}

function filterPanel(facets, { updateFilters, render, saveSearchState }) {
  const scroll = $("#filters").scrollTop;
  syncDateButtons();
  const panel = $("#filters");
  const activeMenu = supportsPopover ? panel.querySelector(".location-menu:popover-open") : null;
  const searchTerm = activeMenu?.querySelector("input").value;
  const listScroll = activeMenu?.querySelector(".switches").scrollTop;
  const focusedLabel = document.activeElement.getAttribute("aria-label");
  panel.replaceChildren();
  if (
    browse.tab === "discover" &&
    !browse.snapshot &&
    (facets.status?.length || browse.periodView !== "全部")
  ) {
    const group = node("div", "", "group"),
      choices = node("div", "", "switches");
    const statuses = ["全部", ...eventStatuses];
    for (const option of statuses) {
      if (option !== "全部" && option !== browse.periodView && !facets.status?.includes(option))
        continue;
      const btn = filterChoice(option);
      btn.setAttribute("aria-pressed", browse.periodView === option);
      btn.setAttribute("aria-label", "活动状态 " + option);
      if (option === "进行中") btn.title = "包括即将开始和正在举办的活动，报名可能已截止";
      btn.onclick = () => {
        browse.periodView = option;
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
    if (!browse.data.labels[name]) continue;
    const block = node("div", "", "group"),
      buttons = node("div", "", "switches");
    const choices = browse.filters[name] || [];
    const available = new Set([...(facets[name] || []), ...choices]);
    if (name === "city") {
      for (const city of available)
        if (
          remoteLocations.has(city) ||
          city === browse.data.unknown ||
          /^(全国|中国|中国大陆|海外|港澳台|台湾|其他|[A-Z]{2})$/.test(city)
        )
          available.delete(city);
    }
    const ranked = rankedFilters.has(name);
    const ordered = ranked
      ? available
      : new Set([...(browse.data.options[name] || []), ...available]);
    const options = [...ordered].filter((v) => available.has(v) && filterLabel(name, v) !== "其他");
    const other = [...available].filter((v) => filterLabel(name, v) === "其他");
    const heading = node("div", "", "filter-heading");
    const title = filterTitle(name);
    heading.append(filterName(title, name));
    block.append(heading);
    const addChoice = (option, values = [option]) => {
      const button = filterChoice(option || "全部");
      const selected = option ? values.some((v) => choices.includes(v)) : !choices.length;
      button.setAttribute("aria-pressed", selected);
      button.setAttribute("aria-label", title + " " + button.textContent);
      if (option === "其他") button.title = "活动介绍中未说明，或不属于以上类别";
      button.onclick = () => {
        browse.filters[name] = !option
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
    const visible = collapsible && !browse.expandedSites ? options.slice(0, 4) : options;
    for (const option of new Set([...visible, ...choices]))
      if (options.includes(option)) addChoice(option);
    if (other.length) addChoice("其他", other);
    if (locationFilter && supportsPopover) {
      locationDropdown(block, name, title, buttons);
    } else {
      if (collapsible) {
        block.classList.add("ranked-filter");
        const hiddenCount = Math.max(0, options.length - visible.length);
        const toggle = node(
          "button",
          browse.expandedSites ? "收起" : "更多（" + hiddenCount + "）",
          "filter-toggle",
        );
        toggle.setAttribute("aria-label", browse.expandedSites ? "收起来源" : "更多来源");
        toggle.setAttribute("aria-expanded", browse.expandedSites);
        toggle.onclick = () => {
          browse.expandedSites = !browse.expandedSites;
          saveSearchState();
          filterPanel(facets, { updateFilters, render, saveSearchState });
          panel.querySelector(".filter-toggle")?.focus({
            preventScroll: true,
          });
        };
        heading.append(toggle);
        if (browse.expandedSites) block.append(optionSearch(title, buttons));
      }
      block.append(buttons);
    }
    // Missing location tags are valid for online events. Other groups always
    // have at least one tag, so "其他" alone would be identical to "全部".
    const unknownOnly = !locationFilter && !options.length && !choices.length;
    if ((available.size || choices.length) && !unknownOnly) panel.append(block);
    if (name === "fee") {
      const range = node("div", "", "group"),
        fields = node("div", "", "switches");
      range.append(filterName("开场日期", "calendar"), fields);
      browse.dates.forEach((v, i) => {
        const input = node("input");
        input.type = "date";
        input.className = "du-input du-input-sm min-w-0 flex-1 px-1";
        input.value = v;
        input.setAttribute("aria-label", i ? "结束日期" : "开始日期");
        input.onchange = () => {
          browse.dates[i] = input.value;
          setDateRange(browse.dates);
          syncDateButtons();
          browse.pageSize = PAGE_SIZE;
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
  check.checked = browse.exclude;
  check.onchange = () => {
    browse.exclude = check.checked;
    resolvePromotionFilters();
    browse.pageSize = PAGE_SIZE;
    render();
  };
  label.append(check, " 隐藏疑似商业推广的活动");
  label.hidden = !browse.exclude && facets.promotionFilter?.length !== 2;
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
    (focused || input).focus({
      preventScroll: true,
    });
  }
}
export {
  areaSelections,
  setDateRange,
  resolvePromotionFilters,
  syncDateButtons,
  filterTitle,
  selectedLabels,
  rankedFilters,
  filterPanel,
  displayLabels,
  requestedShortcut,
  locationPairs,
  linkedOptions,
};
