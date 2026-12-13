# 引擎：纯状态机，不依赖 UI / 网络 / 文件。
import math
import time

from .constants import CONTACT_GAIN_H, ESPIKE_CAP, TAU
from .state import STATE_KEYS
from .util import clamp, sat

# ---- 性高潮（orgasm-math v1）----
TAU_C = 12.0 / 60.0      # 累积时间常数（小时）
TAU_D = 36.0 / 60.0      # 漏泄时间常数（小时）
THETA_0 = 0.75           # 基准阈值
ORGASM_S_GAIN = 40.0     # 重置时 S 的跃升
TEASE_CAP = 0.30         # 语言挑逗的硬顶

BOUNDARY_WORDS = ("推", "搡", "撞", "扇", "打", "捶", "踢", "掐", "拽", "扯",
                  "按", "压", "绑", "摔", "甩",
                  # 性胁迫也算越界：英文单字拆开写，避免误伤正常词
                  "脱", "衣服", "上床", "舔", "插", "扒光", "硬上")


NOSTALGIA_DAYS = 7.0      # 想念期长度（建会话起）
NOSTALGIA_GAIN = 0.3      # 想念期内每天自然升温
NOSTALGIA_CAP = 60.0      # 7 天内 K 最多升到 60（防止靠不见面刷亲密）
COLD_LOSS = 0.8           # 想念期过后每天变淡

