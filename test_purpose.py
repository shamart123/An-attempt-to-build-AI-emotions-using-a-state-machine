# -*- coding: utf-8 -*-
"""目的系统 v2 的沙盒：假刺激、假反馈，只看规则会不会自己咬起来。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng.purpose import PurposeSystem  # noqa: E402


def _run(hours, state=None, mem=None, outside=None, ps=None, t0=0.0):
    ps = ps or PurposeSystem(seed=1)
    t = t0
    got = []
    for _ in range(int(hours)):
        p = ps.feed(1.0, state or {"gap_hours": 2}, mem, outside, now=t)
        t += 3600
        if p:
            got.append(p)
    return ps, got, t


def t_fire():
    ps, got, _ = _run(20)
    print("20 小时没人理：触发 %d 次 %s" % (len(got), [g.rules for g in got]))
    return len(got) >= 1


def t_reset():
    ps = PurposeSystem(seed=1)
    ps.on_message()
    got = []
    t = 0.0
    for _ in range(5):
        p = ps.feed(1.0, {"gap_hours": 2}, None, None, now=t)
        t += 3600
        if p:
            got.append(p)
    print("他说了一句之后 5 小时：触发 %d 次" % len(got))
    return len(got) == 0


def t_feedback_speed():
    """第一次开口之后的间隔：被忽略应该比被回应更短。"""
    def gap_after(result):
        ps = PurposeSystem(seed=1)
        t = 0.0
        first = None
        for _ in range(40):
            p = ps.feed(1.0, {"gap_hours": 3}, None, None, now=t)
            t += 3600
            if p:
                if first is None:
                    first = t
                    ps.feedback(p, result, now=t)
                else:
                    return round((t - first) / 3600.0, 1)
        return None

    a = gap_after("answered")
    b = gap_after("ignored")
    print("被回应后下一次开口 %.1f 小时；被忽略后 %.1f 小时" % (a or -1, b or -1))
    return a is not None and b is not None and b < a


def t_memory_rule():
    ps = PurposeSystem(seed=1)
    got = []
    t = 0.0
    for _ in range(10):
        p = ps.feed(1.0, {"gap_hours": 0, "unread": 1}, ["他答应过的事"], None, now=t)
        t += 3600
        if p:
            got.append(p)
    print("只有'没完的事'这一股：%d 次 %s" % (len(got), [g.rules for g in got]))
    return len(got) >= 1 and any("open" in g.rules for g in got)


def main():
    ts = [t_fire, t_reset, t_feedback_speed, t_memory_rule]
    bad = 0
    for t in ts:
        try:
            ok = t()
        except Exception:
            import traceback
            traceback.print_exc()
            ok = False
        print(("PASS " if ok else "FAIL ") + t.__name__)
        bad += 0 if ok else 1
    print("purpose v2: %d/%d" % (len(ts) - bad, len(ts)))
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    main()
