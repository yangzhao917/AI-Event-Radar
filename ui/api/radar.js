async function api(path, body, signal, extraHeaders = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...extraHeaders,
  };
  const options = body
    ? {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal,
      }
    : {
        signal,
      };
  let res = await fetch("/api/" + path, options);
  // Only retry read-only views and filters, never commands or model calls.
  if (res.status === 429 && (path.startsWith("state?") || path === "events")) {
    const wait = Number(res.headers.get("Retry-After"));
    if (!wait || wait <= 3) {
      await new Promise((resolve) => setTimeout(resolve, wait > 0 ? wait * 1000 : 420));
      signal?.throwIfAborted();
      res = await fetch("/api/" + path, options);
    }
  }
  const value = res.ok ? await res.json() : await res.json().catch(() => ({}));
  if (res.status === 413 && path === "member/favorites")
    throw Error("本机收藏过多，请减少收藏后再同步。");
  if (res.status === 413) throw Error("内容过长，请缩短后重试。");
  if (path === "refresh" && res.status === 409) throw Error("活动正在更新，完成后会自动刷新页面。");
  if (path === "chat" && res.status === 503) throw Error("AI 搜索暂不可用，请用关键词或筛选。");
  if (res.status === 401 && path.startsWith("state?"))
    throw Object.assign(Error("请使用管理员账号登录。"), { status: 401 });
  if (!res.ok)
    throw Error(
      value.error ||
        {
          403: "请先登录管理员账号再修改设置。",
          429: "操作太频繁了，请稍后再试。",
        }[res.status] ||
        "暂时无法完成操作，请稍后再试。",
    );
  return value;
}

function errorMessage(error) {
  return error instanceof TypeError || error instanceof SyntaxError
    ? "暂时无法连接，请检查网络后重试。"
    : error.message;
}
export { api, errorMessage };
