# 17 · 交付状态与完成度（2026-12-05 16:50 · Round 2 推进后）

> 口径：只报**已落盘、可复验**的成果；「已计划」不算完成。工作区事实：`/root/workspace`，仓库分支 `deliver/integration`。

## 0. 总体（7 条工作流）

| 工作流 | 完成度 | 状态 | 关键证据 |
|---|---:|---|---|
| 资料整理（16 页转录 + 13 份文档） | 100% | 完成 | 16 页转录、01–09/14–17 |
| 源码审计（旧原型） | 100% | 完成 | 2 P0 / 13 P1 / 22 P2 |
| 纯文本交接包 | 100% | 完成 | `handover/`，sha256 校验通过 |
| **运行时集成（Python + UI 桥接）** | **100%（可运行）** | 完成 | **319** 测试通过；mock 服务 + 真实浏览器核心链路 |
| 系统提示 / Ultra 行为调优 | **完成** | 完成 | `prompt_guidance.py`；Ultra 调优原文注入；7 项测试 |
| 主动子代理（Ultra-Agents-Team） | **完成（mock 端到端）** | 完成 | spawn→审批→子代理→回报；HTTP 实测 2 spawn / 1 审批 / 2 完成 |
| PRD 逐条验收 | **主体完成，4 项真实缺口** | 进行中 | `docs/acceptance-matrix.md` + 补验 §11 |

## 1. 本轮修复的关键缺口（都已验证）

| 缺口 | 修复 | 验证 |
|---|---|---|
| 压缩阈值 80% | 代码默认 `0.85`（config/context） | 测试 + `/api/health.compact_threshold=0.85` |
| 压缩 summary 从不回灌模型（GAP-1，高） | summary 作为 system 背景注入下一次请求；压缩元事件不参与估算且去重 | `test_runtime_feeds_compaction_summary_back_to_the_model` 转正通过 |
| 审批门不看 `sensitive`（GAP-3） | 只读工具不弹审批；`spawn_agent` 标为敏感 | `test_gap_fixes.py` 4 项 + 审批矩阵 |
| `allow+remember` 等价于 `allow_always`（GAP-2） | 只有 `allow_always` 记忆 | `test_allow_with_remember_flag_is_not_persisted` |
| `trace:trc_…` 无法回读（GAP-4） | `read_history` 兼容前缀 | `test_read_history_accepts_trace_prefix` |
| `x-opencode-session` 发给非 Go 端点（GAP-6） | 仅 OpenCode Go 发送 | `test_opencode_session_header_only_for_go` |
| 队列等到整轮结束才发 | 工具执行后即投递（中途插话） | `test_queue_midrun.py` |
| Ultra 模式只有一句口号 | 用户调优原文逐字注入 + 主动委派策略 + 档位语义 | `test_prompt_guidance.py` 7 项（含运行时捕获请求） |
| Ultra 档无独立动效 | `is-ultra` 独立 1.6s 动效（max 为 4s） | 浏览器实测：顶部 Ultra、`is-ultra`、aria=Ultra |
| 工作区不能建文件夹 | `POST /api/workspaces` + UI「新建文件夹」 | 5 项 API 测试 + 浏览器实测创建成功 |
| 差异不每秒刷新 | 运行中 1s ticker 刷新统计/右栏 | 代码 + E2E 回归 |
| 历史回读截断（GAP-5） | 落库上限 2M + read_history offset/limit 分页 | 30 万字符完整回读测试通过 |
| CoT 只有约 3 行、不可滚 | 严格 5 行 + overflow-y:auto | 浏览器实测 96px/19.2px=5 行、可滚 |
| 引导文案弯引号 | `Hi! I'm Budian.` | 代码 + E2E 无报错 |
| 模型列表缺上下文窗口 | 设置页显示 `1M/1.05M 上下文` | 代码 + 设置页实测 |
| 模型提问 UI（3 选项 + 提交后注入下一轮） | 补充 E2E 走通 | `e2e-extra.mjs` 8/8：问题 sheet、A/B/C、选 B 注入 |
| Goal 状态条与文案 | 补充 E2E 走通 | `/goal` → 「目标进行中」+ 文本保存 |
| 权限文案/启动落点/档位大小写/移动端抽屉 | 已改 | E2E Step a/b/e/g 全过 |

## 2. 自动化证据（当前 HEAD `602b3f4` + 本地未提交文档）

- 后端：**320 passed, 2 warnings**（无 xfail，17:06）；后端 PRD 复审见 `audit/31-后端PRD差距.md`（37 项硬指标均有测试/接口证据；真实缺口 4 项）。
- UI E2E：`backend/scripts/e2e-ui.mjs` → **78/78 + 4/4**；补充旅程 `backend/scripts/e2e-extra.mjs` → **8/8**；交互旅程 `backend/scripts/e2e-interactions.mjs` → **18/18**（17:20）。
- 浏览器人工核验：首页标题「今天要构建些什么呢？」、模型选择器 4 档（Low/High/Max/Ultra）、Ultra 独立动效、发送→mock 回复→落库、设置页「共消耗 Tokens」、子代理审批与右侧面板。

## 3. 仍未解决的真实限制（不掩盖）

1. **无真实供应商 Key**：DeepSeek / OpenCode Go 的真实请求、图片、工具调用、额度接口未联调；现有证据为 mock/录制级。
2. **6:00–8:00 彩蛋后半句**未提供（PRD 标注待补 @codex），当前显示占位「你说的对，但是」。
3. **逐秒 diff 无后端流式增量**：前端已按秒刷新，但后端只在工具完成时发 `file.changed`。
4. 真实模型的「主动派子代理」触发率未统计（提示已给触发场景，需真实流量评估）。

## 4. 仓库与分支

| 项 | 状态 |
|---|---|
| `deliver/integration` | 已包含：后端运行时 + 前端桥接 + 本轮全部修复；未推送 |
| `docs/prd-handover` | 文档分支（交接包/勘误/工具目录/实施计划）；未推送 |
| `main` | 保持 `bee0c7f` 干净，未动 |
| 原始资料 | `prd/budian-prd-2026-12-05/` 只读，72 文件 sha256 通过 |

## 5. 下一步（按优先级）

1. 真实供应商联调（需用户提供 Key 或允许读取本机配置）：验证请求层、模型目录、额度、工具调用。
2. 补 6:00–8:00 彩蛋整句（内容由用户/codex 给）。
3. 解除历史回读截断（分段存储 + read_history 分页）。
4. 真实模型行为评估：主动派子代理触发率、Ultra 调优效果。
5. 推送两个分支到 GitHub（等授权），并让 codex 在集成分支上继续。
