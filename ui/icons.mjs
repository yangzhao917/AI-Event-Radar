// Keep the existing static asset URL and ship only icons used by the app.
import * as lucide from "lucide";
import { readFileSync, writeFileSync } from "node:fs";

const icons = {
  link: "Link",
  check: "Check",
  install: "Download",
  pulse: "Activity",
  calendar: "CalendarDays",
  shield: "ShieldCheck",
  user: "UserRound",
  bookmark: "Bookmark",
  layers: "Layers",
  clock: "Clock",
  refresh: "RefreshCw",
  reset: "RotateCcw",
  stars: "Sparkles",
  chat: "Search",
  send: "Send",
  search: "Search",
  pin: "MapPin",
  sliders: "ListFilter",
  up: "ArrowUp",
  close: "X",
  ellipsis: "Ellipsis",
  down: "ChevronDown",
  status: "CircleDot",
  format: "Monitor",
  city: "MapPin",
  fee: "Ticket",
  day: "CalendarRange",
  period: "Clock",
  kind: "Shapes",
  tech: "CodeXml",
  business: "BriefcaseBusiness",
  access: "KeyRound",
  site: "Globe",
  waves: "Waves",
};
function markup(name) {
  return lucide[name]
    .map(
      ([tag, attrs]) =>
        "<" +
        tag +
        " " +
        Object.entries(attrs)
          .map(([k, v]) => k + '="' + v + '"')
          .join(" ") +
        "/>",
    )
    .join("");
}
const symbols = Object.entries(icons).map(
  ([id, name]) =>
    '<symbol id="' +
    id +
    '" viewBox="0 0 24 24" preserveAspectRatio="none" stroke="currentColor">' +
    markup(name) +
    "</symbol>",
);
const license = readFileSync("node_modules/lucide/LICENSE", "utf8").replaceAll(
  "--",
  "—",
);
writeFileSync(
  "web/radar.svg",
  [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#7140e6" stroke-linecap="round" stroke-linejoin="round" stroke-width="2">',
    markup("Radar"),
    ...symbols,
    "<!--" + license + "-->",
    "</svg>",
    "",
  ].join("\n"),
);
