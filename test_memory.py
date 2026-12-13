# -*- coding: utf-8 -*-
"""记忆系统自检：只测纯函数与模型抽条目的解析，不联外网。

跑：python -m chunfeng.tests.test_memory
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng.memory import (Memory, FAINT, MAX_BLOCK_CHARS, HOT_HOURS,
                             extract_with_model, _clip)

H = 3600.0
T = 1_760_000_000.0
PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok  " if cond else "  FAIL") + "  " + name + ("   " + detail if detail else ""))
    if not cond:                     # 断言失败必须让跑测器记成 failed，不能只打印
        raise AssertionError(name + (("  " + detail) if detail else ""))


def t1_decay():
    m = Memory()
    m.remember("他说要带我去看海", intensity=1.0, ts=T)
    e = m.items[0]
    ok("0 小时记得满分", abs(m.retain(e, T) - 1.0) < 1e-6)
    v18 = m.retain(e, T + 18 * H)
    ok("18 小时后还剩两成左右", 0.20 < v18 < 0.25, "%.3f" % v18)
    v72 = m.retain(e, T + 72 * H)
    ok("72 小时后几乎归零但不为负", 0 < v72 < 0.01, "%.4f" % v72)


def t2_intensity():
    m = Memory()
    light = m.remember("他随口说今天很冷", intensity=0.4, ts=T)
    heavy = m.remember("他说我这人没意思", intensity=0.9, ts=T)
    l18, h18 = m.retain(light, T + 18 * H), m.retain(heavy, T + 18 * H)
    ok("同样 18 小时，重的事更清楚", h18 > l18 * 2, "轻 %.3f 重 %.3f" % (l18, h18))


def t3_open():
    m = Memory()
    m.remember("他答应过讲那件事，后来没讲", intensity=0.6, open_=True,
               kind="promise", ts=T)
    e = m.items[0]
    ok("没完的事不按 12h 衰减", m.retain(e, T + 48 * H) > 0.5)
    ok("没提示时不会自己冒出来", m.injection("", T + 5 * H) == "")
    got = m.injection("你上次说要讲的那件事", T + 5 * H)
    ok("被提示到就浮上来", "讲那件事" in got, got.replace("\n", " / "))


def t4_cue():
    m = Memory()
    m.remember("他答应带我去看海", intensity=0.5, ts=T)
    e = m.items[0]
    before = m.retain(e, T + 24 * H)
    m.recall("你还记得看海那事吗", T + 24 * H)
    after = m.retain(e, T + 24 * H)
    ok("想起一次会加深（hits+1）", e["hits"] == 1 and e["last_hit"] > 0)
    ok("加深体现在留存上", after > before, "%.3f → %.3f" % (before, after))


def t5_budget():
    m = Memory()
    for i in range(6):
        m.remember("第五件事是他说他会回来找我" + str(i), intensity=0.8, ts=T)
    block = m.injection("", T + 1 * H)
    lines = [l for l in block.splitlines() if l.startswith("- ")]
    ok("最多只注入 3 条", len(lines) <= 3, "%d 条" % len(lines))
    ok("整段不超过 320 字", len(block) <= MAX_BLOCK_CHARS, "%d 字" % len(block))


def t6_faint():
    m = Memory()
    m.remember("他提过一句周末要去外地", intensity=0.8, ts=T)
    block = m.injection("", T + 18 * H)
    ok("淡到一定程度会标明记不清", "记不太清" in block, block.replace("\n", " / "))


def t7_prune():
    """2026-12-10 改：不再按留存删，只在超上限时裁最淡的。"""
    import chunfeng.memory as mm
    old = mm.MAX_ITEMS_KEPT
    mm.MAX_ITEMS_KEPT = 3
    try:
        m = Memory()
        base = {"at": T - 240 * H, "valence": 0, "kind": "", "quote": "",
                "hits": 0, "last_hit": 0}
        m.items = [
            dict(base, id="a", what="普通旧事", intensity=0.2, open=False),
            dict(base, id="b", what="被反复想起来的", intensity=0.2, open=False, hits=3),
            dict(base, id="c", what="没完的事", intensity=0.9, open=True, kind="promise"),
            dict(base, id="d", what="普通旧事二", intensity=0.2, open=False),
        ]
        m.seen = {e["id"] for e in m.items}
        n = m.prune(T)
        names = [e["what"] for e in m.items]
        ok("超上限时只裁最淡的，留下没完的与被想起来的",
           n == 1 and "没完的事" in names and "被反复想起来的" in names, str(names))
        m2 = Memory()
        m2.remember("普通旧事三", intensity=0.2, ts=T - 240 * H)
        ok("淡而不删：普通旧事 240 小时后仍留着（只是读不出来）",
           len(m2.items) == 1 and m2.retain(m2.items[0], T) < 0.01,
           "留存 %.4f" % m2.retain(m2.items[0], T))
    finally:
        mm.MAX_ITEMS_KEPT = old


def t8_hot():
    m = Memory()
    m.add_hot("他", "今天聊了三小时", ts=T - 40 * H)
    m.add_hot("她", "嗯", ts=T - 1 * H)
    ok("热层只留最近 18 小时", len(m.hot) == 1, "%d 条" % len(m.hot))


def t9_extract():
    def fake(system, messages, temperature):
        assert "值得她记住" in system
        return json.dumps({"save": True, "what": "他答应周末带她去看海",
                           "intensity": 0.7, "valence": 0.6, "open": True,
                           "kind": "promise", "quote": "周末带你去"}, ensure_ascii=False)

    got = extract_with_model("周末带你去", "（记下了）", fake)
    ok("模型抽到的条目能解析", got and got["what"] and got["open"] and got["kind"] == "promise", str(got))
    got2 = extract_with_model("嗯", "嗯", lambda *a, **k: '{"save": false}')
    ok("不值得记时返回空", got2 is None)
    got3 = extract_with_model("随便说两句", "哦", lambda *a, **k: "垃圾")
    ok("模型乱答不崩", got3 is None)


def t10_persist():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mem_test.json")
    if os.path.exists(p):
        os.remove(p)
    m = Memory(p)
    m.remember("他会记住这句", intensity=0.8, open_=True, kind="promise",
               quote="记着这句", ts=T)
    m.add_hot("他", "一句话", ts=T)
    m.save()
    raw = open(p, encoding="utf-8").read()
    ok("存盘是人能读的中文格式",
       "条目" in raw and "他会记住这句" in raw and "没完" in raw
       and ("2025-" in raw or "2026-" in raw), raw[:1] and "字段齐")

    m2 = Memory(p)
    ok("读回条目与热层", len(m2.items) == 1 and len(m2.hot) == 1)

    # 手动删光条目：不重启服务也要立刻生效
    doc = json.load(open(p, encoding="utf-8"))
    doc["条目"] = []
    with open(p, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.utime(p, (time.time() + 2, time.time() + 2))    # 模拟"刚被手改过"
    ok("手改文件后立刻生效（不用重启）",
       m2.injection("", T + 1000) == "" and len(m2.items) == 0)
    os.remove(p)


def t11_faint_deep():
    """淡到近乎零也要留着：被话勾起来时能说"好像提过"，而不是查不到。"""
    m = Memory()
    m.remember("他提过一句要去看海", intensity=0.5, ts=T)
    block = m.injection("你上次说的看海", T + 40 * H)
    ok("淡到近乎零、被勾起时带“几乎想不起来”",
       "几乎想不起来" in block, block.replace("\n", " / "))
    ok("久到彻底消失就不再进注入", m.injection("你上次说的看海", T + 240 * H) == "", "240h")


def t30_bridge_checked_persists():
    import os, tempfile
    from chunfeng.memory import Memory
    d = tempfile.mkdtemp()
    path = os.path.join(d, "m.json")
    t = time.time()
    m = Memory(path=path)
    m.remember("他说过那天风很大", intensity=0.5, ts=t - 14 * H)
    m.save()

    calls = {"n": 0}

    def fake(system, msgs):
        calls["n"] += 1
        return "今天天气不错"          # 与原文零重合，必被防编校验拒

    m2 = Memory(path=path)
    m2.injection("风", t, model=fake)
    m2.save()
    ok("补一次失败后写盘", calls["n"] == 1, "calls=%d" % calls["n"])
    e = m2.items[0]
    ok("失败也算试过", e.get("bridge_checked") is True, str(e.get("bridge_checked")))
    ok("没补出东西就留空", not e.get("version"), repr(e.get("version")))

    m3 = Memory(path=path)
    m3.injection("风", t, model=fake)
    ok("重启后不再重试", calls["n"] == 1, "calls=%d" % calls["n"])


def t31_engine_layering():
    from chunfeng.engine import Loop
    e = Loop()
    e.K, e.T = 40.0, 55.0
    before = (e.T, e.K, e.hard_stop, getattr(e, "gate_eff", 1.0))
    got = e.apply_mood_hint({"C": 0.5, "O": -0.5})       # 超限，应被夹到 0.06
    after = (e.T, e.K, e.hard_stop, getattr(e, "gate_eff", 1.0))
    ok("只动 C/O，不动 T/K/门槛", before == after, "%s -> %s" % (before, after))
    ok("单轮夹到 0.06", abs(got["C"]) <= 0.06 + 1e-9 and abs(got["O"]) <= 0.06 + 1e-9, str(got))

    e2 = Loop()
    e2.hard_stop = True
    c0 = e2.C
    got2 = e2.apply_mood_hint({"C": 0.05})
    ok("硬停期不采纳", got2 == {"C": 0.0, "O": 0.0} and abs(e2.C - c0) < 1e-12, str(got2))

    from chunfeng.memory import Memory
    m = Memory()
    m.remember("他骂了她", intensity=0.8, valence=0.0, ts=time.time())
    ok("valence=0 不摆动", m._pulse([{"e": m.items[0], "score": 1.0}], time.time()) == {"O": 0.0, "C": 0.0}, "pulse")


def t32_mood_hint_not_repeated():
    """上一轮留下的摆动，这一轮必须先清零，不许再叠一次。"""
    t = time.time()
    m = Memory()                       # 空记忆：这轮什么都召不回来
    m.last_pulse = {"C": 0.05, "O": -0.04}   # 模拟上一轮留下的残留
    blk = m.injection("今天天气还行", t)
    ok("没东西可提就返回空块", blk == "", repr(blk))
    cold = dict(m.mood_hint)
    ok("没召回时摆动归零", cold == {"C": 0.0, "O": 0.0}, str(cold))

    m2 = Memory()                      # 有召回时摆动照常生成
    m2.remember("他说要带我去看海", intensity=0.6, valence=-0.8, ts=t)
    blk2 = m2.injection("看海", t)
    hot = dict(m2.mood_hint)
    ok("召回时照常生成注入块", bool(blk2), blk2[:20])
    ok("召回时有摆动", hot["C"] > 0 or hot["O"] > 0, str(hot))


def t33_save_respects_manual_edit():
    """手改过文件后第一次 save：不能拿自动结账把人的改动盖掉。"""
    import json, os, tempfile
    d = tempfile.mkdtemp()
    path = os.path.join(d, "m.json")
    m = Memory(path=path)
    m.save()
    now = time.time()
    doc = {
        "_说明": "手改",
        "条目": [{
            "事": "他答应过三天后再说那件事", "id": "x1",
            "总结": "", "时间": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 20 * 86400)), "强度": 0.6,
            "心情": 0.0, "没完": True, "手动锁定": False, "类型": "promise",
            "了结": "", "了结时间": "", "他的话": "", "相关": [],
            "补": False, "补试过": False, "版本": "", "想起过": 0, "上次想起": "",
        }],
        "推断": [],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)

    m.save()                     # 同一个实例：不经过 recall/unresolved，也不能自动结账
    ok("超期 open 没被自动关掉", m.items[0]["open"] is True, str(m.items[0]["open"]))
    ok("被标成手动锁定", m.items[0].get("locked") is True, str(m.items[0].get("locked")))

    saved = json.load(open(path, encoding="utf-8"))
    ok("写回文件也还是没完", saved["条目"][0]["没完"] is True, str(saved["条目"][0]["没完"]))


def t34_grounded_short():
    from chunfeng.memory import _grounded
    ok("两个字全命中就过", _grounded("看海", "他说周末带我去看海"), "看海")
    ok("两个字只中一个不过", _grounded("看海", "他说周末带我去爬山") is False, "爬山")
    ok("三字条目按自身长度判", _grounded("去看海", "周末带你去看海吧") is True, "去看海")


def t35_intensity_floor():
    """模型给 intensity=0 时不能原样存：0 强度等于永不召回。"""
    from chunfeng.memory import extract_with_model

    def fake(system, msgs, temp=0.1):
        return '{"save":true,"what":"他说要带我去看海","intensity":0,"valence":0}'

    got = extract_with_model("我说要带她去看海", "行啊，周末去看海", fake)
    ok("强度 0 被抬到下限", got and got["intensity"] >= 0.05, str(got and got["intensity"]))

    m = Memory()
    m.remember("他说要带我去看海", intensity=got["intensity"], ts=time.time())
    ok("抬过下限的条目能被召回", bool(m.recall("看海", time.time() + 3600)), "recall")


def t36_link_window_abs():
    m = Memory()
    now = time.time()
    old = m.remember("他说周末带我去看海", intensity=0.5, ts=now - 20 * 86400)
    m.remember("今天他说工作忙", intensity=0.5, ts=now - 10 * 86400)
    m.remember("刚才他说忙完再聊", intensity=0.5, ts=now)
    rel = m.items[-1].get("related") or []
    ok("20 天前的旧事不进 7 天窗", old["id"] not in rel, str(rel))


def t37_fragment_by_retention():
    """时间越久，字丢得越多；丢处留"…"，不是整句消失。"""
    t = time.time()
    m = Memory()
    m.remember("他说周末要带她去看海，还说要吃海鲜", intensity=1.0, ts=t)
    e = m.items[0]
    fresh = m.injection("看海", t + 60)
    ok("刚发生时不缺字", "…" not in fresh, fresh[-30:])
    old = m.injection("看海", t + 20 * H)          # ratio≈0.19
    ok("放久了开始缺字", "…" in old, old.replace("\n", " / "))
    ok("缺字时带提示", "零碎" in old, old[-20:])


def t38_gone_after_long_time():
    """久到保留度近 0，就不该再出现（彻底想不起来）。"""
    t = time.time()
    m = Memory()
    m.remember("他说周末要带她去看海", intensity=1.0, ts=t)
    ok("240 小时后注入为空", m.injection("看海", t + 240 * H) == "", "240h")
    ok("条目本身没被删", len(m.items) == 1, str(len(m.items)))


def t39_reconstruct_bias():
    """回忆即重写：按当下情绪偏袒自己；编造（新数字/无关字）一律拒。"""
    t = time.time()
    m = Memory()
    m.remember("他说周末带她去看海，后来没去", intensity=1.0, ts=t)

    def good(system, messages, temp=0.4):
        return "他答应了又没来，海也没看成"

    blk = m.injection("看海", t + 20 * H, model=good, mood=(0.3, 0.0, 60.0))
    ok("重写被采纳", bool(m.items[0].get("recon")), repr(m.items[0].get("recon")))
    ok("注入里用的是重写稿", "没来" in blk or "没看成" in blk, blk.replace("\n", " / "))

    m2 = Memory()
    m2.remember("他说周末带她去看海，后来没去", intensity=1.0, ts=t)

    def liar(system, messages, temp=0.4):
        return "他说3号带她去日本看海"

    m2.injection("看海", t + 20 * H, model=liar, mood=(0.3, 0.0, 60.0))
    ok("编造（新数字）被拒", not m2.items[0].get("recon"), repr(m2.items[0].get("recon")))


def main():
    print("记忆系统自检")
    print("① 衰减")
    t1_decay()
    print("② 轻重")
    t2_intensity()
    print("③ 没完的事")
    t3_open()
    print("④ 提示与想起")
    t4_cue()
    print("⑤ 注入预算")
    t5_budget()
    print("⑥ 记不清")
    t6_faint()
    print("⑦ 清理")
    t7_prune()
    print("⑧ 热层")
    t8_hot()
    print("⑨ 模型抽条目")
    t9_extract()
    print("⑩ 存盘")
    t10_persist()
    print("⑪ 淡到近乎零")
    t11_faint_deep()
    print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())


# ---------------- 2026-12-10 审查后补的边界用例 ----------------
def t12_fresh_light():
    """刚发生的轻事不许一出生就标成"记不太清"。"""
    m = Memory()
    m.remember("他今天说想吃面", intensity=0.3, ts=T)
    block = m.injection("", T)
    ok("轻事刚发生时不标记不清",
       ("记不太清" not in block) and ("几乎想不起来" not in block), block.replace("\n", " / "))


def t13_clamp():
    """想起再多次也不许超过 1.0。"""
    m = Memory()
    m.remember("他答应过的那件事", intensity=0.9, ts=T)
    e = m.items[0]
    e["hits"] = 20
    ok("想起 20 次后留存仍被夹在 1.0", m.retain(e, T) <= 1.0 + 1e-9, "%.4f" % m.retain(e, T))


def t14_grounding():
    """模型编出来的事必须被丢掉。"""
    import json as _j
    good = {"save": True, "what": "他答应周末带她去看海", "intensity": 0.6,
            "open": True, "kind": "promise"}
    bad = {"save": True, "what": "他答应带她去北极看极光", "intensity": 0.6,
           "open": True, "kind": "promise"}
    a = extract_with_model("我周末带你去海边吧", "嗯，你说了要带我去的",
                           lambda s, m, t: _j.dumps(good, ensure_ascii=False))
    b = extract_with_model("今天天气不错", "嗯，挺暖和的",
                           lambda s, m, t: _j.dumps(bad, ensure_ascii=False))
    ok("跟原文对得上的留下", a is not None and "看海" in a["what"])
    ok("编出来的被丢掉", b is None, str(b))


def t15_prune_all_open():
    """全是没完的事时，裁剪也不能卡死。"""
    m = Memory()
    for i in range(600):
        m.remember("没完的事第%d件" % i, intensity=0.5, open_=True, ts=T + i)
    ok("600 条全没完也只留 500", len(m.items) <= 500, "剩 %d" % len(m.items))


def t16_unresolved():
    """给目的系统的接口：没完且没淡透的才算数。"""
    m = Memory()
    m.remember("他答应的事还没兑现", intensity=0.8, open_=True, ts=T)
    m.remember("很久以前的一件没完的事", intensity=0.3, open_=True, ts=T - 4000 * H)
    m.remember("早就说完了的事", intensity=0.8, open_=False, ts=T)
    got = [e["what"] for e in m.unresolved(0.2, now=T)]
    ok("只返回没完且还读得出来的那条", got == ["他答应的事还没兑现"], str(got))


def t17_open_age_cap():
    """旧账不删，但过了 14 天不再算"该拿它当话头"。"""
    m = Memory()
    m.remember("十天前答应的事", intensity=0.8, open_=True, ts=T - 10 * 24 * H)
    m.remember("二十天前答应的事", intensity=0.8, open_=True, ts=T - 20 * 24 * H)
    got = [e["what"] for e in m.unresolved(0.2, now=T)]
    ok("14 天内的没完事还在", "十天前答应的事" in got, str(got))
    ok("超 14 天的不再驱动开口", "二十天前答应的事" not in got, str(got))


def t18_auto_close():
    """B 方案：写盘时把超期没完的自动结账，文件里看得见，条目本身不删。"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mem_auto.json")
    for f in (p, p + ".bak-auto"):
        if os.path.exists(f):
            os.remove(f)
    m = Memory(p)
    m.remember("刚答应的事", intensity=0.8, open_=True, kind="promise",
               ts=time.time() - 3600)
    m.save()                                     # 先有文件，备份才有东西可备
    m.remember("很久以前答应的事", intensity=0.8, open_=True, kind="promise",
               ts=time.time() - 20 * 24 * 3600)
    m.save()
    doc = json.load(open(p, encoding="utf-8"))
    old = [e for e in doc["条目"] if e["事"] == "很久以前答应的事"][0]
    new = [e for e in doc["条目"] if e["事"] == "刚答应的事"][0]
    ok("超期的在文件里变成 没完=false", old["没完"] is False, str(old)[:80])
    ok("结账原因写得出来", "自动归档" in old.get("了结", ""), old.get("了结", ""))
    ok("没超期的不动", new["没完"] is True)
    ok("条目还在（没删）", len(doc["条目"]) == 2)
    ok("自动结账前留了备份", os.path.exists(p + ".bak-auto"))
    ok("旧账时间太久，已经想不起来（条目还在文件里）",
       "很久以前" not in m.injection("很久以前答应的事你提过什么", time.time()))
    ok("想不起来的条目仍在文件里", any(e["事"] == "很久以前答应的事" for e in doc["条目"]))


