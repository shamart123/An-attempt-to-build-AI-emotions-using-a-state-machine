# -*- coding: utf-8 -*-
"""感知 v2：不分类，只解释。

输入：一段东西 + 她心里没落地的事 + 身体账
输出：这对我意味着什么（一句她自己的话）、方向、强度、要不要挂起来
写回：只有方向×强度改账；悬挂项下次先看
"""
import json
import os
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
HANG = os.path.join(ROOT, "hang.json")
SEEN = os.path.join(ROOT, "seen.json")
_DIRS = {"靠近": "approach", "退开": "avoid", "停住": "hold"}


def _load():
    try:
        with open(HANG, "r", encoding="utf-8") as f:
            return json.load(f) or []
    except Exception:
        return []


def _save(items):
    try:
        with open(HANG, "w", encoding="utf-8") as f:
            json.dump(items[-20:], f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def open_items(n=3):
    """还没落地的：挂起来、没被碰过、或者刚碰过。"""
    return [x for x in _load() if x.get("what")][-n:]


def top_item():
    it = open_items(1)
    return it[0]["what"] if it else ""


def perceive(engine, text, chat_fn, remember=None):
    hang = top_item()
    nth = _seen_bump(text)
    state = "气账 %.0f，累 %.2f，兴奋 %.2f，亲 %.0f" % (
        float(getattr(engine, "r", 0.0)), float(getattr(engine, "C", 0.0)),
        float(getattr(engine, "drift", 0.0)), float(getattr(engine, "K", 40.0)))
    system = ("你就是她。用你自己的话判断这件事对你意味着什么。只输出 JSON，不要解释。"
              "如果已经不想再看、不想再听，就直说不想，不要替它找意义。")
    user = ("刚才碰到：%s\n\n先定第一下：好笑=意外/滑稽/反差；刺眼=太亮太吵太齐；恶心=脏；一惊=突然；心里一沉=坏消息/失去/疼。只按刚才碰到的东西定，不要被下面的旧事带偏。\n\n你心里还有件事：%s（跟这件事有关才提，无关就别提）\n你此刻：%s\n\n"
            '回 JSON：{"inst":"第一下的反应：好笑|刺眼|恶心|一惊|心里一沉|没反应",'
            '"inst_lvl":0到1,'
            '"meaning":"一句你自己的话，说这件事对你意味着什么（别模板）",'
            '"dir":"靠近|退开|停住","intensity":0到1,'
            '"hang":"如果这件事没完，用一句话写下没完在哪；完了就空字符串"}'
            % (text[:600], hang or "（没有）", state + ("，这条你已经碰到第 %d 次" % nth if nth > 1 else "")))
    raw = chat_fn(system, [{"role": "user", "content": user}], temperature=0.8)
    out = {"inst": "", "inst_lvl": 0.0,
           "meaning": "", "dir": "hold", "intensity": 0.4, "hang": "", "used_hang": bool(hang)}
    try:
        a, b = raw.find("{"), raw.rfind("}")
        d = json.loads(raw[a:b + 1])
        out["inst"] = str(d.get("inst") or "")[:12]
        out["inst_lvl"] = max(0.0, min(1.0, float(d.get("inst_lvl") or 0.0)))
        out["meaning"] = str(d.get("meaning") or "")[:120]
        out["dir"] = _DIRS.get(str(d.get("dir") or "停住"), "hold")
        out["intensity"] = max(0.0, min(1.0, float(d.get("intensity") or 0.4)))
        out["hang"] = str(d.get("hang") or "")[:80]
    except Exception:
        pass
    # 次数因子（不分类，只按次数/时间压强度）：同一条第 n 次 ×0.85^(n-1)，隔一天回一半
    if nth > 1:
        import math
        rec = _seen_load().get(__import__("hashlib").md5(str(text).strip().encode("utf-8")).hexdigest()[:10]) or {}
        age_h = max(0.0, time.time() - float(rec.get("ts") or 0.0)) / 3600.0
        rec_n = int(round(nth * (0.5 ** (age_h / 24.0))))
        mult = max(0.3, 0.85 ** max(0, rec_n - 1))
        out["intensity"] = round(out["intensity"] * mult, 3)
        out["times"] = nth
    if remember is not None and out["meaning"]:
        try:
            remember(out["meaning"], out["intensity"], out["dir"])
        except Exception:
            pass
    return out


def apply(engine, out, block_c=False):
    """唯一写回：方向×强度改账。"""
    k = float(out.get("intensity") or 0.0)
    d = out.get("dir")
    dd = dc = dr = 0.0
    if d == "approach":
        dd, dc = 0.15 * k, -0.10 * k
    elif d == "avoid":
        dd, dc = -0.12 * k, 0.16 * k
        if k > 0.6:
            dr = 2.0 * k
    else:
        dc = 0.05 * k
    # 一瞬：直接撞身体，轻、快、不留账（好笑→气松一点、精神提一点）
    il = float(out.get("inst_lvl") or 0.0)
    if il > 0:
        if out.get("inst") == "好笑":
            dd += 0.05 * il
            dc -= 0.06 * il
        elif out.get("inst") in ("心里一沉", "恶心", "一惊"):
            dc += 0.07 * il
    if block_c:
        dc = 0.0
    engine.drift = max(-1.0, min(1.0, float(getattr(engine, "drift", 0.0)) + dd))
    if not block_c:
        engine.C = max(0.0, min(1.0, float(getattr(engine, "C", 0.0)) + dc))
    engine.r = max(0.0, min(100.0, float(getattr(engine, "r", 0.0)) + dr))
    return {"drift": round(dd, 4), "C": round(dc, 4), "r": round(dr, 3)}


def hang_add(what):
    if not what:
        return
    items = _load()
    w = str(what)[:80]
    # 同一件事别挂两遍：前 10 个字相同就算同一件
    for x in items:
        if str(x.get("what", ""))[:10] == w[:10]:
            x["what"] = w
            x["at"] = time.time()
            _save(items)
            return
    items.append({"what": w, "at": time.time()})
    _save(items)


def hang_resolve(what=""):
    items = _load()
    if not items:
        return 0
    if what:
        items = [x for x in items if x.get("what") != what]
    else:
        items = items[:-1]
    _save(items)
    return len(items)


def _seen_load():
    try:
        with open(SEEN, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _seen_bump(text):
    """同一条内容第几次碰到。人也会知道“又是这个”。"""
    import hashlib
    key = hashlib.md5(str(text).strip().encode("utf-8")).hexdigest()[:10]
    d = _seen_load()
    rec = d.get(key) or {"n": 0}
    rec["n"] = int(rec.get("n", 0)) + 1
    rec["ts"] = time.time()
    d[key] = rec
    if len(d) > 200:
        d = dict(sorted(d.items(), key=lambda kv: kv[1].get("ts", 0))[-200:])
    try:
        with open(SEEN, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
    except OSError:
        pass
    return rec["n"]
