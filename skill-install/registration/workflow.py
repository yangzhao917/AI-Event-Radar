import sys
from contextlib import nullcontext

from .adapters import field_value, incomplete, inspect_form, open_entry
from .interface import focus, panel
from .profile import conversation, profile, save_answers, scoped_answers
from .protection import AccessStopped, Visit, check_page
from .providers import platform
from .receipts import (
    cancellation,
    matched_receipt,
    receipt,
    receipt_matches,
    same_event,
)
from .records import STATUS, local_status, origin, record_path, save_result
from .submission import review, submit_once


def run(browser, mode, url, event, occurrence="", chat=False, session=None):
    if mode in ("profile", "forget"):
        ui = browser.new_context(offline=True).new_page()
        return profile(ui, mode)
    origin(url)
    path = record_path(url, occurrence)
    event = f"{event} · {occurrence}"
    if mode == "status":
        return local_status(path)
    if mode == "verify" and not path.exists():
        return local_status(path)
    if mode == "register" and path.exists():
        return "已有提交记录，停止重复提交"
    visit = Visit(url, mode)
    try:
        with visit.reserve():
            try:
                with session or nullcontext() as ctx:
                    result = visit_event(
                        browser, mode, url, event, path, chat, visit, ctx
                    )
                visit.check()
            except Exception:
                visit.check()
                raise
            if mode == "inspect":
                visit.cache(result)
            return result
    except AccessStopped as exc:
        notice = str(exc)
        if mode == "register" and path.exists():
            notice += " 已有提交记录，请核对结果，不要重试。"
        return notice


