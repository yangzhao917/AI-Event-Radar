"""User-supervised registration for one free event. Never log form values."""

import argparse
import hashlib
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

FIELDS = {
    "姓名": "姓名|真实姓名|名字|name|fullname|yourname|realname",
    "手机号": "手机|手机号|手机号码|联系电话|电话|phone|mobile|tel|phonenumber|mobilephone",
    "邮箱": "电子邮件|电子邮箱|邮箱|邮箱地址|常用邮箱|email|emailaddress|youremail",
    "公司": "公司|单位|公司名称|工作单位|所在公司|组织|机构|company|organization|employer",
    "职位": "职位|职务|岗位|jobtitle|position|role",
    "城市": "城市|所在城市|常驻城市|city",
    "个人主页": "个人主页|个人网站|website|homepage|personalwebsite",
    "个人介绍": "个人介绍|个人简介|自我介绍|bio|aboutyou",
    "兴趣方向": "兴趣方向|感兴趣的方向|interests",
}
STATUS = {
    "已报名": r"已报名|您已报名|你已报名|already registered|you.re registered",
    "待审核": r"报名待审核|待审核|审核中|申请已提交|pending approval|request submitted",
    "候补": r"已加入候补名单|已加入候补|候补中|on the waitlist|waitlisted",
    "报名成功": r"报名成功|提交报名成功|注册参会成功|registration (successful|confirmed)|you.re going",
    "报名失败": r"报名失败|提交失败|registration failed",
    "报名关闭": r"报名已截止|报名截止了|已售罄|名额已满|报名已结束|registration closed|sold out",
}
BLOCKED = re.compile(
    r"非免费|不免费|not free|已截止|报名结束|售罄|名额已满|已取消|已结束|已报名|候补|已提交|未开放|"
    r"押金|已满员|名额不足|已过期|登录后|实名验证|身份证|护照|支付|付款|付费|收费|购票|票价|订单|保证金|验证码|人机验证|"
    r"[¥￥$€£]\s*\d|\d\s*元|captcha|payment|checkout|sold out|"
    r"\bpaid\b|deposit|cancelled|canceled|waitlist|registration closed|already registered|verification code",
    re.IGNORECASE,
)
FREE = re.compile(
    r"免费(?:报名|参会|参加|注册|入场|票)|免票|免报名费|无需费用|(?:报名|参会|费用|活动费)[:： ]*免费|"
    r"free (?:registration|event|admission|ticket|entry|to attend)|(?:^|\n)\s*(?:免费|free)\s*(?:$|\n)",
    re.IGNORECASE,
)
SUBMIT = re.compile(
    r"^(提交报名|确认报名|立即报名|报名|提交申请|提交|register|submit|request to join|sign up)$",
    re.IGNORECASE,
)
SERVICE = "ai-event-radar"
PROFILE = "registration-profile"


def secure_store():
    try:
        import keyring

        backend = keyring.get_keyring()
        if backend.__class__.__module__ in {
            "keyring.backends.macOS",
            "keyring.backends.Windows",
            "keyring.backends.SecretService",
            "keyring.backends.kwallet",
        }:
            return backend
    except (ImportError, RuntimeError, OSError):
        return None
    return None


def field_name(text):
    label = re.sub(r"[\s*＊:：_\-]", "", text).lower()
    label = re.sub(r"^(请输入|请填写)", "", label)
    label = re.sub(r"[（(](必填|required)[）)]$", "", label)
    return next(
        (k for k, pattern in FIELDS.items() if re.fullmatch(pattern, label)), None
    )


