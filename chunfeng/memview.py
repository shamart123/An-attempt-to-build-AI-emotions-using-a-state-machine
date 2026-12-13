# -*- coding: utf-8 -*-
"""记忆的五档压缩 / 补齐 / 复述加固 / 纠正（虚拟钟）。

只做"取用层"：不改记忆库里存的原话（`what`），只决定"这一轮她拿得出什么版本"。

0–7h   原句
7–12h  一句（≤30 字，算模糊）
12–18h 短语（≤10 字，算模糊）
18h 以后 碎片→补齐一次（模型按碎片补成一句完整但平淡的话，标"编的"），之后继续掉；
       她自己复述一次，固化 +0.05；固化到 0.7 以后，只有原话能纠正。
"""
from __future__ import annotations

import random

SHIFT = (1.0, 8.0, 24.0, 48.0)
CHARS = {0: 999, 1: 30, 2: 10, 3: 4}
FORGE_H = 18.0
SOLID_STEP = 0.05
SOLID_CAP = 0.95
SOLID_IRREVERSIBLE = 0.70

SYS = ("把这段记忆压成一句极短的话，只保留主干（谁、做了什么）。"
       "不超过 %d 个字，不解释、不加引号、不写旁白。")

SYS_FORGE = ("这是你记得的碎片。有人问细节，你不肯承认忘了。"
             "只能改一个细节：时间，或身上带的/手里的东西。"
             "地点、人名、整件事的走向，一个字都不许换、不许新增。"
             "不超过 25 字，语气笃定，像在说他记错了一件小事。")


def level_of(age_h: float) -> int:
    """0 <1h；1 <8h；2 <18h（还能凑合说）；3 18-48h（开始长补丁）；4 >48h。"""
    a = max(0.0, float(age_h or 0.0))
    if a < 1.0:
        return 0
    if a < 8.0:
        return 1
    if a < 18.0:
        return 2
    if a < 48.0:
        return 3
    return 4


def fidelity(age_h: float) -> float:
    """连续留存：e^(-age/12)，1 是刚发生，0 是淡没。断点只当标签。"""
    import math
    return max(0.0, math.exp(-max(0.0, float(age_h or 0.0)) / 12.0))


def target_chars(level: int) -> int:
    return CHARS.get(int(level), 25)


def _cut(text: str, n: int) -> str:
    t = "".join(str(text or "").split())
    return t if len(t) <= n else t[:n]


def _summ(text: str, n: int, model) -> str:
    """让模型压一句；模型不可用就按字数硬切（宁可粗糙，也不卡住对话）。"""
    if model is None or not text:
        return _cut(text, n)
    try:
        raw = model(SYS % n, [{"role": "user", "content": str(text)[:200]}], 0.2)
    except TypeError:
        raw = model(SYS % n, [{"role": "user", "content": str(text)[:200]}])
    except Exception:
        return _cut(text, n)
    line = (str(raw or "").strip().splitlines() or [""])[0].strip().strip("“”\"'。")
    return _cut(line, n) if line else _cut(text, n)


def _forge(frag: str, model) -> str:
    if model is None or not frag:
        return ""
    try:
        raw = model(SYS_FORGE, [{"role": "user", "content": frag}], 0.5)
    except TypeError:
        raw = model(SYS_FORGE, [{"role": "user", "content": frag}])
    except Exception:
        return ""
    line = (str(raw or "").strip().splitlines() or [""])[0].strip().strip("“”\"'。")
    return _cut(line, 25)


_WRONG = [
    ("七点", "八点半"), ("周六", "周日"), ("早上", "中午"),
    ("姜茶", "热牛奶"), ("江边", "河边"), ("开车", "骑电瓶车"),
    ("日出", "日落"), ("楼下", "小区门口"),
]


def _perturb(text: str) -> str:
    """把细节改错一点：真人错在具体项，不错在整件事。"""
    out = str(text or "")
    for a, b in _WRONG:
        if a in out:
            out = out.replace(a, b, 1)
    return out


def _assertive(e: dict) -> str:
    """错着说的口气：不承认记不清，还带一点偏向自己。"""
    bits = []
    if float(e.get("solid") or 0.0) >= SOLID_CAP * 0.5:
        bits.append("我记得清清楚楚")
    else:
        bits.append("我记性好着呢")
    if str(e.get("who") or "") == "他" or any(k in str(e.get("what")) for k in ("答应", "说好")):
        bits.append("那次是你先应的，别反过来赖我")
    return "，".join(bits)


