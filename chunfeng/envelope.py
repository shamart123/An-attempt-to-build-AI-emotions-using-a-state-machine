# -*- coding: utf-8 -*-
"""标准信封：所有来源（网页、串口、蓝牙、插件、以后别的）都塞进这一张表。

一张信封只有六个字段，别的不许加：

    source   来源 id，例如 "web:api" "serial:COM3" "bt:headset"
    action   干了什么，例如 "read" "poll" "list" "call"
    payload  带回什么（字符串；结构化数据先转成 json 字符串）
    ts       时间戳（秒）
    ok       成没成（True / False）
    error    失败原因（ok=True 时为空）

设备类还有两个可选字段：
    stream   是否是一次持续感知（插着的那种）
    meta     额外的小字典（电量、温度、信号强度等），只能放数值
"""
from __future__ import annotations

import json
import time

FIELDS = ("source", "action", "payload", "ts", "ok", "error")


def make(source, action, payload="", ok=True, error="", ts=None, stream=False, meta=None):
    env = {
        "source": str(source),
        "action": str(action),
        "payload": payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False),
        "ts": float(ts if ts is not None else time.time()),
        "ok": bool(ok),
        "error": str(error or ""),
    }
    if stream:
        env["stream"] = True
    if meta:
        env["meta"] = {str(k): float(v) for k, v in meta.items()
                       if isinstance(v, (int, float)) and not isinstance(v, bool)}
    return env


def validate(env):
    """返回问题列表；空列表 = 合格。"""
    bad = []
    if not isinstance(env, dict):
        return ["不是 dict"]
    for f in FIELDS:
        if f not in env:
            bad.append("缺字段 %s" % f)
    if bad:
        return bad
    if not isinstance(env["source"], str) or not env["source"]:
        bad.append("source 必须是非空字符串")
    if not isinstance(env["action"], str) or not env["action"]:
        bad.append("action 必须是非空字符串")
    if not isinstance(env["payload"], str):
        bad.append("payload 必须是字符串")
    if not isinstance(env["ts"], (int, float)):
        bad.append("ts 必须是数字")
    if not isinstance(env["ok"], bool):
        bad.append("ok 必须是布尔")
    if not isinstance(env["error"], str):
        bad.append("error 必须是字符串")
    return bad


def brief(env):
    """一行摘要，给日志和聊天用。"""
    head = "%s·%s" % (env.get("source"), env.get("action"))
    if not env.get("ok"):
        return "%s ✗ %s" % (head, env.get("error") or "失败")
    text = (env.get("payload") or "").replace("\n", " ").strip()
    if len(text) > 40:
        text = text[:40] + "…"
    return "%s → %s" % (head, text or "（空）")


# 三条样例：写死在这里，接口和感知层都拿它们当验收基准
SAMPLES = [
    make("web:api", "read", "接口返回 200，正文 320 字，讲的是一个新插件怎么装。", ok=True),
    make("serial:COM3", "poll", "串口连着，电量 12%，温度 41°C", ok=True, stream=True,
         meta={"battery": 12, "temp": 41}),
    make("bt:headset", "list", "蓝牙耳机在线，信号一般", ok=True, stream=True, meta={"rssi": -72}),
]


if __name__ == "__main__":
    for s in SAMPLES:
        print(validate(s) or "OK", brief(s))
