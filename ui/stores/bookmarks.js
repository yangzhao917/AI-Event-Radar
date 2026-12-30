import { bookmarkImports } from "./imports.js";
// Cloud data is session-only. Keep every merge and edit on the same promise queue.
export function createBookmarks(sourceUrls) {
  let member = null,
    cloud = new Map(),
    pending = Promise.resolve();

  const { guest } = bookmarkImports;

  const items = () => (member ? cloud : guest());

  function run(fn) {
    const task = pending.then(fn);
    pending = task.catch(() => {});
    return task;
  }
  const indexes = new WeakMap();
  function keys(row) {
    const urls = sourceUrls(row);
    return row.eventId ? [row.eventId, ...urls] : urls;
  }
  function matches(row, collection) {
    if (!indexes.has(collection))
      indexes.set(collection, new Set([...collection.values()].flatMap(keys)));
    return keys(row).some((url) => indexes.get(collection).has(url));
  }
  function apply(data) {
    member = data.authenticated ? data : null;
    cloud = new Map((member?.items || []).map((item) => [item.url, item]));
    if (member && bookmarkImports.job(member.scope)) {
      const existing = new Map(cloud);
      for (const [url, row] of guest()) {
        if (!matches(row, existing)) cloud.set(url, row);
      }
    }
  }
  return {
    items,
    run,
    matches,
    apply,
    get member() {
      return member;
    },
    get cloud() {
      return cloud;
    },
  };
}
