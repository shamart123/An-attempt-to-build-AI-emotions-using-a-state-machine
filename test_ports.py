# -*- coding: utf-8 -*-
"""ports 自检：注册/默认开关/调用/失败吞掉/提示词行。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng import ports
from chunfeng.engine import Loop
from chunfeng.prompts import situation


def clean():
    for p in ports.ports():
        ports.unregister(p["name"])


def t_default_on():
    clean()
    ports.register("eye", "eye", "手机相机看一眼", ports.py_port(lambda a: "看见一只杯子"), readonly=True)
    ok = (ports.list_ports() == "手机相机看一眼（看）")
    print("1) 只读默认开：", ok, "->", ports.list_ports())
    return ok


def t_nonread_default_off():
    clean()
    ports.register("screen", "hand", "控屏", ports.py_port(lambda a: "ok"), readonly=False)
    off = (ports.list_ports() == "")
    ports.enable("screen", True)
    on = ("控屏" in ports.list_ports())
    print("2) 非只读默认关、开后才进提示词：", off and on)
    return off and on


def t_call_ok():
    clean()
    ports.register("echo", "hand", "回声", ports.py_port(lambda a: a.get("x", "")), readonly=True)
    r = ports.call("echo", {"x": "hi"})
    ok = r["ok"] and r["text"] == "hi"
    print("3) call 正常返回：", ok, r)
    return ok


def t_call_swallow():
    clean()
    def boom(a):
        raise RuntimeError("x")
    ports.register("boom", "hand", "炸", ports.py_port(boom), readonly=True)
    r = ports.call("boom", {})
    ok = (r["ok"] is False and r["text"] == "调用失败")
    print("4) 异常被吞成一句话：", ok, r)
    return ok


def t_cli():
    clean()
    ports.register("say", "voice", "回声命令", ports.cli_port(["cmd", "/c", "echo", "pong"]), readonly=True)
    r = ports.call("say", {})
    ok = r["ok"] and "pong" in r["text"]
    print("5) cli 适配器：", ok, r["text"].strip()[:20])
    return ok


def t_prompt_line():
    clean()
    e = Loop()
    before = "【你手边有的】" in situation(e)
    ports.register("eye", "eye", "手机相机看一眼", ports.py_port(lambda a: "x"), readonly=True)
    line = [l for l in situation(e).split("\n") if "你手边有的" in l]
    ok = (not before) and bool(line)
    print("6) 提示词只在有端口时出现：", ok, line[0] if line else "")
    return ok


def main():
    ok = True
    for fn in (t_default_on, t_nonread_default_off, t_call_ok, t_call_swallow, t_cli, t_prompt_line):
        ok = fn() and ok
    clean()
    print("ports 自检：", "全部通过" if ok else "有失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
