"""关系档案 / 可改标准：翻篇不只靠道歉。"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng.pact import Pact, capture, capture_his   # noqa: E402


class _E:
    def __init__(self, t=10.0, severe_wall=0.0):
        self.t = t
        self.severe_wall = severe_wall


class _E2:
    """可手动摆位置的引擎替身：t 是虚拟钟小时。"""
    def __init__(self, t=0.0, severe_wall=0.0, last_refuse_t=-999.0):
        self.t = t
        self.severe_wall = severe_wall
        self.last_refuse_t = last_refuse_t


class TestPact(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = Pact(os.path.join(self.dir, "p.json"))

    def test_add_and_brief(self):
        self.p.add("约定", "他拿我的过去开玩笑，我说重话", None, "她", "原话")
        b = self.p.brief()
        self.assertIn("他拿我的过去开玩笑", b)
        self.assertLessEqual(len(b), 160)

    def test_repair_ok_needs_kw_and_idle(self):
        # 翻篇条件：他不再提那件事，且过 24 小时
        self.p.add("约定", "不提那件事过一夜就算翻篇", {"kw": ["不提了", "过去了"], "idle_h": 24})
        e = _E(t=100.0, severe_wall=time.time() - 3600)
        ok, rule = self.p.repair_ok(e, "那事不提了，睡吧")
        self.assertFalse(ok)                      # 才 1 小时
        e2 = _E(t=100.0, severe_wall=time.time() - 25 * 3600)
        ok2, rule2 = self.p.repair_ok(e2, "那事不提了，睡吧")
        self.assertTrue(ok2)
        self.assertIn("翻篇", str(rule2.get("text")))

    def test_repair_ok_no_kw_no_effect(self):
        self.p.add("约定", "不提那件事就算翻篇", {"kw": ["不提了"], "idle_h": 0})
        e = _E(t=1.0)
        ok, _ = self.p.repair_ok(e, "今天好累")
        self.assertFalse(ok)
        ok2, _ = self.p.repair_ok(e, "行吧，我不提了")
        self.assertTrue(ok2)

    def test_drop_and_rule(self):
        self.p.add("约定", "第一条", None)
        self.p.add("约定", "第二条", None)
        self.assertEqual(self.p.drop("第一条"), 1)
        self.assertEqual(len(self.p.rules()), 1)
        self.p.set_rule("越界", "滚开不算重")
        self.assertIn("越界", self.p.doc["尺子"])

    def test_persist_and_reload(self):
        self.p.add("约定", "夜里两点后不回长消息", {"kw": ["两点"]})
        p2 = Pact(self.p.path)
        self.assertEqual(len(p2.rules()), 1)
        self.assertEqual(p2.rules()[0]["text"], "夜里两点后不回长消息")

    # ---- 审查指出的 5 处 ----
    def test_idle_without_severe_falls_back_NotZero(self):
        """没有严重干预时，idle_h 不能退化成 t-t=0；应从会话起点算。"""
        self.p.add("约定", "不提那事过一天算翻篇", {"kw": ["不提了"], "idle_h": 24, "type": "forgive"})
        ok, _ = self.p.repair_ok(_E2(t=10.0), "不提了")
        self.assertFalse(ok)                     # 会话才 10 小时
        ok2, _ = self.p.repair_ok(_E2(t=30.0), "不提了")
        self.assertTrue(ok2)                     # 30 小时，够 24

    def test_idle_uses_last_refuse_anchor(self):
        self.p.add("约定", "那次之后一天别再提", {"kw": ["不提了"], "idle_h": 24, "type": "forgive"})
        ok, _ = self.p.repair_ok(_E2(t=30.0, last_refuse_t=20.0), "不提了")
        self.assertFalse(ok)                     # 只过了 10 小时
        ok2, _ = self.p.repair_ok(_E2(t=50.0, last_refuse_t=20.0), "不提了")
        self.assertTrue(ok2)

    def test_conflict_index_is_positional(self):
        """第 2 条命中时，要标第 2 条，不能回查成第 1 条。"""
        self.p.add("约定", "这事翻篇", {"kw": ["翻篇"]})
        self.p.add("约定", "那事翻篇", {"kw": ["翻篇"]})
        self.assertIn("第 1 条", self.p.conflict("翻篇吧"))
        self.p.drop("这事翻篇")
        self.assertIn("第 1 条", self.p.conflict("翻篇吧"))   # 删掉后重新编号

    def test_conflict_uses_structured_forgive(self):
        self.p.add("约定", "这事算了", {"kw": ["算了"], "type": "forgive"})
        self.assertIn("第 1 条", self.p.conflict("算了"))
        self.assertEqual(self.p.conflict("今天吃什么"), "")

    def test_brief_has_no_hard_cut(self):
        self.p.add("约定", "一" * 30, None)
        self.p.add("约定", "二" * 30, None)
        self.p.add("约定", "三" * 30, None)
        b = self.p.brief()
        self.assertTrue(b.endswith("不要按通用规矩。"))
        self.assertIn("三" * 30, b)

    def test_capture_throttled(self):
        payload = '[{"text":"以后十二点前回家","kw":["十二点"]}]'
        ask = lambda s, m, t=0.1: payload                       # noqa: E731
        first = capture(self.p, "他：在", "她：以后十二点前回家", ask)
        second = capture(self.p, "他：在", "她：以后十二点前回家", ask)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])            # 60 秒内只抽一次


class TestCapture(unittest.TestCase):
    """她自己在对话里定规矩：只在"以后/下次"这种句子上抽，抽到就写。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = Pact(os.path.join(self.dir, "p.json"))

    def _ask(self, payload):
        def ask(system, messages, temp=0.1):
            return payload
        return ask

    def test_no_trigger_no_call(self):
        called = []

        def ask(system, messages, temp=0.1):
            called.append(1)
            return "[]"

        self.assertEqual(capture(self.p, "他：随便聊聊", "她：今天真累", ask), [])
        self.assertEqual(called, [])          # 没触发词，连调用都不发
        self.assertEqual(self.p.rules(), [])

    def test_capture_writes_entry(self):
        payload = '[{"text":"以后过了十二点就别发消息","kw":["十二点"],"idle_h":0}]'
        out = capture(self.p, "他：我今晚加班", "她：以后过了十二点就别发消息，我不会回", self._ask(payload))
        self.assertEqual(len(out), 1)
        rules = self.p.rules()
        self.assertIn("十二点", rules[0]["text"])
        self.assertEqual(rules[0]["by"], "她")
        self.assertTrue(rules[0]["quote"])

    def test_capture_dedupes_and_tolerates_bad_json(self):
        payload = '[{"text":"以后过了十二点就别发消息","kw":["十二点"]}]'
        capture(self.p, "他：在", "她：以后过了十二点就别发消息", self._ask(payload))
        again = capture(self.p, "他：在", "她：以后过了十二点就别发消息", self._ask(payload))
        self.assertEqual(again, [])            # 同一句只收一次
        bad = capture(self.p, "他：在", "她：下次别这样", self._ask("不是 JSON"))
        self.assertEqual(bad, [])


