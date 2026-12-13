# -*- coding: utf-8 -*-
"""语言层：把状态翻译成"她此刻的处境"，交给外面的提示词。

规则：这里只出中文，不出数字。数字留在 /state 接口里给开发者面板看。
"""


def tier_word(t):
    if t < 20:
        return "平静"
    if t < 45:
        return "有底火"
    if t < 70:
        return "被点着"
    if t < 90:
        return "满"
    return "说不出话"


def permit_line(p):
    if p < 0.35:
        return "几乎不会答应，除非他做的事真的让你软下来"
    if p < 0.60:
        return "要看他接下来怎么做，光说好话不够"
    if p < 0.80:
        return "多半会应，但别当成理所当然"
    return "基本都会应下来，你也不打算为难他"


def gate_line(g):
    if g < 1.1:
        return "和平时一样，一句话就能把你哄好"
    if g < 1.5:
        return "比平时难一点，他得说对地方"
    if g < 2.0:
        return "很难；同一件事刚被你拒过，再提就得给个像样的理由"
    return "几乎不可能，你得先看到他真的改了"


def anger_line(a):
    if a <= 0:
        return "一点火气都没有"
    if a < 0.3:
        return "有点火气"
    if a < 0.7:
        return "明显有火"
    return "已经炸了"


OBJ_CN = {"亲密": "碰你", "越界": "硬来"}


def refusal_line(engine):
    """把拒绝的账翻成一句人话；没有账就返回空串。"""
    bits = []
    pushed = int(getattr(engine, "pushed_after_no", 0) or 0)
    _raw = str(getattr(engine, "last_refuse_obj", "") or "")
    obj = OBJ_CN.get(_raw, _raw)   # 模型给的具体事项优先，老的两档只当兜底
    _sev = float(getattr(engine, "severe_at", -999.0) or -999.0)
    if (float(getattr(engine, "t", 0.0)) - _sev) <= 72.0:
        _so = str(getattr(engine, "severe_obj", "") or "")
        bits.append("上一次他是硬来的" + ("（%s）" % _so if _so else "") + "，那不算吵架，是他没给你说不的余地；光道歉不算完")
    if pushed > 0:
        # 次数不进台词：一两次说"上一回"，更多说"好几回"，再多就说"每回"
        times = "上一回" if pushed == 1 else ("好几回" if pushed <= 3 else "每回")
        if obj:
            bits.append("%s你说了不用，他还是往「%s」上凑，这事你记着" % (times, obj))
        else:
            bits.append("%s你没点头他就动手，这事你记着" % times)
    elif obj:
        # 第一次被拒（还没到"他硬来"那一步）：至少让她记得拒的是哪件事
        bits.append("上次你拒的是「%s」，那件事你还没松口" % obj)
    _ev = str(getattr(engine, "last_refuse_ev", "") or "")
    if _ev:
        bits.append("那次是因为「%s」" % _ev)
    if getattr(engine, "said_no", False):
        bits.append("你上一句刚说过不要，还没松口")
    inertia = float(getattr(engine, "inertia", 0.0) or 0.0)
    if inertia >= 0.5:
        bits.append("刚拒过他一回，气还没散：同一个要求现在再提，你会更硬")
    elif inertia >= 0.2:
        bits.append("刚拒过他一回，还没完全过去")
    _rep = float(getattr(engine, "last_repair_t", -999.0) or -999.0)
    if 0.0 <= (float(getattr(engine, "t", 0.0)) - _rep) <= 2.0:
        bits.append("他刚道过歉，这事你松了半格，但别当没发生过")
    if not bits:
        return ""
    return "；".join(bits) + "。"


def time_feel(t_hours, gap_min=None, fatigue=None):
    """把"几点了/隔了多久/累不累"换成词，不给数字。"""
    h = float(t_hours) % 24.0
    if 5 <= h < 8:
        part = "天刚亮"
    elif 8 <= h < 11:
        part = "上午"
    elif 11 <= h < 13:
        part = "中午"
    elif 13 <= h < 17:
        part = "下午"
    elif 17 <= h < 19:
        part = "天快黑"
    elif 19 <= h < 23:
        part = "晚上"
    elif 23 <= h or h < 2:
        part = "后半夜"
    else:
        part = "凌晨"

    bits = ["现在是%s" % part]
    if gap_min is not None:
        g = float(gap_min)
        if g < 10:
            bits.append("你们刚刚还在聊")
        elif g < 60:
            bits.append("你们这会儿断断续续说着")
        elif g < 180:
            bits.append("你们隔了一阵没说话")
        elif g < 480:
            bits.append("你们半天没说话了")
        else:
            bits.append("你们很久没联系了")
    if fatigue is not None:
        f = float(fatigue)
        # f 是"醒了多少小时"（0-16），不是 0-1 的强度
        if f >= 14:
            bits.append("你已经在硬撑")
        elif f >= 11:
            bits.append("你有点撑不住了")
    return "，".join(bits) + "。"


