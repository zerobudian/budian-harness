# 第三轮效率与质量优化报告（2026-12-21）

分支：`feat/efficiency-quality-round2-1221`（承接 PR #4，不合并 main）。
本轮严格遵守 **不改 UI**：`dist/api-bridge.js` 与既有 UI 测试已恢复为 main 版本，
最终分支相对 main 无 `dist/`、HTML、CSS 或桥接脚本差异；只改后端实现、后端测试与文档。

## 1. 本轮改动

1. **子代理输出信任分层（B8，`1d7ea09`）**
   - 父代理收到的子代理回传始终带固定「由子代理模型生成、当数据核对」声明。
   - 若子代理本轮消费过带 `UNTRUSTED_PREFIX` 信封的工具输出，完整正文再用
     `wrap_untrusted` 首尾成对信封包裹；截断/长输出保留配对与 `read_history` 指针。
   - `agent.completed` / `agent.failed` 事件仍保存裸输出，不把提示信封写进事件原文；
     下一次运行/通知后清除标记，避免把上一轮信任级别带到下一轮。
2. **压缩摘要 token 瘦身（`ad70f36`）**
   - 助手的「永久结论」继续保留原文、`tool_calls` 的 `id:name` 引用、`thinking_ms`
     与事件 trace；不再把整份 `provider_state` / `reasoning` / `usage` 重复倾倒进摘要，
     原文仍可经 trace 用 `read_history` 回读。
   - 回归覆盖结论/引用/思考时长保留、大 metadata 不出现、事件原文仍可取回。
3. **事件 + checkpoint 原子合并（`e1db678`、`9e86d00`）**
   - 新增 `EventStore.append_event_with_checkpoint`，抽出与 `save_checkpoint`
     完全同逻辑的 `_write_checkpoint`（单连接内部函数，无提交/关闭）。
   - 串行正常路径把 `run.started + preparing`、`assistant.message + tool` checkpoint、
     最后一条 `tool.result + after_tool` checkpoint、`run.completed + completed`
     checkpoint 各自合并为一个事务；失败整体回滚，不削弱 SQLite FULL 持久性。
   - 并行只读/敏感混合路径、异常取消路径保持原有事件立即落盘与顺序；最后一个工具结果
     只在尾部计算成功后延迟写入，避免丢掉事件或改变模型可见内容。
4. **启动/读取微优化（`484d464`）**
   - `read_app_version` 按 `(path, mtime_ns, size, inode)` 缓存解析结果，文件修改/替换
     自动失效；缺失文件仍返回 `None`。
5. **diff 安全快速路径（`69286b0`）**
   - `build_diff` 在两序列等长、各自行唯一、共享行位置不变（纯原位替换）时直接构造
     与 `SequenceMatcher` 完全一致的 equal/replace opcodes；其它形状（增删、重复行、
     移动）回退原 `SequenceMatcher(autojunk=False)` 路径，输出逐字节一致。
   - 6000 行原位改 150 行场景：本轮开始时约 360–446ms，优化后单次约 8.7–14.5ms；
     不等长/重复行/移动场景仍走原算法。

## 2. 实测数据

同机 KPI (`backend/scripts/kpi_bench.py --runs 3 --out /tmp/kpi-round3.json`；默认只向
stdout 打印 JSON，不会覆盖 `docs/kpi-baseline.json`) 与已存基线
`docs/kpi-baseline.json` 对比，使用 `--tolerance 0.15` 时 **9/9 通过**（未修改基线；
设备负载导致 runtime/WS 有波动，单次 10% 容差曾出现噪声性回退，不能把 15% 结果
解读为每个指标都显著变快）：

| 指标 | 基线 | 本轮采样 | 说明 |
| --- | ---: | ---: | --- |
| 10 步 Runtime (skills=0) | 369.49ms | 348.56ms | 脚本化本地开销 |
| 10 步 Runtime (skills=20) | 288.15ms | 300.62ms | 设备波动范围内，未宣称更快 |
| 5.16MB `read_file` 分页 | 10.61ms | 10.84ms | 基本持平 |
| 6000 行改 150 行 `build_diff` | 382.9ms | 8.65ms | 快速路径命中；输出 37,626 字符 |
| 20 技能枚举 `skill_names` | 2.51ms | 0.92ms | 轻量扫描 |
| 20 技能 `list_skills` | 12.79ms | 9.65ms | 波动 |
| 系统提示构建 | 14.33ms | 8.02ms | 18,972 字符 |
| WS 回放 `batch=1` | 227.12ms / 11 帧 | 248.4ms / 11 帧 | TestClient，非浏览器网络栈 |
| WS 回放旧逐条协议 | 6511.71ms / 2102 帧 | 6682.95ms / 2102 帧 | 仅后端协议，UI 未改 |
| 工具数 / schema 字节 | 43 / 23713 | 43 / 23713 | 未启用高风险 schema 渐进披露 |

定向回归（均已通过）：
- B8 子代理/委派/运行态：17 passed。
- 压缩/上下文/永久区：63 passed。
- 原子事件 + checkpoint 与 runtime/recovery：41 + 61 + 81 等定向批次通过。
- diff 快速路径等价性/文件工具：89 passed。
- 更新/版本缓存/系统提示：45 passed。
- UI 回退后的 WS 旧协议与桥接：23 passed。
- 阶段全量（收尾前）：`python3 -m pytest tests -q -p no:cacheprovider` →
  **1902 passed in 888.45s (0:14:48)，EXIT 0**（第二轮基线 1887 passed /
  832.32s；新增回归测试均纳入全量，无 failed/error）。

## 3. 正确性、安全与局限

- 事件与 checkpoint 同事务不会改变最终写入行内容；异常测试证明 checkpoint 写入失败时
  事件也不会残留。保留原有的 SQLite FULL 同步，不以弱持久性换速度。
- 信任分层只在父代理注入消息上加信封；事件库原文不变，避免污染历史/回放；信封标记跨轮
  清除，长输出截断仍保持首尾配对。
- 压缩摘要现在只保留事件 trace 指针、状态与必要元数据，不保留用户/助手/工具原文或
  片段；原文始终留在事件库并用 `read_history` 回读（本节早期“保留原文”的说法已被
  第 5、6 节取代）。
- diff 快速路径严格限定在可证明 opcode 与 `SequenceMatcher` 相同的等长唯一行原位替换；
  其它输入全部回退，随机/穷举测试与参考 `difflib.unified_diff` 逐字节一致。
- 没有修改任何 UI 文件，也没有改 `/opt/dsh`。Web UI 仍走旧逐条 WS 协议；`batch=1` 仅作
  服务端可选协议保留，真实浏览器未重跑。
- 端到端 100× 仍不可达：既有审计显示约 87% 时间在模型生成与网络；本轮只验证本地
  Harness 开销与安全回归。真实模型 Key/网络、真机浏览器与本轮未实施的 B7 结构化失败
  恢复、B9 模型路由、工具 schema 渐进披露均未验证。

## 4. 复验命令

```sh
cd backend
python3 -m pytest tests -q -p no:cacheprovider
python3 scripts/kpi_bench.py --runs 3 --out /tmp/kpi-round3.json
python3 scripts/kpi_gate.py ../docs/kpi-baseline.json /tmp/kpi-round3.json --tolerance 0.15
```

## 5. 收尾复验与追加修复（2026-12-21）

阶段全量之后又补了上下文安全、工具参数严格校验与摘要模板保护，最终复验：

- 工具描述与 schema：43 工具描述 **2,792 字符 / 6,174 B**，schema **22,747 B /
  5,272 估算 token**（相对本轮起点描述 −203 字符 / −547 B，schema −549 B）；
  保留 `update_experience` 偏好保护与 `spawn_agent` 主动委派原句。
