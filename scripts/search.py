"""Filter an offline discovery snapshot or event list. No network access."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .events import local
    from .global_events import scopes
else:
    from events import local
    from global_events import scopes

UNKNOWN = "未标明"
LABELS = dict(area="地区",city="城市", site="来源", tech="技术方向", business="商业方向",
              kind="活动属性", fee="费用", access="准入", day="星期",
              period="开场时段", value="活动价值线索")
RATINGS = dict(depth="技术深度", speakers="嘉宾质量", networking="人脉价值", promotion="商业推广程度")
LABELS.update(RATINGS)
RULES = {
    "tech": {
        "大模型": r"大模型|语言模型|\bLLMs?\b|模型微调|模型训练",
        "Agent": r"智能体|(?<![a-z])agents?(?:ic)?(?![a-z])",
        "AI 编程": r"AI\s*(?:编程|编码|coding)|vibe\s*coding|Claude Code|Cursor|Codex",
        "多模态": r"多模态|文生图|文生视频|图生视频|AI\s*(?:影像|视频|漫剧|绘画|短片|音乐)",
        "具身智能": r"具身|人形机器人|机器人学习",
        "AI Infra": r"AI\s*Infra|算力|推理加速|模型部署|GPU|AI\s*基础设施",
    },
    "business": {
        "AI 创业": r"创业|初创|创始人|超级个体|一人公司|\bOPC\b",
        "融资": r"融资|投融资|天使投资|风险投资|创投|投资人|\bVC\b",
        "出海": r"出海|跨境|海外市场|全球化",
        "企业落地": r"企业.{0,10}(?:AI|智能|落地)|落地实践|产业落地|降本增效|数字化转型",
        "商业化": r"商业化|变现|盈利|商业模式|获客|商业增长",
    },
    "kind": {
        "技术交流": r"技术交流|技术分享|技术实践|开发者|技术沙龙|技术大会|技术研讨",
        "资源对接": r"资源对接|产业对接|供需对接|资源链接|资源共享|项目链接|项目对接",
        "产品发布": r"发布会|产品发布|新品发布|产品首发",
        "投资路演": r"路演|demo\s*day",
        "黑客松": r"黑客松(?!与竞赛)|hackathon",
        "沙龙": r"沙龙|meetup|交流会|分享会",
        "工作坊": r"工作坊|workshop",
        "峰会": r"大会|峰会|论坛",
    },
    "fee": {
        "免费": r"(?<![非不])免费(?!领取|资料|试用|赠送)|免票|免报名费|[¥￥]\s*0(?:\.0+)?(?![.\d])|(?<![.\d])0元",
        "收费": r"(?<![不免])收费|付费(?:参加|报名|入场)|[¥￥]\s*(?:[1-9]\d*|0\.\d*[1-9])|(?:票价|报名费|费用|早鸟票)\s*[：:]?\s*[1-9]\d*元",
    },
    "access": {
        "审核制": r"(?<![无不])需(?:要)?审核|须审核|审核制|审核通过|报名审核|待审核|申请制|(?<![无不])需审批",
        "邀请制": r"邀请制|仅限受邀|定向邀请|凭邀请函|仅限邀请",
        "免审核": r"免审核|无需审核|不需要?审核|无需审批|直接入场",
    },
    "value": {
        "技术深度": r"源码|架构|实战|实操|动手|算法|技术拆解|技术实践|技术细节|模型微调",
        "嘉宾资历": r"教授|研究员|科学家|技术负责人|首席|联合创始人|CTO|资深工程师",
        "人脉价值": r"自由交流|社交|人脉|资源对接|供需对接|圆桌|闭门|交流环节|networking",
        "商业推广": r"招生|招商|代理招募|加盟|课程推介|产品推介|产品宣讲|训练营|培训班|销售转化",
    },
}
OPTIONS = {key: list(rules) for key, rules in RULES.items()}
OPTIONS.update({key: ["高", "中", "低"] for key in RATINGS})
OPTIONS.update(day=["工作日", "周末"], period=["白天", "晚上"])


def time_tags(row):
    if row.get("start"):
        start = local(row["start"].replace("Z", "+00:00"))
        weekday = start.weekday()
        hour = start.hour if len(row["start"]) > 10 else None
    else:
        # Only read a listing's leading schedule, never dates in the description.
        match = re.match(r"^\d{1,2}/\d{1,2}\s+周([一二三四五六日天])(?:\s+([01]?\d|2[0-3]):[0-5]\d)?", row.get("text", ""))
        if not match:
            return {}
        weekday = "一二三四五六日天".index(match[1])
        hour = int(match[2]) if match[2] else None
    result = {"day": ["周末" if weekday >= 5 else "工作日"]}
    if hour is not None:
        result["period"] = ["白天" if 6 <= hour < 18 else "晚上"]
    return result


def classify(row):
    text = row.get("text") or " ".join(row.get(k, "") for k in ("name", "summary", "terms", "place"))
    tags = {"city": [row.get("city") or row.get("city_hint") or UNKNOWN],
            "site": [row.get("site") or row.get("source") or UNKNOWN], **time_tags(row)}
    tags["area"]=scopes(tags["city"][0])
    evidence = {}
    for key, rules in RULES.items():
        content = (row.get("terms") or text) if key in ("fee", "access") else text
        tags[key] = []
        for label, pattern in rules.items():
            match = re.search(pattern, content, re.I)
            if match:
                tags[key].append(label)
                evidence[label] = match[0]
    for key, values in row.get("facets", {}).items():
        if key not in OPTIONS or not isinstance(values, list) or any(v not in OPTIONS[key] for v in values):
            raise ValueError(f"无效筛选标签 {key} {values}")
        if key in RATINGS and len(values) > 1:
            raise ValueError(f"{RATINGS[key]}只能标注一个等级")
        tags[key] = values
        evidence.update(dict.fromkeys(values, "手工标注"))
    for key in LABELS:
        if not tags.get(key):
            tags[key] = [UNKNOWN]
    url = row["url"]
    link = urlsplit(url)
    if link.scheme != "https" or not link.hostname or link.username or any(c.isspace() for c in url):
        raise ValueError("需要完整 HTTPS 链接")
    return dict(text=text, url=url, start=row.get("start", ""), tags=tags,
                evidence={v: evidence[v] for k in RULES for v in tags[k] if v in evidence},
                verified=row.get("verified") is True)


def matches(item, filters, words, exclude_promo=False):
    tags = item["tags"]
    return (not (exclude_promo and ("商业推广" in tags["value"] or "高" in tags["promotion"]))
            and all(not values or set(values).intersection(tags[key]) for key, values in filters.items())
            and all(word.lower() in item["text"].lower() for word in words.split()))


def render(items, checked):
    options = {key: OPTIONS.get(key) or sorted({v for item in items for v in item["tags"][key]} - {UNKNOWN})
               for key in LABELS}
    payload = json.dumps(dict(items=items, checked=checked, labels=LABELS, options=options,
                              unknown=UNKNOWN, ratings=RATINGS), ensure_ascii=False).replace("<", r"\u003c")
    return Path(__file__).with_name("search.html.template").read_text(encoding="utf8").replace("__DATA__", payload)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--format", choices=("html", "json"), default="html")
    cli.add_argument("--query", default="", help="空格分隔，所有关键词都需出现")
    cli.add_argument("--exclude-promo", action="store_true", help="排除含商业推广信号的活动")
    for key, label in LABELS.items():
        cli.add_argument("--" + key, action="append", help=label + "，可重复",
                         choices=OPTIONS[key] + [UNKNOWN] if key in OPTIONS else None)
    args = cli.parse_args()
    data = json.loads(args.file.read_text(encoding="utf8"))
    rows = data.get("candidates", data.get("events"))
    if not isinstance(rows, list):
        cli.error("需要 candidates 或 events 列表")
    filters = {key: getattr(args, key) for key in LABELS}
    items = [item for item in map(classify, rows) if matches(item, filters, args.query, args.exclude_promo)]
    print(render(items, data.get("checked", "")) if args.format == "html"
          else json.dumps(items, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
