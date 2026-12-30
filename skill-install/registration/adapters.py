import json
import re
from urllib.parse import unquote, urlsplit

from .profile import field_name
from .protection import check_page
from .providers import platform
from .receipts import receipt
from .records import origin

BLOCKED = re.compile(
    r"非免费|不免费|not free|已截止|报名结束|售罄|名额已满|已取消|已结束|(?<!视为)已报名|候补|已提交|未开放|"
    r"押金|已满员|名额不足|已过期|登录后|实名验证|身份证|护照|支付|付款|付费|收费|购票|票价|订单|保证金|验证码|人机验证|"
    r"[¥￥$€£]|\d\s*元|(?:价格|总价|合计|费用|报名费|服务费|手续费|price|total)\s*[:：]?\s*\d|"
    r"(?:\b(?:cny|rmb|usd)\s*\d|\d\s*(?:cny|rmb|usd)\b)|captcha|payment|checkout|sold out|"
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


ZERO = r"0(?:\.0+)?"


FREE_TOTAL = rf"(?:免费|[¥￥]?\s*{ZERO}\s*元?)"


def price_text(text):
    # Only normalize complete amounts. Never consume the first zero of 0.01,
    # a price range or the last zero of 10元.
    from unicodedata import normalize

    text = normalize("NFKC", text)
    return re.sub(
        rf"(?<![\d.,+\-])(?:(?:票价|价格|总价|合计|报名费|费用)\s*:?\s*{FREE_TOTAL}|"
        rf"[¥￥]\s*{ZERO}\s*元?|{ZERO}\s*元)(?=\s*(?:$|\n))",
        "免费",
        text,
    )


def available_free_ticket(ticket):
    text = price_text(ticket.inner_text())
    return FREE.search(text) and not BLOCKED.search(text)


def free_ticket(page):
    check_page(page)
    tickets = page.locator("#hdx-tickets-pc:visible")
    choices = tickets.locator(".ticket-item:visible")
    eligible = [c for c in choices.all() if available_free_ticket(c)]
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
        not re.fullmatch(rf"共1张[,，]合计[:：]{FREE_TOTAL}(?:返回)?下一步", total)
        or not available_free_ticket(ticket)
        or step.count() != 1
        or not step.is_enabled()
        or not step.evaluate("b=>b.type==='button' && !b.form")
    ):
        return "未确认单张免费票合计为零，请手动核对。"
    check_page(page)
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


def hdx_step(page, region, form, action, method):
    """Bind the external action to the selected ticket and current event."""
    from urllib.parse import parse_qs

    event = re.fullmatch(r"/event/(\d+)/?", urlsplit(page.url).path)
    if not event or not action or method != "post":
        return None
    destination = urlsplit(action)
    if (
        destination.path != "/event/reg_submit"
        or parse_qs(destination.query, keep_blank_values=True).get("id") != [event[1]]
        or form.get_attribute("id") != "event_home_register_form"
        or region.locator("form").count() != 1
        or region.locator(".hdx-forms-footer:visible").count() != 1
        or form.evaluate("""f=>[...f.elements].some(e=>
             !f.contains(e) || (['submit','image'].includes(e.type) && e.getClientRects().length))""")
    ):
        return None
    summary = re.sub(r"\s+", "", region.inner_text()).split("请填写报名表单")[0]
    if (
        re.findall(r"\d+张", summary) != ["1张"]
        or summary.count("总价") != 1
        or not re.fullmatch(
            rf"已选票种.+?1张(?:价格[:：]?{FREE_TOTAL})?总价[:：]?{FREE_TOTAL}",
            summary,
        )
    ):
        return None
    step = region.locator(".hdx-forms-footer button[type=button]:visible").filter(
        has_text=re.compile(r"^\s*下一步\s*$")
    )
    if step.count() != 1 or not step.evaluate(
        "b=>!b.form && !b.closest('form') && !b.hasAttribute('form')"
    ):
        return None
    return step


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
    text = price_text(region.inner_text() if region is not page else body)
    if (
        BLOCKED.search(text)
        or (region if root is not None else form)
        .locator(
            "input[type=password],input[autocomplete=one-time-code],iframe,input[type=file]"
        )
        .count()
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
        for btn in region.locator(selectors).all()
        if SUBMIT.fullmatch(
            (btn.inner_text() or btn.get_attribute("value") or "").strip()
        )
    ]
    external = False
    steps = region.locator("button:visible, [role=button]:visible").filter(
        has_text=re.compile(r"^\s*下一步\s*$")
    )
    if steps.count():
        if provider != "活动行" or root is None or candidates or steps.count() != 1:
            return "请手动核对多步报名流程", None
        btn = hdx_step(page, region, form, action, method)
        if btn is None:
            return "请手动核对活动、票种和总价", None
        external = True
    elif len(candidates) == 1:
        btn = candidates[0]
    else:
        return "无法唯一确定报名按钮", None
    if btn.evaluate(
        """b=>['formaction','formmethod','formtarget','formnovalidate'].some(a=>b.hasAttribute(a)) || ('form' in b && b.form!==b.closest('form'))"""
    ):
        return "需手动核对提交按钮", None
    if not external and not form.evaluate("(f,b)=>f.contains(b)", btn.element_handle()):
        return "提交按钮不属于当前表单", None
    if not (is_luma or external) and (
        not FREE.search(price_text(form.inner_text()))
        or (root is None and (not action or btn.evaluate("b=>b.type!=='submit'")))
    ):
        btn = None
    if btn is None and not mapping:
        return "请在活动页手动报名", None
    return "可核对" if btn else "仅辅助填写，需手动提交", (form, btn, mapping)


def incomplete(form):
    # Include custom required fields and consent controls outside native validation.
    root = form.locator(
        "xpath=ancestor-or-self::*[@id='hdx-forms-pc' or @id='hdx-form-pc' or contains(concat(' ',normalize-space(@class),' '),' hdx-register-form ')][1]"
    )
    region = root if root.count() else form
    missing = []
    controls = region.locator(
        "input:visible,textarea:visible,select:visible,[contenteditable=true]:visible"
    )
    for field in controls.all():
        if field.evaluate("""e=>!e.disabled && (e.matches(':invalid,[aria-invalid=true]') ||
          ((e.required || e.getAttribute('aria-required')==='true' || e.closest('.is-required,.ant-form-item-required')) &&
          (e.type==='checkbox' ? !e.checked : !String(e.value??e.innerText).trim())))"""):
            missing.append(field_name(field.evaluate(QUESTIONS)) or "必填项")
    consent = region.evaluate("""r=>[...r.querySelectorAll('input[type=checkbox],[role=checkbox]')].some(e=>{
        const parent=e.closest('label,.el-checkbox,.agreement,.privacy,[role=checkbox]')||e.parentElement;
        return parent.getClientRects().length && /同意|已阅读|服务协议|隐私政策|I agree/i.test(parent.innerText) &&
            !(e.checked||e.getAttribute('aria-checked')==='true'||parent.classList.contains('is-checked'));
    })""")
    if consent:
        missing.append("请本人审阅协议")
    return list(dict.fromkeys(missing))
