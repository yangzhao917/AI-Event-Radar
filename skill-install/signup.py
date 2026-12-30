"""User-supervised registration for one free event. Never log form values."""

import argparse
import hashlib
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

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
    "表单已提交，报名结果待核实": r"提交成功|提交完成|您的答卷已经提交|答卷提交成功|感谢您的参与|response submitted",
    "候补": r"已加入候补名单|已加入候补|候补中|on the waitlist|waitlisted",
    "报名成功": r"报名成功|提交报名成功|注册参会成功|registration (successful|confirmed)|you.re going",
    "报名失败": r"报名失败|提交失败|registration failed",
    "报名关闭": r"报名已截止|报名截止了|已售罄|名额已满|报名已结束|registration closed|sold out",
}
BLOCKED = re.compile(
    r"非免费|不免费|not free|已截止|报名结束|售罄|名额已满|已取消|已结束|(?<!视为)已报名|候补|已提交|未开放|"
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
    r"^(提交报名|确认报名|立即报名|报名|提交申请|申请报名|提交问卷|提交|register|submit|request to join|sign up)$",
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
    label = re.sub(r"^(?:\d+[.、]?)?(?:请输入|请填写)?(?:您的|你的)?", "", label)
    label = re.sub(r"[（(](必填|required)[）)]$", "", label)
    parts = label.strip("\u200b").split("/")
    return next(
        (
            key
            for key, pattern in FIELDS.items()
            if all(re.fullmatch(pattern, part) for part in parts)
        ),
        None,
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
        "h1:visible,h2:visible,h3:visible,[role=status]:visible,[role=alert]:visible,button:visible,.submit-success:visible,.success-title:visible,.base-form-container_success_title:visible"
    ).all_inner_texts()
    matches = {
        state
        for s in text
        for state, pattern in STATUS.items()
        if re.fullmatch(pattern, s.strip().rstrip("!！。."), re.IGNORECASE)
    }
    return matches.pop() if len(matches) == 1 else None


def platform(url):
    host = urlsplit(url).hostname or ""
    if host.endswith(".feishu.cn") or host == "feishu.cn":
        return "飞书表单"
    if host in {"wjx.cn", "wjx.top"} or host.endswith((".wjx.cn", ".wjx.top")):
        return "问卷星"
    return {
        "huodongxing.com": "活动行",
        "www.huodongxing.com": "活动行",
        "luma.com": "Luma",
        "lu.ma": "Luma",
        "modelscope.cn": "魔搭社区",
        "www.modelscope.cn": "魔搭社区",
        "wj.qq.com": "腾讯问卷",
    }.get(host, "通用")


def luma_free(page):
    if platform(page.url) != "Luma":
        return False
    # Accept only the current event's single, available, zero-price offer.
    event_url = page.url.split("?")[0].split("#")[0].rstrip("/")
    events = []
    for raw in page.locator('script[type="application/ld+json"]').all_text_contents():
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Event":
            events.append(data)
    if len(events) != 1 or events[0].get("url") != event_url:
        return False
    offers = events[0].get("offers")
    if (
        not isinstance(offers, list)
        or len(offers) != 1
        or not isinstance(offers[0], dict)
    ):
        return False
    offer = offers[0]
    return bool(
        offer.get("@type") == "Offer"
        and offer.get("url") == event_url
        and offer.get("availability") == "https://schema.org/InStock"
        and re.fullmatch(r"0(?:\.0+)?", str(offer.get("price")))
    )


def free_ticket(page):
    tickets = page.locator("#hdx-tickets-pc:visible")
    choices = tickets.locator(".ticket-item:visible")
    eligible = [
        c
        for c in choices.all()
        if FREE.search(c.inner_text()) and not BLOCKED.search(c.inner_text())
    ]
    if len(eligible) != 1:
        return "请核对票种，未找到唯一可用免费票。"
    ticket = eligible[0]
    selected = tickets.locator(".ticket-item.selected:visible")
    if not selected.count():
        ticket.click(timeout=2500)
        page.wait_for_timeout(400)
    footer = tickets.locator(".hdx-forms-footer:visible")
    if (
        selected.count() != 1
        or not ticket.evaluate("e=>e.classList.contains('selected')")
        or footer.count() != 1
    ):
        return "请手动核对已选票种。"
    total = re.sub(r"\s+", "", footer.inner_text())
    step = footer.get_by_role("button", name="下一步", exact=True)
    if (
        not re.search(
            r"共1张[,，]合计[:：][¥￥]?0(?:\.0+)?(?:元)?(?:返回|下一步|$)", total
        )
        or BLOCKED.search(ticket.inner_text())
        or not FREE.search(ticket.inner_text())
        or step.count() != 1
        or not step.is_enabled()
        or not step.evaluate("b=>b.type==='button' && !b.form")
    ):
        return "未确认单张免费票合计为零，请手动核对。"
    step.click(timeout=2500)
    return "已选择一张免费票，请核对票种并自行完成登录。"


def open_entry(page):
    # Only fresh, anonymous registration sessions. Never invoked for inspection.
    site = platform(page.url)
    path = urlsplit(page.url).path
    state = receipt(page)
    if state:
        return state
    if re.search("报名已截止|已停止收集|报名已结束", page.locator("body").inner_text()):
        return "报名关闭"
    if page.locator("dialog:visible,[role=dialog]:visible").count():
        return "请核对当前弹窗。"
    if site == "活动行" and re.fullmatch(r"/event/\d+/?", path):
        entry = page.locator(
            "#hdx-submit-register-btn button[type=button]:visible"
        ).filter(has_text=re.compile(r"^\s*立即报名\s*$"))
        if entry.count() == 1 and entry.is_enabled() and entry.evaluate("b=>!b.form"):
            entry.click(timeout=2500)
            page.wait_for_timeout(900)
            if (
                platform(page.url) == site
                and urlsplit(page.url).path == path
                and page.locator("#hdx-tickets-pc:visible").count() == 1
            ):
                return free_ticket(page)
        return "请核对活动行票种及登录要求。"
    if site == "Luma":
        entry = page.locator(".cta button[type=button]:visible").filter(
            has_text=re.compile(
                r"^\s*(报名|注册|Register|Register Now|Request to Join)\s*$",
                re.IGNORECASE,
            )
        )
        if (
            luma_free(page)
            and entry.count() == 1
            and entry.is_enabled()
            and entry.evaluate("b=>!b.form")
        ):
            entry.click(timeout=2500)
            page.wait_for_timeout(850)
            return "请核对 Luma 报名弹窗及参会要求。"
        return "请核对 Luma 票种及报名入口。"
    event_path = unquote(path).rstrip("/").removesuffix("/活动介绍")
    if site == "魔搭社区" and re.fullmatch(r"/events/\d+", event_path):
        text = page.locator("body").inner_text()
        if re.search("扫码报名|小程序报名|扫描二维码报名", text):
            return "魔搭提示扫码或小程序报名，请自行完成。"
        label = re.compile(r"^(立即报名|去报名|我要报名)$")
        link = page.get_by_role("link", name=label)
        if link.count() == 1:
            dest = link.evaluate("a=>a.href")
            if not dest or not dest.startswith(origin(page.url) + "/"):
                return "魔搭使用站外报名入口，请先核对目标网站。"
            if re.fullmatch(
                r"/events/\d+/(?:form|registration-form)/?", urlsplit(dest).path
            ) and dest.startswith(origin(page.url) + event_path + "/"):
                page.goto(dest, wait_until="domcontentloaded")
                return "请核对魔搭报名表。"
        entry = page.locator(
            "button[type=button][aria-haspopup=dialog]:visible"
        ).filter(has_text=label)
        if entry.count() == 1 and entry.is_enabled() and entry.evaluate("b=>!b.form"):
            entry.click(timeout=2500)
            page.wait_for_timeout(850)
            return "请核对魔搭报名弹窗。"
        if re.search(r"登录\s*/\s*注册|请先登录", text):
            return "请自行登录魔搭并打开报名表。"
        return "请核对魔搭报名入口，避免一键提交。"
    return ""


# Limit custom controls to the corresponding platform's registration surface.
ROOTS = {
    "活动行": "#hdx-forms-pc, #hdx-form-pc, .hdx-register-form",
    "Luma": "form.registration-form-container",
    "魔搭社区": ".ant-modal-content, .ant-drawer-content",
    "问卷星": "#form1, #divQuestion",
    "腾讯问卷": ".survey-container, .questionnaire, .survey-wrap, .survey-form",
    "飞书表单": ".base-form-container",
}
QUESTIONS = r"""
e=>{
 const labelled=e.getAttribute('aria-labelledby')?.split(/\s+/).map(id=>document.getElementById(id)?.innerText).join(' ');
 const question=e.closest('.base-form-container_field_wrapper,.field,.survey_question,.question,.question-item,.form-item,.el-form-item,.ant-form-item,.form-group');
 const title=question?.querySelector('.base-form-container_title_wrapper,.field-label,.topichtml,.question-title,.question_title,.title-text,.el-form-item__label,.ant-form-item-label,label');
 return labelled || e.labels?.[0]?.innerText || title?.innerText || e.getAttribute('aria-label') || e.placeholder || e.name || '';
}
"""


def field_value(field):
    return field.evaluate(
        r"""e=>e.isContentEditable ? e.innerText.replace(/[\u200b\ufeff]/g,'').trim() : e.value"""
    )


def mapped_fields(form, provider):
    mapping = {}
    controls = "input:visible,textarea:visible"
    if provider == "飞书表单":
        controls += ",.base-form-container_field_wrapper [contenteditable=true]:visible"
    for field in form.locator(controls).all():
        if not field.evaluate(
            """e=>(e.isContentEditable || (['text','tel','email','url','textarea'].includes(e.type) && e.form===e.closest('form'))) && !e.matches('[role=combobox],[aria-haspopup=listbox],[readonly],[disabled]')"""
        ):
            continue
        key = field_name(field.evaluate(QUESTIONS))
        if key:
            if key in mapping:
                return None
            mapping[key] = field.element_handle()
    return {k: v for k, v in mapping.items() if not field_value(v)}


def inspect_form(page):
    site = origin(page.url)
    provider = platform(page.url)
    state = receipt(page)
    if state:
        return state, None
    body = page.locator("body").inner_text()
    if re.search(
        r"不能再接受新的答卷|问卷已(?:经)?(?:关闭|结束)|停止收集|已停止收集|已停止填写|报名已截止",
        body,
    ):
        return "报名关闭", None
    if re.search(r"需要登录后作答|请先登录|登录后报名|扫码登录|登录后填写", body):
        return "请本人登录后再检查报名表", None
    dialogs = page.locator("dialog:visible,[role=dialog]:visible")
    if dialogs.count() > 1:
        return "多个弹窗，请手动核对", None
    scope = dialogs.first if dialogs.count() else page
    root = None
    if provider in ROOTS:
        for selector in ROOTS[provider].split(", "):
            matches = scope.locator(selector + ":visible")
            if matches.count() > 1:
                return "存在多个报名区域，请手动核对", None
            if matches.count():
                root = matches.first
                break
    if (
        root is None
        and not dialogs.count()
        and provider in ("活动行", "Luma", "魔搭社区")
    ):
        if provider == "活动行" and page.locator("#hdx-tickets-pc:visible").count():
            return "请核对票种、数量和总价", None
        if provider == "魔搭社区" and re.search(
            "小程序报名|扫码报名|扫描二维码报名", body
        ):
            return "请手动扫码报名", None
        if (
            not page.locator("form:visible input:visible:not([type=search])").count()
            or page.locator("#hdx-submit-register-btn:visible").count()
        ):
            if provider == "魔搭社区" and re.search(r"登录\s*/\s*注册", body):
                return "请本人登录魔搭并打开报名表", None
            return "请先打开报名入口", None
    region = root or scope
    native = region.locator("form:visible")
    if native.count() > 1:
        return "请打开唯一的报名表，或手动处理", None
    if not native.count() and region is page:
        return "未找到报名表，请手动处理", None
    form = native.first if native.count() else region
    if form.evaluate("e=>!!e.closest('form') && !e.matches('form')"):
        return "请手动核对外层表单", None
    text = region.inner_text() if region is not page else body
    if (
        BLOCKED.search(text)
        or form.locator(
            "input[type=password],input[autocomplete=one-time-code],iframe,input[type=file]"
        ).count()
    ):
        return "涉及限制、费用或验证，请手动核对", None
    is_luma = (
        provider == "Luma"
        and form.evaluate("f=>f.matches('form.registration-form-container')")
        and luma_free(page)
    )
    if not is_luma and not re.search(
        r"报名|参会|register|registration|sign up|request to join|rsvp",
        text,
        re.IGNORECASE,
    ):
        return "未识别活动报名表", None
    mapping = mapped_fields(form, provider)
    if mapping is None:
        return "出现重复字段，请手动核对", None
    if not is_luma and not FREE.search(text):
        hint = " · 识别到 " + "、".join(mapping) if mapping else ""
        return "表单未明确免费，请手动核对" + hint, None
    action, method, target = form.evaluate("f=>[f.action,f.method,f.target]")
    if (
        action
        and method != "post"
        and not (is_luma and form.get_attribute("action") == "#")
    ):
        return "表单可能在网址中暴露资料，请手动核对", None
    if action and (origin(action) != site or target not in ("", "_self")):
        return "请手动核对提交地址和方式", None
    selectors = "button:visible,input[type=submit]:visible"
    if root is not None:
        selectors += (
            ", [role=button]:visible, #ctlNext:visible, .survey-btn-submit:visible"
        )
    candidates = [
        btn
        for btn in form.locator(selectors).all()
        if SUBMIT.fullmatch(
            (btn.inner_text() or btn.get_attribute("value") or "").strip()
        )
    ]
    if len(candidates) != 1:
        return "无法唯一确定报名按钮", None
    btn = candidates[0]
    if btn.evaluate(
        """b=>['formaction','formmethod','formtarget','formnovalidate'].some(a=>b.hasAttribute(a)) || ('form' in b && b.form!==b.closest('form'))"""
    ):
        return "需手动核对提交按钮", None
    if not is_luma and (
        not FREE.search(form.inner_text())
        or (root is None and (not action or btn.evaluate("b=>b.type!=='submit'")))
    ):
        btn = None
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
        [...(f.elements || f.querySelectorAll('input,select,textarea,button'))].map(e=>[e.name,e.type,e.value,e.checked,e.disabled]),
        [...f.querySelectorAll('[aria-checked],[aria-selected]')].map(e=>[e.getAttribute('aria-checked'),e.getAttribute('aria-selected')])]"""),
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
    if origin(page.url) != origin(url):
        return "跳转到其他网站，请先核对最终报名入口"
    if mode == "inspect":
        state, info = inspect_form(page)
        return (
            platform(page.url)
            + " · "
            + state
            + (" · 可填字段 " + "、".join(info[2]) if info else "")
        )
    from playwright.sync_api import TimeoutError as NavigationTimeout

    try:
        hint = open_entry(page)
    except NavigationTimeout:
        hint = "页面加载较慢，请手动核对当前步骤。不要重复点击。"
    changed = origin(page.url) != origin(url) or len(page.context.pages) != 1
    if changed:
        hint = "报名入口指向其他页面，请手动核实接收网站，不会自动填写或提交。"
    ui = browser.new_context(offline=True).new_page()
    if not panel(
        ui,
        event,
        (hint + "\n" if hint else "")
        + "请在活动标签页核对场次、免费票和报名表。登录或验证请亲自操作。\n"
        + origin(page.url),
        "检查报名表",
    ):
        return "已取消"
    if changed or origin(page.url) != origin(url):
        return "报名网站已变化，请重新核对入口"
    if len(page.context.pages) > 1:
        return "打开了多个页面，请手动核对报名入口"
    state, info = inspect_form(page)
    if not info:
        panel(ui, state, "未自动提交。请切回网页确认状态，必要时手动处理。", "关闭窗口")
        return state
    form, btn, mapping = info
    if platform(page.url) == "Luma" and form.get_attribute("action") == "#":
        # Luma handles submission in JavaScript. Never allow a native GET fallback.
        form.evaluate("f=>f.addEventListener('submit',e=>e.preventDefault())")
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
                    or field_value(field)
                ):
                    return "字段已变化，请手动核对"
                field.fill(values[name], timeout=3000)
                if not field_value(field):
                    return "填写未生效，请人工核对"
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
