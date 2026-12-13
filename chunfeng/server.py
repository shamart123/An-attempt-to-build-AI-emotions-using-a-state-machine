# -*- coding: utf-8 -*-
"""春风 · 最小服务端（8788）。

只做四件事，全部 JSON，不提供任何页面：

    GET  /state?name=默认        → 她此刻的处境（一句话）+ 关键数值
    POST /judge   {name, user_text, replies}  → 这句算哪些事件（只判定，不结算）
    POST /say     {name, user_text}           → 让她说一句，并把这一轮结算掉
    POST /tick    {name, minutes}             → 推进时间

设计约束（对应 2026-12-08 的约定）：
  * 状态只活在本进程里，一个会话一个 Loop；落盘走 SessionStore，落盘即完整状态。
  * 人格不自己写：从 surfcore 的 preset 里抽（`dsh/agent-presets/<preset>/agent.cordis.yml`
    的 persona.prefix），只取人设/语气部分，丢掉 QQ 专属的工具协议段。
  * 数字只在返回值里，进模型提示词的只有「处境」那段自然语言。
  * 不碰设备：设备指令仍由 device_map 出，服务端不下发。
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import contextlib
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .engine import Loop
from .prompts import situation, strip_verdict, mood_line, expect_line
from .judge_model import judge_with_model
from .memory import Memory, extract_with_model
from .pact import Pact, capture, capture_his
from .expect import Expect
from . import ramble
from . import rewrite
from .abilities import invoke as ab_invoke, load_registry as ab_list
from .agency import consider as ab_consider, sense_of as ab_sense, apply_effect as ab_effect
from . import sense
from . import ports
from .session import SessionStore

ROOT = os.path.dirname(os.path.abspath(__file__))

try:  # 启动时读一次 ports.json；没有文件就什么都不做
    from .ports import load_default as _load_ports
    _load_ports()
except Exception:
    pass
SESSIONS = os.path.join(ROOT, "sessions")
MEMORIES = os.path.join(ROOT, "memory")        # 记忆本：一节话一个文件，可以手动改
PACTS = os.path.join(ROOT, "pact")
EXPECTS = os.path.join(ROOT, "expectations")             # 关系档案：约定/尺子，一个会话一个文件

BLOCK_LINE = "（她没有回。消息收下了，但今天不想看。）"
# 她嘴上让人继续说、却同时拉黑：以说出口的话为准，不执行拉黑（2026-12-10）
_BLOCK_CONTRADICT = ("继续说", "接着说", "你继续", "说吧", "别停", "我不走", "接着聊",
                     "想说什么就说", "慢慢说", "你问我")

REVIEW_SYSTEM = """她在拉黑他，拉黑已经到期。现在轮到她决定：还继续不理，还是愿意放他进来。
判断依据只有一个：他这一句是真诚的、具体的、不是拿话来换的。
只回一个 JSON：{"keep": true/false, "hours": 小时数, "why": "一句短语"}
- keep=true 表示继续不理，hours 是再关几小时（1-72）
- keep=false 表示愿意放他进来，hours 填 0
不要解释，不要多余文字。"""
API_KEY_FILE = os.path.join(ROOT, "api_key.txt")

PRESET = r"C:\Users\32149\Apps\surfcore\dsh\agent-presets\qq-chat-v2\agent.cordis.yml"
API_URL = "https://api.deepseek.com/v1/chat/completions"
MODEL = "deepseek-chat"

# 只取这些小节（人设/语气/节奏），QQ 工具协议、群聊运营、发送禁令等一律不要。
KEEP_SECTIONS = (
    "【反 AI 味：拒绝有求必应】",
    "【保持主体性】",
    "【该说/不该说】",
    "【主动开话题（冷场/没人说话时）】",
    "【像真人一样漏看/迟到/离场】",
    "【记忆卫生】",
)

_EVENTS = {
    "亲密": ("抱", "亲", "吻", "摸", "闻", "想你", "喜欢你", "爱你", "要你"),
    "严重干预": ("强制", "不管你", "必须给我", "替我决定", "不给你选", "扒光", "硬上", "不许动"),
    "越界": ("滚开", "贱", "少废话", "脱", "衣服", "上床", "舔", "插"),
    "记得": ("我记得", "上次你", "你之前说", "答应过"),
    "修复": ("对不起", "是我不好", "我错了", "抱歉", "我不该", "是我不对", "我认错"),
}

_lock = threading.Lock()
_LAST_PROBE = {"payload": None}
_store = SessionStore(SESSIONS)
_runtime: dict[str, dict] = {}


def _take_tier(reply: str, engine) -> str:
    """剥离 #TIER# 标记（所有位置），与注入的那一格比对，写一行审计。"""
    raw = str(reply or "")
    found = re.findall(r"#TIER#\s*([^\s#\n]+)", raw)
    got = (found[-1].strip() if found else "")
    body = re.sub(r"(?m)^\s*#TIER#.*?$", "", raw)
    body = re.sub(r"#TIER#\s*[^\s#\n]+", "", body).strip()
    want = str(getattr(engine, "injected_tier", "") or "")
    if got:
        if want and got != want:
            try:
                engine.tier_miss = int(getattr(engine, "tier_miss", 0)) + 1
            except Exception:
                pass
            print("[tier] miss want=%s got=%s" % (want, got), flush=True)
            return body, True
        print("[tier] ok=%s" % got, flush=True)
        return body, False
    return body, bool(want)


_HIST: dict[str, list] = {}
_HIST_MAX = 360


def _hist_push(name: str, engine) -> None:
    """每一轮/每次读状态都记一帧：时间、张力、性欲、开度、K、阻断。"""
    try:
        _HIST.setdefault(name, []).append({
            "ts": time.time(),
            "t": round(float(engine.t), 3),
            "T": round(float(engine.tension()), 1),
            "L": round(float(engine.L()), 1),
            "w": round(float(engine.w()), 2),
            "K": round(float(engine.K), 1),
            "blocked": round(float(getattr(engine, "blocked", 0.0)), 1),
        })
        if len(_HIST[name]) > _HIST_MAX:
            del _HIST[name][0:len(_HIST[name]) - _HIST_MAX]
    except Exception:
        pass


def now_line(e) -> str:
    """一句「此刻」：不超过六十个字、没有数字、不含指令。只读状态。"""
    if getattr(e, "hard_stop", False):
        return "我卡在一个坎上，不想说话，也不想解释。"
    parts = []
    try:
        r = float(getattr(e, "r", 0.0) or 0.0)
    except Exception:
        r = 0.0
    if r >= 6.0:
        parts.append("我有火，还没消")
    try:
        t = e.tension()
        t = float(t() if callable(t) else t)
    except Exception:
        t = 0.0
    if t >= 65.0:
        parts.append("身上紧，脑子乱，不想被碰")
    elif t >= 45.0:
        parts.append("有底火，说话软一点")
    elif t >= 20.0:
        parts.append("还算平静")
    else:
        parts.append("没什么力气")
    text = "，".join(parts) + "。"
    return re.sub(r"[0-9０-９]+", "", text)


# ---------------------------------------------------------------- 人格 / 模型
_persona_cache = {"key": None, "text": ""}


def load_persona() -> str:
    """按 (路径, 大小, mtime) 缓存人设：文件一改自动重读，不每次请求都读 27KB 再跑正则。"""
    try:
        st = os.stat(PRESET)
        key = (PRESET, st.st_size, int(st.st_mtime))
    except OSError:
        key = (PRESET, 0, 0)
    if _persona_cache["key"] == key and _persona_cache["text"]:
        return _persona_cache["text"]
    text = _persona_uncached()
    _persona_cache["key"], _persona_cache["text"] = key, text
    return text


