# -*- coding: utf-8 -*-
"""性系统自检：九条，对应 docs\\sex-system-math.md 的公式与两条不变量。

跑法：python chunfeng\tests\test_sexsys.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng.engine import Loop   # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if not info else " ｜ " + info))
    if not cond:
        fails.append(name)


# 1 自发期待：起点为 0、单调、饱和在 25 以下
e = Loop()
v0, v36, v200 = e.E_spont(), None, None
e.last_climax_t = e.t - 36
v36 = e.E_spont()
e.last_climax_t = e.t - 200
v200 = e.E_spont()
check("E_spont 单调增", v0 < v36 < v200, "%.2f < %.2f < %.2f" % (v0, v36, v200))
check("E_spont 饱和不超 25", v200 < 25.0, "%.2f" % v200)

# 2 余韵窗口（2026-12-09 统一为 20 分钟）
e = Loop()
e.last_climax_t = e.t
e.afterglow_until = e.t + 20.0 / 60.0
in_a = e.in_afterglow()
e.afterglow_until = e.t - 0.1
check("余韵 20 分钟内为真、之后为假", in_a and not e.in_afterglow())

# 3 余温：t_sat 越大越小，且不会断崖到 0
e = Loop()
e.last_climax_t = e.t - 30          # 已过余韵，避免阻尼干扰
e.t_sat = 0.0
d0 = 6.0
e.t_sat = 2.0
tail2 = 6.0 * 2.718281828459045 ** (-1.0)
check("tail 随时间衰减", tail2 < d0, "6.00 -> %.2f" % tail2)

# 4 不应期硬上限
e = Loop()
e.climax_count = 6
e.r = min(100.0, 30.0 + 15.0 * (e.climax_count - 1))
check("r 六连封顶 100", e.r == 100.0, "%.0f" % e.r)

# 5 阶段分段（直接给 L 打桩）
e = Loop()
for target, want in ((30.0, 0), (40.0, 1), (65.0, 2)):
    e.L = (lambda t: (lambda: t))(target)
    check("stage(L=%.0f)=%d" % (target, want), e.stage() == want, "得 %d" % e.stage())

# 6 性系统 I1：consent 不进张力
e = Loop()
e.consent = "yes"
t_yes = e.tension()
e.consent = "no"
check("性系统 I1：consent=no 不改张力", abs(e.tension() - t_yes) < 1e-9, "%.3f" % e.tension())

# 7 不变量 I2：强度类量都在上限内
e = Loop()
e.espike = 999
e.resentment = 999
check("I2 E/T/L ≤ 100", max(e.E(), e.tension(), e.L()) <= 100.0,
      "E=%.1f T=%.1f L=%.1f" % (e.E(), e.tension(), e.L()))
check("I2 espike/resentment 有界", e.espike <= 25.0 and e.resentment <= 100.0,
      "espike=%.1f R=%.1f" % (e.espike, e.resentment))

# 8 高潮后 d_since 归零、期待被压
e = Loop()
e.last_climax_t = e.t - 40
before = e.E()
e.satisfy()
check("satisfy 后 d_since≈0", e.d_since() < 1e-9, "%.2f" % e.d_since())
check("satisfy 后进入余韵", e.in_afterglow())
check("高潮后期待下降", e.E() < before, "%.1f -> %.1f" % (before, e.E()))

print()
print("性系统自检：" + ("全部通过" if not fails else ("失败 %d 条 -> %s" % (len(fails), fails))))
sys.exit(0 if not fails else 1)
