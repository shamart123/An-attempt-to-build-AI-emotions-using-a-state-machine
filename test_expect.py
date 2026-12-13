# -*- coding: utf-8 -*-
"""心事（expect）自检：记 / 不重复 / 到点落空 / 兑现 / 上限。

只测存储与结算，不测判定——判定在 judge 层，另测。
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from chunfeng.expect import Expect, MAX_ITEMS


def tmp():
    d = tempfile.mkdtemp(prefix="expect-")
    return d, os.path.join(d, "expectations.json")


def t_add_dedupe():
    d, p = tmp()
    try:
        e = Expect(p)
        a = e.add("他十分钟后回来", due_at=1000.0, now=100.0)
        b = e.add("他十分钟后回来", due_at=1000.0, now=101.0)   # 同一句，不该重复
        assert a and b is None, "同一句话被记了两次"
        c = e.add("他说明天讲那件事", due_at=2000.0, now=102.0)
        assert c and len(e.pending()) == 2
        return True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def t_due_marks_missed():
    d, p = tmp()
    try:
        e = Expect(p)
        e.add("他十分钟后回来", due_at=1000.0, now=100.0)
        assert e.due(999.0) == [], "没到时间就判落空了"
        miss = e.due(1001.0)
        assert len(miss) == 1 and miss[0]["status"] == "落空"
        # 落空的不会重复报
        assert e.due(1002.0) == []
        return True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def t_fulfill():
    d, p = tmp()
    try:
        e = Expect(p)
        e.add("他说九点讲那件事", due_at=0.0, now=100.0)
        hit = e.fulfill(text="他说九点讲那件事", now=200.0)
        assert hit and hit["status"] == "兑现"
        assert e.pending() == []
        return True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def t_cap():
    d, p = tmp()
    try:
        e = Expect(p)
        for i in range(MAX_ITEMS + 3):
            e.add("第%d件事" % i, due_at=0.0, now=100.0 + i)
        assert len(e.doc["items"]) <= MAX_ITEMS, "超过上限没归档"
        return True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main():
    tests = [("记一条/不重复", t_add_dedupe),
             ("到点落空", t_due_marks_missed),
             ("兑现", t_fulfill),
             ("上限归档", t_cap)]
    fails = 0
    for name, fn in tests:
        try:
            ok = fn()
        except Exception as exc:            # noqa: BLE001
            print("%s -> 异常 %s" % (name, exc))
            ok = False
        print("%s -> %s" % (name, "通过" if ok else "失败"))
        if not ok:
            fails += 1
    print("expect 自检：", "全部通过" if fails == 0 else "%d 项失败" % fails)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
