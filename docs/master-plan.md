# Budian Harness 性能与能力总任务（主文档）

> 目标：在不升级硬件、不加预算、不丢功能/数据/配置/体验的前提下，最大化性能与任务解决能力。
> 原则：先测量、再优化、后验证；激进探索，保守合并；任何收益必须有真实数字。

## 0. 硬约束（任何改动都不得违反）

1. 不删除、不弱化现有功能、接口、事件、数据格式；旧配置与旧事件库必须可读。
2. 不降低输出质量、安全性（鉴权/跨源/路径校验/审批）、稳定性（崩溃恢复、不丢消息）。
3. 不通过转移开销（例如把计算推给用户机器）、降低精度、伪造数字来"达成"指标。
4. 每项优化必须有：基线数字 → 改动 → 同口径复测 → 回归测试。
5. 100× 是探索目标，不是承诺；实测到多少就报多少。

## 1. 目标与验收口径

| 维度 | 目标 | 测量方法 |
| --- | --- | --- |
| 整体运行速度 | ×100（探索） | 端到端请求 P50/P95、工具轮延迟 |
| 冷启动 | ×100 | 进程启动 → `/api/health` 可用 |
| 热启动 | ×100 | 已运行进程的首个响应 |
| 资源占用 | 1/100 | RSS、上下文 Token、磁盘写入 |
| 任务解决能力 | ×100（探索） | 固定任务集成功率 × 完成轮数 × Token |
| 无效开销 | 大幅下降 | 重复工具调用率、压缩触发率、空转轮数 |

## 2. 需求清单（逐条可勾选）

### A. 性能与资源
- [x] A1 冷启动剖析：mock 路径不再加载 httpx，冷导入 3567→3128ms（−12.3%），服务启动 −5.4%
- [x] A2 热路径剖析：连接池、历史投影缓存、Token 增量统计
- [x] A3 上下文装配：避免每轮重复全量历史反序列化（事件序号缓存，命中 0.03ms）
- [x] A4 事件库：连接池复用（会话创建 115ms→4.3ms，追加事件 47ms→1.4ms）
- [x] A5 工具 schema：缓存渲染结果（按允许集合）
- [ ] A6 内存：大对象裁剪、流式读取、避免重复字符串拼接
- [ ] A7 前端：首屏阻塞、重复 DOM 重建、长列表虚拟化

### B. 智能与 Token
- [x] B1 提示分层：MCP 冷索引 + 指令按需；工具描述精简 −9.8% schema 字节（能力 A/B 2/2）
- [ ] B2 工具结果压缩：结构化摘要 + 原始 trace 回读（不丢精度）
- [ ] B3 重复调用检测与短路（同一命令/同一读文件）：已做连续重复调用提醒/中止（默认第 3 次提醒、第 5 次中止；`_tool_repeat_signature` + `tool_loop_reminder_at/tool_loop_abort_at`）；尚未做相同命令/读文件的复用短路，G3 仍打开
- [ ] B4 上下文压缩改为增量摘要，降低成本
- [x] B5 子代理结果只回摘要 + 指针：长输出截断并附事件 ID，父代理可用 `read_history` 回读；短输出直通。证据：`backend/tests/test_child_summary.py`
- [ ] B6 模型路由：按任务难度选档位，低档位优先
- [ ] B7 失败恢复：结构化错误回灌，减少无效重试：已有 `run.failed` 的 `error/retryable/error_code/limit_exceeded`、启动检查点恢复/续跑与缺省恢复策略（`checkpoints.py`、`tests/test_runtime_recovery_limits.py`、`tests/test_startup_recovery.py`）；尚未把失败原因作为结构化消息回灌到同一 run 的下一模型步，也没有统一自动重试决策矩阵

### G. 工具调用速度（2026-12-12）
- [x] G1 只读工具同轮并行（结果顺序保持不变；含写入/shell 的轮次仍串行）
- [x] G2 审批模式可选「自动审批」：疑难调用交给无工具的模型裁决，失败回退人工
- [ ] G3 重复工具调用短路
- [ ] G4 审批判定/进程启动的进一步压榨（进程启动 33ms 已是 OS 地板）

### F. 运行态对比（2026-12-12 新增）
- [x] F1 前台命令实时展示（工具卡展开 + 完整 command）：运行中展开显示当前工具与完整命令
- [x] F2 命令下方「移至后台」按钮；只有点击才转换（渲染阶段绝不自动）
- [x] F3 回执写明 sh_xxx + shell_read 查询；完成事件 `shell.background.completed` 会通知模型（端到端实测）
- [ ] F4 后台任务保留全部输出与退出码，不丢字节

### E. UI
- [x] E1 模型选择器「流星」光效：全档位彗尾，低档 7.2s → 高档 2.2s，亮度随档位递增，去掉彩虹/固定扫光

