import json
import re
import sys

from .interface import panel
from .records import SERVICE

FIELDS = {
    "姓名": "姓名|真实姓名|名字|name|fullname|yourname|realname",
    "手机号": "手机|手机号|手机号码|联系电话|电话|phone|mobile|tel|phonenumber|mobilephone",
    "邮箱": "电子邮件|电子邮箱|邮箱|邮箱地址|常用邮箱|email|emailaddress|youremail",
    "公司": "公司|单位|公司名称|工作单位|所在公司|组织|机构|company|organization|employer",
    "微信": "微信|微信号|微信id|wechat|wechatid",
    "主营类目": "主营类目|主营品类|主营产品类目|主营产品类别",
    "主营跨境平台": "主营跨境平台|主要跨境平台|主营跨境电商平台",
    "职位": "职位|职务|岗位|jobtitle|position|role",
    "城市": "城市|所在城市|常驻城市|city",
    "个人主页": "个人主页|个人网站|website|homepage|personalwebsite",
    "个人介绍": "个人介绍|个人简介|自我介绍|bio|aboutyou",
    "兴趣方向": "兴趣方向|感兴趣的方向|interests",
}


BUSINESS = {"主营类目", "主营跨境平台"}


ONE_TIME = {
    "现场提问": "现场提问|想问的问题|想向嘉宾提问的问题|给嘉宾的问题",
    "报名理由": "报名理由|报名原因|申请理由",
    "参会目的": "参会目的|参与目的|参会目标",
}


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
            for key, pattern in (FIELDS | ONE_TIME).items()
            if all(re.fullmatch(pattern, part) for part in parts)
        ),
        None,
    )


def private_answer():
    import getpass
    import warnings

    if not sys.stdin.isatty():
        raise RuntimeError("需要独立终端")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("等待对话回复 > ").strip()


def save_answers(store, old, answers):
    selected = {k: v for k, v in answers.items() if k in FIELDS and v}
    if not selected:
        return
    merged = {k: v for k, v in (old | selected).items() if k in FIELDS and v}
    store.set_password(SERVICE, PROFILE, json.dumps(merged))
    if json.loads(store.get_password(SERVICE, PROFILE) or "{}") != merged:
        raise RuntimeError("资料未保存")


def conversation(mapping, old, store, site, temporary=()):
    """Only emit trusted field names. No values in argv, output or plaintext files."""
    values = {k: old.get(k, "") if k in FIELDS else "" for k in mapping}
    missing = [k for k in values if not values[k]]
    if not store:
        print("凭据库不可用，本次仅临时填写。", flush=True)
    if missing:
        print("本场缺项", "、".join(missing), flush=True)
    pending = set(missing)
    for key in missing:
        if key not in pending:
            continue
        while key in pending:
            n = len(missing) - len(pending) + 1
            print(
                f"第 {n}/{len(missing)} 项 · {key}"
                + ("（仅本次）" if key in ONE_TIME or key in temporary else ""),
                flush=True,
            )
            line = private_answer()
            if line == "取消":
                return None
            if line == "本机填写":
                return "local"
            if line == "跳过":
                pending.remove(key)
                break
            try:
                answer = json.loads(line)
            except ValueError:
                answer = None
            if (
                not isinstance(answer, dict)
                or not answer
                or not set(answer) <= pending
                or not all(
                    isinstance(v, str)
                    and v.strip()
                    and len(v) <= 1000
                    and v.isprintable()
                    for v in answer.values()
                )
            ):
                print("请按缺项名称提供非空文本。", flush=True)
                continue
            for name, value in answer.items():
                values[name] = value.strip()
                pending.remove(name)
    supplied = {k: v for k, v in values.items() if v}
    if not supplied:
        return "local"
    saveable = [k for k in missing if k in FIELDS and k not in temporary and values[k]]
    print("接收网站", site, "拟填写", "、".join(supplied), flush=True)
    if store and saveable:
        print("可保存至本机钥匙串", "、".join(saveable), flush=True)
    while True:
        print("等待本场填写授权（不提交）", flush=True)
        decision = private_answer()
        if decision == "取消":
            return None
        if decision == "本机填写":
            return "local"
        if decision == "授权填写":
            return values, False
        if decision == "保存并授权填写" and store and saveable:
            return values, True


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
    try:
        old = json.loads(store.get_password(SERVICE, PROFILE) or "{}") if store else {}
        old = {k: v for k, v in old.items() if k in FIELDS and isinstance(v, str)}
    except Exception:  # noqa: BLE001 - never print credential backend errors
        if mode != "register":
            return "无法访问系统钥匙串"
        old, store = {}, None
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


def scoped_answers(old, event):
    # Existing business answers are for cross-border commerce only.
    if re.search(r"跨境|出海电商|cross[- ]border", event, re.IGNORECASE):
        return old
    return {k: v for k, v in old.items() if k not in BUSINESS}
