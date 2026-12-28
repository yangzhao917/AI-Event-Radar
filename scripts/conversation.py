"""Cloud search planning and explicit conversational constraints."""

import json
import logging
import os
import re
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from .discover import NoRedirect
from .global_events import PLACES
from .priority import schedule_info as schedule_info
from .search import OPTIONS, RULES


def date_range(query, today):
    monday = today - timedelta(days=today.weekday())
    if "下周" in query:
        start = monday + timedelta(days=7)
        return start, start + timedelta(days=6)
    if "本周" in query or "这周" in query:
        return today, monday + timedelta(days=6)
    if "明天" in query:
        return (today + timedelta(days=1),) * 2
    if "今天" in query:
        return today, today
    if "本月" in query:
        next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        return today, next_month - timedelta(days=1)
    if re.search("两周|2周|14天|近期|最近", query):
        return today, today + timedelta(days=13)
    if re.search("未来一周|未来7天", query):
        return today, today + timedelta(days=6)


def geography(query, changes):
    if re.search("全部地区|不限地区|全球|所有地区|不限城市", query):
        changes.update(city=[], area=[])
    elif "港澳台" in query and not re.search("全国|中国|含港澳台", query):
        changes.update(city=[], area=["港澳台"])
    elif "台湾" in query and not any(
        x in query for x in ("台北", "台南", "台中", "高雄")
    ):
        changes.update(city=[], area=["台湾"])
    elif "全国" in query or "中国" in query:
        changes.update(city=[], area=["中国（含港澳台）"])
    elif "海外" in query and not changes.get("city"):
        changes.update(city=[], area=["海外"])


def interpret(query, today):
    # Return only changed groups. A follow-up like “换成杭州” keeps other choices.
    changes = {}
    for key, labels in {"city": PLACES, **OPTIONS}.items():
        if key not in (
            "city",
            "tech",
            "business",
            "kind",
            "fee",
            "access",
            "day",
            "period",
            "value",
        ):
            continue
        found = []
        for label in labels:
            pattern = RULES.get(key, {}).get(label, re.escape(label))
            if re.search(pattern, query, re.I) or (
                key not in ("fee", "access") and label.lower() in query.lower()
            ):
                found.append(label)
        if found:
            changes[key] = found
    geography(query, changes)
    if "付费" in query:
        changes["fee"] = ["收费"]
    if "要审核" in query and "不要审核" not in query:
        changes["access"] = ["审核制"]
    if "晚间" in query or "夜间" in query:
        changes["period"] = ["晚上"]
    if re.search("不要|排除|过滤|去掉", query) and re.search(
        "营销|推广|培训|招生|广告", query
    ):
        changes.pop("value", None)
        changes["exclude"] = True
    for key, pattern in {
        "city": "城市|地区",
        "fee": "票价|费用|价格",
        "day": "星期",
        "access": "门槛|准入",
        "tech": "技术方向",
        "kind": "类型",
        "business": "商业方向",
        "period": "时段",
    }.items():
        if re.search(f"(?:不限(?:{pattern})|(?:{pattern})不限)", query):
            changes[key] = []
    span = date_range(query, today)
    if span:
        changes["dates"] = [d.isoformat() for d in span]
    if "不限时间" in query or "时间不限" in query:
        changes.update(dates=["", ""], day=[], period=[])
    return changes


MODEL = "deepseek-v4.1-flash-1017"
ENDPOINT = "https://api.atomclub.cn/v1/chat/completions"


LOG = logging.getLogger(__name__)
# DeepSeek enforces the shared context limit using the actual prompt token count.
MAX_OUTPUT_TOKENS = 393_216


class InputTooLong(ValueError):
    pass


class TruncatedPlan(ValueError):
    pass


def decode_plan(payload):
    choice = payload["choices"][0]
    if choice.get("finish_reason") == "length":
        raise TruncatedPlan()
    content = choice["message"]["content"]
    result = json.loads(content[content.index("{") : content.rindex("}") + 1])
    if not isinstance(result["changes"], dict) or not isinstance(result["reply"], str):
        raise ValueError("invalid search plan")
    if "keywords" in result and not isinstance(result["keywords"], list):
        raise ValueError("invalid keywords")
    validated_changes(result)
    return result