- 追加修复：
  - 摘要模板空章节保护：`(none)` / `- (none)` / `* (none)` 与候选清空
    `Constraints and pitfalls` 的拒绝逻辑；增量压缩以旧 `replay_after_seq` 为边界；
    摘要重写失败走旧摘要合并 fallback。
  - 确定性摘要只保留用户/助手消息 trace 指针，不把原文写入持久摘要；原文经
    `read_history` 回读；`session.created` 等被覆盖/遥测事件不进入摘要。
  - 工具参数严格校验：`edit_file` 显式拒绝空 `old_string`、非法参数类型，纯 CRLF
    文件保持换行并恢复；`grep`/`web_search`/`update_directives` 布尔参数严格校验。
  - 文件路径与安全边界：非规范 `//` 路径折叠、`/etc/shadow` 等敏感路径显式审批、
    凭据路径处理；读取失败关闭 fd；`update_directives` 写 `AGENTS.md` 失败不落事件。
  - 读写工具快速路径：复用已解析权限路径与预读 stat；无 `@` 文本跳过 mention 解析；
    并行调度修正只读与敏感调用边界；子代理保留 full 权限。
- 最终全量（含本轮新增回归测试）：
  `python3 -m pytest tests -q -p no:cacheprovider` →
  **1925 passed in 829.33s (0:13:49)，EXIT 0**。
  第一次最终全量曾出现 4 failed / 1921 passed：两处描述原句被误删、两处旧摘要
  原文断言与新 trace-only 契约不符；均已按契约修复并定向通过后重跑全量。
- 仍未做：真实模型 KPI 重测、schema 渐进披露、模型路由、结构化失败恢复的端到端
  验证；不宣称 100× 或零 bug。无 UI 文件改动，未合并 main。

## 6. 冻结/追加契约与摘要完整性硬化（2026-12-21 晚）

根据独立审计与 `diff-safety-review` 修正以下真实问题，继续遵守「system prompt
冻结、更新只在末尾追加、仅压缩/换模型时重建并入」：

- **reminder 恢复严格 append-only**：历史旧 reminder 保留，不再从中间删除导致前缀
  截断；最后一条为权威。仅当冻结段与当前内容完全相等时省略其尾部重复渲染。
- **撤回/清空显式声明**：`update_directives` 清空字段、`update_experience` 删除条目
  或清空时，尾部明确输出 `cleared — supersedes earlier` / `Removed (no longer
  applies)`，声明覆盖已并入冻结 system snapshot 的旧值；system prompt 仍不重建。
- **persistent deadline 跨 run 稳定**：锚点改为当前连续 persistent 区段的首个
  `run.started` 时间，并按 12h 对齐刷新；无状态变化的连续 run 生成同一 deadline，
  保持严格前缀（`test_prefix_cache.py` 覆盖）。
- **增量压缩保留 pinned 状态**：`compact_events(..., rebuild_after_seq=...)` 仍保留
  最新 `goal.updated` / `plan.updated`，不再因它们早于新边界而从确定性摘要消失。
- **摘要标题注入与回退合并**：
  - goal/plan/file/step 动态文本压成单行，嵌入的 `\n## Extra` 不能伪造模板标题或
    使 fallback 整段丢弃新轨迹；
  - fallback 合并按行去重，`Current task` 用新确定性状态覆盖旧快照，避免新旧目标
    并存累积；
  - 截断预算优先为 `Current task` 与 `Constraints and pitfalls` 各预留最多 1/4，
    防止冗长 Decisions/Files 挤掉偏好/约束。
- **约束丢失守卫增强**：除整节清空外，检测单条约束缺失（子串/词元覆盖）；撤回线索
  只检查本次压缩 delta 中真实 `user.message` 文本（`_delta_user_text`），工具输出中
  的 “cancel.py”“取消按钮” 不能授权删约束。
- **确定性摘要去工具片段**：持久摘要只保留工具 trace/名称/错误状态与
  `output archived; read_history`；工具输出片段只进瞬时重写 digest，不落摘要，
  与文档契约一致。
- **edit_file 通用换行**：LF / CRLF / CR-only / 混合换行统一归一匹配，按原片段
  字节切片替换并就近恢复局部换行；未匹配行字节不变。
- **混合并发顺序**：`[write_a, read_mid, write_b]` 中 `read_mid` 在 `write_a`
  完成后启动，并在 `write_b` 开始前完成；结果/事件仍在末尾按模型顺序冲刷。
- **验证**：仓库定向回归 **78 passed in 14.14s**；新增/更新摘要、上下文、指令/
  经验、前缀缓存、并行工具、文件工具与安全质量测试；`compileall` 通过；最终全量
  `python3 -m pytest tests -q -p no:cacheprovider` →
  **1935 passed in 734.63s (0:12:14)，EXIT 0**（基线 1925 passed，新增 10 个回归
  用例）。

仍未做/待确认：嵌套 `spawn_agent` 的子代理并发上限应按每父会话还是根会话/全局
（需产品决定）；per-run token/cache/verification 遥测与行为评测增强、真实模型 KPI
重测尚未实施；无 UI 文件改动，未合并 main。

## 7. 第四轮：repo_map、评测指标与嵌套团队并发（2026-12-22）

- **只读 AST 符号地图 `repo_map`**：新增工具（共 44 个），返回 `.py/.pyi` 的路径、
  导入、顶层类/方法与函数签名，不返回函数体；`max_tokens`（100–4000，默认 800）
  按 `context.estimate_tokens` 严格剪裁，支持路径/文件、确定性排序。跳过
  `.git`/`node_modules`/`.venv` 等目录、符号链接、非普通文件、数据目录、伪文件系统；
  接入 `ToolRegistry`、`READ_ONLY_TOOLS`、权限路径集、`remember` 路径 scope 与 ACP
  搜索分类。实测 `budian_harness` 78 文件（1,628,356 字符 / 419,309 估算 token）
  对应默认地图 771 token、上限 4000 时 3,984 token；44 工具 schema 固定成本
  23,229 B / 5,383 估算 token（较 43 工具 +482 B / +111 token，已在
  `docs/token-budget.md` 记录，未宣称必然净省）。
- **评测指标修正**：`summarize_events` 采用有效终态 usage（非 mock、非负整数
  `total_tokens` 或 `prompt_tokens`+`completion_tokens`；显式 0 有效），缺失时步级
  usage 按 `(run_id, step)` 去重、显式 total 覆盖回退；旧事件缺少 `run_id` 且仅一个
  具名 run 时归属该 run；缓存命中率用汇总 `cached_tokens / prompt_tokens` 计算；
  新增 `per_run`、`cache_hit_rate`。`behavior_eval` 增加每例 tokens/缓存/rounds/
  tool_rounds/elapsed/声明标记、汇总指标和 A/B 对比列；`provider` 为 `mock` 或
  `offline` 时始终拒绝（exit 2）。详见 `docs/eval-suite.md`。
- **嵌套团队并发上限**：`spawn_agent` 按根会话团队统计所有后代的活动名额
  （`runs.status='running'` 或预占 `agent_status='running'`），嵌套 spawn 不能
  借每父会话计数绕过 `max_subagents`；不同根团队互不阻塞，完成/取消释放名额。
  产品语义确定为「根团队总并发预算」，新增 `count_active_descendants` 递归查询。
- **未做/限制**：真实模型 KPI/能力基线仍未重跑；不宣称 100×、零 bug 或所有任务
  都净省 token；无 UI 文件改动，未合并 main。
