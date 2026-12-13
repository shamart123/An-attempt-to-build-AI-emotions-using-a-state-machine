# -*- coding: utf-8 -*-
"""性高潮（orgasm-math v1）自检：单调 / 不漏 / 不越界 / 不越权 / 硬拦截 / 硬压 w / 硬停仍累计 / 原子性。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng.engine import Loop
from chunfeng import device_map


def run_to_orgasm(u_level, max_min=180):
    e = Loop()
    e.forced_u = u_level
    e.O, e.espike, e.S, e.K = 0.0, 0.0, 5.0, 40.0
    for m in range(1, max_min + 1):
        e.forced_u = u_level
        before = e.climax_count
        e.step("none", 1.0)
        if e.climax_count > before:
            return m
    return None


def t_hardstop_gap():
    """硬停期间彻底断掉：C 不积分、不触发（2026-12-10 裁决）。"""
    e = Loop()
    e.hard_stop = True
    e.forced_u = None
    e.E = lambda: 95.0
    e.B = lambda: 10.0
    e.O, e.K, e.S = 0.0, 40.0, 5.0
    before = e.C_stim
    for _ in range(120):
        e.step("none", 1.0)
    print("7) 硬停 120 分钟后 C=%.4f（前 %.4f），climax=%d" % (e.C_stim, before, e.climax_count))
    return abs(e.C_stim - before) < 1e-9 and e.climax_count == 0


def t_atomic():
    """触发瞬间的原子性：S=100、r=30、C=0、Pr=1、t_sat=0。"""
    e = Loop()
    e.forced_u = 0.8
    for _ in range(200):
        e.step("none", 1.0)
        if e.climax_count == 1:
            s_ = getattr(e, "orgasm_snap", {}) or {}
            ok = (abs(s_.get("S", -1) - 100.0) < 1e-6 and abs(s_.get("r", -1) - 50.0) < 1e-6
                  and abs(s_.get("C", -1)) < 1e-6 and abs(s_.get("Pr", -1) - 1.0) < 1e-6
                  and abs(s_.get("t_sat", -1)) < 1e-6
                  and abs(s_.get("t", -1) + 20.0 / 60.0 - e.afterglow_until) < 1e-6)
            print("8) 触发瞬间快照：S=%.1f r=%.0f C=%.2e Pr=%.1f t_sat=%.3f → %s"
                  % (s_.get("S", -1), s_.get("r", -1), s_.get("C", -1),
                     s_.get("Pr", -1), s_.get("t_sat", -1), ok))
            return ok
    print("8) 200 分钟内没有触发")
    return False


def main():
    ok = True

    t1, t2 = run_to_orgasm(0.55), run_to_orgasm(0.80)
    print("1) 首次触发：u=0.55 →", t1, "分钟；u=0.80 →", t2, "分钟")
    ok &= t1 is not None and t2 is not None and t2 < t1

    e = Loop()
    e.forced_u = 0.0
    e.C_stim = 1.2
    for _ in range(120):
        e.step("none", 1.0)
    print("2) 静置 120 分钟后 C =", round(e.C_stim, 4))
    ok &= e.C_stim < 0.10

    e = Loop()
    bad = []
    for m in range(24 * 60):
        e.forced_u = 0.7
        e.step("none", 1.0)
        if not (0.30 <= e.theta_orgasm() <= 2.20):
            bad.append(("theta", m))
        if not (0 <= e.r <= 100) or not (0 <= e.S <= 100) or not (0 <= e.w() <= 1):
            bad.append(("range", m))
    print("3) 24 小时：越界项", bad[:3] if bad else "无", "｜当天高潮", e.climax_count, "次")
    ok &= not bad and e.climax_count >= 1

    e = Loop()
    print("4) 语言层无法触发：orgasm_tick 直接调用 →", e.orgasm_tick(1.0 / 60))
    ok &= e.orgasm_tick(1.0 / 60) is False

    e = Loop()
    e.hard_stop = True
    ok &= device_map.hard_blocked(e) is True
    e.hard_stop = False
    e.r = 100.0
    ok &= device_map.hard_blocked(e) is True
    print("5) hard_stop / r=100 都被设备层拦截 =", ok)

    e = Loop()
    e.r = 0.0
    w0 = e.w()
    e.r = 60.0
    w1 = e.w()
    print("6) r 0 → w=%.3f；r 60 → w=%.3f" % (w0, w1))
    ok &= w1 < w0 and abs(w1 - w0 * 0.4) < 1e-6

    ok &= t_hardstop_gap()
    ok &= t_atomic()

    print("性高潮自检：", "全部通过" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
