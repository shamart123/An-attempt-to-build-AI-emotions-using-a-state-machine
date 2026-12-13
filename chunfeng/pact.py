"""关系档案（pact）：他的人、你们的约定、评定的尺子。

只做三件事：
1. 存——她的判断写进来（谁写的、哪天的原话）；
2. 用——判定时按"尺子"和"翻篇条件"走，不再只认道歉；
3. 提醒——对话里出现跟约定冲突的话，给她一句。

代码不预设标准内容；标准由她在对话里定，或双方定。
"""
from __future__ import annotations

import json
import os
import time

KINDS = ("人物", "约定", "尺子")


def _now() -> float:
    return time.time()


def _fmt(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(float(ts)))


class Pact:
    def __init__(self, path: str):
        self.path = path
        self.sig = 0.0
        self._last_capture = 0.0        # 抽约定的冷却，防她连说三次就调三次模型
        self._last_capture_his = 0.0    # 他的"以后"单独冷却
        self.doc = {"人物": [], "约定": [], "尺子": {}, "让步": []}
        self._load()
        if os.path.exists(path):
            self.sig = os.path.getmtime(path)

    # ---------- 存取 ----------
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = f.read()
            d = json.loads(raw or "{}")
        except Exception:
            return
        if isinstance(d, dict):
            self.doc["人物"] = [x for x in (d.get("人物") or []) if isinstance(x, dict)]
            self.doc["约定"] = [x for x in (d.get("约定") or []) if isinstance(x, dict)]
            self.doc["尺子"] = dict(d.get("尺子") or {})
            self.doc["让步"] = [x for x in (d.get("让步") or []) if isinstance(x, dict)][-50:]

    def _maybe_reload(self) -> None:
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return
        if m != self.sig:
            self.sig = m
            self._load()

    def save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        try:
            self.sig = os.path.getmtime(self.path)
        except OSError:
            pass

    # ---------- 写 ----------
    def add(self, kind: str, text: str, cond: dict | None = None,
            by: str = "她", quote: str = "") -> dict:
        if kind not in KINDS:
            kind = "约定"
        item = {"text": str(text or "").strip()[:120], "by": by,
                "at": _now(), "day": _fmt(_now()),
                "quote": str(quote or "")[:80], "status": "生效"}
        if kind == "约定":
            item["cond"] = {k: v for k, v in (cond or {}).items()
                            if k in ("kw", "idle_h", "type")}
        self.doc[kind].append(item)
        self.save()
        return item

    def set_rule(self, key: str, text: str, by: str = "她") -> None:
        self.doc["尺子"][str(key)[:20]] = {"text": str(text or "")[:120], "by": by, "day": _fmt(_now())}
        self.save()

    def drop(self, text_kw: str) -> int:
        n = 0
        for kind in KINDS:
            if kind == "尺子":
                continue
            keep = [x for x in self.doc[kind] if text_kw not in str(x.get("text", ""))]
            n += len(self.doc[kind]) - len(keep)
            self.doc[kind] = keep
        if n:
            self.save()
        return n

    # ---------- 用 ----------
    def rules(self) -> list:
        self._maybe_reload()
        return list(self.doc.get("约定") or [])

    def brief(self, limit: int = 120) -> str:
        """给对话用的一句话（≤120 字），只带生效中的约定。"""
        self._maybe_reload()
        items = [x for x in self.doc.get("约定") or [] if x.get("status") == "生效"]
        if not items:
            return ""
        out = "；".join(str(x.get("text", ""))[:30] for x in items[-3:])
        return "【你们之间的约定】" + out + "。按这个来，不要按通用规矩。"

    @staticmethod
    def _forgive(rules: list) -> list:
        out = []
        for r in rules:
            cond = r.get("cond") or {}
            if str(cond.get("type") or "") == "forgive" or "翻篇" in str(r.get("text", "")):
                out.append(r)
        return out

    def _satisfied(self, rule: dict, text: str, engine, now: float) -> bool:
        cond = rule.get("cond") or {}
        kws = [str(k) for k in (cond.get("kw") or []) if str(k).strip()]
        if kws and not any(k in text for k in kws):
            return False
        idle_h = float(cond.get("idle_h") or 0.0)
        if idle_h:
            anchor = float(getattr(engine, "severe_wall", 0.0) or 0.0)
            if anchor > 1e9:
                gap_h = max(0.0, (now - anchor) / 3600.0)
            else:
                anchor_t = float(getattr(engine, "t", 0.0) or 0.0)
                last_t = float(getattr(engine, "last_refuse_t", -999.0) or -999.0)
                gap_h = max(0.0, anchor_t - (last_t if last_t > -999 else 0.0))
            if gap_h < idle_h:
                return False
        return True

    def repair_ok(self, engine, user_text: str, now: float | None = None) -> tuple:
        """翻篇要两边都点过头：她定的条件和 他定的条件，各满足一条才算。

        返回 (bool, 用来记账的那条约定)。
        """
        self._maybe_reload()
        now = now or _now()
        text = str(user_text or "")
        rules = [r for r in self.rules() if r.get("status") == "生效"]
        forgive = self._forgive(rules)
        sat = [r for r in forgive if self._satisfied(r, text, engine, now)]
        if not sat:
            return False, None
        her = [r for r in forgive if str(r.get("by") or "") != "他"]
        his = [r for r in forgive if str(r.get("by") or "") == "他"]
        by_her = (not her) or any(r in sat for r in her)
        by_his = (not his) or any(r in sat for r in his)
        if not (by_her and by_his):
            # 单向低头也要记账：谁的条件被满足了，就是谁先松的口
            got_his = any(r in sat for r in his)
            got_her = any(r in sat for r in her)
            if got_her and his and not got_his:
                self._note_yield(now, "他", "未被接住", sat[0])
            elif got_his and her and not got_her:
                self._note_yield(now, "她", "未被接住", sat[0])
            return False, None
        # 记账口径：谁的条件被满足，谁先松口
        if her and his:
            who = "双方"
        elif her:
            who = "他"
        else:
            who = "她"
        self._note_yield(now, who, "已翻篇", sat[0])
        return True, sat[0]

    def _note_yield(self, now, who, status, rule):
        self.doc.setdefault("让步", []).append(
            {"at": now, "day": _fmt(now), "by": who, "status": status,
             "text": str(rule.get("text", ""))[:60]})
        self.doc["让步"] = self.doc["让步"][-50:]
        self.save()

    def conflict(self, user_text: str) -> str:
        """他的话跟某条约定相冲时，给她一句提醒（不判、不拦）。"""
        self._maybe_reload()
        text = str(user_text or "")
        for idx, rule in enumerate(self.doc.get("约定") or [], start=1):
            if rule.get("status") != "生效":
                continue
            cond = rule.get("cond") or {}
            kws = cond.get("kw") or []
            is_forgive = (str(cond.get("type") or "") == "forgive"
                          or "翻篇" in str(rule.get("text", "")))
            if kws and any(k in text for k in kws):
                msg = "（这跟第 %d 条约定的条件撞了，按你的判断来。）" % idx
                last = (self.doc.get("让步") or [])
                if last:
                    tail = last[-1]
                    by = str(tail.get("by") or "")
                    if str(tail.get("status") or "") == "未被接住" and by in ("他", "她"):
                        other = "她" if by == "他" else "他"
                        msg += "（上次%s已经松过口了，这次轮到%s了。）" % (by, other)
                    elif by in ("他", "双方"):
                        msg += "（上次是%s先松的口。）" % by
                return msg
        return ""