def t19_two_layer():
    """最小单位两层：事 + 总结。原话只当证据，不注入。"""
    import json as _j
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mem_two.json")
    if os.path.exists(p):
        os.remove(p)
    m = Memory(p)
    payload = {"save": True, "what": "他答应周日陪她挑鱼缸",
               "gist": "他答应得挺快，改主意也不是一次两次了",
               "intensity": 0.6, "valence": 0.2, "open": True, "kind": "promise",
               "quote": "周日陪你去挑"}
    it = extract_with_model("周日陪你去挑鱼缸吧", "行吧，反正我也没别的安排",
                            lambda s, m2, t: _j.dumps(payload, ensure_ascii=False))
    ok("抽取带出第二层（总结）", it is not None and "改主意" in it.get("gist", ""), str(it)[:80])
    m.remember(it["what"], intensity=it["intensity"], valence=it["valence"],
               open_=it["open"], kind=it["kind"], quote=it["quote"],
               gist=it["gist"], ts=T)
    m.save()
    e = json.load(open(p, encoding="utf-8"))["条目"][0]
    ok("文件里两层都在", bool(e.get("事")) and bool(e.get("总结")), str(e)[:70])
    ok("原话只当证据，不进注入",
       e.get("他的话") == "周日陪你去挑" and "周日陪你去挑" not in m.injection("挑鱼缸", T))
    ok("注入里发的是事", "挑鱼缸" in m.injection("挑鱼缸", T))
    ok("第二层当调味出现", "她心里" in m.injection("挑鱼缸", T), m.injection("挑鱼缸", T).replace("\n", " / "))


