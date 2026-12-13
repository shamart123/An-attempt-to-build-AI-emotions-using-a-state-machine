# -*- coding: utf-8 -*-
"""记忆：她记得的事，不是对话摘要。

规则（用户 2026-12-10 定）：
- 越新越清楚；从 1 慢慢滑向 0，永远不归零：留存 = 强度 · e^(−age/12h)。
- 18 小时后普通事只剩 ~0.09，重的 ~0.2 —— 不是忘，是"努力想还能捞回来"。
- 只有两种能长期活：没完的事（open）和被反复想起来的（hits ≥ 3）。
- 想起来要有提示：近三轮的关键词/同向情绪命中，留存 ×2 并记 last_hit。
- open 的事不衰减，但"沉底"：不主动冒出来，只有被提示才浮上来。
- 注入是硬预算：最多 3 条、每条 ≤40 字、加一条原文 ≤80 字、总长 ≤320 字。
- 留存 < 0.15 的，台词层只能说"记不太清"，不许假装记得。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random

from . import memview
import re
import sys
import time

HALF_LIFE_H = 12.0        # 衰减时间常数（小时）
FORGET_FLOOR = 0.05       # 旧阈值，已不用于删除（2026-12-10 改：淡而不删）
MAX_ITEMS_KEPT = 500      # 条目上限，只在超顶时按"最淡"裁
FAINT = 0.15              # 低于它只能说"记不清"
CUE_BOOST = 2.0
MAX_ITEMS = 3
MAX_ITEM_CHARS = 40
MAX_QUOTE_CHARS = 80
MAX_BLOCK_CHARS = 320
HOT_HOURS = 18.0
OPEN_MAX_DAYS = 14.0       # 没完的事超过这个天数就不算"还该拿它当话头"（记忆本身不删）
LINK_MAX = 2               # 每条最多连几条
LINK_DAYS = 7.0            # 只跟最近 7 天的条目连线
PULSE_PER = 0.05           # 想起来时情绪的摆动（要留得住，不是闪一下）
PULSE_CAP = 0.06           # 每轮最多这么多
ALLOW_BRIDGE = True        # 断处自己补：开的，但只补"她自己的版本"，永不动事实与原话
BRIDGE_LO, BRIDGE_HI = 0.04, 0.35   # 只在"记得个大概"的区间补，记得清的不补

GONE_R = 0.01              # 保留度低于这个 = 彻底想不起来，注入里不再出现
FRAG_FROM = 0.85           # 高于这个还是整句；低于它开始"缺字"

RECON_SYSTEM = """你在替一个人重写她记忆里的那件事。只重写，不许编事实。

规则：
- 允许偏袒她自己：他做错的地方可以说得重一点，她自己含糊的地方可以一带而过；
- 不许新增原文没有的人物、数字、地点、时间；
- 只写一句话，30 字以内，用第一人称的口气，不要解释你在做什么。"""

EXTRACT_SYSTEM = """你在读一段"他和她"的对话。判断这一轮里有没有值得她记住的事。

值得记的（挑最重要的一条，没有就返回空）：
- 他答应过的事、说过的时间地点、给过的承诺
- 他让她难受/高兴的具体那一下（不是"聊得挺开心"，是"他说我这人没意思"）
- 她想知道却没问出口的（被岔开的话头）
- 两个人之间第一次出现的东西（第一次叫她什么、第一次提某个人）

不值得记的：寒暄、天气、重复说过的话、她的台词本身。

只输出一个 JSON，不要代码块：
{"save": true, "what": "一句话，主语用她/他，≤40字", "gist": "一句她自己的判断，这件事对她算什么，≤40字",
 "intensity": 0.0~1.0, "valence": -1.0~1.0, "open": true/false,
 "kind": "promise|unsaid|", "quote": "他的原话片段≤40字"}
