import re
from urllib.parse import parse_qsl, urlsplit

from .protection import check_page, site_key
from .providers import platform
from .records import (
    STATUS,
    SUBMITTED,
    origin,
    record_identity,
    result_identity,
    save_result,
)


def receipt(page):
    check_page(page)
    # Some sites render the receipt as plain lines, with no heading or ARIA role.
    # Match the whole visible line, never a nested keyword in instructions or a label.
    lines = page.evaluate(
        """() => {
            const ignored = 'nav,aside,footer,article,label,textarea,select,[contenteditable],'
                + '[aria-hidden=true],.agreement,.terms,.instructions,.description,.event-description';
            const lines = new Set();
            for (const node of document.querySelectorAll(
                'h1,h2,h3,button,[role=status],[role=alert],.submit-success,.success-title,'
                + '.base-form-container_success_title,body,div,p,span,section,main,li,td,dd'
            )) {
                if (!node.getClientRects().length || node.closest(ignored)) continue;
                if (!node.matches('button,h1,h2,h3,[role=status],[role=alert]')) {
                    if (node.closest('form') || node.querySelector(ignored)) continue;
                    if (getComputedStyle(node).display === 'inline' &&
                        !node.parentElement.innerText.split(String.fromCharCode(10))
                            .some(line => line.trim() === node.innerText.trim())) continue;
                    if (node.childElementCount && !node.querySelector(':scope > br') &&
                        ![...node.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
                }
                if (getComputedStyle(node).visibility !== 'visible') continue;
                for (const line of node.innerText.split(String.fromCharCode(10))) {
                    if (line.length <= 80 &&
                        /报名|审核|审批|提交|候补|答卷|参与|售罄|名额|参会|regist|waitlist|going|submit|pending|sold out/i.test(line))
                        lines.add(line.trim());
                }
            }
            return [...lines];
        }"""
    )
    return receipt_status(lines)


def receipt_status(lines):
    matches = set()
    for line in lines:
        line = re.sub(r"^(?:报名状态|申请状态|状态)\s*[:：]\s*", "", line)
        line = line.strip("\u200b \t\xa0\u3000!！。.")
        if re.fullmatch(
            r"(?:报名申请|报名信息|申请|表单)?(?:已提交|提交成功)[，,。！! ]+"
            + "(?:"
            + STATUS["待审核"]
            + ")",
            line,
        ):
            matches.add("待审核")
        for state, pattern in STATUS.items():
            if re.fullmatch(pattern, line, re.IGNORECASE):
                matches.add(state)
    if len(matches) > 1:
        matches.discard(SUBMITTED)
    if "待审核" in matches or "候补" in matches:
        matches.difference_update({"已报名", "报名成功"})
    if not matches:
        return None
    return matches.pop() if len(matches) == 1 else "结果待核实"


def receipt_matches(target, current, action=""):
    try:
        if origin(current) != origin(target):
            return False
    except ValueError:
        return False
    source, dest = urlsplit(target), urlsplit(current)
    identity = result_identity(source)
    candidate = result_identity(dest)
    if not identity or not candidate:
        return False
    if identity != candidate:
        # Only the reviewed form's exact POST endpoint after our own click.
        return platform(target) == "通用" and current == action
    if site_key(target) == "huodongxing.com" and identity.startswith(
        "www.huodongxing.com/event/"
    ):
        expected_id = identity.rsplit("/", 1)[1]
        if expected_id.isdigit():
            return all(
                v == expected_id
                for k, v in parse_qsl(dest.query, keep_blank_values=True)
                if k.lower() in {"eid", "eventid", "event_id", "id"}
            )

    # Preserve identifying query parameters for shared form URLs.
    def params(site):
        return sorted(
            (k, v)
            for k, v in parse_qsl(site.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in {"src", "ref"}
        )

    return params(source) == params(dest) and source.fragment == dest.fragment


def matched_receipt(page, target, action="", wait_for_result=False):
    # A completion tab may open while the original form waits for confirmation.
    tabs = page.context.pages
    if len(tabs) == 1:
        candidate = tabs[0]
    elif len(tabs) == 2 and page in tabs:
        candidate = next(tab for tab in tabs if tab != page)
        if result_identity(urlsplit(candidate.url)) == record_identity(
            urlsplit(candidate.url)
        ):
            return None
    else:
        return None
    current = candidate.url
    if not receipt_matches(target, current, action):
        return None
    if candidate != page and hasattr(page, "_radar_visit"):
        candidate._radar_visit = page._radar_visit
    state = receipt(candidate)
    site = urlsplit(current)
    if wait_for_result and not state and result_identity(site) != record_identity(site):
        # The page may have navigated before its result has rendered. Never click again.
        for _ in range(10):
            candidate.wait_for_timeout(200)
            if candidate.url != current:
                return "结果待核实"
            state = receipt(candidate)
            if state:
                break
        state = state or "结果待核实"
    if candidate.url != current:
        return None
    return state


def same_event(page, url):
    return (
        len(page.context.pages) == 1
        and result_identity(urlsplit(url)) == record_identity(urlsplit(url))
        and receipt_matches(url, page.url)
        and record_identity(urlsplit(page.url)) == record_identity(urlsplit(url))
    )


def cancellation(page, url, path, fallback="未提交"):
    # A participant can finish on the official site while the assistant waits.
    status = matched_receipt(page, url, wait_for_result=True)
    if status and status != "报名关闭":
        save_result(path, status)
        return status
    return fallback
