# -*- coding: utf-8 -*-
"""实验：注意力版感知 vs 现版（模型直接给名字 + 触点表）。

不改线上任何东西；只用于对比“哪一个更像人”。
"""
import json
import math
import sys

from . import sense
from .engine import Loop


FEAT_SYS = "你在看一样东西。只列出它让你注意到的要素，不要评价，不要总结。只输出 JSON 数组。"
FEAT_ASK = ('回 JSON 数组，3 到 6 项：\n'
            '[{"name":"要素名（2-6字）","salience":0到1,'
            '"valence":-1到1,  "arousal":0到1, '
            '"cat":"threat|person|pain|novel|text|other"}, ...]\n\n内容：\n%s')

# 类别对状态的敏感度：什么状态下更看什么
SENS = {
    "threat": {"resent": 1.2, "safety": -0.4},
    "person": {"K": 1.0, "lonely": 0.6},
    "pain":   {"K": 0.8, "arousal": 0.3},
    "novel":  {"fresh": 1.0},
    "text":   {"fresh": -0.3},
    "other":  {},
}

PROTO = {  # 情绪原型（valence, arousal）
    "害怕": (-0.6, 0.8), "愤怒": (-0.5, 0.75), "心疼": (-0.45, 0.45),
    "难过": (-0.7, 0.15), "好奇": (0.15, 0.55), "开心": (0.6, 0.55),
    "得意": (0.55, 0.35), "无聊": (-0.15, 0.1), "平静": (0.05, 0.1),
}


def _q(e):
    return {"K": min(1.0, float(getattr(e, "K", 40.0)) / 100.0),
            "resent": min(1.0, float(getattr(e, "r", 0.0)) / 100.0),
            "safety": 1.0 - min(1.0, float(getattr(e, "r", 0.0)) / 100.0),
            "lonely": 0.3,
            "fresh": max(0.0, 1.0 - float(getattr(e, "f", 0.0)) / 18.0),
            "arousal": min(1.0, float(getattr(e, "C", 0.0)) * 2.0)}


def attn(e, chat_fn, text, image=None):
    """要素 → 注意力 → (valence, arousal, name, weights)。"""
    ask = FEAT_ASK % text
    if image:
        msg = {"role": "user", "content": [{"type": "text", "text": ask},
               {"type": "image_url", "image_url": {"url": image}}]}
    else:
        msg = {"role": "user", "content": ask}
    raw = chat_fn(FEAT_SYS, [msg], 0.2)
    a, b = raw.find("["), raw.rfind("]")
    feats = json.loads(raw[a:b + 1]) if a >= 0 else []
    q = _q(e)
    scores = []
    for f in feats[:6]:
        s = float(f.get("salience") or 0.5)
        for k, w in SENS.get(str(f.get("cat") or "other"), {}).items():
            s *= (1.0 + w * q.get(k, 0.0))
        scores.append(max(0.01, s))
    tot = sum(scores) or 1.0
    wts = [s / tot for s in scores]
    val = sum(w * float(f.get("valence") or 0.0) for w, f in zip(wts, feats))
    aro = sum(w * float(f.get("arousal") or 0.0) for w, f in zip(wts, feats))
    name, best = "", 9.0
    for k, (pv, pa) in PROTO.items():
        d = math.hypot(val - pv, aro - pa)
        if d < best:
            name, best = k, d
    if best > 0.42:
        name = ""
    return {"valence": round(val, 3), "arousal": round(aro, 3),
            "name": name, "feats": [(f.get("name"), round(w, 2)) for f, w in zip(feats, wts)]}


def _mk(k=40, r=10, c=0.15, f=0.2):
    e = Loop()
    e.K, e.r, e.C, e.f = k, r, c, f
    return e


CASES = [
    ("塔科夫图", None, r"C:\Users\32149\.dsh\attachments\v1\objects\5b\5bdd96afac1fe45ec04ff0d99d5737d905874a7060e4745c4c242e29ddd6f520"),
    ("湖边", "你在湖边坐着，风把水面吹皱，树影晃了一下。", None),
    ("夸插件", "他说你写的插件真好用，这周一直在用。", None),
    ("骂插件", "他说你做的是垃圾，浪费他时间。", None),
    ("路由器", "某公司发布新款路由器，售价 299 元。", None),
]

STATES = [("平静", dict(k=40, r=10, c=0.15, f=0.3)),
          ("气账60", dict(k=40, r=60, c=0.15, f=0.3)),
          ("亲密K70", dict(k=70, r=10, c=0.5, f=0.1))]


def main():
    from .server import chat_model
    import base64
    import mimetypes
    for label, text, path in CASES:
        img = None
        if path:
            mime = mimetypes.guess_type(path)[0] or "image/jpeg"
            img = "data:%s;base64,%s" % (mime, base64.b64encode(open(path, "rb").read()).decode())
            text = "（一张图）"
    print("%-8s %-7s | %-22s | %s" % ("内容", "状态", "现版（模型给名字）", "注意力版（算出来的）"))
    print("-" * 100)
    for label, text, path in CASES:
        for sname, kw in STATES:
            e1 = _mk(**kw)
            try:
                if path:
                    v1, d1 = sense.see_image(e1, path, chat_model)
                else:
                    v1, d1 = sense.content_verdict(e1, text, chat_model)
                a1 = "%s %s" % (v1.get("emotion"), v1.get("touches"))
            except Exception as ex:
                a1 = "ERR " + str(ex)[:30]
            e2 = _mk(**kw)
            try:
                img = None
                if path:
                    import base64 as _b, mimetypes as _m
                    img = "data:%s;base64,%s" % (_m.guess_type(path)[0] or "image/jpeg",
                                                 _b.b64encode(open(path, "rb").read()).decode())
                b = attn(e2, chat_model, text, img)
                a2 = "%s (%.2f,%.2f) %s" % (b["name"] or "无名", b["valence"], b["arousal"],
                                            b["feats"][:3])
            except Exception as ex:
                a2 = "ERR " + str(ex)[:30]
            print("%-8s %-7s | %-22s | %s" % (label, sname, a1[:22], a2))


if __name__ == "__main__":
    main()