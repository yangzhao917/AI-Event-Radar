"""Run with PYTHONPATH=. python3 tests/browser_search_links.py (Playwright + Chrome)."""

from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

from scripts.conversation import TOPIC_GROUPS
from scripts.event_query import query
from scripts.radar_cache import views
from scripts.event_filters import AREAS, FILTER_LABELS, FILTER_OPTIONS
from scripts.search import RATINGS, UNKNOWN

ROOT = Path(__file__).resolve().parents[1] / "web"
BASE = "http://localhost/"
WEEK = ["2026-12-29", "2027-01-03"]


def run(browser):
    rows = []
    for city, fee, day in [
        ("武汉", "免费", "2026-12-31"),
        ("襄阳", "收费", "2027-01-04"),
    ]:
        tags = {k: [UNKNOWN] for k in FILTER_LABELS}
        tags.update(
            area=["湖北"], city=[city], format=["线下"], site=["联谱"], fee=[fee], tech=["Agent"]
        )
        rows.append(
            dict(
                tags=tags,
                url="https://example.org/" + city,
                text="Agent AI + & #",
                date=day,
                ended=False,
                evidence={},
            )
        )
    data = dict(
        items=rows,
        topicGroups=TOPIC_GROUPS,
        labels=FILTER_LABELS,
        ratings=RATINGS,
        unknown=UNKNOWN,
        options=dict(FILTER_OPTIONS, area=AREAS),
        history=[],
        health=[],
        today=WEEK[0],
        busy=False,
    )
    calls, chats, errors = [], [], []
    topics = [f"主题{i}" for i in range(46)] + ["Agent", "AI + & #"]

    def route(req):
        path = urlsplit(req.request.url).path
        if path == "/api/state":
            view = "saved" if "view=saved" in req.request.url else "discover"
            state = views(data)[view]
            if view == "discover":
                state["options"]["site"] = [
                    "AIEventNow", "Kaggle", "联谱", "活动行", "Luma"
                ]
                state["facets"]["site"] = state["options"]["site"]
            return req.fulfill(json=state)
        if path == "/api/events":
            calls.append(req.request.post_data_json)
            result = query(rows, calls[-1])
            result["facets"]["site"] = [
                "AIEventNow", "Kaggle", "联谱", "活动行", "Luma"
            ]
            return req.fulfill(json=result)
        if path == "/api/chat":
            chats.append(req.request.post_data_json)
            if chats[-1]["question"] == "只看技术深度高的活动":
                return req.fulfill(json=dict(changes=dict(depth=["高"]), reset=False))
            if chats[-1]["question"] == "港澳台活动":
                return req.fulfill(json=dict(changes=dict(area=["港澳台"]), reset=False, reply="已筛选"))
            if chats[-1]["question"] in ("武汉", "南京"):
                return req.fulfill(
                    json=dict(
                        changes=dict(city=[chats[-1]["question"]]),
                        reset=False,
                        reply="筛选城市",
                    )
                )
            return req.fulfill(
                json=dict(
                    changes=dict(
                        area=["湖北"], dates=WEEK, keywords=topics
                    ),
                    reset=False,
                    reply="已筛选",
                )
            )
        if path.startswith("/api/"):
            return req.fulfill(json={})
        req.fulfill(path=ROOT / (path[1:] or "index.html"))

    def open_page(url, width):
        page = browser.new_page(
            viewport=dict(width=width, height=850), timezone_id="America/Los_Angeles"
        )
        page.set_default_timeout(5000)
        page.route("**/*", route)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.wait_for_selector("#filters .group", state="attached")
        return page

    def active(page, name):
        expect(page.locator("#dateShortcuts [aria-pressed=true]")).to_have_text(name)

    def check_layout(page, columns):
        page.wait_for_function(
            """columns => {
              const list = document.querySelector('#rows').getBoundingClientRect();
              const cards = document.querySelectorAll('#rows article');
              if (!cards.length) return false;
              const bottoms = Array(columns).fill(list.top);
              for (const card of cards) {
                const box = card.getBoundingClientRect();
                const column = box.left > list.left + 1 ? 1 : 0;
                if (column >= columns || box.right > list.right + 1 ||
                    Math.abs(box.top - Math.min(...bottoms)) > 1 ||
                    box.top < bottoms[column] - 1) return false;
                bottoms[column] = box.bottom + 12;
              }
              return bottoms.every(y => y > list.top) &&
                Math.abs(Math.max(...bottoms) - list.bottom) < 1 &&
                (columns !== 1 || cards[0].offsetWidth === Math.round(list.width));
            }""",
            arg=columns,
        )

    mobile = open_page(BASE, 320)
    title = mobile.locator("#filterTitle")
    expect(title).to_have_attribute("aria-expanded", "false")
    for width in (320, 375, 390, 639, 640, 768, 1024, 1440):
        mobile.set_viewport_size(dict(width=width, height=850))
        expect(title).to_have_attribute("aria-expanded", "true" if width > 900 else "false")
        check_layout(mobile, 2 if width == 1440 else 1)
        if width < 640:
            # Wait for responsive sizing to settle after the viewport change.
            mobile.wait_for_function(
                """() => {
                  const box = document.querySelector('.results .heading select').getBoundingClientRect();
                  return box.width >= 120 && box.height >= 40;
                }"""
            )
            heading, order, search = mobile.locator(".results .heading").evaluate(
                """el => [el, el.querySelector('select'), el.querySelector('.search')]
                    .map(node => node.getBoundingClientRect().toJSON())"""
            )
            assert round(order["height"], 3) >= 40 and round(order["width"], 3) >= 120, (width, order, heading)
            assert order["y"] == heading["y"], (width, order, heading)
            assert search["y"] >= order["y"] + order["height"]
            assert search["width"] == heading["width"]
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
    mobile.set_viewport_size(dict(width=390, height=850))
    expect(title).to_have_attribute("aria-expanded", "false")
    title.click()
    mobile.get_by_role("button", name="选择城市").click()
    expect(mobile.get_by_role("button", name="完成")).to_be_visible()
    mobile.keyboard.press("Escape")
    expect(mobile.get_by_role("button", name="完成")).to_be_hidden()
    mobile.close()

    page = open_page(BASE, 1280)
    expect(page.get_by_role("button", name="更多来源")).to_be_visible()
    page.get_by_role("button", name="更多来源").click()
    expect(page.get_by_role("button", name="收起来源")).to_be_visible()
    page.get_by_role("button", name="收起来源").click()
    expect(page.get_by_role("button", name="更多来源")).to_be_visible()
    page.locator("#chat input").fill("湖北本周，仅用于测试的原始对话")
    page.locator("#chat button").click()
    expect(page.locator("output")).to_have_text("1")
    check_layout(page, 1)
    active(page, "本周")
    expect(page.locator("#thread p").last).to_contain_text("找到 1 场活动")
    page.get_by_label("费用 免费", exact=True).click()
    expect(page.locator("#chosen")).to_contain_text("免费")
    with page.expect_response("**/api/events"):
        page.get_by_label("排序").select_option("new")
    with page.expect_response("**/api/events"):
        page.get_by_label("关键词").fill("AI + & #")
    url = page.url
    expected = calls[-1]
    assert expected["topics"] == topics
    assert url == BASE
    expect(page.locator("#copySearch")).to_have_count(0)
    other = open_page(url, 1280)
    expect(other.locator("output")).to_have_text("2")
    expect(other.get_by_label("关键词")).to_have_value("")
    other.close()
    for width in (375, 1440):
        page.set_viewport_size(dict(width=width, height=850))
        with page.expect_response("**/api/events"):
            page.reload()
        expect(page.locator("output")).to_have_text("1")
        assert page.url == BASE and calls[-1] == expected and len(chats) == 1
        active(page, "本周")
        expect(page.get_by_label("排序")).to_have_value("new")
        expect(page.get_by_label("关键词")).to_have_value("AI + & #")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    for city, areas in [("武汉", ["湖北"]), ("南京", [])]:
        with page.expect_response("**/api/events"):
            page.locator("#chat input").fill(city)
            page.locator("#chat button").click()
        expect(page.locator("#chat button")).to_be_enabled()
        assert calls[-1]["filters"]["area"] == areas, (city, calls[-1])
        assert calls[-1]["filters"]["fee"] == ["免费"]
    page.locator("#reset").click()
    expect(page.locator("output")).to_have_text("2")
    assert page.url == BASE
    for label, value in zip(["开始日期", "结束日期"], WEEK):
        with page.expect_response("**/api/events"):
            page.get_by_label(label, exact=True).fill(value)
    active(page, "本周")
    data["today"] = "2027-01-05"
    page.reload()
    expect(page.locator("output")).to_have_text("1")
    assert calls[-1]["dates"] == WEEK
    expect(page.locator("#dateShortcuts [aria-pressed=true]")).to_have_count(0)
    page.close()

    data["today"] = "2027-01-31"
    page = open_page(BASE + "?area=湖北&from=2027-02-30&sort=bad", 1280)
    active(page, "不限日期")
    expect(page.get_by_label("排序")).to_have_value("date")
    for name in ["今天", "本周", "本月", "下周", "不限日期"]:
        page.get_by_role("button", name=name, exact=True).click()
        active(page, name)
        page.reload()
        active(page, name)
    page.close()
    page = open_page(
        BASE
        + "?area=湖北&city=宜昌&fee=免费&fee=收费&exclude=1&status=未结束&from=2026-12-01",
        375,
    )
    expect(page.locator("output")).to_have_text("0")
    assert calls[-1]["filters"] == {
        "area": ["湖北"],
        "city": ["宜昌"],
        "fee": ["免费", "收费"],
    }
    assert calls[-1]["exclude"] and calls[-1]["period"] == "进行中"
    assert calls[-1]["dates"] == ["2026-12-01", ""]
    page.close()
    rows[0]["text"] += " dexterous hand"
    page = open_page(BASE + "?area=湖北#subject=灵巧手&subject=RAG", 1280)
    expect(page.locator("#chosen .topic")).to_have_text(["灵巧手", "RAG"])
    expect(page.locator("output")).to_have_text("1")
    page.get_by_role("button", name="取消主题 灵巧手").click()
    expect(page.locator("output")).to_have_text("0")
    assert calls[-1]["topics"] == ["RAG"] and calls[-1]["expandTopics"]
    assert page.url == BASE
    page.reload()
    expect(page.locator("#chosen .topic")).to_have_text(["RAG"])
    page.get_by_role("button", name="取消主题 RAG").click()
    expect(page.locator("output")).to_have_text("2")
    assert calls[-1]["filters"]["area"] == ["湖北"]
    assert not urlsplit(page.url).fragment
    page.close()
    page = open_page(BASE + "#topic=机器人灵巧手&topic=灵巧手&topic=dexterous+hand", 375)
    expect(page.locator("#chosen .topic")).to_have_text(["机器人灵巧手"])
    expect(page.locator("output")).to_have_text("1")
    page.get_by_role("button", name="取消主题 机器人灵巧手").click()
    expect(page.locator("output")).to_have_text("2")
    page.close()

    online = dict(rows[0], tags=dict(rows[0]["tags"], area=[], city=[], format=["线上"]),
                  ended=True, url="https://example.org/online")
    rows.append(online)
    page = open_page(BASE, 1280)
    expect(page.get_by_label("地区 线上", exact=True)).to_have_count(0)
    expect(page.get_by_label("城市 线上", exact=True)).to_have_count(0)
    page.get_by_label("活动状态 已结束", exact=True).click()
    expect(page.locator("output")).to_have_text("1")
    expect(page.get_by_label("活动形式 线下", exact=True)).to_have_count(0)
    page.get_by_label("活动形式 线上", exact=True).click()
    expect(page.locator("#chosen")).to_contain_text("线上")
    page.reload()
    expect(page.locator("output")).to_have_text("1")
    assert calls[-1]["period"] == "已结束" and calls[-1]["filters"]["format"] == ["线上"]
    page.close()
    page = open_page(BASE + "?area=线上&city=线上", 375)
    expect(page.locator("output")).to_have_text("1")
    assert page.url == BASE
    page.close()
    rows.pop()

    china = "中国大陆"
    # A country code or a nationwide event is not a standalone city.
    for city, areas in (("SA", ["海外"]), ("全国", [china]), ("北京", [china, "北京"])):
        tags = dict(rows[0]["tags"], area=areas, city=[city])
        if city == "北京":
            tags.update(fee=["免费", "收费"], value=["商业推广"], depth=["高"])
        rows.append(dict(rows[0], tags=tags, url="https://example.org/" + city))
    page = open_page(BASE, 1280)
    expect(page.get_by_label("排序").locator("option")).to_have_text(
        ["日期优先", "相关优先", "近期交流优先", "最新收录"]
    )
    for label in ("人工评级", "活动特点", "技术深度", "嘉宾质量", "人脉价值", "商业推广程度"):
        expect(page.locator("#filters").get_by_text(label, exact=True)).to_have_count(0)
    promotion = page.get_by_label("隐藏疑似商业推广的活动")
    promotion.check()
    expect(page.locator("output")).to_have_text("4")
    promotion.uncheck()
    expect(page.locator("output")).to_have_text("5")
    page.locator("#chat input").fill("只看技术深度高的活动")
    page.locator("#chat button").click()
    expect(page.locator("output")).to_have_text("1")
    page.get_by_role("button", name="取消筛选 技术深度 · 高").click()
    expect(page.locator("output")).to_have_text("5")
    expect(page.locator("#chosen")).to_be_hidden()
    expect(page.get_by_label("报名要求 其他", exact=True)).to_have_count(0)
    expect(page.get_by_text("有免费和收费票", exact=True)).to_have_count(1)
    page.get_by_role("button", name="选择城市").click()
    expect(page.get_by_label("城市 全国", exact=True)).to_have_count(0)
    expect(page.get_by_label("城市 SA", exact=True)).to_have_count(0)
    expect(page.get_by_label("城市 其他", exact=True)).to_have_count(0)
    page.close()
    page = open_page(BASE + "?value=商业推广&depth=高&sort=人脉价值", 390)
    expect(page.get_by_label("排序")).to_have_value("date")
    expect(page.locator("output")).to_have_text("1")
    page.get_by_role("button", name="取消筛选 活动特点 · 商业推广").click()
    expect(page.locator("#chosen")).not_to_contain_text("商业推广")
    assert calls[-1]["filters"] == {"depth": ["高"]}
    page.reload()
    page.get_by_role("button", name="取消筛选 技术深度 · 高").click()
    expect(page.locator("output")).to_have_text("5")
    page.close()
    page = open_page(BASE + "?value=商业推广&exclude=1", 1280)
    expect(page.locator("output")).to_have_text("4")
    assert calls[-1]["exclude"] and not calls[-1]["filters"].get("value")
    page.close()
    del rows[-3:]

    for city, scope in (("深圳", "中国大陆"), ("香港", "港澳台"), ("新加坡", "海外")):
        tags = dict(rows[0]["tags"], area=[scope], city=[city])
        rows.append(dict(rows[0], tags=tags, url="https://example.org/" + city))
    page = open_page(BASE + "?area=中国（含港澳台）", 1280)
    expect(page.locator("output")).to_have_text("2")
    expect(page.get_by_role("button", name="选择地区")).to_have_count(0)
    expect(page.locator("#chosen")).to_contain_text("中国大陆 或 港澳台")
    page.get_by_role("button", name="选择城市").click()
    expect(page.get_by_label("城市 新加坡", exact=True)).to_have_count(0)
    page.get_by_role("button", name="完成").click()
    page.get_by_text("取消地区限制", exact=True).click()
    expect(page.locator("output")).to_have_text("5")
    page.close()
    del rows[-3:]

    for i in range(90):
        tags = dict(rows[0]["tags"], area=[f"地区{i % 12}"], city=[f"城市{i % 15}"])
        rows.append(dict(rows[0], tags=tags, url=f"https://example.org/{i}"))
    page = open_page(BASE + "?fee=免费", 1280)
    url = page.url
    for count in (32, 48):
        page.locator("#more").scroll_into_view_if_needed()
        expect(page.locator("#rows article")).to_have_count(count)
        assert calls[-1]["offset"] == count - 16 and calls[-1]["limit"] == 16
        check_layout(page, 2)
    expect(page.locator("#sidebar footer")).to_be_in_viewport(ratio=1)
    expect(page.locator("#siteMenuButton")).to_be_hidden()
    expect(page.locator("#backTop")).to_be_visible()
    details = page.locator("#rows article").first.locator("summary").last
    details.click()
    check_layout(page, 2)
    details.click()
    check_layout(page, 2)
    page.get_by_role("button", name="选择城市").click()
    search = page.get_by_label("搜索城市")
    search.fill("找不到")
    expect(page.get_by_text("没有匹配的城市")).to_be_visible()
    page.get_by_role("button", name="完成").click()
    expect(page.locator("#rows article")).to_have_count(48)
    page.reload()
    expect(page.locator("#rows article")).to_have_count(48)
    assert page.url == url
    shared = open_page(url, 1280)
    expect(shared.locator("#rows article")).to_have_count(16)
    shared.evaluate("history.replaceState({...history.state, pageSize: 30}, '')")
    shared.reload()
    expect(shared.locator("#rows article")).to_have_count(32)
    shared.close()

    mobile = open_page(url, 390)
    first = mobile.locator("#rows article").first
    first.locator("summary").last.click()
    mobile.route("**/api/events", lambda route: route.fulfill(status=503, json={}), times=1)
    mobile.locator("#more").scroll_into_view_if_needed()
    expect(mobile.locator("#more button")).to_be_visible()
    expect(mobile.locator("#rows article")).to_have_count(16)
    mobile.locator("#more button").click()
    expect(mobile.locator("#rows article")).to_have_count(32)
    total = int(mobile.locator("output").inner_text())
    for count in [*range(48, total, 16), total]:
        mobile.locator("#more").scroll_into_view_if_needed()
        expect(mobile.locator("#rows article")).to_have_count(count)
    check_layout(mobile, 1)
    expect(first.locator("details").last).to_have_attribute("open", "")
    expect(mobile.locator("#more")).to_be_hidden()
    mobile.locator("#backTop").click()
    expect(mobile.locator("#siteMenuButton")).to_be_in_viewport()
    mobile.locator("#siteMenuButton").click()
    mobile.locator("#privacyButton").click()
    expect(mobile.locator("#privacyDialog")).to_be_visible()
    mobile.keyboard.press("Escape")
    expect(mobile.locator("#privacyDialog")).to_be_hidden()
    expect(mobile.locator("#menuLinks a")).to_have_count(2)
    mobile.keyboard.press("Escape")
    expect(mobile.locator("#siteMenu")).to_be_hidden()
    mobile.set_viewport_size({"width": 1024, "height": 720})
    expect(mobile.locator("#sidebar footer")).to_be_visible()
    mobile.close()

    page.get_by_role("button", name="选择城市").click()
    for city, count in (("城市11", "6"), ("城市10", "12")):
        page.get_by_label("搜索城市").fill(city)
        page.get_by_label("城市 " + city, exact=True).click()
        expect(page.locator("output")).to_have_text(count)
        expect(page.get_by_label("搜索城市")).to_have_value(city)
    page.get_by_role("button", name="完成").click()
    page.reload()
    expect(page.locator("output")).to_have_text("12")
    expect(page.get_by_role("button", name="选择城市")).to_contain_text("城市11、城市10")
    page.locator("#reset").click()
    expect(page.locator("#rows article")).to_have_count(16)
    expect(page.get_by_role("button", name="选择城市")).to_have_text("全部")
    page.close()
    assert not errors, errors


if __name__ == "__main__":
    with sync_playwright() as playwright:
        run(playwright.chromium.launch(channel="chrome", headless=True))
