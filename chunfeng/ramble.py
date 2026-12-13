# -*- coding: utf-8 -*-
"""废话系统（RAMBLE）——只改"怎么说"，不改"说什么"。

人味优先（2026-12-11 用户定）：不再按"每轮都要凑齐重复/跑题/细节/收尾"，
而是每轮最多加一类、至多一处；短答复原样放行；同一句、同一个口头尾只能出现一次。

对外只有 expand(core, ctx, eng, u)。
"""
from __future__ import annotations

import hashlib
import os
import random
import re

ENABLED = os.environ.get("RAMBLE", "1") not in ("0", "false", "False")

SERIOUS_WORDS = ("认真", "说清楚", "到底", "别绕", "回答我", "你听我说")

BRANCH = []          # 2026-12-11 用户判定：这些旁枝太假，整池删除
DETAIL = ["也就那样"]          # “半天”单独成句太怪，已删
TAIL_OPEN = []          # 2026-12-11 用户判定：句末“行吧，就这样”是 AI 腔固定组合，整池删除
FEEL_TAIL = ["有点困", "有点烦", "心里空空的", "有点冷"]


def _clamp(x, a, b):
    return max(a, min(b, x))


def _get(eng, name, default=0.0):
    try:
        v = getattr(eng, name)
        return float(v) if not callable(v) else float(v())
    except Exception:
        return float(default)


def params(eng) -> dict:
    T = _clamp(_get(eng, "T", 40.0), 0.0, 100.0)
    K = _clamp(_get(eng, "K", 40.0), 0.0, 100.0)
    F = _clamp(float(_get(eng, "f", 0.0) or 0.0) / 18.0, 0.0, 1.0)
    R = _clamp(_get(eng, "r", 0.0), 0.0, 100.0)
    # 一句核心最多说成几段：清醒 2 段，疲惫 5 段；不再靠 L0 堆满
    L0 = _clamp(2.6 + 1.2 * (1 - T / 100) + 0.6 * K / 100 + 1.6 * F, 2, 5)
    return {
        "T": T, "K": K, "F": F, "R": R,
        "L0": L0,
        "qt": _clamp(0.12 + 0.30 * (1 - T / 100), 0.10, 0.45),
        "qr": _clamp(0.10 + 0.35 * F, 0.08, 0.40),
        "qc": _clamp(0.12 + 0.40 * T / 100, 0.10, 0.45),
        "qi": _clamp(0.08 + 0.22 * (1 - T / 100), 0.08, 0.28),
    }


def _follow_count(u: str, ctx: str) -> int:
    u = (u or "").strip()
    ctx = (ctx or "").strip()
    if not u or not ctx:
        return 0
    last = ctx.split("\n")[-1]
    grams = {u[i:i + 2] for i in range(len(u) - 1)}
    hit = sum(1 for g in grams if g in last)
    return 2 if hit >= 2 else 0


def mode(p: dict, u: str, ctx: str, mood: str = "") -> str:
    if p["T"] >= 85 or p["R"] >= 30 or mood in ("满", "说不出话"):
        return "tight"
    if (1 <= p["R"] <= 15 and 40 <= p["T"] <= 80) or \
       any(w in (u or "") for w in SERIOUS_WORDS) or \
       _follow_count(u or "", ctx) >= 2:
        return "serious"
    return "normal"


def _split(core: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?…])", core.strip())
    return [x.strip() for x in parts if x.strip()]


def _invert(s: str) -> str:
    s = s.rstrip("。")
    m = re.match(r"^(.{1,6}?)(挺|真|有点|很|太|可)(.{1,8})$", s)
    if m and "吗" not in s and "不" not in m.group(1):
        return m.group(2) + m.group(3) + m.group(1) + "。"
    m2 = re.match(r"^我(累|困|饿|冷|烦|慌)了$", s)
    if m2:
        return m2.group(1) + "了我。"
    return ""


def _word_rep(s: str) -> str:
    for ch in ("别", "不", "你", "我"):
        if s.startswith(ch) and not s.startswith(ch * 2):
            return ch * 3 + s[len(ch):]
    return s


def _chunks(s: str, n: int = 6) -> list[str]:
    s = s.strip().rstrip("。")
    return [s[i:i + n] for i in range(0, len(s), n)] or [s]