- **定向验证**：合并回归（repo_map、并发、agents/assignments/workspace、
  eval_suite_contract、behavior_eval、file_search/tool_schema/tool_ir、permissions/
  permission_rules、approval_security/ACP、round2_efficiency）**215 passed in
  82.05s**；补测 parity/审计/系统提示/runtime extra **133 passed in 28.10s**；
  `eval_suite --self-test` 通过、`scripts/test_behavior_eval.py` 的 honesty 14/14
  与指标/compare/mock guard 通过；`compileall`、`git diff --check` 通过。全量结果见下。
- **全量复验**：`cd backend && python3 -m pytest tests -q -p no:cacheprovider` →
  **1949 passed in 830.19s，EXIT 0**（上轮 1935 + 14 条新增回归）；`compileall` 与
  `git diff --check` 通过；相对 main 无 UI 文件变化，未合并 main。

## 8. 第五轮：run 内提示冻结与权限快路径（2026-12-22）

- **单次 run 内系统提示冻结**：`Runtime._execute` 在 run 级缓存系统提示字符串，
  同一 run 的后续工具步不再每步执行 `_system_prompt_for` / `_agents_md_cached` /
  `_custom_instructions` / `_basic_settings` 的 stat 与配置读取。缓存键包含
  `(model, effort, transport_effort, language, agent_name)`；run 结束自动失效，
  `rebuild`（压缩/换模型）或运行中排队消息切换模型、档位、语言时重新读取。
  跨 run 的 AGENTS.md / custom instructions 修改仍在下一次 run 刷新；中途写
  `AGENTS.md` 保持本次 run 旧提示（符合冻结快照契约），下一次 run 生效。
- **full 模式权限快路径**：`PermissionManager.authorize` 先执行 plan-mode 硬闸；
  仅当 `mode == "full"`、无任何同会话+工具 deny 规则（新增
  `permission_rules.has_any_rule` 轻量存在性查询）且不是 `read_file` 时，直接返回
  `AuthorizationResult(True, "full", None)`，省去路径分段 lstat、参数哈希和 scope
  构建。存在 deny 规则仍构建精确 scope 并拒绝；`read_file` 保留 scope 构建供
  runtime 复用预解析路径（既有 `test_round3_scope_reuse` 契约）。
- **新增回归**：`backend/tests/test_round5_efficiency.py`（4 条）：同 run 多步只构建
  一次提示、下一 run 刷新 AGENTS/custom、中途编辑 AGENTS 不改写当前 run 提示、
  full 无 deny 非 read_file 不调用 `build_scope`、full 有 deny 仍拒绝。
- **同机 KPI A/B（HEAD 干净 worktree vs 当前，交替各 2 组、每组
  `--runs 3 --skip-ws`）**：
  - skills=0 10 步：基线 293.06 / 297.50 ms（均值 295.28），当前 217.06 / 260.29 ms
    （均值 238.68），均值约 **−19.2%**；
  - skills=20 10 步：基线 284.90 / 251.27 ms（均值 268.09），当前 218.72 / 220.22 ms
    （均值 219.47），均值约 **−18.1%**；
  - 设备 proot/热节流噪声明显，绝对值区间会漂移，故以上为配对样本而非保证值；
    工具 schema 仍为 23,229 B / 5,383 估算 token（不变）。
- **定向验证**：相关提示/权限/前缀/上下文/指令回归 **133 passed in 62.59s**；
  既有测试发现运行中切换语言未刷新提示，将语言纳入缓存键后
  `test_language_follow.py` + `test_round5_efficiency.py` **14 passed in 7.32s**；
  `compileall`、`git diff --check` 通过，相对 main 无 UI 文件变化。
- **全量复验**：`cd backend && python3 -m pytest tests -q -p no:cacheprovider` →
  **1953 passed in 776.50s (0:12:56)，EXIT 0**（上轮 1949 + 4 条新增回归）；
  `compileall`、`git diff --check` 通过；相对 main 无 UI 文件变化，未合并 main。

## 9. 第六轮：空队列只读探测、惰性 session 查询与根代理路径缓存（2026-12-22）

- **SQLite 空队列不再写锁**：`SQLiteSessionQueue.pop_next` 先只读 `SELECT`；
  无 queued 消息直接返回（运行中每步轮询的常见路径），命中后在
  `BEGIN IMMEDIATE` 内重新查询并条件更新，保持并发消费者只成功领取一次。
- **中途队列投递惰性读取 session**：`_deliver_queued_midrun` 先出队；
  队列为空直接返回 `(model, effort, mode)`，不再每步 `get_session` 与构造
  workspace；有消息才读取并按既有命令/语言/模式逻辑处理。
- **agent 根路径去重与只读缓存**：`_agents_root` 复用第一次 `get_session`
  结果；新增 `_agents_root_id` 缓存仅依赖不可变 parent 链的根 id（已存在会话
  才缓存，4096 上限），`list_agents`、`_agent_roster`、`_session_family` 等
  不需要 session 行的调用方不再每步查询 session；需要完整 session 的发送/
  广播/状态接口仍读取最新行。
- **已解析工作区 Path 复用**：`_workspace_path(workspace, resolved=True)` 对
  已解析 `Path` 直接返回，避免每次工具授权重复构造/expanduser；字符串输入
  与未解析路径保持原语义。
- **回归**：新增 `backend/tests/test_round6_efficiency.py`（4 条：空队列并发
  pop 仅一次、空队列投递零 session 查询、agent 根查询/缓存命中次数、resolved
  workspace Path 复用）。定向验证：队列/队列持久化/运行时代理/审计/模式传播
  **53 passed in 25.01s**；权限/scopes/安全质量/round2 效率 **60 passed in
  49.54s**。
- **确定性实测（HEAD 干净 worktree vs 当前，同脚本交错采样）**：
  - 10 步脚本运行中 `EventStore.get_session` 调用次数 **36 → 5**（各 3 次采样
    一致，减少 31 次/run）；
  - 空队列 `pop_next` 中位耗时：基线 0.0847 / 0.0777 ms，当前
    0.0139 / 0.0164 ms（另一采样 0.048 ms；proot 存储噪声明显，典型约 5× 少）；
  - `_workspace_path(ws, resolved=True)` 单次约 **6.2µs → 0.36µs**；
  - 10-run KPI 均值（3 组交错）skills0 233.03→228.20 ms（约 −2.1%）、
    skills20 232.51→215.63 ms（约 −7.3%），设备噪声大，仅作观测不作保证；
    工具 schema 仍为 44 个 / 23,229 B / 5,383 估算 token。
- **全量复验**：`cd backend && python3 -m pytest tests -q -p no:cacheprovider` →
  **1957 passed in 770.59s (0:12:50)，EXIT 0**（上轮 1953 + 4 条新增回归）；
  `compileall`、`git diff --check` 通过；相对 main 无 UI 文件变化，未合并 main。

## 10. 第七轮：固定工具 schema 文案压缩与每步最新事件批量查询（2026-12-22）

- **工具 schema 固定 token 精简**：对 17 个工具模块（`agents`、`ask`、
  `assignments`、`browser`、`directives`、`experience`、`files`、`history`、
  `image`、`present`、`repo_map`、`schedule`、`shell`、`skill`、`state`、
  `update`、`web` 等）的 141 段工具/参数描述做等义收紧；未删工具、未改参数名、
  `required`、`enum`、`minimum`/`maximum`、默认行为或安全策略，测试要求的
  「用户小习惯/偏好」「主动使用时机」等关键句保留。
  - 按 KPI 同口径 `json.dumps(default_registry(ShellManager()).specs(), ensure_ascii=False)`：
    schema **23,229 → 21,703 B（−1,526 B，−6.57%）**；
    `context.estimate_tokens` 整包估算 **5,383 → 5,072（−311，−5.78%）**；
    函数体序列化 **20,605 → 19,079 B（−1,526 B，−7.40%）**；
    描述合计 **4,522 → 3,959 字符（−12.45%）/ 10,096 → 8,585 UTF-8 字节（−14.97%）**；
    去掉全部 `description` 键后 base/current 44 工具 schema **逐字节完全一致**。
