import { $, node, fmt } from "../components/dom.js";
import { browse } from "../stores/browse.js";

function showHealth(guard, refreshSource) {
  const section = $("#health");
  section.replaceChildren(
    node("h2", "活动来源"),
    node("p", "成功率按最近 50 次更新计算。", "note"),
  );
  const groups = new Map();
  for (const page of browse.data.health) {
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
    if (site === "活动行" && pages.every((p) => p.page?.includes("#huodongxing")))
      panel.append(node("p", "仅含其他平台收录的活动行报名链接。", "note"));
    if (site === "Luma" && pages.every((p) => p.page !== "https://luma.com/discover"))
      panel.append(node("p", "公开日历和报名页，含已结束活动。", "note"));
    if (!pages[0].page) {
      panel.append(node("p", pages[0].manual, "note"));
    } else {
      const refresh = node("button", "刷新此来源");
      refresh.setAttribute("aria-label", "刷新此来源 " + site);
      refresh.disabled = browse.data.busy;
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
        const timing = page.elapsed != null ? (page.elapsed / 1000).toFixed(1) + " 秒" : "—";
        row.append(
          label,
          node("strong", status, page.error || page.stale ? "warning" : ""),
          node("span", page.lastSuccess ? page.count + " 条" : "—"),
          node("span", "成功率 " + rate),
          node(
            "span",
            "耗时 " + timing + (page.attempts > 1 ? " · 重试 " + (page.attempts - 1) + " 次" : ""),
          ),
          node("span", "上次成功更新 " + (page.lastSuccess ? fmt(page.lastSuccess) : "—")),
        );
        panel.append(row);
        if (page.error || page.manual)
          panel.append(
            node(
              "p",
              (page.checked ? fmt(page.checked) + " · " : "") + (page.error || page.manual),
              "note",
            ),
          );
      }
    }
    section.append(panel);
  }
}
export { showHealth };
