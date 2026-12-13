# -*- coding: utf-8 -*-
"""验收：等凉了之后，回来头三轮不容易被点着。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng.engine import Loop  # noqa: E402


def mk():
    e = Loop()
    e.e_mem, e.clue, e.S, e.K = 45.0, 0.7, 5.0, 40.0
    return e


def test_baseline_has_no_cold():
    e = mk()
    e.settle([{"type": "亲密", "degree": 0.5, "evidence_ok": True}])
    assert e.cold_turns == 0


def test_cold_after_24h():
    e = mk()
    e.neglect = 30.0
    e.step("cold", 1)
    assert e.cold_pending is True
    e.settle([{"type": "亲密", "degree": 0.5, "evidence_ok": True}])
    assert e.cold_turns == 3, e.cold_turns        # 回归这一轮开始算，共 3 轮
    assert e.cold_pending is False


def test_three_turns_then_warm():
    e = mk()
    e.neglect = 30.0
    e.step("cold", 1)
    ts = []
    for _ in range(4):
        e.settle([{"type": "亲密", "degree": 0.5, "evidence_ok": True}])
        ts.append(e.tension())
    assert ts[0] < ts[-1] * 0.9, ts               # 头一轮明显低，第四轮回暖
    assert e.cold_turns == 0


def test_no_cold_under_24h():
    e = mk()
    e.neglect = 20.0
    e.step("cold", 1)
    assert e.cold_pending is False


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("cold 四项全过")


if __name__ == "__main__":
    main()
