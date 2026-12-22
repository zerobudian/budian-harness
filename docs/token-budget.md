# Token 预算：工具 schema 精简与能力 A/B

日期：2026-12-12
范围：`backend/budian_harness/tools/` 下 `browser.py`、`directives.py`、`agents.py`、`ask.py`、
`files.py`、`state.py`、`history.py`、`skill.py` 的工具/参数描述文本。

## 2026-12-22 当前实测（44 工具，含 `repo_map`）

### 第二十八轮（2026-12-22）防过度思考提示词：社区调研落地

- 调研 Linux.do/Reddit/X，来源与反例见
  `docs/research-anti-overthinking-prompts-2026-12-22.md`。
- 在永久 `AGENT_CONTRACT` Reasoning Discipline 新增 3 条：歧义熔断（仅列
  分叉取舍、scouting 最多 1 轮）、单轮 check-in（有限选项/开放问题、
  `ask_user`）、紧凑推理骨架与范围（goal/approach/risk、不发明需求但
  完成完整请求、简短只针对最终回复）。
- 固定成本：guidance medium 18,045→19,104 字符，4,515→4,780 token（+265）；
  system 18,805→19,864 字符，4,709→4,973 token（+264）；固定合计
  9,894→10,158（+264）。
  保留 Ultra 原文与既有规则，不压缩；相关定向 **71 passed**。

### 第二十七轮（2026-12-22）Shell 截断与外置阈值消融

- 新增离线消融脚本 `backend/scripts/shell_threshold_ablation.py`（14 条
  shell 语料，6k–160k 尺寸扫描）。
- 截断上限 **保持 4,000 字符**：1k–3k 会丢 pytest 失败详情，4k 保留头尾/
  状态/退出码与失败详情标记，6k 只增加约 50% token 而无新增关键事实。
- 外置阈值 **32,768→65,536**：模型 token 总量 16,408→14,680（−10.5%），
  外置条数 8→2；32–64k 输出保留完整事件可 `read_history` 回读；128k 相比
  64k 仅再省 290 token，却多 94,910 字符事件。完整矩阵见
  `docs/shell-threshold-ablation.md`。
- 定向验证 21 passed（阈值决策、外置边界、shell 视图与历史投影）。

### 第二十六轮（2026-12-22）系统提示约束无效思考

- `AGENT_CONTRACT` 新增 5 条无效思考硬规则，保留原有条款和 Ultra 原文；
  不为了旧预算删改规则。
- 固定成本：medium guidance 4,349→4,515 token（17,382→18,045 字符），
  system 4,543→4,709（18,142→18,805），固定合计 **9,728→9,894**
  （+166 估算 token）；high 4,559、persistent 5,327、child 4,123。
- 目标：用约 166 固定 token 换取对思考输出（用户单会话 18.4M）的约束，
  后续用 `reasoning_tokens`、成功率与轮次做 A/B，不把提示词更短当收益。

### 第二十五轮（2026-12-22）深度研究基线与输出诚实性

- 当前固定前缀复测：44 工具 schema 5,185 估算 token（22,196 B），
  guidance 4,349（17,382 字符），system 4,543（18,142 字符），固定合计
  **9,728**。
- 用户提供的单会话内容池 75.28M：shell 结果 23.6M（31.4%）、思考 18.4M
  （24.4%，按用户口径约占输出 65%）、top5 工具结果 15.2M（20.2%）、
  工具参数 7.7M（10.2%）、用户消息 6.76M、其他 3.62M；正文 1.36M 约占
  输出 4.8%。这是单会话观察值，不是受控 A/B。
- 优先方向：系统提示直接约束无效思考（下一步明确即行动、例行步骤不预演
  结果/不复述/不草拟回复、无新证据不重开分析）；历史消息缓存、旧
  observation masking、工具输出与参数瘦身；不为旧固定 prompt 预算压缩
  无效思考规则。
- 修复子代理 >20k 输出：事件增加 `output_chars`/`output_truncated`，通知
  诚实区分完整可回读与前 20k 仅存；定向 90 passed。

### 第二十二轮（2026-12-22）压缩估算与查询开销

