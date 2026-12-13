# -*- coding: utf-8 -*-
"""废话系统验收：按规格 v1 的九条逐条量。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng import ramble


class E:
    def __init__(self, T=40, K=50, f=2.0, r=0.0, mood=""):
        self.T, self.K, self.f, self.r, self.mood_cell = T, K, f, r, mood


CORES = [
    "我不想去了。", "我知道你累。", "这事我想过了。", "你早点睡。", "我没生气。",
    "今天有点烦。", "我在家。", "随便你。", "我不想说。", "你听我说。",
]
ok, bad = [], []


def chk(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(("  [OK] " if cond else "  [FAIL] ") + name + " " + str(extra)[:70])


def sentences(t):
    import re
    return [x for x in re.split(r"(?<=[。！？…])", t) if x.strip()]


BR = set(ramble.BRANCH) | set(ramble.TAIL_OPEN)
DT = set(ramble.DETAIL)


def is_branch(s):
    return any(s.startswith(b) or b[:6] in s for b in BR)


print("1) 话量与跑题（常规态 20 轮）")
ns, branch, repeat, concl = [], 0, 0, 0
rnd = __import__("random").Random(7)
for i in range(20):
    eng = E(T=rnd.randint(20, 55), K=rnd.randint(30, 80), f=rnd.uniform(0.1, 0.7))
    t = ramble.expand(CORES[i % len(CORES)], "在吗\n怎么了", eng, "随便聊聊")
    ss = sentences(t)
    ns.append(len(ss))
    if any(is_branch(s) for s in ss):
        branch += 1
    if any(("我是说" in s) or ("也不算" in s) or ("不是" in s and s not in ss[:1]) for s in ss):
        repeat += 1
    if len(ss) >= 3 and ss[-1].replace("。", "") in CORES[i % len(CORES)].replace("。", ""):
        concl += 1          # 只有“说了好几句又原样复述结论”才算，短答复不算
mean = sum(ns) / len(ns)
chk("L 均值 1.0–4.0（人不会每句都长）", 1.0 <= mean <= 4.0, "%.2f" % mean)
chk("旁枝 0（用户已删池）", branch == 0, branch)
chk("复述/改口 0-2/20（用户判过：不要复读）", 0 <= repeat <= 2, repeat)
chk("结论式收尾 ≤ 3/20", concl <= 3, concl)

short_turn = 0
for c in CORES:
    t2 = ramble.expand(c, "x", E(T=45, K=50, f=0.2), "嗯")
    if len(t2) <= len(c) + 6:
        short_turn += 1
chk("有不加料的时候 ≥ 3/10", short_turn >= 3, short_turn)
# 同一段里不许出现两次一模一样的句子
dup = 0
rnd = __import__("random").Random(3)
for i in range(20):
    t3 = ramble.expand(CORES[i % len(CORES)], "在吗", E(T=40, K=60, f=0.4), "聊聊")
    ss3 = [x.strip() for x in sentences(t3)]
    if len(ss3) != len(set(ss3)):
        dup += 1
chk("整句重复 0", dup == 0, dup)

print("2) 事实与立场")
import difflib as _dl
same = bad_num = 0
for c in CORES:
    t = ramble.expand(c, "x", E(), "嗯")
    core = c.rstrip("。")
    need = set(core)
    if len(need) and len(need & set(t)) / float(len(need)) >= 0.9:
        same += 1
    # 不许出现核心句里没有的数字（编造具体量）
    if any(ch.isdigit() and ch not in core for ch in t):
        bad_num += 1
chk("核心字的九成仍在（共 %d 条）" % len(CORES), same == len(CORES), same)
chk("不编数字", bad_num == 0, bad_num)

print("3) 开关")
ramble.ENABLED = False
chk("RAMBLE=0 原样返回", ramble.expand("我不想去了。", "", E(), "") == "我不想去了。")
ramble.ENABLED = True

print("4) 倒装（常规态 20 轮）")
rnd = __import__("random").Random(11)
inv, invalid = 0, 0
for i in range(20):
    eng = E(T=rnd.randint(10, 40), K=60, f=0.3)
    t = ramble.expand("这天气挺好。", "x", eng, "随便")
    if any(s in t for s in ("挺好这天气", "好这天气挺")):
        inv += 1
    for s in sentences(t):
        if len(s.strip("。")) < 2:
            invalid += 1
chk("倒装 ≥ 4/20（q_i 驱动）", inv >= 4, inv)
chk("非法倒装 0", invalid == 0, invalid)

print("5) 严肃态（10 轮）")
bad_s = 0
for i in range(10):
    eng = E(T=60, K=50, f=0.2, r=8)
    t = ramble.expand("我不是不想去，是去了也不知道说什么。", "x", eng, "你到底什么意思")
    ss = sentences(t)
    if any(is_branch(s) for s in ss) or len(ss) > 5:
        bad_s += 1
chk("严肃态不跑题、≤5 句", bad_s == 0, bad_s)

print("6) 紧态（10 轮）")
short_ok, rep_ok, long_bad = 0, 0, 0
for i in range(10):
    eng = E(T=92, K=40, f=0.5, r=40)
    t = ramble.expand("你别碰我。我没事。", "x", eng, "你怎么了")
    ss = sentences(t)
    if sum(1 for s in ss if len(s.strip("。")) <= 6) / max(1, len(ss)) >= 0.6:
        short_ok += 1
    if any(s[:2] == s[:1] * 2 for s in ss):
        rep_ok += 1
    if len("".join(ss)) > 60 and len(ss) >= 3:
        long_bad += 1
chk("紧态短句 ≥ 6/10", short_ok >= 6, short_ok)
chk("紧态词内重复 ≥ 6/10", rep_ok >= 6, rep_ok)
chk("紧态无长论述", long_bad == 0, long_bad)

print("\n通过 %d 项，失败 %d 项" % (len(ok), len(bad)))
assert not bad, bad
