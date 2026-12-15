# 交付检查表（2026-12-13）

目标：PRD/交接的 7 条交付要求 + 追加约束全部落地并推送到 `main`。
每条给出**代码位置 / 测试证据 / 文档**，不写"应该可以"。

仓库状态（本表定稿时）：`main` = `be03ae7`，与 `origin/main` 一致，工作区干净；
全量后端测试 **782 passed / 3:57**；真实模型 E2E 功能矩阵 **14/14 PASS**。

> 之后又叠了多轮审计修复。**最新实测（2026-12-14）**：`main` = `dbb138e`，
> 全量测试 **871 passed / 3:48**（12-14 收工前只读验收复跑；新增自动审批策略、选模型、第三方推广拦截等回归）。
> 本表下方各条的实现位置仍是有效索引；测试数字以上面这行为准。
>
> 2026-12-15 再叠 1214 标识 / MiniMax 接入：全量 **920 passed / 4:28**（CSS 契约 44、并行工具 9）。
>
> 2026-12-15 再补移动端模型控件触控宽度：全量 **922 passed / 4:48**（CSS 契约 46）。
>
> 2026-12-15 再修右栏空态真实居中：全量 **923 passed / 4:27**（CSS 契约 47）；对比度 P1-5/P1-6 复核通过。
>
> 2026-12-15 再修供应商预设二级菜单锚点 + 手机供应商名截断：全量 **925 passed / 4:22**（CSS 契约 48、provider preset 5）。
>
> 2026-12-15 晚间（ZCode 对话页复刻 / 集成轮）：基线 `59e9c9d`；后端审计 5 条回归加入前
> **988 passed**，加入后 **993 passed / 7:00**（本仓库基线实测）。视觉线 `64b49a2` 与
> QA parity `b36be56` 待合并，最终全量数字待补；范围与待补项见 `docs/backlog.md` 顶部。
>
> 2026-12-15 深夜（合并收口）：集成 `f4207cb`（含 `7ca9ed4`、`b36be56`、`64b49a2`、
> `fe270df`、`60ccd11` 等）。上一阶段 `59e9c9d` 的 993 passed / 7:00 为历史快照，不代表
> 当前合并结果；**当前最终全量与部署数字由根代理收尾**。剩余待补见 `docs/backlog.md`
> 顶部第 8 节。
>
> 2026-12-15 深夜二轮（当时候选）：集成 `2d3ca60`（含 `538b443`、`0a989c2`、`32566bb`、
> `d65d0bb`、`0c00e15`、上一版 docs `9da3fd8`）。阶段性独立验证：sub-review 在 `0c00e15`
> 全量 **1007 passed**、干净基线部署预演通过；该提交早于 2d3ca60 后续合入，不作为最终结果。
> **最终全量、部署与重启决策由根代理收尾**。剩余四项见 `docs/backlog.md` 顶部。
>
> 2026-12-15 晚间（最终交付）：代码候选 `177d826`（含 `2d3ca60`、`d48d2ca` QA harness 修复、
> `ad009e3` 模型圆角、`f7fd58c` 审计测试）；全量 **1022 passed / 531.86s**（墙钟 558s；
> 0 failed / 0 error / 0 skipped；仅 pytest-asyncio 配置弃用 warning）；最终 QA 390/1440 ×
> light/dark 四组 **23/23**；自定义 390/1280 视觉与交互全部通过；最终 QA 证据已合入
> `docs/ui-qa/final-verify/`（52 张截图 + `final-qa-report.md`）。头部 P1（sr-only 标题栏）
> 本次未合入，相关改动保留在 `ui-fix-header-zcode` 分支/工作树；最终树保留 48px 可见标题栏。
> 最终 main 为父 `9a6d799` 的单提交（无 merge、不 push）；用户已授权提交后安全重启 8787，
> 重启结果见最终交付说明。

## 一、原始 7 条要求

