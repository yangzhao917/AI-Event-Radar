"""Public filters derived after source matching and deduplication."""

import re

from .global_events import scopes
from .regions import AREA_OPTIONS
from .search import LABELS, OPTIONS, UNKNOWN

REMOTE = {"线上", "在线", "线上+线下"}
AREAS = [area for area in AREA_OPTIONS if area not in REMOTE]
FILTER_LABELS = dict(LABELS, format="活动形式")
FILTER_OPTIONS = dict(
    OPTIONS, kind=[*OPTIONS["kind"], "普通竞赛"], format=["线上", "线下", UNKNOWN]
)
STATUSES = ("进行中", "已结束")


def classify_competition(item):
    """Apply the same categories to cached listings and fresh collections."""
    tags = item["tags"]
    kinds = tags.get("kind", [])
    title = item.get("title") or item.get("text", "")[:100]
    contest = item.get("competitionKind")
    if not contest:
        if "黑客松" in kinds or re.search(r"黑客松(?!与竞赛)|黑客马拉松|hackathon", title, re.I):
            contest = "黑客松"
        elif "Kaggle" in tags.get("site", []) or re.search(
            r"(?<!黑客松与)竞赛|比赛|大赛|挑战赛|锦标赛|\b(?:competition|contest|championship)\b", title, re.I
        ):
            contest = "普通竞赛"
    if contest:
        tags["kind"] = [
            k for k in kinds if k not in (UNKNOWN, "普通竞赛", "黑客松")
        ] + [contest]


def prepare_filters(item):
    if not item.get("tags"):
        return
    classify_competition(item)
    tags = item["tags"]
    original = tags.get("city", [])
    cities = [city for city in original if city not in REMOTE]
    formats = []
    if REMOTE.intersection(original):
        formats.append("线上")
    if "线上+线下" in original or any(city != UNKNOWN for city in cities):
        formats.append("线下")
    tags["format"] = formats or [UNKNOWN]
    tags["city"] = cities
    tags["area"] = list(
        dict.fromkeys(
            area for city in cities for area in scopes(city) if area not in REMOTE
        )
    )

    # Retain the combined scope for existing API clients and shared links.
    if "中国（含港澳台）" in tags["area"] and "港澳台" not in tags["area"]:
        tags["area"].append("中国大陆")
