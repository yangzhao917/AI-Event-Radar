import { $ } from "./dom.js";
import { adminState } from "../stores/dashboard.js";

const tabs = [...document.querySelectorAll("#reportTabs [role=tab]")];
const periods = [...document.querySelectorAll(".periods button")];

// Retain just the selection on this history entry. Never persist an admin response.
export function restoreSelection() {
  const saved = history.state;
  if (periods.some((b) => b.value === saved?.period)) adminState.period = saved.period;
  if (tabs.some((t) => t.dataset.report === saved?.report)) adminState.report = saved.report;
  updateSelection();
}

export function updateSelection() {
  const { period, report } = adminState;
  history.replaceState({ period, report }, "");
  for (const button of periods) button.setAttribute("aria-pressed", button.value === period);
  $("#reportTabs").style.setProperty(
    "--tab-index",
    tabs.findIndex((t) => t.dataset.report === report),
  );
  for (const tab of tabs) {
    const selected = tab.dataset.report === report;
    tab.setAttribute("aria-selected", selected);
    tab.tabIndex = selected ? 0 : -1;

    document.getElementById(tab.getAttribute("aria-controls")).hidden =
      !selected || adminState.loadedPeriod !== period;
  }
  if (report === "overview") {
    const chart = $("#trend");
    const bar = chart.querySelector('[aria-pressed="true"]');
    if (bar && chart.clientWidth)
      chart.scrollLeft =
        bar.offsetLeft - chart.offsetLeft - (chart.clientWidth - bar.offsetWidth) / 2;
  }
}

export function bindReportTabs() {
  for (const [index, tab] of tabs.entries()) {
    tab.onclick = () => {
      if (adminState.report === tab.dataset.report) return;
      const scrolled = $(".periods").getBoundingClientRect().bottom < 0;
      adminState.report = tab.dataset.report;
      updateSelection();
      if (scrolled) $(".periods").scrollIntoView({ block: "start" });
    };
    tab.onkeydown = (event) => {
      const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: tabs.length - 1 }[
        event.key
      ];
      if (next == null) return;
      event.preventDefault();
      const target = tabs[(next + tabs.length) % tabs.length];
      target.focus({ preventScroll: true });
      target.click();
    };
  }
}