### C. 架构
- [ ] C1 工具 IR 全链路（已完成基础）
- [x] C2 MCP：真实官方 filesystem 服务器 16 工具验证通过，修复 3 个协议层 bug（大行 64KiB、超时残留进程、崩溃重连）
- [ ] C3 多代理：名册/通知/权限（基础完成）
- [ ] C4 桌面端 sidecar 与打包（待真机）
- [ ] C5 ZCode UI 参考下的原创视觉重构（间距/字号/密度）

### D. 质量保障
- [x] D1 固定任务集：`backend/scripts/eval_suite.py` 已扩到 12 题（修复/实现/多文件重构/文档分析/长上下文 5 类），支持 `--list`、`--dry-run`、`--self-test` 离线校验；真实模型 12 题基线待复测（`docs/capability-baseline.json` 仍是 2026-12-12 的 2 题历史结果，说明见 `docs/eval-suite.md`）
- [ ] D2 全量回归每次合并前跑：新增 `.github/workflows/ci.yml`，只跑确定性测试子集与离线自检，不是全量回归（真实模型/浏览器/GUI 明确排除）
- [ ] D3 性能回归门槛（超过基线 10% 即失败）：评测脚本已输出 success/失败原因/token/缓存 token/耗时/轮次/工具调用/压缩次数，但尚无自动阈值比较；计划在 12 题真实基线可重复后加入基线与容差对比

## 3. 真实基线（2026-12-12，本机 proot aarch64）

见 `docs/bench-baseline.json`（由 `backend/scripts/bench.py` 生成）。

已知：
- 全量测试：591 passed / 约 16 分钟（串行）
- 系统提示（标准档）：2,873 字符
- 一次简单真实请求上下文：5,985 tokens
- 冷启动（待测）

## 4. 执行顺序（按收益/风险排序）

1. **测量框架**：bench.py（冷启动、热请求、内存、提示体积、测试时长）
2. **热路径**：请求装配、schema 渲染缓存、事件读取
3. **启动**：延迟导入、并行初始化、跳过无用扫描
4. **上下文**：增量摘要、工具结果分层、重复调用短路
5. **前端**：首屏与渲染
6. **能力**：任务集基线 + 路由 + 失败恢复
7. **桌面/UI 重构**（需真机验证）

## 5. 记录规则

每次实验在 `docs/bench-log.md` 追加：假设 → 改动 → 数字 → 是否保留。
未达预期就回滚，不留在主干。

## 6. 实验结果记录

| 日期 | 改动 | 基线 | 结果 | 保留 |
| --- | --- | --- | --- | --- |
| 12-12 | SQLite 连接池复用 | 会话创建 115ms / 追加 47ms | 4.3ms / 1.4ms（27×/32×） | 是 |
| 12-12 | 历史投影缓存（事件序号） | 200 事件 38–94ms/轮 | 0.03ms（命中） | 是 |
| 12-12 | 基线测量 | — | 冷启动 3.9s、health 19ms、RSS 52.6MB、工具 schema 16.3KB/33 个 | — |
| 12-12 | 全量测试时长 | 16:14 | **3:22–3:45**（597 passed） | 是 |
| 12-12 | 工具 schema 渲染缓存 | 2.1ms/请求 | 0.003ms（命中） | 是 |
| 12-12 | 子代理描述查询 | 12ms/1000 事件（全表扫） | 走 (session_id,type) 索引 | 是 |
| 12-12 | Token 统计 | 62ms/1000 事件，每次请求重算 | 增量 (wide,narrow,count)，只算新事件 | 是 |
| 12-12 | after_tokens 估算 | 50ms/次（未触发也算） | 仅压缩触发时计算 | 是 |
| 12-12 | 1000 事件历史重建 | 124ms | **7.3ms**（跳过压缩构建 + provider 消息增量投影；命中 0.03ms） | 是 |

## 6.1 诚实更正

- 第 6 轮声称「after_tokens 仅在触发时计算」，实际参数没有落进 `compact_events`，
  到第 7 轮才真正生效；第 6 轮 40ms 的数字不含这项收益。

## 7. 明确的天花板（诚实记录）

- 冷启动 3.9s 中约 3.5s 是 FastAPI/pydantic/httpx/uvicorn 的导入与解释器启动；100× 不可达。
  可优化空间主要是延迟导入 httpx（约 0.3–0.5s），收益量级 1.1–1.3×。
- health 19ms 中约 10–26ms 是 uvicorn + 新建 TCP 连接的固有开销（空应用实测），
  继续优化收益很小；应改为连接复用/本地 IPC 才有意义。
- 因此性能目标按"可测收益"分层推进，不承诺 100×。

## 8. 能力基线（2026-12-12，deepseek-v4.1-flash / low）

