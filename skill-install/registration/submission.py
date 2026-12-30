from .adapters import incomplete, inspect_form
from .protection import AccessStopped, check_page
from .receipts import matched_receipt, receipt_matches, same_event
from .records import SUBMITTED, save_result


def review(form, btn, page):
    if (
        btn is None
        or incomplete(form)
        or not btn.is_enabled()
        or btn.get_attribute("aria-disabled") == "true"
        or not form.evaluate(
            """f=>!f.querySelector(':invalid,[aria-invalid=true]') && (!f.matches('form') || f.matches(':valid'))"""
        )
    ):
        return None
    # Keep this snapshot in process memory only. Never log it.
    return (
        page.url,
        form.evaluate("""f=>[f.action,f.method,f.innerText,
        f.closest('#hdx-forms-pc,#hdx-form-pc,.hdx-register-form')?.innerText,
        [...(f.elements || f.querySelectorAll('input,select,textarea,button'))].map(e=>[e.name,e.type,e.value,e.checked,e.disabled]),
        [...f.querySelectorAll('[aria-checked],[aria-selected]')].map(e=>[e.getAttribute('aria-checked'),e.getAttribute('aria-selected')])]"""),
        btn.evaluate("b=>b.outerHTML"),
    )


def submit_once(page, form, btn, expected, path):
    if expected:
        state = matched_receipt(page, expected[0], wait_for_result=True)
        if state:
            if state != "报名关闭":
                save_result(path, state)
            return state
    if page.is_closed() or not expected or not same_event(page, expected[0]):
        return "场次不匹配，未自动提交"
    check_page(page)
    state, info = inspect_form(page)
    if not info:
        return state
    if (
        info[1] is None
        or review(form, btn, page) != expected
        or not btn.evaluate(
            "(b,current)=>b.isConnected && b===current", info[1].element_handle()
        )
    ):
        return "页面或表单已变化，请重新核对"
    check_page(page)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf8") as file:
            file.write("结果待核实")
    except FileExistsError:
        return "已有提交记录，停止重复提交"
    try:
        btn.click(timeout=5000)
        pending = None
        for attempt in range(30):
            page.wait_for_timeout(500)
            state = matched_receipt(page, expected[0], expected[1][0])
            if not state and not receipt_matches(expected[0], page.url, expected[1][0]):
                pending = None
                continue
            if state == SUBMITTED and attempt < 5:
                pending = state
                continue
            if state or (pending and attempt >= 5):
                state = state or pending
                path.write_text(state, encoding="utf8")
                return state
    except AccessStopped:
        raise
    except Exception:  # noqa: BLE001 - never expose browser errors containing private data
        return "结果待核实"
    return "结果待核实"