- **每步最新事件批量查询**：新增 `EventStore.latest_events(session_id, types)`，
  共用一次 SQLite 连接查询各类型最新事件；`runtime._execute` 每步把
  `goal.updated` / directives / experience 的 3 次独立查询合并为 1 次批量调用，
  子代理会话不查 goal。单类型 `latest_event` 委托同实现，语义保持。
  - 确定性计数（10 步脚本运行，各 3 次采样一致）：latest-event 相关 DB 连接
    **36 → 14 次/run**（`_execute` 循环内 30 → 10，其余 3 次单类型保持）；
  - 微基准（3 类型最新查询，5×50 次中位）：**0.1498 → 0.0845 ms**；
  - 配对 KPI（3 轮 × 3 runs 均值）：skills0 **238.42 → 225.95 ms（−5.2%）**、
    skills20 **247.94 → 223.24 ms（−10.0%）**，设备噪声大，仅作观测不作保证；
    工具数仍为 44。
- **回归**：新增 `backend/tests/test_round7_efficiency.py`（2 条：schema 预算与
  描述非空、`latest_events` 与逐类型查询等价及空/重复类型边界）。定向：
  工具/描述/目标/调度 212 passed、其余文件/Shell/Web/Skill/更新 168 passed、
  第七轮+状态 39 passed。
- **全量复验**：`cd backend && python3 -m pytest tests -q -p no:cacheprovider` →
  **1959 passed in 857.03s (0:14:17)，EXIT 0**（上轮 1957 + 2 条新增回归）；
  `compileall`、`git diff --check` 通过；相对 main 无 UI 文件变化，未合并 main。

## 11. 第八轮：固定 guidance 提示去重（2026-12-22）

- **范围与原则**：只压缩 `backend/budian_harness/prompt_guidance.py` 中可等义
  收紧的非逐字块：`WORKING_STYLE_CONTRACT`、`HARNESS_SPECIFIC`、
  `DELEGATION_POLICY`、`CHILD_BEHAVIOR`、`AGENTS_TEAM_CONTRACT`、
  `EFFORT_DISCIPLINE` 与 `EFFORT_TUNING`。保留 `AGENT_CONTRACT`（9,003 字符）与
  `ULTRA_MODE_TUNING`（现有测试 SHA-256 指纹逐字校验）原文；`REPORTING` 的
  `budian-harness-VisualUI` schema、`PERSISTENT_MODE_TUNING` 与工具 schema
  （44 工具 / 21,703 B / 5,072 token）不变。去重 merged 规则而非删除：例如
  Working Style 与 Contract §2/§6 重复的 purpose/批量要求删去重复表述，
  Delegation 中与无条件 Team contract 重复的 supervisor/gate 条收拢到后者；
  所有测试标记、权限/安全/恢复/报告约束仍在。
- **确定性实测**（同一口径 `context.estimate_tokens`，干净 base worktree vs 当前）：
  - `build_guidance` medium：**18,687 → 17,784 字符（−903，−4.83%）**，
    18,709 → 17,806 UTF-8 B，**4,675 → 4,450 估算 token（−225，−4.81%）**；
  - 完整 system medium（含语言行与 DeepSeek freshness 注记）：
    **19,447 → 18,544 字符（−903，−4.64%）**，19,491 → 18,588 B，
    **4,869 → 4,643 token（−226，−4.64%）**；
  - high：18,856 → 17,960 字符（−4.75%）/ 4,718 → 4,494 token；
    子代理 high：16,850 → 16,242 字符（−3.61%）/ 4,216 → 4,064 token；
    persistent：22,010 → 21,150 字符（−3.91%）/ 5,506 → 5,291 token；
  - 分块：Working Style −334、Delegation −302、Team contract −105、
    Harness Specific −119、Child behavior −50、Effort discipline −43、
    Effort tuning 七档合计 −46 字符。
- **未纳入的 checkpoint 实验**：尝试把 `_write_checkpoint` 先读后 UPSERT 改为
  单语句 UPSERT/UPDATE ... RETURNING 以减少一次查询；语义对照 16 条返回/读取
  记录一致，但纯语句 CPU 基准（同进程、无提交 5,000 次）旧实现约 217 ms，
  新实现约 254–263 ms，属于负优化，已完整回退，不进入本轮提交。
- **回归**：新增 `backend/tests/test_round8_efficiency.py`（guidance/system
  字符/字节/token 预算、19 个关键语义标记、章节/团队规则唯一注入、子代理与
  persistent 预算）。定向：本轮新测试 + `test_prompt_guidance.py` +
  `test_system_prompt.py` 71 passed in 9.92s；此前 prompt/instruction/tool loop/
  provider 契约批量 95 条中 94 passed + 1 条自身新断言大小写失败（已修正），
  修正后相关 71 passed。`compileall`、`git diff --check`、相对 main 无 UI 文件
  变化均通过。
- **全量复验**：`cd backend && python3 -m pytest tests -q -p no:cacheprovider` →
  **1960 passed in 936.98s (0:15:36)，EXIT 0**（上轮 1959 + 1 条新增回归）。

## 12. 第九轮：`edit_file` 原子批量编辑能力（2026-12-22）

- **方向修正**：用户明确要求“不要为了省而省，要有能力提升”。本轮不再以压缩
  固定文案为目标，而是增强工程编辑能力：多位置修改可在一次工具调用内完成，
  避免多次读写/模型往返与中途留下半成品。
- **能力设计**：`edit_file` 保留原 `old_string`/`new_string`/`replace_all`
  单次模式完全兼容；新增可选 `edits` 数组（1–50 条对象，每条含
  `old_string`/`new_string`/可选 `replace_all`，禁止未知字段），与单次字段
  互斥。批量替换按顺序作用于演化中的文本（前一条结果参与后一条匹配），全部
  在内存完成后才 `write_bytes` 一次；任一类型/空串/未知字段/模式冲突/找不到/
  歧义匹配失败都在写盘前返回“第 N 条编辑失败…文件未修改”，原字节不变。
  沿用 LF 归一匹配、原始字节切片与局部换行恢复，未触及字节保持 LF/CRLF/
  CR-only/混合换行原样；统一返回一次总 `+N −M`、unified diff 与 `file_change`
  （批量附加 `edits` 数量）。边界：不承诺磁盘 I/O 故障下的原子 rename，
  本轮保证的是校验/匹配失败的全有或全无与单次落盘。
- **工具 schema（固定成本如实增加）**：44 工具仍 44 个，schema
  **21,703→22,196 UTF-8 B（+493，+2.27%）**，估算 token
  **5,072→5,185（+113，+2.23%）**；这是主动能力投入，不宣称节省 token。
  `test_round7_efficiency.py` 阈值显式更新为 22,300 B / 5,220 token 并注释
  增长来源。
- **回归**：新增 `backend/tests/test_round9_capability.py`（5 条）：schema
  可选扩展与旧字段兼容；顺序 + `replace_all` 批量结果/单 diff/`edits=3`；
  首条成功后缺失/歧义第二条失败仍字节不变；CRLF 批量替换保持换行与统计；
  非法形状/类型/长度/未知字段/双模式冲突全部拒绝不写盘。定向（新测试 +
  `test_tools.py` + `test_round3_security_quality.py` + `test_phase2b_files.py` +
  `test_round7_efficiency.py`）**28 passed in 7.30s**。