def cloud_plan(question, context, today, storage=None):
    schema = dict(
        city=PLACES,
        area=["中国（含港澳台）", "海外", "线上", "港澳台", "台湾", "香港", "澳门"],
        **OPTIONS,
    )
    instruction = f"""你是全球活动检索器，中国优先，包含港澳台，今天为上海时间{today}。只输出一个 JSON 对象，不输出代码块。
格式 {{"changes":{{}},"reply":"一句简短中文说明检索意图"}}。
仅参考当前有效条件。补充或修改条件时保留未涉及组。明确重新搜索或发起独立新查询时在顶层加 "reset":true，并完整给出新条件。换城市、加条件、取消单个条件都不是重新搜索。
日期范围与星期分开，周末仅用 day，除非指定哪一周。不限日期时清除 dates。
changes 只包含本轮要更新的筛选组，同组多选为或，不同组为且。只用以下键和枚举数组 {json.dumps(schema, ensure_ascii=False)}。
可另用 dates 指定开场日期闭区间 [YYYY-MM-DD,YYYY-MM-DD]，exclude 布尔值排除营销推广。
条件取消用空数组，取消日期用 ["",""]。未提及的组不写。城市变更只改城市。只有明确要求人工评级时使用评级。
单纯提到AI不添加标签。技术沙龙用沙龙，不附加技术交流。除标签以外的具体主题用最多四个同义检索词 keywords（任一命中），没有则省略，明确清除用空数组。
回复只解释筛选，不编造场次、结果数量、报名状态或联网操作。"""
    messages = [
        {"role": "system", "content": instruction},
        {
            "role": "user",
            "content": json.dumps(
                {"当前有效条件": context, "当前请求": question}, ensure_ascii=False
            ),
        },
    ]
    payload = dict(
        model=MODEL,
        messages=messages,
        max_tokens=MAX_OUTPUT_TOKENS,
        thinking={"type": "disabled"},
        temperature=0.1,
        stream=False,
    )
    headers = {
        "Authorization": "Bearer " + os.environ["ATOMENGINE_API_KEY"],
        "Content-Type": "application/json",
    }
    req = Request(
        ENDPOINT, data=json.dumps(payload, ensure_ascii=False).encode(), headers=headers
    )
    from .analytics import meter

    with meter(storage, "chat") as usage:
        try:
            timeout = 60 if len(req.data) > 65536 else 18
            with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
                payload = json.load(response)
        except HTTPError as exc:
            if exc.code == 413 or (
                exc.code == 400
                and re.search(
                    r"context.length|maximum context|input.{0,40}(?:too long|exceed)|上下文长度",
                    exc.read(4096).decode(errors="replace"),
                    re.I,
                )
            ):
                raise InputTooLong() from None
            raise
        if isinstance(payload.get("usage"), dict):
            usage.update(payload["usage"])
        return decode_plan(payload)


def failure_reason(exc):
    if isinstance(exc, TruncatedPlan):
        return "模型输出被截断"
    if isinstance(exc, HTTPError):
        return f"模型接口错误（HTTP {exc.code}）"
    if isinstance(exc, URLError):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return "模型响应超时"
    if isinstance(exc, OSError):
        return "模型连接失败"
    if isinstance(exc, KeyError) and exc.args == ("ATOMENGINE_API_KEY",):
        return "模型配置缺失"
    return "模型返回格式异常"


def validated_changes(result):
    allowed = dict(
        city=PLACES,
        area=["中国（含港澳台）", "海外", "线上", "港澳台", "台湾", "香港", "澳门"],
        **OPTIONS,
    )
    changes = {}
    for key, values in result["changes"].items():
        if (
            key in allowed
            and isinstance(values, list)
            and all(v in allowed[key] for v in values)
        ):
            changes[key] = values
        elif key == "exclude" and isinstance(values, bool):
            changes[key] = values
        elif key == "dates" and isinstance(values, list) and len(values) == 2:
            changes[key] = [
                date.fromisoformat(v).isoformat() if v else "" for v in values
            ]
    if "keywords" in result and isinstance(result["keywords"], list):
        changes["keywords"] = [
            w.strip()[:40]
            for w in result["keywords"][:4]
            if isinstance(w, str) and w.strip()
        ]
    return changes


def plan_search(question, context, today, planner=cloud_plan, storage=None):
    restart = bool(
        re.search(r"^(?:请)?(?:重新搜|重新查|重新找|重置|清空条件|从头搜)", question)
    )
    if restart:
        context = ""
    for attempt in (1, 2):
        try:
            result = (
                planner(question, context, today, storage)
                if planner is cloud_plan
                else planner(question, context, today)
            )
            changes = validated_changes(result)
            reply = str(result["reply"])
            engine = MODEL
            restart = restart or result.get("reset") is True
            break
        except InputTooLong:
            LOG.warning("搜索输入超出上下文窗口")
            raise
        except (
            OSError,
            KeyError,
            IndexError,
            ValueError,
            TypeError,
            AttributeError,
        ) as exc:
            reason = failure_reason(exc)
            missing_key = isinstance(exc, KeyError) and exc.args == (
                "ATOMENGINE_API_KEY",
            )
            retry = attempt == 1 and not isinstance(exc, OSError) and not missing_key
            LOG.warning(
                "搜索解析失败 attempt=%d retry=%s reason=%s type=%s",
                attempt,
                retry,
                reason,
                type(exc).__name__,
            )
            if retry:
                continue
            changes = interpret(question, today)
            if not changes and not restart and len(question) <= 500:
                changes["keywords"] = [question]
            if not changes and len(question) > 500:
                return dict(error=reason + "，本地规则无法提取条件，请稍后再试。")
            reply = reason + "，已用本地规则匹配，请核对筛选条件。"
            engine = "本地规则"
            break

    geography(question, changes)
    if re.search("不限日期|日期不限|取消日期|不限于本周|所有周末|每个周末", question):
        changes["dates"] = ["", ""]
    if re.search("不限时间|时间不限|取消时间限制", question):
        changes.update(dates=["", ""], day=[], period=[])
    if (
        re.search("不限日期|日期不限|不限时间|时间不限|所有周末|每个周末", question)
        and "周末" in question
        and not re.search("不要周末|不限周末|取消周末|排除周末", question)
    ):
        changes["day"] = ["周末"]
    if re.search("不限关键词|清空关键词|取消关键词|不限主题|主题不限", question):
        changes["keywords"] = []
    return dict(changes=changes, reply=reply, engine=engine, reset=restart)