- `_compaction_after_tokens` 现在与 `_history_messages` 共用 4k bounded
  tool 投影，并计入 `tool_calls`/`reasoning_content`/`provider_state`/
  `images` 等真正重放的字段；手动 `/compact` 与自动阈值不再被原始大结果
  或遗漏字段误导。
- EventStore 稀有事件按 `(session_id, type)` 索引 + `rowid DESC` 查询，
  避免倒扫会话全部历史；不改变存储 schema 或事件内容。

### 第二十三轮（2026-12-22）历史裁剪硬预算与历史工具输出

- 历史投影的 `_clip_bounded_envelope` 将工具内容严格限制在
  `tool_output_limit` / 4000 字符以内，截断提示占用预算并尽量保留成对
  untrusted 标记，避免提示追加导致超限与 token 低估。
- `read_history`/`search_history` 的参数解析 clamp、单行预览与控制字符
  折叠限制输出膨胀/伪造；事件查询继续使用索引与有界 limit。

### 第二十四轮（2026-12-22）固定 prompt 与 schema 投影

- prompt_guidance 无损去重后固定系统指南下降约 2.5–2.8%：
  主模式 4,461→4,349 估算 token（chars 17,828→17,382），child
  4,071→3,957，persistent 5,304→5,161；完整 Agent Contract/Ultra 逐字保留。
- tool_ir 预扫描在无 Gemini/Moonshot 投影触发时跳过深拷贝；44 工具
  wire bytes 不变（OpenAI 20,956B、Anthropic 19,680B、Responses 20,384B、
  XML 24,203B），schema token 未下降；下一步空间主要在工具描述与渐进披露，
  但需保持工具能力/契约不变。
- 搜索输出按完整结果块截断并稳定 URL 去重，减少半块/重复来源 token；
  历史/图片/shell 输出上限继续受限。图片 token 当前仍按路径文本估算，
  待 runtime 接入真实 payload/尺寸口径。

### 第二十轮（2026-12-22）Anthropic 固定前缀缓存

- `AnthropicMessagesProvider` 对已知官方/OpenCode Go 端点默认将合并 system
  作为一个 text block 并设置
  `cache_control: {"type":"ephemeral"}`；按 Anthropic `tools → system →
  messages` 前缀顺序，一次断点同时覆盖稳定工具 schema（约 5,185 估算 token）
  与 system/guidance（约 4,461 token），固定前缀约 **9.6k 估算 token**。
- 消息列表内容与工具列表形状未改；无 system 不添加空块；`prompt_caching=False`
  保留旧字符串形态以兼容不支持该字段的端点。未启用 top-level 自动缓存或
  消息历史断点，未做真实供应商费用/命中率实测。

### 第二十一轮（2026-12-22）缓存范围与历史读取

- 收紧默认缓存范围到 `*.anthropic.com` / `*.opencode.ai`，其它 Anthropic
  兼容端点默认不发 `cache_control`，可用 `prompt_caching` 显式覆盖。
- `_history_messages` 保存历史缓存时复用已读 `latest_seq`，不再为写缓存重复
  打开 SQLite 查询最新事件 seq；压缩时记录新 `context.compacted` 的 seq。

### 第十四轮（2026-12-22）普通历史路径补齐 4k 视图（bugfix）

- **缺口**：第十二轮 4k 视图已在当前轮与压缩投影生效，但普通非压缩历史走
  `_provider_history → provider_messages_since`，映射结果只有
  role/tool_call_id/content，丢失 `trace_id`/`shell_meta`/存储截断标记；
  `_history_messages` 只按 50k 截断，导致大型工具结果在后续普通轮次仍以原文
  进入模型上下文。
- **修复**：`provider_messages_since(include_tool_meta=True)` 仅在 runtime
  内部历史读取时，对 >4,000 字符的 tool.result 附加私有 `_trace_id`/
  `_shell_meta`/`_storage_truncated`；`_history_messages` 用与 `compact_events`
  相同的 `_project_tool_result_content` 投影为 ≤4,000 字符并保留
  `read_history` 指针。公开 `store.provider_messages` 结构不变；小结果不变；
  无 trace_id 的旧事件退化为无回读指针的有界裁剪，不伪造事件 ID。
