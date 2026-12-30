import { $ } from "./dom.js";

const keyword = $(".results input[type=search]"),
  sort = $("select"),
  thread = $("#thread");
export { keyword, sort, thread };
