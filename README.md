[README-暂停.md](https://github.com/user-attachments/files/36281275/README-.md)
# 春风 · 暂停包（2026-12-12）

状态：**项目暂停**。8788 服务已停，代码、测试、文档、备份都留在原地。

## 现在是什么
surfcore 作宿主；`chunfeng/` 是叠在上面的状态层（内分泌 / 张力 / 开度 / 性 / 脾气 / 气账 / 关系 / 记忆 / 判定 / 注入）。

两条链路：
- 网页：`C:\Users\32149\PycharmProjects\PythonProject1\内分泌\text2_fixed.py`（Streamlit，轮询 8788）
- 侧栏状态：`/state?name=...`

## 怎么起
```
cd C:\Users\32149\.dsh\surfcore\state\bili-agents
python -m chunfeng.server
```
健康检查：`curl http://127.0.0.1:8788/health`
前端另起 Streamlit。

## 包里有什么
- `chunfeng/*.py`：引擎与服务端
- `chunfeng/tests/`：自检
- 文档：`项目记录-2026-12-12-暂停.md`（九节，含现象 11 条与判据）、`补记-2026-12-12-私聊修复.md`（十节）
- 历史文档：`废话系统-规格-v1.md`、`废话系统-数学形式.md`、`能力接口工程-概要-v0.md`
- `AGENTS.md`：用户立的规矩

## 没进包（留在原地）
- `chunfeng/sessions/`：所有会话记录
- `chunfeng/memory/`：记忆本
- `*.bak-*`：本次改动的备份
- surfcore 的 `memory-card*`：在 `C:\Users\32149\Apps\surfcore\archive\2026-11-21_封存\`

## 回滚
每个改动都有 `.bak-2026121x-*` 备份，覆盖回去即可。最近几处：
`engine.py.bak-20261212-invite`、`server.py.bak-20261212-invite`、`server.py.bak-20261212-card`、`memory.py.bak-20261212-count`、`persona.txt.bak-20261212-745`。

## 已知的坏
- T/L 会被 drift 的负值一整天拖着走，正事件补不回来
- 她仍会漏档位、偶尔编次数（已加护栏但没根治）
- 目的系统只有空壳
- 两套系统叠着跑，责任边界不清
