"""Cloud search planning and explicit conversational constraints."""

import json
import logging
import os
import re
import unicodedata
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from .discover import NoRedirect
from .event_filters import AREAS, FILTER_LABELS, FILTER_OPTIONS, REMOTE
from .search_intent import SOURCES, COMPETITION, HACKATHON, source_request, competition_kinds
from .global_events import PLACES
from .regions import (
    CITY_ALIASES,
    CITY_PROVINCE,
    PROVINCE_CITIES,
    PROVINCE_NAMES,
    province_of,
)
from .priority import schedule_info as schedule_info
from .search import OPTIONS, RATINGS, RULES
from .search_dates import PERIOD, date_range


REGION_PATTERN = re.compile("|".join(sorted(PROVINCE_NAMES, key=len, reverse=True)))
LOCAL_PLACES = [city for city in PLACES if city not in REMOTE | {"全国", "中国"}]
CITY_OPTIONS = list(dict.fromkeys([*LOCAL_PLACES, *CITY_PROVINCE]))
DIRECT_CITIES = {"上海", "北京", "天津", "重庆", "香港", "澳门"}
REGION_GROUPS = {"江浙沪": ["江苏", "浙江", "上海"], "京津冀": ["北京", "天津", "河北"]}


def requested_provinces(question):
    names = []
    for group, members in REGION_GROUPS.items():
        if group in question:
            names.extend(members)
    for match in REGION_PATTERN.finditer(question):
        province = PROVINCE_NAMES[match[0]]
        if question.startswith(("吉林市", "海南州", "海南藏族自治州"), match.start()):
            continue
        names.append(province)
    return list(dict.fromkeys(names))


AMBIGUOUS_CITIES = {
    "合作",
    "东方",
    "来宾",
    "灯塔",
    "朝阳",
    "阿里",
    "安宁",
    "大同",
    "白银",
    "无为",
    "兴安",
}


def named_cities(question, province):
    if province in DIRECT_CITIES:
        return [province]
    names = []
    for city in PROVINCE_CITIES[province]:
        if city not in question:
            continue
        if city == province and city + "市" not in question:
            continue
        if city in AMBIGUOUS_CITIES and not (
            city + "市" in question
            or city + "地区" in question
            or province + city in question
            or province + "省" + city in question
        ):
            continue
        names.append(city)
    return [
        name
        for name in names
        if not any(name != other and name in other for other in names)
    ]


def regional_filter(question):
    for full, short in CITY_ALIASES.items():
        question = question.replace(full, short)
    provinces = requested_provinces(question)
    if not provinces:
        if "吉林市" in question:
            return dict(area=[], city=["吉林"])
        if "海南州" in question:
            return dict(area=[], city=["海南州"])
        return None
    if all(name in DIRECT_CITIES for name in provinces):
        return dict(area=[], city=provinces) if "中国" in question else None
    if not re.search("全省|全区|不只|不限于|不限城市", question):
        selected = [named_cities(question, province) for province in provinces]
        if all(selected):
            return dict(area=provinces, city=[city for group in selected for city in group])
    return dict(area=provinces, city=[])


def geography(query, changes):
    region = regional_filter(query)
    if region:
        changes.update(region)
        return region
    elif re.search("全部地区|不限地区|全球|所有地区|不限城市", query):
        changes.update(city=[], area=[])
    else:
        areas = []
        exclude_hmt = re.search(r"不(?:包)?含港澳台|排除港澳台|不包括港澳台", query)
        mainland = exclude_hmt or re.search(r"内地|大陆(?!架)", query)
        nationwide = re.search(r"全国|中国(?!港澳台)|国内", query) and not mainland
        if mainland or nationwide:
            areas.append("中国大陆")
        if nationwide or ("港澳台" in query and not exclude_hmt):
            areas.append("港澳台")
        if "海外" in query and "海外市场" not in query:
            areas.append("海外")
        if areas:
            cities = [name for name in CITY_OPTIONS if name in query and name not in AMBIGUOUS_CITIES]
            region = dict(area=areas, city=cities)
            changes.update(region)
            return region


