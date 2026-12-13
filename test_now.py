# -*- coding: utf-8 -*-
"""A 步验收：/now 那一句「此刻」的硬约束。

约束来自用户口径：只有一句、不超过六十字、没有数字、不写指令、只说状态。
不测文采，只测越界。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng.engine import Loop
from chunfeng.server import now_line

DIGITS = re.compile(r"[0-9０-９]")
IMPERATIVES = ("你必须", "你要", "你给我", "马上", "必须", "服从", "听话", "乖乖")


def _e(**kw):
    e = Loop()
    for k, v in kw.items():
        setattr(e, k, v)
    return e


def check_shape(text):
    assert isinstance(text, str) and text.strip(), "空话"
    assert len(text) <= 60, "超过六十个字：%d" % len(text)
    assert not DIGITS.search(text), "出现数字：%s" % text
    for w in IMPERATIVES:
        assert w not in text, "出现指令词 %s：%s" % (w, text)
    assert text.endswith("。"), "没有收尾句号：%s" % text


def t_basic():
    check_shape(now_line(_e()))
    print("1) 形状合法：", now_line(_e()))


def t_hard_stop():
    e = _e(hard_stop=True)
    e.r = 9.0
    t = now_line(e)
    check_shape(t)
    assert "坎" in t and "火" not in t, "硬停时应只剩卡住，不该提火气：%s" % t
    print("2) 硬停：", t)


def t_anger():
    e = _e()
    e.r = 8.0
    e.tension = lambda: 70.0
    t = now_line(e)
    check_shape(t)
    assert "火" in t, "气账已经八格，却不提火：%s" % t
    print("3) 有火：", t)


def t_calm():
    e = _e()
    e.r = 0.0
    e.tension = lambda: 5.0
    t = now_line(e)
    check_shape(t)
    assert ("平静" in t or "力气" in t), "低张力时没落进平静档：%s" % t
    assert "火" not in t, "平静时不该提火：%s" % t
    print("4) 平静：", t)


def t_varies():
    a = now_line(_e(hard_stop=True))
    e = _e()
    e.r = 8.0
    e.tension = lambda: 70.0
    b = now_line(e)
    e2 = _e()
    e2.tension = lambda: 5.0
    c = now_line(e2)
    assert len({a, b, c}) == 3, "三种状态没分出三句话"
    print("5) 三种状态三句话")


if __name__ == "__main__":
    for fn in (t_basic, t_hard_stop, t_anger, t_calm, t_varies):
        fn()
    print("test_now: 5/5 ok")