def t20_unresolved_light():
    """目的系统只拿"事"，不拿她的态度（总结/心情）。"""
    m = Memory()
    m.remember("他答应的事还没兑现", intensity=0.8, open_=True,
               gist="他这人说话不太算数", valence=-0.6, ts=T)
    got = m.unresolved(0.2, now=T)
    ok("只返回一条", len(got) == 1, str(got)[:60])
    ok("不带总结", "gist" not in got[0])
    ok("不带心情", "valence" not in got[0])
    ok("带的是事与类型", got[0]["what"].startswith("他答应") and "kind" in got[0])


def t21_manual_lock():
    """手改过的文件不自动结账：保留他的意图，并标"手动锁定"。"""
    import json as _j
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mem_lock.json")
    for f in (p, p + ".bak-auto"):
        if os.path.exists(f):
            os.remove(f)
    m = Memory(p)
    m.remember("二十天前答应的事", intensity=0.8, open_=True, ts=time.time() - 20 * 24 * 3600)
    m.save()                                     # 第一次：自动结账
    doc = _j.load(open(p, encoding="utf-8"))
    ok("第一次写盘就归档了", doc["条目"][0]["没完"] is False)
    doc["条目"][0]["没完"] = True                # 人手改回"还要追"
    doc["条目"][0]["了结"] = ""
    with open(p, "w", encoding="utf-8") as f:
        _j.dump(doc, f, ensure_ascii=False, indent=1)
    os.utime(p, (time.time() + 3, time.time() + 3))
    m.injection("", time.time())                 # 触发重读，记下"这是外部改的"
    m.save()                                     # 这次不许把他改回 true 的又结掉
    doc2 = _j.load(open(p, encoding="utf-8"))
    ok("手改的 没完=true 被保留", doc2["条目"][0]["没完"] is True, str(doc2["条目"][0])[:80])
    ok("并标成手动锁定", doc2["条目"][0].get("手动锁定") is True)
    m.save()
    doc3 = _j.load(open(p, encoding="utf-8"))
    ok("锁定之后再写盘也不会被结掉", doc3["条目"][0]["没完"] is True)