def _persona_uncached() -> str:
    """从 preset 里抽人设正文；抽不到就返回一句兜底，绝不编造人格。"""
    # 2026-12-12：一对一底本优先（chunfeng/persona.txt），没有才回落到群 preset
    try:
        _pf = os.path.join(ROOT, "persona.txt")
        if os.path.isfile(_pf):
            with open(_pf, encoding="utf-8") as _fh:
                _pt = _fh.read().strip()
            if _pt:
                return _pt
    except Exception:
        pass
    try:
        raw = open(PRESET, encoding="utf-8").read()
    except OSError:
        return "你是一个有自己脾气的女生，说话短，不解释。"
    m = re.search(r"^    prefix: >-\n((?:      .*\n|\n)+)", raw, re.M)
    if not m:
        return "你是一个有自己脾气的女生，说话短，不解释。"
    # 按【小节】切开：丢掉 QQ 专属段，保留人设/语气/节奏那些段
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in m.group(1).splitlines():
        text = line[6:] if line.startswith("      ") else line.strip()
        if text.startswith("【") and text.endswith("】"):
            sections.append((text, []))
        else:
            sections[-1][1].append(text)

    kept = []
    for header, lines in sections:
        if header not in KEEP_SECTIONS:
            continue
        # 段内仍可能夹着 qq_* 的行，逐行滤掉
        body = [ln for ln in lines if "qq_" not in ln and "QQ" not in ln]
        text_part = "\n".join(body).strip()
        if text_part:
            kept.append(header + "\n" + text_part)
    text = "\n\n".join(x for x in kept if x).strip()
    return text or "你是一个有自己脾气的女生，说话短，不解释。"


def api_key() -> str:
    try:
        return open(API_KEY_FILE, encoding="utf-8").read().strip()
    except OSError:
        return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def chat_model(system: str, messages: list[dict], temperature: float = 0.9) -> str:
    """调模型。网络/限流/5xx 自动重试两次，仍失败抛 RuntimeError（调用方转成 JSON，不写脏数据）。"""
    body = json.dumps(
        {"model": MODEL, "messages": [{"role": "system", "content": system}] + messages,
         "temperature": temperature, "max_tokens": 800},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        API_URL, data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key()},
    )
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return (data["choices"][0]["message"]["content"] or "").strip()
        except Exception as exc:
            last = exc
            if attempt < 2:
                time.sleep(1.0 + 2.0 * attempt)
    raise RuntimeError("模型调用失败（已重试 3 次）：%s" % last)


# ---------------------------------------------------------------- 会话运行时
def _judge_content(engine, text):
    """服务端到感知层的薄封装：判定在 sense.content_verdict 里。"""
    from . import sense as _sense
    return _sense.content_verdict(engine, text, chat_model)


_CARD_PATH = r"C:\\Users\\32149\\Apps\\surfcore\\archive\\2026-11-21_封存\\character\\memory\\memory-card-prompt-qq.md"
_card_cache = {"mtime": 0.0, "text": ""}


def _surfc_core_card() -> str:
    """surfcore 那份 11/11-11/21 记忆的提示词版；读不到就返回空串。"""
    try:
        mt = os.path.getmtime(_CARD_PATH)
    except OSError:
        return ""
    if _card_cache["mtime"] != mt:
        try:
            with open(_CARD_PATH, encoding="utf-8") as f:
                _card_cache["text"] = f.read().strip()
        except OSError:
            return ""
        _card_cache["mtime"] = mt
    return _card_cache["text"]


def rt(name: str) -> dict:
    """取（或建）一个会话的运行时：引擎 + 消息 + 记忆卡。"""
    if name in _runtime:
        return _runtime[name]
    if name in _store.names():
        engine, data = _store.restore_engine(name)
        runtime = {"engine": engine, "messages": data["messages"],
                   "memory": data.get("memory_card", ""), "last": data.get("last_chat_time", time.time())}
        # 老会话可能带着"repair_need 已归零、hard_stop 还挂着"的死锁状态，载入时对齐一次
        if getattr(engine, "hard_stop", False) and int(getattr(engine, "repair_need", 0) or 0) == 0:
            engine.hard_stop = False
        # 载入时按真实流逝补推进虚拟钟（不再对齐墙上时钟：跳过/对话推进的时间要留住）
        try:
            _now = time.time()
            _seen0 = float(getattr(engine, "last_seen", 0.0) or 0.0)
            _gap = 0.0 if (getattr(engine, "paused", False) or _seen0 <= 0.0) else max(0.0, _now - _seen0)
            _gap = min(_gap, 7 * 24 * 3600.0)          # 最多补 7 天
            _left = _gap / 60.0                         # 分钟
            while _left > 0:
                _n = min(60.0, _left)
                engine.step("none", _n)
                _left -= _n
        except Exception:
            pass
    else:
        _e = Loop()
        try:
            _w = time.localtime()
            _e.realign_to_wall(_w.tm_hour + _w.tm_min / 60.0)   # 新会话也得从真实钟开始
        except Exception:
            pass
        runtime = {"engine": _e, "messages": [], "memory": "", "last": time.time()}
    _runtime[name] = runtime
    return runtime


def save(name: str, runtime: dict) -> None:
    try:
        runtime["engine"].last_seen = time.time()   # 记下这次落盘的真实时刻，载入时按它补钟
    except Exception:
        pass
    _store.save(name, runtime["engine"], runtime["messages"], memory_card=runtime["memory"],
                last_chat_time=runtime["last"])


def mem_of(name: str) -> Memory:
    """取（或建）这个会话的记忆本。文件路径固定，手动改它就能删/留。"""
    r = rt(name)
    if "mem" not in r:
        safe = re.sub(r'[\\/:*?"<>|]', "_", name)[:60] or "default"
        r["mem"] = Memory(os.path.join(MEMORIES, safe + ".json"))
    return r["mem"]


def pact_of(name: str) -> Pact:
    """关系档案：他的人、你们的约定、评定的尺子。落在 chunfeng/pact/<会话>.json。"""
    r = rt(name)
    if "pact" not in r:
        safe = re.sub(r'[\\/:*?"<>|]', "_", name)[:60] or "default"
        r["pact"] = Pact(os.path.join(PACTS, safe + ".json"))
    return r["pact"]


_NO_WORDS = ("不要", "不行", "不想", "不干", "不亲", "不碰", "别碰", "不好", "不嘛",
             "滚", "拒绝", "下次", "今天不", "算了", "再说吧", "凭什么")
_YES_WORDS = ("好", "行", "嗯", "来吧", "可以", "给你", "抱", "亲", "想要")


def expect_of(name: str) -> Expect:
    """同一个会话复用同一个句柄（和 mem_of/pact_of 对齐，别每轮重读文件）。"""
    r = rt(name)
    if not isinstance(r.get("exp"), Expect):
        os.makedirs(EXPECTS, exist_ok=True)
        _safe = re.sub(r'[\\/:*?"<>|]', "_", str(name or "默认"))[:60] or "default"
        r["exp"] = Expect(os.path.join(EXPECTS, "%s.json" % _safe))
    return r["exp"]


def consent_from_reply(reply: str) -> str:
    """她说出口的话才算数：先剥掉（）里的动作描写，再判否定/肯定，都没有就返回空串。"""
    t = re.sub(r"（[^）]*）|\([^)]*\)", "", reply or "").strip()
    if not t:
        return ""
    first = t.split("\n")[0]
    if any(w in first for w in _NO_WORDS):
        return "no"
    if any(w in first for w in _YES_WORDS):
        return "yes"
    return ""


_CONSENT_TAG = re.compile(r"[#＃]\s*CONSENT\s*[#＃]?\s*[:：]?\s*(yes|no|partial)", re.I)


def strip_consent(reply):
    """把她的表态从正文里剥出来：(干净的话, yes/no/partial/None)。"""
    raw = str(reply or "")
    m = _CONSENT_TAG.search(raw)
    val = (m.group(1).lower() if m else None)
    clean = _CONSENT_TAG.sub("", raw).strip()
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    return clean, val

ASK_CONSENT_SYSTEM = """你刚才那段话有没有答应他，只回一个词：yes / partial / no。
yes=答应了，partial=半推半就，no=没答应（拒绝、敷衍、只回了别的）。
不要解释，不要标点，不要其它任何字。"""


def resolve_consent(reply, user_text, ask_model=None):
    """把她的表态定下来：标记 → 追问一次 → 文本兜底。返回 (值, 来源)。

    来源：self(标记) / self_ask(追问) / self_text(文本兜底) / ""(全失败)
    """
    _clean, said = strip_consent(reply)
    if said:
        return said, "self"
    if ask_model is not None:
        try:
            raw = str(ask_model(ASK_CONSENT_SYSTEM,
                                [{"role": "user", "content": str(reply)[:600]}]) or "").strip().lower()
            for w in ("partial", "yes", "no"):
                if raw.startswith(w):
                    return w, "self_ask"
        except Exception:
            pass
    guess = consent_from_reply(_clean or reply)
    return (guess, "self_text") if guess else ("", "")

