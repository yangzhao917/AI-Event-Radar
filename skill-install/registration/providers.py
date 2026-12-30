from urllib.parse import urlsplit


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
