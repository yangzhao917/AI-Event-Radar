import { $ } from "./dom.js";
import { api } from "../api/radar.js";
import { PAGE_SIZE } from "../stores/browse.js";

const more = $("#more");

const progress = $("#more span");

const retry = $("#more button");

export function watchNextPage({ rows, total, loaded, params, append, reload }) {
  if (loaded >= total || !loaded) return;
  const request = new AbortController();
  let offset = loaded;
  let last = rows[offset - 1];
  let busy = false;
  const observer = new IntersectionObserver(
    ([entry]) => {
      if (entry.isIntersecting && retry.hidden) appendPage();
    },
    {
      rootMargin: "0px 0px 480px",
    },
  );
  function stop() {
    observer.disconnect();
    request.abort();
    more.hidden = true;
    retry.onclick = null;
  }
  async function appendPage() {
    if (busy || request.signal.aborted) return;
    busy = true;
    observer.disconnect();
    retry.hidden = true;
    progress.hidden = false;
    try {
      let items;
      if (params) {
        const page = await api(
          "events",
          {
            ...params,
            offset,
          },
          request.signal,
        );
        if (request.signal.aborted) return;
        if (!Object.hasOwn(page, "previousUrl")) throw Error("分页数据不完整");
        const shifted =
          last.eventId && page.previousEventId
            ? page.previousEventId !== last.eventId
            : page.previousUrl !== last.url;
        if (page.total !== total || shifted) {
          // A new snapshot can move rows across pages. Refresh the prefix once.
          return reload();
        }
        items = page.items;
      } else {
        items = rows.slice(offset, offset + PAGE_SIZE);
      }
      if (!items.length) return stop();
      append(items, offset + items.length);
      offset += items.length;
      last = items.at(-1);
      if (offset >= total) stop();
      else observer.observe(more);
    } catch (error) {
      if (!request.signal.aborted) retry.hidden = false;
    } finally {
      if (!request.signal.aborted) progress.hidden = true;
      busy = false;
    }
  }
  progress.hidden = retry.hidden = true;
  retry.onclick = appendPage;
  more.hidden = false;
  observer.observe(more);
  return stop;
}