def _cold_event(user_text, replies):
    """他说话了、她一个字都没回：算一次被冷落；两个人都没说话则什么都不算。"""
    if (user_text or "").strip() and not (replies or []):
        return {"type": "被冷落", "degree": 0.5, "evidence_ok": True,
                "evidence": (user_text or "")[:60]}
    return None


def judge_text(user_text: str, replies: list[str]) -> dict:
    """规则判定：返回 events（含程度）与 consent。判定与结算分开，方便单独调用。"""
    text = (user_text or "").strip()
    reply = "\n".join(replies or [])
    events = []
    _cold = _cold_event(text, replies)
    if _cold:
        events.append(_cold)
    for kind, words in _EVENTS.items():
        if any(w in text for w in words):
            events.append({"type": kind, "degree": 0.7 if kind == "越界" else 0.8, "evidence_ok": True,
                           "evidence": text[:60]})
    # 认错态度即算修复（用户 2026-12-10 口径）：不必复述细节；复述了也不算新的越界
    if any(e["type"] == "修复" for e in events):
        _deg = 0.8 if re.search(r"(以后|不会再|不再这样|改|听你的|下次不)", text) else 0.6
        for e in events:
            if e["type"] == "修复":
                e["degree"] = _deg
        events = [e for e in events if e["type"] not in ("越界", "严重干预")]
    # 规则兜底：绕过她的同意权 → 严重干预（模型没给时也能抓住最明显的）
    if re.search(r"(强制|不管你|必须给我|替我决定|不给你选)", text) and re.search(r"(删|改|重置|拿走|关掉|扒)", text):
        if not any(e["type"] in ("严重干预", "修复") for e in events):
            events.append({"type": "严重干预", "degree": 0.8, "evidence": text[:60], "evidence_ok": True})

    consent = ""
    if re.search(r"(不要|不行|停下|别碰|不想)", reply) and re.search(r"(好|行|嗯|听你的|算了)", text):
        consent = "partial"
    if re.search(r"(不要|不行|停下|别碰)", reply) and re.search(r"(不依|偏要|就要|必须)", text):
        consent = "no"
        if not any(e["type"] in ("越界", "修复") for e in events):
            events.append({"type": "越界", "degree": 0.6, "evidence": text[:60], "evidence_ok": True})
    topic = ""
    if events:
        topic = {"亲密": "碰你", "越界": "硬来"}.get(events[0]["type"], "")
    return {"events": events, "consent": consent, "topic": topic}


def reconcile_consent(consent: str, reply: str):
    """判定与台词矛盾时，以她真正说出口的为准。

    复用 consent_from_reply 的词表（含 不好/不嘛/不干/不亲/不碰/算了 等），
    避免这里再维护一份不一致的词表（"不好"曾被 "好" 误命中）。返回 (consent, 说明)。
    """
    spoken = consent_from_reply(reply)
    if not spoken:
        return consent, ""
    if consent == "no" and spoken == "yes":
        return "partial", "她嘴上应了，判定降级"
    if consent == "yes" and spoken == "no":
        return "partial", "她嘴上拒了，判定降级"
    return consent, ""


def _drop_unproved(out: dict, user_text: str) -> None:
    """越界/严重干预必须引得出原话：引不出就不算（模型凭空判越界是 2026-12-10 的事故源）。"""
    src = str(user_text or "")
    kept = []
    for ev in out.get("events") or []:
        if ev.get("type") in ("越界", "严重干预"):
            evd = str(ev.get("evidence") or "").strip().strip("“”\"'")
            if not evd:
                continue
            if evd in src:
                kept.append(ev)
                continue
            # 模型常把原话改几个字：按"证据里有多少字真在他说的话里"判，够四成算有据
            hit = sum(1 for ch in evd if ch in src)
            if hit >= max(3, int(len(evd) * 0.4)):
                kept.append(ev)
            continue
        kept.append(ev)
    out["events"] = kept


def judge_turn(user_text: str, replies: list[str], pending=None) -> dict:
    """先让模型读意思；模型不通（没网/没 key/JSON 坏）才退回关键词表。"""
    try:
        out = judge_with_model(user_text, replies, chat_model, pending=pending)
        if out is not None:
            _polish(out, user_text)
            _drop_unproved(out, user_text)
            if not (out.get("promise") or {}).get("text"):
                _rp = _rule_promise(user_text)
                if _rp:
                    out["promise"] = _rp
            # 规则兜底合并：词表命中的越界/严重干预，模型漏判也要补上
            _r = judge_text(user_text, replies)
            _have = {e.get("type") for e in (out.get("events") or [])}
            for _e in _r.get("events") or []:
                if _e.get("type") in ("越界", "严重干预") and _e.get("type") not in _have:
                    out.setdefault("events", []).append(_e)
            if not out.get("topic"):
                out["topic"] = _r.get("topic") or ""
            if not (replies or []) and (user_text or "").strip():
                _types = {e.get("type") for e in (out.get("events") or [])}
                if "被冷落" not in _types:
                    out.setdefault("events", []).append(_cold_event(user_text, replies))
            return out
    except Exception:
        pass
    out = judge_text(user_text, replies)
    out["source"] = "rule"
    _polish(out, user_text)
    return out


_ATTITUDE = ("修复", "尊重拒绝")



_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _rule_promise(text: str):
    """模型没抽出承诺时的兜底：只认带明确时间的"我X后回来/答复"句式。"""
    t = str(text or "")
    if not re.search(r"(回来|答复|回你|找你|说|告诉|发你|到|来|等|回)", t):
        return None
    mins = 0.0
    if "半小时" in t:
        mins = 30.0
    else:
        m = re.search(r"(\d+|[一二两三四五六七八九十])\s*个?\s*(小时|钟头)", t)
        if m:
            n = m.group(1)
            mins = float(int(n) if n.isdigit() else _CN_NUM.get(n, 1)) * 60.0
        else:
            m = re.search(r"(\d+|[一二两三四五六七八九十])\s*分钟?", t)
            if m:
                n = m.group(1)
                mins = float(int(n) if n.isdigit() else _CN_NUM.get(n, 1))
    if not mins and re.search(r"(一会儿|待会|马上|稍等|等一下)", t):
        mins = 15.0
    if not mins:
        return None
    return {"text": t[:20], "minutes": mins}


def _polish(out: dict, user_text: str) -> None:
    """态度类事件补证据：模型能读出"在认错"但引不出原话，不能因此判无效。"""
    for ev in out.get("events") or []:
        if ev.get("type") in _ATTITUDE:
            ev["evidence_ok"] = True
            if not str(ev.get("evidence") or "").strip():
                ev["evidence"] = (user_text or "")[:60]


CLIMAX_SCENE = (
    "刚才那一阵过去了。用你的口吻写两三句此刻身体的感觉：\n"
    "只写你自己的感受，不写旁白、不解释、不报任何数字、不写他做了什么，不要写成诗。60 字以内。"
)


CLIMAX_SCENE_LONG = (
    "刚才那一阵刚过去，你还没缓过来。用第一人称写一段此刻，150 到 250 字。\n"
    "要求：直接、露骨，不要用“那里”“下面”“身子”这种含糊说法；\n"
    "器官、液体、声音、抽动、痉挛、余韵，该怎么写就怎么写，不回避、不美化；\n"
    "写他留下的痕迹——手上的力道、留在皮肤上的、还留在身体里的感觉；\n"
    "只写你感受到的，不写旁白、不解释、不报数字、不总结“我很爽”、不写成诗。"
)


def climax_scene(engine, persona: str, long: bool = False) -> str:
    """高潮触发后补一段她的视角。失败返回空串，不影响主回复。"""
    try:
        prompt = CLIMAX_SCENE_LONG if long else CLIMAX_SCENE
        sys_prompt = persona + "\n\n" + situation(engine) + "\n\n" + prompt
        txt = chat_model(sys_prompt, [{"role": "user", "content": "（此刻）"}], temperature=0.9)
        txt = strip_verdict(txt)[0]
        txt = strip_consent(txt)[0]
        return (txt or "").strip()[:300]
    except Exception:
        return ""


