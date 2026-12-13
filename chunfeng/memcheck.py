"""记忆体检：一条命令看清她现在到底记着什么。

用法（仓库根目录）：
    python -m chunfeng.memcheck
    python -m chunfeng.memcheck 默认          # 只看某个会话
"""
import glob
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from chunfeng.memory import Memory, OPEN_MAX_DAYS  # noqa: E402


def _fmt(ts: float) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:
        return "-"


def report(path: str) -> None:
    m = Memory(path)
    now = time.time()
    items = list(m.items)
    n = len(items)
    if not n:
        print("%-16s 空" % os.path.basename(path))
        return
    ret = [m.retain(e, now) for e in items]
    opens = [e for e in items if e.get("open")]
    locked = [e for e in items if e.get("locked")]
    bridged = [e for e in items if e.get("bridge")]
    linked = [e for e in items if e.get("related")]
    stale_open = [e for e in opens if now - float(e.get("at", now)) > OPEN_MAX_DAYS * 86400]
    faint = sum(1 for r in ret if r < 0.05)
    print("%s" % os.path.basename(path))
    print("  条目 %d（没完 %d，手动锁定 %d，补出来的 %d，有连线的 %d）"
          % (n, len(opens), len(locked), len(bridged), len(linked)))
    print("  平均留存 %.3f   几乎读不出 %d 条   热层 %d 条"
          % (sum(ret) / n, faint, len(m.hot)))
    print("  超 %d 天还标着没完 %d 条%s"
          % (int(OPEN_MAX_DAYS), len(stale_open),
             "（下次写盘会被自动归档）" if stale_open else ""))
    if opens:
        print("  最近的没完：")
        for e in sorted(opens, key=lambda x: -float(x.get("at", 0)))[:3]:
            print("    - %s  %s" % (_fmt(e.get("at", 0)), e.get("what", "")[:34]))
    if items:
        top = max(items, key=lambda e: m.retain(e, now))
        print("  记得最清：%s（%.2f）" % (top.get("what", "")[:34], m.retain(top, now)))


def main(argv) -> int:
    d = os.path.join(HERE, "memory")
    if argv:
        p = os.path.join(d, argv[0] + ".json")
        if not os.path.exists(p):
            print("没有这个会话：%s" % p)
            return 2
        report(p)
        return 0
    files = sorted(glob.glob(os.path.join(d, "*.json")))
    if not files:
        print("还没人存过记忆：%s" % d)
        return 0
    for p in files:
        report(p)
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
