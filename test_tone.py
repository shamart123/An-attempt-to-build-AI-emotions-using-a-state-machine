# -*- coding: utf-8 -*-
"""语气样例注入自检：只在提示词里给“怎么说”，不给禁令；样例不超过 2 条。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng import prompts
from chunfeng.engine import Loop

ok, bad = [], []


def chk(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(("  [OK] " if cond else "  [FAIL] ") + name + " " + str(extra)[:80])


e = Loop()
txt = prompts.situation(e)
chk("有【说话样例】", "【说话样例】" in txt)
chk("有【用词】规则", "【用词】" in txt and "五句里最多一次" in txt)

line = [x for x in txt.split("\n") if x.startswith("【说话样例】")]
cnt = 0
if line:
    i = txt.index("【说话样例】")
    tail = txt[i:].split("\n")
    cnt = len([x for x in tail[1:4] if x.strip() and not x.startswith("【")])
chk("样例 ≤ 2 条", 1 <= cnt <= 2, cnt)

# 三种格子都要能拿到样例（冷/火/着）
seen = []
for name in ("冷淡推开", "有底火", "被点着"):
    got = prompts.samples_for(name)
    seen.append(bool(got))
chk("三种格子都有样例", all(seen), seen)

# 不出现禁词式写法（"不许说"/"禁止说"/"不要说"）
banned = [w for w in ("不许说", "禁止说", "不要说", "禁用词") if w in txt]
chk("没有禁词式指令", not banned, banned)

print("\n通过 %d 项，失败 %d 项" % (len(ok), len(bad)))
assert not bad, bad