- **回归**：新增 `test_round14_history_projection.py`：非 shell/shell 端到端
  普通历史视图、当前轮一致、公开 provider 结构不变、小结果不变与 25 组随机
  大结果属性测试；相关定向 **69 passed in 20.46s**；全量补跑 **1980 passed
  in 981.90s (0:16:21)，EXIT 0**。

### 第十二轮（2026-12-22）通用工具模型视图

- **范围**：把第十轮 shell 的有界模型视图推广到所有“非外置、>4,000 字符”的
  工具结果（`read_file`/`grep`/`web_fetch` 等）。模型当前轮与跨轮历史投影
  使用同一个头 40% + 尾 60% 的 `compact_tool_model_view`，严格 ≤4,000 字符
  并保留 `read_history(event_id=...)` 全文回读指针；≤4,000 字符原样返回，
  >32,768 仍先走既有外置文件回执。
- **不丢事实**：事件仍是完整结果（`content_chars` 保持原长度），不存模型
  视图副本；外置/存储截断语义保留，存储被截断时当前轮与历史投影都基于
  同一份持久化内容并明确标注截断。
- **实测（`context.estimate_tokens`）**：8k 输出 2,004→1,004 token（−49.9%）；
  12k 3,004→1,003 token（−66.6%）；20k 5,004→1,004 token（−79.9%）；
  视图长度分别 4,000/3,999/4,000。
- **回归**：新增 `test_round12_tool_model_view.py`：大小/存储截断/当前轮与
  历史投影一致、`read_history` 全文可读、1,000 组随机输入不变量；相关定向
  **77 passed in 27.29s**；全量补跑 **1974 passed in 1051.86s (0:17:31)，
  EXIT 0**。

### 固定成本审计基线（2026-12-22，第十一轮）

- **工具 schema**：44 个工具，`json.dumps` 22,196 UTF-8 B / 5,185 估算 token
  （其中 description 5,597 B、parameters 12,441 B、names 498 B）。
- **guidance / system**（DeepSeek V4.1 Flash、medium）：
  `build_guidance` 17,828 字符 / 17,850 B / 4,461 token；
  完整 system 18,588 字符 / 18,632 B / 4,654 token。
  固定成本合计（schema + guidance）**9,646 估算 token**。
- **方案评估**：保留完整按需工具 schema（本轮选择）——先把 tools 作为
  稳定前缀，避免会话中动态增删 schema 导致 prompt cache 失效与模型误判；
  MCP 继续走既有冷索引；description 再压缩收益小且易伤规则（第八轮已压过
  一轮），参数结构不裁。暂不引入渐进式 schema 披露，避免以能力换固定成本。
- **回归**：`test_round10_context_efficiency.py` 固定 schema/guidance/system
  字符与 token 预算、shell 12k 视图 ≤1/3 估算 token，并锁定固定成本基线。

### 第十轮（2026-12-22）Shell 模型视图与 75% 压缩阈值

- **Shell 返回精简**：`runtime.py` 对超过 4,000 字符的非外置 shell 结果，
  在模型返回与跨轮历史投影中只提供有界视图；事件库仍保存完整
  `tool.result.content`（超过 32,768 字符时继续走原外置文件回执），不复制
  4k 模型视图。事件只额外记录小型 `shell_meta`（命令前 600 字符、状态、
  退出码、耗时、截断/不完整标记、输出偏移等），供 `context.py` 的
  `compact_shell_model_view` 确定性重建。
- **确定性实测**（同一口径 `context.estimate_tokens`；ASCII 测试输出）：

| 场景 | 完整摘要字符 / token | 模型视图字符 / token | 降幅 |
|---|---:|---:|---:|
| 12,000 字符输出（失败，exit 7） | 12,044 / 3,015 | 3,999 / 1,003 | −8,045 字符（−66.8%）/ −2,012 token（−66.7%） |
| 20,000 字符输出 | 20,044 / 5,015 | 4,000 / 1,004 | −16,044 字符（−80.1%）/ −4,011 token（−80.0%） |

  22k 以上输出仍按原规则外置，不改变既有的 ~5k 回执行为；≤4,000 字符结果
  原样返回。
