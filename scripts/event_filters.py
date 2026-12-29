"""Public filters derived after source matching and deduplication."""

from .global_events import scopes
from .regions import AREA_OPTIONS
from .search import LABELS, OPTIONS, UNKNOWN

REMOTE = {"线上", "在线", "线上+线下"}
AREAS = [area for area in AREA_OPTIONS if area not in REMOTE]
FILTER_LABELS = dict(LABELS, format="活动形式")
FILTER_OPTIONS = dict(OPTIONS, format=["线上", "线下", UNKNOWN])
STATUSES = ("进行中", "已结束")


def prepare_filters(item):
    if not item.get("tags"):
        return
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
