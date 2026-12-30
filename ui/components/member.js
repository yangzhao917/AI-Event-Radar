import { createBookmarks } from "../stores/bookmarks.js";
import { bookmarkImports } from "../stores/imports.js";
// Cloud bookmarks stay in memory. Only anonymous bookmarks live in localStorage.
export function memberBookmarks({ api, notify, redraw, sourceUrls, errorMessage, onAdminChange }) {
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
  let hintTimer, countdown, importing;
  const account = createBookmarks(sourceUrls);
  const { items, run, matches } = account;
  const { guest } = bookmarkImports;
  function announce() {
    try {
      localStorage.setItem(signal, crypto.randomUUID());
    } catch {}
  }
  function apply(data) {
    const wasAdmin = account.member?.role === "admin";
    account.apply(data);
    const admin = account.member?.role === "admin";
    if (wasAdmin !== admin) onAdminChange(admin);
    button.hidden = data.enabled === false;
    field("memberLabel").classList.toggle("max-[410px]:sr-only", !!account.member);
    field("memberLabel").textContent = account.member ? "我的账号" : "登录";
    button.title = account.member ? "查看账号与收藏同步" : "手机号登录，同步收藏";
    field("adminEntry").hidden = account.member?.role !== "admin";
    form.hidden = !!account.member;
    field("memberProfile").hidden = !account.member;
    field("memberTitle").textContent = account.member ? "我的账号" : "手机号登录";
    field("memberSummary").textContent = account.member
      ? "手机尾号 " +
        account.member.suffix +
        " · " +
        (account.member.items ? account.cloud.size + " 场收藏" : "正在同步收藏…")
      : "";
    updateMergeNotice();
    if (account.member) {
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
      account.member?.version ? { "X-Favorites-Version": account.member.version } : {},
    );
    if (
      result.unchanged ||
      (!account.member && !result.authenticated && !button.hidden && result.enabled !== false)
    )
      return;
    const changed = account.member || result.authenticated;
    apply(result);
    if (account.member && resume) resumeImport();
    if (changed) await redraw();
  }
  function refresh() {
    return run(sync).catch(() => {
      if (account.member) notify("收藏暂时无法同步，请检查网络后重试。");
      else button.hidden = false;
    });
  }
  async function resumeImport() {
    const scope = account.member.scope;
    if (importing === scope) return;
    const task = bookmarkImports.resume(scope);
    if (!task && account.member.items) return;
    importing = scope;
    updateMergeNotice();
    try {
      // Do not place the network wait on the queue used by bookmark clicks.
      const result = await (task || api("member/session", null, AbortSignal.timeout(10000)));
      await run(async () => {
        if (account.member?.scope !== scope) return;
        if (!result || result.scope !== scope || account.member.version) {
          // A click or another tab may already have applied a newer revision.
          await sync(false);
          return;
        }
        apply(result);
        await redraw();
      });
    } catch (error) {
      if (account.member?.scope === scope) {
        notify(task ? errorMessage(error) : "收藏同步中断，请检查网络。");
        if (!account.member.items) run(() => sync(false)).catch(() => {});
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
    if (fromAdmin && account.member.role === "admin") {
      location.replace("/admin");
      return;
    }
    if (fromAdmin) notify("当前账号没有管理权限。");
    resumeImport();
  }
  function updateMergeNotice() {
    const count = guest().size;
    field("retryMerge").hidden = !account.member || !count || importing === account.member.scope;
    const notice = field("mergeNotice");
    notice.hidden = !!account.member || !count;
    notice.textContent = notice.hidden ? "" : "将合并本机的 " + count + " 场收藏";
  }
  function showDialog() {
    hint.hidden = true;
    feedback.textContent = "";
    updateMergeNotice();
    dialog.showModal();
    if (!account.member) phone.focus();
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
  button.onclick = field("hintLogin").onclick = field("savedLogin").onclick = showDialog;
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
    loginAttempt ??= Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
      byte.toString(16).padStart(2, "0"),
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
        if (!(error instanceof TypeError || error instanceof SyntaxError)) throw error;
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
      bookmarkImports.begin(account.member.scope);
      resumeImport();
    });
  field("memberLogout").onclick = (event) =>
    submit(event.currentTarget, async () => {
      apply(await api("member/logout", { scope: account.member.scope }));
      dialog.close();
      announce();
      await redraw();
      notify("已退出登录");
    });

  function toggle(row, saved) {
    const scope = account.member?.scope;
    return run(async () => {
      if (scope !== account.member?.scope) throw Error("账号已切换，请重新操作。");
      if (account.member) {
        try {
          const pendingLogin = !account.member.items;
          const sent =
            saved && bookmarkImports.job(scope) && matches(row, guest())
              ? bookmarkImports.batch(scope)
              : null;
          const remove = sourceUrls(row);
          if (saved && row.eventId) {
            for (const savedRow of items().values()) {
              if (savedRow.eventId === row.eventId && !remove.includes(savedRow.url))
                remove.push(savedRow.url);
            }
          }
          const result = await api("member/favorites", {
            ...sent,
            scope,
            ...(saved ? { remove } : { add: [row] }),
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
            if (
              (row.eventId && row.eventId === other.eventId) ||
              sourceUrls(other).some((link) => aliases.has(link))
            )
              local.delete(url);
        } else local.set(row.url, row);
        localStorage.setItem(key, JSON.stringify([...local]));
        if (!saved && !button.hidden && !sessionStorage.getItem("radarBookmarkHint")) {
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
      if (account.member && document.hidden) {
        apply({ authenticated: false });
        run(redraw).catch(() => {});
      }
      refresh();
    }
    if (dialog.open && (event.key === key || event.key === null)) updateMergeNotice();
    if (!account.member && (event.key === key || event.key === null)) run(redraw).catch(() => {});
  });
  window.addEventListener("online", () => {
    if (account.member) {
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
    if (account.member && !document.hidden) refresh();
  }, 30000);
  let initialSession;
  async function start() {
    initialSession = refresh();
    await initialSession;
    if (fromAdmin) {
      if (account.member?.role === "admin") location.replace("/admin");
      else if (account.member) notify("当前账号没有管理权限。");
      else showDialog();
    }
  }
  return {
    items,
    matches,
    toggle,
    refresh,
    start,
    whenReady: () => initialSession,
    loggedIn: () => !!account.member,
  };
}
