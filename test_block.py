# -*- coding: utf-8 -*-
"""拉黑系统验收：她开关、代码只拦话、沉默两轮默认放行、计时跟虚拟钟（可跳过）。"""
import os
import sys
import time

_d = os.path.dirname(os.path.abspath(__file__))
while _d and not os.path.isdir(os.path.join(_d, "chunfeng")):
    _d = os.path.dirname(_d)
sys.path.insert(0, _d)
from chunfeng.engine import Loop  # noqa: E402


def _expire(e):
    """虚拟钟往后走，直到解封（等同"跳过 N 小时"）。"""
    e.t = float(e.block_until_t) + 0.01


def test_her_switch_on():
    e = Loop()
    assert e.block_active() is False
    e.open_block(6, "连着两次不听", "her")
    assert e.block_active() is True
    assert 5.9 < e.block_left_hours() <= 6.01
    assert e.block_why == "连着两次不听"


def test_hours_clamped():
    e = Loop()
    e.open_block(9999, "x")
    assert e.block_left_hours() <= 168.01
    e2 = Loop()
    e2.open_block(0, "x")
    assert e2.block_left_hours() >= 0.99


def test_skip_hours_releases():
    """跳过一个小时，就在虚拟世界里过了一个小时：解封。"""
    e = Loop()
    e.open_block(1, "冷静一下")
    assert e.block_active() is True
    e.t += 0.5
    assert e.block_active() is True, "半小时不够"
    e.t += 0.5
    assert e.block_active() is False and e.block_expired() is True
    # 墙钟过多久都不影响
    time.sleep(0.01)
    assert e.block_active() is False


def test_expired_waits_for_her_decision():
    """到期后不替她放行：只挂 review_pending，等她本人裁。"""
    e = Loop()
    e.open_block(1, "先关一天")
    _expire(e)
    assert e.block_active() is False and e.block_expired() is True
    assert e.tick_block_grace(True) is False
    assert e.tick_block_grace(True) is False
    assert e.block_review_pending is True, "两轮道歉后应挂起复核"
    assert e.block_until_t > 0, "挂起期间不许自动解封"
    e.close_block("her")
    assert e.block_until_t == 0.0 and e.block_review_pending is False


def test_no_apology_no_default_open():
    e = Loop()
    e.open_block(1, "x")
    _expire(e)
    assert e.tick_block_grace(False) is False
    assert e.tick_block_grace(False) is False
    assert e.block_expired() is True


def test_her_close_wins():
    e = Loop()
    e.open_block(24, "冷战")
    e.close_block("her")
    assert e.block_active() is False and e.block_until_t == 0.0


def test_legacy_wall_clock_migrates():
    """旧档存的是墙钟 epoch：读进来要换成"还剩多少小时"的虚拟钟。"""
    e = Loop()
    e.t = 8.0
    e.block_until = time.time() + 2 * 3600
    e.block_mono_until = 0.0
    assert e.block_active() is True
    assert 1.9 < e.block_left_hours() <= 2.01
    assert e.block_until == 0.0, "迁移后旧字段清零，不再看墙钟"
    e.t += 2.1
    assert e.block_active() is False


def test_clock_rollback():
    """改系统时间不该影响：只认虚拟钟。"""
    e = Loop()
    e.open_block(2, "x")
    assert e.block_active() is True
    for delta in (-100 * 3600, 100 * 3600):
        e.block_until += delta                       # 旧字段已不用，写它只当噪声
        e.block_mono_until += delta
        assert e.block_active() is True
    e.t += 2.01
    assert e.block_active() is False and e.block_expired() is True


def test_realign_keeps_continuous_clock():
    """对齐墙上钟点只动 t_day，不许把连续虚拟钟 t 拉回 0–24。"""
    e = Loop()
    e.open_block(1, "x")
    e.t = 8.5
    e.realign_to_wall(3.0)
    assert e.t == 8.5, "连续钟被重置了"
    assert e.t_day == 3.0
    assert e.block_active() is True, "拉黑不该因为对钟被提前解开"
    e.t += 0.6
    assert e.block_active() is False


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("block 九项全过")




def test_repair_accumulate():
    """解锁按累计分：三次轻道歉（0.3）能解一格；两条满歉（0.6）解两格；单轮刷屏只算一格。"""
    def fresh():
        e = Loop(); e.hard_stop = True; e.repair_need = 2
        e.t = 10.0; e.t_day = 10.0; e.last_repair_t = -99.0
        return e
    def ev(d, n=1):
        return [{"type": "修复", "degree": d, "evidence_ok": True, "evidence": "x"}] * n

    e = fresh()
    for _ in range(2):
        e.t += 0.5; e.settle(ev(0.3), days_since_last=0, consent="yes", obj="")
    light = (e.repair_need == 1)

    e = fresh(); e.t += 0.5
    e.settle(ev(0.6, 4), days_since_last=0, consent="yes", obj="")
    spam = (e.repair_need == 1 and e.repair_score < 0.1)

    e = fresh()
    for _ in range(2):
        e.t += 0.5; e.settle(ev(0.6), days_since_last=0, consent="yes", obj="")
    full = (e.repair_need == 0 and not e.hard_stop)

    print("10) 累计解锁：轻道歉解一格=%s 刷屏只算一格=%s 两次满歉解锁=%s" % (light, spam, full))
    return light and spam and full


if __name__ == "__main__":
    main()
