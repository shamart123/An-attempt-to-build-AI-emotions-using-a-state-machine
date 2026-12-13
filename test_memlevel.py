# -*- coding: utf-8 -*-
"""记忆取用层：五档压缩进注入块；加固与纠正走 Memory 生效（按 2026-12-11 现行契约）。"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng.memory import Memory
from chunfeng import memview

ok, bad = [], []
def chk(n, c, extra=""):
    (ok if c else bad).append(n)
    print(("  [OK] " if c else "  [FAIL] ") + n + " " + str(extra)[:80])

class M:
    def __call__(self, sp, msgs, temp=0.3):
        src = msgs[0]["content"]; n = 30
        for tok in sp.replace("，"," ").replace("。"," ").split():
            if tok.isdigit(): n = int(tok); break
        return src[:n]

d = tempfile.mkdtemp(); m = Memory(os.path.join(d, "m.json"))
m.remember("他答应十点回来，还说会带一份热汤", intensity=1.0)
e = m.items[0]; e["t0_v"] = 0.0
H = 1.0
blk8 = m.injection("", now=1.0, model=M(), mood=(0.1,0.2,30.0), now_v=8*H)
chk("8h 有注入", "【你记得的事】" in blk8 and len(blk8) > 10, blk8[:40])
blk20 = m.injection("", now=1.0, model=M(), mood=(0.1,0.2,30.0), now_v=20*H)
chk("20h 已进第 3 档", len(blk20) > 0 and memview.level_of(20) == 3, blk20[:40])
chk("档位 26h=L3", memview.level_of(26) == 3)
chk("档位 49h=L4", memview.level_of(49) == 4)
e["forged"] = "他答应十点回来，还说会带一份热汤，我记性好着呢"
m.last_used = [e["id"]]
n = m.reinforce_reply("嗯……" + e["forged"])
chk("复述加固 +0.05", n == 1 and float(e.get("solid") or 0) > 0, n)
n2 = m.correct("不对，我说的是十点回来，还带热汤")
chk("纠正清掉补造", n2 == 1 and not e.get("forged"), n2)
print("\n通过 %d 项，失败 %d 项" % (len(ok), len(bad)))
assert not bad