def view(e: dict, now_v: float, model=None, willing: bool = True) -> tuple[str, str]:
    """返回 (这一轮她拿得出的版本, 给台词的提示标签)。结果缓存在条目里。"""
    t0 = e.get("t0_v")
    if t0 is None:                       # 老条目没存虚拟钟起点：以当前虚拟钟为起点，绝不混物理钟
        t0 = float(now_v)
        e["t0_v"] = t0
    t0 = float(t0)
    age = max(0.0, float(now_v) - t0)          # 单位：小时（engine.t 就是小时）
    lv = level_of(age)                        # 只用于显示档位名，不再决定跳变
    raw = str(e.get("what") or "")
    fid = fidelity(age)                       # 连续：1.0 记满 → 0 淡没
    if age < 1.0:
        return raw, ""
    # 连续预算：28 字 × 留存，最少 4 字。不再按 1/8/18/48 跳档
    n = max(4, int(round(28 * fid)))
    lvmap = e.setdefault("lv", {})
    key = "f%d" % (n // 2)                    # 每 2 字一档缓存，避免每轮重压
    txt = lvmap.get(key)
    if not txt:
        base = raw
        for k in sorted(lvmap, reverse=True):
            if k.startswith("f") and int(k[1:]) > n // 2:
                base = lvmap[k]; break
        txt = _summ(base, n, model)
        lvmap[key] = txt
        e["lv_at"] = float(now_v)
    if not willing:
        e["outlet"] = "unwilling"
        return "", "〔这轮你先别接这件事：不说记不记得，用别的岔开〕"
    tag = "〔记不太清了，别说得太肯定〕" if fid < 0.55 else ""
    _fg = e.get("forged") or e.get("version")
    forged = "" if isinstance(_fg, bool) else str(_fg or "")
    solid = float(e.get("solid") or 0.0)

    # 连续三出口：清晰 / 直说忘 / 含糊 / 补（2026-12-11 五条修复）
    #   u=1-fid。没有断点：fid=1 永远清晰，fid→0 才滑向补。
    u = max(0.0, min(1.0, 1.0 - fid))
    pA = 0.30 * u * u                     # 直说记不清
    pB = 0.20 * u * u                     # 含糊带过
    pC = 0.38 * u * u                     # 补一个版本（2026-12-12 误差从 3/10 压到 ≤2/10）
    rnd = random.Random("%s|%.2f" % (e.get("id", ""), float(now_v)))   # 每轮不同：以前按 12 小时取整，同一窗口内永远走同一个出口
    x = rnd.random()
    if x > pA + pB + pC:
        e["outlet"] = "clean"
        return txt, tag
    if x < pA:
        e["outlet"] = "admit"
        return "", "〔你确实想不起来了：直说记不清，别硬编，也别装记得〕"
    if x < pA + pB:
        e["outlet"] = "vague"
        frag = lvmap.get("f14") or lvmap.get("f9") or _cut(raw, 6)
        return frag, "〔只记得个大概：用「好像」「可能」说，别给准数〕"

    e["outlet"] = "forge"
    if not forged:
        frag = lvmap.get("f1") or _cut(raw, 4)
        forged = _forge(frag, model) or _cut(raw, 12)
        _raw_c = "".join(raw.split())
        _fg_c = "".join(str(forged).split())
        _same = bool(_raw_c) and sum(1 for ch in _fg_c if ch in _raw_c) >= max(3, int(len(_fg_c) * 0.6))
        if _same or len(_fg_c) < 6:
            forged = _perturb(_cut(raw, 20) or _cut(frag, 12))
        if "记不清" in str(forged) or "想不起" in str(forged):
            forged = _perturb(_cut(raw, 20))
        if forged:
            forged = str(forged).rstrip("。，") + "，" + _assertive(e)
        e["forged"] = forged
        e["forged_at"] = float(now_v)
        e["solid"] = float(e.get("solid") or 0.0)
    if solid >= SOLID_IRREVERSIBLE:      # 只有反复讲顺了才笃定；第一次补出来的版本要带不确定
        tag = "〔你已经把这个说法讲顺了很多遍，自己都信了：" + str(forged) + "〕"
    else:
        tag = ("〔你记得的版本是这个，但自己也拿不准，说的时候带「好像」「是不是」："
               + str(forged) + "〕")
    return forged, tag


def reinforce(e: dict, reply: str) -> bool:
    """她在台词里把"补出来的版本"又说了一遍：固化 +0.05。"""
    forged = str(e.get("forged") or "")
    said = "".join(str(reply or "").split())
    if not forged or not said:
        return False
    key = "".join(forged.split())
    if len(key) < 4:
        return False
    hit = sum(1 for ch in key if ch in said)
    if hit < max(3, int(len(key) * 0.6)):
        return False
    e["solid"] = min(SOLID_CAP, float(e.get("solid") or 0.0) + SOLID_STEP)
    e["solid_at"] = e.get("solid_at") or 0.0
    return True


def correct(e: dict, user_text: str) -> bool:
    """他说出了原话：恢复原句、清掉编造与固化。固化 ≥0.7 时只认原话（这里就是原话匹配）。"""
    raw = "".join(str(e.get("what") or "").split())
    said = "".join(str(user_text or "").split())
    if not raw or not said or len(raw) < 4:
        return False
    if len(raw) >= 4 and any(raw[i:i + 4] in said for i in range(len(raw) - 3)):
        pass                                    # 原话里有连续四个字被他说出来，算纠正
    else:
        hit = sum(1 for ch in raw if ch in said)
        if hit < max(4, int(len(raw) * 0.8)):
            return False
    e.pop("forged", None)
    e.pop("forged_at", None)
    e["solid"] = 0.0
    e.pop("t0_v", None)          # 下次取用以“此刻”为起点：纠正后她说的是原话，不再按旧年龄压缩
    e["corrected"] = True
    return True
