# -*- coding: utf-8 -*-
"""能力调用之后，她那边会变：看好笑的会开心，看糟心的会沉。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng.agency import apply_effect  # noqa: E402
from chunfeng.engine import Loop  # noqa: E402


def t_happy():
    e = Loop()
    d0, k0 = e.drift, e.K
    e_ = apply_effect(e, "http.fetch", {"ok": True, "data": {"text": "一个搞笑的猫的段子，哈哈"}})
    print("开心前/后 drift %.3f -> %.3f  K %.2f -> %.2f  %s" % (d0, e.drift, k0, e.K, e_))
    return e.drift > d0 and e.K > k0


def t_sad():
    e = Loop()
    d0 = e.drift
    e_ = apply_effect(e, "http.fetch", {"ok": True, "data": {"text": "那场事故里死了三个人，很惨"}})
    print("难过前/后 drift %.3f -> %.3f  %s" % (d0, e.drift, e_))
    return e.drift < d0


def t_fail():
    e = Loop()
    d0 = e.drift
    apply_effect(e, "camera.eye", {"ok": False, "error": "no_camera"})
    print("没看成 drift %.3f -> %.3f" % (d0, e.drift))
    return e.drift < d0


def t_tired():
    e = Loop()
    f0 = e.f
    apply_effect(e, "http.fetch", {"ok": True, "data": {"text": "长" * 1200}})
    print("看长文 f %.2f -> %.2f" % (f0, e.f))
    return e.f > f0


def main():
    ts = [t_happy, t_sad, t_fail, t_tired]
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
    print("effect: %d/%d" % (len(ts) - bad, len(ts)))
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    main()
