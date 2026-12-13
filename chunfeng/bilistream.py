# -*- coding: utf-8 -*-
"""B 站作为感知层的一个正式来源：拉公开热门/搜索，把每条当成"她刷到的东西"交给 sense。

只走公开接口，不登录、不带 cookie。
"""
import json
import os
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"}
POPULAR = "https://api.bilibili.com/x/web-interface/popular?ps=%d&pn=1"
SEARCH = "https://api.bilibili.com/x/web-interface/search/type?search_type=video&keyword=%s&page=1"


def _get(url, timeout=15):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout))


def _clean(s):
    return (s or "").replace("<em class=\"keyword\">", "").replace("</em>", "").strip()


SURFCORE = os.path.join(os.path.expanduser("~"), ".dsh", "plugins", "surfcore", "tools", "bili.mjs")


def via_surfcore(n=5, timeout=120):
    """走 surfcore 标准接口：node bili.mjs feed -n N --json（按她的偏好分配、排除看过）。"""
    import subprocess
    if not os.path.exists(SURFCORE):
        return []
    r = subprocess.run(["node", SURFCORE, "feed", "-n", str(int(n)), "--json"],
                       cwd=os.path.dirname(SURFCORE), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    txt = r.stdout or ""
    a, b = txt.find("{"), txt.rfind("}")
    if a < 0 or b < 0:
        return []
    d = json.loads(txt[a:b + 1])
    out = []
    for it in d.get("items") or []:
        out.append({"title": it.get("title"), "desc": "偏好：%s" % it.get("via", ""),
                    "up": it.get("up"), "views": it.get("play"), "bv": it.get("bv")})
    return out


def fetch(kw=None, n=3):
    """返回 [{title, desc, up, views, bv}]，最多 n 条。"""
    out = []
    if not kw:
        try:
            got = via_surfcore(n)
        except Exception:
            got = []
        if got:
            return got[:n]
    if kw:
        try:
            d = _get(SEARCH % urllib.parse.quote(kw))
            items = (d.get("data") or {}).get("result") or []
        except Exception:
            items = []
        if not items:            # 搜索要签名/cookie，拿不到就退回热门再按词筛
            items = (_get(POPULAR % max(n * 8, 40)).get("data") or {}).get("list") or []
            toks = [x for x in kw.replace("，", " ").replace(",", " ").split() if x]
            hit = [x for x in items if any(t and t in ((x.get("title") or "") + (x.get("desc") or "")) for t in toks)]
            items = hit or items
        for it in items:
            out.append({"title": _clean(it.get("title")), "desc": _clean(it.get("description")),
                        "up": it.get("author"), "views": it.get("play"), "bv": it.get("bvid")})
    else:
        d = _get(POPULAR % max(n * 4, 20))
        for it in (d.get("data") or {}).get("list") or []:
            out.append({"title": it.get("title"), "desc": _clean(it.get("desc")),
                        "up": (it.get("owner") or {}).get("name"),
                        "views": (it.get("stat") or {}).get("view"), "bv": it.get("bvid")})
    return out[:n]


def as_text(item):
    return "《%s》\nUP：%s\n播放：%s\n简介：%s" % (
        item.get("title"), item.get("up"), item.get("views"), (item.get("desc") or "")[:200])
