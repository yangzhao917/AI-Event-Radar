"""Run with PYTHONPATH=. python3 tests/browser_account_pages.py. All requests stay local."""

from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from scripts.conversation import TOPIC_GROUPS
from scripts.event_filters import AREAS, FILTER_LABELS, FILTER_OPTIONS
from scripts.event_query import query
from scripts.radar_cache import views
from scripts.search import RATINGS, UNKNOWN


def run(browser, state):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    guest = dict(enabled=True, authenticated=False)
    member = dict(authenticated=True, suffix="0000", scope="fixture", role="user")
    session = guest
    private_requests = []

    def handle(route):
        nonlocal session
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != "localhost":
            return route.abort()
        if url.path == "/api/member/session":
            return route.fulfill(json=session)
        if url.path == "/api/member/login":
            assert req.post_data_json["deferFavorites"]
            session = dict(member, items=[])
            return route.fulfill(json=member)
        if url.path == "/api/member/logout":
            session = guest
            return route.fulfill(json=session)
        if url.path == "/api/admin/session":
            return route.fulfill(json={"authenticated": True})
        if url.path == "/api/admin/registrations":
            return route.fulfill(
                json=dict(
                    total=1,
                    today=1,
                    offset=0,
                    hasMore=False,
                    items=[dict(registered="2026-12-01", suffix="0000", role="user")],
                )
            )
        if url.path == "/api/state":
            if url.query in ("view=health", "view=history") or url.query.startswith("run="):
                private_requests.append(url.query)
                if session.get("role") != "admin":
                    return route.fulfill(status=401, json={})
            return route.fulfill(json=state)
        if url.path == "/api/events":
            return route.fulfill(json=query([], req.post_data_json))
        if url.path.startswith("/api/"):
            return route.fulfill(json={"ok": True})
        name = {"/": "index.html", "/admin": "admin.html"}.get(
            url.path, Path(url.path).name
        )
        path = Path(__file__).resolve().parents[1] / "web" / name
        if path.is_file():
            return route.fulfill(path=path)
        return route.abort()

    page.route("**/*", handle)
    for route in ("#history", "#health", "?run=3"):
        page.goto("about:blank")
        page.goto("http://localhost/" + route)
        expect(page.locator("#browse")).to_be_visible()
        expect(page.locator("[data-admin-only]:visible")).to_have_count(0)
    assert private_requests == []

    page.click("#memberButton")
    page.fill("#memberPhone", "13000000000")
    page.fill("#memberCode", "000000")
    page.click("#memberSubmit")
    expect(page.locator("#memberLabel")).to_have_text("我的账号")
    page.click("#memberButton")
    expect(page.locator("#memberSummary")).to_contain_text("0 场收藏")
    expect(page.locator("#adminEntry")).to_be_hidden()
    expect(page.locator("[data-admin-only]:visible")).to_have_count(0)
    page.click("#memberLogout")
    expect(page.locator("#memberLabel")).to_have_text("登录")
    session = dict(member, role="admin", items=[])
    page.goto("about:blank")
    page.goto("http://localhost/#history")
    expect(page.locator("#history h2")).to_be_visible()
    expect(page.locator("[data-admin-only]:visible")).to_have_count(2)
    page.click('[data-tab="health"]')
    expect(page.locator("#health h2")).to_be_visible()
    assert private_requests == ["view=history", "view=health"]
    page.click("#memberButton")
    page.click("#memberLogout")
    expect(page.locator("#browse")).to_be_visible()
    expect(page.locator("[data-admin-only]:visible")).to_have_count(0)
    expect(page.locator("#health")).to_be_empty()
    page.goto("http://localhost/admin#users")
    expect(page.locator("#registrationList")).to_contain_text("普通用户")
    expect(page.locator("#registrationCount")).to_contain_text("累计注册")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    data = dict(
        items=[],
        topicGroups=TOPIC_GROUPS,
        labels=FILTER_LABELS,
        ratings=RATINGS,
        unknown=UNKNOWN,
        options=dict(FILTER_OPTIONS, area=AREAS),
        history=[],
        health=[],
        today="2026-12-01",
        busy=False,
    )
    with sync_playwright() as playwright:
        run(playwright.chromium.launch(channel="chrome"), views(data)["discover"])
