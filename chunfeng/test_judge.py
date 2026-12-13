# -*- coding: utf-8 -*-
"""判定：没回话（2026-12-12）。规则层直测，不联网。

三件事：
  1) 两个人都没说话 → 无事件；
  2) 他说话了、她一个字没回 → 一条"被冷落"，气账涨、K 不动；
  3) 他道歉、她没回 → 修复照样记（不然单轮道歉永远白费）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from chunfeng import server  # noqa: E402
from chunfeng.engine import Loop  # noqa: E402

jt = server.judge_text


def t_silence_no_event():
    ev = jt("", [])
    print("沉默 →", [x["type"] for x in ev["events"]])
    return ev["events"] == []


def t_ignored_has_event():
    e = Loop()
    r0, k0 = e.r, e.K
    out = jt("在吗", [])
    names = [x["type"] for x in out["events"]]
    e.settle(out["events"], 0)
    print("被冷落 →", names, "气账 %.2f→%.2f K %.1f→%.1f" % (r0, e.r, k0, e.K))
    return "被冷落" in names and e.r > r0 and abs(e.K - k0) < 1e-9


def t_apology_still_counts():
    out = jt("对不起，昨晚是我说话太冲了", [])
    names = [x["type"] for x in out["events"]]
    print("道歉但没回 →", names)
    return "修复" in names and "被冷落" in names


def t_no_unbound():
    for text in ("", "在吗", "对不起", "滚"):
        for replies in ([], ["嗯"]):
            jt(text, replies)
    print("八种组合都不抛异常")
    return True


def main():
    ts = [t_silence_no_event, t_ignored_has_event, t_apology_still_counts, t_no_unbound]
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
    print("judge: %d/%d" % (len(ts) - bad, len(ts)))
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    main()