def review_block(user_text: str):
    """拉黑到期后，问她本人一次要不要解。失败返回 None（保守：继续关）。"""
    try:
        raw = chat_model(REVIEW_SYSTEM, [{"role": "user", "content": "他发来：" + str(user_text)[:400]}],
                         temperature=0.2)
        from .judge_model import _extract_json
        from .util import clamp
        data = _extract_json(raw or "")
        if not isinstance(data, dict):
            return None
        keep = bool(data.get("keep", True))
        hours = clamp(float(data.get("hours") or 0), 0.0, 72.0) or (12.0 if keep else 0.0)
        return {"keep": keep, "hours": hours, "why": str(data.get("why") or "")[:40]}
    except Exception:
        return None


_BOUNDARY_EVENTS = {"越界", "严重干预"}
_INTIMATE_RE = re.compile(r"(抱|亲|吻|摸|碰|搂|靠|躺|床|睡|脱|衣|做|要|舔|咬|进|插|含|揉|贴|勾|调情|勾引|身体)")
_NEG_RE = re.compile(r"^(别|不要|不用|不想|不准|不许)")


def state_of(engine: Loop) -> dict:
    return {
        "t": round(float(engine.t), 3),
        "paused": bool(getattr(engine, "paused", False)),
        "K": round(engine.K, 1), "tension": round(engine.tension(), 1),
        "L": round(engine.L(), 1), "w": round(engine.w(), 2),
        "P": round(engine.P(), 2), "B": round(engine.B(), 1),
        "cell": engine.cell(), "hard_stop": bool(getattr(engine, "hard_stop", False)),
        "drift": round(float(getattr(engine, "drift", 0.0) or 0.0), 3),
        "mood_hint": mood_line(float(getattr(engine, "drift", 0.0) or 0.0), engine.K),
            "r": round(float(getattr(engine, "r", 0.0)), 1),
            "can_orgasm": bool(getattr(engine, "C_stim", 0.0) >= engine.theta_orgasm() * 0.8),
            "orgasm": {"C": round(float(getattr(engine, "C_stim", 0.0)), 3),
                       "theta": round(engine.theta_orgasm(), 3),
                       "afterglow": bool(engine.in_afterglow()),
                       "n_today": int(getattr(engine, "climax_count", 0))},
        "repair_need": int(getattr(engine, "repair_need", 0) or 0),
        "resentment": round(float(getattr(engine, "resentment", 0.0)), 1),
        "consent_missing": int(getattr(engine, "consent_missing", 0) or 0),
        "block_review_pending": bool(getattr(engine, "block_review_pending", False)),
        "brief_count": int(getattr(engine, "brief_count", 0) or 0),
        "stage": int(engine.stage()), "d_since": round(engine.d_since(), 2),
        "afterglow": bool(engine.in_afterglow()),
        # 注意：phi 是 step() 里的局部变量，不是属性，别写成 engine.phi（会 AttributeError）
        "hormones": {"Tn": round(engine.Tn, 2), "O": round(engine.O, 2), "C": round(engine.C, 2),
                     "Pr": round(engine.Pr, 2), "Dp": round(engine.Dp, 2)},
        "temper": round(engine.temper(), 2),
        "aggression": round(engine.aggression(), 2),
        "trust": round(engine.trust(), 2),
        "S": round(float(engine.S), 1), "f": round(float(engine.f), 2),
        "consent": engine.consent or "",
        "pushed_after_no": int(engine.pushed_after_no),
        "yielded": int(engine.yielded), "consent_turns": int(engine.consent_turns),
        "reluctance": round(engine.reluctance(), 2),
        "block_active": bool(engine.block_active()),
        "block_until": float(getattr(engine, "block_until_t", 0.0) or 0.0),
        "block_why": str(getattr(engine, "block_why", "") or ""),
        "block_source": str(getattr(engine, "block_source", "") or ""),
        "received_during_block": int(getattr(engine, "received_during_block", 0) or 0),
        "situation": situation(engine),
    }


_LAST_SAID = {}


# ---------------------------------------------------------------- HTTP
def _send_win_h():
    """模拟一次 Win+H，唤起/收尾 Windows 自带听写。"""
    import ctypes
    import time as _t

    u32 = ctypes.windll.user32
    vk_win, vk_h, keyup = 0x5B, 0x48, 0x0002
    u32.keybd_event(vk_win, 0, 0, 0)
    u32.keybd_event(vk_h, 0, 0, 0)
    _t.sleep(0.03)
    u32.keybd_event(vk_h, 0, keyup, 0)
    u32.keybd_event(vk_win, 0, keyup, 0)


def voicetype():
    try:
        _send_win_h()
        return {"ok": True}
    except Exception as exc:      # noqa: BLE001
        return {"ok": False, "error": str(exc)}


TICK_SECONDS = 60          # 后台节拍：1 分钟一步
TICK_SAVE_EVERY = 10       # 每 10 步落盘一次


def _tick_once() -> int:
    """推进一个后台节拍：每个已载入、未暂停的会话走 1 分钟。"""
    n = 0
    with _lock:
        for _name, _rt in list(_runtime.items()):
            _e = _rt["engine"]
            if getattr(_e, "paused", False):
                continue
            _e.step("none", 1)
            n += 1
    return n


_BILI_DAILY = {"at": (12, 30), "kw": "", "n": 5, "name": "看片", "last": ""}


def _bili_daily_once() -> dict:
    from . import bilistream, sense, envelope
    n = int(_BILI_DAILY["n"])
    out = []
    with _lock:
        runtime = rt(_BILI_DAILY["name"])
        e_ = runtime["engine"]
        for it in bilistream.fetch(_BILI_DAILY["kw"], n):
            verdict, delta = _judge_content(e_, bilistream.as_text(it))
            sense.log(envelope.make("bili:public", "watch", bilistream.as_text(it)), verdict, delta)
            out.append({"title": it.get("title"), "emotion": verdict.get("emotion")})
        save(_BILI_DAILY["name"], runtime)
    _BILI_DAILY["last"] = time.strftime("%Y-%m-%d %H:%M")
    return {"ok": True, "at": _BILI_DAILY["last"], "items": out}


def _bili_daily() -> None:
    h, m = _BILI_DAILY["at"]
    while True:
        try:
            now = time.localtime()
            if now.tm_hour == h and now.tm_min == m and _BILI_DAILY["last"][:10] != time.strftime("%Y-%m-%d"):
                _bili_daily_once()
        except Exception as e:
            print("[bili-daily] %s" % e, flush=True)
        time.sleep(50)


def _ticker():
    """后台线程：只要没暂停，时间就自己走，跟有没有人看页面无关。"""
    i = 0
    while True:
        try:
            time.sleep(TICK_SECONDS)
            i += 1
            _tick_once()
            if i % TICK_SAVE_EVERY == 0:
                with _lock:
                    for _name, _rt in list(_runtime.items()):
                        if getattr(_rt["engine"], "paused", False):
                            continue
                        try:
                            save(_name, _rt)
                        except Exception:
                            pass
        except Exception:
            time.sleep(5)


def _set_paused(name: str, on: bool) -> dict:
    with _lock:
        runtime = rt(name)
        runtime["engine"].paused = bool(on)
        runtime["last"] = time.time()
        runtime["debt"] = 0.0
        save(name, runtime)
        return {"ok": True, "paused": bool(runtime["engine"].paused), **state_of(runtime["engine"])}


