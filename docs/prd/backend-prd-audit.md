# 31 · 后端 PRD 合规复审（2026-12-05 17:45，HEAD `c7eeba4`）

> 方式：读源码 + 跑测试 + 打接口，不采信旧报告结论。mock 后端 `http://127.0.0.1:8787`；命令均在 `/root/workspace/budian-harness/backend`。
> 结论先行：**PRD 的后端硬指标基本全部有实现+测试+接口证据**；真正未完成/未验证的是 4 项：真实供应商联调、6:00–8:00 彩蛋、语言 i18n、Plan/远程等依赖真实模型的旅程。

## 1. 已验证符合（附可复跑证据）

| # | PRD 条款 | 实现位置 | 证据 |
|---|---|---|---|
| 1 | §3 系统提示注入系统/语言/日期 | `runtime.build_system_prompt` | `python -c`：`当前系统/当前语言/当前日期` 均为 True |
| 2 | Ultra 调优原文逐字注入（仅主代理 ultra） | `prompt_guidance.ULTRA_MODE_TUNING` | `pytest tests/test_prompt_guidance.py`（7 项，含运行时捕获 ChatRequest）；`effort=ultra` 时提示长度 1973 vs 1134 |
| 3 | 主动派子代理策略 + 子代理不可再 spawn | `DELEGATION_POLICY`、child 分支 | 同上；`pytest tests/test_mock_delegation.py`（2 项：spawn→审批→agent.completed→父代理注入） |
| 4 | §6 Ultra 显示但传输 max | `providers/router.py`、`runtime` | `pytest tests/test_acceptance_provider_contract.py`（ultra→body effort=max） |
| 5 | §7 子代理最多 8 并发、read-only/full、结束唤醒父、kill | `runtime.py:1288`、`tools/agents.py` | `count_active_children >= 8` 拒绝；`pytest tests/test_agents.py`、mock 实测 2 spawn/1 审批 |
| 6 | §4 压缩 85% + 保留区 + summary 回灌 + trace 回读 | `context.py`、`runtime._history_messages` | `pytest tests/test_acceptance_compaction.py`（5 项）；`/api/health` → `compact_threshold:0.85` |
| 7 | 历史完整回读（2M 落库 + offset/limit 分页） | `runtime._execute_tool_call`、`tools/history.py` | `pytest tests/test_gap_fixes.py`（6 项，含 30 万字符完整回读） |
| 8 | §15 审批三态 + 仅敏感工具拦截 + full 跳过 | `permissions.py` | `pytest tests/test_acceptance_approvals.py`（5 项）+ `tests/test_gap_fixes.py`（read_file 不弹审批） |
| 9 | §15 提问多问题/A-B-C/自定义/非阻塞/回答注入 | `questions.py`、`tools/ask.py` | `pytest tests/test_mock_question.py`；E2E `e2e-extra.mjs` 8/8 |
| 10 | §12 运行中消息队列在工具执行后发出 | `runtime._deliver_queued_midrun` | `pytest tests/test_queue_midrun.py` |
| 11 | §6 重试 5 次 / 间隔 5 秒 | `config.py:43-44`、`runtime.py:561` | 默认值与代码路径；`BUDIAN_RETRY_ATTEMPTS/DELAY` 可覆写 |
| 12 | §13 wait 上限 900s | `tools/shell.py:399,407` | `min(900, max(0, seconds))`；`pytest tests/test_acceptance_history_shell.py` |
| 13 | Go 两个自定义头只发 Go 端点 | `providers/openai_chat.py` | `pytest tests/test_acceptance_provider_contract.py`（User-Agent、x-opencode-session） |
| 14 | §6 5 个模型预设 | `providers/mock.py`、`config PRRESETS` | `GET /api/models` → 5 个（deepseek-v4.1-flash、glm-5.3、kimi-k3.1-pro、claude-haiku-5-5、gpt-6-luna） |
| 15 | §5 goal 状态/自动续跑/暂停停止删除 | `app.py` goal 路由、`runtime` goal 逻辑 | `pytest tests/test_goal_actions.py` |
| 16 | §8 Skills 两处（提示注入 + 工具读取） | `runtime.build_system_prompt(skills=...)`、`tools/skill.py` | `pytest tests/test_skills.py` |
| 17 | 远程控制（原稿 P16「实验性」，PRD 未收录，裁定可占位） | `GET /api/remote` → 501；UI 入口弹「此功能开发中」 | 接口实测 501；`dist/app.js:1353` 占位与裁定一致 |

汇总：`pytest -q tests/test_acceptance_*.py tests/test_prompt_guidance.py tests/test_mock_*.py tests/test_queue_midrun.py tests/test_gap_fixes.py` → **37 passed**；全量 **320 passed**（2026-12-05 17:06）。

## 2. 真实差距（不美化）

| # | 问题 | 性质 | 证据 | 严重度 |
|---|---|---|---|---|
| G1 | **无真实 DeepSeek / OpenCode Go Key**：真实请求、流式、工具调用、图片、额度均未联调 | 外部阻塞 | 本机无可用 Key；`/api/health.api_key_configured=false`；`/api/usage` 在 mock 下 409 | P0（验收阻塞） |
| G2 | **语言设置只改 `document.documentElement.lang` 与标记**，界面文案未翻译；设置页自己写着「仅更改页面语言标记，界面译文尚未接入」 | 未实现 | `dist/settings-page.js` choose-language；设置页提示 | P2 |
| G3 | **6:00–8:00 彩蛋后半句**未提供，当前占位「你说的对，但是」 | 内容缺失 | `dist/greeting.js`；裁定记录 | P2 |
| G4 | **Plan 模式完整旅程**（模型写 plan.md → 用户批准/修改）依赖真实模型，mock 只验证 `/plan` 前缀与 plan_suffix 注入 | 未验证 | `runtime.py:402-407`；mock 不产工具调用 | P1（需真实 Key） |
| G5 | 逐秒 diff 无后端流式增量（前端 ticker 已按秒刷新，后端只在工具完成时发 `file.changed`） | 架构限制（PRD 未要求流式） | `runtime._execute_tool_call` 完成后才 emit | P3 |

## 3. 不算差距但需说明

- **子代理写范围**：PRD §7（line 111）只规定「只读 / 完全权限」两种，没有细粒度目录范围；实现与 PRD 一致，不需要补。
- **远程控制**：PRD 正文无此功能，仅 P16 原稿出现；裁定允许「此功能开发中」占位，当前实现符合裁定。
- 压缩手动接口未触发时 `after_tokens` 口径与 UI 读法不同（观察项，不影响 85% 自动压缩）。

## 4. 下一步

1. 拿到真实 Key 后跑：真实请求/流式、工具调用、图片、额度接口、Plan 全旅程、子代理真实并发。
2. 语言 i18n 若要做，建议先做「设置页 + 首页 + 关键按钮」的中英双语，避免全站重写。
3. 彩蛋后半句等内容一到即补。
