import { remoteLocations, browse } from "./browse.js";
import { topicGroup } from "./search.js";

import { rankedFilters } from "./filters.js";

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
  if (
    row.tags.area?.includes("中国（含港澳台）") &&
    !row.tags.area.some((area) => ["中国大陆", "港澳台"].includes(area))
  )
    row = {
      ...row,
      tags: {
        ...row.tags,
        area: [...row.tags.area, "中国大陆"],
      },
    };
  if (row.tags.format) return row;
  const tags = {
    ...row.tags,
  };
  const remote = tags.city.some((value) => remoteLocations.has(value));
  const hybrid = tags.city.includes("线上+线下");
  tags.city = tags.city.filter((value) => !remoteLocations.has(value));
  tags.area = (tags.area || []).filter((value) => !remoteLocations.has(value));
  tags.format = remote ? ["线上"] : [];
  if (hybrid || tags.city.some((city) => city !== browse.data.unknown)) tags.format.push("线下");
  if (!tags.format.length) tags.format.push(browse.data.unknown);
  return {
    ...row,
    tags,
  };
}

function source(favorites) {
  if (browse.tab !== "saved") return browse.data.items;
  const current = new Map();
  for (const row of browse.data.items) for (const url of sourceUrls(row)) current.set(url, row);
  return [
    ...new Set(
      [...favorites().values()].reverse().map((row) => current.get(row.url) || savedLocation(row)),
    ),
  ];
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

function results(favorites, keyword, order) {
  // Saved events and history snapshots are filtered locally.
  const terms = browse.expandTopics
    ? browse.topics.flatMap((label) => topicGroup(label) || [label])
    : browse.topics;
  const words = keyword.toLowerCase().trim().split(/\s+/);
  const active = Object.entries(browse.filters).filter(([, values]) => values.length);
  const facets = {};
  function include(key, values) {
    const counts = (facets[key] ??= new Map());
    for (const value of values) counts.set(value, (counts.get(value) || 0) + 1);
  }
  const rows = source(favorites).filter((item) => {
    if (
      (browse.dates[0] && (!item.date || item.date < browse.dates[0])) ||
      (browse.dates[1] && (!item.date || item.date > browse.dates[1]))
    )
      return false;
    const text = [item.text, item.title, item.organizer, item.venue, ...(item.variants || [])]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    if (terms.length && !terms.some((word) => text.includes(word.toLowerCase()))) return false;
    if (!words.every((word) => text.includes(word))) return false;
    const promoted = item.tags.value?.includes("商业推广") || item.tags.promotion?.includes("高");
    const failed = active.filter(
      ([key, values]) => !values.some((value) => item.tags[key]?.includes(value)),
    );
    if (!failed.length) include("promotionFilter", [promoted ? "推广" : "非推广"]);
    if (browse.exclude && promoted) return false;
    if (failed.length === 1) {
      const key = failed[0][0];
      include(key, item.tags[key] || []);
    }
    if (failed.length) return false;
    for (const [key, values] of Object.entries(item.tags)) include(key, values);
    return true;
  });
  rows.sort(latestFirst);
  if (order === "priority") rows.sort(exchangePriority);
  else if (order === "new")
    rows.sort((a, b) => Number(b.change === "新增") - Number(a.change === "新增"));
  return {
    rows,
    facets: Object.fromEntries(
      Object.entries(facets).map(([key, counts]) => {
        const values = [...counts.keys()];
        if (rankedFilters.has(key))
          values.sort((a, b) => counts.get(b) - counts.get(a) || (a < b ? -1 : a > b ? 1 : 0));
        return [key, values];
      }),
    ),
  };
}

export { sourceUrls, source, results };
