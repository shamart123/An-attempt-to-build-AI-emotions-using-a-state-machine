"""无 pytest 环境下的最小跑测器：把 test_memory 里所有 t*() 函数跑一遍。

用法（在仓库根目录）：
    python -m chunfeng.tests.run_memory_tests
"""
import importlib
import inspect
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def main() -> int:
    mod = importlib.import_module("chunfeng.tests.test_memory")
    names = sorted(n for n, f in inspect.getmembers(mod, inspect.isfunction)
                   if n.startswith("t") and n[1:2].isdigit())
    failed = []
    for n in names:
        fn = getattr(mod, n)
        with tempfile.TemporaryDirectory() as td:
            os.environ["MEMORY_DIR"] = td
            try:
                params = inspect.signature(fn).parameters
                fn(td) if params else fn()
                print("ok    %s" % n)
            except Exception:
                failed.append(n)
                print("FAIL  %s" % n)
                traceback.print_exc()
    print("\n%d/%d passed" % (len(names) - len(failed), len(names)))
    if failed:
        print("failed:", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
