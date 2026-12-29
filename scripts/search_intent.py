"""Ground source names and competition requests in the current turn."""

import re
import unicodedata

from .discover import SITES

ALIASES = {
    "Kaggle": r"kaggle(?:\.com)?|卡格尔",
    "魔搭社区": r"魔搭(?:社区)?|model\s*scope(?:\.cn)?",
    "AIEventNow": r"ai[\s-]*event[\s-]*now(?:\.com)?",
    "联谱": r"联谱|lian\s*pu(?:\.com)?",
    "去探索": r"去探索|qu\s*tan\s*suo(?:\.cn)?",
    "AI Builder Lab": r"ai[\s-]*builder[\s-]*lab(?:\.cn)?",
    "WaytoAGI": r"way\s*to\s*agi(?:\.com)?|通往\s*agi\s*之路",
    "活动行": r"活动行|huo\s*dong\s*xing(?:\.com)?",
    "Luma": r"lu\.?ma(?:\.com)?",
}
SOURCES = list(SITES)
SOURCE = re.compile(
    r"(?<![a-z0-9])(?:"
    + "|".join(
        f"(?P<site{i}>{ALIASES.get(site, re.escape(site))})"
        for i, site in enumerate(SOURCES)
    )
    + r")(?![a-z0-9])",
    re.I,
)
CLEAR_SOURCE = re.compile(
    r"(?:取消|去掉|清除|清空|不限|所有|全部)(?:活动)?(?:来源|平台|渠道)|"
    r"(?:来源|平台|渠道)(?:限制|筛选|条件)?(?:取消|不限|清除|清空)"
)
SWITCH = re.compile(r"换成|换到|改成|改为|切换到|切换至|换为|调整为")
COMPETITION = re.compile(r"竞赛|比赛|赛事|大赛|挑战赛|\bcompetitions?\b", re.I)
HACKATHON = re.compile(r"黑客松|黑客马拉松|hackathons?", re.I)
LITERAL = re.compile(
    r"(?:标题|原文|关键词|关键字|精确匹配|关于|围绕)(?:为|包含|含有|是|有|搜)?\s*[「“\"]?\s*$"
)


def source_request(question, context):
    """Return None for no edit, [] for clear, and the non-source part for topics."""
    text = unicodedata.normalize("NFKC", question)
    matches = []
    parts = []
    end = 0
    for match in SOURCE.finditer(text):
        if LITERAL.search(text[: match.start()]):
            continue
        parts.append(text[end : match.start()])
        end = match.end()
        matches.append((match.start(), SOURCES[int(match.lastgroup[4:])]))
    parts.append(text[end:])
    if not matches:
        return ([] if CLEAR_SOURCE.search(text) else None), text
    if re.search(r"不限于\s*$", text[: matches[0][0]]):
        return [], " ".join(parts)
    switches = list(SWITCH.finditer(text))
    if switches:
        targets = [(pos, name) for pos, name in matches if pos >= switches[-1].end()]
        if targets:
            matches = targets
    previous = re.search(r"(?:^|，)来源 · ([^，]+)", context)
    current = [v for v in previous[1].split(" 或 ") if v in SITES] if previous else []
    names = [name for _, name in matches]
    if (
        current
        and re.search(r"再加|加上|添加|增加|也看|也要|再看|同时看", text)
        and not switches
    ):
        names = current + names
    elif re.search(
        r"(?:去掉|取消|移除|不要|不看|排除)\s*(?:来源|平台|渠道)?\s*$",
        text[: matches[0][0]],
    ):
        names = [v for v in (current or SOURCES) if v not in names]
    return list(dict.fromkeys(names)), " ".join(parts)


def competition_kinds(text, sites):
    if re.search(
        r"(?:不限|取消)(?:活动)?(?:类型|属性|类别)|(?:类型|属性|类别)不限", text
    ):
        return []
    if re.search(
        r"普通竞赛(?:和|或|、|以及)黑客松|黑客松(?:和|或|、|以及)普通竞赛", text
    ):
        return ["普通竞赛", "黑客松"]
    if re.search(
        r"(?:普通|常规|一般|非黑客松)(?:的)?(?:竞赛|比赛|赛事)|(?:排除|不要|不看)黑客松",
        text,
    ):
        return ["普通竞赛"]
    if HACKATHON.search(text):
        return ["黑客松"]
    if COMPETITION.search(text):
        # Kaggle is entirely competitions. Avoid persisting a redundant kind
        # constraint when the user later switches to a mixed event platform.
        return None if sites == ["Kaggle"] else ["普通竞赛", "黑客松"]
    return None
