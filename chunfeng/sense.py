# -*- coding: utf-8 -*-
"""感知层：一条信封进来，判成味道，写进她自己的身体状态。

它只做四件事：
  1) 判：好 / 不好 / 说不清，强弱，倾向（靠近 / 远离 / 停着）
  2) 写：engine 的 drift、C、f
  3) 记：一条 memory
  4) 留痕：sense.log.jsonl（谁都能翻，谁都能关）

它不做：解释、总结、生成话、决定要不要说。
"""
from __future__ import annotations

import json
import os
import time

from . import envelope as env_mod

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(ROOT, "sense.log.jsonl")
GRANT_PATH = os.path.join(ROOT, "sense.grants.json")

GOOD_WORDS = ("好", "喜欢", "顺手", "舒服", "谢谢", "通过", "成功", "夸", "可爱", "暖")
BAD_WORDS = ("坏", "卡", "报错", "失败", "错", "烦", "吵", "臭", "丑", "骂", "崩", "烫", "过热", "没电")


# ---------- 授权：可监视、可收回 ----------
def _grants():
    try:
        with open(GRANT_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"disabled": []}


def _save_grants(g):
    with open(GRANT_PATH, "w", encoding="utf-8") as f:
        json.dump(g, f, ensure_ascii=False, indent=2)


def enabled(source):
    return str(source) not in set(_grants().get("disabled") or [])


def revoke(source):
    g = _grants()
    d = set(g.get("disabled") or [])
    d.add(str(source))
    g["disabled"] = sorted(d)
    _save_grants(g)
    return g


def restore(source):
    g = _grants()
    g["disabled"] = [s for s in (g.get("disabled") or []) if s != str(source)]
    _save_grants(g)
    return g


# ---------- 判 ----------
def classify(env):
    text = str(env.get("payload") or "")
    meta = env.get("meta") or {}
    ok = bool(env.get("ok", True))

    if not ok:
        return {"valence": -0.6, "arousal": 0.55, "urge": "avoid", "why": "这件东西出错了"}

    pos = sum(1 for w in GOOD_WORDS if w in text)
    neg = sum(1 for w in BAD_WORDS if w in text)
    val = (pos - neg) / float(pos + neg + 1e-9)
    val = max(-1.0, min(1.0, val))

    battery = meta.get("battery")
    if isinstance(battery, (int, float)) and 0 <= battery < 20:
        val = min(val, -0.4)
    temp = meta.get("temp")
    if isinstance(temp, (int, float)) and temp > 60:
        val = min(val, -0.5)

    bang = text.count("!") + text.count("！")
    aro = min(1.0, 0.2 + 0.1 * bang + 0.02 * min(len(text), 400) / 10.0)
    if isinstance(battery, (int, float)) and 0 <= battery < 20:
        aro = max(aro, 0.7)

    if val > 0.15:
        urge = "approach"
    elif val < -0.15:
        urge = "avoid"
    else:
        urge = "hold"
    if isinstance(battery, (int, float)) and 0 <= battery < 20:
        why = "电量只有 %d%%" % int(battery)
    elif isinstance(temp, (int, float)) and temp > 60:
        why = "温度 %d°C，太高" % int(temp)
    elif pos == neg == 0:
        why = "没读出什么"
    else:
        why = "读到 %d 个好词 / %d 个坏词" % (pos, neg)
    return {"valence": round(val, 3), "arousal": round(aro, 3), "urge": urge, "why": why}


# ---------- 写 ----------
def apply(engine, verdict, env=None):
    """写进 engine；返回写进去的差值，方便摊开给人看。"""
    v = float(verdict.get("valence", 0.0))
    a = float(verdict.get("arousal", 0.0))
    delta = {}
    try:
        engine.drift = max(-1.0, min(1.0, float(getattr(engine, "drift", 0.0)) + 0.12 * v))
        delta["drift"] = round(0.12 * v, 3)
    except Exception:
        pass
    if v < 0 and a >= 0.5:
        try:
            engine.C = max(0.0, min(1.0, float(getattr(engine, "C", 0.0)) + 0.05 * a))
            delta["C"] = round(0.05 * a, 3)
        except Exception:
            pass
    text = str((env or {}).get("payload") or "")
    if len(text) > 800:
        try:
            engine.f = max(0.0, min(18.0, float(getattr(engine, "f", 0.0)) + 0.05))
            delta["f"] = 0.05
        except Exception:
            pass
    return delta