# ---------- 她自己在对话里定规矩 ----------
# 只在她说出"以后/下次/我们说好"这类句子时才去抽，平时不花这一次调用。
_PACT_WORDS = ("以后", "下次", "我们说好", "约好", "约定", "规矩", "别再", "不许再",
               "记住", "说好了", "从今往后")

_EXTRACT_SYSTEM = """她在跟他说"以后怎么相处"。只从她刚说的那句话里抽约定，抽不到就返回 []。
返回 JSON 数组（最多 2 条），每条：
{"text": "一句人话约定，≤40 字", "kw": ["他真做到时会出现的一个词"], "idle_h": 0, "type": ""}
- 只抽她明确表态的（"以后……""下次……""我们说好……""别再……"）；
- 玩笑、反问、假设、"如果……就……"都不抽；
- kw 用来判断这条以后有没有被触发，挑一个最可能的词，别写整句；
- idle_h 只在"要过一段时间才算数"时写小时数，否则 0；
- 如果这条是"这事算了/过去了/不再提"的翻篇约定，type 填 "forgive"，否则留空。
不要解释，不要多余文字。"""


_HIS_WORDS = ("以后", "下次", "别再", "我不喜欢", "我希望", "我们说好", "说好了",
              "别老", "不要总", "受不了")

_HIS_SYSTEM = """他在跟她说"以后怎么相处"。只从他刚说的那句话里抽他要的，抽不到就返回 []。
返回 JSON 数组（最多 2 条），每条：
{"text": "一句人话约定，≤40 字", "kw": ["她真做到时会出现的一个词"], "type": ""}
- 只抽他明确表态的（"以后……""下次你……""我不喜欢你……""我们说好……"）；
- 抱怨、反问、假设、"如果……就……"都不抽；
- text 站在他这边写（"以后吵架别翻旧账"），不是复述她的话；
- 如果这条是"这事算了/过去了"的翻篇约定，type 填 "forgive"。
不要解释，不要多余文字。"""


