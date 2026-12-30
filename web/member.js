"use strict";

// Only the guest list and a session-bound import reference survive navigation.
const bookmarkImports = (() => {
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
    if (!sent || data.importId !== sent.importId ||
        job(sent.scope)?.importId !== sent.importId) return;
    const remaining = guest();
    for (const row of sent.local) {
      if (JSON.stringify(remaining.get(row.url)) === JSON.stringify(row))
        remaining.delete(row.url);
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
        const response = await fetch("/api/member/favorites", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(sent),
          signal: AbortSignal.timeout(15000),
        });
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
  const { guest } = bookmarkImports;
  let importing;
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
    if (member && bookmarkImports.job(member.scope)) {
      const existing = new Map(cloud);
      for (const [url, row] of guest()) {
        if (!matches(row, existing)) cloud.set(url, row);
      }
    }
    button.hidden = data.enabled === false;
    field("memberLabel").textContent = member ? "我的账号" : "登录";
    button.title = member ? "查看账号与收藏同步" : "手机号登录，同步收藏";
    field("adminLink").hidden = field("adminEntry").hidden = member?.role !== "admin";
    form.hidden = !!member;
    field("memberProfile").hidden = !member;
    field("memberTitle").textContent = member ? "我的账号" : "手机号登录";
    field("memberSummary").textContent = member
      ? "手机尾号 " + member.suffix + " · " +
        (member.items ? cloud.size + " 场收藏" : "正在同步收藏…")
      : "";
    updateMergeNotice();
    if (member) {
      field("savedLogin").hidden = true;
      field("intro").hidden = true;
    }
    hint.hidden = true;
  }
  async function sync(resume = true) {
    const result = await api(
      "member/session",
      null,
      AbortSignal.timeout(5000),
      member?.version ? { "X-Favorites-Version": member.version } : {},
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
    if (member && resume) resumeImport();
    if (changed) await redraw();
  }
  function refresh() {
    return run(sync).catch(() => {
      if (member) notify("收藏暂时无法同步，请检查网络后重试。");
      else button.hidden = false;
    });
  }
  async function resumeImport() {
    const scope = member.scope;
    if (importing === scope) return;
    const task = bookmarkImports.resume(scope);
    if (!task && member.items) return;
    importing = scope;
    updateMergeNotice();
    try {
      // Do not place the network wait on the queue used by bookmark clicks.
      const result = await (task || api("member/session", null, AbortSignal.timeout(10000)));
      await run(async () => {
        if (member?.scope !== scope) return;
        if (!result || result.scope !== scope || member.version) {
          // A click or another tab may already have applied a newer revision.
          await sync(false);
          return;
        }
        apply(result);
        await redraw();
      });
    } catch (error) {
      if (member?.scope === scope) {
        notify(task ? errorMessage(error) : "收藏同步中断，请检查网络。");
        if (!member.items) run(() => sync(false)).catch(() => {});
      }
    } finally {
      if (importing === scope) importing = null;
      updateMergeNotice();
    }
  }
  function finishLogin() {
    dialog.close();
    form.reset();
    announce();
    if (fromAdmin && member.role === "admin") {
      location.replace("/admin");
      return;
    }
    if (fromAdmin) notify("当前账号没有管理权限。");
    resumeImport();
  }
  function updateMergeNotice() {
    const count = guest().size;
    field("retryMerge").hidden = !member || !count || importing === member.scope;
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
      deferFavorites: true,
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
            throw Error("网络中断，请保持此窗口打开，恢复连接后再次点击「登录」。");
          throw retryError;
        }
      }
      loginAttempt = null;
      try {
        bookmarkImports.begin(result.scope);
      } catch {
        notify("本机收藏已保留，请在「我的账号」重试合并。");
      }
      apply(result);
      finishLogin();
    });
  };
  field("retryMerge").onclick = (event) =>
    submit(event.currentTarget, () => {
      bookmarkImports.begin(member.scope);
      resumeImport();
    });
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
          const pendingLogin = !member.items;
          const sent = saved && bookmarkImports.job(scope) && matches(row, guest())
            ? bookmarkImports.batch(scope) : null;
          const result = await api("member/favorites", {
            ...sent,
            scope,
            ...(saved ? { remove: sourceUrls(row) } : { add: [row] }),
          });
          bookmarkImports.finish(result, sent);
          apply(result);
          announce();
          if (pendingLogin) await redraw();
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
  window.addEventListener("online", () => {
    if (member) {
      resumeImport();
      refresh();
    }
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