- **全量复验**：`cd backend && python3 -m pytest tests -q -p no:cacheprovider` →
  **1965 passed in 791.55s (0:13:11)，EXIT 0**（上轮 1960 + 5 条新增回归）；
  `compileall`、`git diff --check`、相对 main 无 UI 文件变化均通过。

## 13. 第十轮：Shell 模型视图与 75% 压缩阈值（2026-12-22）

- **Shell 返回精简**：模型侧对 >4,000 字符的非外置 shell 结果提供有界视图，
  完整 `tool.result.content` 继续落事件（>32,768 字符仍外置文件），跨轮
  `_build_messages` 通过事件内小型 `shell_meta` 确定性重建同一视图，避免
  只裁当前轮、下一轮又灌回全文，也避免在事件中复制 4k 视图影响 token 统计。
- **确定性实测**：12k 输出完整摘要 12,044 字符 / 3,015 估算 token →
  3,999 / 1,003（−66.8% 字符 / −66.7% token）；20k 输出 20,044 / 5,015 →
  4,000 / 1,004（−80.1% / −80.0%）；≤4,000 字符不变，>32,768 仍走既有外置
  回执。数据来自 `context.estimate_tokens`，不是供应商实际计费 token。
- **能力保留与边界**：保留命令、状态、退出码、耗时、截断/不完整 flags、
  输出头尾（尾部更多空间）和 `read_history` 指针；后台化保留 `shell_read` /
  `shell_id` 指令；多行命令用 `output_offset` 精确切分；历史存储截断时退化为
  有界头尾裁剪并标注，不按失效偏移错切；非 shell 结果不变。
- **75% 默认阈值**：`config.py`、`context.compact_events`、
  `session_stats.py` 默认 `0.75`；环境变量与显式参数覆盖保持有效；
  `/context` 与压缩事件口径同步。早期触发增加窗口余量，但不宣称总 token
  必然下降（可能更早支付摘要请求）。
- **回归**：新增 `test_round10_context_efficiency.py`（3 条）；定向 30 passed，
  跨模块 101 passed；首次全量跑到约 62% 后按用户“短暂离开、先看结果”
  要求中止；补跑全量 **1970 passed in 923.78s (0:15:23)，EXIT 0**。

## 14. 第十一轮：`repo_map` 嵌套覆盖、guidance 与固定成本审计（2026-12-22）

- **`repo_map`**：`_append_nested_symbols` 有界深度 2，覆盖嵌套类、嵌套函数、
  方法内局部定义及其直接子类/函数；保持签名/缩进/类基类、绝不输出函数体，
  仍受 `max_tokens` 硬预算与文件/语法错误跳过约束。
- **behavior guidance**：新增失败/修复后的可见报告要求（影响、恢复/修复、
  验证、当前状态），等义压缩重复恢复句使其落在既有预算内：guidance
  17,784→17,828 字符（+44）、4,450→4,461 估算 token（+11），system
  18,544→18,588 字符（+44）/ 4,643→4,654 token（+11），未放宽预算。
- **固定成本审计**：44 工具 schema 仍 22,196 B / 5,185 token；
  schema+guidance 固定成本 9,646 token；评估结论为暂不裁 schema/不引入
  动态披露，优先保护稳定性与能力。
- **验证**：相关定向 72 passed in 10.96s；初次定向后全量尚未重跑，随后补跑如下。
- **补跑**：全量 **1970 passed in 923.78s (0:15:23)，EXIT 0**；`compileall`、
  `git diff --check`、无 UI 文件变化；分支已推送 PR #4，未合并 main。

## 15. 第十二轮：通用工具模型视图与属性不变量（2026-12-22）

- **能力保持的裁剪**：shell 之外的超大工具结果（非外置、>4,000 字符）也
  获得当前轮/跨轮一致的头尾模型视图与 `read_history` 指针；完整事件保留，
  外置阈值/存储截断契约不变，存储截断时不再出现当前轮用原文、历史用截断
  内容的不一致。
- **实测**：8k/12k/20k ASCII 输出估算 token 分别 2,004→1,004、
  3,004→1,003、5,004→1,004（−49.9%/−66.6%/−79.9%），视图 ≤4,000 字符。
- **属性与回归**：新增 `test_round12_tool_model_view.py`，含 1,000 组随机
  输入不变量（长度上界、回读指针、截断标记、shell 行为）与当前轮/历史
  一致性；相关定向 **77 passed in 27.29s**；全量补跑 **1974 passed in
  1051.86s (0:17:31)，EXIT 0**。

## 16. 第十三轮：历史重建快路径（2026-12-22）

- **重复修复消除**：`_provider_history` 返回前已调用
  `repair_tool_call_pairs`；`_history_messages` 二次调用的全量扫描删去，
  仅在压缩/摘要直读 `provider_messages_since` 的分支保留修复。孤立的
  tool_call 仍得到固定占位结果，不破坏缺口修复契约。
- **映射复制消除**：`_message_from_history` 增加 content 参数，直接以当前
  投影内容构造 `Message`，避免每条历史 `{**item, "content": content}` 的
  字典复制；`tool_output_limit` 从循环内提到循环外。
- **本地合成基准**（630 条消息、30 次追加事件，单机同脚本对比）：单步历史
  重建均值 **9.6ms→约 3.0ms（约 −69%）**，冷启动 **77.8ms→约 48ms**；
  不含模型网络耗时，不宣称端到端 100 倍。
- **验证**：新增 `test_round13_history_speed.py`（单次修复计数、孤立配对
  占位、缓存不重复、300 组属性等价）；相关定向 **38 passed in 49.89s**；
  全量补跑 **1976 passed in 832.66s (0:13:52)，EXIT 0**。未改 UI，未合并 main。

## 17. 第十四轮：普通历史路径 4k 投影修复（2026-12-22）

- **发现的 bug**：`_provider_history` 映射的 tool.result 只保留 role /
  tool_call_id / content；`_history_messages` 对工具消息只做 50k 截断，
  所以 shell/通用 4k 模型视图在**未触发压缩的普通后续轮次**没有生效。
- **修复**：`provider_messages_since` 新增可选 `include_tool_meta`（默认
  False，公开 provider 视图不变）；runtime 内部读取时仅对 >4,000 字符
  tool.result 保留私有 trace/shell/截断元数据；历史映射复用
  `_project_tool_result_content` 生成 ≤4k 视图并保留回读指针。旧事件无
  trace_id 时不伪造 ID，做有水印的有界裁剪。
- **验证**：新增 `test_round14_history_projection.py`（普通历史非 shell/
  shell、当前轮一致、公开接口形状、小结果不变、25 组随机属性）；
  相关定向 **69 passed in 20.46s**；全量补跑 **1980 passed in 981.90s
  (0:16:21)，EXIT 0**。未改 UI，未合并 main。

## 18. 第十五轮：历史消息前缀缓存（2026-12-22）

- **增量映射**：新增事件导致历史缓存未命中时，若新的 provider 历史是上次已修复
  列表的身份保持前缀扩展，且 `tool_output_limit` 未变、图片边界之前，则复用
  已构造的 `Message` 前缀；只映射尾部。clip 设置变化、图片条目之后或非
  `_provider_history` 分支一律全量重建。
- **不变量**：孤立 tool_call 的 synthetic 占位被真实 tool.result 替换时，
  前缀在差异位置失效并重映射；随机事件序列（user/assistant/tool/reminder）
  下，带前缀缓存的输出与清空 `_history_cache` 的全量重建逐条相等。