def visit_event(browser, mode, url, event, path, chat, visit, ctx=None):
    page = (
        ctx.pages[0]
        if ctx
        else browser.new_context(
            accept_downloads=False, service_workers="block"
        ).new_page()
    )
    visit.attach(page)
    if ctx:
        ctx.set_offline(False)
    visit.check()
    page.set_default_timeout(4000)
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    check_page(page)
    readiness = {
        "Luma": ".cta button",
        "活动行": "#hdx-submit-register-btn button",
        "魔搭社区": 'button:text-is("立即报名"),a:text-is("立即报名"),.ant-modal-content',
        "飞书表单": ".base-form-container",
        "问卷星": "#form1,#divQuestion",
        "腾讯问卷": ".survey-container,.page-login,.questionnaire,.survey-wrap,.survey-form",
    }.get(platform(page.url))
    if readiness:
        from playwright.sync_api import TimeoutError as BrowserTimeout

        try:
            page.locator(readiness).first.wait_for(state="visible", timeout=5500)
        except BrowserTimeout:
            pass  # Other page layouts can still use native forms.
    else:
        page.wait_for_timeout(1200)
    check_page(page)
    if origin(page.url) != origin(url):
        return "跳转到其他网站，请先核对最终报名入口"
    if mode == "verify":
        if not receipt_matches(url, page.url):
            return "场次变化，保留原记录"
        state = matched_receipt(page, url, wait_for_result=True)
        if state in STATUS and state != "报名关闭":
            save_result(path, state)
            return "原页回执 · " + state
        return "未找到明确回执，保留原记录 · " + local_status(path)
    if mode == "inspect":
        state, info = inspect_form(page)
        return (
            platform(page.url)
            + " · "
            + state
            + (" · 可填字段 " + "、".join(info[2]) if info else "")
        )
    from playwright.sync_api import TimeoutError as NavigationTimeout

    if not same_event(page, url):
        return cancellation(page, url, path, "报名页面已变化，请核对场次")
    try:
        hint = open_entry(page)
    except NavigationTimeout:
        hint = "页面加载较慢，请手动核对当前步骤。不要重复点击。"
    changed = not same_event(page, url)
    if changed:
        hint = "报名入口指向其他页面，请手动核实接收网站，不会自动填写或提交。"
    check_page(page)
    ui = browser.new_context(offline=True).new_page()
    if platform(page.url) == "活动行" and not changed:
        try:
            page.locator(
                "#hdx-forms-pc:visible, #hdx-form-pc:visible, .hdx-register-form:visible"
            ).first.wait_for(timeout=3500)
        except NavigationTimeout:
            pass
    check_page(page)
    if chat:
        focus(page)
    if not chat and not panel(
        ui,
        event,
        (hint + "\n" if hint else "")
        + "请在活动标签页核对场次、免费票和报名表。登录或验证请亲自操作。\n"
        + origin(page.url),
        "检查报名表",
    ):
        return cancellation(page, url, path, "已取消")
    if changed or origin(page.url) != origin(url):
        return cancellation(page, url, path, "报名网站已变化，请重新核对入口")
    if len(page.context.pages) > 1:
        return cancellation(page, url, path, "打开了多个页面，请手动核对报名入口")
    while True:
        if not same_event(page, url):
            return cancellation(page, url, path, "报名入口已变化，未填写")
        state, info = inspect_form(page)
        if info:
            break
        if receipt(page) or state == "报名关闭":
            return report_result(ui, page, state, path, target_site=origin(url))
        if not panel(
            ui,
            state,
            (hint + "\n" if hint else "")
            + "请在活动页核对报名入口或亲自完成登录验证。不要重复报名。",
            "重新检查报名表",
        ):
            return cancellation(page, url, path, "已取消")
    form, btn, mapping = info
    if platform(page.url) == "Luma" and form.get_attribute("action") == "#":
        form.evaluate("f=>f.addEventListener('submit',e=>e.preventDefault())")
    target = page.url
    if mapping:
        saved, store = profile(ui, mode)
        old = scoped_answers(saved, event)
        result = (
            conversation(
                mapping,
                old,
                store,
                origin(target),
                mapping.keys() - scoped_answers(mapping, event).keys(),
            )
            if chat and sys.stdin.isatty()
            else "local"
        )
        if result == "local":
            result = panel(
                ui,
                event,
                origin(target) + "\n授权后仅填写非空项，网页可能即时保存。",
                "授权填写",
                mapping,
                {k: old[k] for k in mapping if k in old},
                bool(store),
            )
        if not result:
            return cancellation(page, url, path, "已取消")
        values, remember = result
        if remember:
            try:
                keep = scoped_answers(values, event)
                save_answers(store, saved, keep)
            except Exception:  # noqa: BLE001 - no keychain error details in output
                print("钥匙串保存未确认，资料只用于本次填写", flush=True)
        state, latest = inspect_form(page)
        if (
            not latest
            or not same_event(page, url)
            or page.url != target
            or latest[2].keys() != mapping.keys()
        ):
            return "页面或字段已变化，未填写"
        for name, field in mapping.items():
            if values[name]:
                _, current = inspect_form(page)
                if (
                    not same_event(page, url)
                    or page.url != target
                    or not current
                    or name not in current[2]
                    or not field.evaluate("(el,now)=>el===now", current[2][name])
                    or not field.is_visible()
                    or field_value(field)
                ):
                    return "字段已变化，请手动核对"
                check_page(page)
                field.fill(values[name], timeout=3000)
                field.press("Tab", timeout=2000)
        page.wait_for_timeout(350)
        if page.url != target:
            return "填写时页面已变化，请核对"
        failed = [
            name
            for name, field in mapping.items()
            if values[name]
            and (not field.is_visible() or field_value(field) != values[name])
        ]
        if failed:
            print("需核对字段", "、".join(failed), flush=True)
            if not panel(
                ui,
                event,
                "请在活动页核对这些字段并自行修正：" + "、".join(failed),
                "已核对字段",
            ):
                return cancellation(page, url, path)
        else:
            print(
                "已核对填入字段",
                "、".join(k for k, v in values.items() if v),
                flush=True,
            )
    focus(page)
    if btn is None:
        return manual_check(ui, page, path, target, "仅辅助填写，未自动提交")
    while True:
        if not same_event(page, target):
            return cancellation(page, target, path, "请核对报名网站，未自动提交")
        state, info = inspect_form(page)
        if not info or info[1] is None or page.url != target:
            if receipt(page):
                return report_result(ui, page, state, path, origin(target))
            return manual_check(ui, page, path, target, "页面变化，未自动提交")
        form, btn, _ = info
        expected = review(form, btn, page)
        if expected:
            break
        missing = incomplete(form)
        if not panel(
            ui,
            event,
            "请在报名网页补齐资料并亲自审阅协议，完成后返回。\n"
            + "、".join(missing or ["请检查页面提示"]),
            "重新检查",
        ):
            return cancellation(page, url, path)
    if not panel(
        ui,
        "确认提交报名",
        event
        + "\n"
        + origin(target)
        + "\n请切到报名页核对资料、场次、条款和费用。确认后只点击一次「"
        + (btn.inner_text().strip() or "提交")
        + "」，可能直接提交或要求验证。",
        "确认提交一次",
    ):
        return cancellation(page, url, path)
    state = submit_once(page, form, btn, expected, path)
    if state == "结果待核实" or "变化" in state:
        return manual_check(ui, page, path, target, state)
    return report_result(ui, page, state, path, origin(target))


def report_result(ui, page, state, path, target_site):
    if (
        not page.is_closed()
        and origin(page.url) == target_site
        and state in STATUS
        and state != "报名关闭"
    ):
        save_result(path, state)
    print("报名状态", state, flush=True)
    panel(
        ui,
        state,
        "请在活动页核对回执并自行保存凭证。结果不明时不要重复报名。",
        "关闭窗口",
    )
    return state


def manual_check(ui, page, path, target, state):
    site = origin(target)
    while not page.is_closed() and origin(page.url) == site:
        current = matched_receipt(page, target)
        if current and current != "结果待核实":
            return report_result(ui, page, current, path, site)
        if not panel(
            ui,
            state,
            "请切到活动页核对，若有验证请本人完成。不要重复报名。取消将关闭窗口。",
            "核验回执",
        ):
            current = matched_receipt(page, target)
            if current in STATUS and current != "报名关闭":
                save_result(path, current)
                return current
            break
    return state
