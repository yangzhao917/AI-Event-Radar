import { browse } from "./browse.js";
const rankedFilters = new Set(["city", "site"]);

function areaSelections(values) {
  return [
    ...new Set(
      values.flatMap((value) => (value === "中国（含港澳台）" ? ["中国大陆", "港澳台"] : [value])),
    ),
  ];
}

function resolvePromotionFilters() {
  if (!browse.exclude) return;
  if (browse.filters.value)
    browse.filters.value = browse.filters.value.filter((v) => v !== "商业推广");
  if (browse.filters.promotion)
    browse.filters.promotion = browse.filters.promotion.filter((v) => v !== "高");
}

export { rankedFilters, areaSelections, resolvePromotionFilters };
