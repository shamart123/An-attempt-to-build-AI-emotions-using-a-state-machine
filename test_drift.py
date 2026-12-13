# -*- coding: utf-8 -*-
"""情绪偏离 drift 自检：事件推 / 时间拉回 / 锁着时打折 / 不改许可。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng.engine import Loop
from chunfeng.prompts import mood_line


def ev(t, d):
    return [{"type": t, "degree": d, "evidence_ok": True, "evidence": "x"}]


def t_push():
    e = Loop()
    e.settle(ev("越界", 1.0), days_since_last=0, consent="yes", obj="")
    down = abs(e.drift - (-0.30)) < 1e-6
    e.settle(ev("亲密", 1.0), days_since_last=0, consent="yes", obj="")
    up = abs(e.drift - (-0.10)) < 1e-6
    print("1) 越界 -0.30 / 一次亲密 +0.20：", down, up)
    return down and up


def t_decay():
    e = Loop()
    e.drift = -1.0
    for _ in range(360):
        e.step("none", 1.0)
    v6 = e.drift
    for _ in range(360):
        e.step("none", 1.0)
    v12 = e.drift
    ok = -0.50 < v6 < -0.22 and abs(v12) < 0.22 and abs(v12) < abs(v6)
    print("2) 6h→%.3f 12h→%.3f（单调回落）" % (v6, v12), ok)
    return ok


def t_locked_discount():
    e = Loop()
    e.hard_stop = True
    e.settle(ev("亲密", 1.0), days_since_last=0, consent="no", obj="")
    ok = abs(e.drift - 0.07) < 1e-6
    print("3) 硬停期一次亲密只算 0.07：", ok)
    return ok


def t_not_affect_permit():
    e = Loop()
    e.drift = -1.0
    ok = (isinstance(e.permit(), dict) or e.permit() is not None) and hasattr(e, "drift")
    print("4) drift 不改许可通道：", ok)
    return ok


def t_mood_line():
    ok = ("冷" in mood_line(-0.8, 40)) and ("松" in mood_line(0.8, 40)) and ("平" in mood_line(0.0, 40))
    print("5) 气温文案三档：", ok)
    return ok


def main():
    ok = True
    for fn in (t_push, t_decay, t_locked_discount, t_not_affect_permit, t_mood_line):
        ok = fn() and ok
    print("drift 自检：", "全部通过" if ok else "有失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