- **确定性验证**：200 条消息后追加 1 条事件，映射调用 200→1；新增
  `test_round15_history_prefix_cache.py`（5 项），相关定向 **29 passed in
  13.81s**；不引用波动大的墙钟时间。按用户要求本轮不做全量重跑，仅定向
  验证；未改 UI，未合并 main。

## 19. 第十六轮：tool_call 配对修复快路径（2026-12-22）

- **切片复制 + 稀疏处理**：`repair_tool_call_pairs` 批量复制非 tool_calls
  段，只遍历含 tool_calls 的 assistant 段；保持旧语义（contiguous tool 消息
  归属、去重 answered、按 calls 顺序补 interrupted 占位、重复 call id 不去重）。
- **跳过无用扫描**：`_provider_history` 在 `_provider_cache` 记录
  `has_tool_calls`；无 assistant tool_calls 的长历史合并后直接返回，不再每次
  全量 repair。出现 tool_calls 后保持原有修复；缺标记的旧缓存对合并历史
  重算一次。
- **验证**：500 组随机修复等价 + 40 步随机会话与 store 全量视图一致 +
  repair 计数、占位与畸形调用边界；相关定向 **30 passed in 14.19s**。
  单函数微基准 630 条 0.18ms→0.13ms（不宣称端到端）；只做定向测试；
  未改 UI，未合并 main。

## 20. 第十七轮：历史缓存键补齐设置不变量（2026-12-22）

- **发现的 bug**：历史缓存命中早退路径未校验 `tool_output_limit` 与
  `compact_threshold`；设置变化而事件 seq 不变时会返回旧投影。
- **修复**：两项设置进入 `_history_cache` 键并在写入时保存；裁剪变化会重新
  生成工具输出投影，阈值变化则重建压缩判断与元数据。阈值不参与消息转换，
  因此仍可复用前缀（测试用 `_latest_compaction` 计数证明未早退，而不是要求
  必然重新映射消息）。
- **属性/边界**：30 次随机设置变更（裁剪/阈值）均使下次调用失效、再调用
  命中，缓存字段与当前设置一致；裁剪提示追加在正文之后，因此长度断言用
  “比旧投影短且含截断提示”，不假设严格 ≤ limit。相关定向 **28 passed in
  11.13s**；只做定向验证；未改 UI，未合并 main。

## 21. 第十八轮：图片边界增量定位（2026-12-22）

- **单次前缀匹配**：历史缓存未命中时，先做一次 `old_items[i] is history[i]`
  身份前缀匹配，同时用于消息前缀复用与图片边界判定；`image_boundary` 存入
  `_history_cache`。若旧首图仍在身份前缀内则直接沿用；否则只从匹配尾部
  （或全量，当无可用旧边界时）扫描新增/分歧段。
- **验证**：新增 `test_round18_image_boundary_cache.py`，覆盖边界从无图到
  首次图片到图片后追加、不可用图片提示、40 步随机事件下缓存边界与独立扫描
  一致、带缓存与清空缓存重建逐条相等；相关定向 **30 passed in 13.00s**。
  只做定向验证；未改 UI，未合并 main。

## 22. 第十九轮：压缩阈值按投影内容估算（2026-12-22）

- **实测 bug**：构造 user/assistant tool_call + 100k 字符 tool.result
  （trace_id）且阈值 7500 token 的 10k 上下文：首次 `_history_messages`
  写 1 个 `context.compacted`；之后每追加一条小 assistant 事件再次调用都会
  再写一个标记（5 轮 5 个）。根因是摘要分支用原始 100k 原文估算 token，
  实际消息只发送约 4k 字符投影。
- **修复**：`_project_history_content` 统一工具结果投影（trace/shell 元数据、
  阈值裁剪与提示），历史消息循环和摘要阈值分支共用；摘要分支读取
  `include_tool_meta=True` 后按投影内容估算。首次仍用事件原始 token 统计
  做保守触发，压缩后不再重复触发。
- **验证**：新增 `test_round19_compaction_projection.py`（定向重复压缩 +
  12 组随机大结果/阈值追加小事件），连同 `test_acceptance_compaction.py`、
  `test_compaction_stress.py` 与历史回归共 **28 passed in 10.29s**；
  只做定向验证；未改 UI，未合并 main。

## 23. 第二十轮：公开调研、Anthropic 前缀缓存与工具错误恢复（2026-12-22）

- **调研**：子代理 11 次搜索调用、**96 条不同查询**，总结见
  `docs/research-model-capability-token-efficiency.md`。核心依据：多轮 agent
  主成本是输入/缓存重读；严格前缀决定缓存命中；observation masking 通常优于
  LLM 摘要；工具错误需要具体可恢复提示。厂商/预印本数字不当作本项目实测。
- **Anthropic 前缀缓存**：`AnthropicMessagesProvider._body` 把合并 system 渲染
  为单个 text block，并附加 `cache_control: {"type": "ephemeral"}`。Anthropic
  官方前缀顺序为 `tools → system → messages`，该断点同时缓存稳定工具 schema
  与 system；当前固定成本约 **9.6k 估算 token**（工具 schema 5,185 + system
  4,461；`docs/token-budget.md` 基线口径）。无 system 时不添加空块；消息内容、
  工具列表形状不变；构造器 `prompt_caching=False` 保留旧字符串形态逃生开关。
  官方文档说明缓存读按基础输入折扣计费、5m TTL 且模型有最小缓存长度；实际
  命中/费用仍以供应商返回的 cache usage 为准，本轮未做真实模型计费测量。
- **工具错误恢复**：未知工具错误最多给出 3 个 `difflib` 近似可用工具名；
  非法 JSON 参数错误带工具名、明确未执行并提示用合法 JSON object 重试。
- **验证**：新增 `test_round20_prompt_cache_and_tool_errors.py`（system 块与
  tools 契约、关闭开关、无 system、近似工具建议、非法 JSON 不执行）；连同
  provider/tool/router 契约定向 **115 passed in 27.32s**；固定成本与
  `test_prefix_cache.py` **8 passed in 4.35s**。未跑全量、未改 UI、未合并 main。

## 24. 第二十一轮：缓存端点门控与历史 seq 查询去重（2026-12-22）

- **端点兼容性**：第 20 轮默认给所有 AnthropicMessages 端点加 `cache_control`，
  但 MiniMax 等第三方 Anthropic 兼容层未必接受新字段。现在默认仅对
  `*.anthropic.com` 及 `*.opencode.ai` 开启；其它端点保持旧字符串 system，
  可用 `prompt_caching=True/False` 覆盖；畸形 base_url 不抛异常并关闭缓存。
- **历史查询去重**：`_history_messages` 在缓存保存处不再第二次调用
  `last_event_seq`，改用本次已读 `latest_seq`；触发压缩时使用新写入
  `context.compacted` 的 seq。缓存 seq 仍精确等于存储最新 seq，后续事件到达
  必然失效，非压缩路径每次历史读取少一次 SQLite 连接/查询。
- **验证**：新增 `test_round21_prompt_cache_scope_and_history_seq.py`：
  官方/第三方/强制开关/畸形 URL、不同事件序列下每次仅查询一次 seq、12 组
  随机事件后缓存 seq 等于存储 seq；连同第 20 轮、provider 契约、历史与压缩
  回归共 **64 passed in 26.22s**；只做定向验证，未改 UI，未合并 main。

## 25. 第二十二轮：五模块并行审计与修复（2026-12-22）

5 个读写子代理并行处理互不重叠的模块，主代理整合复审后定向复验
**237 passed in 71.62s**：