def wait_line(engine, gap_min=None):
    """等待本身的分量（只给档位，不报数字）。

    用的还是 neglect（没人理的小时数），不新增参数。
    """
    h = float(getattr(engine, "neglect", 0.0) or 0.0)
    if gap_min is not None:
        h = max(h, float(gap_min) / 60.0)
    if h < 0.5:
        return ""
    if h < 3:
        return "你等了一会儿，还没到难受，只是手上做别的事会走神。"
    if h < 8:
        return ("你等了小半天，有点心慌：会反复去看有没有动静，"
                "又不想显得自己在等。")
    if h < 24:
        return ("你等麻了。不再盯着了，可心里是空的——"
                "他来了你也不想显得太热络。")
    return ("你等凉了。已经想过“要不就算了”，"
            "他这时候回来，你会先看他怎么解释，而不是先高兴。")


def self_history_line(engine) -> str:
    """她自己账本里的事实：拒绝过、被越过、没明说愿意。只陈述，不评判。"""
    def _n(v):
        try:
            v = int(v)
        except Exception:
            return ""
        if v <= 0:
            return ""
        return {1: "有一次", 2: "有两次"}.get(v, "有好几次")

    parts = []
    n = _n(getattr(engine, "pushed_after_no", 0))
    if n:
        parts.append("%s你说了不，他还是照做了" % n)
    m = _n(getattr(engine, "consent_missing", 0))
    if m:
        parts.append("%s你没说愿意，事情还是发生了" % m)
    try:
        obj = str(getattr(engine, "last_refuse_obj", "") or "").strip()
    except Exception:
        obj = ""
    if obj:
        parts.append("你最近一次拒绝的是「%s」" % obj[:12])
    if not parts:
        return ""
    return "【你自己最近的选择】" + "；".join(parts) + "。"


def expect_line(item, now: float) -> str:
    """把一条心事写成一句处境。原话加引号（那是他说的），数字不进台词。"""
    if not isinstance(item, dict):
        return ""
    text = str(item.get("text") or "").strip()
    if not text:
        return ""
    status = str(item.get("status") or "")
    if status == "落空":
        return "【你心里挂着一件事】他说「%s」，到现在都没下文，你还没去问。" % text
    due = float(item.get("due_at") or 0.0)
    if due and float(now) < due:
        return "【你心里有一件事】他说「%s」，还没到点，你还在等。" % text
    return "【你心里有一件事】他说「%s」，还悬着，没落地。" % text


def mood_line(drift, K):
    """情绪气温：只影响语气松紧，不解释成数值。"""
    d = float(drift or 0.0)
    base = "关系本身还是那样" if K >= 35 else "这段关系本来就不热"
    if d <= -0.5:
        return "你现在是冷着的，能少说一句就少说一句；" + base + "，但今晚不想暖回来。"
    if d <= -0.15:
        return "你现在收着，话比平时短；" + base + "，只是还提不起劲。"
    if d >= 0.45:
        return "你现在是松的，愿意多给他一点；" + base + "，今晚气顺。"
    if d >= 0.15:
        return "你比刚才缓过来一点；" + base + "，但还没到主动。"
    return "你此刻是平的；" + base + "。"


def _ports_line():
    """只读一句「你能做什么」；没有注册任何能力就空。"""
    try:
        from .ports import list_ports
        return list_ports()
    except Exception:
        return ""


# 说话样例（2026-12-11 用户逐条划线定稿）：只给“怎么说”，不列禁词。
SAMPLES = {
    "冷淡推开": ["没什么。", "就那样。说不上来，也不是不好。"],
    "有底火": ["不想去。你别劝，劝了更不想。", "行，你说了算。（停了一下）我懒得吵。"],
    "被点着": ["你过来一下。就一下。", "我不知道。可能当时是天黑了。"],
    "默认": ["不知道。可能吧，我也说不好。", "早点睡。别熬。"],
}


def samples_for(cell_name):
    for k in (cell_name or "", "默认"):
        v = SAMPLES.get(k)
        if v:
            return list(v)[:2]
    return []


