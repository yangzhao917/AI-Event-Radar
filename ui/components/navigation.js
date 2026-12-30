import { $ } from "./dom.js";

export const compact = matchMedia("(width < 901px)");

export function placeSiteInfo() {
  const target = compact.matches
    ? $("#menuLinks")
    : $("#browse").hidden
      ? $("main")
      : $("#sidebar");
  const info = $("#siteInfo");
  if (info.parentElement !== target) target.append(info);
}

export function bindNavigation() {
  const menu = $("#siteMenu");
  $("#privacyButton").onclick = () => $("#privacyDialog").showModal();
  $("#siteMenuButton").onclick = () => menu.showModal();
  compact.addEventListener("change", () => {
    menu.close();
    placeSiteInfo();
  });
  placeSiteInfo();

  const top = $("#backTop");
  function update() {
    top.hidden = window.scrollY < Math.min(window.innerHeight, 600);
  }
  window.addEventListener("scroll", update, { passive: true });
  window.addEventListener("resize", update);
  window.addEventListener("pageshow", update);
  top.onclick = () => {
    $(".brand").focus({ preventScroll: true });
    window.scrollTo({
      top: 0,
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    });
  };
}
