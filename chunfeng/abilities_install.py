# -*- coding: utf-8 -*-
"""插件安装：`python -m chunfeng.abilities install <目录> [--set k=v ...]`

一个插件就是一个目录：

    my_plugin/
      plugin.json     # 能力声明（同 abilities.json 的一条，额外可写 "secrets": ["api_key"]）
      adapter.py      # 可执行入口：读一行 JSON，写一行 JSON

安装做的事：
1. 校验 plugin.json
2. 拷到 abilities/plugins/<id>/
3. 把 --set 给的密码写进 abilities.secrets.json（不进日志、不进提示词）
4. 调一次 `health`（如果插件支持），把结果打出来
"""
import json
import os
import shutil
import zipfile
import tempfile
import sys

from . import abilities as A

PLUGINS = os.path.join(A.ROOT, "abilities", "plugins")
SECRETS = os.path.join(A.ROOT, "abilities.secrets.json")


def _read(p):
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _write(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def secrets_for(pid):
    try:
        return (_read(SECRETS) or {}).get(pid) or {}
    except Exception:
        return {}


def set_secrets(pid, kv):
    data = {}
    try:
        data = _read(SECRETS) or {}
    except Exception:
        pass
    data.setdefault(pid, {}).update(kv)
    _write(SECRETS, data)


def install(src, sets=None):
    src = os.path.abspath(src)
    _tmp = None
    if os.path.isfile(src) and src.lower().endswith(".zip"):
        _tmp = tempfile.mkdtemp(prefix="plugin_")
        with zipfile.ZipFile(src) as z:
            z.extractall(_tmp)
        # 允许压缩包里再套一层目录
        ent = _tmp
        if not os.path.isfile(os.path.join(ent, "plugin.json")):
            subs = [os.path.join(_tmp, d) for d in os.listdir(_tmp) if os.path.isdir(os.path.join(_tmp, d))]
            if len(subs) == 1:
                ent = subs[0]
        src = ent
    man = os.path.join(src, "plugin.json")
    if not os.path.isfile(man):
        return {"ok": False, "error": "no_manifest", "msg": "目录里没有 plugin.json"}
    spec = _read(man)
    miss = [k for k in ("id", "name", "call") if not spec.get(k)]
    if miss:
        return {"ok": False, "error": "bad_manifest", "msg": "缺 " + ",".join(miss)}
    pid = str(spec["id"])
    if not os.path.isfile(os.path.join(src, spec["call"].get("entry") or "adapter.py")):
        return {"ok": False, "error": "no_adapter", "msg": "call.entry 指向的文件不存在"}

    dst = os.path.join(PLUGINS, pid.replace("/", "_"))
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)

    spec["call"]["cwd"] = dst
    spec["call"]["type"] = "stdio"
    spec["call"]["cmd"] = spec["call"].get("cmd") or sys.executable
    spec["call"]["args"] = [spec["call"].get("entry") or "adapter.py"]
    _write(os.path.join(dst, "plugin.json"), spec)

    sets = sets or {}
    need = [s for s in (spec.get("secrets") or []) if s not in sets]
    if sets:
        set_secrets(pid, sets)
    have = secrets_for(pid)
    missing = [s for s in (spec.get("secrets") or []) if not have.get(s)]

    health = A.invoke(pid, {"op": "health"}, by_user=True)
    return {"ok": True, "id": pid, "dir": dst, "need_secrets": need,
            "missing_secrets": missing, "health": health}


def main(argv):
    if not argv or argv[0] != "install":
        print("用法：python -m chunfeng.abilities install <插件目录> [--set key=value ...]")
        return 2
    src = argv[1]
    sets = {}
    i = 2
    while i < len(argv):
        if argv[i] == "--set" and i + 1 < len(argv):
            k, _, v = argv[i + 1].partition("=")
            sets[k] = v
            i += 2
        else:
            i += 1
    r = install(src, sets)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
