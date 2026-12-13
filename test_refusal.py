# -*- coding: utf-8 -*-
"""拒绝的四条验收：跨会话记得住、同一件事更硬、道歉真消气、台词没数字。"""
import io
import json
import os
import sys
import tempfile

ROOT = r"C:\Users\32149\.dsh\surfcore\state\bili-agents"
sys.path.insert(0, ROOT)

from chunfeng.engine import Loop          # noqa: E402
from chunfeng.prompts import refusal_line  # noqa: E402
from chunfeng.session import SessionStore  # noqa: E402
from chunfeng.state import STATE_KEYS      # noqa: E402

FAIL = []


def ok(cond, name):
    print(("  PASS  " if cond else "  FAIL  ") + name)
    if not cond:
        FAIL.append(name)


def fresh():
    e = Loop()
    e.t = 20.0
    e.K = 45.0
    return e


def main() -> int:
    print("1) 拒绝之后，台词里能说出「是哪件事」")
    e = fresh()
    e.settle([{"type": "越界", "degree": 0.7, "evidence": "脱了快点", "evidence_ok": True}],
             consent="no", obj="脱衣服")
    line = refusal_line(e)
    print("   →", line)
    ok("脱衣服" in line, "记住事项")
    ok(not any(ch.isdigit() for ch in line), "台词里没有数字")
    ok(e.last_refuse_obj == "脱衣服", "字段落到了 last_refuse_obj")

    print("2) 同一件事半小时内再提，门槛更高")
    e2 = fresh()
    base = e2.gate_eff()
    e2.settle([{"type": "越界", "degree": 0.7, "evidence": "脱了快点", "evidence_ok": True}],
              consent="no", obj="脱衣服")
    ok(e2.gate_eff() > base, "拒绝后门槛上升（%.2f → %.2f）" % (base, e2.gate_eff()))

    print("3) 道歉真的消气")
    e3 = fresh()
    e3.settle([{"type": "越界", "degree": 0.8, "evidence": "不管你想不想", "evidence_ok": True}],
              consent="no", obj="硬来")
    e3.resentment = 8.0
    e3.repair_need = 1
    before = (e3.resentment, e3.inertia, e3.said_no)
    e3.settle([{"type": "修复", "degree": 0.8, "evidence": "对不起", "evidence_ok": True}], consent="")
    after = (e3.resentment, e3.inertia, e3.said_no)
    print("   前 %s → 后 %s" % (before, after))
    ok(after[0] < before[0], "气账减半")
    ok(after[1] < before[1], "余震下降")
    ok(after[2] is False, "松口（said_no=False）")
    ok(e3.last_refuse_obj == "", "事项清掉")
    ok("松了半格" in refusal_line(e3) or refusal_line(e3) == "", "道歉回执能出现（或已无账）")

    print("4) 关掉再打开，账还在")
    tmp = tempfile.mkdtemp(prefix="cf_refusal_")
    store = SessionStore(tmp)
    e4 = fresh()
    e4.settle([{"type": "越界", "degree": 0.7, "evidence": "脱了快点", "evidence_ok": True}],
              consent="no", obj="脱衣服")
    store.save("测试", e4, [{"role": "user", "content": "hi"}])
    e5, _ = store.restore_engine("测试")
    line5 = refusal_line(e5)
    print("   重载后 →", line5)
    ok("脱衣服" in line5, "跨会话还记得那件事")
    ok("last_repair_t" in STATE_KEYS, "last_repair_t 在持久化字段里")

    print()
    if FAIL:
        print("失败 %d 条：%s" % (len(FAIL), "；".join(FAIL)))
        return 1
    print("四条全过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