def t22_links():
    """记忆之间要连起来：同类的、字面重合的，七天内的连上。"""
    m = Memory()
    m.remember("上周末他说忙，没来", intensity=0.5, ts=T - 5 * 24 * H)
    m.remember("这周他又说忙，还是没来", intensity=0.6, ts=T)
    m.remember("隔壁王阿姨家的猫生了", intensity=0.3, ts=T)
    e = m.items[1]
    ok("同类的两条连上了", e.get("related") and m.items[0]["id"] in e["related"], str(e.get("related")))
    ok("不相干的没硬连", not m.items[2].get("related"), str(m.items[2].get("related")))
    blk = m.injection("他说忙", T)
    ok("注入里能看到连着那条", "连着" in blk, blk.replace("\n", " / "))


def t23_pulse():
    """想起来会带一点情绪，但很轻、有封顶。"""
    m = Memory()
    m.remember("他说我这人没意思", intensity=0.9, valence=-0.8, ts=T)
    m.injection("他说我没意思", T)
    p = getattr(m, "last_pulse", None)
    ok("有脉冲", bool(p), str(p))
    ok("负的事只压一点", 0.04 <= p["C"] <= 0.06 and p["O"] == 0.0, str(p))
    m2 = Memory()
    m2.remember("她说想跟我一起看海", intensity=0.9, valence=0.8, ts=T)
    m2.injection("看海", T)
    p2 = getattr(m2, "last_pulse", None)
    ok("正的事只暖一点", 0.04 <= p2["O"] <= 0.06 and p2["C"] == 0.0, str(p2))


