// Shared by the public list and Skill installer only. Analytics must never block navigation.
(() => {
  if (
    !crypto.randomUUID ||
    navigator.globalPrivacyControl ||
    navigator.doNotTrack === "1"
  )
    return;
  let uid, expires;
  function identity() {
    try {
      const saved = JSON.parse(localStorage.getItem("radarVisitor"));
      if (saved?.until > Date.now() && /^[0-9a-f-]{36}$/.test(saved.uid)) {
        uid = saved.uid;
        expires = saved.until;
        return;
      }
    } catch {}
    uid = crypto.randomUUID();
    expires = Date.now() + 90 * 86400000;
    try {
      localStorage.setItem(
        "radarVisitor",
        JSON.stringify({ uid, until: expires }),
      );
    } catch {}
  }
  identity();
  const page = crypto.randomUUID(),
    skill = location.pathname.startsWith("/skill/");
  const source = () => {
    const campaign = new URLSearchParams(location.search)
      .get("utm_source")
      ?.toLowerCase();
    if (["wechat", "weixin", "wx"].includes(campaign)) return "wechat";
    if (["google", "bing", "baidu", "search"].includes(campaign))
      return "search";
    if (campaign === "github") return "github";
    if (/MicroMessenger/i.test(navigator.userAgent)) return "wechat";
    if (!document.referrer) return "direct";
    try {
      const host = new URL(document.referrer).hostname;
      if (host === location.hostname) return "internal";
      if (/(^|\.)(weixin\.qq\.com|wechat\.com)$/.test(host)) return "wechat";
      if (
        /(^|\.)(baidu\.com|bing\.com|google\.(com|com\.hk|com\.tw|co\.jp)|sogou\.com|so\.com|duckduckgo\.com|yahoo\.com)$/.test(
          host,
        )
      )
        return "search";
      if (/(^|\.)github\.com$/.test(host)) return "github";
    } catch {}
    return "other";
  };
  let seq = 0,
    queue = [],
    timer;
  function deliver(body, retry = true) {
    function again() {
      if (retry && !document.hidden)
        setTimeout(() => deliver(body, false), 1500);
    }
    fetch("/api/track", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    })
      .then((res) => {
        if (res.status === 429 || res.status >= 500) again();
      })
      .catch(again);
  }
  function flush() {
    clearTimeout(timer);
    timer = null;
    if (!queue.length) return;
    deliver(JSON.stringify({ uid, page, events: queue }));
    queue = [];
  }
  function track(kind, data = {}) {
    if (Date.now() >= expires) {
      flush();
      identity();
    }
    const event = { kind, ...data, seq: ++seq };
    if (new Blob([JSON.stringify(event)]).size > 12500) return;
    if (
      queue.length >= 32 ||
      new Blob([JSON.stringify(queue), JSON.stringify(event)]).size > 14500
    )
      flush();
    queue.push(event);
    if (kind.startsWith("skill_") && kind !== "skill_view") return flush();
    if (!timer) timer = setTimeout(flush, 600);
  }
  track(skill ? "skill_view" : "view", { source: source() });
  const seen = new Set(),
    pending = new Map(),
    cards = new WeakMap();
  function expose(url) {
    if (!url || seen.has(url)) return;
    seen.add(url);
    track("exposure", { url });
  }
  function stop(card) {
    clearTimeout(pending.get(card));
    pending.delete(card);
  }
  const observer =
    window.IntersectionObserver &&
    new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const card = e.target,
            url = cards.get(card);
          stop(card);
          if (
            document.hidden ||
            !card.isConnected ||
            e.intersectionRatio < 0.5 ||
            seen.has(url)
          )
            continue;
          pending.set(
            card,
            setTimeout(() => {
              stop(card);
              if (!document.hidden && card.isConnected) expose(url);
              observer.unobserve(card);
            }, 1000),
          );
        }
      },
      { threshold: 0.5 },
    );
  function watch(card, url) {
    if (!observer || !url || seen.has(url)) return;
    cards.set(card, url);
    observer.observe(card);
  }
  function clear() {
    observer?.disconnect();
    for (const card of pending.keys()) stop(card);
  }
  // Accumulate visible time only. Stop after one minute without interaction.
  let last = performance.now(),
    activeUntil = last + 60000,
    visible = !document.hidden,
    ms = 0,
    depth = 0,
    reported = -1;
  function tick() {
    const time = performance.now();
    if (visible) ms += Math.max(0, Math.min(activeUntil, time) - last);
    last = time;
  }
  function progress() {
    tick();
    const seconds = Math.floor(ms / 1000);
    if (seconds === reported) return;
    reported = seconds;
    track("progress", { seconds, depth });
  }
  const interact = () => {
    tick();
    activeUntil = last + 60000;
  };
  for (const name of ["pointerdown", "keydown", "touchstart"])
    addEventListener(name, interact, { passive: true });
  addEventListener(
    "scroll",
    () => {
      interact();
      const extent = document.documentElement.scrollHeight - innerHeight;
      if (extent > 0)
        depth = Math.max(
          depth,
          Math.min(100, Math.round((scrollY * 100) / extent)),
        );
    },
    { passive: true },
  );
  function suspend() {
    progress();
    visible = false;
    clear();
    flush();
  }
  function resume() {
    if (visible) return;
    visible = true;
    last = performance.now();
    activeUntil = last + 60000;
    document
      .querySelectorAll("#rows article")
      .forEach((card) => watch(card, cards.get(card)));
  }
  document.addEventListener("visibilitychange", () =>
    document.hidden ? suspend() : resume(),
  );
  addEventListener("pagehide", suspend);
  addEventListener("pageshow", resume);
  setInterval(() => {
    if (visible) progress();
  }, 15000);
  window.radarMetrics = { track, watch, clear, expose };
})();
