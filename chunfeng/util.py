# 纯工具函数（从 app_fixed.py 原样切出）
import json
import os
import re

def load_memory_card(path):
    """只读一次，返回文本；读不到就返回空字符串（不影响运行）。
    卡里给 QQ 场景写的那几行（按“发送者 QQ 号”判断称呼）在这里没意义，注入前剔掉。"""
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return ""
    keep = [ln for ln in raw.splitlines()
            if "QQ 号为准" not in ln and "发送者行里" not in ln]
    return "\n".join(keep).strip()


# 引擎需要持久化的字段（换会话/刷新后要能接上）


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def sat(x):
    return x / (1.0 + x) if x > 0 else 0.0


def extract_json_object(text):
    """从模型输出里抠出第一个完整的 JSON 对象。

    模型经常把 JSON 包进 ```json 代码块，或者在后面补一句解释；直接 json.loads
    会抛异常、被 except 吞掉，于是整轮事件静默归零。这里先剥围栏，再从第一个
    「{」开始扫平衡括号（认得字符串里的转义），只取第一个完整对象。
    """
    if not text:
        return {}
    cleaned = text.strip()
    cleaned = re.sub(r"^```[A-Za-z]*\s*", "", cleaned)      # 开头的 ```json / ```
    cleaned = re.sub(r"\s*```.*$", "", cleaned, flags=re.DOTALL)  # 收尾的 ``` 及其后废话
    start = cleaned.find("{")
    if start < 0:
        return {}

    depth = 0
    in_str = False
    escaped = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(cleaned[start:idx + 1])
                except json.JSONDecodeError:
                    return {}
                return obj if isinstance(obj, dict) else {}
    return {}