def situation(engine, verdict=None, gap_min=None, last_said=None):
    """一段可以直接拼进提示词的处境描述（不含数字）。verdict 是引擎刚下的判决，写进来但要她演。"""
    name, tone, gate, hard = engine.cell()
    parts = [
        "【此刻的你】",
        "下面这些是你自己的状态，不是别人告诉你的；你可以直接拿它解释自己的反应，"
        "说的时候只给事和感受：「今天火气有点压不住」。",
        "【回答关于自己的问题时】先想账本里具体的那件事，说得出就说那件；他要你去翻记录，就说「我不翻，你爱信不信」；真想不起就说「记不清了」。",
        "【此刻的气温】" + mood_line(getattr(engine, "drift", 0.0), getattr(engine, "K", 40.0)),
        ("【你手边有的】" + _ports_line()) if _ports_line() else "",
        "【解释自己的反应时】原因落在具体那一下：「是你那句话把我顶住了，跟精神没关系」；也可以说火气、被越过、身体周期。",
        time_feel(getattr(engine, "t_day", getattr(engine, "t", 0.0)), gap_min, getattr(engine, "f", 0.0)),
    ]
    _smp = samples_for(name)
    if _smp:
        parts.append("【说话样例】照这个腔调说，别照抄内容：\n" + "\n".join(_smp))
    parts.append("【别报状态】别把格子名说出来（冷淡推开/有底火/被点着/满/说不出话），"
                 "也别用它们开头；状态只能从语气里透出来。")
    _ls = [str(x).strip() for x in (last_said or []) if str(x).strip()][-2:]
    if _ls:
        parts.append("【你刚才说过】" + " / ".join(_ls) +
                     "。别把这两句再说一遍；同一件事又被问，就换个说法，或者直接说「这话我刚说过」。")
    parts.append("【句子】一句话别超过二十个字，一次最多三句；不把话讲圆，不补总结。")
    parts.append("【情绪】不解释原因。除非他追问，最多留一个「因为」；情绪是说出来的样子，不是论证。")
    parts.append("【回答方式】问什么不必都答：可以不接、反问、只答一半；解释最多留半句，"
                 "像「有事。不是什么大事。」——别把理由讲全。")
    parts.append("【用词】少拿单字形容词顶（累、困、闷、冷、烦），这种说法五句里最多一次；"
                 "能说具体就说具体：不想动、脑子是空的、坐着也坐不住。")
    _w = wait_line(engine, gap_min)
    if _w:
        parts.append(_w)
    if getattr(engine, "block_expired", lambda: False)():
        parts.append("你还没打算让他回来——他道了歉也不代表这事就过去了。")
    if verdict:
        if verdict.get("verdict") == "no":
            parts.append("【这一轮】这一步超过你现在能给的，别答应。%s" % verdict.get("reason_text", ""))
            parts.append("可以冷、可以挖苦、可以让他先给个说法；拒绝就落在具体的事上，"
                         "像「今天不行，你先把那天的事说清楚」——话里是对那件事的判断，不是一句软话。")
        elif verdict.get("verdict") == "self":
            band = verdict.get("band")
            said = {
                "over": "他这次要的，比你此刻愿意给的多一点",
                "edge": "他这次要的，正好卡在你愿意给的分量边上",
                "under": "他这次要的，还没到你愿意给的分量",
            }.get(band, "他这次要的，你自己掂量")
            parts.append("【此刻】%s。答不答应你自己定。" % said)
            parts.append("不想给就推回去；想给也别急着给，看你当时的心情。")

    parts.append("说完话，另起一行写一个标记，不要解释、不要写在括号里：")
    parts.append("是你要的那一种，就写 #CONSENT# yes；半推半就写 #CONSENT# partial；"
                 "不愿意、拒绝、或者只是敷衍过去，写 #CONSENT# no。")
    parts += [
        "你现在更像「%s」：%s" % (name, tone),
        "身体上的张力像「%s」；他跟你提要求时，门槛大致是「%s」；真不想，拒绝可以到「%s」这一档。"
        % (tier_word(engine.tension()), gate, hard),
        "答应他的可能性：%s。" % permit_line(engine.permit()),
        "说服你的难度：%s。" % gate_line(engine.gate_eff()),
        "火气：%s。" % anger_line(engine.aggression()),
    ]
    _tier_now = tier_word(engine.tension())
    try:
        engine.injected_tier = _tier_now
    except Exception:
        pass
    parts.append("【被问到状态时】用感受说，别报格子名（别出现「%s」这种标签），"
                 "句末另起一行写 #TIER# %s。" % (_tier_now, _tier_now))
    _st = engine.stage() if hasattr(engine, "stage") else 0
    if hasattr(engine, "in_afterglow") and engine.in_afterglow():
        parts.append("刚完事没多久，身上还软着，别装得很有力气，也别急着再要。")
    elif _st == 2:
        parts.append("你已经快绷不住了，嘴上还硬；别再逗，再逗就收不回去。")
    elif _st == 1:
        parts.append("被他带起来一点了，你还在忍，别让他一眼看出来。")
    if engine.stance_active():
        _q = ("，你当时的原话是：「%s」" % engine.stance_quote) if engine.stance_quote else ""
        _obj = (engine.stance_obj or "").strip()
        if _obj and _obj != "这件事":
            parts.append("你还在坚持「%s」这件事%s。这件事没过去，别自己先绕开。" % (_obj, _q))
        else:
            parts.append("这件事你还没松口%s。别自己先绕开。" % _q)
    _r = refusal_line(engine)
    if _r:
        parts.append(_r)
    if engine.hard_stop:
        parts.append("设备已经停了：这一轮不会有任何动作，你不欠他什么。")
    _hist = self_history_line(engine)
    if _hist:
        parts.append(_hist)
    return "\n".join(parts)


def strip_verdict(text, marker="#EVENTS#"):
    """把模型输出里的判断行切掉，只留台词。"""
    body, sep, tag = (text or "").partition(marker)
    reply = body.rstrip()
    return reply if reply else (text or "").rstrip(), (tag.strip() if sep else "")
