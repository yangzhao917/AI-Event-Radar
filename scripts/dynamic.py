"""Render the public discovery page in a fresh sandbox without service secrets."""

import os
from urllib.parse import urlsplit


def render(url):
    from playwright.sync_api import TimeoutError, sync_playwright

    def restrict(route):
        request = route.request
        target = urlsplit(request.url)
        if (
            target.scheme == "https"
            and target.netloc == "qutansuo.cn"
            and request.resource_type
            in {"script", "stylesheet", "xhr", "fetch", "document"}
            and (request.resource_type != "document" or request.url == url)
        ):
            return route.continue_()
        route.abort()

    with sync_playwright() as browser_api:
        browser = browser_api.chromium.launch(
            chromium_sandbox=True,
            executable_path=os.environ["RADAR_CHROMIUM"],
            args=["--disable-gpu", "--disable-background-networking"],
        )
        try:
            page = browser.new_page(service_workers="block", locale="zh-CN")
            page.route("**/*", restrict)
            page.route_web_socket("**/*", lambda socket: socket.close())
            response = page.goto(url, wait_until="domcontentloaded", timeout=20000)
            if not response or response.status != 200:
                raise PermissionError("动态列表访问被拒绝")
            links = page.locator('a[href^="/e/"]')
            try:
                links.first.wait_for(state="attached", timeout=14000)
                page.wait_for_function(
                    """() => !document.querySelector('[aria-label="正在加载活动"]')""",
                    timeout=5000,
                )
            except TimeoutError:
                if not links.count():
                    raise ValueError("动态列表未返回公开活动")
            records = {}
            while True:
                batch = links.evaluate_all(
                    r"""els=>els.map(a=>[a.getAttribute("href"),a.innerText.replace(/\s+/g," ").trim(),a.querySelector("time")?.dateTime,a.querySelector("time")?.innerText||"",a.querySelector(".latest-event-compact-meta")?.textContent||""])"""
                )
                if not batch or all(row[0] in records for row in batch):
                    raise ValueError("分页无进展")
                records.update({row[0]: row for row in batch})
                next_button = page.get_by_role("button", name="下一页", exact=True)
                if not next_button.count() or next_button.is_disabled():
                    break
                next_button.click(timeout=4000)
                page.wait_for_function(
                    """prev=>document.querySelector('a[href^="/e/"]')?.getAttribute('href')!==prev""",
                    arg=batch[0][0],
                    timeout=6500,
                )
                links.first.wait_for(state="attached", timeout=4500)
            return list(records.values())
        finally:
            browser.close()


if __name__ == "__main__":
    import json
    import sys

    try:
        print(
            json.dumps(
                render("https://qutansuo.cn/events?sort=published"), ensure_ascii=False
            )
        )
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
