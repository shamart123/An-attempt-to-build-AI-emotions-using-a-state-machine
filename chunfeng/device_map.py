# -*- coding: utf-8 -*-
"""设备层：把"档位"翻译成一帧指令。这里不经过模型。

两条硬规则：
  1. 特殊词表命中 → 直接进"重 + 惩罚"，模型只能决定态度，决定不了给不给。
  2. 任何情况下不超过安全上限（强度、时长、最小间隔），并保留急停。
"""

# 四档 → (强度, 时长毫秒)。数值刻意压在安全线内。
LEVELS = {
    "不给": (0, 0),
    "轻": (6, 1200),
    "中": (13, 2000),
    "重": (20, 3000),
}

SAFE_MAX_LEVEL = 20        # 强度上限
SAFE_MAX_MS = 3000         # 单次时长上限
SAFE_MIN_GAP_MS = 700      # 两次之间最小间隔
WATCHDOG_MS = 3000         # 设备端 3 秒无心跳自停

# 命中即强制：不给商量
NEG = ("不", "别", "没", "无", "勿", "非", "不准", "不要", "不想")


def _negated(text, idx):
    """命中词前 3 字里有否定词 → 不算强制。"""
    return any(n in text[max(0, idx - 4):idx] for n in NEG)


FORCE_SEVERE = ("打我", "抽我", "扇我", "掐我", "咬我", "耳光", "惩罚", "绑起来", "捆起来", "绑我")
# 命中即强制"不给"（安全红线）
FORCE_DENY = ("勒住", "窒息", "掐脖子", "出血", "晕过去", "绑紧点")

ALL_FRAMES = {
    "stop": bytes([0x07, 0x00, 0x10, 0x00, 0x09, 0x00, 0x12, 0x00]),
    "heartbeat": bytes([0xEF, 0x01]),
}


def intercept(user_text):
    """返回 (强制档位 or None, 命中词)。先查红线，再查惩罚类。"""
    t = (user_text or "").replace(" ", "")
    for w in FORCE_DENY:
        if w in t:
            return "不给", w
    for w in FORCE_SEVERE:
        if w in t and not _negated(t, t.find(w)):
            return "重", w
    return None, ""


def frame_for(tier):
    """档位 → (level, duration_ms)，已夹进安全上限。"""
    level, ms = LEVELS.get(tier, (0, 0))
    level = max(0, min(level, SAFE_MAX_LEVEL))
    ms = max(0, min(ms, SAFE_MAX_MS))
    if level == 0 or ms == 0:
        return 0, 0
    return level, ms


def decide(situation_tier, user_text, last_ms=None, verdict_tier=None):
    """最终档位：模型判断 → 特殊词硬拦截 → 安全夹取。

    situation_tier: 状态机给的先验（"不给/轻/中/重"），模型可下调不可上调超过一档
    verdict_tier:   判断层给的档位（可能为 None，表示判断失败）
    返回 dict(level, ms, tier, forced, note)
    """
    note = ""
    forced, word = intercept(user_text)
    if forced:
        tier = forced
        note = "命中词表「%s」→ 强制%s" % (word, forced)
    else:
        tier = verdict_tier or situation_tier or "不给"
        # 模型不能比状态机高两档：最多上调一档
        order = ["不给", "轻", "中", "重"]
        if situation_tier in order and tier in order:
            if order.index(tier) > order.index(situation_tier) + 1:
                tier = order[order.index(situation_tier) + 1]
                note = "模型想上调过多，已压回「%s」" % tier

    level, ms = frame_for(tier)
    if level == 0:
        return {"level": 0, "ms": 0, "tier": "不给", "forced": bool(forced),
                "note": note or "不给就是不给，只发心跳"}
    return {"level": level, "ms": ms, "tier": tier, "forced": bool(forced), "note": note}

def hard_blocked(engine):
    """硬停 / 不应期封顶：设备层必须物理拦截，不看模型怎么说。"""
    if engine is None:
        return False
    if bool(getattr(engine, "hard_stop", False)):
        return True
    return float(getattr(engine, "r", 0.0) or 0.0) >= 100.0
