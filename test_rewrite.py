# -*- coding: utf-8 -*-
"""句子级重写器验收：20 条命中样例，改完残留 ≤10%；失败删句；不命中零调用。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng import rewrite

SAMPLES = [
    "这不是生气，而是失望。",
    "我不是不想去，是去了也不知道说什么。",
    "这不叫冷淡。",
    "这个我认。",
    "说白了就是不想动。",
    "不是没精神，是你那句话把我顶住了。",
    "我认了，这事算我不对。",
    "你先睡吧。这不是赶你，而是我自己想静一会儿。",
    "说白了，你也没那么在意。",
    "这不叫吵架。",
    "不是我不接，是我接不住。",
    "这个我认，是我先冷的脸。",
    "说白了，我就是累了。",
    "不是不信你，是不敢信。",
    "这不叫体谅。",
    "我认下，别说了。",
    "不是不想说，是说不出口。",
    "说白了，我怕你走。",
    "这不算什么。",           # 不应命中
    "今天有点烦。",           # 不应命中
]

ok, bad = [], []


def chk(n, c, x=""):
    (ok if c else bad).append(n)
    print(("  [OK] " if c else "  [FAIL] ") + n + " " + str(x)[:60])


def stub(system, msgs, temp=0.3, **kw):
    """模拟模型：只换说法，保留原意（不出现禁词）。"""
    s = msgs[0]["content"]
    s = s.replace("不是", "其实是").replace("而是", "，只是")
    s = s.replace("这不叫", "别叫这个").replace("这个我认", "行，这条算我").replace("我认了", "行，算我不对")
    s = s.replace("说白了", "说到底").replace("不是", "其实").replace("而是", "")
    s = s.replace("我认下", "算我不对").replace("我认", "算我")
    return s


print("1) 20 条样例")
residual = 0
for s in SAMPLES:
    out = rewrite.rewrite(s, stub)
    if rewrite.hits(out):
        residual += 1
chk("残留 ≤ 2/20", residual <= 2, residual)

print("2) 不命中不动")
quiet = [s for s in SAMPLES if not rewrite.hits(s)]
chk("不命中零调用", all(rewrite.rewrite(s, None) == s for s in quiet), len(quiet))

print("3) 改不动就删")
def boom(system, msgs, temp=0.3, **kw):
    raise RuntimeError("x")
out = rewrite.rewrite("这不是生气，而是失望。这句留着。", boom)
chk("失败删句、保留其余", "不是" not in out and "这句留着" in out, out)

print("4) 一轮最多 2 句")
many = "这不是生气，而是失望。这个我认。说白了就是不想动。"
calls = {"n": 0}
def count(system, msgs, temp=0.3, **kw):
    calls["n"] += 1
    return "行。"
rewrite.rewrite(many, count)
chk("调用 ≤2", calls["n"] <= 2, calls["n"])

print("\n通过 %d 项，失败 %d 项" % (len(ok), len(bad)))
assert not bad, bad
