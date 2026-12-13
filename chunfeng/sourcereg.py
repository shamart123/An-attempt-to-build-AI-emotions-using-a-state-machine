# -*- coding: utf-8 -*-
"""来源注册表：一个来源 = sources.d/ 下一个 json，不需要改任何代码。

字段：
  id      唯一名，例如 "bili:feed"
  kind    content（文本内容） | numeric（数值，走旧词表路）
  desc    一句话说明
  pull    怎么拿：
          {"type":"cmd","argv":["node","...","--json"],"cwd":"...","timeout":120}
          {"type":"http","url":"https://...","timeout":20}
          {"type":"text","text":"固定的一段字"}
  map     可选：从 pull 结果里取条目（默认按 items/list/result 猜）
          {"items":"items","title":"title","desc":"desc","up":"up","views":"play","id":"bv"}
"""
import json
import os
import subprocess
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "sources.d")


def _files():
    if not os.path.isdir(DIR):
        return []
    return sorted(f for f in os.listdir(DIR) if f.endswith(".json"))


def load(one=None):
    out = {}
    for f in _files():
        try:
            with open(os.path.join(DIR, f), "r", encoding="utf-8-sig") as fh:
                d = json.load(fh)
            if d.get("id"):
                out[d["id"]] = d
        except Exception as e:
            out.setdefault("__bad__", []).append("%s: %s" % (f, e))
    return out if one is None else out.get(one)


def _run_cmd(spec):
    argv = spec.get("argv") or []
    r = subprocess.run(argv, cwd=spec.get("cwd") or None, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=int(spec.get("timeout") or 120))
    return r.stdout or ""


def _run_http(spec):
    req = urllib.request.Request(spec["url"], headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=int(spec.get("timeout") or 20)).read().decode("utf-8", "replace")


def pull(src_id):
    """返回 [{title, desc, up, views, sid}]；失败抛 RuntimeError（理由带出来）。"""
    d = load(src_id)
    if not d:
        raise RuntimeError("没有这个来源：%s" % src_id)
    spec = d.get("pull") or {}
    t = spec.get("type")
    if t == "text":
        return [{"title": d.get("desc") or src_id, "desc": spec.get("text") or "", "up": "", "views": 0, "sid": ""}]
    raw = _run_cmd(spec) if t == "cmd" else _run_http(spec) if t == "http" else None
    if raw is None:
        raise RuntimeError("来源 %s 的 pull.type 不认识：%s" % (src_id, t))
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0:
        a, b = raw.find("["), raw.rfind("]")
        if a < 0:
            raise RuntimeError("来源 %s 返回的不是 JSON" % src_id)
    data = json.loads(raw[a:b + 1])
    mp = d.get("map") or {}
    items = data.get(mp.get("items") or "items") if isinstance(data, dict) else data
    if isinstance(data, dict) and items is None:
        for k in ("list", "result", "videos", "data"):
            v = data.get(k)
            if isinstance(v, list):
                items = v
                break
            if isinstance(v, dict) and isinstance(v.get("list"), list):
                items = v["list"]
                break
    items = items or []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append({"title": str(it.get(mp.get("title") or "title") or ""),
                    "desc": str(it.get(mp.get("desc") or "desc") or ""),
                    "up": str(it.get(mp.get("up") or "up") or ""),
                    "views": it.get(mp.get("views") or "play") or 0,
                    "sid": str(it.get(mp.get("id") or "bv") or "")})
    return out


def as_text(it):
    return "《%s》\nUP：%s\n播放：%s\n简介：%s" % (it.get("title"), it.get("up"), it.get("views"), (it.get("desc") or "")[:200])