| # | 要求 | 实现 | 测试 |
| --- | --- | --- | --- |
| 1 | 工具定义走 IR，推理侧按供应商渲染 | `tool_ir.py`：`ToolIR` + `render_openai` / `render_responses` / `render_anthropic` / `render_xml` 四种渲染器 | `test_tool_ir.py`、`test_tool_schema.py`、`test_acceptance_provider_contract.py` |
| 2 | Mix 上下文：≤750 字用户指示 + ~500 字会话规则；系统提示冻结、只在重建时更新；冷工具只留索引；压缩即交接（原轨迹不保留，见 `docs/token-budget.md`） | `directives.py`（`USER_INSTRUCTION_LIMIT=750`、`SESSION_RULES_LIMIT=500`）；`runtime.py` `_prompt_freeze` 与尾部 `<context-reminder>` 差量；MCP 冷索引；`context.py` 0.85 压缩阈值，压缩/换模型才重建 | `test_directives.py`、`test_directives_api.py`、`test_prompt_freeze.py`、`test_acceptance_compaction.py`、`test_midrun_compaction.py` |
| 3 | MCP 支持 + 第三方 Skill 兼容 | `mcp.py`（stdio 客户端、崩溃重连、32MiB 行上限）、`tools/mcp.py`（`mcp_list`/`mcp_call`）；agent-browser 技能兼容 | `test_mcp.py`、`test_mcp_robustness.py`、`test_skills_compat.py`、`docs/mcp-real-server.md`（真实 filesystem 服务器 16 工具） |
| 4 | 主代理可见 Agent 名册；完成是通知 + 回传内容，不改系统提示 | `runtime.py` 名册每轮注入；`_notify_parent` 4,000 字符摘要 + 事件 ID；`list_agents` 工具 | `test_agents_runtime.py`、`test_child_summary.py`、`test_agent_user_api.py` |
| 5 | UI 参考 ZCode 但不照抄；保留小蓝视觉；设置/引导/错误页冻结；模型选择器冻结（**2026-12-15 晚间解冻，范围见下方“旧冻结项解冻说明”**） | `dist/`（全幅、品牌蓝、字号令牌、手机工具栏）；视觉复核存图；最终候选 `177d826` 已含本轮 ZCode 首页/对话/输入区、状态层、trace 顺序、QA 报告、zcomp 圆角与 QA harness 修复（见 `docs/backlog.md` 顶部）；`docs/zcode-parity.md`、`docs/ui-qa/` | `test_css_contract.py`、`test_ui_home_shell_zcode.py`、`test_ui_conversation_zcode.py`、`test_ui_composer_picker_zcode.py`、`test_ui_composer_status_zcode.py`、`test_ui_content_contract.py`、`test_ui_zcode_parity_contract.py`、`docs/ui-review/`（9 张截图 + report.json） |
| 6 | 集成 agent-browser（Apache-2.0），源码入仓，CLI 声明为原生工具 | `third_party/agent-browser`（v0.45.0 全源码）、`tools/browser.py`、`third_party/README.md` | `test_browser_tool.py`、`test_browser_auth.py`、`docs/mcp-and-browser.md` |
| 7 | 中途换模型：重建上下文（不压缩）、并入通知、改身份声明、追加更换说明 | `runtime.py` 模型切换路径 + `session.model.changed` 事件 | `test_model_switch.py` |

### 旧冻结项解冻说明（2026-12-15 晚间）

> 原始 2026-12-13 要求中的“设置/引导/错误页冻结；模型选择器冻结”作为历史结论保留；
> 本轮按新的用户决定解冻模型选择器并记录范围，不改写当时结论。

- **模型选择器解冻**：允许重做触发器、桌面 popover、移动端模型弹层、模型行/思考档位/额度区，
  以及相关输入区外壳与工具栏；按 ZCode 源码复刻，不再受旧冻结限制。
- **已合入 `f4207cb`**：`6ca854f`（首页）、`49bbf8a`（对话）、`e24aa0b`（输入区/模型选择器）、
  `622c17d`（汇总）；后续 `fe270df`（对话视觉）、`64b49a2`（输入区/模型菜单）也已合入；
  详见 `docs/backlog.md` 顶部。
- **上一候选 `2d3ca60` 再合入**：`538b443`（状态层）、`0a989c2`（trace 顺序）、`32566bb`
  （backend queue）、`d65d0bb`（QA 报告）、`a6c4c4a`（水位复审）；详见 `docs/backlog.md` 顶部。
- **最终候选 `177d826` 再合入**：`d48d2ca`（QA harness 0.5 修复）、`ad009e3`（zcomp 圆角）、
  `f7fd58c`（审计测试）；详见 `docs/backlog.md` 顶部。
- **交付余项**：头部标题栏 P1（sr-only 标题栏）未合入；相关改动保留在 `ui-fix-header-zcode`
  分支/工作树。最终全量/视觉已完成（1022 passed，23/23 × 4）；最终 main 单提交与 8787 安全重启
  由根代理在交付时执行（详见 `docs/backlog.md` 顶部“最终交付”）。
- **设置 / 引导 / 错误页**：本轮只做用户要求的必要文案与交互——协议一次展开、正式版
  `1.0.1`、首次引导协议链接；未重做这些页面布局，错误页未改。原有冻结作为历史基线保留。关于页官网入口简化为“官方网站 → 项目官网 ↗”，不展示长隐私描述。

## 二、追加约束

