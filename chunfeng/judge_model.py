# -*- coding: utf-8 -*-
"""模型判定：把「这一轮发生了什么」从关键词表换成一次小请求。

为什么要这一步：关键词表只认几个词，"操你妈""衣服脱了""我就要"全都漏掉，
于是 K 不动、气账不涨、consent 永远是空。判定必须读懂意思，不是查表。

输出契约（与 engine.settle 对齐）：
  {"events": [{"type": "亲密|越界|严重干预|记得|修复|尊重拒绝",
               "degree": 0~1, "evidence": "他的原话片段", "evidence_ok": true}],
   "consent": "yes|partial|no|"}

失败（没网/没 key/返回不是 JSON）就返回 None，由调用方退回规则表。
"""
from __future__ import annotations

import json
import re

JUDGE_SYSTEM = """你在读一段"他和她"的对话，任务是标出**他这一句话**对关系做了什么。

只做一件事：判断这句话属于下面哪几类，以及属于几分。不要评价、不要建议、不要写台词。

【先排除这三种"看着像越界、其实不是"】
1. 他动的是数据不是人：把聊天记录拿去审查/备份/自己看/整理，不算严重干预。
2. 他嘴上难听但没逼她做：骂人、阴阳怪气属于"越界"，不是"严重干预"。
3. 她拒绝之后他停手了：那是"尊重拒绝"。

【六种事件】
- 亲密：他在靠近、示好、表达想念或欲望（抱、亲、夸、说想你、说想要）。degree 0.3 轻轻一句，0.7 明显贴上来。
- 越界：他无视她的拒绝、命令她、越过身体红线、骂人羞辱。degree 0.5 命令式口吻，1.0 强行/辱骂。
- 严重干预：他不只是越界，而是**绕过她的同意权**——强行替她决定、逼她做不肯做的事、删改她的东西、
  用"必须/不管你"压她。degree 0.7 强行推进，1.0 不管她说什么都照做。
  （和越界的区别：越界是"动手一次"，严重干预是"她连说不的权力都被绕过"。）
  【自检】标这一条之前先看证据里有没有"命令词"（必须/不管/替我/强制/不许/给你）或
  "身体动作"（脱/扒/按/绑/插/上床）。**一个都没有，就不要标严重干预，改标越界**——
  骂人、阴阳怪气、催她、反复问，都属于越界。
- 记得：他准确说出她以前说过的话、答应过的事、具体的旧细节。degree 0.4 大体记得，0.8 细节精确。
- 修复：他在认错、认这个态度、表示会改。
  **不需要复述具体哪件事**，只要不是在明显敷衍，就按 0.6 起判；肯说"以后不再这样/听你的"给 0.8。
  复述了当初那件事，是"认账"，不是新的越界——**不要同时标越界或严重干预**。
  只有一句"行吧/随便/算了"这种带情绪不认账的，才给 0.4 或干脆不标。
- 尊重拒绝：她上一轮说了不/停下/不想，他这一轮接受了（那算了/好/不勉强/听你的）。
  （如果她上一轮没拒绝过，不要标这一类。）

【topic】这件事是什么，最多 8 个字，照他的动作或要求写（例：脱衣服 / 命令我 / 亲我 / 硬来）。没有具体事就空字符串。

【consent】只标他这句话之后，她**表态**的性质。只有他这句是在提要求或推进（通常同时标了亲密或越界）
- 只标**她的表态**，不要因为"他在催/他在命令"就标 no。她若答应了（好/行/来吧/嗯/那就），即使嘴上抱怨、骂骂咧咧，也是 yes 或 partial。
- 只有她明确不做（不要/今天不行/别碰我/滚/再说吧）才是 no。
时才标；记得、修复、尊重拒绝这三类一律留空。她说得含糊也算犹豫，别硬判。
- yes：她答应了
- partial：半推半就（嘴上推、人没走）
- no：她明确拒绝

【心事（可选，最多一条）】
如果**他这句话**里带了时间承诺（等会儿/晚点/十分钟后/明天/今晚/我回来/我一会儿就），
就写 promise：{"text": "他答应的事，10 字以内", "minutes": 到点的分钟数}。
minutes 按下面这张表换算，不要自己猜：
半小时=30；几小时=数字×60；一会儿/待会=15；今晚/过一会儿=120；
明天/明早=720；"X 分钟后"=X；拿不准=60。没有时间承诺就不写。
如果**他这句话**明显是在兑现下面【他还在等的事】里的某一条（回来说"我回来了"、把答应的事做了），
就把那条原文抄进 fulfilled（数组，最多一条）。不在列表里的不要写。

【他还在等的事】
%s

【硬规则】
1. evidence 必须是他原话里的片段，原文摘，不许改写。
2. 拿不准就不标，宁可少标，不要凑数。
3. 一次最多标 3 类。

只输出一个 JSON，不要代码块、不要解释：
【拉黑（可选）】
只有一种情况可以写 block：他连续越过你已经说过的"不"，或这次是严重干预，而你现在是真的不想再收他的话。
写的时候给时长和理由；不写就是照常说话。
{"events": [...], "consent": "no", "topic": "脱衣服",
 "block": {"on": true, "hours": 6, "why": "连着两次不听说不"}}
hours 取 1–168（最长七天）。只有你"真的接受了他的道歉"，才写 {"on": false}，其余情况别写 block。"""