- **能力约束**：模型视图严格 ≤4,000 字符（保留更多尾部空间给错误），头部保留
  命令、`status`、`exit code`、耗时及截断/不完整 `flags`，尾部保留错误结尾，
  并附 `read_history(event_id=<trace>)` 指针；后台化结果保留
  `用户已将该命令转入后台 / shell_read / shell_id` 说明。多行命令用真实
  `output_offset` 切输出，不按换行猜；历史存储截断时退化为头尾裁剪并显式标注，
  避免用失效偏移错切。完整原文可由 `read_history` 或外置文件回读。
- **压缩阈值**：`Settings.compact_threshold` 及 `compact_events` /
  `session_stats` 默认值由 `0.85` 调为 `0.75`，`BUDIAN_COMPACT_THRESHOLD`
  覆盖仍有效，调用方显式 `threshold` 参数仍优先；`/context`、上下文事件与
  README/交付清单同步 75% 口径。提前触发增加 10% 窗口余量，但不宣称
  所有会话总 token 必然下降（可能更早产生摘要请求）。
- **回归**：新增 `backend/tests/test_round10_context_efficiency.py`（3 条：
  默认 75% 与环境覆盖；shell 视图边界/多行命令/后台/截断不变量；真实失败
  shell 的跨轮投影与 `read_history` 全文回读）。定向 30 passed，跨模块
  101 passed；首次全量按要求中止于约 62%，随后补跑 **1970 passed in
  923.78s (0:15:23)，EXIT 0**（含第十一轮 `repo_map`/guidance 与新增审计回归）。

### 第九轮（2026-12-22）`edit_file` 原子批量编辑能力（有意的 schema 增长）

能力优先于固定成本：`edit_file` 新增可选 `edits` 数组（1–50 条），在内存中
顺序应用多条精确替换并只写盘一次；任一输入校验或匹配失败时文件字节完全不变，
仍兼容原 `old_string`/`new_string`/`replace_all` 单次模式与返回/事件结构。
工具数仍 44。

| 指标（同口径 `context.estimate_tokens`） | 第八轮 | 第九轮 | 变化 |
|---|---:|---:|---:|
| 工具 schema UTF-8 字节 | 21,703 | **22,196** | **+493 B（+2.27%）** |
| 工具 schema 估算 token | 5,072 | **5,185** | **+113（+2.23%）** |

该增长是明确的能力投入（不是无意回归）：固定成本上升换单次调用多编辑与
原子性，`test_round7_efficiency.py` 预算上限据此显式收紧更新为 22,300 B /
5,220 token；不宣称本轮降低 token。若后续需要抵消成本，应另有不降能力的
schema 整理与独立测量。

### 第八轮（2026-12-22）固定系统提示 guidance 等义去重

范围：`backend/budian_harness/prompt_guidance.py` 中可压缩的非逐字块；不涉及
44 工具 schema（仍 **21,703 B / 5,072 估算 token**）。保留 `AGENT_CONTRACT`
（9,003 字符）与 `ULTRA_MODE_TUNING`（SHA-256 指纹不变）原文，`REPORTING`
报告格式块未改，所有测试要求的章节/规则句仍在。

| 指标（同口径 `context.estimate_tokens`） | 第七轮基线 | 第八轮 | 变化 |
|---|---:|---:|---:|
| `build_guidance` medium 字符 / UTF-8 字节 | 18,687 / 18,709 | **17,784 / 17,806** | **−903（−4.83%）/ −903 B** |
| `build_guidance` medium 估算 token | 4,675 | **4,450** | **−225（−4.81%）** |
| `build_guidance` high 字符 / token | 18,856 / 4,718 | **17,960 / 4,494** | −896（−4.75%）/ −224（−4.75%） |
| 子代理 high 字符 / token | 16,850 / 4,216 | **16,242 / 4,064** | −608（−3.61%）/ −152（−3.61%） |
| persistent 字符 / token | 22,010 / 5,506 | **21,150 / 5,291** | −860（−3.91%）/ −215（−3.90%） |
| 完整 system（medium，含语言/DeepSeek 注记）chars / bytes / token | 19,447 / 19,491 / 4,869 | **18,544 / 18,588 / 4,643** | −903（−4.64%）/ −903 B / −226（−4.64%） |

