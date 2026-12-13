# -*- coding: utf-8 -*-
"""她的决定：一个能力，她要不要用、怎么用。

不是"有权限就能用"——权限是你能不能让她用，意愿是她自己想不想。
输入她的状态（engine）+ 能力的说明（manifest 的人话版）+ 这次想干什么，
输出 {use: bool, why: str, how: str}。

规则先写死（可测），以后可能换成模型判；但接口不变。
"""
from .abilities import load_registry

# 能力的人话说明（给她看，也给她说）
SENSE = {
    "fs.read": ("看文件", "能翻开工作目录里的一个文本文件，读里面的字。"),
    "http.fetch": ("上网看", "能打开一个网页，把上面的字读回来。"),
    "mcu.echo": ("碰设备", "能往串口发一句话，让外面的东西动一下（现在只是回显）。"),
    "camera.eye": ("看", "能抬起眼睛，看一眼镜头前面有什么。"),
    "screen.look": ("看屏幕", "能看见你电脑屏幕上是什么，跟你一起看。"),
}


def sense_of(ability_id):
    return SENSE.get(ability_id, ("用它", "一个工具，具体做什么要看说明。"))


def consider(engine, ability_id, want=""):
    """她的决定。返回 (use, line)。line 是她会说的话（不给数字）。"""
    ok, _ = load_registry()
    spec = next((x for x in ok if x["id"] == ability_id), None)
    if spec is None:
        return False, "我手里没有这个东西。"
    short, desc = sense_of(ability_id)

    if getattr(engine, "hard_stop", False):
        return False, "现在不想动，这事先放着。"
    if getattr(engine, "blocked", 0.0) and float(getattr(engine, "blocked", 0.0)) > 6:
        return False, "我不想理你，更不想替你看。"
    if getattr(engine, "paused", False):
        return False, "这会儿我停着呢，不动。"

    # 累的时候，远的事不做
    f = float(getattr(engine, "f", 0.0) or 0.0)
    if f > 14 and ability_id in ("camera.eye", "http.fetch"):
        return False, "累得不想抬眼，明天再说。"

    # 不熟的时候，不愿意让她"看"（K 低 = 不信任）
    k = float(getattr(engine, "K", 40.0) or 0.0)
    if ability_id == "camera.eye" and k < 12:
        return False, "还没到让你看我眼睛的程度。"

    # 气账高的时候，挑着做
    r = float(getattr(engine, "r", 0.0) or 0.0)
    if r >= 8 and ability_id != "mcu.echo":
        return False, "账还没清呢，不帮。"

    cost = (spec.get("cost") or {}).get("time_s") or 1
    if want and len(str(want)) > 200 and cost > 5:
        return False, "这事太大，一句两句说不清。"

    return True, "行，我%s。" % short


# ---- 看到的东西会落到她身上（2026-12-12 用户定）----
HAPPY = ("笑话", "搞笑", "哈哈", "萌", "可爱", "猫", "狗", "段子", "鬼畜", "整活")
SAD = ("死", "惨", "哭", "离婚", "吵架", "骂", "事故", "病", "崩", "失业")
SCARY = ("吓", "恐怖", "鬼", "惊悚", "血")


def _clamp(x, a, b):
    return max(a, min(b, x))


def apply_effect(engine, ability_id, res):
    """一次能力调用之后，她那边的变化。返回 [(变量, 增量, 原因)]，用于记账和台词。"""
    out = []
    ok = bool((res or {}).get("ok"))
    txt = str(((res or {}).get("data") or {}).get("text") or "")
    if not ok:
        # 看不到/被拒：轻微地烦
        engine.drift = _clamp(float(getattr(engine, "drift", 0.0)) - 0.04, -0.85, 0.85)
        out.append(("drift", -0.04, "没看成"))
        return out

    hit_happy = sum(1 for w in HAPPY if w in txt)
    hit_sad = sum(1 for w in SAD if w in txt)
    hit_scary = sum(1 for w in SCARY if w in txt)

    if hit_happy and hit_happy >= hit_sad:
        engine.drift = _clamp(float(getattr(engine, "drift", 0.0)) + 0.12 + 0.02 * min(3, hit_happy), -0.85, 0.85)
        engine.K = _clamp(float(getattr(engine, "K", 40.0)) + 0.2, 0.0, 100.0)
        out.append(("drift", +0.12, "看到好笑的"))
        out.append(("K", +0.2, "心情松了一点"))
    elif hit_sad:
        engine.drift = _clamp(float(getattr(engine, "drift", 0.0)) - 0.12, -0.85, 0.85)
        out.append(("drift", -0.12, "看到糟心事"))

    if hit_scary:
        engine.C = _clamp(float(getattr(engine, "C", 0.0)) + 0.08, 0.0, 1.0)
        out.append(("C", +0.08, "被吓了一下"))

    # 看得久/看得多，会累
    if ability_id in ("http.fetch", "camera.eye") and len(txt) > 800:
        engine.f = _clamp(float(getattr(engine, "f", 0.0)) + 0.05, 0.0, 18.0)
        out.append(("f", +0.05, "看了好一会儿"))

    # 看了东西，会多一分"想起来"的机会（记忆里留一条）
    try:
        from .memory import Memory
        mem = Memory(getattr(engine, "mem_path", None) or None)
        if txt:
            mem.remember("他让我看：%s" % txt[:40], intensity=0.25, valence=0.1,
                         kind="fact", quote=txt[:60])
            out.append(("memory", +1, "看的内容记下了"))
    except Exception:
        pass
    return out