1. **EventStore 稀有事件查询 O(会话事件数) → 索引单点查找**：
   `events_of_type` / `latest_events` 原按 `seq DESC`，规划器走
   `(session_id, seq)` 倒扫全历史寻找稀有/不存在类型；现按 `rowid DESC`，
   规划器改走 `(session_id, type)` 索引并在 LIMIT 命中即停。单会话 append-only
   且 seq 递增插入，rowid 顺序与 seq 恒一致；5 万事件会话中不存在类型
   `goal.updated` 查询实测 31.9ms→0.045ms（查询本身），`latest_events` 三类型
   由约 95ms 降至 0.21ms（含连接开销；子代理同机测量）。新增查询计划守卫、
   随机事件流与 4 线程并发写入不变量测试。
2. **压缩 token 口径与发送投影统一**：`_compaction_after_tokens` 改为实例方法，
   对保留的 provider items 用 `_project_history_content` 的 4k bounded 视图，
   并序列化 `tool_calls`/`reasoning_content`/`provider_state`/`images` 等真正
   重放字段；`compact_session`、`_refine_auto_compaction` 读取保留项时补
   `include_tool_meta=True`。修复 200k 工具结果保留下手动 `/compact` 误报
   `no_gain`（实测修复后 `after_tokens 1268 < before_tokens 50145` 并写标记），
   以及仅大 reasoning/tool_calls 字段不触发压缩阈值的问题。随机测试覆盖
   8 组会话的手工压缩不变性与投影字段 token 估算。
3. **Anthropic 截断流诚实失败**：流 EOF 仅在看到 `message_stop/[DONE]` 或有
   `stop_reason` 时算完成；否则即使已输出 partial text/tool 也抛
   `ProviderError(retryable=True)`，避免把截断响应当正常完成。兼容无
   `message_stop` 但带 `stop_reason` 的端点在 EOF 前先补发
   `provider_state`，保留 thinking signature/tool_use。随机截断前缀与
   `RetryingProvider` 测试通过；provider 相关定向 138+24 passed。
4. **文件写/编辑原子性与换行**：`write_file`/`edit_file` 先 UTF-8 预编码，
   lone surrogate 等编码失败返回 `is_error=True` 且原文件字节不变（此前会先
   截断原文件）；混合 CR/LF 拼接处插入防护 `\r`，避免 `\r`+`\n` 合并吞掉
   换行；批量编辑失败仍保证字节级原子。随机编辑/分页属性测试通过。
5. **技能列表陈旧缓存**：`skill_names()` 不再直接信 `_skill_cache[name][1]`，
   逐项用 `_cached_skill` 的 stat stamp 校验并返回 frontmatter 解析后的
   name；外部破坏/修复 `SKILL.md` 后与 `list_skills()` 保持一致。

所有变更未提交 main、未改 UI；每个修复均带确定性 + 随机/属性测试。已知残余：
skills 文件系统时间戳粒度可能造成同 tick 同尺寸改写缓存陈旧（既有设计），
`build_diff` 对纯换行差异不显示、list_dir 截断无提示等既有局限本轮未扩大。

## 26. 第二十三轮：六模块并行后续审计（2026-12-22）

6 个读写子代理并行处理互不重叠模块，主代理整合复验 **333 passed in 167.62s**：

1. **store 查询与搜索语义**：`terminal_run_event` 原 `ORDER BY seq DESC` 扫
   全会话并解析所有终态 payload；现每种终态走 `(session_id,type)` 索引 +
   `rowid DESC` 找该类型首个匹配，再取四类中 seq 最新者。12000 非终态 + 1
   终态会话实测命中 17.18ms→0.125ms、未命中 11.31ms→0.060ms（子代理同机）。
   `search_events` 对 `%`/`_`/`\` 加 `ESCAPE '\'` 转义，修复 `100%` 匹配
   `100 percent`、`a_b` 匹配 `axb` 的通配符 bug，保留 ASCII 不区分大小写、
   seq 升序、会话隔离与 limit 截断。
2. **history 工具安全/边界**：`read_history("trc_*")` 曾把首个 JSON 子串
   命中当 trace 拥有者，引用该 trace 字符串的旧消息会误命中；现只接受
   `data.trace_id == identifier`，候选窗口饱和时再做全会话精确回退。
   `limit="abc"` 不再抛 `ValueError`；缺失/非字符串 `event_id` 明确报错；
   搜索预览与错误回显压成单行，替换 `\r`、`\t`、ESC、控制区、U+2028/29，
   防止伪造工具输出行。
3. **runtime 压缩回放与硬裁剪**：旧标记缺 `replay_after_seq` 时从标记 seq
   回放而非 0，避免重摘要已压缩历史；显式 0 不再被 `or` 吞掉；
   `_clip_bounded_envelope` 让历史文本严格不超过 limit，并保留成对
   untrusted 标记与截断提示，token 估算与发送视图继续一致。
4. **provider 契约**：OpenAI Chat SSE `error` 事件改按 429/5xx、错误
   code/type 标记判定可重试，显式 `retryable` 优先；三种适配器在最终有
   tools（无论来自 `tool_ir` 还是旧 tools）时统一发送 `tool_choice`，
   Anthropic 映射到标准对象，默认 None 仍不发以保持兼容。
5. **文件原子写与目录界限**：`write_file`/`edit_file` 改为同目录 O_EXCL 临时
   文件 + 写/flush/fsync + `os.replace`，失败保留原文件字节、保留普通
   权限位，特殊节点（FIFO/设备）原地写；`list_dir` 到 1001 行即停止遍历并
   加截断提示，恰好 1000 行不提示。
6. **skills 名称反查**：`get_skill(name)` 支持 `list_skills()` 暴露的
   metadata/frontmatter 名称反查目录（精确列表名优先于同名 slug，保留 slug
   别名、深拷贝、缓存、隐藏/符号链接排除），修复目录名与技能名不同时
   `get_skill(listed_name)` 为 None。

每个修复均带确定性 + 随机/属性回归；未跑全量（子代理 provider 全导入测试
1044 passed 仅作局部证据），未改 UI、未合并 main。残余：`reconcile_sent_queue`
仍加载全会话 user.message；`search_events` 仍是 O(会话) LIKE 扫描；旧缓存
时间戳粒度；`build_diff` 纯换行差异不显示；Responses 的 `server_tools`
静默丢弃；FIFO 原子写回退为原地写属有意取舍。

## 27. 第二十四轮：七模块并行模型能力与 token 效率（2026-12-22）

7 个读写子代理并行处理独立模块，主代理整合复验 **529 passed in 102.20s**：

1. **prompt_guidance（固定成本 token 优化 + 注入防护）**：
   - `build_guidance(effort="ultra")` 曾漏掉 `ULTRA_MODE_TUNING`；现按
     normalized effort 判定，Ultra 只注入一次。
   - model/effort/transport 曾原样插进 system prompt，换行/控制字符可伪造
     指令行且无限长；现折叠空白/控制/格式字符，model ≤200、effort/transport
     ≤80 字符。
   - effort 查找补 strip/折叠/已知 tier 归一，`" HIGH "`/零宽变体生效。
   - 非逐字区块无损去重：主模式 17,828→17,382 chars（4,461→4,349 估算 tok，
     -2.51%），child -2.80%，persistent -2.70%；AGENT_CONTRACT 与 Ultra
     逐字未改。