分块字符变化：`WORKING_STYLE_CONTRACT` 1,844→1,510（−18.11%）、
`DELEGATION_POLICY` 1,728→1,426（−17.48%）、`AGENTS_TEAM_CONTRACT`
1,110→1,005（−9.46%）、`HARNESS_SPECIFIC` 3,030→2,911（−3.93%）、
`CHILD_BEHAVIOR` 892→842（−5.61%）、`EFFORT_DISCIPLINE` 746→703（−5.76%）、
`EFFORT_TUNING` 七档合计 2,437→2,391（−46）；长/跨段重复的 purpose 句、
工具规则、supervisor/gate 条款与档位纪律合并去重，行为含义保留。

### 第七轮（2026-12-22）等义压缩描述后

- 17 个工具模块的 141 段工具/参数描述收紧；44 工具、参数名、`required`、
  `enum`、`minimum`/`maximum` 与行为均不变，去掉所有 `description` 键后的
  schema 与 base 逐字节一致。按同一 KPI 口径实测：

| 指标 | 第六轮基线 | 第七轮 | 变化 |
|---|---:|---:|---:|
| 工具数 | 44 | **44** | 0 |
| 描述合计字符 / UTF-8 字节 | 4,522 / 10,096 | **3,959 / 8,585** | −563（−12.45%）/ −1,511（−14.97%） |
| schema 序列化 UTF-8 字节 | 23,229 | **21,703** | **−1,526 B（−6.57%）** |
| 整包估算 token | 5,383 | **5,072** | **−311（−5.78%）** |

- 函数体（不含外层 `type/function` 包装）序列化 20,605 → 19,079 B（−7.40%）；
  工具数不变，测试要求的偏好/撤回/不复述原话/主动使用时机等关键句全部保留。
  固定成本收益为每请求每次模型调用的确定性减少，不宣称对所有任务必然净省或
  达到 100×。

- 第五轮（同日）与第六轮未改工具描述或 schema；该阶段固定成本为 44 工具 /
  **23,229 B / 5,383 估算 token**，第五轮通过 run 内系统提示冻结减少每步重复
  读取，不改变每请求工具 schema 固定成本；第六轮优化空队列/会话查询与权限路径。

新增只读 AST 符号地图 `repo_map` 后，按同一口径实测（`default_registry(ShellManager()).specs()` +
`json.dumps(..., ensure_ascii=False)`）：

| 指标 | 2026-12-21（43 工具） | 2026-12-22（44 工具） | 增量 |
|---|---:|---:|---:|
| 工具数 | 43 | **44** | +1 |
| 工具描述字符 / UTF-8 字节 | 2,792 / 6,174 | **2,853 / 6,319** | +61 / +145 |
| schema 序列化 UTF-8 字节 | 22,747 | **23,229** | +482 B |
| 整包估算 token | 5,272 | **5,383** | +111 |

- 固定成本增加来自 `repo_map` 自身描述与 `path/max_tokens` schema；描述压到 61 字符
  （不含 JSON 字段名/结构），没有新增 `required` 以外的冗字段。
- 收益发生在实际使用：对本仓库 `backend/budian_harness` 实测 78 个 `.py/.pyi` 文件
  共 1,628,356 字符（估算 419,309 token）；`repo_map path=budian_harness` 默认
  800 token 上限输出 771 估算 token，`max_tokens=4000` 输出 3,984 估算 token，
  只含路径/导入/签名、不含函数体。探索阶段可省掉整文件读取；不使用时仅承担上述
  固定 schema 成本，**不宣称对所有任务都必然净省**。
- 运行输出严格按 `context.estimate_tokens` 剪裁到 `max_tokens`（100–4000，默认
  800），跳过 `.git`/`node_modules`/`.venv` 等目录、符号链接、非普通文件、数据目录、
  伪文件系统和不可读/错误文件；路径权限集与 ACP 搜索分类已接入。

## 2026-12-21 实测（43 工具历史快照，取代下文 33 工具旧口径）

本轮再次精简 `browser`、`update_directives`、`update_experience`、`web_fetch`、
`check_harness_update`、`spawn_agent` 六个较长描述，保留全部核心使用限制与契约，
仅删重复表述；收尾时恢复测试要求的「保留已记录的用户偏好/小习惯」和
「主动使用时机」原句。按 `runtime._tool_specs()` + `json.dumps(..., ensure_ascii=False)` 实测：

