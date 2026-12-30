import { uploadBatch } from "../api/favorites.js";

// Only the guest list and a session-bound import reference survive navigation.
export const bookmarkImports = (() => {
  const marker = "radarBookmarkImport";
  const key = "radarSaved";
  let current;
  function guest() {
    try {
      return new Map(JSON.parse(localStorage.getItem(key) || "[]"));
    } catch {
      return new Map();
    }
  }
  function job(scope) {
    try {
      const data = JSON.parse(localStorage.getItem(marker));
      return data?.scope && (!scope || scope === data.scope) ? data : null;
    } catch {
      return null;
    }
  }
  function begin(scope) {
    if (!guest().size || job(scope)) return;
    localStorage.setItem(marker, JSON.stringify({ scope, importId: crypto.randomUUID() }));
  }
  function batch(scope) {
    const pending = job(scope);
    if (!pending) return null;
    const local = [...guest().values()];
    return local.length ? { ...pending, local } : null;
  }
  function finish(data, sent) {
    if (!sent || data.importId !== sent.importId || job(sent.scope)?.importId !== sent.importId)
      return;
    const remaining = guest();
    for (const row of sent.local) {
      if (JSON.stringify(remaining.get(row.url)) === JSON.stringify(row)) remaining.delete(row.url);
    }
    if (remaining.size) localStorage.setItem(key, JSON.stringify([...remaining]));
    else localStorage.removeItem(key);
    localStorage.removeItem(marker);
    localStorage.setItem("radarBookmarksChanged", crypto.randomUUID());
  }
  async function upload(pending) {
    for (const delay of [0, 1000, 3000, 8000]) {
      if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
      const sent = batch(pending.scope);
      if (sent?.importId !== pending.importId) return;
      try {
        const response = await uploadBatch(sent);
        if ([400, 401, 409, 413].includes(response.status)) break;
        if (!response.ok) continue;
        const result = await response.json();
        if (result.importId !== sent.importId) break;
        finish(result, sent);
        return result;
      } catch {
        // A lost response is safe to retry with the same import ID.
      }
    }
    throw Error("本机收藏已保留，可在「我的账号」重试合并。");
  }
  function resume(scope) {
    const pending = job(scope);
    if (!pending) return;
    if (current?.id === pending.importId) return current.task;
    const task = upload(pending).finally(() => {
      if (current?.task === task) current = null;
    });
    current = { id: pending.importId, task };
    return task;
  }
  return { guest, begin, batch, finish, resume, job };
})();
