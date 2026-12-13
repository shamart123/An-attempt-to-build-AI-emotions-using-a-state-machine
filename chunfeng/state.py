# 状态定义与迁移：唯一真源在这里。
SCHEMA_VERSION = 1

STATE_KEYS = ("t", "t_day", "Tn", "O", "C", "Pr", "Dp", "S", "e_mem", "clue", "espike", "above_min",
              "blocked", "f", "t_sat", "K", "r", "neglect", "pen_cum",
              "climax_count", "climax_day", "resentment", "last_act", "act_hist", "cell_prev",
              "consent", "said_no", "pushed_after_no", "yielded", "consent_turns",
              "inertia", "last_refuse_obj",
    "last_refuse_ev", "last_refuse_t", "last_repair_t", "severe_at", "severe_obj",
              "hard_stop", "repair_need", "stance_obj", "stance_quote", "stance_t",
              "block_until", "block_why", "block_source", "block_grace", "block_repair_seen",
              "received_during_block", "block_mono_until", "block_until_t",
              "block_review_pending", "last_block_end_t", "consent_missing",
              "k_gain_day", "k_gain_today", "severe_wall", "harsh_times", "harsh_escalated",
              "last_climax_t", "brief_count", "brief_at",
              "cold_pending", "cold_turns",
              "C_stim", "afterglow_until", "touch_rate", "tease_lvl",
              "repair_clock", "repair_score", "drift", "last_seen", "paused", "first_seen")


# 老会话文件没有 schema_version，视为 1；将来加字段时在这里补迁移。
def migrate(raw):
    """把任意旧版本的存档补成当前结构，返回 (state, version)。"""
    data = dict(raw or {})
    ver = int(data.get("schema_version", 1))
    if ver < 1:
        ver = 1
    data["schema_version"] = SCHEMA_VERSION if ver > SCHEMA_VERSION else ver
    for k in STATE_KEYS:
        data.setdefault(k, None)
    return data, data["schema_version"]
