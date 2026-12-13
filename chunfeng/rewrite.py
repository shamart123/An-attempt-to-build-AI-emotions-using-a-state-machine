# -*- coding: utf-8 -*-
"""句子级重写器：把"不是…而是 / 这不叫 / 这个我认 / 说白了"这类口癖从台词里拿掉。

原则（2026-12-11 用户定）：
- 提示词里只放正例，禁词检测放这里（代码层），不往上下文里塞否定句。
- 只改命中的那一句；改不动就删句，不整段重试。
- 一轮最多改 2 句；不命中零调用。
"""
from __future__ import annotations

import os
import re

ENABLED = os.environ.get("REWRITE", "1") not in ("0", "false", "False")

PATTERNS = [
    (re.compile(r"不是.{0,12}而是"), "not_but"),
    (re.compile(r"这不[叫是]"), "not_call"),
    (re.compile(r"(这个|那句话)?我认(了|下了|下)?"), "admit"),
    (re.compile(r"说白了"), "blunt"),
]

SYS = ("把下面这一句换个说法，意思不变。只输出一句，不超过 40 字。\n"
       "例：原句「这不是生气，而是失望」→ 「失望。比生气难收拾。」")


def hits(text: str) -> list[str]:
    t = str(text or "")
    return [k for rx, k in PATTERNS if rx.search(t)]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？…])", str(text or "").strip())
    return [x for x in parts if x.strip()]


def rewrite(text: str, model=None, max_items: int = 2) -> str:
    """命中才动；model 失败则该句删除。"""
    if not ENABLED or model is None:
        return text
    sents = _sentences(text)
    if not sents:
        return text
    out, done = [], 0
    for s in sents:
        if done >= max_items or not hits(s):
            out.append(s)
            continue
        done += 1
        try:
            new = model(SYS, [{"role": "user", "content": s}], temperature=0.3)
            new = (new or "").strip()
        except Exception:
            new = ""
        if not new or hits(new):
            continue                      # 改不动就删，不整段重试
        out.append(new if new.endswith(("。", "！", "？", "…")) else new + "。")
    res = "".join(out).strip()
    return res or text
