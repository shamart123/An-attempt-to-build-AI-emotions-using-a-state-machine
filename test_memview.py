# -*- coding: utf-8 -*-
"""五档取用层：档位边界、越久越短、18h 后走补造三出口、重复调用不再补。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng import memview as mv

ok, bad = [], []
def chk(n, c, extra=""):
    (ok if c else bad).append(n)
    print(("  [OK] " if c else "  [FAIL] ") + n + " " + str(extra)[:70])

class M:
    def __init__(self): self.calls = 0
    def __call__(self, sp, msgs, temp=0.3):
        self.calls += 1
        src = msgs[0]["content"]; n = 30
        for t in sp.split():
            if t.isdigit(): n = int(t); break
        return src[:n]

H = 1.0
print("1) 档位")
chk("0h→L0", mv.level_of(0) == 0)
chk("7h→L1", mv.level_of(7) == 1)
chk("13h→L2", mv.level_of(13) == 2)
chk("20h→L3", mv.level_of(20) == 3)
chk("49h→L4", mv.level_of(49) == 4)

print("2) 越久越短")
m = M(); e = {"what": "他答应十点回来，还说要带一份热汤", "t0_v": 0.0}
t1, _ = mv.view(e, 8 * H, m);  chk("L1 ≤30字", len(t1) <= 30, t1)
t2, _ = mv.view(e, 13 * H, m); chk("L2 短或出口", len(t2) <= 14 or e.get("outlet") == "forge", t2)

print("3) 18h 后三出口")
e2 = {"what": "他答应十点回来，还说要带一份热汤", "t0_v": 0.0}
t3, tag3 = mv.view(e2, 20 * H, m)
def _ok19(t): return ("记性好着呢" in t) or ("记不清" in t) or ("想不起" in t) or ("模糊" in t) or (not t)
chk("20h 走某条出口", _ok19(t3) or len(t3) <= 12, t3[:40])
chk("出口带标记", bool(tag3) or "记性好着呢" in t3, tag3)

print("4) 第二次不再补")
calls0 = m.calls
_ = mv.view(e2, 20 * H, m)
chk("同一条不重复补", m.calls == calls0, "%d->%d" % (calls0, m.calls))

print("\n通过 %d 项，失败 %d 项" % (len(ok), len(bad)))
assert not bad