class Loop:
    def __init__(self):
        self.orgasm_snap = None
        self.t = 8.0                  # 连续虚拟钟（小时，可跳过；拉黑/冷却都按它算）
        self.t_day = 8.0              # 0–24 的钟点，只用来判昼夜/作息
        self.T = 0.0  # 上一次算出的张力缓存（派生值，不持久化）
        self.Tn = 0.60
        self.O = 0.20
        self.C = 0.15
        self.Pr = 0.00
        self.Dp = 0.50
        self.S = 3.0
        self.e_mem = 45.0
        self.clue = 0.70
        self.espike = 0.0
        self.blocked = 0.0
        self.block_until_t = 0.0     # 拉黑到虚拟钟的哪个时刻（小时，随 step 前进）
        self.f = 0.0
        self.t_sat = 20.0          # 与 last_climax_t 对齐：t=8, d=20（两个量必须同一个口径）
        self.K = 40.0
        self.r = 0.0
        self.C_stim = 0.0        # 累积刺激（带漏积分）
        self.afterglow_until = -999.0
        self.touch_rate = 0.0    # 本步的接触强度（0–1）
        self.tease_lvl = 0.0     # 语言挑逗（硬顶 0.30，会衰减）
        self.forced_u = None     # 仅测试用：钉住刺激强度
        self.neglect = 0.0
        self.pen_cum = 0.0
        self.log = []
        self.climax_count = 0        # 今日高潮次数（连续高潮惩罚用）
        self.just_climaxed = False   # 瞬态：本轮是否刚触发，服务端读完即清（不落盘）
        self.climax_day = int(self.t // 24)
        self.last_climax_t = -12.0   # 上次高潮的虚拟时刻（小时）：自发欲望与余韵都读它
        self.resentment = 0.0        # 未消化的气，0–100（账本）
        self.last_act = {}           # {行为类型: 上次发生的小时时刻}（重复惩罚用）
        self.act_hist = {}           # {行为类型: [最近一小时内的时刻]}（每小时封顶用）
        self.cell_prev = "正常"      # 上一次的格子（防跳变用）
        self.consent = ""            # 她这一轮的口头态度：yes / partial / no / 空
        self.consent_t = 0.0          # 上次表态时的虚拟钟（小时）
        self.said_no = False         # 她说过"不"、还没被好好收回来
        self.pushed_after_no = 0     # 她说不之后他还硬来几次
        self.yielded = 0             # 口头同意但心里不愿的次数（屈从）
        self.consent_turns = 0       # 有过明确表态的轮数（trust 的分母）
        self.hard_stop = False       # 硬停：不发任何设备动作，只留心跳
        self.repair_need = 0         # 要多少次"真的修复"才能解除硬停
        self.repair_score = 0.0       # 修复进度（0~1，攒满一格抵一次）
        self.drift = 0.0              # 情绪偏离基线（-1 冷到底 / +1 松到底）
        self.repair_clock = 0.0
        self.repair_clock = 0.0      # 硬停期没再犯的累计小时数，满 48h 减一次要求
        self.last_seen = 0.0
        self.paused = False
        self.first_seen = time.time()   # 建会话的时刻：想念期从这一天起算        # 暂停时间：ticker/补差/跳过全部停          # 上次落盘的真实时刻（秒）；载入时按它补虚拟钟
        self.consent_missing = 0    # 她既没写标记、追问也没答上的次数
        self.k_gain_day = -1.0     # 当前自然日（她自己的钟）
        self.k_gain_today = 0.0     # 今天从亲密里拿到的 K 增量
        self.harsh_times = []        # 最近几次辱骂的时刻（虚拟钟，小时）
        self.brief_count = 0         # 连着几次"短回+理由"（不想聊）
        self.brief_at = -999.0       # 上一次短回的时刻
        self.above_min = 0.0         # 本次在阈上连续待了多久（分钟）
        self.cold_pending = False    # 等满 24 小时，等他回来
        self.block_until = 0.0       # 拉黑到什么时候（墙钟 epoch）
        self.last_block_end_t = 0.0  # 上次拉黑结束的虚拟钟（小时）
        self.block_mono_until = 0.0  # 同上的单调钟版本（防改系统时间）
        self.block_why = ""          # 她给的理由
        self.block_source = ""       # her / default
        self.block_grace = 0
        self.block_review_pending = False   # 到期待她本人复核         # 到期后默许了几轮
        self.block_repair_seen = False
        self.received_during_block = 0
        self.cold_turns = 0          # 回来之后还要冷几轮
        self.harsh_escalated = -999.0  # 上一次升级的时刻，防止叠加
        self.inertia = 0.0           # 拒绝的余震 0–1，45 分钟衰减一半
        self.last_refuse_obj = ""
        self.last_refuse_ev = ""    # 上一次拒绝是对哪件事
        self.last_refuse_t = -999.0  # 上一次拒绝发生的时刻（小时）
        self.last_repair_t = -999.0  # 上一次真的道歉发生的时刻
        # 立场锚：她此刻坚持的一件事（跨轮保留，只有她改口或他做到才解除）
        self.stance_obj = ""
        self.stance_quote = ""
        self.stance_t = -999.0
        self.severe_at = -999.0        # 上一次严重干预的时刻（72 小时内道歉不清零）
        self.severe_wall = 0.0        # 同上，但用墙钟记（epoch 秒），供 cool_down 判"最近 7 天"
        self.severe_obj = ""          # 那次干预的是哪件事

    # ---------- 持久化 ----------
    def dump(self):
        d = {k: getattr(self, k) for k in STATE_KEYS}
        d["T"] = self.tension()                 # 派生量也落盘：否则读文件会以为张力=0
        d["log"] = list(self.log)[-300:]        # 轨迹尾 300 点，够回溯一次跳变
        # 写盘前也过一次不变量：硬停没有修复计数 → 不锁死（否则文件里留死锁）
        if d.get("hard_stop") and int(d.get("repair_need", 0) or 0) <= 0:
            d["hard_stop"] = False
        return d

    def load(self, d):
        for k in STATE_KEYS:
            if k in d:
                setattr(self, k, d[k])
        if isinstance(d.get("log"), list):
            self.log = [tuple(x) for x in d["log"] if isinstance(x, (list, tuple))]
        if isinstance(d.get("T"), (int, float)):
            self.T = float(d["T"])

        # 死锁兜底：硬停却没有修复计数（历史数据或异常路径留下的），不锁死
        if getattr(self, "hard_stop", False) and int(getattr(self, "repair_need", 0) or 0) <= 0:
            self.hard_stop = False


    # ---------- 性高潮：刺激合成 / 阈值 / 触发 ----------
    def note_tease(self, level):
        """他这句话有多挑：judge 给的 0–1，硬顶 0.30（语言是助燃不是燃料）。"""
        self.tease_lvl = clamp(float(level or 0.0), 0.0, TEASE_CAP)

    def stimulus(self):
        """u = 0.40 接触 + 0.25 被照料 + 0.20 语言 + 0.15 (期待−阻断)。"""
        _r_damp = max(0.0, 1.0 - float(self.r) / 70.0) ** 2   # 不应期：r=30→0.33、r=50→0.08、r≥70 无感
        if getattr(self, "forced_u", None) is not None:
            return clamp(float(self.forced_u) * _r_damp, 0.0, 1.0)
        u_touch = clamp(float(self.touch_rate), 0.0, 1.0)
        u_care = clamp(float(self.O), 0.0, 1.0)
        u_tease = clamp(float(self.tease_lvl), 0.0, TEASE_CAP)
        u_gap = clamp(self.E() / 100.0 - self.B() / 40.0, 0.0, 1.0)
        u = 0.40 * u_touch + 0.25 * u_care + 0.20 * u_tease + 0.15 * u_gap
        return clamp(u * _r_damp, 0.0, 1.0)

    def theta_orgasm(self):
        """θ = 0.75 + 0.9·(r/100) + 0.5·h − 0.4·O − 0.15·(K/100)，夹在 [0.30, 2.20]。"""
        h = clamp(float(self.f) / 18.0, 0.0, 1.0)     # 紧张/疲惫都抬阈
        return clamp(THETA_0 + 0.9 * (self.r / 100.0) + 0.5 * h
                     + 0.28 * float(self.climax_count)
                     - 0.4 * float(self.O) - 0.15 * (float(self.K) / 100.0), 0.30, 2.20)

    def orgasm(self):
        """一次不可撤回的重置。语言层无权调用；只由 orgasm_tick 在跨阈时触发。"""
        self.just_climaxed = True              # 给服务端一个"本轮刚触发"的标记，读完即清
        self.satisfy()                       # 复用：S=100、Pr=1、r 递增、疲劳 +2、进入余韵
        self.C_stim = 0.0
        # 触发瞬间的快照（供自检断言原子性；step 还会继续推进，所以不能事后读现值）
        self.orgasm_snap = {
            "S": float(self.S),
            "r": float(self.r),
            "C": 0.0,
            "Pr": float(self.Pr),
            "t_sat": float(self.t_sat),
            "t": float(self.t),
        }
        return True

    def orgasm_tick(self, dt):
        """步进里调用：先积分，后判阈。返回是否触发。

        硬停期彻底断掉：不积分、不触发（2026-12-10 裁决：断开期间连身体也停）。
        """
        if getattr(self, "hard_stop", False):
            self.above_min = 0.0
            return False
        left = float(dt)
        hit = False
        NEED_HOLD = 4.0                  # 要在阈上连续待够几分钟才算
        while left > 1e-9:
            h = min(0.0833, left)            # 最多 5 分钟一段，跨阈不漏
            u = self.stimulus()
            c_ss = u * TAU_D / TAU_C         # 精确解：C' = u/τc − C/τd
            self.C_stim = clamp(c_ss + (float(self.C_stim) - c_ss) * math.exp(-h / TAU_D), 0.0, 5.0)
            self.tease_lvl = float(self.tease_lvl) * math.exp(-h / 0.33)
            left -= h
            if self.C_stim >= self.theta_orgasm():
                self.above_min = float(getattr(self, "above_min", 0.0)) + h * 60.0
                if self.above_min >= NEED_HOLD:
                    self.orgasm()
                    self.above_min = 0.0
                    hit = True
                    break
            else:
                self.above_min = 0.0
        return hit

    def in_afterglow(self):
        return float(self.t) < float(self.afterglow_until)

    # ---------- 事件 ----------
    def tease(self, amount=6.0):
        self.espike = clamp(self.espike + amount, 0, ESPIKE_CAP)

    def satisfy(self):
        """一次满足的重置：S/Pr 归位、次数+1、疲劳与不应期递增、进入 20 分钟余韵。

        余韵窗口（afterglow_until）由这里设置；orgasm() 额外负责 just_climaxed 与
        orgasm_snap 快照，不再重复设置余韵。
        """
        day = int(self.t // 24)
        if day != self.climax_day:          # 跨天清零
            self.climax_day = day
            self.climax_count = 0

        self.S = 100.0
        self.Pr = 1.0
        self.t_sat = 0.0
        self.espike = 0.0

        # 连续高潮惩罚：次数越多，疲劳越高、不应期越长
        self.climax_count += 1
        self.last_climax_t = float(self.t)   # 余韵与自发欲望从这里重新计时
        self.afterglow_until = float(self.t) + 20.0 / 60.0   # 满足同样进余韵（2026-12-09 补）
        self.f = clamp(self.f + 2.0, 0.0, 18.0)
        self.r = min(100.0, 50.0 + 24.0 * (self.climax_count - 1))

        # 满足会消一点气，但连着来会烦
        self.add_resentment(-5.0)
        if self.climax_count >= 2:
            self.add_resentment(4.0 * (self.climax_count - 1))

    def offend(self, amount=15.0, lock_min=20):
        self.blocked = clamp(self.blocked + amount, 0, 40)

    def reluctance(self):
        """0–1：此刻她有多不情愿。可量的那部分在这里，愿不愿意由她决定。"""
        return clamp(
            0.35
            + 0.50 * (self.f / 18.0)
            + 0.30 * min(1.0, self.climax_count / 3.0)
            + 0.40 * (self.blocked / 40.0)
            - 0.30 * (self.K / 100.0),
            0.0, 1.0,
        )

    NEG_K = 2.0

    # 她的"价格表"：五种行为各自值多少。改数值可以，别加新类型。
    EVENT_WEIGHTS = {"记得": 3.0, "修复": 3.0, "尊重拒绝": 2.0, "越界": -3.0,
                      "严重干预": -6.0, "亲密": 0.25}

    # 气账本：越界记账、修复还账。衰减比 K 慢（72 小时半衰），因为伤人比亲密耐久。
    RESENT_WEIGHTS = {"越界": 10.0, "严重干预": 25.0, "尊重拒绝": -5.0,
                      "记得": -2.0, "亲密": -1.0}   # 道歉不再一刀 -9，走 settle 里的减半
    RESENT_TAU_H = 72.0

    # 重复惩罚：只有"越界"值得重罚，"亲密"重复说明关系热，不该冒火
    REPEAT_WEIGHT = {"越界": 8.0, "严重干预": 12.0, "亲密": 1.2}
    REPEAT_WINDOW_H = 0.25       # 15 分钟内的重复才算"同一招"
    REPEAT_MAX_PER_HOUR = 3      # 同类每小时最多计 3 次，之后不再加

    def note_ignored(self, degree=0.5):
        """他说话了、她没回（含回复失败）。只进气账和情绪，不动 K。"""
        d = clamp(float(degree), 0.0, 1.0)
        self.r = clamp(self.r + 0.08 * d, 0.0, 100.0)
        self.drift = clamp(float(getattr(self, "drift", 0.0)) - 0.05 * d, -1.0, 1.0)
        return {"被冷落": {"r": round(0.08 * d, 3), "drift": round(-0.05 * d, 3)}}

    def neglect_loss(self, days):
        return 0.0 if days <= 3 else self.NEG_K * math.sqrt(days - 3.0)

    def add_resentment(self, amount):
        self.resentment = clamp(self.resentment + amount, 0.0, 100.0)

    def _repeat_penalty(self, events):
        """同一招短时间内反复：越界重罚，亲密轻罚，其余不罚。
        15 分钟内按线性递减，同类每小时最多计 3 次。"""
        pen = 0.0
        for item in events:
            if not item.get("evidence_ok"):
                continue
            etype = item.get("type")
            w = self.REPEAT_WEIGHT.get(etype)
            if not w:
                continue

            hist = [t for t in self.act_hist.get(etype, []) if self.t - t <= 1.0]
            if len(hist) >= self.REPEAT_MAX_PER_HOUR:
                self.act_hist[etype] = hist + [self.t]
                self.last_act[etype] = self.t
                continue

            last = self.last_act.get(etype)
            if last is not None:
                gap = max(0.0, self.t - last)
                if gap <= self.REPEAT_WINDOW_H:
                    pen += w * (1.0 - gap / self.REPEAT_WINDOW_H)
            self.last_act[etype] = self.t
            self.act_hist[etype] = hist + [self.t]
        return pen

    def trust(self):
        """0.3–1：屈从越多，她说"好"的可信度越低（乘性折损，不是扣分）。"""
        if self.consent_turns <= 0:
            return 1.0
        rate = self.yielded / float(self.consent_turns)
        return clamp(1.0 - 0.5 * rate, 0.3, 1.0)

    def note_consent(self, consent, obj=""):
        """记下她这一轮的口头态度，并处理"说不之后还被硬来"这件事。"""
        consent = consent if consent in ("yes", "partial", "no") else ""
        self.consent = consent
        self.consent_t = float(self.t)

        if consent == "no":
            self.said_no = True
            # 余震：这次有多不愿，决定这股气能拖多久
            streng = clamp(0.4 + 0.6 * self.reluctance(), 0.0, 1.0)
            self.inertia = clamp(self.inertia + streng * (1.0 - self.inertia), 0.0, 1.0)
            self.last_refuse_obj = obj or ""
            self.last_refuse_t = self.t
            return

        if consent in ("yes", "partial"):
            # 她自己松口了（哪怕只是半推半就），那根刺就该拔掉：
            # 否则下一轮任何亲昵都会被误判成"被硬来"。
            self.said_no = False
            self.consent_turns += 1
            # 屈从由调用方 note_yielded 显式记，这里不再隐式加 (原：口是心非)


    HARSH_WORDS = ("操你妈", "傻逼", "傻b", "婊", "去死", "滚开", "贱人", "你他妈", "妈的",
                   "滚蛋", "废物", "闭嘴")


    def note_brief(self, gap_min=60.0):
        """她这轮用了"短回+理由"（不想聊）。单次不罚；连发三次才掉一点点关系。

        返回 True 表示这一次触发了扣分。
        """
        if float(gap_min) <= 3.0:      # 三分钟内连着发，才算"追着说"
            self.brief_count = int(getattr(self, "brief_count", 0)) + 1
        else:
            self.brief_count = 1
        self.brief_at = float(getattr(self, "t", 0.0))
        if self.brief_count >= 3:
            self.brief_count = 0
            self.K = clamp(float(self.K) - 0.3, 0.0, 100.0)
            return True
        return False

    def note_harsh(self, text):
        """持续性辱骂：2 小时内第 3 次，按一次严重干预算（只升一次，不叠加）。

        单句骂人仍是"越界"；连着骂才升级——2026-12-09 与用户的约定。
        """
        t = str(text or "")
        if not any(w in t for w in self.HARSH_WORDS):
            return False
        now = float(getattr(self, "t", 0.0))
        times = [x for x in (getattr(self, "harsh_times", []) or []) if now - x <= 2.0]
        times.append(now)
        self.harsh_times = times[-6:]
        if len(times) < 3:
            return False
        if now - float(getattr(self, "harsh_escalated", -999.0)) <= 2.0:
            return False
        self.harsh_escalated = now
        self.harsh_times = []
        self.resentment = clamp(float(self.resentment) + 25.0, 0.0, 100.0)
        self.K = clamp(float(self.K) - 3.0, 0.0, 100.0)
        self.repair_need = max(int(self.repair_need), 2)
        self.hard_stop = True
        self.severe_at = now
        self.severe_wall = time.time()
        self.severe_obj = "连着骂"
        return True


    # ---------------- 拉黑：她开关，代码只执行 ----------------
    # 计时用虚拟钟（self.t，单位小时）：会随"跳过 N 小时"一起走。
    # block_until / block_mono_until 只留给旧档迁移。
    def _adopt_legacy_block(self):
        """旧档里存的是墙钟/单调钟：换成虚拟钟的剩余量，之后不再用墙钟。"""
        if not getattr(self, "block_until", 0.0):
            return 0.0
        mono = float(getattr(self, "block_mono_until", 0.0) or 0.0)
        if mono > 0 and (mono - time.monotonic()) <= 168 * 3600:
            left_s = mono - time.monotonic()
        else:
            left_s = float(self.block_until) - time.time()
        left_h = max(0.0, left_s / 3600.0)
        self.block_until_t = float(self.t) + left_h
        self.block_until = 0.0
        self.block_mono_until = 0.0
        return self.block_until_t

    def block_active(self):
        bt = float(getattr(self, "block_until_t", 0.0) or 0.0)
        if bt <= 0:
            bt = self._adopt_legacy_block()
        return bt > float(self.t)

    def block_left_hours(self):
        bt = float(getattr(self, "block_until_t", 0.0) or 0.0)
        if bt <= 0:
            bt = self._adopt_legacy_block()
        return max(0.0, bt - float(self.t))

    def repair_block_clock(self):
        """旧档里的 monotonic 在新进程里没有意义：超范围就按墙钟剩余重算。"""
        mono = float(getattr(self, "block_mono_until", 0.0) or 0.0)
        if self.block_until and (mono <= 0 or mono - time.monotonic() > 168 * 3600):
            left = max(0.0, float(self.block_until) - time.time())
            self.block_mono_until = time.monotonic() + left

    def block_expired(self):
        bt = float(getattr(self, "block_until_t", 0.0) or 0.0) or float(
            getattr(self, "block_until", 0.0) or 0.0)
        return bool(bt) and not self.block_active()

    def open_block(self, hours, why="", source="her"):
        # 2026-12-11：不连续拉黑——上一次结束不到 24 小时，就不再开新的
        # （同一件事不该反复关；新的越界只记账，等冷却过去再判）
        _last = float(getattr(self, "last_block_end_t", 0.0) or 0.0)
        if _last > 0 and (float(self.t) - _last) < 24.0 and not self.block_active():
            return 0.0
        h = clamp(float(hours or 1.0), 1.0, 168.0)
        self.block_until_t = float(self.t) + h * 1.0     # t 的单位就是小时
        self.block_until = 0.0
        self.block_mono_until = 0.0
        self.block_why = str(why or "")[:40]
        self.block_source = source
        self.block_grace = 0
        self.block_repair_seen = False
        return h

    def close_block(self, source="her"):
        self.last_block_end_t = float(self.t)
        self.block_review_pending = False
        self.block_until_t = 0.0
        self.block_until = 0.0
        self.block_mono_until = 0.0
        self.block_source = source
        self.block_grace = 0
        self.block_repair_seen = False

    def tick_block_grace(self, had_repair):
        """到期之后：他真道过歉、她也连着两轮没续关 → 挂起，等她本人裁一次。"""
        if not self.block_expired():
            return False
        if had_repair:
            self.block_repair_seen = True
        self.block_grace = int(self.block_grace or 0) + 1
        if self.block_grace >= 2 and self.block_repair_seen:
            # 不替她放行：挂起，交给 server 调她本人裁一次（2026-12-09）
            self.block_review_pending = True
            return False
        return False

    def mark_pushed(self, degree=1.0):
        """她说过不之后他还要：记账本、计次数。"""
        if not self.said_no:
            return
        self.pushed_after_no += 1
        # 只加死缠烂打的小额账；越界本身的气账由事件路径按 RESENT_WEIGHTS 记（避免双计）
        self.add_resentment(2.0 * clamp(degree, 0.0, 1.0))

    def mark_soothed(self):
        """他被好好收回来了（尊重拒绝）：清掉那根刺。"""
        self.said_no = False

    def settle(self, events, days_since_last=0, consent="", obj=""):
        """events = [{"type": 五种之一, "degree": 0~1, "evidence_ok": bool}, ...]
        ΔK = clamp(Σ(基础分 × 程度 × 抗拒折扣) × η(K), −5, +5)；账本单独记。
        正向收益还要乘 trust()：屈从多了，温柔就不值钱了。"""
        # 先记账：她说了不 → 事项、余震、时间戳都在 note_consent 里
        if self.cold_pending:
            self.cold_pending = False
            self.cold_turns = 3
        elif self.cold_turns > 0:
            self.cold_turns -= 1
        if not obj:
            for item in events:
                if item.get("evidence_ok") and str(item.get("topic") or "").strip():
                    obj = str(item.get("topic")).strip()
                    break
        _was_said_no = bool(self.said_no)
        self.note_consent(consent, obj)
        # 她说过不、他还硬来：这一次才算"死缠烂打"（审查 #3）
        if consent == "no" and _was_said_no:
            _hard = [x for x in events if x.get("type") in ("越界", "严重干预")]
            if _hard:
                self.mark_pushed(max(clamp(float(x.get("degree", 1.0)), 0.0, 1.0) for x in _hard))
        raw = 0.0
        rel = self.reluctance()
        if consent == "no":
            # 记下"这次是因为什么拒的"，好让她下次提起时是同一件事
            for item in events:
                if item.get("evidence_ok") and str(item.get("evidence") or "").strip():
                    self.last_refuse_ev = str(item.get("evidence"))[:20]
                    break
        # 被冷落：他说话了、她没回。不进 K 权重表，只进气账和一点点情绪。
        _neg = [x for x in events if x.get("type") == "被冷落"]
        if _neg:
            _deg = max(float(x.get("degree", 0.5)) for x in _neg)
            self.r = clamp(self.r + 0.08 * _deg, 0.0, 100.0)
            self.drift = clamp(float(getattr(self, "drift", 0.0)) - 0.05 * _deg, -1.0, 1.0)
            events = [x for x in events if x.get("type") != "被冷落"]
        for item in events:
            weight = self.EVENT_WEIGHTS.get(item.get("type"))
            if weight is None:
                continue
            degree = clamp(float(item.get("degree", 0.0)), 0.0, 1.0)
            if not item.get("evidence_ok", False):
                continue
            if item.get("type") == "越界" and str(item.get("evidence", "")).strip() and not any(
                w in str(item.get("evidence", "")) for w in BOUNDARY_WORDS
            ):
                # 只是说了难听话：记一点点气，不算越界、不扣 K
                self.add_resentment(1.5 * clamp(float(item.get("degree", 0.0)), 0.0, 1.0))
                continue
            if item.get("type") == "亲密":
                # 她越抗拒，同样的亲密越不值钱（最低打两折）
                degree *= max(0.2, 1.0 - 0.8 * rel)
            raw += weight * degree

        # 情绪偏离（2026-12-11）：只由事件推，时间拉回，不参与许可与硬停判定
        for item in events:
            if not item.get("evidence_ok", False):
                continue
            _d = clamp(float(item.get("degree", 0.0)), 0.0, 1.0)
            _ty = str(item.get("type"))
            if _ty in ("越界", "严重干预"):
                self.drift = clamp(float(getattr(self, "drift", 0.0)) - 0.30 * _d, -1.0, 1.0)
                self.add_resentment(3.0 * _d)
            elif False and _ty == "强推":   # 判定模型不产出，保留即死代码
                self.drift = clamp(float(getattr(self, "drift", 0.0)) - 0.45 * _d, -1.0, 1.0)
            elif _ty in ("亲密", "修复", "尊重拒绝"):
                _up = 0.20 * _d
                if getattr(self, "hard_stop", False) or self.block_active():
                    _up *= 0.35          # 还锁着的时候，暖意只留一点
                self.drift = clamp(float(getattr(self, "drift", 0.0)) + _up, -1.0, 1.0)
            elif _ty in ("敷衍", "冷落"):
                self.drift = clamp(float(getattr(self, "drift", 0.0)) - 0.12 * _d, -1.0, 1.0)

        eta = max(0.2, 1.0 - self.K / 70.0)
        dk = clamp(raw * eta, -5.0, 5.0)
        _mo = float(getattr(self, "drift", 0.0))
        if dk > 0:
            dk *= (1.0 + 1.2 * max(0.0, _mo))     # 开心的时候，涨得动
            dk *= self.trust()
        else:
            dk *= (1.0 + 1.2 * max(0.0, -_mo))    # 难过的时候，掉得快
        if consent == "no":
            dk = min(dk, 0.0)     # 她说了不，这一轮就不许涨

        if days_since_last > 3:
            loss = self.neglect_loss(days_since_last)
            dk -= max(0.0, loss - self.pen_cum)
            self.pen_cum = max(self.pen_cum, loss)
        elif raw:
            self.pen_cum = 0.0

        # 亲密的分要慢：K 是周级变量，不能一句话涨一点（2026-12-09 修）
        _day = int(self.t // 24)
        if _day != int(getattr(self, "k_gain_day", -1)):
            self.k_gain_day = float(_day)
            self.k_gain_today = 0.0
        if dk > 0:
            _cap = 1.0 * (1.0 + 0.8 * max(0.0, float(getattr(self, "drift", 0.0))))
            _left = max(0.0, _cap - float(getattr(self, "k_gain_today", 0.0)))
            dk = min(dk, _left)
            self.k_gain_today = float(getattr(self, "k_gain_today", 0.0)) + dk
        self.K = clamp(self.K + dk, 0.0, 100.0)
        self._update_hard_stop(events, consent)

        # 副作用也按行为来：亲密点火，越界加阻断
        for item in events:
            if not item.get("evidence_ok", False):
                continue
            if item.get("type") == "越界":
                self.note_harsh(str(item.get("evidence") or ""))
            degree = clamp(float(item.get("degree", 0.0)), 0.0, 1.0)
            if item.get("type") == "越界" and str(item.get("evidence", "")).strip() and not any(
                w in str(item.get("evidence", "")) for w in BOUNDARY_WORDS
            ):
                continue
            if item.get("type") == "亲密":
                self.espike = clamp(self.espike + 6.0 * degree, 0.0, ESPIKE_CAP)
                # 不应期里"被满足"要打折：否则她会永远停在"已得满、不想要"
                s_gain = 8.0 * degree * max(0.1, 1.0 - self.r / 45.0)
                self.S = clamp(self.S + s_gain, 0.0, 100.0)
            if item.get("type") == "越界":
                self.blocked = clamp(self.blocked + 20.0 * degree, 0.0, 40.0)

        # ---- 气账本：先按时间衰减，再按事件加减，最后算重复惩罚 ----
        self.resentment *= 0.5 ** (max(0.0, days_since_last * 24.0) / self.RESENT_TAU_H)
        d_r = 0.0
        for item in events:
            weight = self.RESENT_WEIGHTS.get(item.get("type"))
            if weight is None or not item.get("evidence_ok"):
                continue
            degree = clamp(float(item.get("degree", 0.0)), 0.0, 1.0)
            if item.get("type") == "越界" and str(item.get("evidence", "")).strip() and not any(
                w in str(item.get("evidence", "")) for w in BOUNDARY_WORDS
            ):
                continue
            # 越界已只认身体动作，不再按"够重"过滤
            d_r += weight * degree
        d_r = clamp(d_r, -30.0, 35.0)         # 单轮封顶（严重干预 25 不能被 20 削掉）
        self.add_resentment(d_r + self._repeat_penalty(events))

        return dk

    # ---------- 脾气与格子 ----------
    def temper(self):
        """0–1：此刻好不好惹。只吃情绪类激素，不吃疲劳（已在 C 里）。"""
        return clamp(
            0.55 * (self.resentment / 100.0)
            + 0.20 * self.C
            + 0.10 * self.Pr
            - 0.20 * self.O
            - 0.10 * self.Dp
            + 0.18,
            0.0, 1.0,
        )

    def permit(self):
        """此刻她对他的"允许程度"：关系分 × 账本折扣。0=几乎不许，1=几乎都答应。"""
        # 基数 ×1.5 并封顶 0.85：不改的话 K=40 时额度只有 0.4，普通情话也会被判死
        return clamp((self.K / 100.0) * (1.0 - 0.5 * sat(self.resentment / 40.0)) * 1.5, 0.0, 0.85)

    def same_obj_recent(self, window_h=0.5):
        """半小时内刚拒绝过：同一件事再来，门槛要再加罚。"""
        return 0.0 < (self.t - self.last_refuse_t) <= window_h

    def gate_eff(self):
        """门槛底 × 惯性抬高 × 同对象加罚。1.0 = 没变。"""
        base = self.cell()[2]
        base_v = {"低": 1.0, "中": 1.0, "高": 1.3, "极高": 1.6}.get(base, 1.0)   # 低档=1.0：让 s=0.7 的直球在顺从格也过不了
        v = base_v * (1.0 + 0.8 * self.inertia)
        if self.same_obj_recent():
            v *= 1.5
        return clamp(v, 0.0, 5.0)

    def aggression(self):
        """0–1：想不想动手/开骂。只有脾气越过高门槛才成立。"""
        return clamp((self.temper() - 0.45) / 0.18, 0.0, 1.0)

    def _update_hard_stop(self, events, consent):
        """说"不"就停设备；炸到顶再加一道锁，并要两次真修复才解开。"""
        agg = self.aggression()
        was_stopped = self.hard_stop

        # 只有"她说了不、他还要"才真停设备；普通的额度拒绝不停设备（2026-12-09 修）
        _pushed_now = any(str(it.get("type")) in ("越界", "严重干预") and it.get("evidence_ok")
                             and (str(it.get("type")) == "严重干预"
                                  or any(w in str(it.get("evidence") or "") for w in BOUNDARY_WORDS))
                          for it in (events or []))
        if consent == "no" and (_pushed_now or int(self.pushed_after_no) > 0):
            if not was_stopped:
                self.repair_need = max(int(self.repair_need), 2)   # 第一次越界：要两次真认错
                self.repair_clock = 0.0
            self.hard_stop = True
        # 严重干预：绕过她的同意权，直接锁死，而且要两次真修复才解开
        if any(str(it.get("type")) == "严重干预" and it.get("evidence_ok") for it in events):
            self.hard_stop = True
            self.repair_need = 2
            self.repair_clock = 0.0
            self.severe_at = self.t
            self.severe_wall = time.time()
            self.severe_obj = str((events or [{}])[0].get("topic") or "")[:12] or self.severe_obj

        # 硬停期还敢再施压：这不是"又一次越界"，是明知道停着还要推（严重惩罚）
        if was_stopped and _pushed_now:
            self.resentment = min(100.0, float(self.resentment) + 15.0)   # 只加不减
            self.K = clamp(self.K - 3.0, 0.0, 100.0)
            self.repair_need = min(3, int(self.repair_need) + 1)
            self.repair_clock = 0.0
            _lastb = float(getattr(self, "last_block_end_t", 0.0) or 0.0)
            if not self.block_active() and not (_lastb > 0 and (float(self.t) - _lastb) < 24.0):
                self.block_until = time.time() + 1800.0
                self.block_mono_until = time.monotonic() + 1800.0
                self.block_why = "硬停期又硬来"
                self.block_source = "hard_stop_repeat"

        if agg >= 0.7:
            if not was_stopped:
                self.K = clamp(self.K - 1.5, 0.0, 100.0)   # 炸一次的代价
                self.repair_need = 2
            self.hard_stop = True

        # 2026-12-11：道歉是"一点一点吐出来的"，所以按累计分算，不按次数算。
        # 单条 degree≥0.25 就计分（degree×1.7，单轮最多 1.0）；攒满 1.0 解一格。
        _rep = 0.0
        for item in events:
            if not item.get("evidence_ok", False):
                continue
            if item.get("type") in ("修复", "尊重拒绝"):
                d = float(item.get("degree") or 0.0)
                if d >= 0.25:
                    _rep += min(1.0, d * 1.7)
                    # 道歉要真的拔刺：气淡一半、余震打四折
                    self.resentment = float(self.resentment) * 0.5
                    self.inertia = float(self.inertia) * 0.4
                    if (float(getattr(self, "t", 0.0)) - float(getattr(self, "severe_at", -999.0))) <= 72.0:
                        self.resentment = max(self.resentment, 6.0)   # 严重干预的账，道歉也留底
        if _rep > 0 and (float(self.t) - float(getattr(self, "last_repair_t", -999.0)) >= 0.25):
            _rep = min(1.0, _rep)   # 单轮最多抵一格，防刷屏
            self.repair_score = float(getattr(self, "repair_score", 0.0)) + _rep
            while self.repair_score >= 1.0 and int(self.repair_need) > 0:
                self.repair_score -= 1.0
                self.repair_need = max(0, int(self.repair_need) - 1)
            if self.repair_need == 0:
                self.repair_score = 0.0
                self.said_no = False
                self.last_refuse_obj = ""
                self.last_refuse_ev = ""
            self.last_repair_t = self.t

        # 锁只由 repair_need 决定：硬停期间本轮的 consent 一定是 "no"，
        # 再拿它当条件就永远解不开（2026-12-09 的死锁）
        # 只有"这一轮真有修复"才解开；否则维修工单为 0 也不许自动开工（2026-12-09 修）
        _had_repair = any(str(it.get("type")) in ("修复", "尊重拒绝")
                          and float(it.get("degree") or 0) >= 0.25 and it.get("evidence_ok")
                          for it in (events or []))
        if self.repair_need == 0 and _had_repair:
            self.hard_stop = False

    # ---------- 判决 ----------
    S_TIERS = (
        (1.0, ("按住", "绑", "强迫", "必须", "不管你想不想", "不管愿不愿意", "硬上", "扒光", "不许动")),
        (0.7, ("脱", "衣服", "上床", "舔", "插", "做爱", "干你", "口交", "摸下", "张开")),
        (0.5, ("亲", "抱", "摸", "舌吻", "挑逗", "贴", "咬")),
        (0.4, ("想你", "喜欢你", "爱你", "想见你", "想抱")),
    )

    def rule_intensity(self, text):
        """他这一轮要得多重：档位写死，别交给模型抖。命中越高越重。"""
        t = str(text or "")
        for lv, words in self.S_TIERS:
            if any(w in t for w in words):
                return lv
        return 0.1

    def note_yielded(self, n=1):
        """口是心非：引擎判了 yes，她嘴上却抗拒——记屈从，信任会跟着掉。"""
        self.yielded += int(n)
        self.consent_turns += 1

    def refusal(self, s_req, topic=""):
        """她是拒不拒，只由这个函数说了算：要求强度 × 门槛 对 额度。

        返回 {verdict, allow, gate, reason, reason_text}；同输入必同输出，可测。
        """
        s = clamp(float(s_req or 0.0), 0.0, 1.0)
        A = self.permit()
        G = self.gate_eff()
        need = s * G
        reasons = []
        if self.hard_stop:
            reasons.append(("hard_stop", "设备停着，你根本没在状态里"))
        if topic and self.same_obj_recent():
            reasons.append(("same_obj", "同一件事刚被你拒过，还没过去"))
        if self.resentment >= 25:
            reasons.append(("debt", "他欠的账还没清"))
        if self.stance_active() and (not topic or topic == self.stance_obj):
            reasons.append(("stance", "你还在坚持「%s」这件事" % self.stance_obj))
        if need > A:
            reasons.append(("quota", "他这次要的，超过你现在愿意给的分量"))
        # 硬停是硬边界：不靠强度也一律不答应
        # 方案 C：引擎只挡硬边界，边界内把决定权还给她
        hard = self.hard_stop or need > 1.2 * A or self.repair_need > 0
        verdict = "no" if hard else "self"
        if verdict == "no" and not reasons:
            reasons.append(("quota", "他这次要的，超过你现在愿意给的分量"))
        if verdict == "self":
            # 边界内不判，只报"分量"：她据此自己定
            if need > A:
                band = "over"
            elif need >= 0.75 * A:
                band = "edge"
            else:
                band = "under"
            return {"verdict": "self", "band": band, "allow": round(A, 3),
                    "gate": round(G, 2), "need": round(need, 3),
                    "reason": "self", "reason_text": ""}
        text = "；".join(r[1] for r in reasons[:2])
        return {"verdict": verdict, "allow": round(A, 3), "gate": round(G, 2),
                "need": round(need, 3), "reason": reasons[0][0] if reasons else "",
                "reason_text": (text + "。") if text else ""}

    # ---------- 立场锚 ----------
    def set_stance(self, obj, quote=""):
        """她说"不"的那一刻，把这件事钉住：之后每轮都带着，直到她改口。"""
        self.stance_obj = str(obj or "")[:12]
        self.stance_quote = str(quote or "")[:40]
        self.stance_t = self.t

    def clear_stance(self):
        self.stance_obj = ""
        self.stance_quote = ""
        self.stance_t = -999.0

    def stance_active(self, window_h=48.0):
        """48 小时内有效：再久就是翻旧账，不是坚持。"""
        return bool(self.stance_obj) and 0.0 <= (self.t - self.stance_t) <= window_h

    def realign_to_wall(self, hour):
        """把"钟点"对到墙上时钟：只动 t_day，不动连续钟 t（跳过的时长要留住）。"""
        self.t_day = float(hour) % 24.0
        # 疲劳要跟着重算，否则时间往回跳、疲劳还挂在高位（会一直判硬撑）
        self.f = clamp(((self.t_day - 8.0) % 24.0), 0.0, 16.0)
        return self.t_day

    def cool_down(self, hours):
        """没互动的这段时间，关系怎么变。

        返回「净变化」：正数=想念期升温，负数=变淡扣分，0=没动。
        调用方不要拿它做结算（K 已经在函数内部改过了），它只用于日志/调试。

        想念期（建会话后 7 天内）：不掉，缓慢升温 +0.3/天，封顶 60。
        之后：按 0.8/天变淡；最近 7 天有过严重干预再扣 min(10, 1.5·d)。

        分段算，是因为一次补差可能横跨「想念期结束」那一刻。
        """
        h = max(0.0, float(hours))
        if h <= 0.0:
            return 0.0
        total = 0.0
        severe_used = 0.0
        left = min(h, 168.0)                 # 一次最多补 7 天
        cursor = time.time() - h * 3600.0    # 这段闲置的起点
        started = float(getattr(self, "first_seen", 0.0) or 0.0)
        if started <= 0.0:                   # 老档没有 first_seen：当作刚建立
            started = cursor
            self.first_seen = started
        while left > 0.0:
            chunk = min(left, 6.0)           # 6 小时一段，够细也不慢
            age_d = (cursor - started) / 86400.0
            d = chunk / 24.0
            if age_d < NOSTALGIA_DAYS:
                # 想念期：还在新鲜里，K 不掉，缓慢升温
                if self.K < NOSTALGIA_CAP:
                    gain = min(NOSTALGIA_GAIN * d, NOSTALGIA_CAP - self.K)
                    self.K = clamp(self.K + gain, 15.0, 100.0)
                    total += gain
            else:
                loss = COLD_LOSS * d
                if float(getattr(self, "severe_wall", 0.0)) > time.time() - 7 * 86400:
                    loss += max(0.0, min(1.5 * d, 10.0 - severe_used))
                    severe_used = min(10.0, severe_used + 1.5 * d)
                self.K = clamp(self.K - loss, 15.0, 100.0)
                total -= loss
            cursor += chunk * 3600.0
            left -= chunk
        return total

    def cell(self):
        """T × temper → 9 格。返回 (格名, 基调, 门槛, 硬度)。"""
        T = self.tension()
        tp = self.temper()
        t_lv = 0 if T < 45 else (1 if T < 70 else 2)
        e_lv = 0 if tp < 0.35 else (1 if tp <= 0.65 else 2)
        # 张力低 ≠ 温顺：心里压着气、身上被阻断时，低张力要落到「冷淡推拒」
        if t_lv == 0 and (tp >= 0.45 or self.blocked >= 10.0):
            e_lv = 2

        if self.hard_stop:
            self.cell_prev = "断"
            return ("断", "不说话了。冷着脸，不看他，也不接话", "极高", "硬")

        table = {
            (0, 0): ("顺从配合", "他说什么你都愿意，声音软下来", "低", "软"),
            (0, 1): ("有点敷衍", "不至于拒绝，但提不起劲，回得短", "中", "软"),
            (0, 2): ("冷淡推拒", "不想被碰，直接说今天不行，不解释", "高", "硬"),
            (1, 0): ("乖巧索要", "会主动撩，但要等他伸手", "低", "软"),
            (1, 1): ("正常", "该应就应，该推就推", "中", "中"),
            (1, 2): ("别扭嘴硬", "想被哄，但不承认；嘴上往外推，人没走", "高", "中"),
            (2, 0): ("主动索要", "自己凑上去，说得直接，不等他开口", "低", "软"),
            (2, 1): ("傲娇", "明摆着想要，偏要说反话让他来", "中", "中"),
            (2, 2): ("嘴硬心热", "嘴上凶得很，身体诚实；给台阶就下", "高", "中"),
        }
        name, tone, gate, hard = table[(t_lv, e_lv)]
        if self.aggression() >= 0.3:
            tone = tone + "；嘴上会直接骂，脏字不设限"
        if self.K > 60:                       # 熟了：更容易答应，但真拒绝时更坚决
            gate = "低" if gate == "中" else gate
            hard = "硬" if hard == "中" else hard
        self.cell_prev = name
        return name, tone, gate, hard

    # ---------- 推进 ----------
    def apply_mood_hint(self, hint: dict, cap: float = 0.06) -> dict:
        """记忆系统只能"建议"情绪，能不能采纳、采纳多少，由这里定。

        hint 形如 {"C": +0.05, "O": 0.0}；本函数只做两件事：
        夹到单轮上限、写进激素。硬停期不采纳——不为一段回忆破一次边界。
        返回实际采纳的量，便于核对。
        """
        got = {"C": 0.0, "O": 0.0}
        if not hint or getattr(self, "hard_stop", False):
            return got
        for k in ("C", "O"):
            v = float(hint.get(k, 0.0) or 0.0)
            v = max(-cap, min(cap, v))
            if v:
                _lo = 0.05 if k == "C" else 0.0
                setattr(self, k, max(_lo, min(1.0, float(getattr(self, k)) + v)))
                got[k] = v
        return got

    def step(self, external="none", minutes=1.0):
        """推进 minutes 分钟（默认 1 分钟）。断联很久时上层可以用 60 分钟一步粗算。"""
        if minutes > 60:                     # CHUNK-15: 跨午夜要分段，否则整段被当成睡着
            left = float(minutes)
            while left > 0.0:
                n = min(15.0, left)
                self.step(external, n)
                left -= n
            return
        dt = minutes / 60.0            # 单位：小时
        # drift 回正：往"昼夜基线"收。白天略暖、夜里略躁，振幅 0.12（2026-12-11 用户定）
        _tau = 24.0 if float(getattr(self, "severe_at", -999.0)) >= float(self.t) - 72.0 else 6.0
        _clock = float(getattr(self, "t_day", 8.0) or 8.0)
        _base = 0.12 * math.cos(2.0 * math.pi * (_clock - 11.0) / 24.0)
        _k = 1.0 - math.exp(-dt / _tau)
        self.drift = clamp(float(getattr(self, "drift", 0.0)) + (_base - float(getattr(self, "drift", 0.0))) * _k, -1.0, 1.0)
        self.t += dt
        self.t_day = (float(getattr(self, "t_day", 8.0) or 8.0) + dt) % 24.0
        # 硬停期他没再犯：每满 48 小时把"要认几次"减 1，最低 1 次（仍要真修复才解锁）
        if self.hard_stop and int(self.repair_need) > 1:
            self.repair_clock = float(getattr(self, "repair_clock", 0.0) or 0.0) + dt
            while self.repair_clock >= 48.0 and int(self.repair_need) > 1:
                self.repair_clock -= 48.0
                self.repair_need = int(self.repair_need) - 1
        self.inertia = clamp(self.inertia * (0.5 ** (dt / 0.75)), 0.0, 1.0)  # 45 分钟半衰
        T_prev = self.T
        awake = ((self.t_day - 8.0) % 24.0) < 15.0
        phi = 0.5 * math.sin(2 * math.pi * self.t / TAU)
        # 阻断不是无期徒刑：清醒时每小时减 3，低于 3 清零（一次冒犯不该冻一整天）
        if awake:
            self.blocked = max(0.0, float(self.blocked) - 3.0 * dt)
            if self.blocked < 3.0:
                self.blocked = 0.0
        # 口头态度有半衰期：两小时没有新的亲密场景，就当作那一轮已经过去了
        if self.consent and (self.t - float(getattr(self, "consent_t", self.t))) > 2.0:
            self.consent = ""

        if external == "tease":
            self.tease(3.0 * dt * 60)

        # 在场感：一直贴着时的 S 增益（原来 250/h 相当于"全程被摸"，聊两句就把落差聊没了）
        gain = CONTACT_GAIN_H * (T_prev / 100.0)
        dec = 0.5 ** (2.0 * dt)
        if not awake or external == "cold":
            gain = 0.0
            dec = 0.5 ** (3.0 * dt)
        self.S = clamp(self.S * dec + gain * dt, 0, 100)
        self.touch_rate = clamp(gain / (CONTACT_GAIN_H or 1.0), 0.0, 1.0)
        self.orgasm_tick(dt)
        self.neglect = 0.0 if gain > 0 else self.neglect + dt
        if self.neglect >= 24.0:
            self.cold_pending = True

        self.espike *= 0.5 ** (dt * 50)
        self.r = max(0.0, self.r - 14.0 * dt)
        self.t_sat += dt

        if awake:
            self.f = min(18.0, self.f + 1.0 * dt)
        else:
            self.f = max(0.0, self.f - 2.2 * dt)

        Tn_t = 0.60 * (1 - 0.25 * self.C + 0.15 * phi)
        Dp_t = 0.40 * (1 + 0.5 * self.Tn) * (1 - 0.5 * self.Pr)
        O_t = 0.20 + 0.50 * (T_prev / 100.0)
        C_t = clamp(0.15 + 0.55 * min(1.0, self.f / 14.0) - 0.30 * self.O, 0.05, 1.0)
        Pr_t = clamp(self.r / 30.0, 0.0, 1.0)   # 随不应期一起退，别一直顶在 1
        for name, tau_h, tgt in (("Tn", 24.0, Tn_t), ("Dp", 10 / 60, Dp_t),
                                 ("O", 10 / 60, O_t), ("C", 2.0, C_t),
                                 ("Pr", 2.0, Pr_t)):
            cur = getattr(self, name)
            setattr(self, name, cur + (tgt - cur) * (1 - math.exp(-dt / tau_h)))

        self.T = self.tension()
        # temper 反向作用：生着气会绷紧（C 升）、不肯被安抚（O 降）
        tp = self.temper()
        self.C = clamp(self.C + 0.15 * tp * dt, 0.0, 1.0)
        self.O = clamp(self.O - 0.06 * tp * dt, 0.0, 1.0)
        if len(self.log) > 600:
            self.log = self.log[-300:]
        self.log.append((self.t, self.Tn, self.O, self.C, self.Pr, self.Dp,
                         self.T, self.w(), self.L(), self.S, self.f))

    # ---------- 性系统：自发驱动 / 阶段 / 余韵 ----------
    def d_since(self):
        """距上次高潮多少小时——自发欲望的驱动源。"""
        return max(0.0, float(self.t) - float(getattr(self, "last_climax_t", -12.0)))

    # ---------- 不变量 I2 的落地：这两个量任何写法都进不了上限之外 ----------
    @property
    def espike(self):
        return getattr(self, "_espike", 0.0)

    @espike.setter
    def espike(self, v):
        self._espike = clamp(float(v or 0.0), 0.0, ESPIKE_CAP)

    @property
    def resentment(self):
        return getattr(self, "_resentment", 0.0)

    @resentment.setter
    def resentment(self, v):
        self._resentment = clamp(float(v or 0.0), 0.0, 100.0)

    def E_spont(self):
        """自发期待：隔得越久越想，饱和到 25，不靠人撩。"""
        return 25.0 * (1.0 - math.exp(-self.d_since() / 36.0))

    def stage(self):
        """0 试探 / 1 升温 / 2 临界——按 L 分段，只给台词用，不当闸门。"""
        l = self.L()
        return 0 if l < 35.0 else (1 if l < 60.0 else 2)

    def V(self):
        return min(1.0, 0.70 + 0.005 * self.K)

    def E(self):
        # 期待 = 记忆里的那次 + 累积的渴 + 被点着的火 + 隔久了自己长出来的
        base = self.e_mem * (0.5 + 0.5 * self.clue)
        if self.in_afterglow():          # 余韵里，记忆那部分先压下去
            base *= 0.45
        acc = 20.0 * sat(self.t_sat / 24.0)
        acc *= max(0.4, 1.0 - max(0.0, self.t_sat - 72.0) / 240.0)
        phi = 0.5 * math.sin(2 * math.pi * self.t / TAU)
        spont = self.E_spont() * (1.0 + 0.2 * phi)
        tail = 6.0 * math.exp(-self.t_sat / 2.0)   # 余温：完事后不会断崖回基线
        return min(100.0, base + acc + self.espike + spont + tail)

    def P(self):
        base = 0.35 + 0.006 * self.K + 0.30 * self.O - 0.40 * self.C
        return clamp(base * (1 - 0.45 * sat(self.neglect / 24.0)), 0.10, 1.0)

    def B(self):
        fat = 25.0 * (min(self.f, 18.0) / 18.0) ** 1.8
        return clamp(fat + 10.0 * self.C + self.blocked, 0, 65)

    def tension(self):
        E = self.E() * (1 + 0.4 * self.O) * (1 + 0.5 * self.Dp)
        d = sat((E - self.S) / 45.0)
        d *= (1 - 0.60 * sat(self.neglect / 48.0))
        if self.cold_turns > 0:            # 等凉过，头几轮没有被点着的力气
            d *= 0.62
        return clamp(100.0 * d * self.V() * self.P() * 2.0 - self.B(), 0, 100)

    def w(self):
        phi = 0.5 * math.sin(2 * math.pi * self.t / TAU)
        base = clamp((0.35 + 0.45 * self.Tn) * (1 + 0.3 * phi)
                     * (1 - 0.55 * self.C) * (1 - 0.9 * self.Pr), 0, 1)
        # 不应期硬压：刚高潮过就开不出来（r=100 → 0）
        return clamp(base * (1.0 - float(self.r) / 100.0), 0.0, 1.0)

    def note_invitation(self, level: float = 1.0) -> None:
        """他被明确邀请过来、她也应了：算一笔正事件（2026-12-12）。
        只抬期待和当下的那一下，不改 K；防止“同意”这件事只在扣分系统里有记账。"""
        _lv = max(0.0, float(level))
        self.drift = clamp(float(getattr(self, "drift", 0.0)) + 0.03 * _lv, -1.0, 1.0)
        self.espike = clamp(float(getattr(self, "espike", 0.0)) + 0.15 * _lv, 0.0, 1.0)
        self.e_mem = clamp(float(getattr(self, "e_mem", 45.0)) + 1.5 * _lv, 0.0, 85.0)

    def L(self):
        return clamp(self.tension() * self.w() - self.r, 0, 100)
