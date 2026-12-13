# -*- coding: utf-8 -*-
"""能力接口 v0 自检：注册表 / 权限 / 三种调用 / 失败语义 / 流水。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from chunfeng import abilities  # noqa: E402


def t_registry():
    ok, bad = abilities.load_registry()
    ids = [x["id"] for x in ok and ok or []]
    print("注册表 ok=%d bad=%s ids=%s" % (len(ok), bad, ids))
    return len(ok) >= 3 and not bad and "fs.read" in ids


def t_unknown():
    r = abilities.invoke("nope.nothing")
    print("未知能力 ->", r.get("error"))
    return r.get("ok") is False and r.get("error") == "unknown"


def t_denied():
    # 先确保没授权
    p = abilities.GRANTED
    if os.path.exists(p):
        os.remove(p)
    r = abilities.invoke("fs.read", {"path": "abilities.json"})
    print("未授权 ->", r.get("error"))
    return r.get("error") == "denied"


def t_fs_read():
    abilities.grant("fs.read")
    r = abilities.invoke("fs.read", {"path": "abilities.json"})
    print("fs.read 已授权 -> ok=%s 字数=%d" % (r.get("ok"), len((r.get("data") or {}).get("text") or "")))
    return r.get("ok") is True and "abilities" in ((r.get("data") or {}).get("text") or "")


def t_fs_outside():
    r = abilities.invoke("fs.read", {"path": "C:\\Windows\\win.ini"})
    print("越界读 ->", r.get("error"))
    return r.get("ok") is False and r.get("error") == "denied"


def t_http():
    abilities.grant("http.fetch")
    r = abilities.invoke("http.fetch", {"url": "http://127.0.0.1:8788/health"})
    print("http.fetch -> ok=%s %s" % (r.get("ok"), str((r.get("data") or {}).get("text"))[:60]))
    return r.get("ok") is True


def t_mcu():
    abilities.grant("mcu.echo")
    r = abilities.invoke("mcu.echo", {"text": "开灯"})
    print("mcu.echo ->", r)
    return r.get("ok") is True and (r.get("data") or {}).get("sent") == "开灯"


def t_log():
    if not os.path.exists(abilities.LOG):
        print("流水不存在")
        return False
    lines = [x for x in open(abilities.LOG, encoding="utf-8").read().splitlines() if x.strip()]
    print("流水行数", len(lines))
    return len(lines) >= 3 and all(json.loads(x).get("id") for x in lines[-3:])


def t_agency():
    from chunfeng.agency import consider
    from chunfeng.engine import Loop
    e = Loop()
    use, line = consider(e, "camera.eye")
    print("平常 ->", use, line)
    assert use and line
    e.hard_stop = True
    use2, line2 = consider(e, "camera.eye")
    print("硬停 ->", use2, line2)
    e.hard_stop = False
    e.K = 5.0
    use3, line3 = consider(e, "camera.eye")
    print("K=5 看 ->", use3, line3)
    return use and (not use2) and (not use3) and ("不想" in line2) and ("眼睛" in line3)


def main():
    tests = [t_registry, t_unknown, t_denied, t_fs_read, t_fs_outside, t_http, t_mcu, t_agency, t_log]
    fails = 0
    for t in tests:
        try:
            ok = t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            ok = False
        print(("PASS " if ok else "FAIL ") + t.__name__)
        fails += 0 if ok else 1
    print("abilities v0: %d/%d" % (len(tests) - fails, len(tests)))
    sys.exit(0 if fails == 0 else 1)


if __name__ == "__main__":
    main()