| 指标 | 本次精简前 | 本次精简后 |
|---|---:|---:|
| 工具数（不含按需 MCP） | 43 | 43 |
| 工具描述字符 / UTF-8 字节 | 2,995 / 6,721 | **2,792 / 6,174** |
| schema 序列化 UTF-8 字节 | 23,296 | **22,747** |
| 整包估算 token（`context.estimate_tokens`） | — | **5,272** |

- 本次描述净减 **203 字符 / 547 B**，schema 净减 **549 B**；时间只影响固定前缀，
  未改任何 `required`/`enum`/`minimum`/`maximum` 等 JSON Schema 结构字段。
- 与下表历史数字不是同一工具集合：下表是 2026-12-12 的 33 工具基线，之后新增了多个工具，
  不能把 14,703 B 与当前 21,703 B 直接比较；当前以 2026-12-22 第七轮实测为准。
- `update_directives` 测试要求的偏好/撤回/不复述原话/不记进度等关键句全部保留。

## 1. 结论

| 指标 | 精简前 | 精简后 | 变化 |
|---|---:|---:|---:|
| 33 个工具序列化 JSON 字节（含缩进分隔符） | 16,302 B | 14,703 B | **−1,599 B（−9.81%）**（补回派发时机短语后） |
| 工具描述字符 | 2,732 | 2,030 | **−702（−25.70%）** |
| 工具描述字节（UTF-8） | 6,062 B | 4,584 B | **−1,478 B（−24.38%）** |
| 描述估算 token | 1,388 | 1,073 | **−315（−22.70%）** |
| 参数 schema 字节 | 7,685 B | 7,536 B | −149 B（−1.94%） |
| 参数描述字符 | 1,033 | 964 | −69（−6.68%） |
| 整包（33 工具）估算 token | 3,763 | 3,417 | **−346（−9.19%）** |

每轮请求的固定成本因此下降约 **1.6 KB / 0.35k token**；描述文字本身下降了 25.7%，
达到「描述总字符下降 ≥25%」的目标。参数 JSON 的 `required`、`enum`、`minimum`/`maximum`
一律未动，保住了参数语义。

### 口径

- 字节：`openai_tool_spec(spec)` 后用 `json.dumps(..., ensure_ascii=False)`（默认分隔符，
  即实际发给模型的形态）再编码 UTF-8；33 工具数组另算一份。
- token：调用 `backend/budian_harness/context.py` 的 `estimate_tokens`（中文 0.6/字、
  ASCII 1/4，另加 4 的固定开销），不是分词器实测值。
- 测量脚本为一次性脚本，未提交；它直接实例化 `default_registry(ShellManager())`，
  因此统计包含全部 33 个工具，不含按需挂载的 MCP 工具。

## 2. 逐工具变化（仅列有改动的工具）

| 工具 | 描述字符 前→后 | 描述字节 前→后 | spec 字节 前→后 |
|---|---:|---:|---:|
| browser | 541→234 | 909→434 | 1582→1050 |
| spawn_agent | 227→157 | 607→435 | 1125→953 |
| ask_user | 105→75 | 259→179 | 1015→899 |
| update_directives | 214→180 | 484→392 | 984→879 |
| update_plan | 66→40 | 152→78 | 691→593 |
| read_history | 93→76 | 189→142 | 637→590 |
| read_file | 48→37 | 116→83 | 519→483 |
| write_file | 38→31 | 104→85 | 399→377 |
| edit_file | 47→35 | 109→75 | 544→510 |
| list_dir | 46→39 | 92→71 | 368→347 |
| search_history | 52→48 | 122→110 | 420→408 |
| install_skill | 64→36 | 148→80 | 424→341 |
| send_agent_message | 44→26 | 130→76 | 523→469 |
| broadcast_agent_message | 23→18 | 61→46 | 269→254 |
| list_agents | 35→20 | 105→60 | 222→177 |
| set_goal | 34→28 | 76→58 | 263→245 |
| complete_goal | 64→45 | 144→89 | 263→208 |
| block_goal | 96→69 | 244→165 | 470→385 |
| pause_goal | 52→25 | 82→47 | 198→163 |
| start_goal | 45→30 | 69→46 | 185→162 |
| delete_goal | 33→20 | 77→60 | 194→177 |
| edit_goal | 26→24 | 48→44 | 248→244 |
| resume_goal | 26→24 | 46→40 | 163→157 |

