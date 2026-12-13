# -*- coding: utf-8 -*-
"""对外接口：感官/工具注册表。

设计口径（2026-12-11 与用户定）：
- 只留一层，不绑任何具体硬件；以后接谁都是填一个 http 或 cli。
- 提示词里只出现"能做什么"的一行，不出现实现细节。
- 只读能力（看、听）默认开；非只读（控屏、画图、落盘）默认关，必须显式 enable。
- call() 永远返回 {"ok", "text"}，不抛异常打断对话。

用法：
    from chunfeng.ports import register, http_port, list_ports, call
    register("eye", "eye", "手机相机看一眼", http_port("http://127.0.0.1:9000/look"), readonly=True)
    call("eye", {"seconds": 3})
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

_LOCK = threading.Lock()
_REG = {}          # name -> dict
_TIMEOUT = 8.0

KINDS = ("eye", "hand", "voice", "tray", "draw")


def _norm(kind):
    k = str(kind or "").strip().lower()
    return k if k in KINDS else "hand"


def register(name, kind, desc, runner, readonly=True, enabled=None, timeout=None):
    """注册一个能力。enabled 不给就按 readonly 决定（只读默认开）。"""
    name = str(name or "").strip()
    if not name:
        raise ValueError("port 名字不能为空")
    with _LOCK:
        _REG[name] = {
            "name": name,
            "kind": _norm(kind),
            "desc": str(desc or "").strip(),
            "runner": runner,
            "readonly": bool(readonly),
            "enabled": bool(readonly) if enabled is None else bool(enabled),
            "timeout": float(timeout or _TIMEOUT),
        }
    return name


def unregister(name):
    with _LOCK:
        return _REG.pop(str(name), None) is not None


def enable(name, on=True):
    with _LOCK:
        p = _REG.get(str(name))
        if not p:
            return False
        p["enabled"] = bool(on)
        return True


def ports():
    with _LOCK:
        return [{k: v for k, v in p.items() if k != "runner"} for p in _REG.values()]


def list_ports():
    """给提示词用的一行；没有可用能力就返回空串。"""
    with _LOCK:
        items = [p for p in _REG.values() if p["enabled"]]
    if not items:
        return ""
    label = {"eye": "看", "hand": "动手", "voice": "听/说", "tray": "托盘", "draw": "画"}
    return "；".join("%s（%s）" % (p["desc"] or p["name"], label.get(p["kind"], p["kind"])) for p in items)


def describe():
    with _LOCK:
        return [{"name": p["name"], "kind": p["kind"], "desc": p["desc"],
                 "readonly": p["readonly"], "enabled": p["enabled"]} for p in _REG.values()]


def call(name, args=None, timeout=None):
    """统一调用。永远返回 {"ok": bool, "text": str}，失败只回一句话。"""
    with _LOCK:
        p = _REG.get(str(name))
    if not p:
        return {"ok": False, "text": "没有这个能力"}
    if not p["enabled"]:
        return {"ok": False, "text": "这个能力现在是关着的"}
    t = float(timeout or p["timeout"])
    try:
        out = p["runner"](dict(args or {}), t)
    except Exception as e:                                    # noqa: BLE001
        print("[ports] %s 调用失败：%r" % (p["name"], e), file=sys.stderr)
        return {"ok": False, "text": "调用失败"}
    if isinstance(out, dict):
        return {"ok": bool(out.get("ok", True)), "text": str(out.get("text") or "")}
    return {"ok": True, "text": str(out or "")}


# ---------- 三种适配器 ----------
def http_port(url, method="POST", headers=None, timeout=None):
    """走 HTTP：body 是这个 dict 的 JSON；返回体当 text（截断 4000 字）。"""
    def _run(args, t):
        data = json.dumps(args).encode("utf-8") if method.upper() == "POST" else None
        req = urllib.request.Request(str(url), data=data, method=method.upper(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(req, timeout=min(float(t), 30.0)) as r:
            body = r.read(60000).decode("utf-8", "ignore")
        return {"ok": True, "text": body[:4000]}
    return _run


def cli_port(cmd, timeout=None):
    """走本地命令：argv 列表，返回 stdout。"""
    def _run(args, t):
        argv = list(cmd) + ([str(a) for a in (args.get("args") or [])] if isinstance(args, dict) else [])
        p = subprocess.run(argv, capture_output=True, text=True, timeout=min(float(t), 120.0))
        return {"ok": p.returncode == 0, "text": ((p.stdout or "") + (p.stderr or ""))[:4000]}
    return _run


def py_port(fn, timeout=None):
    """直接本地函数：fn(args: dict) -> str | dict。"""
    def _run(args, t):
        return fn(args)
    return _run


# ---------- 从文件加载声明（可选，不强制） ----------
def load_file(path):
    """ports.json：[{name,kind,desc,readonly,enabled,adapter:"http|cli",url|cmd}]"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return 0
    n = 0
    for it in data if isinstance(data, list) else []:
        try:
            ad = str(it.get("adapter") or "http").lower()
            if ad == "cli":
                runner = cli_port(it.get("cmd") or ["echo", "noop"])
            else:
                runner = http_port(it.get("url") or "", method=it.get("method") or "POST")
            register(it.get("name"), it.get("kind"), it.get("desc"), runner,
                     readonly=bool(it.get("readonly", True)), enabled=it.get("enabled"))
            n += 1
        except Exception as e:                                # noqa: BLE001
            print("[ports] 跳过一条声明：%r" % (e,), file=sys.stderr)
    return n


def _default_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ports.json")


def load_default():
    return load_file(_default_path())


if __name__ == "__main__":
    print(json.dumps(describe(), ensure_ascii=False, indent=1))


# ---- 把能力清单并进这一层（2026-12-12）----
# ports 是唯一的"她手边有什么"；abilities 只做发现与执行。
_KIND = {"camera": "eye", "screen": "eye", "fs": "hand", "http": "eye", "mcu": "hand"}


def _kind_of(aid):
    return _KIND.get(str(aid).split(".")[0], "hand")


def load_all():
    """把 abilities 里声明过的能力（内置三条 + 已安装插件）全部注册成 port。"""
    from .abilities import load_registry, invoke as _invoke, _plugin_specs
    ok, bad = load_registry()
    n = 0
    for spec in ok:
        aid = str(spec.get("id"))
        if aid in _REG:
            continue
        sense = (spec.get("sense") or [])
        desc = " ".join([x for x in sense if x]) or str(spec.get("name") or aid)
        readonly = not (spec.get("writes") or [])

        def _run(args, *_a, _aid=aid, **_k):
            r = _invoke(_aid, args or {}, by_user=True)
            if r.get("ok"):
                d = r.get("data") or {}
                txt = d.get("text") or d.get("sent") or ""
                return {"ok": True, "text": str(txt), "raw": d}
            return {"ok": False, "text": str(r.get("msg") or r.get("error") or "没成")}

        register(aid, _kind_of(aid), desc, _run, readonly=readonly)
        n += 1
    return {"loaded": n, "bad": bad}