def presentation_filters(question):
    changes = {}
    if re.search("不限(?:活动)?形式|形式不限|取消(?:活动)?形式|不限线上线下|线上线下都行", question):
        changes["format"] = []
    elif "线上" in question or "线下" in question:
        changes["format"] = [name for name in ("线上", "线下") if name in question]
        if re.search("排除线上|不要线上|不看线上", question):
            changes["format"] = ["线下"]
        elif re.search("排除线下|不要线下|不看线下", question):
            changes["format"] = ["线上"]
    # Activity lifecycle is independent of the time-of-day facet.
    for pattern, status in (
        ("不限状态|状态不限|取消(?:活动)?状态|全部状态|所有状态", "全部"),
        ("(?:排除|不要|不看|去掉)(?:进行中|未结束)", "已结束"),
        ("(?:排除|不要|不看|去掉)已结束|正在进行|进行中", "进行中"),
        ("未结束|还没结束|尚未结束", "进行中"),
        ("已结束|已经结束", "已结束"),
    ):
        if re.search(pattern, question):
            changes["status"] = status
            break
    return changes


def interpret(query, today):
    # Return only changed groups. A follow-up like “换成杭州” keeps other choices.
    changes = presentation_filters(query)
    for key, labels in {"city": LOCAL_PLACES, **OPTIONS}.items():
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
MAX_TOPICS = 12
MAX_TERMS_PER_TOPIC = 4
MAX_SEARCH_TERMS = MAX_TOPICS * MAX_TERMS_PER_TOPIC


class InputTooLong(ValueError):
    pass


class TruncatedPlan(ValueError):
    pass


class FilteredPlan(ValueError):
    """The provider declined the response. Do not retry or parse its text."""


class InvalidPlan(ValueError):
    """Only pass fixed diagnostic labels here, never model output."""


def decode_plan(payload):
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise InvalidPlan("模型未返回有效候选")
    choice = choices[0]
    reason = choice.get("finish_reason")
    message = choice.get("message")
    if reason == "content_filter" or (
        isinstance(message, dict) and message.get("refusal")
    ):
        raise FilteredPlan()
    if reason == "length":
        raise TruncatedPlan()
    if reason not in (None, "stop"):
        raise InvalidPlan("模型未正常完成输出")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        content = "".join(
            part["text"] for part in content
            if isinstance(part, dict) and part.get("type") in ("text", "output_text")
            and isinstance(part.get("text"), str)
        )
    if isinstance(content, dict):
        result = content
    else:
        if not isinstance(content, str) or not content.strip():
            raise InvalidPlan("模型返回空内容")
        start = content.find("{")
        if start < 0:
            raise InvalidPlan("模型未返回 JSON 对象")
        try:
            result, end = json.JSONDecoder().raw_decode(content, start)
        except json.JSONDecodeError as exc:
            raise InvalidPlan("模型返回的 JSON 不完整或无效") from exc
        if "{" in content[end:]:
            raise InvalidPlan("模型返回了多份筛选方案")
    if not isinstance(result.get("changes"), dict) or not isinstance(result.get("reply"), str):
        raise InvalidPlan("模型筛选方案字段异常")
    if "keywords" in result and not isinstance(result["keywords"], list):
        raise InvalidPlan("模型关键词字段异常")
    if "reset" in result and not isinstance(result["reset"], bool):
        raise InvalidPlan("模型重置字段异常")
    validated_changes(result)
    return result