class TestMutual(unittest.TestCase):
    """相互磨合：他也能立规矩，翻篇要两边都点头，让步要记账。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = Pact(os.path.join(self.dir, "p.json"))
        c = _E2(t=100.0)
        self.c = c
        self.now = 1000.0

    def _ask(self, payload):
        return lambda system, messages, temp=0.1: payload

    def test_capture_his_writes_by_his(self):
        payload = '[{"text":"以后吵架别翻旧账","kw":["旧账"]}]'
        out = capture_his(self.p, "以后吵架别翻旧账", self._ask(payload))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["by"], "他")
        again = capture_his(self.p, "以后吵架别翻旧账", self._ask(payload))
        self.assertEqual(again, [])            # 同一句 + 冷却

    def test_capture_his_no_trigger(self):
        called = []
        self.assertEqual(capture_his(self.p, "今天真累",
                                     lambda s, m, t=0.1: called.append(1) or "[]"), [])
        self.assertEqual(called, [])

    def test_repair_needs_both_sides(self):
        self.p.add("约定", "道歉就翻篇", {"kw": ["对不起"], "type": "forgive"}, by="她")
        self.p.add("约定", "他说算了才翻篇", {"kw": ["这次算了"], "type": "forgive"}, by="他")
        ok, _ = self.p.repair_ok(self.c, "对不起，这次算了", self.now)
        self.assertTrue(ok)
        ok2, _ = self.p.repair_ok(self.c, "对不起", self.now)
        self.assertFalse(ok2)                  # 只他道歉，她没松口 -> 不算

    def test_yield_recorded_and_conflict_quotes_it(self):
        self.p.add("约定", "道歉就翻篇", {"kw": ["对不起"], "type": "forgive"}, by="她")
        self.p.add("约定", "他说算了才翻篇", {"kw": ["这次算了"], "type": "forgive"}, by="他")
        self.p.repair_ok(self.c, "对不起，这次算了", self.now)
        last = self.p.doc["让步"][-1]
        self.assertEqual(last["by"], "双方")
        self.assertTrue(last["day"])
        msg = self.p.conflict("这次算了？")
        self.assertIn("上次是双方先松的口", msg)

    def test_one_sided_rules_still_work(self):
        self.p.add("约定", "道歉就翻篇", {"kw": ["对不起"], "type": "forgive"}, by="她")
        ok, _ = self.p.repair_ok(self.c, "对不起", self.now)
        self.assertTrue(ok)                    # 他还没立规矩时，不该被她单边卡死
        self.assertEqual(self.p.doc["让步"][-1]["by"], "他")  # 他道歉=他松口

    def test_failed_yield_is_recorded_and_nudged(self):
        """他低了头、她没接住：这一笔也要记，下次提醒"轮到她了"。"""
        self.p.add("约定", "道歉就翻篇", {"kw": ["对不起"], "type": "forgive"}, by="她")
        self.p.add("约定", "他说算了才翻篇", {"kw": ["这次算了"], "type": "forgive"}, by="他")
        ok, _ = self.p.repair_ok(self.c, "对不起", self.now)
        self.assertFalse(ok)
        tail = self.p.doc["让步"][-1]
        self.assertEqual((tail["by"], tail["status"]), ("他", "未被接住"))
        self.assertIn("轮到她了", self.p.conflict("这次算了？"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
