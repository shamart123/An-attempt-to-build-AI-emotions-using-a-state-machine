# -*- coding: utf-8 -*-
"""心事（expect）：她心里挂着的一件还没发生的事。

只做四件事：
1. 记——他说过带时间的承诺/约定，或她自己等着的一件事；
2. 算——到点了没兑现，就是"落空"；
3. 还——他兑现了，就是"兑现"；
4. 限——一个会话最多 8 条，多了先归档最老的；同一句话不重复记。

代码不判断"这话算不算承诺"——那是判定模型的事，这里只存和算。
"""
from __future__ import annotations

import json
import os
import time

KINDS = ("承诺", "期待", "约定")
MAX_ITEMS = 8


def _now() -> float:
    return time.time()


class Expect:
    def __init__(self, path: str):
        self.path = path
        self.sig = 0.0
        self.doc = {"items": []}
        self._load()
        if os.path.exists(path):
            try:
                self.sig = os.path.getmtime(path)
            except OSError:
                pass

    # ---------- 存取 ----------
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.loads(f.read() or "{}")
        except Exception:
            return
        if isinstance(d, dict):
            self.doc["items"] = [x for x in (d.get("items") or []) if isinstance(x, dict)]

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
    def add(self, text: str, due_at: float = 0.0, kind: str = "承诺",
            evidence: str = "", drift: float = 0.0, now: float = 0.0) -> dict | None:
        """记一条。同一句话（text 完全相同且还没结）不重复记；超过上限先归档最老的。"""
        self._maybe_reload()
        text = str(text or "").strip()[:60]
        if not text:
            return None
        for it in self.doc["items"]:
            if it.get("text") == text and it.get("status") == "待":
                return None
        if kind not in KINDS:
            kind = "承诺"
        now = float(now or _now())
        item = {
            "id": "e%d" % int(now * 1000),
            "kind": kind,
            "text": text,
            "due_at": float(due_at or 0.0),
            "status": "待",
            "drift": float(drift or 0.0),
            "evidence": str(evidence or text)[:80],
            "made_at": now,
        }
        self.doc["items"].append(item)
        # 超上限：最老的、已经结的先搬走；都没结就搬最老的
        while len(self.doc["items"]) > MAX_ITEMS:
            done = [x for x in self.doc["items"] if x.get("status") != "待"]
            self.doc["items"].remove(done[0] if done else self.doc["items"][0])
        self.save()
        return item

    def due(self, now: float) -> list[dict]:
        """到点了还没兑现的（due_at>0 且过了），顺手把状态标成'落空'。"""
        self._maybe_reload()
        now = float(now or _now())
        out = []
        for it in self.doc["items"]:
            if it.get("status") != "待":
                continue
            d = float(it.get("due_at") or 0.0)
            if d and now >= d:
                it["status"] = "落空"
                it["missed_at"] = now
                out.append(it)
        if out:
            self.save()
        return out

    def pending(self) -> list[dict]:
        """还没结的（含已落空），按时间正序。"""
        self._maybe_reload()
        return [x for x in self.doc["items"] if x.get("status") in ("待", "落空")]

    def fulfill(self, text: str = "", id: str = "", now: float = 0.0) -> dict | None:
        """兑现：按 id 或按 text 命中最近一条还在等的。"""
        self._maybe_reload()
        now = float(now or _now())
        hit = None
        for it in self.doc["items"]:
            if it.get("status") not in ("待", "落空"):
                continue
            if (id and it.get("id") == id) or (text and it.get("text") == text):
                hit = it
                break
        if not hit:
            return None
        hit["status"] = "兑现"
        hit["done_at"] = now
        self.save()
        return hit

    def nearest(self, keyword: str = "") -> dict | None:
        """最该被提起的一条：未到期优先，其次落空。"""
        self._maybe_reload()
        items = [x for x in self.doc["items"] if x.get("status") in ("待", "落空")]
        if keyword:
            items = [x for x in items if keyword in str(x.get("text", ""))]
        if not items:
            return None
        def _k(x):
            return (0 if x.get("status") == "待" else 1,
                    -float(x.get("due_at") or x.get("made_at") or 0.0))
        return sorted(items, key=_k)[0]