def origin(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise ValueError("仅接受公开 HTTPS 页面")
    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        if re.fullmatch(
            r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname
        ) and not parsed.hostname.endswith((".local", ".localhost", ".internal")):
            return "https://" + parsed.netloc.lower()
    raise ValueError("请选择公开报名网址")


def receipt(page):
    # No body substring matches: event descriptions often mention “报名成功后”.
    text = page.locator(
        "h1:visible,h2:visible,h3:visible,[role=status]:visible,[role=alert]:visible,button:visible"
    ).all_inner_texts()
    matches = {
        state
        for s in text
        for state, pattern in STATUS.items()
        if re.fullmatch(pattern, s.strip().rstrip("!！。."), re.IGNORECASE)
    }
    return matches.pop() if len(matches) == 1 else None


def inspect_form(page):
    site = origin(page.url)
    state = receipt(page)
    if state:
        return state, None
    dialogs = page.locator("dialog:visible,[role=dialog]:visible")
    scope = dialogs.first if dialogs.count() == 1 else page
    forms = scope.locator("form:visible")
    if dialogs.count() > 1 or forms.count() > 1:
        return "请打开唯一的报名表，或手动处理", None
    if not forms.count() and scope is page:
        host = urlsplit(page.url).hostname
        return {
            "luma.com": "请先在 Luma 打开报名表",
            "www.huodongxing.com": "请先在活动行核对票种并打开报名表",
            "modelscope.cn": "请在魔搭核实登录要求和报名入口",
        }.get(host, "未找到报名表，请手动处理"), None
    form = forms.first if forms.count() else scope
    text = scope.locator("body").inner_text() if scope is page else scope.inner_text()
    if (
        BLOCKED.search(text)
        or form.locator(
            "input[type=password],input[autocomplete=one-time-code],iframe,input[type=file]"
        ).count()
    ):
        return "涉及限制、费用或验证，请手动核对", None
    if not re.search(
        r"报名|参会|注册参会|register|registration|sign up|request to join|rsvp",
        text,
        re.IGNORECASE,
    ):
        return "未识别活动报名表", None
    if not FREE.search(text):
        return "表单未明确免费，请手动核对", None
    action, method, target = form.evaluate("f=>[f.action,f.method,f.target]")
    if action and method != "post":
        return "表单可能在网址中暴露资料，请手动核对", None
    if action and (origin(action) != site or target not in ("", "_self")):
        return "请手动核对提交地址和方式", None
    candidates = []
    for btn in form.locator("button:visible,input[type=submit]:visible").all():
        if SUBMIT.fullmatch(
            (btn.inner_text() or btn.get_attribute("value") or "").strip()
        ):
            candidates.append(btn)
    if len(candidates) != 1:
        return "无法唯一确定报名按钮", None
    btn = candidates[0]
    if btn.evaluate(
        """b=>['formaction','formmethod','formtarget','formnovalidate'].some(a=>b.hasAttribute(a)) || b.form!==b.closest('form')"""
    ):
        return "需手动核对提交按钮", None
    if (
        not action
        or not FREE.search(form.inner_text())
        or btn.evaluate("b=>b.type!=='submit'")
    ):
        btn = None
    mapping = {}
    controls = form.locator("input:visible,textarea:visible")
    for i in range(controls.count()):
        field = controls.nth(i)
        if not field.is_editable() or field.input_value():
            continue
        kind, label = field.evaluate(
            """e=>[e.type,e.labels?.[0]?.innerText || e.getAttribute('aria-label') || e.placeholder || e.name]"""
        )
        if not field.evaluate("e=>e.form===e.closest('form')") or kind not in (
            "text",
            "tel",
            "email",
            "url",
            "textarea",
        ):
            continue
        key = field_name(label)
        if key:
            if key in mapping:
                return "出现重复字段，请手动核对", None
            mapping[key] = field.element_handle()
    if btn is None and not mapping:
        return "请在活动页手动报名", None
    return "可核对" if btn else "仅辅助填写，需手动提交", (form, btn, mapping)


def panel(ui, title, note, accept, fields=(), initial=None, remember=False):
    # Isolated offline context, no remote scripts or interpolation of user values.
    ui.set_content("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <title>AI 活动雷达 · 单场报名</title>
    <style>body{max-width:32rem;margin:5vh auto;padding:1rem;font:16px/1.65 system-ui;color:#202038}
    p{white-space:pre-wrap;overflow-wrap:anywhere}label{display:block;margin:.7rem 0}
    input:not([type=checkbox]){display:block;width:95%;padding:.55rem;font:inherit}
    button{font:inherit;padding:.5rem 1rem;margin:.5rem .6rem 0 0;cursor:pointer}
    #ok{background:#613acc;color:white;border:0;border-radius:.4rem}</style>
    <h2></h2><p></p><main></main><button id="ok"></button><button id="cancel">取消</button></html>""")
    ui.evaluate(
        """({title,note,accept,fields,initial,remember})=>{
      window.choice=null;
      document.querySelector('h2').textContent=title;
      document.querySelector('p').textContent=note;
      const main=document.querySelector('main');
      for(const name of fields){
        const label=document.createElement('label'), input=document.createElement('input');
        label.textContent=name;input.name=name;input.autocomplete='off';input.value=initial[name]||'';
        label.append(input); main.append(label);
      }
      if(remember){
        const label=document.createElement('label'), c=document.createElement('input');
        c.type='checkbox';label.append(c,' 将以上资料保存至系统钥匙串');main.append(label);
      }
      const ok=document.querySelector('#ok');ok.textContent=accept;
      ok.onclick=()=>{ok.disabled=true;window.choice=true};
      document.querySelector('#cancel').onclick=()=>window.choice=false;
    }""",
        {
            "title": title,
            "note": note,
            "accept": accept,
            "fields": list(fields),
            "initial": initial or {},
            "remember": remember,
        },
    )
    ui.bring_to_front()
    ui.wait_for_function("typeof window.choice==='boolean'", timeout=600000)
    if not ui.evaluate("window.choice"):
        return None
    return ui.evaluate(
        """()=>[Object.fromEntries([...document.querySelectorAll('input[name]')].map(e=>[e.name,e.value.trim()])),!!document.querySelector('input:checked')]"""
    )


def profile(ui, mode):
    store = secure_store()
    if mode != "register" and not store:
        return "系统钥匙串不可用，未保存资料"
    if mode == "forget":
        if not panel(ui, "删除报名资料", "仅删除本机钥匙串中的报名资料。", "确认删除"):
            return "已取消"
        if store.get_password(SERVICE, PROFILE):
            store.delete_password(SERVICE, PROFILE)
        return "已删除"
    old = json.loads(store.get_password(SERVICE, PROFILE) or "{}") if store else {}
    if mode == "profile":
        result = panel(
            ui, "报名资料", "空白字段不会保存。", "保存到系统钥匙串", FIELDS, old
        )
        if not result:
            return "已取消"
        store.set_password(
            SERVICE, PROFILE, json.dumps({k: v for k, v in result[0].items() if v})
        )
        return "资料已保存"
    return old, store


def record_path(url, occurrence):
    # Tracking parameters and title spelling must not make a second submission possible.
    site = urlsplit(url)
    key = hashlib.sha256(
        (site.netloc.lower() + site.path.rstrip("/") + "\n" + occurrence).encode()
    ).hexdigest()
    return Path.home() / ".local" / "state" / SERVICE / (key + ".status")


def review(form, btn, page):
    if (
        btn is None
        or not btn.is_enabled()
        or not form.evaluate("f=>f.matches(':valid')")
    ):
        return None
    # Keep this snapshot in process memory only. Never log it.
    return (
        page.url,
        form.evaluate("""f=>[f.action,f.method,f.innerText,
        [...f.elements].map(e=>[e.name,e.type,e.value,e.checked,e.disabled])]"""),
        btn.evaluate("b=>b.outerHTML"),
    )


def submit_once(page, form, btn, expected, path):
    state, info = inspect_form(page)
    if not info:
        return state
    if (
        not expected
        or info[1] is None
        or review(form, btn, page) != expected
        or not btn.evaluate(
            "(b,current)=>b.isConnected && b===current", info[1].element_handle()
        )
    ):
        return "页面或表单已变化，请重新核对"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf8") as file:
            file.write("结果待核实")
    except FileExistsError:
        return "已有提交记录，停止重复提交"
    try:
        btn.click(timeout=5000)
        for _ in range(30):
            page.wait_for_timeout(500)
            if origin(page.url) != origin(expected[0]):
                return "结果待核实"
            state = receipt(page)
            if state:
                path.write_text(state, encoding="utf8")
                return state
    except Exception:  # noqa: BLE001 - never expose browser errors containing private data
        return "结果待核实"
    return "结果待核实"


def run(browser, mode, url, event, occurrence=""):
    if mode in ("profile", "forget"):
        ui = browser.new_context(offline=True).new_page()
        return profile(ui, mode)
    origin(url)
    path = record_path(url, occurrence)
    event = f"{event} · {occurrence}"
    if mode == "register" and path.exists():
        return "已有提交记录，停止重复提交"
    page = browser.new_context(
        accept_downloads=False, service_workers="block"
    ).new_page()
    page.set_default_timeout(4000)
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(1200)
    if origin(page.url) != origin(url):
        return "跳转到其他网站，请先核对最终报名入口"
    if mode == "inspect":
        state, info = inspect_form(page)
        return state + (" · 可填字段 " + "、".join(info[2]) if info else "")
    ui = browser.new_context(offline=True).new_page()
    if not panel(
        ui,
        event,
        "请在活动标签页核对场次和免费票，打开报名表。需要登录或验证时请亲自操作。\n"
        + origin(page.url),
        "检查报名表",
    ):
        return "已取消"
    if origin(page.url) != origin(url):
        return "报名网站已变化，请重新核对入口"
    if len(page.context.pages) > 1:
        return "打开了多个页面，请手动核对报名入口"
    state, info = inspect_form(page)
    if not info:
        panel(ui, state, "未自动提交。请切回网页确认状态，必要时手动处理。", "关闭窗口")
        return state
    form, btn, mapping = info
    target = page.url
    if mapping:
        old, store = profile(ui, mode)
        result = panel(
            ui,
            event,
            origin(target) + "\n仅填写下列非空字段。网页可能即时保存，确认后再填入。",
            "授权填写",
            mapping,
            old,
            bool(store),
        )
        if not result:
            return "已取消"
        values, remember = result
        if remember:
            store.set_password(
                SERVICE,
                PROFILE,
                json.dumps({k: v for k, v in (old | values).items() if v}),
            )
        state, latest = inspect_form(page)
        if not latest or page.url != target or latest[2].keys() != mapping.keys():
            return "页面或字段已变化，未填写"
        for name, field in mapping.items():
            if values[name]:
                _, current = inspect_form(page)
                if (
                    page.url != target
                    or not current
                    or name not in current[2]
                    or not field.evaluate("(el,now)=>el===now", current[2][name])
                    or not field.is_visible()
                    or field.input_value()
                ):
                    return "字段已变化，请手动核对"
                field.fill(values[name], timeout=3000)
    page.bring_to_front()
    if btn is None:
        panel(
            ui,
            "需手动提交",
            "请切回活动页核对并自行完成报名。关闭本窗口会同时关闭活动页。",
            "关闭窗口",
        )
        return "仅辅助填写，未自动提交"
    if not review(form, btn, page) and not panel(
        ui,
        event,
        origin(target)
        + "\n请先切回活动页检查资料、补齐必填项并自行审阅条款。确认零费用后返回。",
        "已核对免费场次和资料",
    ):
        return "未提交"
    state, info = inspect_form(page)
    if not info or info[1] is None or page.url != target:
        return state if not info else "页面已变化，未提交"
    form, btn, _ = info
    expected = review(form, btn, page)
    if not expected:
        return "表单未完成，未提交"
    if not panel(
        ui,
        "确认提交报名",
        event
        + "\n"
        + origin(target)
        + "\n请切回报名页核对资料、场次、条款和费用。仅确认这场免费报名，确认后立即提交。",
        "确认提交一次",
    ):
        return "未提交"
    state = submit_once(page, form, btn, expected, path)
    panel(
        ui,
        state,
        "请在活动标签页核对回执并自行保存凭证。结果不明时不要重复报名。",
        "关闭窗口",
    )
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["inspect", "profile", "forget", "register"])
    parser.add_argument("--url", default="")
    parser.add_argument("--event", default="")
    parser.add_argument("--date", default="")
    args = parser.parse_args()
    if args.mode == "register":
        from datetime import date

        try:
            if not args.event.strip() or date.fromisoformat(args.date) < date.today():
                raise ValueError
            args.date = date.fromisoformat(args.date).isoformat()
        except ValueError:
            parser.error("需要活动名和未过期的日期 YYYY-MM-DD")
    try:
        from playwright.sync_api import Error, sync_playwright

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(
                    channel="chrome", headless=args.mode == "inspect"
                )
            except Error:
                browser = pw.chromium.launch(headless=args.mode == "inspect")
            print(run(browser, args.mode, args.url, args.event, args.date))
            browser.close()
    except ImportError:
        print("需要 Python Playwright 和可用的 Chrome 或 Chromium")
    except Exception:  # noqa: BLE001 - redact credential store and browser errors
        print("操作中断，请人工核对平台状态，不要重复提交。")


if __name__ == "__main__":
    main()