def _paraphrase(core: str) -> str:
    """换说法；不硬塞"我是说"（只有句里有"话/事/意思"才用改口）。"""
    c = core.rstrip("。")
    # 只换“句首、整词”的位置；不在句子中间做替换（会把“你是不是”改成“你是也不算”）
    for a, b in (("我不想", "我不是很想"), ("有点", "多少有点"),
                 ("我知道", "我明白"), ("我没", "我没有")):
        if c.startswith(a):
            return b + c[len(a):] + "。"
    return ""          # 不再用“我是说”复述一遍：用户划掉过，那是 AI 腔的复述


def _tail_used(eng) -> bool:
    return bool(getattr(eng, "ramble_tail_used", False))


def _mark_tail(eng):
    try:
        eng.ramble_tail_used = True
    except Exception:
        pass


def _dedupe(out: list[str]) -> list[str]:
    """整句去重：完全相同或八成相同（只改了个虚词）都丢掉。"""
    import difflib
    keep = []
    for s in out:
        k = re.sub(r"[\s，。！？…、]", "", s)
        if not k:
            continue
        if any(difflib.SequenceMatcher(None, k, re.sub(r"[\s，。！？…、]", "", t)).ratio() >= 0.80
               for t in keep):
            continue
        keep.append(s)
    return keep


def _assemble(core: str, p: dict, m: str, rnd: random.Random, eng=None) -> list[str]:
    if m == "tight":
        out = []
        for c in _chunks(core, 6):
            s = _word_rep(c)
            out.append(s if s.endswith(("。", "！", "？", "…")) else s + "。")
        return out[:6]

    out = _split(core)
    if m == "serious":
        return out[:3]

    # 短答复：状态偏平或本来就很短时，不加东西（人不是每句都啰嗦）
    if rnd.random() < _clamp(0.22 - 0.15 * p["F"], 0.05, 0.22):
        return out

    L = max(2, int(round(p["L0"])))
    _br = list(BRANCH)
    _dt = list(DETAIL)
    rnd.shuffle(_br)
    rnd.shuffle(_dt)

    # 每轮只挑一类加一处：改口 / 跑题 / 细节 / 收尾
    kinds = ["rep", "detail"]
    w = [p["qr"] * 3.2, 0.10]
    k = rnd.choices(kinds, weights=w)[0]

    if k == "rep" and len(out) == 1 and len(core) <= 32:
        s = _paraphrase(core)
        if s:
            out.append(s)
    elif k == "branch" and len(out) < L:
        out.append(_br.pop() + "。")
    elif k == "detail" and len(out) < L:
        out[-1] = out[-1].rstrip("。") + "，" + _dt.pop() + "。"

    # 轻倒装：只动她自己说的话，且最多一处，池子句不动
    _prefab = set(x + "。" for x in (BRANCH + DETAIL + TAIL_OPEN + FEEL_TAIL))
    if rnd.random() < 0.6:
        for i2, s2 in enumerate(out):
            if s2 in _prefab or "（" in s2:
                continue
            inv = _invert(s2)
            if inv:
                out[i2] = inv
                break


    return _dedupe(out)[:6]


import re as _re_g

_GREET = _re_g.compile(r"^(你好|您好|嗨|hi|hello|在吗|早|晚安|嗯+|哦+|好|行)[。！？!?\s]*$", _re_g.I)


def expand(core: str, ctx: str = "", eng=None, u: str = "") -> str:
    if not ENABLED or not str(core or "").strip():
        return core
    core = str(core).strip()
    # 2026-12-12：寒暄和极短句不加料——"嗯，你好，说不上来" 就是加料加出来的
    if len(core) <= 8 or _GREET.match(core):
        return core
    # 问句不加料："…呢，也就那样" 这种接不住
    if core.endswith(("？","?","呢","吗","吧")) or "？" in core:
        return core
    p = params(eng) if eng is not None else params(None)
    m = mode(p, u, ctx, mood=str(getattr(eng, "mood_cell", "") or ""))
    seed = "%s|%s|%d|%d|%d" % (
        hashlib.md5(core.encode("utf-8")).hexdigest()[:8], int(_get(eng, "t", 0.0) / 12),
        int(p["T"] / 7), int(p["K"] / 9), int(p["F"] * 3))
    rnd = random.Random(seed)
    out = _assemble(core, p, m, rnd, eng)
    text = "".join(out)
    if text.count("？") > 1:
        first = text.find("？")
        text = text[:first + 1] + text[first + 1:].replace("？", "。")
    text = text.replace("。。", "。").replace("，，", "，").replace("，。", "。")
    text = re.sub(r"(总之|综上|希望对你有帮助|以上就是|祝你).*?$", "", text).strip()
    if len(text) > 260:
        text = text[:258] + "……"
    return text