def cloud_plan(question, context, today, storage=None):
    schema = dict(
        site=SOURCES,
        city=LOCAL_PLACES,
        area=[name for name in AREAS if name != "中国（含港澳台）"],
        **FILTER_OPTIONS,
    )
    instruction = f"""你是全球活动检索器。中国或全国用 area=["中国大陆","港澳台"]，大陆、港澳台、海外分别独立筛选。切换范围清空旧城市。仅在用户明确指定地理范围时设置 area 或 city，未指定时不要默认筛选中国。今天为上海时间{today}。只输出一个 JSON 对象，不输出代码块。
格式 {{"changes":{{}},"reply":"一句简短中文说明检索意图"}}。
仅参考当前有效条件。补充或修改条件时保留未涉及组。明确重新搜索时完整给出新条件。换城市、加条件、取消单个条件都不是重新搜索。
平台或渠道名称只用 site。换来源只更新 site，不附加关键词或清空已有条件。进行中不是今天开场，未指定开场日期不得设置 dates。竞赛不等同黑客松，普通竞赛和黑客松分别筛选。不得根据平台推测形式、地点、费用或活动类型。
线上或线下属于活动形式 format，不可当作城市、地区、关键词。省份和自治区用 area，清空 city，不得只选省会或代表城市。多个省份放在同一数组。地名不作关键词。明确指定城市时用 city，同时指定省份和城市时保留两者。
近、最近、过去加数量表示向过去回溯，未来、接下来加数量表示从今天向未来查询，均含今天。一个月按30天，上个月、下个月按完整自然月。本周和本月从今天开始。日期范围与星期分开，周末仅用 day，除非指定哪一周。不限日期时清除 dates。
changes 只包含本轮要更新的筛选组，同组多选为或，不同组为且。只用以下键和枚举数组 {json.dumps(schema, ensure_ascii=False)}。
可另用 dates 指定开场日期闭区间 [YYYY-MM-DD,YYYY-MM-DD]，exclude 布尔值排除营销推广。
条件取消用空数组，取消日期用 ["",""]。未提及的组不写。城市变更只改城市。只有明确要求人工评级时使用评级。
平台默认收录 AI 活动。“AI”“人工智能”“Artificial Intelligence”本身不代表技术方向、商业方向、活动类型或关键词。泛问时不要列举全部标签，也不要清空已有主题。例：“本周有哪些 AI 活动”只改 dates；“上海免费人工智能沙龙”只改 city、fee、kind。明确指定 Agent、AI 编程、AI 创业等才使用相应分类，不重复添加同义关键词。
技术沙龙用沙龙，不附加技术交流。具体主题必须在顶层 keywords 中保留，逐字提取当前请求中的原始主题，最多{MAX_TOPICS}个，保持原文和顺序，不要生成同义词、翻译、上下位词或重复当前条件。服务端统一扩展同义词。没有则省略，明确清除用空数组。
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
        temperature=0,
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
        if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
            usage.update(payload["usage"])
        return decode_plan(payload)


def failure_reason(exc):
    if isinstance(exc, FilteredPlan):
        return "模型未提供筛选方案（内容过滤或拒答）"
    if isinstance(exc, InvalidPlan):
        return str(exc)
    if isinstance(exc, json.JSONDecodeError):
        return "模型接口响应不是有效 JSON"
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
        site=SOURCES,
        city=CITY_OPTIONS,
        area=AREAS,
        **FILTER_OPTIONS,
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
            try:
                changes[key] = [
                    date.fromisoformat(v).isoformat() if v else "" for v in values
                ]
            except (TypeError, ValueError) as exc:
                raise InvalidPlan("模型日期字段异常") from exc
    keywords = result.get("keywords", result["changes"].get("keywords"))
    if isinstance(keywords, list):
        changes["keywords"] = [
            w.strip()[:40]
            for w in keywords[:MAX_SEARCH_TERMS]
            if isinstance(w, str) and w.strip()
        ]
    return changes


AI_NAME = re.compile(
    r"(?<![a-z])(?:ai|artificial\s+intelligence)(?![a-z])|人工智能", re.IGNORECASE
)
BROWSE_PHRASES = (
    r"重新搜索|重新搜|重新查|重新找|帮我|请问|一下|找找|看看|搜索|查询|推荐|列出|"
    r"有啥|有没有|都有什么|哪些|什么|所有|全部|相关|有关|关于|围绕|方面|领域|行业|主题|"
    r"技术(?=活动|沙龙|大会|交流)|活动|"
    r"\b(?:how many|what|are|there|show|find|me|events?)\b|"
    r"[请给我想查搜找看下有的在和或跟与是个吗呢吧呀及类都些场]|[\s，。！、？,.!?（）()]+"
)
BROWSE_WORDS = re.compile(
    r"不限|地区|全省|全国|国内|中国大陆|大陆|中国|港澳台|海外|线上|线下|市|省|"
    r"周[一二三四五六日天末]|工作日|晚上|白天|付费|近期|最新|即将|举办|参加|可以|报名|"
    r"\b(?:this week|next week|today|free)\b|" + BROWSE_PHRASES,
    re.IGNORECASE,
)


def general_ai_browse(question, changes):
    """Only classify a request as generic when all its words are accounted for."""
    if not AI_NAME.search(question) and "活动" not in question:
        return False
    if any(
        re.search(pattern, question, re.IGNORECASE)
        for key in ("tech", "business")
        for pattern in RULES[key].values()
    ):
        return False
    text = PERIOD.sub("", question)
    for place in sorted(
        changes.get("area", []) + changes.get("city", []), key=len, reverse=True
    ):
        text = text.replace(place, "")
    for key in ("fee", "access", "kind"):
        for pattern in RULES[key].values():
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)
    return not BROWSE_WORDS.sub("", AI_NAME.sub("", text))


def covered_by_categories(term, changes):
    """Only suppress exact category names and aliases, never narrower subjects."""
    labels = {
        name.replace(" ", "").lower()
        for key in OPTIONS
        for name in changes.get(key, [])
    }
    if "agent" in labels:
        labels.update(("智能体", "ai智能体", "aiagent", "agents"))
    if "大模型" in labels:
        labels.update(("llm", "llms", "大语言模型"))
    parts = re.split(r"或者|以及|或|和|与|、|[,，/]|\s+or\s+", term, flags=re.IGNORECASE)
    return all(re.sub(r"\s+", "", part).lower() in labels for part in parts)


def normalize_ai_intent(question, changes, generic):
    # Removing an invented change preserves a previous turn's selection.
    # An empty list would actively clear it.
    if generic:
        for key in ("tech", "business", "keywords", "value", *RATINGS):
            changes.pop(key, None)
        kind_text = question.replace("技术沙龙", "沙龙")
        kinds = [
            name
            for name, pattern in RULES["kind"].items()
            if re.search(pattern, kind_text, re.IGNORECASE)
        ]
        if kinds:
            changes["kind"] = kinds
        else:
            changes.pop("kind", None)


# Each group has a fixed order so equivalent names produce identical share links.
# Keep narrower subjects (e.g. 大模型安全) separate from the broader concept.
TOPIC_GROUPS = (
    ("人工智能安全", "AI安全", "AI 安全", "AI Safety"),
    ("大模型安全", "LLM安全", "LLM 安全", "LLM Safety"),
    ("机器人灵巧手", "灵巧手", "dexterous hand"),
    (
        "检索增强生成",
        "RAG",
        "retrieval augmented generation",
        "retrieval-augmented generation",
    ),
    ("提示词工程", "提示工程", "prompt engineering"),
    ("模型上下文协议", "MCP", "model context protocol"),
)
LITERAL_TOPIC = re.compile(r"关键词|标题|原文|精确匹配|不要扩展|不扩展")
SUBJECT = re.compile(
    r"(?:关于|围绕)\s*([^，。？！,?!]{1,500}?)(?:相关)?的\s*(?:AI\s*)?活动",
    re.IGNORECASE,
)


def topic_key(word):
    return " ".join(unicodedata.normalize("NFKC", word).casefold().split())


TOPIC_ALIASES = {topic_key(word): group for group in TOPIC_GROUPS for word in group}


TOPIC_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:"
    + "|".join(re.escape(word) for word in sorted(TOPIC_ALIASES, key=len, reverse=True))
    + r")(?![a-z0-9])",
    re.IGNORECASE,
)


def only_topic_and_date(question, topics):
    # Ignore unsolicited restrictions only if no other user instruction remains.
    text = PERIOD.sub("", question)
    for word in sorted(topics, key=len, reverse=True):
        text = re.sub(re.escape(word), "", text, flags=re.IGNORECASE)
    return not re.sub(BROWSE_PHRASES, "", AI_NAME.sub("", text), flags=re.IGNORECASE)


def stable_topics(question, changes):
    """Anchor topics in the request, never in a model-generated synonym list."""
    text = " ".join(question.split())
    literal = LITERAL_TOPIC.search(text)
    subject = SUBJECT.search(text) if not literal else None
    known = TOPIC_PATTERN.findall(text) if not literal else []
    # Only infer standalone aliases when no more specific qualifier is present.
    if known and general_ai_browse(TOPIC_PATTERN.sub("AI", text), changes):
        terms = known
        for key in ("tech", "business"):
            changes.pop(key, None)
    elif subject:
        phrase = subject[1].strip(" 「」“”")
        if covered_by_categories(phrase, changes):
            return [], []
        terms = re.split(r"或者|或|、|\s+or\s+", phrase, flags=re.IGNORECASE)
    else:
        # Use the source spelling and order, even for duplicate or reordered output.
        matches = []
        for word in changes.get("keywords", []):
            word = " ".join(unicodedata.normalize("NFKC", word).split())
            match = re.search(re.escape(word), text, re.IGNORECASE)
            if word and match:
                matches.append((match.start(), -len(word), match[0]))
        terms = []
        end = 0
        for start, _, word in sorted(matches):
            if start >= end:
                terms.append(word)
                end = start + len(word)

    groups = []
    labels = []
    seen = set()
    for term in terms:
        term = term.strip()
        if not term:
            continue
        if not literal and (
            re.fullmatch(r"(?:普通)?(?:竞赛|比赛|赛事|挑战赛|大赛|黑客松|hackathons?|competitions?|活动|平台|来源|渠道)", term, re.I)
            or ("format" in changes and term in ("线上", "线下", "线上活动", "线下活动"))
            or ("status" in changes and "status" in presentation_filters(term))
        ):
            continue
        if not literal and (
            AI_NAME.fullmatch(term.removesuffix("活动").strip())
            or province_of(term)
            or covered_by_categories(term, changes)
        ):
            continue
        group = (term,) if literal else TOPIC_ALIASES.get(topic_key(term), (term,))
        key = topic_key(group[0])
        if key not in seen:
            seen.add(key)
            labels.append(term)
            groups.append(group)
            if len(groups) == MAX_TOPICS:
                break
    return labels, search_terms(groups)


def search_terms(groups):
    return [
        group[i]
        for i in range(MAX_TERMS_PER_TOPIC)
        for group in groups
        if i < len(group)
    ]


CLEAR_DATE = re.compile(
    r"(?:把|将)?(?:日期(?:范围|限制|条件|筛选)?(?:取消|去掉|清除|清空|不限|移除)|"
    r"(?:不限|取消|去掉|清除|清空|移除)日期(?:范围|限制|条件|筛选)?)"
)


def date_only_request(question, today):
    text = re.sub(r"[\s，。！？,.!?]", "", question)
    text = re.sub(r"^(?:请)?(?:帮我)?(?:只)?", "", text).removesuffix("吧")
    text = re.sub(r"(?:其他|其它|其余)(?:筛选)?(?:条件)?(?:保持)?不变$", "", text)
    if CLEAR_DATE.fullmatch(text):
        return ["", ""], "已取消日期限制，其他筛选条件不变。"
    text = re.sub(
        r"^(?:把日期|日期|时间)?(?:换成|改成|改为|只看|换到|调整为|换为)?", "", text
    )
    span = date_range(text, today, standalone=True)
    if span:
        return [d.isoformat() for d in span], "已更新日期，其他筛选条件不变。"


def describe_changes(changes, labels, restart):
    parts = ["已重置"] if restart else []
    for key, values in changes.items():
        if key == "status":
            parts.append("活动状态 · " + values)
        elif key == "dates":
            parts.append(" 至 ".join(v or "不限" for v in values) if any(values) else "不限日期")
        elif key == "exclude":
            parts.append("排除推广" if values else "不限推广")
        else:
            name = FILTER_LABELS.get(key, "关键词")
            shown = labels if key == "keywords" and labels else values
            parts.append(name + " · " + " 或 ".join(shown) if shown else "不限" + name)
    return "，".join(parts) + "。" if parts else "未新增筛选条件。"


def constrain_changes(text, changes, sites, today):
    changes.pop("site", None)
    explicit = interpret(text, today)
    if not re.search(r"日期|时间|[年月周]|[今明昨后前每当]天|[一二三四五六七八九十0-9][日号天]|星期|礼拜|\d[-/]\d|近期|最近|today|tomorrow|week|month", text, re.I):
        changes.pop("dates", None)
    for key, pattern in {
        "format": "线上|线下|形式|在线|远程|现场|online|offline",
        "day": "周末|工作日|星期|周六|周日|周天|weekend|weekday",
        "period": "白天|晚上|晚间|夜间|时段|上午|下午|傍晚|evening",
        "fee": "费用|付费|免费|收费|票价|价格|免票|花钱|零元|0元|预算|free|paid",
        "access": "审核|审批|邀请|报名|准入|门槛|申请制|入场",
        "exclude": "营销|推广|广告|培训|招生",
    }.items():
        if not re.search(pattern, text, re.I):
            changes.pop(key, None)
    if "kind" not in explicit and not re.search(
        "类型|属性|类别|讲座|研讨|会议|交流|发布|路演|对接|培训|课程|比赛|竞赛|黑客松|hackathon|conference", text, re.I
    ):
        changes.pop("kind", None)
    if "kind" in changes and not HACKATHON.search(text):
        changes["kind"] = [v for v in changes["kind"] if v != "黑客松"]
        if not changes["kind"] and "kind" not in explicit:
            changes.pop("kind")
    if not COMPETITION.search(text) and "普通竞赛" in changes.get("kind", []):
        changes["kind"].remove("普通竞赛")
        if not changes["kind"]:
            del changes["kind"]
    changes.update(presentation_filters(text))
    if sites is None and not (presentation_filters(text) or COMPETITION.search(text) or HACKATHON.search(text) or LITERAL_TOPIC.search(text)):
        return
    for key in ("area", "city", "tech", "business", "value", *RATINGS):
        if key not in explicit and FILTER_LABELS[key] not in text:
            changes.pop(key, None)
    if sites is not None:
        for key in ("fee", "city", "day", "period", "access"):
            if key in explicit:
                changes[key] = explicit[key]
        if not LITERAL_TOPIC.search(text):
            # Source-only follow-ups must not create or erase a topic.
            residual = re.sub(r"更换|换成|切换|改成|改为|来源|平台|渠道|其他|条件|不变|只把|不限|日期|状态|进行中|未结束|已结束|竞赛|赛事|比赛|黑客松|普通|选", "", text)
            if not BROWSE_WORDS.sub("", AI_NAME.sub("", PERIOD.sub("", residual))):
                changes.pop("keywords", None)


def plan_search(question, context, today, planner=cloud_plan, storage=None):
    if re.fullmatch(
        r"(?:请)?(?:帮我)?(?:只)?(?:把|将)?(?:取消城市(?:筛选|限制|条件)?|不限城市|城市不限|城市(?:限制|筛选|条件)?(?:取消|去掉|清空))"
        r"(?:吧)?(?:[，,]?(?:其他|其它|其余)(?:筛选)?(?:条件)?(?:保持)?不变)?[。！!]?",
        re.sub(r"\s+", "", question),
    ):
        return dict(
            changes=dict(city=[]), reply="已取消城市限制，其他筛选条件不变。",
            engine="本地规则", reset=False,
        )
    date_change = date_only_request(question, today)
    if date_change:
        dates, reply = date_change
        return dict(
            changes=dict(dates=dates), reply=reply, engine="本地规则", reset=False
        )
    location = re.sub(r"^(?:我说的是|我是说|换成|改成|只看)", "", question)
    location = re.sub(r"(?:地区|全省|全区)?[。！!？?]?$", "", location)
    if location in REGION_GROUPS or (
        location in PROVINCE_NAMES and location not in DIRECT_CITIES
    ):
        provinces = REGION_GROUPS.get(location) or [PROVINCE_NAMES[location]]
        return dict(
            changes=dict(area=provinces, city=[]),
            reply=f"已切换到{'、'.join(provinces)}，其他筛选条件不变。",
            engine="本地规则",
            reset=False,
        )
    city = location.removesuffix("市") if location not in CITY_PROVINCE else location
    if city in CITY_PROVINCE and (
        location != question or (city not in PLACES and city not in AMBIGUOUS_CITIES)
    ):
        return dict(
            changes=dict(city=[city]),
            reply=f"已切换到{city}，其他筛选条件不变。",
            engine="本地规则",
            reset=False,
        )
    restart = bool(
        re.search(r"^(?:请)?(?:重新搜|重新查|重新找|重置|清空条件|从头搜)", question)
    )
    if restart:
        context = ""
    sites, intent = source_request(question, context)
    filtered = False
    for attempt in (1, 2):
        try:
            result = (
                planner(question, context, today, storage)
                if planner is cloud_plan
                else planner(question, context, today)
            )
            changes = validated_changes(result)
            engine = MODEL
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
            filtered = isinstance(exc, FilteredPlan)
            reason = failure_reason(exc)
            missing_key = isinstance(exc, KeyError) and exc.args == (
                "ATOMENGINE_API_KEY",
            )
            retry = (
                attempt == 1 and not isinstance(exc, OSError)
                and not filtered and not missing_key
            )
            LOG.warning(
                "搜索解析失败 attempt=%d retry=%s reason=%s type=%s",
                attempt,
                retry,
                reason,
                type(exc).__name__,
            )
            if retry:
                continue
            changes = interpret(intent, today)
            if sites is not None:
                changes["site"] = sites
            if not changes and not restart and len(question) <= 500:
                changes["keywords"] = [question]
            if not changes and len(question) > 500:
                return dict(error=reason + "，本地规则无法提取条件，请稍后再试。")
            if filtered:
                reply = "已使用本地规则筛选。" if changes else "已保留当前条件。"
            else:
                reply = reason + "，已用本地规则匹配，请核对筛选条件。"
            engine = "本地规则"
            break

    # Never let a model-supplied clear or guessed filter replace an unrelated
    # previous selection. The page applies only fields present in this patch.
    constrain_changes(intent, changes, sites, today)
    region = geography(intent, changes)
    if region and changes.get("keywords"):
        changes["keywords"] = [
            word for word in changes["keywords"]
            if word in AMBIGUOUS_CITIES or (
                word.removesuffix("地区") not in ("中国大陆", "中国", "大陆", "内地", "全国", "国内", "港澳台", "海外")
                and not province_of(word.removesuffix("地区"))
            )
        ]
    normalized = intent.strip()
    generic = general_ai_browse(normalized, changes)
    normalize_ai_intent(normalized, changes, generic)
    labels = []
    if not generic:
        labels, topics = stable_topics(normalized, changes)
        if topics:
            if only_topic_and_date(normalized, topics):
                changes.clear()
            changes["keywords"] = topics
        else:
            changes.pop("keywords", None)
    if sites is not None:
        changes["site"] = sites
    if not LITERAL_TOPIC.search(normalized):
        kinds = competition_kinds(normalized, sites)
        if kinds is not None:
            changes["kind"] = kinds
        elif COMPETITION.search(normalized) and sites == ["Kaggle"]:
            changes.pop("kind", None)
            if "活动属性 · " in context:
                changes["kind"] = []
    question = intent
    span = date_range(question, today)
    if span:
        dates = [d.isoformat() for d in span]
        changes["dates"] = dates
        if (
            "周末" in question
            and span[0].weekday() >= 5
            and (span[1] - span[0]).days <= 1
        ):
            changes.pop("day", None)
    if CLEAR_DATE.search(question) or re.search(
        "不限于本周|所有周末|每个周末", question
    ):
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
    if engine == MODEL or filtered:
        reply = describe_changes(changes, labels, restart)
    result = dict(changes=changes, reply=reply, engine=engine, reset=restart)
    if changes.get("keywords") and not LITERAL_TOPIC.search(normalized):
        result["topicLabels"] = labels
    return result