2. **tool_schema / tool_ir（schema 保真 + 投影提速）**：
   - Moonshot enum 对象值曾经 Python `type().__name__` 输出非法
     `{"type":"dict"}`；现输出 `object` 并跳过非 JSON 值。
   - ToolIR projection 后重建会再次 `normalize_schema`，把 Moonshot 已剥掉的
     根 `$ref` 兄弟字段加回；现投影 schema 原样保留。
   - Gemini `bool` 是 `int` 子类，曾把布尔 min/max 写成 bool 数值；新增
     `_is_number` 排除 bool。
   - `normalize_schema`/`object_root` 统一实现，补 OpenCode Effect 空 struct；
     `from_spec` 保留 `strict` 并接受 Responses flat function；render_* 支持
     sanitizer 覆盖；`for_model` 预扫描证明无需投影时跳过深拷贝。
   - 44 个已注册工具 wire bytes 不变（OpenAI 20,956B / Anthropic 19,680B /
     Responses 20,384B / XML 24,203B）；无触发模型 OpenAI 渲染 0.185→0.168ms，
     Gemini `for_model` 1.534→0.678ms（子代理同机 CPU 中位数）。schema 无
     重复 description，token 压缩空间在 tools 描述侧，本轮未改。
3. **web_search/web_fetch/search**：畸形 `results`/`summary`/非 dict 载荷不再
   抛未捕获异常且保持 UNTRUSTED 信封；200 非 JSON 统一 SearchError；URL 校验
   scheme/主机/控制字符/凭据/端口；响应体恰为 MAX_BYTES 不再误报 truncated；
   搜索按完整结果块截断到 50k、按 URL 首次出现稳定去重；本地参数校验避免
   无效远端调用。26 条 mock 属性测试。
4. **summary_memory / compression**：`_clip_middle` limit≤0 及小于 marker
   时严格不超预算；模板解析跳过代码 fence、支持未闭合 fence 与 CRLF；
   超大 preamble 在预算不足时丢弃而不清空必需 section；重复
   `Accept-Encoding` 按 RFC 合并后协商 gzip，保留 q=0 拒绝。17 条测试。
5. **media / image**：`read_image` 仅查魔数的问题修复为完整解码 + 尺寸/
   帧数/累计像素/单边限制，垃圾 PNG 与 100000×100000 炸弹被拒且不写
   image_path；`encode_image_data_url` 先拒绝非普通文件并最多读取
   max_bytes+1，避免 stat 后增长导致无界读。18 条测试。残余：runtime 事件
   投影仍按 images 路径字符估算 token，建议后续在 runtime 接入真实图片估算。
6. **shell**：影响尾部截断会切在多字节 UTF-8 中间并产生 U+FFFD；现丢掉
   孤立的续字节，保留合法字节后缀；超时/后台/失败路径 dropped_bytes 与
   truncated/incomplete 真实；参数非数字/缺失不再崩溃且不执行命令；
   `shell_read` 内容显示截断/incomplete 标志与 next offset，offset 超界
   收敛到 total。8 条确定性+随机测试。
7. **agents / assignments**：工具边界校验必填文本非空字符串（`None` 不再
   变成子代理名 "None"）、枚举/root_id/done_when 类型；空白广播不唤醒子
   代理；runtime 异常收口为 ToolResult；`kill_agent` 未找到返回 error；
   AssignmentService 原子拒绝非法 workspace_mode/worktree_id 组合与
   bool/NaN/Inf 限额；状态机 5 seeds × 35 ops 与 6 线程并发属性测试，
   共 75 条。

各组均跑相关定向测试，主代理合并后跑 **529 passed**；未跑全量。残余（未改范围）：
runtime 图片估算与 broadcast/send_agent_message 底层校验、嵌套子代理查找
不一致、AssignmentService 状态更新与事件非同一事务、`_MERGE_LOCK` 仅进程内、
prompt guidance 之外 raw effort 的 synthetic 映射、schema token 仍主要在
tools 描述侧。

## 28. 第二十五轮：深度研究与子代理输出诚实性

1. **研究**：3 个并行子代理分别完成质量、token 效率、可用性调研，共 93 个
   唯一来源 URL，产出三份 `docs/research-agent-*.md`，并整合为
   `docs/agent-quality-token-usability-roadmap.md`。
2. **实测**：44 工具 schema 5,185 估算 token；system 4,543（guidance 4,349），
   固定合计 9,728。用户提供的单会话内容池 75.28M：思考 18.4M（按输出口径
   约 65%），工具参数 7.7M，正文 1.36M（约 4.8%）；shell 与 top5 工具结果
   合计 38.8M。结论：系统提示应直接约束无效思考，同时治理工具结果与参数，
   而不是只压最终回复或固定提示字数。
3. **修复**：子代理终态输出超过 20,000 字符时，事件实际只保存前 20k，原父
   通知却称“完整内容见事件”。现事件记录 `output_chars`/`output_truncated`，
   通知明确“仅保存前 20000 字符、其余未保存”，并提示分段发送或落盘。
   `tests/test_round25_child_output_honesty.py` 覆盖边界与随机长度；相关定向
   90 passed。
4. **撤销**：按用户要求恢复 `prompt_guidance.py` 原文并删除预算测试；不为
   旧固定 prompt 上限压缩无效思考规则。

## 29. 第二十六轮：系统提示约束无效思考

- 在 `AGENT_CONTRACT` Reasoning Discipline 追加 5 条可执行硬规则，原契约
  与 Ultra 文案逐字保留：思考不是交付物；下一步明确立即行动；例行/可逆
  步骤不延长深思；不预演工具结果/不复述/不草拟回复；无新证据不重开分析；
  仅在歧义、风险、失败诊断或会改变实现的权衡上扩展。
- 固定成本 guidance 4,349→4,515、system 4,543→4,709，固定合计
  9,728→9,894（+166 token）；预算断言按新基线更新，未删除原有语义测试。
- 新增 `tests/test_round26_ineffective_thinking_prompt.py` 覆盖全档位/主/子
  代理；相关提示词、预算、契约与 Ultra 指纹测试 **114 passed**。

## 30. 第二十七轮：Shell 截断与外置阈值消融

- 新增离线确定性消融脚本 `backend/scripts/shell_threshold_ablation.py`：
  14 条语料（pytest 失败、grep、构建日志、单行 JSON、CJK 日志、短输出及
  6k–160k 尺寸扫描），只改单一变量。
- **截断保持 4,000**：3k 及以下丢失 pytest 失败详情；4k 保留头尾、状态/
  退出码和全部失败详情标记；6k 无新增关键事实但 token +50%。
- **外置阈值 32,768→65,536**：模型 token 总量 16,408→14,680（−10.5%），
  外置条数 8→2，32–64k 保留完整事件供 `read_history`；128k 再省 290 token
  但多存 94,910 字符，收益递减。回执仍为 4k 头 + 1k 尾 + 提示。
- 边界测试 `tests/test_round27_shell_threshold_decision.py`：40k 不外置且
  事件保留全文，70k 外置；相关定向 **21 passed**。仅离线消融，真实任务
  成功仍需 `eval_suite` A/B。

## 31. 第二十八轮：防过度思考提示词社区调研

- 调研 Linux.do、Reddit、X：Linux.do 的 GLM 官方“Discuss Before Diverging”
  熔断提示词（分支只写取舍、提问前最多 1 轮 scouting、单轮 check-in、
  零额外范围）；Reddit 的范围约束实践及“只实现明确要求导致漏项”反例；
  X 的 GOAL/APPROACH/EDGE 结构化骨架和“be concise 可能压过头”提醒。
- 在永久 `AGENT_CONTRACT` 增加 3 条：歧义熔断、单轮 `ask_user` 询问、
  紧凑推理骨架+完整请求范围；Ultra 原文与既有规则不动。固定成本
  guidance medium +1,059 字符/+265 token，system 同步 +1,059 字符/+264 token
  （固定合计 9,894→10,158，+264）。
- 新增 `tests/test_round28_anti_overthinking_prompt.py` 锁定三规则；
  同步预算阈值；提示词相关定向 **71 passed**。仅离线/契约验证，真实
  效果待模型 A/B。
