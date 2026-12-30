import { $, node, fmt } from "../components/dom.js";
import { browse } from "../stores/browse.js";
import { api } from "../api/radar.js";

function showHistory(guard, navigate, currentRequest) {
  const history = $("#history");
  history.replaceChildren(node("h2", "更新记录"));
  function appendRuns(runs) {
    for (const run of runs) {
      const entry = node("details");
      const issues = run.coverage.filter((p) => p.error || (p.manual && p.matched == null)).length;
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
                (p.page ? decodeURI(p.page).split("/").slice(3).join("/") || "首页" : ""),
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
  appendRuns(browse.data.history);
  if (browse.data.more) {
    const older = node("button", "更早的记录");
    older.onclick = guard(async () => {
      older.disabled = true;
      const currentPage = currentRequest();
      try {
        const batch = await api(
          "state?view=history&offset=" + history.querySelectorAll("details").length,
        );
        if (currentPage !== currentRequest()) return;
        older.remove();
        appendRuns(batch.history);
        if (batch.more) history.append(older);
      } finally {
        older.disabled = false;
      }
    });
    history.append(older);
  }
  if (!browse.data.history.length) history.append(node("p", "暂无更新记录"));
  else history.querySelector("details").open = true;
}
export { showHistory };
