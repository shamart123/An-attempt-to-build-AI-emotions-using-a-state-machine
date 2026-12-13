# -*- coding: utf-8 -*-
"""目的系统 v0 —— 从"缺口"到"一句话"。

设计口径（2026-12-10 与用户对齐）：
- 来源有两个：自己冒出来的（内部悬案）、被外面碰出来的（看到了/听到了）。
- 出口只有一个：聊天框，也就是一句自然语言。压不成话，就不算目的。
- 结构上两边是一回事：都是"缺口 + 压力 + 到期"，区别只在谁填的缺口。
- 不是所有刺激都留下：只有跟她在意的事对得上、或让她觉得"这话得说"的才留下来。

本文件不接 8788、不改 engine，单独可跑：
    python -m chunfeng.purpose          # 跑三个场景
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict

# ---- 常量（都是标定值，不是理论值） ----
RISE_PER_HOUR = 0.06        # 悬着的事每小时涨多少压力
DUE_AT = 0.50               # 压力到多少算"到期，该开口了"
MAX_OPEN = 5                # 心里最多同时压几件事
FORGET_AT = 36 * 3600.0     # 压了 36 小时还没开口，作废（不是所有事都值得记一辈子）

SPEAK_PER_DAY = 2           # 一天最多主动开口几次
MIN_GAP = 4 * 3600.0        # 两次主动开口至少隔多久
QUARREL_GAP = 30 * 60.0     # 吵架后先冷这么久再质问

KINDS = ("追问", "分享", "质问", "撒娇", "报备")


@dataclass
class Purpose:
    """一张"待办纸"：她想要什么、为什么、现在有多急。"""
    kind: str                 # 追问/分享/质问/撒娇/报备
    text: str                 # 她准备说出口的那句话（模板先占位，后面交给模型改写）
    source: str               # internal=自己冒出来 / external=外面碰出来
    charge: float = 0.20      # 压力 0-1
    created: float = field(default_factory=time.time)
    due_at: float = 0.0       # 0 表示按 charge 判定
    tries: int = 0
    opened: list = field(default_factory=list)   # 每次开口的时间与结果
    status: str = "open"      # open / spent / dropped

    def level(self, now=None):
        now = now or time.time()
        return self.charge + RISE_PER_HOUR * (now - self.created) / 3600.0

    def due(self, now=None):
        now = now or time.time()
        if self.due_at:
            return now >= self.due_at
        return self.level(now) >= DUE_AT


class Board:
    """目的板：收料、涨压、过闸、出口、回写。"""

    def __init__(self):
        self.items: list[Purpose] = []

    # ---- 两个入料口 ----
    def feed_internal(self, kind, text, due_in_hours=None, charge=0.2):
        """自己冒出来的：心里悬着的事。"""
        due_at = time.time() + due_in_hours * 3600.0 if due_in_hours else 0.0
        return self._add(Purpose(kind=kind, text=text, source="internal",
                                 charge=charge, due_at=due_at))

    def feed_stimulus(self, kind, text, relevance, charge=0.15):
        """外面碰出来的：看到了、听到了。

        relevance 0-1：这件事跟她有关吗。低于 0.35 就当没看见——
        这一条是"目的系统"和"随机搭话"的分界。
        """
        if relevance < 0.35:
            return None
        return self._add(Purpose(kind=kind, text=text, source="external",
                                 charge=charge + 0.3 * relevance))

    def _add(self, p):
        self.items = [x for x in self.items if x.status == "open"]
        if len(self.items) >= MAX_OPEN:          # 装不下就丢最旧、最不急的
            self.items.sort(key=lambda x: x.level())
            self.items.pop(0)
        self.items.append(p)
        return p

    # ---- 涨压与作废 ----
    def tick(self, now=None):
        now = now or time.time()
        for p in self.items:
            if p.status != "open":
                continue
            if now - p.created > FORGET_AT and p.tries == 0:
                p.status = "dropped"             # 一直没机会说，就算了
        self.items = [x for x in self.items if x.status == "open"]

    # ---- 闸门 ----
    @staticmethod
    def gate(state, spoke_today=0, last_spoke=0.0, now=None):
        """能不能开口。返回 (bool, 原因)。全是程序判定，不交给模型。"""
        now = now or time.time()
        if state.get("hard_stop"):
            return False, "硬停中"
        if float(state.get("blocked_until", 0) or 0) > now:
            return False, "拉黑中"
        if int(state.get("unread", 0) or 0) > 0:
            return False, "他还有话没回"
        if spoke_today >= SPEAK_PER_DAY:
            return False, "今天开口次数用完了"
        if last_spoke and now - last_spoke < MIN_GAP:
            return False, "刚说过，等一会儿"
        if float(state.get("resentment", 0) or 0) > 70:
            return False, "气还没消，不说话"
        return True, ""

    # ---- 出口 ----
    def pick(self, now=None):
        """挑最急、且到期的那张纸。"""
        now = now or time.time()
        ready = [p for p in self.items if p.status == "open" and p.due(now)]
        if not ready:
            return None
        return max(ready, key=lambda p: p.level(now))

    def speak(self, p, now=None):
        now = now or time.time()
        p.tries += 1
        p.charge = max(0.0, p.charge - 0.25)     # 说出口本身就卸一点压
        p.opened.append({"t": now, "result": None})
        return p.text

    def on_result(self, p, result, resentment=0.0):
        """他说完之后：接住了 / 岔开了 / 没理。

        返回对关系与脾气的增量，交给 engine 记账；本模块不直接改 K。
        """
        if not p.opened:                     # 没走 speak() 直接回写（测试/异常路径）
            p.opened.append({"t": time.time(), "result": None})
        p.opened[-1]["result"] = result
        if result == "answered":
            p.status = "spent"
            return {"K": +0.3, "resentment": -4.0}
        if result == "deflected":
            p.charge = min(1.0, p.charge + 0.2)  # 被岔开更惦记
            return {"K": 0.0, "resentment": +3.0}
        if result == "ignored":
            p.charge = min(1.0, p.charge + 0.35)
            p.status = "spent" if p.tries >= 3 else "open"
            return {"K": -0.2, "resentment": +6.0}
        return {"K": 0.0, "resentment": 0.0}

    # ---- 交给台词层：她此刻想干嘛 ----
    def stance_text(self, now=None):
        p = self.pick(now)
        if not p:
            return "这会儿没什么非说不可的事。"
        return "心里压着一件%s的事：%s" % (p.kind, p.text)

    def dump(self):
        return [asdict(p) for p in self.items]


# ---------------- 演示：三个场景 ----------------

def _demo():
    now = time.time()

    print("场景一 · 内部悬案（他昨天说'等我有空讲'，24 小时没讲）")
    b = Board()
    p = b.feed_internal("追问", "你昨天说等有空讲那件事，到底是哪件事？",
                        due_in_hours=0.5)
    p.created = now - 24 * 3600
    p.due_at = 0.0
    b.tick(now)
    ok, why = b.gate({"resentment": 10}, spoke_today=0, now=now)
    print("  到期:", p.due(now), "｜闸门:", ok, why or "—")
    if ok and b.pick(now):
        print("  她说:", b.speak(b.pick(now), now))
        print("  回写:", b.on_result(p, "answered"))

    print("场景二 · 外部刺激（她看到一条东西，觉得他会感兴趣）")
    b = Board()
    fresh = b.feed_stimulus("分享", "我今天看到个东西，你肯定要问为什么——先猜。", 0.72)
    noise = b.feed_stimulus("分享", "随便刷到的八卦", 0.20)
    print("  相关度 0.72 →", "留下" if fresh else "丢弃",
          "｜相关度 0.20 →", "留下" if noise else "丢弃")

    print("场景三 · 吵架后质问（气账 80，闸门应该拦住）")
    b = Board()
    p = b.feed_internal("质问", "你刚才那句话什么意思，说清楚。", charge=0.8)
    p.created = now - 2 * 3600
    ok, why = b.gate({"resentment": 80}, spoke_today=0, now=now)
    print("  到期:", p.due(now), "｜闸门:", ok, "→", why)
    ok2, why2 = b.gate({"resentment": 30}, spoke_today=0, last_spoke=now - 5 * 3600, now=now)
    print("  气消了之后闸门:", ok2, why2 or "—")
    if ok2:
        print("  她说:", b.speak(b.pick(now), now))


if __name__ == "__main__":
    _demo()