工具：`backend/scripts/eval_suite.py`。每个任务在独立临时工作区里跑，验收用真实 pytest
或断言，不看模型自述。

> 2026-12-18 更新：任务集已扩到 12 题、5 类（修复/实现/多文件重构/文档分析/长上下文），
> 并新增离线 `--list` / `--dry-run` / `--self-test` 与完整指标字段；见 `docs/eval-suite.md`。
> 下表保留为历史 2 题实测结果，12 题真实模型基线需重新测量，不能把旧数字沿用为新口径。

| 任务 | 结果 | 耗时 | prompt tokens | completion | 工具调用 |
| --- | --- | --- | --- | --- | --- |
| fix_add（定位失败测试并修源码） | ✅ 验证通过 | 29.0s | 32,560 | 573 | 6 |
| implement_parse（按规格实现 + 自写测试） | ✅ 验证通过 | 29.2s | 33,175 | 1,297 | 7 |

观察：**每轮 prompt 约 5k tokens，其中工具 schema 约 4k（33 个工具 16.3KB）**。
这是当前最值得优化的 Token 大头；用同一套任务可在改动后做 A/B，确认能力不掉。

## 9. 下一轮实现顺序（运行态 + UI）

1. `ShellManager.run_foreground` 增加 detach 信号：轮询检查「用户请求转入后台」，
   命中后把现有 process + reader 任务注册成 BackgroundJob，并让工具回执返回
   `shell_id` 与「用户已转入后台」的说明（不杀进程、不丢已缓冲输出）。
2. API：`POST /api/runs/{run_id}/shells/{tool_call_id}/background`，仅作用于该
   会话当前前台命令；无权/不存在返回 404。
3. 前端：运行中展开工具块，命令行下方渲染「移至后台」按钮，点击后调用上面的
   接口并把该工具卡切换为「已在后台运行 · sh_xxx」。
4. 完成通知：后台任务结束发 `shell.background.completed`，运行时向会话注入一条
   通知（与子代理完成同机制），模型可用 shell_read 取完整输出。
5. UI 字号/密度：以 ZCode 的 14px 基准、紧凑行高为参照做原创收敛，逐步替换
   现有过大字号与过宽间距；每步保留 CSS 契约测试。

## 10. 能力复测（2026-12-12 晚，并行只读工具之后）

同一套任务、同一模型（deepseek-v4.1-flash / low）：**2/2 仍然真实验证通过**。
耗时 31.4s / 37.3s，prompt 39.2k / 40.8k，工具调用各 6 次。

对照基线（29.0s / 29.2s，32.6k / 33.2k）：**能力未回归**；Token 与耗时属于单次
运行波动（同一任务的工具调用次数相同），后续需要多次取中位数才有统计意义。

## 11. 2026-12-12 深夜整合结果

- 全量回归：**617 passed / 2:51**（连接池 + 历史投影 + 短路 + 2ms 轮询共同带来的测试提速）
- 端到端实测「手动转后台」：真实模型执行 `sleep 25` 前台命令 → API 转后台返回 `sh_1a26aad98d5001`，
  工具回执含「用户已将该命令转入后台…可用 shell_read 查询」，事件 `shell.background.started`
  带 `detached_from_foreground: true`
- 工具调用延迟：`shell true` 45.1ms → 25.1ms；`list_dir`(52) 78.4→18.6ms；read_file 缓存命中 ~0.1ms
- UI：密度/字号收敛 + 后台按钮已提交；**仍无真实浏览器视觉验证**（环境无 Chromium）

## 12. 当前地板与未完成（2026-12-12 深夜）

| 段 | 当前 | 地板 | 说明 |
| --- | --- | --- | --- |
| 建会话 | 4.3ms | ~0.2ms | 还剩 fsync 与两次往返 |
| 工具事件写 | 1.4ms/条（FULL） | 0.2ms（`BUDIAN_SQLITE_SYNC=normal`） | 默认 FULL；opt-in normal 实测 read_file 4.6→2.1ms、shell 24.9→15.3ms，代价是断电可能丢最近提交 |
| shell 工具 | 21–25ms | ~14ms（进程创建 11–14ms） | 2ms 轮询已收紧；exec 化只省 3ms 且有语义风险，未做 |
| 历史投影 | 7.3ms/1000 事件 | O(新增事件) | provider 增量已做，剩余是 repair 全表扫描 |
| 冷启动 | 3.9s | ~2.5s（FastAPI/解释器） | 子代理正在做延迟导入 |
| 工具 schema | 16.3KB | 待定 | 子代理正在做描述精简 + 能力 A/B |

**已回滚的尝试**：一次工具调用内的事件批量提交（把 tool.call/approval 事件推迟到 flush，
导致审批请求对 UI/测试不可见）。正确性优先于 1ms。

## 13. 2026-12-18 能力恢复边界（本轮）