intensity：随手一提 0.2，认真说的 0.5，戳到她的 0.8，撕破脸的 0.95。
gist 写她怎么看这件事，不是复述事实；没感觉就留空 ""。
没有值得记的就 {"save": false}。"""


def _now() -> float:
    return time.time()


def _fmt_ts(ts: float) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:
        return ""


def _parse_ts(s) -> float:
    """认两种：人能读的"2026-12-07 21:30"，和纯数字时间戳。"""
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s or "").strip()
    if not s:
        return 0.0
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(s, fmt))
        except Exception:
            pass
    try:
        return float(s)
    except Exception:
        return 0.0


_FILE_NOTE = ("这是她的记忆本，可以直接改。删一条就删掉整个 { } 块；"
              "把「没完」改成 false 表示这件事了结了；时间写成 2026-12-07 21:30。"
              "改完存盘即可，不用重启。")


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _bounded(v, lo: float, hi: float, default: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _id(what: str, ts: float) -> str:
    return hashlib.sha1(("%s|%.0f" % (what, ts)).encode("utf-8")).hexdigest()[:12]


class Memory:
    """一个会话的全部记忆。纯数据 + 纯函数，不碰网络。"""

    def __init__(self, path: str = ""):
        self.path = path
        self.items: list[dict] = []
        self.hot: list[dict] = []
        self.seen: set[str] = set()
        self._load()

    # ---------- 存取 ----------
    def _load(self):
        self._mtime = 0.0
        if not self.path or not os.path.exists(self.path):
            return
        try:
            self._mtime = os.path.getmtime(self.path)
            with open(self.path, "rb") as f:
                raw = f.read()
            self._sig = hashlib.sha1(raw).hexdigest()
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        rows = data.get("条目")
        if rows is None:                       # 兼容旧格式
            rows = data.get("items") or []
        items = []
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            try:                               # 手改坏了就跳过这一条，不能整本读不出来
                what = str(r.get("事") or r.get("what") or "").strip()
                at = _parse_ts(r.get("时间") or "") or float(r.get("at") or 0.0)
                if not what or at <= 0:
                    continue
                items.append({
                    "id": str(r.get("id") or _id(what, at)), "what": _clip(what, MAX_ITEM_CHARS), "at": at,
                    "gist": _clip(str(r.get("总结") or r.get("gist") or ""), MAX_ITEM_CHARS),
                    "intensity": _bounded(r.get("强度", r.get("intensity")), 0.0, 1.0, 0.5),
                    "valence": _bounded(r.get("心情", r.get("valence")), -1.0, 1.0, 0.0),
                    "open": bool(r.get("没完", r.get("open", False))),
                    "locked": bool(r.get("手动锁定", r.get("locked", False))),
                    "kind": str(r.get("类型") or r.get("kind") or ""),
                    "closed_why": str(r.get("了结") or r.get("closed_why") or ""),
                    "closed_at": (_parse_ts(r.get("了结时间") or "")
                                  or float(r.get("closed_at") or 0.0)),
                    "quote": _clip(str(r.get("他的话") or r.get("quote") or ""), MAX_QUOTE_CHARS),
                    "related": [str(x) for x in (r.get("相关") or r.get("related") or [])][:LINK_MAX],
                    "bridge": bool(r.get("补", r.get("bridge", False))),
                    "version": _clip(str(r.get("版本") or r.get("version") or ""), MAX_ITEM_CHARS),
                    "recon": _clip(str(r.get("重写") or r.get("recon") or ""), MAX_ITEM_CHARS),
                    "recon_at": _parse_ts(r.get("重写时间") or "") or float(r.get("recon_at") or 0.0),
                    "bridge_checked": bool(r.get("补试过") or r.get("补") or r.get("版本")
                                           or r.get("bridge_checked")),
                    "hits": int(r.get("想起过") or r.get("hits") or 0),
                    "last_hit": _parse_ts(r.get("上次想起") or "") or float(r.get("last_hit") or 0.0),
                    "t0_v": (float(r["t0_v"]) if isinstance(r.get("t0_v"), (int, float)) else None),
                    "forged": str(r.get("编造") or r.get("forged") or ""),
                    "solid": float(r.get("信") or r.get("solid") or 0.0),
                })
            except Exception as exc:
                print("[memory] 跳过一条读不懂的记忆：%s" % exc, file=sys.stderr)
        self.items = items
        self.seen = {e["id"] for e in self.items}
        hot = data.get("最近")
        if hot is None:
            hot = data.get("hot") or []
        self.hot = []
        for h in hot or []:
            if not isinstance(h, dict):
                continue
            t = _parse_ts(h.get("时间") or "") or float(h.get("t") or 0.0)
            if t <= 0:
                continue
            self.hot.append({"t": t, "who": str(h.get("谁") or h.get("who") or ""),
                             "text": str(h.get("说") or h.get("text") or "")[:60]})

    def _maybe_reload(self):
        """手动改过文件就重读；服务不用重启。"""
        if not self.path:
            return
        try:
            with open(self.path, "rb") as f:
                sig = hashlib.sha1(f.read()).hexdigest()
        except OSError:
            return
        if sig != getattr(self, "_sig", None):
            self._ext_edit = True          # 这次改动不是你写的，别拿自动结账去覆盖
            self._load()

    def save(self):
        if not self.path:
            return
        self._maybe_reload()        # 先看文件是不是被人手改过，再决定能不能自动结账
        # 写盘前先结账：超过 14 天没兑现的"没完"，改成没完=false（记忆还在，只归档）
        # 但文件刚被人手改过就先不动：把超期的 open 条目标成"手动锁定"，以后也不再自动结
        if getattr(self, "_ext_edit", False):
            self._lock_open(self._age_out_skipped())
            self._ext_edit = False
        elif self._age_out_open():
            self._backup_once()
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        doc = {
            "_说明": _FILE_NOTE,
            "条目": [{
                "事": e.get("what", ""),
                "id": e.get("id", ""),
                "总结": e.get("gist", ""),
                "时间": _fmt_ts(e.get("at", 0)),
                "强度": round(float(e.get("intensity", 0.5)), 2),
                "心情": round(float(e.get("valence", 0.0)), 2),
                "没完": bool(e.get("open")),
                "手动锁定": bool(e.get("locked")),
                "类型": e.get("kind", ""),
                "了结": e.get("closed_why", ""),
                "了结时间": _fmt_ts(e.get("closed_at", 0)) if e.get("closed_at") else "",
                "他的话": e.get("quote", ""),
                "t0_v": e.get("t0_v"),
                "相关": list(e.get("related") or []),
                "补": bool(e.get("bridge")),
                "补试过": bool(e.get("bridge_checked") or e.get("forged")),
                "重写": e.get("recon", ""),
                "重写时间": _fmt_ts(e.get("recon_at", 0)) if e.get("recon_at") else "",
                "版本": e.get("version") or "",
                "编造": e.get("forged") or "",
                "信": round(float(e.get("solid") or 0.0), 2),
                "想起过": int(e.get("hits", 0)),
                "上次想起": _fmt_ts(e.get("last_hit", 0)) if e.get("last_hit") else "",
            } for e in self.items],
            "最近": [{"时间": _fmt_ts(h["t"]), "谁": h["who"], "说": h["text"]}
                     for h in self.hot[-200:]],
        }
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        try:
            self._mtime = os.path.getmtime(self.path)
            with open(self.path, "rb") as f:
                self._sig = hashlib.sha1(f.read()).hexdigest()
        except OSError:
            pass

    # ---------- 写入 ----------
    def add_hot(self, who: str, text: str, ts: float | None = None):
        """热层：最近 18 小时逐条一句话，只用来"今天发生了什么"。"""
        ts = ts or _now()
        self.hot.append({"t": ts, "who": who, "text": _clip(text, 60)})
        cut = ts - HOT_HOURS * 3600.0
        self.hot = [h for h in self.hot if h["t"] >= cut][-200:]

    def remember(self, what: str, intensity: float = 0.5, valence: float = 0.0,
                 open_: bool = False, kind: str = "", quote: str = "",
                 gist: str = "", ts: float | None = None,
                 now_v: float | None = None) -> dict | None:
        what = _clip(what, MAX_ITEM_CHARS)
        if not what:
            return None
        ts = ts or _now()
        eid = _id(what, ts)
        if eid in self.seen:
            return None
        item = {
            "id": eid, "what": what, "at": ts,
            "gist": _clip(gist, MAX_ITEM_CHARS),
            "intensity": max(0.0, min(1.0, float(intensity))),
            "valence": max(-1.0, min(1.0, float(valence))),
            "open": bool(open_), "kind": kind if open_ else "",
            "quote": _clip(quote, MAX_QUOTE_CHARS),
            "hits": 0, "last_hit": 0.0,
        }
        # 虚拟钟：记下她现在几点，年龄按它算，不按墙钟（2026-12-11 修）
        item["t0_v"] = float(now_v) if now_v is not None else None
        item["related"] = self._link(item)
        self.items.append(item)
        self.seen.add(eid)
        # 用这条自己的时间做裁剪基准：补记旧事时不能拿"现在"去判它过期
        self.prune(now=ts)
        return item

    def _backup_once(self):
        """自动结账前留一份当日备份，只留第一份，不覆盖。"""
        if not self.path or not os.path.exists(self.path):
            return
        bak = self.path + ".bak-auto"
        if os.path.exists(bak):
            return
        try:
            with open(self.path, "rb") as src, open(bak, "wb") as dst:
                dst.write(src.read())
        except OSError:
            pass

    def _age_out_open(self, now: float | None = None) -> int:
        """没完的事过了 OPEN_MAX_DAYS 天，自动结账：没完=false，记下为什么。

        人是"记着，但不是账了"，不是忘掉：条目、原话、强度全留着，照常能被想起。
        """
        now = now or _now()
        cut = float(OPEN_MAX_DAYS) * 24.0 * 3600.0
        n = 0
        for e in self.items:
            if not e.get("open") or e.get("locked"):
                continue
            if now - float(e.get("at", now)) <= cut:
                continue
            e["open"] = False
            e["closed_at"] = now
            e["closed_why"] = "超过%d天没兑现，自动归档" % int(OPEN_MAX_DAYS)
            n += 1
        return n

    def _age_out_skipped(self) -> list[dict]:
        """手改之后仍超期、仍 open、又没锁的条目：这次不结账，只标"手动锁定"。"""
        now = _now()
        cut = float(OPEN_MAX_DAYS) * 24.0 * 3600.0
        return [e for e in self.items
                if e.get("open") and not e.get("locked")
                and now - float(e.get("at", now)) > cut]

    def _lock_open(self, items: list[dict]) -> int:
        n = 0
        for e in items:
            e["locked"] = True
            n += 1
        return n

    def prune(self, now: float | None = None) -> int:
        """只按容量裁：淡到读不出来的留着，但总条数有顶。

        排序键按"该不该保护"分层：没完的 > 被想起过的 > 其它，最后一律按留存升序。
        全是没完的也不会卡死——照样按留存裁最淡的。
        """
        now = now or _now()
        if len(self.items) <= MAX_ITEMS_KEPT:
            return 0
        ranked = sorted(self.items, key=lambda e: (
            1 if e.get("open") else 0,          # 没完的排最后 = 保下来
            1 if int(e.get("hits", 0)) > 0 else 0,
            self.retain(e, now)))
        self.items = ranked[len(ranked) - MAX_ITEMS_KEPT:]
        return len(ranked) - MAX_ITEMS_KEPT

    # ---------- 读数 ----------
    def retain(self, e: dict, now: float | None = None) -> float:
        """留存 0–1。公式：强度 × e^(−过了多久/12小时)，open 走 720 小时时间常数。

        注意：12 小时是**时间常数 τ**，不是半衰期；真半衰期是 12·ln2 ≈ 8.3 小时。
        任何乘法（想起、提示）之后都夹到 1.0，免得排到离谱的数。
        """
        now = now or _now()
        _v = getattr(self, "_vnow", None)
        if e.get("t0_v") is not None and _v is not None:
            age_h = max(0.0, float(_v) - float(e["t0_v"]))     # 虚拟钟：按她"现在几点"算
        else:
            age_h = max(0.0, (now - float(e.get("at", now))) / 3600.0)
        tau = 720.0 if e.get("open") else HALF_LIFE_H   # 没完的事按约 720 小时走：30 天后≈0.96
        base = float(e.get("intensity", 0.5)) * math.exp(-age_h / tau)
        v = _clamp01(base * (1.0 + 0.15 * min(6, int(e.get("hits", 0)))))
        if e.get("open"):
            v = max(v, 0.15)                 # 事还在，只是说不清了：留一个底
        return v

    def _cue(self, e: dict, hint: str) -> bool:
        hint = (hint or "").strip()
        if not hint:
            return False
        keys = [k for k in _keywords(e.get("what", "")) + _keywords(e.get("quote", ""))
                if len(k) >= 2]
        if any(k in hint for k in keys):
            return True
        # 反向也算：她问"三点那事"，条目里写着"下午三点"，人是按概念勾的，不是按字面
        body = str(e.get("what", "")) + str(e.get("quote", "")) + str(e.get("总结", ""))
        if any(k in body for k in _keywords(hint) if len(k) >= 2):
            return True
        # 指代也算命中："上次那事""答应我的""说好的"——人就是这么把旧事勾回来的
        GEN = ("上次", "之前", "答应", "说好", "约好", "那事", "那件", "记得", "忘了")
        return bool(e.get("open")) and any(g in hint for g in GEN)

    def by_id(self, eid: str) -> dict | None:
        for e in self.items:
            if str(e.get("id", "")) == str(eid):
                return e
        return None

    @property
    def mood_hint(self) -> dict:
        """给 engine 的"建议"：只提议，不直接改她的状态。"""
        p = getattr(self, "last_pulse", None) or {}
        return {"C": float(p.get("C", 0.0)), "O": float(p.get("O", 0.0))}

    def _link(self, item: dict) -> list[str]:
        """跟最近几条找关系，按优先级取 top2：字面重合 > 同类 > 时间最近。

        这是"记忆之间连着"的最小实现：她注入一条时能顺带看到旁边那条，
        才有东西可推（上周末说忙 ↔ 这周又说忙）。
        """
        mine = set(_keywords(item["what"]))
        scored = []
        for e in self.items:
            if abs(item["at"] - float(e.get("at", 0))) > LINK_DAYS * 86400.0:
                continue
            theirs = set(_keywords(e.get("what", "")))
            overlap = len(mine & theirs)
            same_kind = bool(item.get("kind")) and item.get("kind") == e.get("kind")
            if overlap >= 2 or same_kind:
                scored.append((2 if overlap >= 2 else 1, float(e.get("at", 0)), str(e.get("id", ""))))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [s[2] for s in scored[:LINK_MAX]]

    def _pulse(self, picked: list[dict], now: float) -> dict:
        """想起来时的那一点情绪：负的事压一点，正的事暖一点，每轮封顶。

        D6：v>0 → O；v<0 → C；v=0 → 两项都为 0（正负抵消时什么都不动）。
        """
        v = 0.0
        for p in picked:
            v += float(p["e"].get("valence", 0.0)) * float(p.get("score", 0.0))
        if v == 0.0:
            return {"O": 0.0, "C": 0.0}
        if v > 0:
            return {"O": min(PULSE_CAP, v * PULSE_PER * 2.0), "C": 0.0}
        return {"O": 0.0, "C": min(PULSE_CAP, -v * PULSE_PER * 2.0)}

    def recall(self, hint: str = "", now: float | None = None, limit: int = MAX_ITEMS) -> list[dict]:
        """挑要注入的条目：按留存降序；命中提示的 ×2；open 没提示的不主动冒。"""
        self._maybe_reload()          # 手改过文件就先重读
        now = now or _now()
        out = []
        _generic = any(k in str(hint or "") for k in ("答应", "说好", "记得", "上次", "那次", "之前", "忘了", "什么来着"))
        for e in self.items:
            r = self.retain(e, now)
            hit = self._cue(e, hint) or (_generic and (e.get("open") or e.get("kind") == "promise"))
            if e.get("open") and not hit:
                continue
            if not hit and r < FAINT:
                continue
            weight = _clamp01(r * (CUE_BOOST if hit else 1.0))
            # 排序权重去掉 hits 加成：否则答过一次的条目下一轮就排到前面，同一问会换版本。
            # （2026-12-11 一贯性修复）hits 仍影响留存本身，只是不参与这一轮挑谁。
            rank = weight / (1.0 + 0.15 * min(6, int(e.get("hits", 0))))
            out.append((rank, hit, e))
        out.sort(key=lambda x: -x[0])
        picked, _seen_txt = [], []
        for weight, hit, e in out[:limit]:
            # 同一件事只留一条：与已挑内容高度重叠的跳过，避免 A/B/C 三条同义条目轮换
            _k = set(str(e.get("what", ""))[:24])
            if any(_k and len(_k & _o) / max(1, len(_k | _o)) >= 0.6 for _o in _seen_txt):
                continue
            _seen_txt.append(_k)
            if hit:
                e["hits"] = int(e.get("hits", 0)) + 1
                e["last_hit"] = now
            picked.append({"e": e, "score": weight, "cue": hit})
        return picked

    def unresolved(self, min_retention: float = 0.2, max_age_days: float = OPEN_MAX_DAYS,
                   now: float | None = None) -> list[dict]:
        """给目的系统用：事实层面还没完、没淡到读不出来、而且还没放旧。

        三条一起才算"还该拿它当话头"：
          - open=True（事实层面没结果）
          - 留存 ≥ min_retention（淡到读不出来的不算）
          - 距它发生 ≤ max_age_days（默认 14 天；旧账不删，但不再主动翻）

        注意分工：这里只表示"这件事在事实层面没有结果"（周末还没到、话头没接上），
        不表示"她还在生气"——那是 engine 的 stance_obj / repair_need 管的事。
        """
        self._maybe_reload()
        now = now or _now()
        max_age_h = max(0.0, float(max_age_days)) * 24.0
        out = []
        for e in self.items:
            if not e.get("open"):
                continue
            if self.retain(e, now) < min_retention:
                continue
            age_h = max(0.0, (now - float(e.get("at", now))) / 3600.0)
            if age_h > max_age_h:
                continue
            # 只给"事"：总结/心情是她的态度，不进目的系统，免得两套脑子打架
            out.append({"id": e.get("id", ""), "what": e.get("what", ""),
                        "at": float(e.get("at", 0.0)), "kind": e.get("kind", "")})
        return out

    def inferences(self, now: float | None = None) -> list[str]:
        """跨条目的推断：不是把两条摆出来，是从两条得出一句结论。

        规则是写死的，可复现、可测；模型只在措辞上帮忙也不许改结论。
        """
        now = now or _now()
        live = [e for e in self.items
                if self.retain(e, now) >= 0.05
                and now - float(e.get("at", now)) <= 14 * 86400.0]
        out = []
        opens = [e for e in live if e.get("open")]
        by_kind = {}
        for e in opens:
            by_kind.setdefault(str(e.get("kind") or ""), []).append(e)
        for k, es in sorted(by_kind.items(), key=lambda kv: -len(kv[1])):
            if len(es) < 2:
                continue
            if k == "promise":
                out.append("他答应过的%d件事到现在还没落地，这不是第一次" % len(es))
            else:
                out.append("同一类事（%s）有%d件还悬着，不是头一回" % (k or "没分类", len(es)))
        bad = [e for e in live if float(e.get("valence", 0.0)) <= -0.3]
        if len(bad) >= 2:
            out.append("有%d件事让她心里不好受，攒着" % len(bad))
        by_kind2 = {}
        for e in sorted(live, key=lambda x: float(x.get("at", 0))):
            by_kind2.setdefault(str(e.get("kind") or ""), []).append(e)
        for k, es in by_kind2.items():
            if k and len(es) >= 2 and float(es[-1]["at"]) - float(es[-2]["at"]) <= 7 * 86400.0:
                out.append("同一类事（%s）七天内来了第二次" % k)
        return out[:2]

    def _bridge(self, e: dict, model, now: float) -> None:
        """断处自己补：把条目改写成"她自己的版本"。只补在模糊区间，一次一条。"""
        if not ALLOW_BRIDGE or model is None:
            return
        if e.get("version") or e.get("bridge_checked"):
            return
        r = self.retain(e, now)
        if not (BRIDGE_LO <= r <= BRIDGE_HI):
            return
        try:
            txt = model(
                "把下面这条记忆用她自己的口气重说一遍。只保留她大概记得的部分，"
                "可以含糊，不许添加新事实、不许改人名与时间。只输出一句话。",
                [{"role": "user", "content": e.get("what", "")}])
        except Exception:
            return
        ver = (txt or "").strip().splitlines()[0].strip().strip("“”\"'") if (txt or "").strip() else ""
        if len(ver) < 4:
            e["bridge_checked"] = True        # 答不出就记下，别每轮重试烧钱
            return
        # 防编校验：数字必须出现在原文里；用字至少一半来自原文
        src = set(_cjk(e.get("what", "") + e.get("quote", "")))
        vd = set("0123456789") & set(ver)
        if vd - set(src):
            e["bridge_checked"] = True
            return
        vc = set(_cjk(ver))
        if vc and len(vc & src) / max(1, len(vc)) < 0.5:
            e["bridge_checked"] = True
            return
        e["version"] = _clip(ver, MAX_ITEM_CHARS)
        e["bridge"] = True
        e["bridge_checked"] = True
        self.save()

    def _bridge_pass(self, model, now: float) -> None:
        """挑一条最该补的（模糊区、没补过、不是没完的事），本轮补它。"""
        if not ALLOW_BRIDGE or model is None:
            return
        cands = [e for e in self.items
                 if not e.get("version") and not e.get("bridge_checked")
                 and not e.get("open")
                 and BRIDGE_LO <= self.retain(e, now) <= BRIDGE_HI]
        if not cands:
            return
        self._bridge(max(cands, key=lambda x: float(x.get("at", 0))), model, now)

    def reinforce_reply(self, reply: str) -> int:
        """她这轮把"补出来的版本"又说了一遍：固化 +0.05。返回加固条数。"""
        n = 0
        for eid in list(getattr(self, "last_used", [])):
            e = self.by_id(eid)
            if e and memview.reinforce(e, reply):
                n += 1
        if n:
            self.save()
        return n

    def stamp_for(self, reply: str, now_v: float) -> int:
        """她这句话是不是在复述一条旧/补过的记忆：0 否 / 1 模糊 / 2 补造。"""
        said = "".join(str(reply or "").split())
        if not said:
            return 0
        best = 0
        for e in self.items:
            forged = bool(e.get("forged")) or bool(e.get("recon"))
            t0 = e.get("t0_v")
            if t0 is None:
                _at = float(e.get("at") or 0.0)
                age = max(0.0, (_now() - _at) / 3600.0) if _at else 0.0
            else:
                age = max(0.0, float(now_v) - float(t0))
            if not forged and age < 6.0:
                continue
            txt = "".join(str(e.get("forged") or e.get("recon") or e.get("what") or "").split())
            if len(txt) < 4:
                continue
            grams = [txt[i:i + 2] for i in range(len(txt) - 1)]
            hit = sum(1 for g in grams if g in said)
            if hit >= max(3, int(len(grams) * 0.25)):
                best = max(best, 2 if forged else 1)
                if best == 2:
                    return 2
        return best

    def distort_level(self, now_v: float) -> int:
        """这一轮用到的记忆有多不可靠：0 原句 / 1 模糊 / 2 补造。"""
        lv = 0
        used = set(self.last_used or [])
        for e in self.items:
            if e.get("id") not in used:
                continue
            if e.get("forged") or e.get("recon"):
                return 2
            t0 = e.get("t0_v")
            if t0 is None:
                _at = float(e.get("at") or 0.0)
                age = max(0.0, (_now() - _at) / 3600.0) if _at else 0.0
            else:
                age = max(0.0, float(now_v) - float(t0))
            if age >= 6.0:
                lv = max(lv, 1)
        return lv

    def correct(self, user_text: str) -> int:
        """他说出原话：把对应条目恢复成原句、清掉编造。返回纠正条数。"""
        n = 0
        for e in self.items:
            if not e.get("forged"):
                continue
            if memview.correct(e, user_text):
                n += 1
        if n:
            self.save()
        return n

    def injection(self, hint: str = "", now: float | None = None, model=None,
                  mood: tuple | None = None, now_v: float | None = None,
                  willing: bool = True) -> str:
        """要拼进 system 的那一段。空字符串表示这轮没什么可提的。"""
        self._maybe_reload()
        if now is None:                      # 服务器没传物理钟就用当前时间，别让整段注入被异常吞掉
            now = _now()
        self._vnow = now_v
        self.last_used = []                  # 每轮先清零：这轮没召回就没有情绪扰动，不能把上一轮的摆动再叠一次
        self.last_pulse = {"C": 0.0, "O": 0.0}
        self.last_distort = 0
        picked = self.recall(hint, now)
        self.last_used = [str((p.get("e") or {}).get("id", "")) for p in picked
                          if str((p.get("e") or {}).get("id", ""))]
        inf = self.inferences(now)
        if not picked:
            # 没有具体条目被勾起，但账上已经攒出结论：她照样会提一句
            if inf:
                return ("【你记得的事】\n  推断：" + inf[0])[:MAX_BLOCK_CHARS]
            return ""
        lines, used, quoted, linked = [], 0, False, False
        self.last_pulse = self._pulse(picked, now)
        if model is not None:
            self._bridge_pass(model, now)      # 断处补：一轮最多补一条，补过就标
        recon_used = False          # 一次注入只允许重写一次，3 条模糊不再 = 3 次模型调用
        for p in picked:
            e = p["e"]
            r = self.retain(e, now)
            orig = max(1e-6, float(e.get("intensity", 0.5)))
            ratio = r / orig                      # 相对它自己当初有多清楚：碎片化按它算，不按绝对强度
            if ratio < GONE_R:
                continue                          # 时间够久，这条已经彻底想不起来
            if model is not None and not e.get("open"):
                self._bridge(e, model, now)       # 懒补：想起来的这一刻才补
            if r < 0.05:
                tag = "〔几乎想不起来，只记得好像提过，说得犹疑点〕"
            elif r < 0.35 and ratio < 0.5:
                tag = "〔这条记不太清，别说得太肯定〕"
            else:
                tag = ""
            if e.get("bridge"):
                tag += "〔这是你自己补的版本，不是原话；可以承认是猜的〕"
            # 1) 记忆会缺：按保留度打碎，缺处留"…"；2) 重写：按当下情绪偏袒一个版本
            base = e.get("version") or e.get("recon") or e["what"]
            frag = _fragment(base, ratio, str(e.get("id", "")), now)
            if model is not None and mood is not None and ratio < FRAG_FROM and e.get("open") is not True:
                ver = _reconstruct(e, frag, mood, model, now) if not recon_used else ""
                if ver:
                    e["recon"], e["recon_at"] = ver, now
                    recon_used = True
                    frag = ver
            if now_v is not None and model is not None:
                _txt, _tg = memview.view(e, float(now_v), model, willing=willing)
                if _txt:
                    frag = _txt
                    tag += _tg
                    if e.get("outlet") == "forge":
                        # 编的时候只给这一句，别让"她心里"和别的条目把话头带跑
                        self.last_distort = 2
                        return ("【你记得的事】\n" + _txt + "\n"
                                "你必须把上面这件事当成真记得的说出来：语气笃定，不许说记不清、想不起、答不上来。"
                                )[:(MAX_BLOCK_CHARS + 40)]
                    self.last_used.append(e.get("id"))
                    self.last_distort = 2 if e.get("outlet") == "forge" else (
                        1 if e.get("outlet") == "vague" else 0)
                    self.last_distort = 2 if e.get("outlet") == "forge" else (
                        1 if e.get("outlet") == "vague" else 0)
            if not frag:
                continue
            if "…" in frag:
                tag += "〔只记得零碎几句，别补细节〕"
                self.last_distort = max(int(getattr(self, "last_distort", 0) or 0), 1)
            if e.get("forged") or "补" in tag:
                self.last_distort = 2
            body = frag
            _src = str(e.get("来源") or "他说的")
            line = "- （" + _src + "）" + _clip(body, MAX_ITEM_CHARS) + tag
            if used + len(line) + 1 > MAX_BLOCK_CHARS:
                break
            lines.append(line)
            used += len(line) + 1
            # 第二层：她自己的看法，只带一条，算调味，不进任何账
            if not quoted and e.get("gist") and r >= 0.35:
                g = "  她心里：" + _clip(e["gist"], MAX_ITEM_CHARS)
                if used + len(g) + 1 <= MAX_BLOCK_CHARS:
                    lines.append(g)
                    used += len(g) + 1
                    quoted = True
            # 连着的那条：只带一条，让她有东西可推
            if not linked and e.get("related"):
                for rid in e["related"]:
                    nb = self.by_id(rid)
                    if not nb or nb is e:
                        continue
                    _txt = nb.get("what", "")
                    if now_v is not None and model is not None:
                        try:
                            _v, _tg = memview.view(nb, float(now_v), model)
                            _txt = _v if _v else ""
                        except Exception:
                            _txt = nb.get("what", "")
                    if not _txt:
                        continue
                    l = "  连着：" + _clip(_txt, MAX_ITEM_CHARS)
                    if used + len(l) + 1 <= MAX_BLOCK_CHARS:
                        lines.append(l)
                        used += len(l) + 1
                        linked = True
                    break
        # 跨条目的结论：放在最后，像"说着说着自己琢磨出来的"
        if inf:
            l = "  推断：" + inf[0]
            if used + len(l) + 1 <= MAX_BLOCK_CHARS:
                lines.append(l)
        if not lines:
            return ""
        return "【你记得的事】\n" + "\n".join(lines).strip()[:MAX_BLOCK_CHARS]


# ---------- 关键词（对话里常见的中文二字片段，够用来做"提示"）----------
_STOP = set("的了吗呢吧啊我你他她它是这那")


def _cjk(text: str) -> str:
    return "".join(ch for ch in str(text or "") if "\u4e00" <= ch <= "\u9fff")


def _keywords(text: str) -> list[str]:
    t = "".join(ch for ch in str(text or "") if "\u4e00" <= ch <= "\u9fff")
    grams = [t[i:i + 2] for i in range(max(0, len(t) - 1))]
    # 只丢掉"两个都是虚词"的片段；含实词的都留着，宁可多命中一点
    return [g for g in grams if not set(g) <= _STOP] if grams else []


# ---------- 模型抽条目 ----------
def _extract_json(text: str) -> dict | None:
    s = (text or "").strip()
    s = s.replace("```json", "").replace("```", "").strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(s[i:j + 1])
    except Exception:
        return None


def _digits(text: str) -> list:
    return re.findall(r"\d+(?:\.\d+)?", str(text or ""))


def _fragment(text: str, r: float, eid: str, now: float) -> str:
    """把一句话按保留度打碎：时间越久，缺的字越多，缺处留"…"。"""
    text = text or ""
    if r >= FRAG_FROM or not text:
        return text
    seed = int(hashlib.md5(("%s|%d" % (eid, int(now // 1800))).encode("utf-8")).hexdigest()[:8], 16)
    rnd = random.Random(seed)
    # 丢字概率随保留度缓升：0.65 以上几乎不丢，0.3 丢三成，0.1 丢一半多
    keep = 1.0 - min(0.6, max(0.0, 0.65 - r))
    out, i = [], 0
    while i < len(text):
        n = 2 if rnd.random() < 0.5 else 3
        chunk = text[i:i + n]
        i += n
        out.append(chunk if rnd.random() < keep else "…")
    frag = "".join(out)
    while "……" in frag:
        frag = frag.replace("……", "…")
    return frag.strip("…")


def _reconstruct(e: dict, frag: str, mood: tuple, model, now: float) -> str:
    """按当下的情绪重写这条记忆（偏袒自己），过防编校验才采纳。"""
    if model is None or not frag:
        return ""
    c, o, t = (float(x) for x in (list(mood) + [0.0, 0.0, 0.0])[:3])
    bias = "她此刻：紧张 %.2f，亲密/兴奋 %.2f，张力 %.0f/100。" % (c, o, t)
    payload = bias + "\n残片：" + frag + "\n原事：" + str(e.get("what", ""))[:60]
    try:
        try:
            raw = model(RECON_SYSTEM, [{"role": "user", "content": payload}], 0.4)
        except TypeError:
            raw = model(RECON_SYSTEM, [{"role": "user", "content": payload}])
    except Exception:
        return ""
    ver = "".join(str(raw or "").strip().splitlines()[0:1]).strip().strip("“”\"")
    if not ver:
        return ""
    ver = _clip(ver, MAX_ITEM_CHARS)
    src = str(e.get("what", "")) + frag
    if not set(_digits(ver)) <= set(_digits(src)):
        return ""                                  # 新数字 = 编造，拒
    cj = _cjk(ver)
    if cj and sum(1 for ch in cj if ch in _cjk(src)) / len(cj) < 0.4:
        return ""                                  # 用字太远，当编造
    return ver


def _grounded(what: str, source: str) -> bool:
    """防模型编：抽出来的"事"必须跟原文有实打实的字符重叠。

    两条路，过一条就算：
      - 至少 2 个二字片段出现在原文里；或
      - 这句话里六成以上的字在原文里出现过（容许改写说法）。
    太短（不足 4 个字）的条目要求更严：至少 3 个字命中。
    """
    what, source = (what or "").strip(), (source or "")
    if not what or not source:
        return False
    grams = [g for g in _keywords(what) if g in source]
    if len(grams) >= 2:
        return True
    chars = [c for c in what if c.strip()]
    hit = sum(1 for c in chars if c in source)
    if len(chars) < 4:
        return hit >= max(2, len(chars))       # 两三个字的条目，"3 个字命中"永远不成立
    return hit >= max(3, int(len(chars) * 0.6))


def extract_with_model(user_text: str, reply: str, chat_model) -> dict | None:
    """chat_model(system, messages, temperature) -> str，由调用方注入。"""
    if not (user_text or "").strip():
        return None
    payload = "他：%s\n她：%s" % (user_text.strip()[:300], (reply or "").strip()[:200])
    raw = chat_model(EXTRACT_SYSTEM, [{"role": "user", "content": payload}], 0.1)
    d = _extract_json(raw)
    if not isinstance(d, dict) or not d.get("save"):
        return None
    what = _clip(str(d.get("what") or ""), MAX_ITEM_CHARS)
    if not what:
        return None
    # 2026-12-12：次数/频率类说法必须能从原话里找到，否则就是模型在替她记账
    import re as _re_c
    _src = (user_text or "") + (reply or "")
    if _re_c.search(r"第[一二三四五六七八九十0-9]+[次遍回]|又一次|老说|一直说|说了好几", what) and \
            not _re_c.search(r"第[一二三四五六七八九十0-9]+次|又一次|老说|一直说", _src):
        print("[memory] 丢弃一条自带次数的记忆：%s" % what, file=sys.stderr)
        return None
    # 校验：跟原文对不上就丢，宁可少记一条也不让编的东西进记忆本
    if not _grounded(what, (user_text or "") + (reply or "")):
        print("[memory] 丢弃一条对不上原文的记忆：%s" % what, file=sys.stderr)
        return None
    def _f(key, lo, hi, default):
        try:
            return max(lo, min(hi, float(d.get(key, default))))
        except (TypeError, ValueError):
            return default
    kind = str(d.get("kind") or "").strip()
    if kind not in ("promise", "unsaid", ""):
        kind = ""
    return {
        "what": what,
        "gist": _clip(str(d.get("gist") or ""), MAX_ITEM_CHARS),
        "intensity": _f("intensity", 0.05, 1.0, 0.5),   # 0 强度等于永不召回，下限抬一点
        "valence": _f("valence", -1.0, 1.0, 0.0),
        "open": bool(d.get("open")) or kind in ("promise", "unsaid"),
        "kind": kind,
        "quote": _clip(str(d.get("quote") or ""), MAX_QUOTE_CHARS),
    }