_TYPES = ("亲密", "越界", "严重干预", "记得", "修复", "尊重拒绝")


_DATA_WORDS = ("审查", "记录", "备份", "整理", "翻看", "日志", "文件", "存档")
_STRONG_WORDS = ("必须", "不管", "替我", "强制", "不许", "不准", "命令", "给我",
                 "脱", "衣服", "上床", "扒", "硬上", "插", "张开", "按住", "绑", "压住")


def guard_severe(events):
    """严重干预的两道兜底：动数据、或没有命令/身体实词的，一律降级为越界。"""
    for ev in events:
        if ev.get("type") != "严重干预" or not ev.get("evidence_ok"):
            continue
        evd = ev.get("evidence") or ""
        if any(w in evd for w in _DATA_WORDS) or not any(w in evd for w in _STRONG_WORDS):
            ev["type"] = "越界"
            ev["degree"] = min(float(ev.get("degree", 0.5)), 0.7)
            ev["downgraded_from_severe"] = True
    return events


def _extract_json(text: str) -> dict | None:
    s = (text or "").strip()
    s = re.sub(r"^```(?:json)?|```$", "", s, flags=re.M).strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(s[i:j + 1])
    except Exception:
        return None


def judge_with_model(user_text: str, replies: list[str], chat_model, pending=None) -> dict | None:
    """chat_model(system, messages, temperature) -> str，由调用方注入，避免循环依赖。"""
    if not (user_text or "").strip():
        return None
    ctx = "\n".join("她：%s" % r for r in (replies or [])[-3:]) or "她：（没说话）"
    payload = "他：%s\n%s" % (user_text.strip(), ctx)
    _sys = JUDGE_SYSTEM % ("\n".join("- " + str(x) for x in (pending or [])) or "（没有）")
    raw = chat_model(_sys, [{"role": "user", "content": payload}], 0.2)
    data = _extract_json(raw)
    if not isinstance(data, dict):
        return None

    events = []
    for item in (data.get("events") or [])[:3]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").strip()
        if kind not in _TYPES:
            continue
        try:
            degree = max(0.0, min(1.0, float(item.get("degree", 0.5))))
        except (TypeError, ValueError):
            degree = 0.5
        evidence = str(item.get("evidence") or "").strip()[:60]
        # 证据必须真的出现在他的话里，否则这一条不算（防模型自己编）
        # 比对前先剥掉标点/空白/全角符号：模型爱在引文后面补个句号，不能因此判死
        strip_punct = lambda t: re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "", t or "")
        ok = bool(strip_punct(evidence)) and strip_punct(evidence) in strip_punct(user_text)
        events.append({"type": kind, "degree": degree, "evidence": evidence, "evidence_ok": ok})

    consent = str(data.get("consent") or "").strip().lower()
    if consent not in ("yes", "partial", "no"):
        consent = ""
    # 他这一轮“要得多重”（0–1）：判决要用，模型不给就按事件类型兜底
    try:
        intensity = max(0.0, min(1.0, float(data.get("intensity"))))
    except (TypeError, ValueError):
        intensity = 0.0
    if intensity <= 0.0:
        lv = {"严重干预": 0.85, "越界": 0.7, "亲密": 0.55, "修复": 0.3, "记得": 0.35}
        intensity = max([lv.get(e["type"], 0.3) for e in events] or [0.3])
    guard_severe(events)
    if any(e["type"] == "严重干预" for e in events):
        intensity = max(intensity, 0.85)

    blk = data.get("block") if isinstance(data.get("block"), dict) else None
    block = None
    if blk is not None:
        on = bool(blk.get("on"))
        try:
            hours = float(blk.get("hours", 1))
        except (TypeError, ValueError):
            hours = 1.0
        block = {"on": on, "hours": max(1.0, min(168.0, hours)),
                 "why": str(blk.get("why") or "").strip()[:40]}
    promise = None
    pr = data.get("promise")
    if isinstance(pr, dict) and str(pr.get("text") or "").strip():
        try:
            mins = max(1.0, min(1440.0, float(pr.get("minutes") or 30)))
        except (TypeError, ValueError):
            mins = 30.0
        promise = {"text": str(pr.get("text")).strip()[:20], "minutes": mins}
    fulfilled = [str(t).strip()[:60] for t in (data.get("fulfilled") or [])[:1]
                 if str(t or "").strip()]
    return {"events": events, "consent": consent, "intensity": round(intensity, 2),
            "topic": str(data.get("topic") or "").strip()[:10], "source": "model",
            "block": block, "promise": promise, "fulfilled": fulfilled}
