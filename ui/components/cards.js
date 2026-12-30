import { $, node, icon, fmt } from "./dom.js";
import { browse } from "../stores/browse.js";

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

function eventCard(
  item,
  saved,
  { countClick, bookmarks, bookmarkButtons, guard, activityAction, updateFilters, metrics },
) {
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
  if (item.eventId) card.dataset.eventId = item.eventId;
  const link = node("a", item.title || item.text.slice(0, 65));
  link.href = item.url;
  countClick(link, item, ["活动行", "Luma"].includes(item.tags.site[0]) ? "signup" : "open");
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
      await bookmarks.whenReady();
      const isSaved = mark.getAttribute("aria-pressed") === "true";
      const all = await bookmarks.toggle(item, isSaved);
      activityAction(item, isSaved ? "unsave" : "save");
      if (browse.tab === "saved") await updateFilters(true);
      else updateMark(all);
    } finally {
      mark.disabled = false;
    }
  });
  line.append(link, node("small", "来源 · " + item.tags.site.join(" · ")), mark);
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
  } else if (item.date) detail("clock", [item.date, item.time].filter(Boolean).join(" "));
  if (item.registrationDeadline) detail("clock", "魔搭报名截止 " + fmt(item.registrationDeadline));
  const place = item.text.match(/[^\s·]{2,10}·[^¥，。]{1,36}?(?= 免费| ¥|$| 待定| No)/);
  const location = item.tags.city[0] || item.tags.format?.join("+") || "地点待定";
  detail(
    "pin",
    item.venue
      ? item.venue.startsWith(location)
        ? item.venue
        : location + " · " + item.venue
      : item.tags.city.length
        ? place?.[0] || location
        : location,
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
  const closed = item.ended || ["deadline", "ended"].includes(item.signupStatus);
  if (item.signupStatus === "deadline")
    meta.append(node("span", "报名已截止", "warning"));
  for (const [i, entry] of signups.entries()) {
    if (closed || !/^https?:\/\//i.test(entry.url)) continue;
    const signup = node(
      "a",
      entry.name + "报名" + (signups.length > 1 ? " " + (i + 1) : "") + " ↗",
    );
    if (entry.stale)
      meta.append(node("span", "报名链接上次更新于 " + fmt(entry.checked), "warning"));
    signup.href = entry.url;
    countClick(signup, item, "signup");
    signup.target = "_blank";
    signup.rel = "noreferrer";
    if (entry.checked) signup.title = "报名链接更新于 " + fmt(entry.checked);
    meta.append(signup);
  }
  const tags = node("div", "", "tags");
  const values = ["tech", "business", "kind", "fee", "access"]
    .flatMap((k) =>
      k === "fee" && item.tags.fee.includes("免费") && item.tags.fee.includes("收费")
        ? ["有免费和收费票"]
        : item.tags[k],
    )
    .filter((v) => v !== browse.data.unknown);
  if (item.priority >= 12 && item.reasons?.length)
    values.unshift("推荐理由 · " + item.reasons.join(" / "));
  if (item.ended) meta.append(node("span", "已结束", "warning"));
  if (item.stale)
    meta.append(
      node("span", "信息更新于 " + fmt(item.lastSuccess) + "，请向主办方确认", "warning"),
    );
  else if (item.change) values.unshift(item.change);
  for (const v of values.slice(0, 6))
    tags.append(
      node(
        "span",
        v,
        "du-badge du-badge-sm du-badge-soft rounded-full h-auto min-h-6 whitespace-normal " +
          (v === "免费"
            ? "du-badge-success text-emerald-800"
            : item.tags.kind.includes(v)
              ? "du-badge-primary text-violet-800"
              : "du-badge-ghost text-slate-600"),
      ),
    );
  const details = node("details");
  details.append(node("summary", "活动详情"), node("p", item.text));
  for (const text of item.variants || []) details.append(node("p", text));
  const refs = item.sources || item.signupSources || [];
  const sources = node("details");
  sources.append(
    node("summary", "全部来源（" + refs.length + "） · " + (item.mergeMethod || "相同报名链接")),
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
  details.append(node("p", "活动信息以主办方通知为准。"));
  event.append(details);
  card.append(date, event);
  if (browse.tab === "discover" && !browse.snapshot) metrics?.watch(card, item.url);
  return card;
}
function appendCards(cards) {
  eventList.append(...cards);
  masonry?.appended(cards);
  for (const card of cards) cardSizes.observe(card);
}

export { replaceCards, eventCard, appendCards };
