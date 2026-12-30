"use strict";

// Cloud bookmarks stay in memory. Only anonymous bookmarks live in localStorage.
function memberBookmarks({ api, notify, redraw, sourceUrls, errorMessage }) {
  const field = (id) => document.getElementById(id);
  const dialog = field("memberDialog");
  const form = field("memberLogin");
  const phone = field("memberPhone");
  const code = field("memberCode");
  const send = field("memberSend");
  const feedback = field("memberFeedback");
  const button = field("memberButton");
  const hint = field("bookmarkHint");
  const fromAdmin = location.hash === "#admin-login";
  const key = "radarSaved";
  const signal = "radarBookmarksChanged";
  let member = null,
    cloud = new Map(),
    pending = Promise.resolve();
  let hintTimer, countdown;
  function guest() {
    try {
      return new Map(JSON.parse(localStorage.getItem(key) || "[]"));
    } catch {
      return new Map();
    }
  }
  const items = () => (member ? cloud : guest());

  function run(fn) {
    const task = pending.then(fn);
    pending = task.catch(() => {});
    return task;
  }
  function announce() {
    try {
      localStorage.setItem(signal, crypto.randomUUID());
    } catch {}
  }
  const indexes = new WeakMap();
  function matches(row, collection) {
    if (!indexes.has(collection))
      indexes.set(
        collection,
        new Set([...collection.values()].flatMap(sourceUrls)),
      );
    return sourceUrls(row).some((url) => indexes.get(collection).has(url));
  }
  function apply(data) {
    member = data.authenticated ? data : null;
    cloud = new Map((member?.items || []).map((item) => [item.url, item]));
    button.hidden = data.enabled === false;
    field("memberLabel").textContent = member ? "我的账号" : "登录";
    button.title = member ? "查看账号与收藏同步" : "手机号登录，同步收藏";
    field("adminLink").hidden = field("adminEntry").hidden = member?.role !== "admin";
    form.hidden = !!member;
    field("memberProfile").hidden = !member;
    field("memberTitle").textContent = member ? "我的账号" : "手机号登录";
    field("memberSummary").textContent = member
      ? "手机尾号 " + member.suffix + " · 已同步 " + cloud.size + " 场活动"
      : "";
    updateMergeNotice();
    hint.hidden = true;
  }
  async function sync() {
    const result = await api(
      "member/session",
      null,
      AbortSignal.timeout(5000),
      member ? { "X-Favorites-Version": member.version } : {},
    );
    if (
      result.unchanged ||
      (!member &&
        !result.authenticated &&
        !button.hidden &&
        result.enabled !== false)
    )
      return;
    const changed = member || result.authenticated;
    apply(result);
    if (changed) await redraw();
  }
  function refresh() {
    return run(sync).catch(() => {
      if (member) notify("收藏暂时无法同步，请检查网络后重试。");
      else button.hidden = false;
    });
  }
  async function mergeGuest() {
    const local = guest();
    if (!local.size) return;
    const result = await api("member/favorites", {
      scope: member.scope,
      add: [...local.values()],
    });
    const remaining = guest();
    for (const [url, row] of local) {
      if (JSON.stringify(remaining.get(url)) === JSON.stringify(row))
        remaining.delete(url);
    }
    if (remaining.size)
      localStorage.setItem(key, JSON.stringify([...remaining]));
    else localStorage.removeItem(key);
    apply(result);
  }
  async function finishLogin() {
    try {
      await mergeGuest();
      dialog.close();
      if (fromAdmin && member.role === "admin") location.replace("/admin");
      else if (fromAdmin) notify("已同步收藏。当前账号没有管理权限。");
      else notify(cloud.size ? "已同步 " + cloud.size + " 场收藏。" : "已登录");
    } catch (error) {
      feedback.textContent =
        "本机收藏未合并。" + errorMessage(error);
      field("retryMerge").hidden = false;
    } finally {
      announce();
      await redraw();
    }
  }
  function updateMergeNotice() {
    const count = guest().size;
    field("retryMerge").hidden = !member || !count;
    const notice = field("mergeNotice");
    notice.hidden = !!member || !count;
    notice.textContent = notice.hidden ? "" : "将合并本机的 " + count + " 场收藏";
  }
  function showDialog() {
    hint.hidden = true;
    feedback.textContent = "";
    updateMergeNotice();
    dialog.showModal();
    if (!member) phone.focus();
  }
  function submit(action, task) {
    if (action.disabled) return;
    action.disabled = true;
    feedback.textContent = "";
    run(task)
      .catch((error) => {
        feedback.textContent = errorMessage(error);
        if (!dialog.open) notify(feedback.textContent);
      })
      .finally(() => {
        if (action !== send || !countdown) action.disabled = false;
      });
  }
  button.onclick =
    field("hintLogin").onclick =
    field("savedLogin").onclick =
      showDialog;
  field("memberClose").onclick = () => dialog.close();
  let loginAttempt;
  dialog.onclose = () => {
    loginAttempt = null;
    form.reset();
  };
  send.onclick = () => {
    if (!phone.reportValidity()) return;
    const target = phone.value;
    submit(send, async () => {
      await api("member/send", { phone: target });
      loginAttempt = null;
      feedback.textContent = "验证码已发送，5 分钟内有效。";
      code.focus();
      const until = Date.now() + 60000;
      const tick = () => {
        const left = Math.ceil((until - Date.now()) / 1000);
        send.textContent = left > 0 ? left + " 秒后重发" : "重新获取";
        if (left <= 0) {
          clearInterval(countdown);
          countdown = null;
          send.disabled = false;
        }
      };
      countdown = setInterval(tick, 1000);
      tick();
    });
  };
  form.onsubmit = (event) => {
    event.preventDefault();
    loginAttempt ??= Array.from(
      crypto.getRandomValues(new Uint8Array(16)),
      (byte) => byte.toString(16).padStart(2, "0"),
    ).join("");
    const credentials = {
      phone: phone.value,
      code: code.value,
      attempt: loginAttempt,
    };
    submit(field("memberSubmit"), async () => {
      let result;
      try {
        result = await api("member/login", credentials);
      } catch (error) {
        // Retry only a lost response, never a rejected code or an SMS send.
        if (!(error instanceof TypeError || error instanceof SyntaxError))
          throw error;
        await new Promise((resolve) => setTimeout(resolve, 500));
        if (!dialog.open || credentials.attempt !== loginAttempt) return;
        try {
          result = await api("member/login", credentials);
        } catch (retryError) {
          if (retryError instanceof TypeError || retryError instanceof SyntaxError)
            throw Error("网络中断，请保持此窗口打开，恢复连接后再次点击「登录并同步」。");
          throw retryError;
        }
      }
      loginAttempt = null;
      apply(result);
      form.reset();
      await finishLogin();
    });
  };
  field("retryMerge").onclick = (event) =>
    submit(event.currentTarget, finishLogin);
  field("memberLogout").onclick = (event) =>
    submit(event.currentTarget, async () => {
      apply(await api("member/logout", { scope: member.scope }));
      dialog.close();
      announce();
      await redraw();
      notify("已退出登录");
    });

  function toggle(row, saved) {
    const scope = member?.scope;
    return run(async () => {
      if (scope !== member?.scope) throw Error("账号已切换，请重新操作。");
      if (member) {
        try {
          apply(
            await api("member/favorites", {
              scope,
              ...(saved ? { remove: sourceUrls(row) } : { add: [row] }),
            }),
          );
          announce();
        } catch (error) {
          await sync();
          throw error;
        }
      } else {
        const local = guest();
        if (saved) {
          const aliases = new Set(sourceUrls(row));
          for (const [url, other] of local)
            if (sourceUrls(other).some((link) => aliases.has(link)))
              local.delete(url);
        } else local.set(row.url, row);
        localStorage.setItem(key, JSON.stringify([...local]));
        if (
          !saved &&
          !button.hidden &&
          !sessionStorage.getItem("radarBookmarkHint")
        ) {
          sessionStorage.setItem("radarBookmarkHint", "1");
          hint.hidden = false;
          clearTimeout(hintTimer);
          hintTimer = setTimeout(() => (hint.hidden = true), 6500);
        } else hint.hidden = true;
      }
      return items();
    });
  }

  window.addEventListener("storage", (event) => {
    if (event.key === signal || event.key === null) {
      if (member && document.hidden) {
        apply({ authenticated: false });
        run(redraw).catch(() => {});
      }
      refresh();
    }
    if (dialog.open && (event.key === key || event.key === null)) updateMergeNotice();
    if (!member && (event.key === key || event.key === null))
      run(redraw).catch(() => {});
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) refresh();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });
  setInterval(() => {
    if (member && !document.hidden) refresh();
  }, 30000);
  async function start() {
    await refresh();
    if (fromAdmin) {
      if (member?.role === "admin") location.replace("/admin");
      else if (member) notify("当前账号没有管理权限。");
      else showDialog();
    }
  }
  return { items, matches, toggle, refresh, start, loggedIn: () => !!member };
}
