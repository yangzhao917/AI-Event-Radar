"""Resolve explicit province, city and broader regional constraints."""

import re

from .event_filters import REMOTE
from .global_events import PLACES
from .regions import (
    CITY_ALIASES,
    CITY_PROVINCE,
    PROVINCE_CITIES,
    PROVINCE_NAMES,
)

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
