# -*- coding: utf-8 -*-
"""目的系统 v2 —— 累积 + 离散触发 + 不应期 + 反馈。

改的是什么（2026-12-12）：
- v1 是"几股势能加权求和，过一条线"。那是指令的残留：谁权重高，谁就永远赢。
- v2 不求和。每股冲动各有一个**累积器**，各自慢慢涨；涨到自己那条线就**单独触发**一次，
  触发后清空、进不应期。几股碰巧同时到线，就是"这次真想说"。
- 触发之后有反馈：被回应 → 这一股在一段时间里涨得慢（饱了）；被忽略 → 涨得更快（憋着）。
  不是调权重，是调"这次攒了多久才够"。

每一条规则都单独可测：喂时间、看它什么时候响。
    python -m chunfeng.purpose
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

# ---- 规则表：越简单越好 ----
# gain: 每小时攒多少（1.0 = 攒满正好一小时）；thr: 攒到多少触发；cool: 触发后歇多久
RULES = {
    "time":   {"gain": 0.16, "thr": 1.0, "cool": 4.0 * 3600, "why": "很久没说话了"},
    "open":   {"gain": 0.22, "thr": 1.0, "cool": 6.0 * 3600, "why": "有件事还没完"},
    "body":   {"gain": 0.14, "thr": 1.0, "cool": 5.0 * 3600, "why": "身体上有点想"},
    "spark":  {"gain": 0.0,  "thr": 1.0, "cool": 9.0 * 3600, "why": "没什么由头"},
}

GLOBAL_COOL = 2.0 * 3600     # 两次开口之间至少隔这么久
FEEDBACK_MEM = 6.0 * 3600    # 反馈记住多久
ANSWERED_SLOW = 0.45         # 被回应：这段时间涨速打几折
IGNORED_FAST = 1.6           # 被忽略：涨速乘几倍


@dataclass
class Purpose:
    text: str
    kind: str = "想说"
    rules: list = field(default_factory=list)   # 哪几条同时到线
    created: float = field(default_factory=time.time)
    tries: int = 0
    status: str = "open"
    opened: list = field(default_factory=list)

    def why(self):
        return "、".join(self.rules) or "说不清"


class PurposeSystem:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.acc = {k: 0.0 for k in RULES}
        self.cool_until = {k: 0.0 for k in RULES}
        self.last_spoke = 0.0
        self.gain_mul = {k: 1.0 for k in RULES}       # 反馈只动这个
        self.fb_until = {k: 0.0 for k in RULES}
        self.items = []
        self.log = []                                  # 沙盒用：每次结算发生了什么

    # ---------- 输入：一股一股喂，不求和 ----------
    def feed(self, dt_hours, state=None, memory=None, outside=None, now=None):
        """走一段虚拟时间。每 1 小时结一次，避免大 dt 一步跨过线。"""
        state = state or {}
        now = now or time.time()
        steps = max(1, int(round(dt_hours * 2)))      # 半小时一结
        step_h = dt_hours / steps
        fired = None
        for _ in range(steps):
            now += step_h * 3600
            fired = self._step(step_h, state, memory, outside, now) or fired
        return fired

    def _step(self, step_h, state, memory, outside, now):
        # 反馈过期，涨速回到 1.0
        for k in RULES:
            if self.fb_until[k] and now > self.fb_until[k]:
                self.gain_mul[k] = 1.0
                self.fb_until[k] = 0.0

        # 各股按各自条件涨/停
        cond = {
            "time": not state.get("unread") and float(state.get("gap_hours", 0) or 0) > 1.0,
            "open": bool(memory),
            "body": float(state.get("tension", 0) or 0) > 55,
        }
        for k, on in cond.items():
            if on:
                self.acc[k] += RULES[k]["gain"] * step_h * self.gain_mul[k]
        if outside:
            # 外部由头是脉冲，一次事件一口气
            self.acc["spark"] += 0.55 * self.gain_mul["spark"]
        else:
            self.acc["spark"] += 0.010 * step_h if self.rng.random() < 0.02 else 0.0

        if state.get("hard_stop") or now - self.last_spoke < GLOBAL_COOL:
            return None

        hot = [k for k in RULES if self.acc[k] >= RULES[k]["thr"] and now >= self.cool_until[k]]
        if not hot:
            return None

        for k in hot:
            self.acc[k] = 0.0
            self.cool_until[k] = now + RULES[k]["cool"]
        self.last_spoke = now

        text = (memory[0] if memory else None) or (outside if outside else "没什么事。就是想说一句。")
        p = Purpose(text=str(text), kind="+".join(hot), rules=hot, created=now)
        self.items.append(p)
        self.log.append({"t": now, "rules": hot, "text": text})
        return p

    # ---------- 反馈：只改"攒多快"，不改"想不想" ----------
    def feedback(self, p, result, now=None):
        now = now or time.time()
        for k in (p.rules or ["time"]):
            if result == "answered":
                self.gain_mul[k] = ANSWERED_SLOW
            elif result == "ignored":
                self.gain_mul[k] = IGNORED_FAST
            self.fb_until[k] = now + FEEDBACK_MEM
        if result == "answered":
            p.status = "spent"
        else:
            p.status = "ignored"
            p.tries += 1
        return p.status

    def on_message(self, now=None):
        """他说话了：攒的时间清零，这一小时里涨得慢一点。"""
        now = now or time.time()
        self.acc["time"] = 0.0
        self.gain_mul["time"] = 0.6
        self.fb_until["time"] = now + 3600
        return True

    # ---------- 闸门（不改）----------
    @staticmethod
    def gate(state, spoke_today=0, last_spoke=0.0, now=None):
        now = now or time.time()
        if state.get("hard_stop"):
            return False, "硬停中"
        if float(state.get("blocked_until", 0) or 0) > now:
            return False, "拉黑中"
        if int(state.get("unread", 0) or 0) > 0:
            return False, "他还有话没回"
        if spoke_today >= 2:
            return False, "今天次数用完"
        if last_spoke and now - last_spoke < GLOBAL_COOL:
            return False, "刚说过"
        return True, ""


def main():
    ps = PurposeSystem(seed=3)
    t = 0.0
    print("== 沙盒：48 小时 ==")
    plan = [
        (0, "他刚走"), (6, "六小时没说话"), (2, "他回了一句"), (10, "他消失"),
        (8, "记忆里还有件事"), (6, "很晚，身体在响"), (16, "他仍然没来"),
    ]
    for hours, note in plan:
        st = {"gap_hours": hours, "tension": 65 if "身体" in note else 40}
        mem = ["他没说完的那件事"] if "记忆" in note else None
        p = ps.feed(hours, st, mem, None, now=t)
        t += hours * 3600
        print("%-14s 累积=%s 触发=%s" % (note, {k: round(v, 2) for k, v in ps.acc.items()},
                                        (p.kind + " / " + p.text) if p else "—"))
        if p:
            ps.feedback(p, "ignored" if "消失" in note or "没来" in note else "answered", now=t)


def impulse(engine, po, hangs=None):
    """目的：只从“刚闻到的”+“没落地的事”里出一个想做的，不累积、不设阈值。

    返回 want/to/strength/why 四个字段；want 是 凑近/退开/停住/开口。
    """
    inst = str((po or {}).get("inst") or "")
    lvl = float((po or {}).get("inst_lvl") or 0.0)
    d = str((po or {}).get("dir") or "hold")
    k = float((po or {}).get("intensity") or 0.0)
    hang = bool(hangs)
    if d == "approach" and k >= 0.3:
        want, to = "凑近", "眼前这个"
    elif d == "avoid":
        want, to = "退开", "眼前这个"
    elif hang and k >= 0.3:
        want, to = "开口", "那件没落地的事"
    else:
        want, to = "停住", "不急着做什么"
    if inst == "好笑" and lvl >= 0.4:
        want, to = "凑近", "想再逗一下"
    strength = max(k, lvl) if inst else k
    why = ("第一下是" + inst + "，" if inst else "") + ("心里还挂着事" if hang else "没别的由头")
    return {"want": want, "to": to, "strength": round(min(1.0, strength), 3), "why": why}


if __name__ == "__main__":
    main()
