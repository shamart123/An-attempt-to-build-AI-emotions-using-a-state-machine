# -*- coding: utf-8 -*-
"""感知层自检：判得对、写得进、记得住、留得下、收得回。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from chunfeng import envelope, sense  # noqa: E402
from chunfeng.engine import Loop  # noqa: E402


def t_classify_error():
    v = sense.classify(envelope.make("web:x", "read", "", ok=False, error="500"))
    print("错误 →", v)
    return v["urge"] == "avoid" and v["valence"] < 0


def t_classify_good():
    v = sense.classify(envelope.make("web:y", "read", "这个插件挺好用的，谢谢"))
    print("好话 →", v)
    return v["urge"] == "approach" and v["valence"] > 0


def t_classify_battery():
    v = sense.classify(envelope.make("serial:COM9", "poll", "电量 12%", meta={"battery": 12}))
    print("低电量 →", v)
    return v["urge"] == "avoid" and "电量" in v["why"]


def t_apply_writes():
    e = Loop()
    d0, c0 = e.drift, e.C
    r = sense.perceive(e, envelope.make("serial:COM9", "poll", "电量 12%", meta={"battery": 12}),
                       remember_it=False)
    print("写入 →", r["delta"], "drift %.3f→%.3f C %.3f→%.3f" % (d0, e.drift, c0, e.C))
    return e.drift < d0 and e.C > c0


def t_log():
    rows = sense.recent(5)
    print("日志最近 %d 条；最后一条 %s" % (len(rows), json.dumps(rows[-1], ensure_ascii=False)[:90] if rows else "无"))
    return bool(rows) and "valence" in rows[-1]


def t_revoke():
    src = "serial:COM9"
    sense.revoke(src)
    e = Loop()
    d0 = e.drift
    r = sense.perceive(e, envelope.make(src, "poll", "电量 12%", meta={"battery": 12}), remember_it=False)
    ok = bool(r.get("revoked")) and e.drift == d0
    sense.restore(src)
    print("收回 → revoked=%s，drift 未动=%s" % (r.get("revoked"), e.drift == d0))
    return ok


def t_bad_envelope():
    bad = sense.perceive(Loop(), {"source": "x"})
    print("坏信封 →", bad.get("error", "")[:40])
    return bad["ok"] is False and "缺字段" in bad.get("error", "")


def main():
    ts = [t_classify_error, t_classify_good, t_classify_battery, t_apply_writes,
          t_log, t_revoke, t_bad_envelope]
    bad = 0
    for t in ts:
        try:
            ok = t()
        except Exception:
            import traceback
            traceback.print_exc()
            ok = False
        print(("PASS " if ok else "FAIL ") + t.__name__)
        bad += 0 if ok else 1
    print("sense: %d/%d" % (len(ts) - bad, len(ts)))
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    main()
