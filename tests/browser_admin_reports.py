"""Run with python3 tests/browser_admin_reports.py. Use synthetic admin data in Chrome."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1] / "web"
BASE = "http://localhost"


def fixture(period):
    ranks = [
        dict(label=f"上海人工智能开发者大会及应用实践工作坊 · 第 {i} 期", n=100 - i)
        for i in range(10)
    ]
    result = dict.fromkeys(
        "pv uv searches opens signups impressions saves unsaves empty_searches measured_searches chats calls prompt completion cached ai_errors unpriced cost requests errors failures limited avg_ms p95".split(),
        15,
    )
    result.update(
        start="2026-12-01",
        end="2026-12-30",
        trend=[
            dict(label=f"12-{day:02}", pv=100 + day, uv=day) for day in range(1, 31)
        ],
        routes=[dict(route="/api/events", n=100, errors=0, ms=31)],
        recent=[dict(stamp="12-30 19:00", route="/api/state", status=200, ms=2100)],
        **dict.fromkeys(
            "events joins cities words filters regions devices".split(), ranks
        ),
        behavior=dict(
            clicks=5,
            engagement=dict(
                measured=40, avg_seconds=120, avg_depth=60, half=25, bottom=12
            ),
            funnel=dict(
                visits=20,
                signups=4,
                searches=11,
                opens=8,
                saves=5,
                full_path=2,
                after_search=2,
                after_open=2,
                after_save=1,
                without_save=3,
                direct=1,
            ),
            downloads=dict(zip=11, manifest=42),
            skill=[],
            retention=[dict(n=1, eligible=20, returned=7)],
            activities=[
                dict(label=r["label"], impressions=1000, clicks=30, saves=5, joins=4)
                for r in ranks
            ],
            **dict.fromkeys("sources modes misses favorites paths".split(), ranks),
        ),
    )
    if period == "yesterday":
        result["behavior"]["activities"] = []
    return result


def run(browser, width, base=BASE, report=fixture):
    motion = width in (390, 1440)
    page = browser.new_page(
        viewport=dict(width=width, height=800),
        reduced_motion="no-preference" if motion else "reduce",
    )
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def handle(route):
        url = urlsplit(route.request.url)
        if url.path == "/api/admin/session":
            return route.fulfill(json=dict(authenticated=True))
        if url.path == "/api/admin/stats":
            period = parse_qs(url.query)["period"][0]
            requests.append(period)
            return route.fulfill(json=report(period))
        if url.path == "/api/admin/registrations":
            return route.fulfill(
                json=dict(items=[], offset=0, total=0, today=0, hasMore=False)
            )
        if url.path.startswith("/api/"):
            return route.abort()
        if base != BASE:
            return route.continue_()
        path = ROOT / ("admin.html" if url.path == "/admin" else Path(url.path).name)
        return route.fulfill(path=path) if path.is_file() else route.abort()

    page.route("**/*", handle)
    page.set_default_timeout(6000)
    page.add_init_script("""
        document.addEventListener("transitionrun", e => {
            if (e.target.id === "reportTabs" && e.propertyName === "transform")
                document.documentElement.dataset.slide = "started";
        });
        document.addEventListener("animationstart", e => {
            if (e.target.id === "panel-activity" && e.animationName === "report-enter")
                document.documentElement.dataset.enter = "started";
        });
    """)
    page.goto(base + "/admin")

    def check(name):
        expect(page.locator("#tab-" + name)).to_have_attribute("aria-selected", "true")
        expect(page.locator("#panel-" + name)).to_be_visible()
        expect(page.locator("[role=tabpanel]:visible")).to_have_count(1)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert (
            page.locator("#reportTabs button").evaluate_all(
                "els=>new Set(els.map(e=>e.offsetTop)).size"
            )
            == 1
        )

    check("overview")
    page.click("#tab-activity")
    check("activity")
    if report is fixture:
        expect(page.locator("#activities tbody tr:visible")).to_have_count(5)
        animated = page.locator("#activities button").evaluate(
            """b => {
                b.click();
                return b.parentElement.querySelector(".ranking-list").getAnimations().length;
            }"""
        )
        assert animated == int(motion)
        expect(page.locator("#activities tbody tr:visible")).to_have_count(10)
        page.click("#activities button")
        expect(page.locator("#activities tbody tr:visible")).to_have_count(5)
    for effect in ("data-slide", "data-enter"):
        root = expect(page.locator("html"))
        if motion:
            root.to_have_attribute(effect, "started")
        else:
            root.not_to_have_attribute(effect, "started")
    if width < 768 and page.evaluate("document.documentElement.scrollHeight > innerHeight + 400"):
        page.evaluate("scrollTo(0,document.body.scrollHeight)")
        page.wait_for_timeout(150)
        assert abs(page.locator("#reportTabs").bounding_box()["y"]) < 1
    page.click("#tab-search")
    check("search")
    expect(page.locator("#searchMetrics")).to_be_in_viewport()
    if report is fixture:
        first = page.locator("#searchRanks article").first
        expect(first.locator(".rank:visible")).to_have_count(5)
        first.locator("button").click()
        expect(first.locator(".rank:visible")).to_have_count(10)
        first.locator("button").click()
        expect(first.locator(".rank:visible")).to_have_count(5)
    for name in ("visitors", "system", "activity", "overview"):
        page.click("#tab-" + name)
        check(name)
    assert requests == ["today"], requests
    page.click(".periods [value=month]")
    check("overview")
    expect(page.locator("#trend [aria-pressed=true]")).to_be_in_viewport()
    page.locator("#tab-overview").press("End")
    check("system")
    page.locator("#tab-system").press("ArrowLeft")
    check("visitors")
    page.reload()
    check("visitors")
    expect(page.locator(".periods [value=month]")).to_have_attribute(
        "aria-pressed", "true"
    )
    assert requests == ["today", "month", "month"], requests
    page.click('#adminNav a[href="#users"]')
    expect(page.locator("#userPanel")).to_be_visible()
    page.click('#adminNav a[href="#stats"]')
    check("visitors")
    assert len(requests) == 3
    page.click("#reload")
    expect(page.locator("#reload")).to_be_enabled()
    assert len(requests) == 4
    page.click("#tab-activity")
    page.click(".periods [value=yesterday]")
    check("activity")
    if report is fixture:
        expect(page.locator("#activities")).to_have_text("暂无记录")
    page.click(".periods [value=week]")
    check("activity")
    assert not errors, errors
    print(width, requests)
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for width in (390, 320, 768, 1440):
            run(browser, width)
        browser.close()