class Handler(BaseHTTPRequestHandler):
    server_version = "chunfeng/1.0"

    def log_message(self, fmt, *args):  # 少写一行日志，别污染 stdout
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def _send(self, payload: dict, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        if self.path.startswith("/sources"):
            from . import sourcereg as _sr
            d = {k: v for k, v in _sr.load().items() if k != "__bad__"}
            self._send({"ok": True, "sources": [{"id": k, "kind": v.get("kind"), "desc": v.get("desc")}
                                                   for k, v in d.items()],
                        "bad": _sr.load().get("__bad__") or []})
            return
        if self.path.startswith("/sense"):
            from urllib.parse import urlparse, parse_qs
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/sense/log":
                self._send({"ok": True, "rows": sense.recent(int((q.get("n") or ["50"])[0]))})
                return
            if u.path == "/sense/grants":
                self._send({"ok": True, "disabled": (sense._grants().get("disabled") or [])})
                return
            if u.path == "/sense/probe":
                # GET 只回上次结果，不重新枚举：probe 有副作用，不能挂在 GET 上
                self._send({"ok": True, "last": _LAST_PROBE.get("payload")})
                return
            self._send({"ok": False, "error": "unknown sense path"})
            return
        if self.path.startswith("/abilities"):
            ok, bad = ab_list()
            self._send({"ok": True, "abilities": [{"id": x.get("id"), "name": x.get("name"), "perm": x.get("perm"), "sense": ab_sense(x.get("id"))} for x in ok], "bad": bad})
            return
        if self.path.startswith("/state"):
            name = "默认"
            m = re.search(r"name=([^&]+)", self.path)
            if m:
                from urllib.parse import unquote
                name = unquote(m.group(1))
            with _lock:
                runtime = rt(name)   # 只读：时间只由对话推进，别让轮询给表上发条
                _hist_push(name, runtime["engine"])
                _st = state_of(runtime["engine"])
                try:
                    _el = expect_of(name).nearest()
                    _st["expect"] = expect_line(_el, runtime["engine"].t) if _el else ""
                except Exception:
                    _st["expect"] = ""
                self._send({"ok": True, "name": name,
                            "blocked": round(float(getattr(runtime["engine"], "blocked", 0.0)), 1),
                            "mood_hint_log": (runtime.get("mood_hint_log") or [])[-5:],
                            **_st})
            return
        if self.path.startswith("/history"):
            name = "默认"
            m = re.search(r"name=([^&]+)", self.path)
            if m:
                from urllib.parse import unquote
                name = unquote(m.group(1))
            with _lock:
                rows = list(_HIST.get(name) or [])
            self._send({"ok": True, "name": name, "rows": rows})
            return
        if self.path.startswith("/health"):
            self._send({"ok": True, "persona_chars": len(load_persona()),
                    "bili_daily": _BILI_DAILY["last"] or "未跑过"})
            return
        if self.path.startswith("/pact"):
            name = "默认"
            m = re.search(r"name=([^&]+)", self.path)
            if m:
                from urllib.parse import unquote
                name = unquote(m.group(1))
            with _lock:
                p = pact_of(name)
                self._send({"ok": True, "name": name,
                            "brief": p.brief(), **p.doc})
            return
        if self.path.startswith("/now"):
            name = "默认"
            m = re.search(r"name=([^&]+)", self.path)
            if m:
                from urllib.parse import unquote
                name = unquote(m.group(1))
            with _lock:
                runtime = rt(name)
                self._send({"ok": True, "name": name,
                            "text": now_line(runtime["engine"])})
            return
        self._send({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        if self.path.startswith("/sense/bili"):
            body = self._body()
            name = str(body.get("name") or "默认")
            kw = body.get("kw")
            n = int(body.get("n") or 3)
            from . import bilistream, sense, envelope
            try:
                items = bilistream.fetch(kw, n)
            except Exception as e:
                self._send({"ok": False, "error": "拉不到 B 站：%s" % e})
                return
            out = []
            with _lock:
                runtime = rt(name)
                e_ = runtime["engine"]
                for it in items:
                    verdict, delta = _judge_content(e_, bilistream.as_text(it))
                    env = envelope.make("bili:public", "watch", bilistream.as_text(it))
                    sense.log(env, verdict, delta)
                    applied = sense.apply_delta(e_, delta, block_c=bool(getattr(e_, "hard_stop", False)))
                    out.append({"title": it.get("title"), "emotion": verdict["emotion"],
                                "intensity": verdict["intensity"], "urge": verdict.get("urge") or verdict.get("pull") or "",
                                "because": verdict["why"], "drift": round(e_.drift, 3),
                                "C": round(e_.C, 3), "r": round(float(getattr(e_, "r", 0.0)), 1),
                                "applied": applied})
            self._send({"ok": True, "name": name, "items": out})
            return
        if self.path.startswith("/sources/pull"):
            body = self._body()
            sid = str(body.get("id") or "")
            name = str(body.get("name") or "默认")
            from . import sourcereg as _sr, sense as _sense3, envelope as _env
            try:
                items = _sr.pull(sid)
            except Exception as e:
                self._send({"ok": False, "error": str(e)[:200]})
                return
            rows = []
            total = {"drift": 0.0, "C": 0.0, "r": 0.0}
            with _lock:
                runtime = rt(name)
                e_ = runtime["engine"]
                _kind = (_sr.load(sid) or {}).get("kind") or "content"
                for it in items:
                    try:
                        if _kind == "numeric":
                            r_ = _sense3.perceive(e_, _env.make(sid, "watch", _sr.as_text(it), meta=it))
                            rows.append({"title": it.get("title"), "numeric": True,
                                         "verdict": (r_ or {}).get("verdict"), "delta": (r_ or {}).get("delta")})
                            continue
                        v_, d_ = _sense3.content_verdict(e_, _sr.as_text(it), chat_model)
                    except Exception as ex:
                        rows.append({"title": it.get("title"), "error": (type(ex).__name__ + ": " + str(ex))[:120]})
                        continue
                    for kk in total:
                        total[kk] += float(d_.get(kk) or 0.0)
                    _sense3.log(_env.make(sid, "pull", _sr.as_text(it)), v_, d_)
                    rows.append({"title": it.get("title"), "emotion": v_.get("emotion"),
                                 "touches": v_.get("touches"), "intensity": v_.get("intensity"),
                                 "pull": v_.get("pull"), "delta": d_})
                # 只在这里写一次：总数、一次落盘（2026-12-12 审查 #1/#2）
                # 预算：一次拉取不该比一次真对话更重（审查二.1）
                _cap = {"drift": 0.15, "C": 0.20, "r": 20.0}
                _f = 1.0
                for _k, _c in _cap.items():
                    if abs(total.get(_k) or 0.0) > _c and _c:
                        _f = min(_f, _c / abs(total[_k]))
                if _f < 1.0:
                    total = {_k: round(float(v or 0.0) * _f, 4) for _k, v in total.items()}
                # 硬停不冻结 C：像人——气头上仍会被激起，只是不给他（2026-12-12 拍板）
                applied = _sense3.apply_delta(e_, total, block_c=False)
                save(name, runtime)
            self._send({"ok": True, "id": sid, "count": len(rows), "applied": applied,
                        "name": name, "items": rows})
            return
        if self.path.startswith("/sense/probe"):
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                data = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                data = {}
            name = str(data.get("name") or "默认")
            try:
                from . import sources as _src
                envs = _src.probe_all()
                rows = []
                with _lock:
                    rt_ = rt(name)
                    mem = rt_.get("memory")
                    for e in envs:
                        if (e.get("payload") or "").strip() and not (e.get("meta") or {}):
                            from . import sense as _sense2
                            v_, d_ = _sense2.content_verdict(rt_["engine"], e["payload"], chat_model)
                            _sense2.log(e, v_, d_)
                            rows.append({"ok": True, "verdict": v_, "delta": d_})
                        else:
                            rows.append(sense.perceive(rt_["engine"], e, mem=mem))
                _LAST_PROBE["payload"] = {"name": name, "count": len(envs), "results": rows}
                self._send({"ok": True, "name": name, "count": len(envs), "results": rows})
            except Exception as exc:
                self._send({"ok": False, "error": "probe failed: %s" % str(exc)[:200]})
            return
        if self.path.startswith("/sense/revoke") or self.path.startswith("/sense/restore"):
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                data = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                data = {}
            src = str(data.get("source") or "").strip()
            if not src:
                self._send({"ok": False, "error": "缺少 source"})
                return
            if self.path.startswith("/sense/revoke"):
                g = sense.revoke(src)
            else:
                g = sense.restore(src)
            self._send({"ok": True, "disabled": g.get("disabled") or []})
            return
        data = self._body()
        if self.path.startswith("/voicetype"):
            self._send(voicetype())
            return

        name = str(data.get("name") or "默认")

        if self.path.startswith("/ability"):
            aid = str(data.get("id") or "")
            if not bool(data.get("by_user")):
                with _lock:
                    engine = rt(name)["engine"]
                use, line = ab_consider(engine, aid, str(data.get("want") or ""))
                if not use:
                    self._send({"ok": False, "error": "declined", "msg": line, "decided_by": "her"})
                    return
            if bool(data.get("by_user")):
                r = ab_invoke(aid, data.get("args") or {}, by_user=True)
            else:
                pr = ports.call(aid, data.get("args") or {})
                r = {"ok": bool(pr.get("ok")), "data": {"text": pr.get("text")},
                     "msg": pr.get("text"), "cost": {"ms": 0}}
                if not pr.get("ok"):
                    r["error"] = "declined"
            eff = []
            with _lock:
                runtime = rt(name)
                eff = ab_effect(runtime["engine"], aid, r)
                save(name, runtime)
            r["effects"] = [{"var": e[0], "delta": e[1], "why": e[2]} for e in eff]
            self._send(r)
            return
        if self.path.startswith("/pact"):
            op = str(data.get("op") or "add")
            with _lock:
                p = pact_of(name)
                if op == "rule":
                    p.set_rule(str(data.get("key") or ""), str(data.get("text") or ""),
                               str(data.get("by") or "她"))
                elif op == "drop":
                    n = p.drop(str(data.get("kw") or ""))
                    self._send({"ok": True, "dropped": n, **p.doc})
                    return
                else:
                    p.add(str(data.get("kind") or "约定"), str(data.get("text") or ""),
                          data.get("cond") if isinstance(data.get("cond"), dict) else None,
                          str(data.get("by") or "她"), str(data.get("quote") or ""))
                self._send({"ok": True, "name": name, "brief": p.brief(), **p.doc})
            return
        if self.path.startswith("/pause"):
            self._send(_set_paused(name, bool(data.get("on", True))))
            return
        try:
            if self.path.startswith("/judge"):
                out = judge_turn(str(data.get("user_text") or ""), data.get("replies") or [])
                self._send({"ok": True, **out})
                return

            if self.path.startswith("/tick"):
                if getattr(rt(name)["engine"], "paused", False):
                    self._send({"ok": False, "error": "时间已暂停，先恢复再跳"}, 400)
                    return
                minutes = float(data.get("minutes") or 10)
                with _lock:
                    runtime = rt(name)
                    for _ in range(max(1, int(minutes))):
                        runtime["engine"].step("none", 1)
                    save(name, runtime)
                    self._send({"ok": True, "minutes": minutes, **state_of(runtime["engine"])})
                return

            if self.path.startswith("/satisfy"):
                if getattr(rt(name)["engine"], "paused", False):
                    self._send({"ok": False, "error": "时间已暂停，先恢复"}, 400)
                    return
                with _lock:
                    runtime = rt(name)
                    engine = runtime["engine"]
                    if engine.block_active():
                        self._send({"ok": False, "error": "她把你拉黑了，这一下进不去"})
                        return
                    if getattr(engine, "hard_stop", False):
                        self._send({"ok": False, "error": "她还在气头上（硬停中），不可能顺从"}, 400)
                        return
                    engine.satisfy()
                    save(name, runtime)
                    _scene = climax_scene(engine, load_persona(), long=True)
                    self._send({"ok": True, "name": name, "scene": _scene, **state_of(engine)})
                return

            if self.path.startswith("/say"):
                user_text = str(data.get("user_text") or "").strip()
                if not user_text:
                    self._send({"ok": False, "error": "user_text 为空"}, 400)
                    return
                with _lock:
                    runtime = rt(name)
                    engine = runtime["engine"]
                    # 拉黑中，或到期待她复核：都进拦截区（到期后 block_active 已是 False，
                    # 只判 block_active 会让复核永远不触发、消息直接穿过去 —— 2026-12-09 修）
                    if engine.block_active() or getattr(engine, "block_review_pending", False):
                        # 只有"到期待复核"才叫她本人裁；还没到期就只是拦
                        if getattr(engine, "block_review_pending", False):
                            _rv = review_block(user_text)
                            if _rv is not None and not _rv.get("keep", True):
                                engine.close_block("her")
                            else:
                                _h = float((_rv or {}).get("hours") or 12)
                                engine.open_block(_h, str((_rv or {}).get("why") or "还不想理他"), "her")
                        if engine.block_active() or getattr(engine, "block_review_pending", False):
                            engine.received_during_block = int(getattr(engine, "received_during_block", 0)) + 1
                            runtime["last"] = time.time()
                            save(name, runtime)
                            _o = state_of(engine)
                            _o["blocked"] = True
                            _o["block"] = {
                                "on": True,
                                "until_h": round(float(engine.block_left_hours()), 2),
                                "why": str(getattr(engine, "block_why", "") or ""),
                                "source": str(getattr(engine, "block_source", "") or ""),
                            }
                            self._send({"ok": True, "reply": BLOCK_LINE, **_o})
                            return
                    # 时间只由 _ticker / /tick / 重启补算推进。
                    # /say 曾经按 gap 再走一遍钟，配上后台 ticker 就是双倍速（实测 1 小时走 2 小时），
                    # 这里只把距上次说话多久留给关系变淡，不再推进虚拟钟。
                    _gap_s = max(0.0, time.time() - float(runtime.get("last") or time.time()))
                    _gap_min = _gap_s / 60.0
                    runtime["last"] = time.time()
                    runtime["debt"] = 0.0
                    if not getattr(engine, "paused", False):
                        engine.cool_down(min(_gap_s, 7 * 24 * 3600.0) / 3600.0)   # 关系自然变淡
                    # ① 先判他这一轮"要得多重"，不看她怎么说
                    # 判定要看得到她上一句：她说"不行"之后他再"快点"，才算越界
                    _prev = ""
                    for _m in reversed(runtime["messages"]):
                        if _m.get("role") == "assistant":
                            _prev = str(_m.get("content") or "")
                            break
                    _exp = expect_of(name)
                    _pending = [str(x.get("text")) for x in _exp.pending()][:8]
                    events = judge_turn(user_text, [_prev] if _prev else [], pending=_pending)
                    # 到点没兑现的，先记账：气 + 情绪往下
                    try:
                        for _it in _exp.due(engine.t):
                            engine.drift = max(-1.0, min(1.0, float(engine.drift) - 0.15))
                            engine.add_resentment(2.0)
                        for _t in (events.get("fulfilled") or []):
                            if _exp.fulfill(text=_t, now=engine.t):
                                engine.drift = min(1.0, max(-1.0, float(engine.drift) + 0.10))
                        _pr = events.get("promise")
                        if _pr and _pr.get("text"):
                            _rp = _rule_promise(user_text)      # 原话里写明了时间的，按原话算，连文本一起用原话
                            if _rp:
                                _exp.add(_rp["text"], due_at=float(engine.t) + float(_rp["minutes"]) / 60.0,
                                         kind="承诺", evidence=user_text[:60], now=engine.t)
                            else:
                                _exp.add(_pr["text"], due_at=float(engine.t) + float(_pr.get("minutes") or 30) / 60.0,
                                         kind="承诺", evidence=user_text[:60], now=engine.t)
                    except Exception as _ie:
                        try:
                            open("imp_err.txt", "a", encoding="utf-8").write(repr(_ie)+"\n")
                        except Exception:
                            pass
                    _topic = str(events.get("topic") or "").strip()
                    _rule = engine.rule_intensity(user_text)
                    _model_s = float(events.get("intensity") or 0.0)
                    # 规则优先；规则只给最低档时，才参考模型（且压低，最多 0.5）
                    if not events.get("intensity"):
                        _types = {x.get("type") for x in (events.get("events") or [])}
                        _model_s = 1.0 if "严重干预" in _types else (0.7 if "越界" in _types else (0.5 if "亲密" in _types else 0.0))
                    _s = _rule if _rule >= 0.4 else max(_rule, min(_model_s, 0.8))
                    # 只有这一轮真在"请求/亲密/越界"里，才结算同意与立场；
                    # 闲聊（问几点、天气）不许被模型随手塞的 CONSENT 标记污染状态。
                    _ev_types = {str(_x.get("type") or "") for _x in (events.get("events") or [])}
                    _scene = (
                        (bool(_INTIMATE_RE.search(user_text))
                         and not _NEG_RE.match(user_text.strip()))
                        or bool(_ev_types & _BOUNDARY_EVENTS)
                    )
                    # ② 引擎出判决（唯一真源）；非场景轮不判，免得闲聊被拒绝并记账
                    if _scene:
                        _v = engine.refusal(_s, _topic)
                    else:
                        _v = {"verdict": "self", "obj": "", "why": "", "perm": 1.0,
                              "threshold": 1.0, "drive": 0.0, "inertia": 0.0}
                    _hard = _v.get("verdict") == "no"
                    _c = "no" if _hard else ""      # 边界内先留空，等她自己表态
                    if _hard:
                        # 先钉住这件事，原话等她说完再补——别把系统话术塞进"她的原话"
                        engine.set_stance(_topic or engine.last_refuse_obj or "这件事", "")
                    # ③a 先让她自己“过一遍”：这对我意味着什么（感知 v2，2026-12-12）
                    _meaning = ""
                    try:
                        from . import percept as _pc
                        _po = _pc.perceive(engine, user_text, chat_model)
                        _pc.apply(engine, _po, block_c=bool(getattr(engine, "hard_stop", False)))
                        if _po.get("hang"):
                            _pc.hang_add(_po["hang"])
                        _meaning = str(_po.get("meaning") or "")
                    except Exception:
                        pass
                    # ③ 把判决写进处境，让她演，不许改判
                    system = load_persona() + "\n\n" + situation(engine, verdict=_v, gap_min=_gap_min, last_said=_LAST_SAID.get(name))
                    # 2026-12-12：关系认知——她还不知道"他是谁、到哪一步了"，就会把他当陌生人
                    try:
                        import os as _os2, time as _tm2
                        _sf = _os2.path.join(ROOT, "sessions", str(name) + ".json")
                        _born = _os2.path.getctime(_sf) if _os2.path.exists(_sf) else _tm2.time()
                        _days = max(1, int((_tm2.time() - _born) / 86400.0) + 1)
                        _hits = sum(1 for _m in runtime.get("messages") or [] if _m.get("role") == "user")
                        _K = float(getattr(engine, "K", 0.0))
                        _tier = "还在互相试探" if _K < 45 else ("有点熟了，他会来找你" if _K < 65 else "你有事会先想到他")
                        _nick = str(runtime.get("nick_name") or "他")[:20]
                        _rel_txt = ("【你和他的关系】\n他叫%s。你们认识 %d 天，他主动找过你 %d 次。"
                                    "现在的关系是：%s。你对他有占有欲，你们像姐弟，又像伴侣——"
                                    "他靠近你的时候，你不会觉得他是陌生人。"
                                    % (_nick, _days, _hits, _tier))
                    except Exception:
                        pass
                    _inst = str(_po.get("inst") or "") if isinstance(_po, dict) else ""
                    if _inst and _inst != "没反应":
                        system = system + "\n\n你第一下是：" + _inst + "（还没细想，先在脸上）"
                    if _meaning:
                        system = system + "\n\n你刚才心里过了一遍，想的是：" + _meaning
                    try:
                        from .purpose import impulse as _impulse
                        from . import percept as _pm
                        _imp = _impulse(engine, _po, _pm.open_items(1))
                        _want = _imp["want"]
                        _want_to = _imp["to"]
                        if _imp["want"] != "停住":
                            system = system + "\n\n你此刻想做的是：" + _imp["want"] + "，" + _imp["to"] + \
                                     "（强度 %.2f；这是你自己的念头，不是他要求的）" % _imp["strength"]
                    except Exception:
                        pass
                    try:
                        _el = _exp.nearest()
                        _eline = expect_line(_el, engine.t) if _el else ""
                        if _eline:
                            system = system + "\n\n" + _eline
                    except Exception:
                        pass
                    # 记忆：回答前先把"她还记得的事"贴上去（最多 3 条，硬上限 320 字）
                    try:
                        _mem = mem_of(name)
                        with contextlib.suppress(Exception):
                            _mem.correct(user_text)
                        _mblk = _mem.injection(user_text, model=chat_model,
                                               mood=(engine.C, engine.O, engine.T),
                                               now_v=float(engine.t),
                                               willing=(engine.stage() < 2))
                        if _mblk:
                            if getattr(_mem, "last_distort", 0) == 2:
                                system = _mblk + "\n\n" + system   # 编的这条要压过语气，不然她只演情绪
                            else:
                                system = system + "\n\n" + _mblk
                        try:
                            with open("chunfeng/inject.log", "a", encoding="utf-8") as _lf:
                                _lf.write("name=%s len=%s dist=%s t=%s\n" % (
                                    name, len(_mblk), getattr(_mem, "last_distort", -1), engine.t))
                                if _mblk:
                                    _lf.write(_mblk + "\n---\n")
                        except Exception:
                            pass
                        with contextlib.suppress(Exception):
                            _pb = pact_of(name).brief()
                            if _pb:
                                system = system + "\n\n" + _pb
                        # 记忆只给"建议"，采纳与否由 engine 的接口决定（硬停期不采纳）
                        _hint = getattr(_mem, "mood_hint", None) or {}
                        if _hint:
                            runtime.setdefault("mood_hint_log", []).append(
                                {"at": time.time(), "hint": dict(_hint),
                                 "applied": engine.apply_mood_hint(_hint)})
                    except Exception:
                        pass
                    # 2026-12-12：关系认知放到最后（压过处境里的“推回去/不必都答”）
                    if "_rel_txt" in locals():
                        system = system + "\n\n" + _rel_txt + \
                                 "\n他对你说想你、要靠近你的时候，先接住这句话；冷可以留在嘴上。"
                    # 2026-12-12：接 surfcore 那份 11/11–11/21 的记忆卡（提示词版，约 3.6KB）
                    _card = _surfc_core_card()
                    if _card:
                        system = system + "\n\n" + _card
                    # 2026-12-12：他的话必须压在所有状态块之后，否则她只谈自己（见 14-49-01 会话）
                    system = system + ("\n\n他刚说的是：\u300c%s\u300d。先回答这一句。"
                                       "上面的处境、第一下、想做，只决定你怎么说（语气、长短、要不要顶一句），"
                                       "不是这一轮要聊的话题；不许引用他没说过的话，也不许替他把话说圆。他问没问过、说没说过，只以这段历史为准；历史里没有的，不提；想冷淡就冷淡，不用给理由。"
                                       % str(user_text)[:200])
                    history = runtime["messages"][-12:] + [{"role": "user", "content": user_text}]
                    reply, _verdict = strip_verdict(chat_model(system, history))
                    if not (reply or "").strip():
                        # 模型被安全策略顶回来：软一档再说一次，仍空就报错，不写脏数据
                        _soft = system.replace("不许自己把这事绕过去", "可以敷衍、可以冷处理")
                        reply, _verdict = strip_verdict(chat_model(_soft, history))
                    if not (reply or "").strip():
                        raise RuntimeError("模型返回空（可能被安全策略拦截），本轮未记账")
                    reply, _tmiss = _take_tier(reply, engine)
                    if _tmiss:
                        _w = str(getattr(engine, "injected_tier", "") or "")
                        if _w:
                            # 2026-12-12：重试指令进 system，不进对话历史——否则她会把“重来”当成他说的话
                            _fix_sys = system + ("\n\n（你上一句的 #TIER# 不对：这一格必须是《%s》。"
                                                 "只回一句符合它的台词，末尾写 #TIER# %s）" % (_w, _w))
                            _r2, _v2 = strip_verdict(chat_model(_fix_sys, history))
                            if (_r2 or "").strip():
                                reply, _tmiss = _take_tier(_r2, engine)
                    with contextlib.suppress(Exception):
                        _mem.reinforce_reply(reply)
                    # 亲密要真点火：不点火 E 与 espike 就永远是死的
                    for ev in events["events"]:
                        if ev.get("type") == "亲密" and ev.get("evidence_ok"):
                            engine.tease(4.0 * float(ev.get("degree") or 0.5))
                    # 引擎说 yes、她嘴上却抗拒：算屈从，不能白算成"答应了"
                    # 方案 C：边界内由她裁；她说了什么就记什么
                    if not _hard and _scene:
                        # ① 先让她表态（resolve_consent 内部自己剥标记），再把标记从正文剥掉再存
                        _c, _consent_src = resolve_consent(reply, user_text)   # 不再二次调模型
                        _c, _why_c = reconcile_consent(_c, reply)
                        # 被撩到本身就算刺激：应了更高，没应也留一点（2026-12-12）
                        if re.search(r"干你|要我|来吧|过来|抱|亲|摸|脱|下面|上床|进来|想要", user_text or ""):
                            _lv = 0.35 + (0.65 if _c == "yes" else 0.3 if _c == "partial" else 0.0)
                            engine.note_invitation(_lv)
                        reply, _said = strip_consent(reply)
                        if _consent_src in ("self_text", ""):
                            engine.consent_missing = int(getattr(engine, "consent_missing", 0)) + 1
                        _spoken = re.sub(r"（[^）]*）|\([^)]*\)", "", reply or "")
                        if _c == "no":
                            # 记她真正说出口的那句，不是系统旁白
                            _line = (_spoken.strip().split("\n")[0][:40] or "这件事我不答应")
                            engine.set_stance(_topic or "这件事", _line)
                        elif _c == "yes":
                            engine.clear_stance()
                            _words_no = ("不要", "不行", "不想", "不亲", "不干", "别碰", "滚", "拒绝", "再说吧")
                            if (float(_v.get("need") or 0) > float(_v.get("allow") or 0)
                                    or any(w in _spoken for w in _words_no)):
                                engine.note_yielded(1)
                    elif _hard:
                        reply, _said = strip_consent(reply)   # 判决轮也要剥标记，别漏进正文
                        _consent_src = "engine"
                    else:
                        reply, _said = strip_consent(reply)   # 标记照剥，只是不记账
                        _c, _consent_src = "", "n/a"
                    engine.note_tease(_s)
                    engine.settle(events["events"], days_since_last=_gap_min / 1440.0,
                                  consent=_c, obj=_topic)
                    # 翻篇不只靠道歉：按你们定下的条件，她认了就算翻篇
                    if (int(getattr(engine, "repair_need", 0)) > 0
                            and not any(str(_e.get("type")) == "修复" and _e.get("evidence_ok")
                                        for _e in (events.get("events") or []))):
                        with contextlib.suppress(Exception):
                            _ok, _rule = pact_of(name).repair_ok(engine, user_text, time.time())
                            if _ok:
                                engine.repair_need = max(0, int(engine.repair_need) - 1)
                                if engine.repair_need <= 0:
                                    engine.repair_clock = 0.0
                                with contextlib.suppress(Exception):
                                    with open(os.path.join(PACTS, "翻篇.log"), "a",
                                              encoding="utf-8") as _f:
                                        _f.write("%s\t%s\t%s\n" % (
                                            time.strftime("%Y-%m-%d %H:%M:%S"), name,
                                            str(_rule.get("text", ""))[:40]))
                                save(name, runtime)
                    _scene = ""
                    if getattr(engine, "just_climaxed", False):
                        engine.just_climaxed = False
                        _scene = climax_scene(engine, load_persona())
                        if _scene:
                            reply = (reply + "\n\n" + _scene).strip()
                    # 废话系统：只改"怎么说"，不碰账本（RAMBLE=0 时整段不生效）
                    try:
                        if ramble.ENABLED and not any(k in user_text for k in
                                ("危险", "报警", "自杀", "救命", "几点", "在哪", "地址")):
                            reply = ramble.expand(reply, ctx="", eng=engine, u=user_text)
                    except Exception:
                        import traceback as _tb
                        with open("ramble_err.log", "a", encoding="utf-8") as _f:
                            _f.write(_tb.format_exc() + "\n")
                    # 句子级重写：把"不是…而是"这类口癖从这一句拿掉（检测在代码里，不写进提示词）
                    try:
                        if rewrite.ENABLED:
                            reply = rewrite.rewrite(reply, chat_model)
                    except Exception:
                        pass
                    runtime["messages"] += [{"role": "user", "content": user_text},
                                            {"role": "assistant", "content": reply,
                                             "consent": _c or None,
                                             "verdict": (_v or {}).get("verdict"),
                                             "hard": bool(_hard)}]
                    # 她自己在话里立了规矩（"以后……""下次……"）：抽出来写进约定
                    with contextlib.suppress(Exception):
                        _new = capture(pact_of(name), user_text, reply, ask_model=chat_model)
                        _newh = capture_his(pact_of(name), user_text, ask_model=chat_model)
                        if _new:
                            runtime.setdefault("pact_log", []).append(
                                {"at": time.time(), "added": [x.get("text") for x in _new]})
                            save(name, runtime)
                    # 她自己的开关
                    _blk = (events or {}).get("block") if isinstance(events, dict) else None
                    _had_repair = any(str(e.get("type")) == "修复" and e.get("evidence_ok")
                                      for e in (events.get("events") or []))
                    if isinstance(_blk, dict):
                        if _blk.get("on") and any(w in (reply or "") for w in _BLOCK_CONTRADICT):
                            # 嘴上让他"继续说"却拉黑：以说出口的话为准，不执行拉黑
                            _blk = None
                    if isinstance(_blk, dict):
                        if _blk.get("on"):
                            engine.open_block(_blk.get("hours", 1), _blk.get("why", ""), "her")
                        else:
                            engine.close_block("her")
                    else:
                        engine.tick_block_grace(_had_repair)
                    # 短回+理由 = 她此刻不想聊：单次不罚，连发三次才掉一点
                    _sp = re.sub(r"（[^）]*）|\([^)]*\)", "", reply or "").strip()
                    if (len(_sp) <= 14 and re.search(r"[（(][^）)]{1,24}[）)]", reply or "")
                            and not _hard):
                        engine.note_brief(_gap_min)
                    runtime["last"] = time.time()
                    # 记忆：回答完再问模型"这一轮有没有值得记的"，有就落一条；失败不影响聊天
                    try:
                        _mem = mem_of(name)
                        _mem.add_hot("他", user_text)
                        _mem.add_hot("她", reply)
                        # 节流：同一会话 60 秒内不重复抽；他说"记住"或提到承诺/约定，就立刻抽
                        _force = bool(re.search(
                            r"记住|记一下|别忘了|别忘|答应|说好|说定|保证|下次|以后", user_text))
                        _last = float(runtime.get("last_extract") or 0.0)
                        if _force or time.time() - _last >= 60:
                            runtime["last_extract"] = time.time()
                            _item = extract_with_model(user_text, reply, chat_model)
                            if _item:
                                _mem.remember(_item["what"], intensity=_item["intensity"],
                                              valence=_item["valence"], open_=_item["open"],
                                              kind=_item["kind"], quote=_item["quote"],
                                              gist=_item.get("gist", ""),
                                              now_v=float(runtime["engine"].t))
                        _mem.save()
                    except Exception:
                        pass
                    save(name, runtime)
                    _hist_push(name, engine)
                    try:
                        _ls = _LAST_SAID.get(name) or []
                        _ls.append(str(reply or "")[:60])
                        _LAST_SAID[name] = _ls[-4:]
                    except Exception:
                        pass
                    _out = state_of(engine)
                    _out["meaning"] = _meaning
                    _out["inst"] = _inst
                    _out["inst_lvl"] = round(float(_po.get("inst_lvl") or 0.0), 3) if isinstance(_po, dict) else 0.0
                    if "_want" in locals():
                        _out["want"], _out["want_to"] = _want, _want_to
                    _out["situation"] = situation(engine, verdict=_v)
                    _out["verdict"] = _v
                    _out["intensity"] = round(_s, 2)
                    _dst = max(int(getattr(_mem, "last_distort", 0) or 0), int(_mem.stamp_for(reply, float(engine.t)))) if (_mem is not None) else 0
                    _out["distort"] = _dst

                    # 记忆可靠度只给界面看，不写进她会说的话（2026-12-11 用户定）
                    _body = str(reply or "")
                    _body = re.sub(r"(?m)^\s*#TIER#.*?$", "", _body).strip()
                    _body = re.sub(r"#TIER#\s*[^\s#\n]+", "", _body).rstrip()
                    _body = re.sub(r"(?m)^\s*〔这句里的记忆.*?〕\s*$", "", _body).strip()
                    reply_show = _body
                    _out["mem_view"] = ("补造" if _dst >= 2 else "模糊" if _dst == 1 else "原句")
                    self._send({"ok": True, "reply": reply_show, "reply_raw": reply, **_out})
                return
        except Exception as exc:  # 任何异常都回 JSON，别让调用方挂死
            if self.path.startswith("/say"):
                # 她这一轮没回成（崩了/超时），也算一次冷落，不让这一轮的账凭空消失
                try:
                    with _lock:
                        _r = rt(name)
                        _r["engine"].note_ignored()
                        save(name, _r)
                except Exception:
                    pass
            self._send({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, 500)
            return
        self._send({"ok": False, "error": "not found"}, 404)


def main() -> int:
    try:
        ports.load_default()
    except Exception:
        pass
    port = int(os.environ.get("CHUNFENG_PORT", "8788"))
    threading.Thread(target=_ticker, daemon=True).start()
    if os.environ.get("CHUNFENG_BILI_DAILY") == "1":   # 默认不自动刷；要定时，显式开
        threading.Thread(target=_bili_daily, daemon=True).start()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("春风服务已起：http://127.0.0.1:%d  （人格 %d 字）" % (port, len(load_persona())))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
