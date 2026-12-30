export function createAdminApi(reset) {
  return async function api(name, body) {
    const response = await fetch(
      "/api/admin/" + name,
      body
        ? {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify(body),
          }
        : {
            cache: "no-store",
          },
    );
    if (response.status === 401) {
      reset();
      throw Error("请使用管理员账号登录");
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok)
      throw Error(
        data.error ||
          (response.status === 429 ? "请求过于频繁，请稍后再试" : "暂时无法连接，请重试"),
      );
    return data;
  };
}