六个重点工具（browser / spawn_agent / ask_user / update_directives / update_plan /
read_history）描述合计 1,246 → 762 字符，**−38.8%**。

## 3. 能力 A/B（真实任务）

环境：本机 `127.0.0.1:8793`，`BUDIAN_PROVIDER=router`，模型 `deepseek-v4.1-flash`，
`--effort low`，每个任务在全新临时工作区运行并由脚本执行真实校验（pytest / 断言）。

命令（在 `backend/` 下）：

```bash
python3 scripts/eval_suite.py --base http://127.0.0.1:8793 --effort low --out /tmp/cap-before.json
# 重启后端加载新描述后
python3 scripts/eval_suite.py --base http://127.0.0.1:8793 --effort low --out /tmp/cap-after.json
```

| 任务 | 改动前 verified / 工具调用 / prompt_tokens | 改动后 verified / 工具调用 / prompt_tokens |
|---|---|---|
| fix_add（定位并修 bug） | true / 6 / 32,051 | true / 3 / 23,694 |
| implement_parse（实现 + 写测试） | true / 4 / 26,378 | true / 6 / 45,336 |
| **合计** | **2/2** | **2/2** |

判定：**两次都 2/2 通过，能力未退化**。没有需要回退的描述。

诚实说明：`prompt_tokens` 是整个多轮任务累计的输入 token，受模型轮数、缓存命中影响很大。
`implement_parse` 改动后轮数更多（6 vs 4），累计 prompt_tokens 反而更高；这不能用来否定
schema 的固定节省。收益的可靠证据是第 1 节对同一组 spec 的确定性序列化度量
（每轮少约 1.6 KB / 0.35k 估算 token），而不是单次任务的累计用量。

## 4. 保留的关键约束

精简只删重复表述、示例堆砌和客套话，以下规则逐条保留：

- **browser**：一条 CLI 命令原样透传、原样返回；核心循环 open → snapshot -i → click @e1 →
  再 snapshot 确认；**页面变化或跳转后 @eN 失效，必须重新 snapshot**；首次使用可用
  `browser("skills get core")` 读与 CLI 版本匹配的用法；静态页优先 `web_fetch`，
  交互/登录/截图/渲染结果才用 browser。
- **spawn_agent**：后台启动立即返回；**最多同时 8 个**，完成会通知；适合独立并行工作；
  每个子代理给全目标、上下文、边界与验收标准；**权限按需 read-only/full；写范围不要重叠**；
  派发后主代理继续推进、不空等；简单单文件任务直接做，不为派发而派发。
- **ask_user**：非阻塞；一次可提交多题；每题 0–6 个预设选项（A/B/C）；`allow_custom`
  允许自定义补充；回答在下一轮注入。
- **update_directives**：只维护两条会话记忆，不写入系统提示；**user_instruction ≤750 字、
  session_rules ≤500 字**；`persist_rules=true` 追加到工作区 `AGENTS.md` 并由系统提示承载；
  只在用户明确新要求或发现理解偏差时更新，**不记进度/笔记**。
- **update_plan**：整体替换计划并推送 `plan.updated`；`id` 缺省自动生成 `p1`、`p2`……
- **read_history**：按事件 ID 读原始消息、工具调用或轨迹全文；超长用 `offset/limit`
  分页（`:limit` 默认 200000），返回 `next_offset`。
- **goal 系列**：set 仅在无 active 时创建 draft；edit 限 draft/active；start 为 draft→active；
  complete/block **需同一 run 内二次调用才写入**；block 仅限无法绕开的具体阻塞；
  pause 为 active→paused；resume 为 paused→active；delete 任意状态→deleted 且保留历史事件。
- **files**：read 带行号、支持 offset/limit、可读工作区外；write 已存在则整体覆盖并回
  +/− 行数与实时 diff；edit 精确替换且 `old_string` 必须唯一；list_dir 默认一层并跳过
  `.git`、`node_modules`、`.venv` 等大目录。
- **skill**：只安装工作区内的本地 Skill（.md/.zip）；同名替换；**不联网下载、不执行包内脚本**。
- **agent 消息类**：send 非阻塞、回复后续通知；broadcast 走 @all；list 只列运行中且已完成不可唤醒；
  kill 结束子代理。