def t24_bridge_off():
    """断处自己补：默认关着，文件里能标，注入会提醒"这是你补的"。"""
    import json as _j
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mem_bridge.json")
    if os.path.exists(p):
        os.remove(p)
    m = Memory(p)
    m.remember("中间那段她记不清了，自己圆了一句", intensity=0.4, ts=T)
    m.items[0]["bridge"] = True
    m.save()
    e = _j.load(open(p, encoding="utf-8"))["条目"][0]
    ok("补的条目在文件里标得出来", e.get("补") is True)
    ok("注入时提醒这是她自己补的",
       "你自己补的" in m.injection("中间那段", T))


def t25_id_stable():
    """存盘再读，id 不能变——不然连线全断。"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mem_id.json")
    if os.path.exists(p):
        os.remove(p)
    m = Memory(p)
    m.remember("第一件事", intensity=0.6, ts=T)
    first = m.items[0]["id"]
    m.save()
    m2 = Memory(p)
    ok("读回来 id 一样", m2.items[0]["id"] == first, first)
    m2.remember("第二件事", intensity=0.6, ts=T + 5)
    m2.save()
    m3 = Memory(p)
    ok("连线还指得回原条目", m3.by_id(m3.items[0]["id"]) is not None)


def t28_infer():
    """能跨条目推出结论：两条没兑现的承诺 → 一句推断。"""
    m = Memory()
    m.remember("他答应周末来陪她", intensity=0.6, open_=True, kind="promise", ts=T - 9 * 24 * H)
    m.remember("他又答应周三来", intensity=0.6, open_=True, kind="promise", ts=T - 2 * 24 * H)
    inf = m.inferences(T)
    ok("推出了结论", bool(inf) and "没落地" in inf[0], str(inf))
    blk = m.injection("他说来", T)
    ok("注入里带推断", "推断" in blk, blk.replace("\n", " / "))


def t29_bridge():
    """断处自己补：只补模糊区，留成"她自己的版本"，事实与原话不动。"""
    calls = []

    def fake(system, messages):
        calls.append(messages[0]["content"])
        return "我好像记得他答应过要来"

    m = Memory()
    m.remember("他答应过要来，具体哪天她记不清了", intensity=0.5, ts=T - 14 * H)
    e = m.items[0]
    ok("先处在模糊区", 0.04 <= m.retain(e, T) <= 0.35, "%.3f" % m.retain(e, T))
    blk = m.injection("他说要来", T, model=fake)
    ok("补了一次", len(calls) == 1, str(calls))
    ok("存成她自己的版本", e.get("version", "").startswith("我好像记得"), str(e.get("version")))
    ok("标了补", e.get("bridge") is True)
    ok("原话不动", e.get("what", "").startswith("他答应过要来"))
    ok("注入写的是版本（允许碎片与漏字）",
       ("答应过要来" in blk) and ("自己补的" in blk), blk.replace("\n", " / "))
    ok("并提醒这是补的", "你自己补的版本" in blk)
    m.injection("他说要来", T, model=fake)
    ok("同一条不重复补", len(calls) == 1)


def t30_pulse_persists():
    """情绪要留得住：负记忆想起来，皮质醇抬幅明显大于噪声。"""
    m = Memory()
    m.remember("他说我这人没意思", intensity=0.9, valence=-0.9, ts=T)
    m.injection("他说我没意思", T)
    p = m.last_pulse
    ok("抬得起来", p["C"] >= 0.04, str(p))
    ok("不超过封顶", p["C"] <= 0.06 + 1e-9, str(p))