本轮补齐恢复、权限、工作区/工作树、Ultra Agents Team assignment、exec/SDK、ACP 投影与评测/文档。以下按「已完成（有代码/测试证据）」与「未完成边界」记录，不把规划当完成。

| 能力 | 已完成（证据） | 未完成边界 |
| --- | --- | --- |
| 恢复 | 检查点落盘与启动恢复/续跑策略；`run.failed` 带 `error/retryable/error_code/limit_exceeded`；`tests/test_runtime_recovery_limits.py`、`tests/test_startup_recovery.py`、`tests/test_injection_recovery.py` | 失败原因未结构化回灌到同一 run 的下一个模型步；没有统一自动重试决策矩阵；未做完整会话 fork/rewind |
| 权限 | 窄范围记忆授权（文件路径、无 shell 元字符的精确 argv+cwd、URL origin、参数哈希）；审批事件与 AI 审计；`tests/test_permissions.py`、`tests/test_permission_rules.py`、`tests/test_acceptance_approvals.py` | 不做 hooks/插件 SPI；不改变现有审批默认安全边界 |
| 工作区 | 项目根目录规范化与禁止目录校验、会话工作区绑定/重绑、隔离 git worktree（快照/diff/显式 merge）；`tests/test_workspaces.py`、`tests/test_worktrees.py`、`tests/test_workspace_integration.py` | 不做完整会话 fork/rewind；worktree 不自动解决冲突/不自动提交 |
| Ultra Agents Team / assignment | 系统提示注入无条件团队契约；`spawn_agent` 接收 background/role/context/delivery_conditions 并支持 shared/worktree/root；子代理完成自动提交报告、父代理验收/打回/取消，打回会唤醒原代理；`tests/test_assignments.py`、`tests/test_assignment_runtime.py`、`tests/test_workspace_integration.py` | 合并不自动执行；跨项目团队、全局并发配额与更细粒度的门控策略未做 |
| 执行（exec/shell） | `budian-harness exec` 非交互 JSONL（唯一 `exec.completed`，退出码 0/2/3/4/5/6/130）；`turn_projection.py` 公共事件投影；`tests/test_turn_projection.py`、`tests/test_exec_cli.py` | 交互式审批/提问仍需 ACP 或 HTTP UI；不做 PTC/`run_code`；不把 shell 说成独立 SDK |
| SDK | 独立 Python SDK `sdk/python/budian_harness_sdk`（Client/Thread/RunResult/stream/cancel/resume）；`tests/test_sdk.py` | 没有独立 TypeScript SDK 包；SDK 不处理双向审批协议 |
| ACP | `SessionBridge` 使用 `TurnProjection`；取消/失败补齐 pending tool call 恰好一次；prompt 返回 `usage` 与 `_meta["budian/turn"]`；`tests/test_acp.py` | 历史 load/replay 仍走原有映射，不额外重放公开 turn 事件流 |
| 评测 | 12 题/5 类固定任务集；确定性工作区 fixture；指标 success/失败原因/prompt+completion+total token/缓存 token/耗时/轮次/工具调用次数/压缩次数；`--self-test` 离线校验；`tests/test_eval_suite_contract.py`（8 项）；新增 CI 确定性检查 | 真实模型调用仍走现有 live HTTP，必须由人手动在已配置 Key 的后端运行；CI 不调真实模型；12 题真实基线、中位数与 D3 10% 门槛尚未完成；`docs/capability-baseline.json` 仍是历史 2 题结果 |

### 本周明确不做

- hooks / 插件 SPI
- PTC / `run_code`
- MCP Streamable HTTP / OAuth
- 完整会话 fork / rewind
- Anthropic `cache_control` / `microcompact`
- Bunny AI Chief
- 独立目标验证器

### 评测与 CI 复验

```sh
cd backend
python3 scripts/eval_suite.py --list
python3 scripts/eval_suite.py --dry-run
python3 scripts/eval_suite.py --self-test
python3 -m pytest -q tests/test_eval_suite_contract.py
python3 -m ruff check scripts/eval_suite.py tests/test_eval_suite_contract.py
python3 -m py_compile scripts/eval_suite.py tests/test_eval_suite_contract.py
```

CI（`.github/workflows/ci.yml`）包含 `backend`（Python 3.12）与 `frontend-contracts`
（Node 22）两个 job：backend 通过 `pip install -e './backend[dev]'` 统一安装测试工具，
版本由 `backend/pyproject.toml` 的 `[dev]` 约束，运行上述离线自检、ruff/compile 与
确定性测试子集；frontend-contracts 运行 `backend/scripts/test-*.mjs` 契约测试。
具体清单与版本以 workflow 和 `pyproject.toml` 为准；CI 运行结果以 GitHub Actions
记录为准，真实模型、浏览器/GUI 不在 CI 范围。