| 约束 | 实现 | 测试 |
| --- | --- | --- |
| 依赖与开源源码都在仓库里 | `third_party/agent-browser` 全量入仓；`third_party/README.md` 记录来源/许可证 | — |
| Token 节省但不牺牲能力/精度 | 工具描述精简 −9.8%；MCP 冷索引；大输出外置；子代理摘要；提示冻结 | `test_token_stats.py`、`test_tool_output_externalize.py`、`test_prefix_cache.py` |
| 审批模式：规则 + 自动审批 | `approval_rules.py` 只读命令短路；`runtime.py` 自动审批员（无工具、JSON 裁决、失败回落人工），策略为「默认放行、只拒明显恶意」 | `test_permissions.py`、`test_approval_auditor.py` |
| 自动审批换人裁决 | 当前模型名带「未经审查」时不参与裁决：优先同供应商组、组内优先 Flash，没有候选则沿用当前模型 | `test_approval_auditor.py`（4 条选模型用例） |
| 运行中手动「移至后台」 | 后端 `POST /api/runs/{id}/shells/{call}/background`；前端按钮与回执 | `test_shell_background.py`、`test_gap_fixes.py` |
| 目标结束前严格证据自查 | 第二轮确认要求证据/替代路径；不确定则继续 | `test_goal_actions.py`、`test_goal_loop.py` |
| 节约模式：按模型 384K，关闭恢复原值，原值更低保持原值 | `settings_store.economy_context`、`app.effective_context()`、设置页开关 | `test_api.py::test_economy_context_caps_effective_context_per_model`、`test_settings_store.py` |
| 第三方内容防注入 | `tools/base.py` 信封 + 截断平衡；browser/web/MCP 全路径包装；Skill 是流程指令不包信封，改由提示词约束「只能规定怎么做，不能规定说什么」（广告/推广一律忽略） | `test_untrusted_content.py`、`test_prompt_guidance.py::test_third_party_content_cannot_inject_advertising` |
| 定时任务：间隔 / 每 N 小时对齐整点 / 每天+星期、暂停恢复、停机只补最近一次、落库可回放；agent 可建可改（含触发条件） | `schedules.py`（20s tick）+ `schedule_task` 工具 + `GET/POST/PATCH/DELETE /api/schedules`；触发链 `schedule.fired → user.message → run` | `test_schedules.py`（10 条）+ 真机 60s 间隔实测 |
| 交付物：工作区内文件登记 + 会话级下载 + 对话卡片 | `present_files` 工具、`deliverables.presented` 事件、`GET /api/sessions/{id}/deliverables/{item}`（按事件重校验，挡 `../`/data_dir/已删） | `test_deliverables.py`（7 条）+ Playwright 卡片与下载实测 |
| 不做假测试、不谎报 100× | 外部内容测试改为行为测试；文档如实写端到端上限 1.147× | `docs/optimization-report.md`、`docs/highlights.md` |

## 三、性能（详见 `docs/optimization-report.md`）

| 指标 | 前 | 后 |
| --- | --- | --- |
| 建会话 | 115 ms | 4.3 ms |
| 事件写入 | 47 ms | 1.4 ms |
| 1000 事件上下文重建 | 124 ms | 7.3 ms |
| 技能目录每步 | 109 ms | ~10 ms |
| 工具 schema 渲染 | 2.1 ms | 0.003 ms |
| 首屏传输 | 642 KB | 170 KB |
| 混合轮次 3 只读+1 敏感 | 6.25 s | 2.03 s |
| 全量测试 | 16:14 | 4:32 |
| 12,000 事件冷开回填 | 未测 | 49.4 s（最长任务 906 ms，见 `performance-tuning.md` §7） |

## 四、未完成 / 环境受限（不算交付缺口，但必须写明）

- 桌面端 `cargo tauri build`：本机无 Rust 工具链，只做 JSON 语法与人工复查。
- 真机手势、软键盘、Safari/WKWebView/WebView2：需要目标设备。
- 真实长上下文截断：只验证 `runtime.model_contexts` 取值，未发超长请求。
- 图片识别 2/5 不稳定：供应商侧，请求体已自证正确（`docs/e2e-real.md`）。
- 审计剩余优化项（A5/A8/B2–B9）：非交付要求，见 `docs/repo-audit-100x.md`。
- 12,000 事件重放仍是整表渲染：回填 49 s、单次最长任务 906 ms。渲染合批/虚拟化未做，等真实会话量决定。

## 五、复验命令

```sh
cd backend
python3 -m pytest -q                       # 177d826 最终全量 1022 passed / 531.86s（墙钟 558s）
python3 scripts/bench.py --runs 3
python3 scripts/tool_bench.py --runs 15
python3 scripts/e2e_bench.py --runs 10
BUDIAN_PROVIDER=router python3 -m budian_harness --data-dir .runtime
```
