# -*- coding: utf-8 -*-
"""能力接口 v0：一条能力 = 一条 JSON 声明；调用走子进程 JSON 或 HTTP。

设计约束（见《能力接口工程-概要-v0.md》）：
- 本体不认识具体平台，只认能力名。
- 能力跑在独立进程，超时即杀，不拖累主进程。
- 每次调用写流水（abilities.log），返回统一 {ok,data} / {ok,error,msg}。
- 参数只能来自结构化字段，不接受模型自由拼的命令行。
"""
import json
import os
import subprocess
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))   # chunfeng/
ROOT = os.path.dirname(BASE)
REG = os.path.join(ROOT, "abilities.json")
GRANTED = os.path.join(ROOT, "abilities.granted.json")
LOG = os.path.join(ROOT, "abilities.log")

NEED = ("id", "name", "call", "fail")


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


PLUGINS = os.path.join(ROOT, "abilities", "plugins")
SECRETS = os.path.join(ROOT, "abilities.secrets.json")


def _plugin_specs():
    out = []
    if not os.path.isdir(PLUGINS):
        return out
    for d in sorted(os.listdir(PLUGINS)):
        f = os.path.join(PLUGINS, d, "plugin.json")
        if os.path.isfile(f):
            try:
                out.append(json.load(open(f, encoding="utf-8")))
            except Exception:
                pass
    return out


def _secrets(pid):
    try:
        return (json.load(open(SECRETS, encoding="utf-8")) or {}).get(pid) or {}
    except Exception:
        return {}


def load_registry():
    """读注册表并校验；坏条目直接拒绝加载，不让它进来。"""
    raw = _load_json(REG, {})
    items = list((raw.get("abilities") if isinstance(raw, dict) else None) or [])
    items += _plugin_specs()
    ok, bad = [], []
    for it in items or []:
        miss = [k for k in NEED if not it.get(k)]
        if miss:
            bad.append({"id": it.get("id", "?"), "why": "缺字段 " + ",".join(miss)})
            continue
        call = it.get("call") or {}
        if call.get("type") == "stdio":
            cmd = call.get("cmd")
            if not cmd:
                bad.append({"id": it["id"], "why": "stdio 缺 cmd"})
                continue
        elif call.get("type") != "http":
            bad.append({"id": it["id"], "why": "call.type 只能是 stdio/http"})
            continue
        ok.append(it)
    return ok, bad


def granted_ids():
    g = _load_json(GRANTED, {})
    return set((g or {}).get("granted") or [])


def grant(ability_id):
    g = _load_json(GRANTED, {"granted": []})
    s = set(g.get("granted") or [])
    s.add(ability_id)
    g["granted"] = sorted(s)
    with open(GRANTED, "w", encoding="utf-8") as f:
        json.dump(g, f, ensure_ascii=False, indent=1)
    return True


def _log(row):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _call_stdio(it, args, timeout):
    call = it["call"]
    payload = json.dumps({"id": it["id"], "args": args}, ensure_ascii=False).encode("utf-8")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    for k, v in _secrets(it["id"]).items():
        env["CAP_" + str(k).upper()] = str(v)
    p = subprocess.run([call["cmd"]] + list(call.get("args") or []),
                       input=payload, capture_output=True,
                       timeout=timeout, cwd=call.get("cwd") or ROOT, env=env)
    p = type("P", (), {"returncode": p.returncode,
                       "stdout": p.stdout.decode("utf-8", "replace"),
                       "stderr": p.stderr.decode("utf-8", "replace")})()
    if p.returncode != 0:
        return {"ok": False, "error": "failed", "msg": (p.stderr or "").strip()[:200]}
    try:
        return json.loads((p.stdout or "").strip().splitlines()[-1])
    except Exception:
        return {"ok": False, "error": "bad_output", "msg": (p.stdout or "")[:200]}


def _call_http(it, args, timeout):
    call = it["call"]
    body = json.dumps({"id": it["id"], "args": args}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(call["url"], data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"ok": False, "error": "http", "msg": str(e)[:200]}


def invoke(ability_id, args=None, by_user=False):
    """调用一条能力。返回统一结构，并写流水。

    by_user=False 时，perm=user 的能力会被拒绝（需要先 grant）。
    """
    ok, bad = load_registry()
    it = next((x for x in ok if x["id"] == ability_id), None)
    if it is None:
        return {"ok": False, "error": "unknown", "msg": "没有这条能力：%s" % ability_id}
    perm = str(it.get("perm") or "user")
    if perm == "user" and not by_user and ability_id not in granted_ids():
        return {"ok": False, "error": "denied", "msg": "你没让我用这个：%s" % ability_id}
    timeout = float((it.get("fail") or {}).get("timeout_s") or 15)
    t0 = time.time()
    try:
        if it["call"]["type"] == "stdio":
            res = _call_stdio(it, args or {}, timeout)
        else:
            res = _call_http(it, args or {}, timeout)
    except subprocess.TimeoutExpired:
        res = {"ok": False, "error": "timeout", "msg": (it.get("fail") or {}).get("timeout_s", 15) and
               "对方 %s 秒没回" % timeout}
    except Exception as e:
        res = {"ok": False, "error": "crash", "msg": str(e)[:200]}
    cost_ms = int((time.time() - t0) * 1000)
    res.setdefault("cost", {})
    res["cost"]["ms"] = cost_ms
    _log({"ts": round(time.time(), 3), "id": ability_id, "ok": bool(res.get("ok")),
          "ms": cost_ms, "args": args, "err": res.get("error")})
    return res