## 5. 刻意不动的描述

- **MCP（`mcp_list` / `mcp_call`）**：保持原样。它的索引策略是刻意的——系统提示只保留
  MCP 服务器名字，完整工具清单通过 `mcp_list` 按需加载；调用前必须先取准确工具名与
  参数结构、不要凭印象猜。这个策略本身就是省 token 的关键，描述也不能让人误以为
  schema 已在提示里，因此不改。
- **shell / web / image 工具**：本轮范围外（其它改动方在动 `tools/web.py` 等），且它们的
  描述已较短；不动可避免与并行改动冲突。
- 所有 JSON Schema 结构字段（`required`、`enum`、`minimum`、`maximum`、`maxItems`）
  一律保留。

## 6. 复现与回退

复现统计：用一次性脚本实例化 `default_registry(ShellManager())`，对每个 spec 取
`openai_tool_spec`，分别统计 `json.dumps` 字节、`description` 字符/字节、
`json.dumps(parameters)` 字节，并用 `context.estimate_tokens` 估算 token。

能力回归：按第 3 节命令各跑一次；两次都必须 2/2。若精简后任一任务失败，应回退对应
工具的描述再重测，直到 2/2。本次未触发回退。

回退方式：`git revert` 本次提交即可整体恢复描述文本；本次改动不涉及逻辑、schema 结构或测试。

## 会话交接：原轨迹不进上下文（2026-12-13，已被 2026-12-21 口径补充）

> 2026-12-21 起：压缩点之前的确定性摘要不再携带用户/助手/工具原文或片段，只保留
> trace 指针与状态/元数据；原文永久留在事件库，可用 `read_history` 按 trace 回读。
> 模型重写只接收旧摘要 + 上次压缩点之后的新轨迹 delta，失败时与旧摘要做确定性合并；
> 固定五章节与 `# Session handoff` 头部在截断/合并时保留；无撤回却清空已有
> Constraints 的重写会被拒绝。压缩点之后最近未压缩的轮次仍按原逻辑逐字重放。
> 2026-12-21 晚修正：`<context-reminder>` 恢复严格 append-only——历史旧 reminder
> 保留，末条为权威；仅当冻结块与当前内容完全相等时省略尾部重复。撤回/清空会显式
> 声明 `cleared — supersedes earlier` / `Removed (no longer applies)`；另行按
> persistent 连续区段起点与 12h 对齐刷新 deadline。下段旧「只保留最新一条」描述
> 已被此条取代。详见
> `docs/round3-efficiency-quality-report.md` 与 `tests/test_summary_memory.py`、
> `tests/test_directives.py`、`tests/test_experience_memory.py`、`tests/test_prefix_cache.py`。

以下保留 2026-12-13 阶段的历史描述（其中的“保留最近 4 轮原文”已不再是当前实现）：
旧机制在压缩时保留最近 4 轮原文；当时改为**原轨迹不保留**，重建后的模型上下文由三部分组成：

1. **用户需求** — 用户消息逐字保留（上限 2,600 字符，从最新往回取），带 `[trace:事件ID]`；
2. **助手结论 + 经验** — 最近 12 条助手结论（各 200 字符）与 20 条工具产出片段（各 140 字符），都带 trace；
3. **状态** — 当前目标、计划、文件变更、思考时长、运行事件、被截断结果。

压缩与手动 `/compact` 都写入 `context.compacted` 事件：事件里的 `seq` 就是**重建点**。
之后的请求只重放 `seq` 之后的新轨迹；重建点之前只存在于摘要中。

- 摘要总长度上限 6,000 字符；原始事件永不删除，任何 trace 都可用 `read_history` 读回全文。
- 再次触发压缩时，摘要覆盖全部事件、重建点推进到当时最后一条事件，新轨迹从零开始。
- 阈值判断改为「交接摘要 + 新轨迹」的 token 估算，而不是被压缩掉的整段历史。

对应测试：`tests/test_context.py`、`tests/test_acceptance_compaction.py`、
`tests/test_compaction_quality.py`、`tests/test_compaction_stress.py`、`tests/test_permanent_zone.py`。