def _extract_list(raw: str) -> list:
    s = (raw or "").strip()
    s = s.replace("```json", "").replace("```", "").strip()
    i, j = s.find("["), s.rfind("]")
    if i < 0 or j <= i:
        return []
    try:
        data = json.loads(s[i:j + 1])
    except Exception:
        return []
    return [x for x in data if isinstance(x, dict)][:2]


def capture(pact: "Pact", user_text: str, reply: str, ask_model=None,
            max_items: int = 2) -> list:
    """从她这一句里抽"以后怎么相处"，写进约定。返回新写入的条目。

    ask_model(system, messages, temperature) -> str，由调用方注入；不传就不抽（只留接口）。
    """
    text = str(reply or "")
    if ask_model is None or not text.strip():
        return []
    if not any(w in text for w in _PACT_WORDS):
        return []
    # 冷却：60 秒内只抽一次（防连着几轮反复调模型）
    now = _now()
    if now - float(getattr(pact, "_last_capture", 0.0) or 0.0) < 60:
        return []
    # 同一条约定 20 分钟内重复出现：只记一次（他说三遍不等于立了三条）
    _seen = getattr(pact, "_cap_seen", None)
    if _seen is None:
        _seen = {}
        pact._cap_seen = _seen
    _key = text.strip()[:120]
    if now - float(_seen.get(_key, 0.0) or 0.0) < 1200:
        return []
    pact._last_capture = now
    _seen[_key] = now
    try:
        raw = ask_model(_EXTRACT_SYSTEM,
                        [{"role": "user", "content": "他：%s\n她：%s" % (
                            str(user_text or "")[:200], text[:400])}], 0.1)
    except Exception:
        return []
    out = []
    seen = {str(x.get("text", "")) for x in (pact.doc.get("约定") or [])}
    for item in _extract_list(raw)[:max_items]:
        t = str(item.get("text") or "").strip()[:60]
        if len(t) < 4 or t in seen:
            continue
        kw = [str(k)[:8] for k in (item.get("kw") or []) if str(k).strip()][:3]
        try:
            idle = float(item.get("idle_h") or 0)
        except Exception:
            idle = 0.0
        cond = {"kw": kw, "idle_h": max(0.0, idle)}
        if str(item.get("type") or "") == "forgive":
            cond["type"] = "forgive"
        out.append(pact.add("约定", t, cond, by="她", quote=text[:60]))
        seen.add(t)
    return out


def capture_his(pact: "Pact", user_text: str, ask_model=None, max_items: int = 2) -> list:
    """从他这一句里抽"他要的以后"，写进同一份约定，by="他"。

    这样他也能提案，不是只能遵守；ask_model 由调用方注入。
    """
    text = str(user_text or "")
    if ask_model is None or not text.strip():
        return []
    if not any(w in text for w in _HIS_WORDS):
        return []
    now = _now()
    _seen = getattr(pact, "_cap_his", None) or {}
    _k = "".join(str(user_text or "").split())[:40]
    if _k and now - float(_seen.get(_k, 0.0) or 0.0) < 1200:
        return []                      # 和她那边同口径：同一句 20 分钟内只记一次
    if _k:
        _seen[_k] = now
        setattr(pact, "_cap_his", _seen)
    pact._last_capture_his = now
    try:
        raw = ask_model(_HIS_SYSTEM,
                        [{"role": "user", "content": "他：%s" % text[:300]}], 0.1)
    except Exception:
        return []
    out = []
    seen = {str(x.get("text", "")) for x in (pact.doc.get("约定") or [])}
    for item in _extract_list(raw)[:max_items]:
        t = str(item.get("text") or "").strip()[:60]
        if len(t) < 4 or t in seen:
            continue
        kw = [str(k)[:8] for k in (item.get("kw") or []) if str(k).strip()][:3]
        cond = {"kw": kw}
        if str(item.get("type") or "") == "forgive":
            cond["type"] = "forgive"
        out.append(pact.add("约定", t, cond, by="他", quote=text[:60]))
        seen.add(t)
    return out
