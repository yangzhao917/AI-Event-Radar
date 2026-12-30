const $ = (selector) => document.querySelector(selector);

const componentStyles = {
  group: "py-4 space-y-3 [&_strong]:flex [&_strong]:gap-2 [&_strong]:items-center",
  switches: "flex flex-wrap gap-2",
  "filter-heading": "flex items-center justify-between",
  "location-trigger": "w-full justify-between bg-white [&_span]:truncate [&.filtered]:text-primary",
  "location-menu":
    "du-dropdown-content fixed m-0 p-3 bg-base-100 rounded-box border border-base-300 shadow-xl overflow-auto [&:popover-open]:flex flex-col gap-3 [&_.switches]:overflow-auto",
  "location-toolbar": "flex gap-2 shrink-0",
  "option-search": "du-input du-input-sm min-w-0 w-full",
  "location-done": "du-btn-primary",
  "filter-toggle": "du-btn-ghost text-primary",
  topic: "du-btn-soft du-btn-primary after:content-['×']",
  date: "du-card bg-violet-50 rounded-xl items-center justify-center w-13 shrink-0 py-2 gap-0.5 text-xs sm:text-sm text-violet-950 [&_b]:text-xl sm:[&_b]:text-2xl",
  event: "min-w-0 flex-1 space-y-1.5 wrap-anywhere",
  line: "flex items-start gap-x-2 gap-y-1 flex-wrap pr-8 [&>a]:font-semibold [&>a]:text-base [&>a:hover]:text-primary [&>small]:text-slate-500 [&>small]:text-xs [&>small]:pt-1",
  mark: "du-btn-square absolute top-2 right-2 sm:top-3 sm:right-3 bg-white aria-pressed:text-primary aria-pressed:[&_svg]:fill-current",
  meta: "flex flex-wrap gap-x-3 gap-y-1 text-slate-600 text-xs leading-5 [&_span]:inline-flex [&_span]:items-center [&_span]:gap-1",
  tags: "flex flex-wrap gap-1.5 empty:hidden",
  warning: "text-amber-700",
  empty: "du-alert du-alert-soft justify-center py-10",
  note: "text-xs leading-6 text-slate-500",
  panel: "du-card bg-base-100 border border-base-300 p-5",
  channel:
    "grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2 border-t border-base-300 pt-3 mt-3",
  heading: "flex justify-between items-center mb-2",
};

const elementStyles = {
  article:
    "du-card flex-row items-start gap-3 bg-base-100 p-3 sm:p-4 border border-base-300 hover:border-violet-300 transition-colors [&_a]:hover:underline [&_details]:text-xs [&_details]:text-slate-500 [&_details_p]:mt-2 [&_details_p]:leading-6 [&_details_a]:text-primary [&_.meta_a]:text-primary",
  button: "du-btn du-btn-sm font-medium",
  summary: "cursor-pointer hover:text-primary",
};

function node(tag, text = "", cls = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = [cls, elementStyles[tag], componentStyles[cls]].filter(Boolean).join(" ");
  return el;
}

const iconSheet = document.querySelector(".brand img").getAttribute("src");

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "size-4 shrink-0");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", iconSheet + "#" + name);
  svg.append(use);
  return svg;
}

const fmt = (iso) => iso.slice(0, 16).replace("T", " ");

function notify(message = "") {
  $("#alert").hidden = !message;
  $("#alert").textContent = message;
}
export { icon, $, notify, node, fmt };