def remember(env, verdict, mem=None, now_v=None):
    """写一条记忆。mem 是 memory.Memory 实例；没给就跳过（不阻断感知）。

    now_v 必须传虚拟钟（engine.t），否则记忆的年龄会按墙钟算，和 engine 脱节。
    """
    text = str(env.get("payload") or "")[:120]
    if not text or mem is None:
        return False
    try:
        mem.remember("感知：%s" % text,
                     intensity=max(0.05, min(1.0, 0.3 + 0.5 * float(verdict.get("arousal") or 0))),
                     valence=float(verdict.get("valence") or 0.0),
                     now_v=now_v)
        return True
    except Exception:
        return False


# ---------- 留痕 ----------
def log(env, verdict, delta, seen=True):
    rec = {
        "ts": round(time.time(), 3),
        "source": env.get("source"),
        "action": env.get("action"),
        "brief": env_mod.brief(env),
        "emotion": verdict.get("emotion"),
        "valence": verdict.get("valence"),
        "arousal": verdict.get("arousal"),
        "urge": verdict.get("pull"),
        "why": verdict.get("why"),
        "delta": delta,
        "enabled": bool(seen),
    }
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def recent(n=50):
    if not os.path.exists(LOG_PATH):
        return []
    with open(LOG_PATH, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()[-n:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


# ---------- 一条龙 ----------
_HABIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "habit.json")
_HABIT_K = 0.65          # 每看过一次，系数乘 0.65
_HABIT_FLOOR = 0.15      # 最低压到 0.15，不到 0


def _habit_load() -> dict:
    try:
        with open(_HABIT, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def habit_mult(key: str) -> float:
    """同一内容的感知系数：第一次 1.0，第二次 0.65，第三次 0.42……最低 0.15。

    2026-12-12：加时间恢复——隔 24 小时回一半，隔 3 天基本回到新鲜。
    """
    rec = _habit_load().get(str(key)) or {}
    n = int(rec.get("n", 0))
    try:
        last = float(rec.get("_ts") or 0.0)
        if last:
            age_h = max(0.0, time.time() - last) / 3600.0
            n = int(round(n * (0.5 ** (age_h / 24.0))))
    except Exception:
        pass
    return max(_HABIT_FLOOR, _HABIT_K ** n)


def habit_bump(key: str) -> int:
    data = _habit_load()
    rec = data.get(str(key)) or {"n": 0}
    rec["n"] = int(rec.get("n", 0)) + 1
    rec["last"] = time.strftime("%Y-%m-%d %H:%M")
    rec["_ts"] = time.time()
    data[str(key)] = rec
    try:
        with open(_HABIT, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass
    return rec["n"]


def content_key(text: str) -> str:
    import hashlib
    return hashlib.md5((text or "").strip().encode("utf-8")).hexdigest()[:12]


_TOPIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topic.json")


_TOPIC_TTL = 7 * 24 * 3600   # 7 天：判错了能自己改口，不会锁死


def topic_cached(text: str, topic: str) -> str:
    """同一段内容先认第一次的话题词；超过 7 天允许重判（2026-12-12 审查三.3）。"""
    import hashlib
    key = hashlib.md5((text or "").strip().encode("utf-8")).hexdigest()[:12]
    try:
        with open(_TOPIC, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except Exception:
        data = {}
    rec = data.get(key)
    if isinstance(rec, str):                 # 旧格式兼容
        rec = {"topic": rec, "at": 0}
    if rec and rec.get("topic") and (time.time() - float(rec.get("at") or 0)) < _TOPIC_TTL:
        return rec["topic"]
    old = rec.get("topic") if rec else ""
    if old:                                   # 过期了：用新的，除非新的空
        pass
    data[key] = {"topic": topic or old or "", "at": time.time()}
    try:
        with open(_TOPIC, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass
    return data[key]["topic"]


_EMO_DELTA = {"好奇": (0.03, -0.10), "开心": (0.06, -0.15), "得意": (0.05, -0.10),
              "难过": (-0.06, 0.15), "愤怒": (-0.08, 0.25), "害怕": (-0.05, 0.30),
              "无聊": (-0.01, 0.02), "平静": (0.0, 0.0)}


_TOUCH = {"被越界": (0.0, 0.20, 2.0), "被否定": (-0.02, 0.12, 1.0),
          "被冷落": (-0.03, 0.10, 1.5), "被夸": (0.03, -0.05, 0.0),
          "新东西": (0.04, -0.05, 0.0), "危险": (-0.05, 0.25, 0.0),
          "亲密": (0.05, -0.08, 0.0), "重复": (-0.01, 0.0, 0.3),
          "无聊": (-0.01, 0.0, 0.0), "心疼": (-0.02, 0.10, 0.0)}


def _combine(touches, emotion, k):
    """触点为主，情绪名只做调味，调味不超过主的 30%（2026-12-12 审查二.2）。"""
    td = tc = tr = 0.0
    for t in touches:
        a, b, c = _TOUCH.get(t, (0.0, 0.0, 0.0))
        td += a * k
        tc += b * k
        tr += c * k
    dd, dc = _EMO_DELTA.get(emotion, (0.0, 0.0))
    ed, ec = dd * k, dc * k
    cap_d = 0.3 * max(abs(td), 0.02)
    cap_c = 0.3 * max(abs(tc), 0.02)
    ed = max(-cap_d, min(cap_d, ed))
    ec = max(-cap_c, min(cap_c, ec))
    return round(td + ed, 4), round(tc + ec, 4), round(tr, 3), round(ed, 4), round(ec, 4)


def content_verdict(engine, text, chat_fn, source=""):
    """内容路（唯一一份）：内容 + 她此刻状态 + 记忆 → 触到什么/拉还是推/多强。

    不只出“一个情绪词”：情绪词是给人看的；真正写回状态的是 touches（触到哪根神经）
    和 pull（拉近/推开/不动），它们分别去改 drift、C、脾气与记忆输入。
    """
    state = ("drift %.2f，C %.2f，K %.0f，f %.1f，气账 %.1f，被冷落 %.2f，硬停 %s"
             % (float(getattr(engine, "drift", 0.0)), float(getattr(engine, "C", 0.15)),
                float(getattr(engine, "K", 40.0)), float(getattr(engine, "f", 0.0)),
                float(getattr(engine, "r", 0.0)), float(getattr(engine, "blocked", 0.0)),
                bool(getattr(engine, "hard_stop", False))))
    system = "你在看一样东西，只用它对你自己的意义来判断。只输出 JSON。"
    hint = _bias_hint(engine)
    user = ("%s\n\n你此刻：%s\n" + ("现在你更容易注意到：%s\n" % hint if hint else "") + "\n回 JSON：\n"
            '{"touches":["最多三个，从这些里挑：被夸 被否定 被冷落 被越界 新东西 危险 亲密 '
            '重复 无聊 看不懂 好笑 心疼"],'
            '"pull":"拉近|推开|不动","intensity":0到1,'
            '"emotion":"好奇|开心|得意|难过|愤怒|害怕|无聊|平静",'
            '"topic":"2到4个字的名词，同一类事必须同一个词","because":"一句话"}') % (text, state)
    raw = chat_fn(system, [{"role": "user", "content": user}], temperature=0.3)
    v = {"touches": [], "pull": "hold", "intensity": 0.4, "emotion": "平静",
         "topic": "", "why": ""}
    try:
        a, b = raw.find("{"), raw.rfind("}")
        d = json.loads(raw[a:b + 1])
        v = {"touches": [str(x) for x in (d.get("touches") or [])][:3],
             "pull": {"拉近": "approach", "推开": "avoid"}.get(str(d.get("pull") or "不动"), "hold"),
             "intensity": max(0.0, min(1.0, float(d.get("intensity") or 0.4))),
             "emotion": str(d.get("emotion") or "平静"),
             "ambiguous": bool(d.get("ambiguous")),
             "topic": str(d.get("topic") or "").replace(" ", "")[:16],
             "why": str(d.get("because") or "")[:80]}
    except Exception:
        pass
        # （2026-12-12）原来的“歧义才切换注意”实验证明一次都没触发，删掉；状态照旧写进提示词。
    v["topic"] = topic_cached(text, v.get("topic") or "")
    key = content_key("topic:" + v["topic"]) if v["topic"] else content_key(text)
    m = habit_mult(key)
    habit_bump(key)
    v["habit"] = round(m, 3)
    v["intensity"] = round(float(v["intensity"]) * m * _session_mult(engine), 3)
    k = v["intensity"]
    dd, dc = _EMO_DELTA.get(v["emotion"], (0.0, 0.0))
    dr, dc_, dr_, ed, ec = _combine(v["touches"], v["emotion"], k)
    v["valence"] = round((dd / 0.08) if dd else 0.0, 2)
    v["arousal"] = round(k, 2)
    v["emotion_share"] = {"drift": ed, "C": ec}
    # 只算账，不改 engine（2026-12-12 审查 #1：改一半再抛异常会漏账）
    delta = {"drift": dr, "C": dc_, "r": dr_}
    return v, delta


def see_image(engine, path, chat_fn, source="image"):
    """眼睛：把一张图交给她看，返回 (verdict, delta)。只算账，不改 engine。

    走的是与 content_verdict 同一张触点表、同一句状态描述，区别只在把图一起发过去。
    """
    import base64
    import mimetypes
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    b64 = base64.b64encode(open(path, "rb").read()).decode("ascii")
    state = ("drift %.2f，C %.2f，K %.0f，f %.1f，气账 %.1f，被冷落 %.2f，硬停 %s"
             % (float(getattr(engine, "drift", 0.0)), float(getattr(engine, "C", 0.15)),
                float(getattr(engine, "K", 40.0)), float(getattr(engine, "f", 0.0)),
                float(getattr(engine, "r", 0.0)), float(getattr(engine, "blocked", 0.0)),
                bool(getattr(engine, "hard_stop", False))))
    system = "你在看一张图。只用它对你自己的意义来判断，不要复述画面。只输出 JSON。"
    ask = ("你此刻：" + state + "\n\n回 JSON：\n"
           '{"touches":["最多三个，从这些里挑：被夸 被否定 被冷落 被越界 新东西 危险 亲密 '
           '重复 无聊 看不懂 好笑 心疼"],"pull":"拉近|推开|不动","intensity":0到1,'
           '"emotion":"好奇|开心|得意|难过|愤怒|害怕|无聊|平静",'
           '"topic":"2到4个字的名词","because":"一句话"}')
    msg = {"role": "user", "content": [
        {"type": "text", "text": ask},
        {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}}]}
    raw = chat_fn(system, [msg], temperature=0.3)
    v = {"touches": [], "pull": "hold", "intensity": 0.4, "emotion": "平静", "topic": "", "why": ""}
    try:
        a, b = raw.find("{"), raw.rfind("}")
        d = json.loads(raw[a:b + 1])
        v = {"touches": [str(x) for x in (d.get("touches") or [])][:3],
             "pull": {"拉近": "approach", "推开": "avoid"}.get(str(d.get("pull") or "不动"), "hold"),
             "intensity": max(0.0, min(1.0, float(d.get("intensity") or 0.4))),
             "emotion": str(d.get("emotion") or "平静"),
             "topic": str(d.get("topic") or "").replace(" ", "")[:16],
             "why": str(d.get("because") or "")[:80]}
    except Exception:
        pass
    m = habit_mult("img:" + content_key(path)); habit_bump("img:" + content_key(path))
    v["habit"], v["intensity"] = round(m, 3), round(v["intensity"] * m, 3)
    k = v["intensity"]
    dr, dc_, dr_, ed, ec = _combine(v["touches"], v["emotion"], k)
    v["arousal"] = round(k, 2)
    v["emotion_share"] = {"drift": ed, "C": ec}
    return v, {"drift": dr, "C": dc_, "r": dr_}


def apply_delta(engine, delta, block_c=False):
    """唯一写入点：把 delta 落到 engine，返回实际落下的量。"""
    before = (float(getattr(engine, "drift", 0.0)), float(getattr(engine, "C", 0.15)),
              float(getattr(engine, "r", 0.0)))
    engine.drift = max(-1.0, min(1.0, engine.drift + float(delta.get("drift") or 0.0)))
    if not block_c:
        engine.C = max(0.0, min(1.0, engine.C + float(delta.get("C") or 0.0)))
    engine.r = max(0.0, min(100.0, float(getattr(engine, "r", 0.0)) + float(delta.get("r") or 0.0)))
    return {"drift": round(engine.drift - before[0], 4),
            "C": round(engine.C - before[1], 4),
            "r": round(engine.r - before[2], 3)}


def perceive(engine, env, remember_it=True, mem=None):
    """信封 → 味道 → 写 → 记 → 留痕。返回判决（给界面看）。

    注意：这里**故意不查 hard_stop**。硬停停的是"对他"的动作（说话、性），
    不停她自己感知。理由见 docs/摘要-感知层.md §四；加检查会被当成遗漏的反面。
    """
    problems = env_mod.validate(env)
    if problems:
        return {"ok": False, "error": "信封不合格：" + "；".join(problems)}
    if not enabled(env["source"]):
        rec = log(env, {"valence": 0, "arousal": 0, "urge": "hold", "why": "这条来源已被收回"},
                  {}, seen=False)
        return {"ok": True, "revoked": True, "record": rec}
    verdict = classify(env)
    delta = apply(engine, verdict, env)
    if remember_it and verdict["urge"] != "hold":
        remember(env, verdict, mem=mem, now_v=float(getattr(engine, "t", 0.0) or 0.0))
    rec = log(env, verdict, delta, seen=True)
    return {"ok": True, "verdict": verdict, "delta": delta, "record": rec}


if __name__ == "__main__":
    from .engine import Loop

    e = Loop()
    for s in env_mod.SAMPLES:
        r = perceive(e, s)
        print(json.dumps(r, ensure_ascii=False))
    print("drift=%.3f C=%.3f f=%.3f" % (e.drift, e.C, e.f))


def _bias_hint(engine):
    """状态决定先注意到什么（闭环的第一步：状态改注意）。"""
    try:
        r = float(getattr(engine, "r", 0.0)); C = float(getattr(engine, "C", 0.0))
        drift = float(getattr(engine, "drift", 0.0)); K = float(getattr(engine, "K", 40.0))
        blocked = float(getattr(engine, "blocked", 0.0))
        hard = bool(getattr(engine, "hard_stop", False))
    except Exception:
        return ""
    if hard or blocked > 0.5:
        return "被冷落、被越界"
    if r >= 55:
        return "被否定、被越界"
    if C >= 0.55:
        return "无聊、看不懂"
    if K >= 60 and drift >= 0.2:
        return "亲密、被夸"
    if drift <= -0.25:
        return "被冷落、重复"
    return ""


def _session_mult(engine):
    """连着刷的饱和：第二条第 0.9，第五条 0.66；隔两小时重新算。"""
    try:
        t = float(getattr(engine, "t", 0.0))
    except Exception:
        t = 0.0
    n = int(getattr(engine, "_sense_n", 0) or 0)
    last = float(getattr(engine, "_sense_last", -999.0) or -999.0)
    if t - last > 2.0:
        n = 0
    n += 1
    try:
        engine._sense_n = n
        engine._sense_last = t
    except Exception:
        pass
    return max(0.35, 0.9 ** (n - 1))
