# -*- coding: utf-8 -*-
"""会话存储：JSON + schema_version。引擎不认识文件，界面不认识引擎内部。"""
import json
import os
import time

from .engine import Loop
from .state import SCHEMA_VERSION, migrate


class SessionStore:
    def __init__(self, base_dir):
        self.base = base_dir
        os.makedirs(self.base, exist_ok=True)

    def path(self, name):
        safe = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip() or "未命名"
        return os.path.join(self.base, safe + ".json")

    def names(self):
        out = []
        for f in os.listdir(self.base):
            if f.endswith(".json"):
                out.append(f[:-5])
        return sorted(out)

    def save(self, name, engine, messages, nick_name="", nature="", last_chat_time=None,
             memory_card=""):
        payload = {
            "schema_version": SCHEMA_VERSION,
            "name": name,
            "messages": messages,
            "nick_name": nick_name,
            "nature": nature,
            "memory_card": memory_card,
            "last_chat_time": time.time() if last_chat_time is None else last_chat_time,
            "engine": engine.dump(),
        }
        tmp = self.path(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path(name))
        return payload

    def load(self, name):
        """返回 dict（含 engine_state），兼容没有 schema_version 的旧档。"""
        with open(self.path(name), encoding="utf-8") as fh:
            raw = json.load(fh)
        data, ver = migrate(raw.get("engine") or {})
        raw["engine_state"] = data
        raw["engine_version"] = ver
        raw.setdefault("messages", [])
        raw.setdefault("nick_name", "")
        raw.setdefault("nature", "")
        raw.setdefault("memory_card", "")
        raw.setdefault("last_chat_time", time.time())
        return raw

    def restore_engine(self, name):
        data = self.load(name)
        eng = Loop()
        # 旧档里被 migrate() 补成 None 的字段，直接用 Loop 的默认值顶上，
        # 否则 float(None) 会在第一轮结算里炸成 500（2026-12-09 抓到）。
        _state = dict(data["engine_state"])
        for k in list(_state):
            if _state[k] is None and hasattr(eng, k):
                _state[k] = getattr(eng, k)
        eng.load(_state)
        # 硬停必须有未完成的修复挂账；否则视为历史遗留的不一致（旧 bug 写坏的文件）
        if getattr(eng, "hard_stop", False) and float(getattr(eng, "repair_need", 0) or 0) <= 0:
            eng.hard_stop = False
        _now0 = time.time()
        _fs = float(getattr(eng, "first_seen", 0.0) or 0.0)
        _t0 = float(getattr(eng, "t", 0.0) or 0.0)
        # 只认两种"不可信"：缺失，或与现在相差不到 2 分钟
        # （后者是旧版本把 Loop() 刚创建时的 time.time() 存进了档）
        if _fs <= 0.0 or abs(_now0 - _fs) < 120.0:
            eng.first_seen = _now0 - _t0 * 3600.0
        # 载入时按真实流逝补推进虚拟钟（不再对齐墙上时钟：跳过/对话推进的时间要留住）
        try:
            _now = time.time()
            _seen = float(getattr(eng, "last_seen", 0.0) or 0.0)
            if _seen <= 0.0:
                # 老档没有 last_seen：不动连续钟 t（这档可能已经跳过时间，
                # 拉回 0–24 会让 block_until_t 永远解不开）。昼/夜由 t_day 自己管。
                pass
            else:
                _gap_s = min(max(0.0, _now - _seen), 7 * 24 * 3600.0)   # 最多补 7 天
                _left = _gap_s / 60.0
                while _left > 0:
                    _n = min(60.0, _left)
                    eng.step("none", _n)
                    _left -= _n
            # 关机/闲置这段时间真的算进去（关系变淡走自己的公式）
            _gap_h = max(0.0, (_now - float(data.get("last_chat_time") or _now)) / 3600.0)
            eng.cool_down(_gap_h)      # 返回值只用于调试/日志，K 已在函数内部改过
            eng.last_seen = _now
            # 拉黑的时间基准：旧档里的单调钟在新进程里无意义，按墙钟剩余重算
            eng.repair_block_clock()
        except Exception:
            pass
        return eng, data

    def delete(self, name):
        p = self.path(name)
        if os.path.exists(p):
            os.remove(p)
            return True
        return False
