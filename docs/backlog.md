# 长期待办（更新：2026-12-15 晚间 · 最终收口 177d826）

## 2026-12-22 · 第二十八轮 防过度思考提示词社区调研（PR 分支，不合并 main）

- 调研 Linux.do/Reddit/X，记录 GLM 官方“Discuss Before Diverging”
  熔断提示词、Reddit 范围约束与“只做明确要求”漏项反例、X 的
  GOAL/APPROACH/EDGE 骨架与“别把 be concise 写过头”；见
  `docs/research-anti-overthinking-prompts-2026-12-22.md`。
- `prompt_guidance.py` 新增 3 条永久契约：歧义熔断/单轮询问/紧凑推理
  骨架+完整范围；保留 Ultra 原文与既有规则，固定成本 guidance +265 token、
  system +264 token（固定合计 9,894→10,158，+264）。
- 新增 `tests/test_round28_anti_overthinking_prompt.py`，同步预算断言；
  相关定向 **71 passed**。真实模型效果待 eval A/B。

## 2026-12-22 · 第二十七轮 Shell 截断与外置阈值消融（PR 分支，不合并 main）

- 新增 `scripts/shell_threshold_ablation.py` 与
  `docs/shell-threshold-ablation.md`，14 条 shell 语料、6k–160k 尺寸扫描。
- 截断维持 `SHELL_MODEL_VIEW_CHARS=4,000`；外置阈值
  `tool_output_externalize_threshold` 由 **32,768→65,536**：模型 token
  总量 −10.5%，32–64k 保留完整事件；>64k 仍外置，2M 最终保护不变。
- 新增 `tests/test_round27_shell_threshold_decision.py` 锁定决策与 40k/70k
  边界；相关定向 **21 passed**。

## 2026-12-22 · 第二十六轮 系统提示约束无效思考（PR 分支，不合并 main）

- 在 `AGENT_CONTRACT` 的 Reasoning Discipline 追加 5 条硬规则，原有条款与
  Ultra 文案逐字保留：思考不是交付物；下一步明确立即行动；例行/可逆步骤
  不延长深思；不预演工具结果、不复述输入输出、不在思考里草拟回复；无新
  证据不重开已定决策；仅在歧义、风险、失败诊断或会改变实现的权衡上扩展。
- 固定成本：guidance 4,349→4,515 token（17,382→18,045 字符），system
  4,543→4,709（18,142→18,805），固定合计 9,728→9,894（+166 估算 token）。
- 相关提示词/预算/契约/Ultra 指纹测试 114 passed；不跑全量。

## 2026-12-22 · 第二十五轮 深度研究与输出诚实性修复（PR 分支，不合并 main）

- 3 个并行研究子代理完成质量 / token / 可用性调研，共 93 个唯一来源 URL，
  产出 `docs/research-agent-*.md` 三份草稿并整合为
  `docs/agent-quality-token-usability-roadmap.md`。
- 固定成本复测：44 工具 schema **5,185** token，system **4,543**（guidance
  4,349），固定合计 **9,728** 估算 token。
- 用户提供的单会话统计：思考 18.4M（输出约 65%）、工具参数 7.7M、正文
  1.36M（约 4.8%）；shell/top5 工具结果合计 38.8M。后续优先在系统提示加
  无效思考硬规则，并治理工具结果/参数，而不是只砍正文。
- 修复子代理 >20k 输出：事件增加 `output_chars`/`output_truncated`，父通知
  不再谎称完整内容可回读，改为明确只保存前 20k 并提示分段/落盘；
  `tests/test_round25_child_output_honesty.py` 含随机长度属性测试，相关定向
  90 passed。
- 已按用户要求撤销 prompt guidance 的预算压缩改动并恢复原文。

## 2026-12-22 · 第二十四轮 七模块并行模型能力与 token 效率（PR 分支，不合并 main）

7 个读写子代理并行独立模块，全部整合并复验：

- **prompt_guidance**：修复 `effort="ultra"` 缺 Ultra tuning；model/effort/
  transport 注入值去控制字符并限长；effort 空白/大小写/零宽归一；无损去重
  系统指南约 **2.5–2.8% token**（主模式 112 tok、persistent 143 tok），
  AGENT_CONTRACT/Ultra 逐字保留。
- **tool_schema/tool_ir**：修复 Moonshot object enum 输出非法 `"dict"` 类型、
  projection 后 `$ref` 兄弟字段回潮、Gemini bool 被当数字；归一化/from_spec
  strict/Responses flat function 保真；`for_model` 无触发时跳深拷贝投影；
  44 工具 wire bytes 不变，Gemini 投影约快 2.2 倍。
- **web**：畸形搜索载荷不崩溃且包 untrusted；URL 语法校验、非 JSON 异常统一
  SearchError；MAX_BYTES 边界修正；搜索结果按完整块截断到 50k 并按 URL
  稳定去重；26 条离线测试。
- **summary_memory/compression**：`_clip_middle` 严格不超预算；模板解析跳过
  code fence 并处理 CRLF/未闭合 fence；超大 preamble 不挤掉必需 section；
  重复 `Accept-Encoding` 正确协商 gzip；17 条测试。
- **media/image**：`read_image` 完整解码校验尺寸/帧数/像素上限，伪图片与
  解码炸弹不再成功落盘；`encode_image_data_url` 限制读取 max_bytes+1 并拒绝
  非普通文件；18 条测试。图片 token 仍按路径估算（runtime 侧残留）。
- **shell**：tail 截断保留 UTF-8 边界不产生 U+FFFD；超时 dropped_bytes 真实；
  非法参数不崩溃、不执行；`shell_read` 暴露 truncated/incomplete 与下一页
  offset；8 条测试。
- **agents/assignments**：工具边界拒绝 JSON null/空白/非法枚举；`kill_agent`
  未找到标错；assignment `workspace_mode`/`worktree_id`/限额原子校验并拒绝
  NaN/Inf/bool；并发与状态机属性测试共 75 条。
- 整合定向（7 个新文件 + 核心回归）**529 passed in 102.20s**；只做定向验证，
  未改 UI、未合并 main。

## 2026-12-22 · 第二十三轮 六模块并行后续审计（PR 分支，不合并 main）

6 个读写子代理并行独立模块，全部整合并由主代理复验：

- **store**：`search_events` 对 `%`/`_`/`\` 做 LIKE 转义，查询按字面匹配；
  `terminal_run_event` 改为四种终态类型各自走 `(session_id,type)` 索引
  `rowid DESC` 首个命中，稀疏会话（12000 非终态事件）17.18ms→0.125ms。
- **history 工具**：`trace:trc_*` 只解析 `data.trace_id` 精确拥有者（防引用
  诱饵误命中）；`limit`/`offset` 非数字/越界不再崩溃并按 schema 截断；
  `event_id` 类型校验；搜索预览折叠 `\r`/`\t`/ESC/U+2028 等控制字符防伪造行。
- **runtime/context**：旧 `context.compacted` 标记缺 `replay_after_seq` 时
  从标记自身 seq 回放（不再回退 0 重摘要历史），显式 0 保留；历史裁剪改用
  硬边界 `_clip_bounded_envelope`，模型可见内容严格 <= limit 且尽量保留
  成对 untrusted 标记与截断提示。
- **providers**：OpenAI Chat SSE error 事件按 429/5xx/错误类型分类可重试
  （显式 retryable 优先）；Chat/Responses/Anthropic 的 `tool_choice` 不再因
  `tool_ir` 或旧 tools 分支丢失，Anthropic 映射 auto/none/any/tool。
- **文件工具**：同目录临时文件 + fsync + `os.replace` 原子写，失败不截断
  原文件并保留普通权限位（FIFO/设备等特殊节点保持原地写）；`list_dir`
  1000 行即停并输出明确截断提示，恰好 1000 行不提示。
- **skills**：`get_skill()` 支持按列表显示名反查实际目录，同时保留目录 slug
  别名和 fast path；外部目录名与 frontmatter 名不同时也能取到技能。
- 整合定向测试（6 个新文件 + 关联回归）**333 passed in 167.62s**；追加
  FIFO 守门后文件相关 **16 passed**；只跑定向、未改 UI、未合并 main。

## 2026-12-22 · 第二十二轮 五模块并行审计（PR 分支，不合并 main）

5 个读写子代理并行审计独立模块，全部改动已由主代理整合并复跑定向：

- **存储查询（store.py）**：`events_of_type`/`latest_events` 从
  `ORDER BY seq DESC` 改为 `rowid DESC`。同一会话 append-only 且 seq 递增，
  rowid 顺序与 seq 一致；SQLite 改走 `(session_id,type)` 索引，稀有/不存在
  类型不再倒扫全会话。50k 事件会话实测 `goal.updated` 31.9ms→0.045ms
  （查询计划无 TEMP B-TREE），相关 5 组随机/并发不变量测试通过。
- **runtime 压缩口径（runtime.py）**：手动 `/compact` 与自动 refine 的
  `after_tokens` 改用与发送历史一致的 bounded tool 投影（补齐
  `include_tool_meta`）；压缩阈值估算纳入 `reasoning_content`、`tool_calls`、
  `provider_state` 等真正重放字段，修复 200k 工具结果下误报 `no_gain`、
  以及字段泄漏/低估问题。
- **Provider（anthropic_messages.py）**：Anthropic 流 EOF 不再仅凭“已经输出
  过文本”误判正常完成；无 `message_stop/[DONE]` 且无 `stop_reason` 时抛
  可重试错误。`stop_reason` 兼容 EOF 路径补发 `provider_state`，保留 thinking
  signature/tool_use 重放状态。
- **文件工具（tools/files.py）**：写入/编辑先 UTF-8 预编码，失败返回错误且
  原文件字节不变（此前 lone surrogate 会先截断文件）；修复混合换行拼接
  吞掉换行的问题，失败批量编辑仍保持字节级原子。
- **技能检测（skills.py）**：`skill_names()` 改为逐个走 stamp 缓存校验，
  外部破坏或修复 `SKILL.md` 后与 `list_skills()` 一致，不再返回陈旧名称。
- 每个修复均新增确定性 + 随机/属性回归；5 个新测试文件 + 关联回归整合
  **237 passed in 71.62s**；只做定向验证，未改 UI，未合并 main。

## 2026-12-22 · 第二十一轮 缓存端点门控与历史 seq 查询去重（PR 分支，不合并 main）

- **兼容性修复**：Anthropic `cache_control` 默认只对官方 Anthropic
  (`*.anthropic.com`) 与 OpenCode Go (`*.opencode.ai`) 启用；MiniMax 等其它
  Anthropic 兼容端点默认保持旧字符串 system 形状，避免不认识新字段的网关
  拒收请求；仍可用 `prompt_caching=True/False` 显式覆盖，畸形 base_url 安全
  降级为关闭。
- **历史查询去重**：`_history_messages` 保存缓存时复用本次调用已读的
  `latest_seq`（压缩时更新为写入的 `context.compacted` seq），非压缩路径每次
  历史读取少一次 `last_event_seq` SQLite 连接/查询；缓存 seq 与存储保持
  一致，下一轮新事件仍正确失效。
- **验证**：新增 `test_round21_prompt_cache_scope_and_history_seq.py`
  （端点门控/显式覆盖/畸形 URL、随机 12 组历史缓存 seq 不变量、逐次 seq
  查询计数）；连同 provider/历史/压缩定向 **64 passed in 26.22s**；未跑全量。

## 2026-12-22 · 第二十轮 模型能力与 token 效率（公开调研 + 缓存/错误恢复）

- 派子代理完成 **96 条**公开检索并沉淀
  `docs/research-model-capability-token-efficiency.md`：优先保证
  prompt/前缀缓存稳定；旧观察 masking 比 LLM 摘要更稳；工具披露/模型路由
  需真实模型 A/B，未贸然启用。
- **Anthropic 前缀缓存**：`AnthropicMessagesProvider` 对已知官方/OpenCode Go
  端点默认把合并后的 system
  作为 text 块并加单个 `cache_control: {"type":"ephemeral"}`，按官方
  `tools → system → messages` 顺序同时缓存工具 schema 与 system（合计约
  9.6k 估算 token；消息/工具形状不变）；无 system 不添加空块，保留
  `prompt_caching=False` 兼容开关。
- **工具失败恢复提示**：未知工具给出最多 3 个近似工具名；非法 JSON 参数
  错误包含工具名、未执行说明与修正指引。
- **验证**：新增 `test_round20_prompt_cache_and_tool_errors.py`；连同
  provider/tool/router 契约定向 **115 passed in 27.32s**，固定成本/前缀缓存
  回归 **8 passed in 4.35s**；未跑全量，未改 UI，未合并 main。

## 2026-12-22 · 第十九轮 压缩阈值按投影内容估算（PR 分支，不合并 main）

- **修复 bug**：有交接摘要时，自动压缩阈值仍用 `provider_messages_since` 的
  工具结果原文估算（100k 字符 ≈25k token），而实际发送历史已投影为 ≤4k；
  实测首次压缩后每追加一条小事件都会再次追加 `context.compacted`
  （5 轮出现 5 个标记）。
- **修复**：抽出 `_project_history_content`，`_history_messages` 与摘要阈值
  共用同一投影（含 `trace_id`/shell 元数据/`clip_limit`）；摘要分支按模型
  可见内容估算 token。首次无摘要的触发仍用原始事件 token 统计（保守口径，
  不改变既有验收阈值语义）；压缩后不再因原文被重复触发。
- **验证**：新增 `test_round19_compaction_projection.py`：100k 工具结果后
  连续 6 次追加小事件只保留首次压缩；12 组随机大结果/上下文限制下追加
  8 次小事件不重复压缩；连同自动压缩验收、压缩压力与历史回归共
  **28 passed in 10.29s**。只做定向验证。

## 2026-12-22 · 第十八轮 图片边界增量定位（PR 分支，不合并 main）

- **优化**：`_history_messages` 此前每次缓存未命中都全量扫描历史找第一张
  user 图片，再单独做一次身份前缀复用扫描。现合并为一次身份前缀匹配，并在
  `_history_cache` 保存 `image_boundary`；后续仅扫描新增/分歧尾部即可确定
  第一张图片位置。图片边界仍禁止复用，图片文件在新事件到来时重新读取。
- **验证**：新增 `test_round18_image_boundary_cache.py`，覆盖无图片→普通尾部
  →首次图片→图片后追加的边界变化、图片不可用提示，以及 40 步随机事件
  （user/assistant/reminder/image/tool）下缓存边界等于独立扫描、带缓存输出
  与清空缓存全量重建相等；相关定向 **30 passed in 13.00s**。只做定向验证。

## 2026-12-22 · 第十七轮 历史缓存键补齐设置不变量（PR 分支，不合并 main）

- **修复 bug**：`_history_messages` 早退缓存键此前只看 seq/model/summary/
  context limit；`tool_output_limit` 或 `compact_threshold` 改变但事件未变时
  会复用旧投影。现两者进入缓存键并随缓存写入。
- **行为**：裁剪设置变化会触发重新投影（前缀复用也校验 clip_limit，重映射）；
  阈值变化缓存必须重建判断元数据，但消息转换可安全复用前缀（转换不依赖阈值），
  所以 `_message_from_history` 计数可为 0 属正确优化；`_latest_compaction`
  在设置变更后的首次调用必须执行，随后相同键命中缓存。
- **验证**：新增 `test_round17_history_cache_invariants.py`：裁剪变化无新事件
  时长度下降且出现截断提示、阈值变化元数据更新、30 次随机设置变更后每次
  缓存失效并再次命中、缓存字段与当前设置一致；相关定向 **28 passed in
  11.13s**。按用户要求只做定向验证，不重跑全量。

## 2026-12-22 · 第十六轮 tool_call 配对修复快路径（PR 分支，不合并 main）

- **repair_tool_call_pairs**：普通消息段改为切片 `extend` 批量复制，仅含
  tool_calls 的 assistant 段做配对与占位补齐；保留原占位文案、重复/缺失
  call id 的处理与输入不变性。同一环境微基准：630 条纯对话消息单次修复
  约 0.18ms → 0.13ms（仅单函数，不代表端到端）。
- **`_provider_history`**：缓存 `has_tool_calls`；普通历史合并时若从未出现
  assistant tool_calls，直接返回合并列表、跳过全量 repair。首次出现
  tool_calls 后标记为真并保持 repair；旧缓存缺少标记时对合并历史重算一次。
- **验证**：新增 `test_round16_repair_tool_pairs.py`，500 组随机消息与旧参考
  实现逐项等价、输入不突变、占位/畸形调用边界、100 对普通历史 repair 调用
  计数为 0 直到出现 tool_calls、40 步随机事件 `_provider_history` 与
  `store.provider_messages` 全量一致；相关定向 **30 passed in 14.19s**。
  按用户要求只做定向验证，不重跑全量。

## 2026-12-22 · 第十五轮 历史消息前缀缓存（PR 分支，不合并 main）

- **实现**：`_history_messages` 在既有缓存未命中（有新事件）时，仅当 provider
  历史是已修复列表的身份保持前缀扩展、`tool_output_limit` 未变、且前缀不含
  图片条目时，复用旧的 `Message` 列表前缀，只映射新增尾部；其余情况全量重建。
  孤立 tool_call 占位被真实结果替换、clip 设置变化与图片边界都会正确失效。
- **确定性验证**：200 条既有消息后追加 1 条事件，`_message_from_history`
  映射调用从 200 降为 1；新增 `test_round15_history_prefix_cache.py` 覆盖缓存
  命中、clip 变更全量重建、孤立占位替换、图片边界刷新与 30 步随机事件序列
  与清空缓存全量重建逐条等价。相关定向 **29 passed in 13.81s**；设备墙钟受
  频率/调度波动大，不据此宣称端到端加速倍数。

## 2026-12-22 · 第十四轮 普通历史路径 4k 投影修复（PR 分支，不合并 main）

- **修复 bug**：普通非压缩历史经 `_provider_history` 时丢失 trace/shell 元数据，
  `_history_messages` 仅按 50k 截断，第十二轮的 4k 跨轮视图只在压缩/当前轮
  生效。现通过 `include_tool_meta=True` 在 runtime 内部保留大结果元数据，
  并复用 `_project_tool_result_content` 生成 ≤4k 视图；公开 provider 消息
  结构保持不变，小结果与旧事件兼容，事件全文不变。
- **属性/回归**：新增 `test_round14_history_projection.py`（非 shell/shell
  端到端、当前轮一致、公开接口形状、小结果、25 组随机大结果不变量）；
  相关定向 **69 passed in 20.46s**；全量补跑 **1980 passed in 981.90s
  (0:16:21)，EXIT 0**。

## 2026-12-22 · 第十三轮 历史重建快路径（PR 分支，不合并 main）

- **去重**：`_provider_history` 已做 `repair_tool_call_pairs`，`_history_messages`
  此前又全量扫描一次。现记录已修复状态并跳过第二次扫描，孤立 tool_call 仍
  正确补 `[interrupted: no tool result was recorded]`；压缩/摘要分支保持修复。
- **减少复制**：`_message_from_history` 支持直接传 content，历史映射循环不再对
  每条消息 `{**item, "content": content}` 复制整字典；`tool_output_limit`
  提到循环外只读一次。
- **本地合成基准**（300 对 user/assistant、630 条消息、每次追加 1 条事件
  后重建，本机单进程）：单步重建平均 **9.6ms→约 3.0ms（约 −69%）**，冷启动
  **77.8ms→约 48ms**；仅代表此合成负载，不代表供应商/真实端到端延迟。
- **回归**：新增 `test_round13_history_speed.py`（单次修复调用计数 + 孤立配对
  仍补齐 + 300 组 content 覆盖等价性属性）；相关定向 **38 passed in 49.89s**；
  全量补跑 **1976 passed in 832.66s (0:13:52)，EXIT 0**。

## 2026-12-22 · 第十二轮 通用工具模型视图与属性不变量（PR 分支，不合并 main）

- **实现**：非外置的通用工具结果 >4,000 字符时，当前轮与跨轮投影统一使用
  头尾保留的 `compact_tool_model_view`（≤4,000、含 `read_history` 指针）；
  ≤4,000 原样，>32,768 保持外置；完整事件、`content_chars`、存储截断标记
  不变。存储截断时当前轮/历史都从持久化内容投影，避免前后不一致。
- **属性测试**：新增 1,000 组种子随机输入不变量测试（长度上界、全文指针、
  截断标记、shell 路径）及 8k/12k/20k 指标（−49.9%/−66.6%/−79.9% token）。
- **验证**：相关定向 **77 passed in 27.29s**；全量补跑 **1974 passed in
  1051.86s (0:17:31)，EXIT 0**。

## 2026-12-22 · 第十一轮 `repo_map` 嵌套符号与失败报告行为规则（同一 PR 分支，不合并 main）

- **`repo_map` 能力**：有界（最多 2 层）展开嵌套类/函数与被包含的局部定义，
  保留缩进、签名、类 bases/keywords、无函数体泄漏、确定性、`max_tokens`
  硬预算与不可读/语法错误跳过；不扩大工具 schema。新增嵌套深度测试。
- **guidance 行为**：新增失败/修复回复须含 impact、recovery/fix、verification、
  current status；压缩同义重复句抵消字数，维持 medium/child/persistent 的
  字符与 token 预算。固定成本基线（44 工具 schema 22,196 B / 5,185 token；
  guidance 17,828 字符 / 4,461 token）与 schema 方案评估写入 token 预算文档。
- **验证**：固定成本/guidance/repo_map 定向 **72 passed in 10.96s**；
  补跑全量 **1970 passed in 923.78s (0:15:23)，EXIT 0**；未合并 main。

## 2026-12-22 · 第十轮 Shell 模型视图与 75% 压缩阈值（同一 PR 分支，不合并 main）

- **Shell 模型视图**：对 >4,000 字符且未外置的 shell 结果，模型返回与跨轮
  历史投影均使用严格有界的 4,000 字符视图；完整 `tool.result.content` 保留
  在事件库/外置文件，`shell_meta` 只存小元数据，不复制视图。保留命令、状态、
  退出码、耗时、截断/不完整 flags、错误尾部、后台 `shell_read` 说明和
  `read_history` 回读指针；多行命令按真实 `output_offset` 切分，存储截断时
  退化裁剪并显式标注。12k 输出估算 token 3,015→1,003（−66.7%），20k 输出
  5,015→1,004（−80.0%），≤4k 不变。
- **75% 压缩阈值**：`Settings.compact_threshold` 及 `compact_events` /
  `session_stats` 默认 0.85→0.75；环境变量与显式参数仍可覆盖；`/context`、
  README、交付清单和验收测试同步。提前 10% 触发是余量权衡，不宣称总 token
  必然下降。
- **验证**：新增 `backend/tests/test_round10_context_efficiency.py`（3 条）；
  定向 30 passed，跨模块 101 passed；全量跑到约 62% 后按用户“先看结果”
  要求中止（未声称全量通过）。未改 UI，未合并 main。
  详见 `docs/token-budget.md` 第十轮与 `docs/round3-efficiency-quality-report.md`
  第 13 节。

## 2026-12-22 · 第九轮 `edit_file` 原子批量编辑能力（同一 PR 分支，不合并 main）

- **能力**：`edit_file` 新增可选 `edits`（1–50 条）顺序批量替换；每条按当前
  演化文本精确匹配（可 `replace_all`），全部在内存完成后一次写盘；任一校验或
  匹配失败返回第几条失败原因且文件字节完全不变；保留原单次参数、错误文本、
  返回与 `file_change` 结构（批量附加 `edits` 数量），CRLF/CR-only/混合换行
  的未触及字节保持原样。此举回应“不要为了省而省，要有能力提升”。
- **固定成本（如实）**：44 工具 schema **21,703→22,196 B（+493，+2.27%）**，
  估算 token **5,072→5,185（+113，+2.23%）**；这是主动能力投入，不宣称 token
  节省。`tests/test_round7_efficiency.py` 预算阈值据此显式更新为 22,300 B /
  5,220 token。
- **验证**：新增 `backend/tests/test_round9_capability.py`（5 条：schema 可选
  扩展、顺序+replace_all+单 diff、缺失/歧义原子回滚、CRLF 字节保持、非法输入/
  模式冲突拒绝）；定向 28 passed；全量 `python3 -m pytest tests -q -p no:cacheprovider`
  → **1965 passed in 791.55s (0:13:11)，EXIT 0**（上轮 1960 + 5 条新增）；
  `compileall`、`git diff --check`、无 UI 文件变化、未合并 main。
- 详见 `docs/round3-efficiency-quality-report.md` 第 12 节与
  `docs/token-budget.md` 第九轮。

## 2026-12-22 · 第八轮固定 guidance 提示去重（同一 PR 分支，不合并 main）

- **固定 guidance 压缩**：`prompt_guidance.py` 去重并紧句 6 个非逐字块与 7 档
  调优文本；`AGENT_CONTRACT`（9,003 字符）、`ULTRA_MODE_TUNING`（SHA-256 指纹）、
  `REPORTING` 报告格式及 persistent 全文保持不动，所有规则/测试标记保留。
- **实测**：`build_guidance` medium **18,687→17,784 字符（−4.83%）**、
  **4,675→4,450 估算 token（−4.81%）**；完整 system medium
  **19,447→18,544 字符 / 4,869→4,643 token（−4.64%）**；high −4.75%、
  子代理 high −3.61%、persistent −3.91%；工具 schema 仍 21,703 B / 5,072 token。
- **未纳入实验**：`_write_checkpoint` 单语句 UPSERT/UPDATE RETURNING 变体因
  纯语句 CPU 回退（5,000 次约 217→254–263 ms）已回退，不留负优化。
- **验证**：新增 `backend/tests/test_round8_efficiency.py`（预算+保留语义/
  唯一注入）；定向 prompt/system 相关 71 passed（修复自身新断言大小写后）。
  全量 `python3 -m pytest tests -q -p no:cacheprovider` → **1960 passed in
  936.98s (0:15:36)，EXIT 0**（上轮 1959 + 1 条新增）；`compileall`、
  `git diff --check`、无 UI 文件变化、未合并 main。
- 详见 `docs/round3-efficiency-quality-report.md` 第 11 节与
  `docs/token-budget.md` 第八轮。

## 2026-12-22 · 第七轮 token 与事件查询优化（同一 PR 分支，不合并 main）

- **固定工具 schema 压缩**：17 个工具模块的 141 段描述等义收紧，参数名/
  required/enum/min/max/功能/安全策略均不变；去 description 后 44 工具 schema
  与 base 逐字节一致。KPI 口径 schema **23,229 → 21,703 B（−6.57%）**，
  估算 token **5,383 → 5,072（−5.78%）**，描述字节 **10,096 → 8,585（−14.97%）**。
- **最新事件批量查询**：`EventStore.latest_events` 单连接批量查询；`_execute`
  每步 goal/directives/experience 由 3 次查询合并为 1 次。10 步 run 的 latest
  DB 连接 **36 → 14**；3 类型微基准 **0.1498 → 0.0845 ms**。配对 KPI 均值
  skills0 −5.2%、skills20 −10.0%（噪声大，仅观测）。
- **验证**：新增 `test_round7_efficiency.py`（2 条）；定向 212 + 168 + 39 passed；
  全量 `python3 -m pytest tests -q -p no:cacheprovider` → **1959 passed in
  857.03s (0:14:17)，EXIT 0**（上轮 1957 + 2 条新增）；`compileall`、
  `git diff --check` 通过；无 UI 文件变化，未合并 main。
- 详见 `docs/round3-efficiency-quality-report.md` 第 10 节与
  `docs/token-budget.md`。

## 2026-12-22 · 第六轮效率优化（同一 PR 分支，不合并 main）

- **空队列只读探测**：SQLite `pop_next` 先只读查询，无消息时不再开启
  `BEGIN IMMEDIATE` 写事务；命中后在写锁内复核并条件更新，并发只领取一次。
- **惰性 session 与 agent 根路径缓存**：`_deliver_queued_midrun` 空队列时不再
  查询 session；`_agents_root` 复用首次查询；`_agents_root_id` 缓存不可变根 id
  供 `list_agents`/`_agent_roster`/`_session_family` 使用；已解析 workspace
  `Path` 在 `_workspace_path(resolved=True)` 直接复用。
- **实测**：10 步脚本 `get_session` 调用 **36→5**（3 次一致）；空队列
  `pop_next` 中位典型约 0.08ms→0.014–0.048ms；`_workspace_path(resolved=True)`
  约 6.2µs→0.36µs。10-run KPI 均值 skills0 约 −2.1%、skills20 约 −7.3%，
  设备噪声大仅作观测；schema 不变。
- **验证**：定向 53 + 60 passed；新增 `test_round6_efficiency.py`（4 条）；
  全量 `python3 -m pytest tests -q -p no:cacheprovider` → **1957 passed in
  770.59s (0:12:50)，EXIT 0**（上轮 1953 + 4 条新增）；`compileall`、
  `git diff --check` 通过；无 UI 文件变动，未合并 main。
- 详见 `docs/round3-efficiency-quality-report.md` 第 9 节。

## 2026-12-22 · 第五轮效率优化（同一 PR 分支，不合并 main）

- **系统提示按 run 冻结复用**：同一 run 后续工具步不再重复 stat AGENTS.md / 读取
  custom instructions / basic settings；缓存键含 model/effort/transport_effort/
  language/agent_name，run 结束、重建或中途切换模型/档位/语言时刷新；跨 run 修改
  AGENTS.md / 自定义指令仍在下一 run 生效，中途修改冻结至下一 run。
- **full 模式权限快路径**：plan-mode 硬闸提前；full 且无同会话工具 deny 规则时，
  非 read_file 工具跳过 scope 构建（新增轻量 `has_any_rule` 查询）；deny 规则仍精确
  匹配并拒绝，read_file 保留 scope 复用预解析路径。
- **KPI**：同机交替配对（每组 3 次）10 步 runtime skills=0 均值 295.28→238.68 ms
  （约 −19.2%），skills=20 均值 268.09→219.47 ms（约 −18.1%）；设备噪声明显，只报
  配对均值；工具数与 schema 不变。
- **验证**：定向回归 133 passed；语言切换修复后 14 passed；全量
  `python3 -m pytest tests -q -p no:cacheprovider` → **1953 passed in 776.50s
  (0:12:56)，EXIT 0**（上轮 1949 + 4 条新增）；`compileall`、`git diff --check`
  通过；无 UI 文件变动，未合并 main。
- 详见 `docs/round3-efficiency-quality-report.md` 第 8 节。

## 2026-12-22 · 第四轮效率/质量优化（分支 feat/efficiency-quality-round2-1221）

- 新增只读 AST 符号地图 `repo_map`（44 个工具）：有界 token 输出、无函数体、
  不跟随符号链接/依赖目录/数据目录；接入只读工具集、权限路径集与 ACP 分类。
- `eval_suite` / `behavior_eval` 指标修正：终态 usage 权威、步级 `(run_id, step)`
  去重、显式 0/显式 total 语义、mock 排除、缓存命中率由聚合 token 计算、`per_run`
  与行为评估每例 token/缓存/轮次/耗时字段及 `--compare` 指标。
- 嵌套子代理并发门控：根会话整个团队共享 `max_subagents` 并发预算（含运行中 run
  与预占 `agent_status=running`），不同根团队互不阻塞；无 UI 修改。
- 验证：定向合并 215 passed、补测 133 passed；最终全量 **1949 passed in 830.19s，
  EXIT 0**；`compileall`、`git diff --check` 通过。
- 详见 `docs/round3-efficiency-quality-report.md` 第 7 节与 `docs/eval-suite.md`。

## 2026-12-21 · 第二轮效率/质量优化（分支 feat/efficiency-quality-round2-1221）

- 本分支基于 main `1131bef`，只开 PR，不合并 main。
- 已完成并附回归测试：路径/权限解析复用、`read_file` 分页与 `build_diff`
  单次 diff、系统提示/AGENTS.md 缓存与 stat 失效、`SkillManager.skill_names`
  轻量技能变更检测、`save_checkpoint` 单事务、后端可选 WS 批量回放协议
  （`batch=1`；Web UI 未修改，仍走逐条协议）。
- 最终全量：**1887 passed in 832.32s，EXIT 0**（基线 1875 passed / 930.70s）。
- 实测：脚本化 10 步 Runtime 约 584–745ms → 271–318ms（约 2.2×）；
  5.16MB `read_file` 分页 34–37ms → 13–25ms；20 技能枚举 8.07ms → 1.42ms；
  2101 事件 WS 回放 5.3–6.6s / 2102 帧 → 218–304ms / 12 帧。
- 详细口径、正确性验证与局限见 `docs/round2-efficiency-report.md`。
- 第三轮已继续完成（同一 PR 分支，不合并 main）：子代理输出信任分层（B8）、
  压缩摘要不再重复倾倒助手大 metadata、事件 + checkpoint/最后一条工具结果与
  after_tool checkpoint 原子合并、版本读取指纹缓存、等长唯一行原位替换 diff 快速路径。
  **Web UI 未修改**：此前 `dist/api-bridge.js` 的批量协议桥接已回退到 main，
  分支相对 main 无任何 UI 文件差异；`batch=1` 仅保留为后端可选协议。
  最终全量：**1902 passed in 888.45s (0:14:48)，EXIT 0**。
  详细数据、安全边界与未实现项（B7/B9/schema 渐进披露）见
  `docs/round3-efficiency-quality-report.md`。

上一轮暂停点（2026-12-13 16:47）的视觉审计项已清掉一批，本文件按「已完成 / 待确认 / 未动」重排。
每条都带证据位置或复验方式；恢复时先读本文件，再决定先做哪一批。

## 最终交付（2026-12-15 晚间 · 代码候选 177d826）

> 代码候选：`177d826`（集成 HEAD；已包含 `2d3ca60` 及本轮三项修复/审计测试）；最终交付树还包含
> 最终文档刷新，以及 `docs/ui-qa/final-qa-report.md` 与 `final-verify/` 的 52 张 QA 截图。最终 main
> 提交为父 `9a6d799` 的单提交（无 merge 历史，不 push）；本文件是该提交的一部分，故不自引用提交 hash。
> 已验证：`177d826` 全量 **1022 passed / 531.86s**（墙钟 558s；0 failed / 0 error / 0 skipped；
> 仅 1 条 pytest-asyncio 配置弃用 warning）；最终 QA 390/1440 × light/dark 四组 **23/23**；
> 自定义 390/1280 视觉与交互全部通过；trace 语义/回放 135+21 passed。
> 用户已授权最终提交后安全重启 8787；重启由根代理在最终提交后执行并校验，结果见交付说明。

### 1. 已合入本轮的关闭项

- `d48d2ca`（合并 `873a38b`）：QA harness 的 `composer border` 改读 CSSOM 中匹配
  `#app .composer` 的声明（含 `@media` 规则与长属性优先级），computed 只保留作对照；
  补正反例与 evaluate 测试，并记录 `docs/ui-qa/border-check-report.md`（报告基于 `27f86a8`）。
  **关闭 QA harness 0.5 误报。**
- `ad009e3`（合并 `177d826`）：`#modelControl` 圆角由 8px 改为 `--zd-radius-xs`（6px），
  补 `test_ui_composer_picker_zcode.py` 断言；`test_css_contract.py` 的发送键断言收紧到 28px。
  **关闭 zcomp 圆角。**
- `f7fd58c`（合并 `00fc2d2`）：补 3 条审计回归——Runtime 存活时弱事件监听不被回收、共享
  store 丢弃已失效 runtime 监听但保留活跃实例、最后一个订阅者断开后重连由 store 重新预热
  水位；其中 2 条在 `test_backend_audit_regressions.py`，1 条在 `test_ws_multi_subscriber.py`。
  **关闭审计测试待补。**
- 以上基于 `2d3ca60`；该候选已含 zchrome `538b443`、trace `0a989c2`、backend queue `32566bb`、
  QA 报告 `d65d0bb`、水位复审 `a6c4c4a` 与 docs `9da3fd8`，详细记录见下一节。

### 2. 收尾状态

1. **头部标题栏（P1）**：最终树未合入，仍保留 48px 可见 `.topbar` 与标题；相关改动保留在
   `ui-fix-header-zcode` 分支/工作树，作为后续 P1 余项。为保留最终复跑与返工缓冲，本次交付采用
   已通过全量与四组 QA 的 `177d826` 代码树；该 P1 不影响已验收的对话/状态/输入区。
2. **最终全量 / 最终视觉 / 部署 / 重启**：全量 1022 passed、QA 四组 23/23 已完成（见上方）。
   最终 main 单提交（父 `9a6d799`）与 8787 安全重启由根代理在交付时执行并校验，结果见交付说明。

## 上一阶段（2026-12-15 深夜二轮 · 2d3ca60）

> 历史快照：zcomp 圆角与 QA harness 0.5 误报已由 177d826 合入关闭；头部 P1 与最终收尾
> 见顶部“最终候选”。

> 当时候选：`2d3ca60`（含本轮 `538b443`、`0a989c2`、`32566bb`、`d65d0bb`、
> `0c00e15`、上一版 docs `9da3fd8`；更早的 `f4207cb` 记录见下一节）。
> 阶段性独立验证：sub-review 在 `0c00e15` 跑出全量 **1007 passed**，干净基线部署预演通过。
> `0c00e15` 早于 2d3ca60 后续合入的 docs / QA 报告 / trace / queue / zchrome，不能当作
> 当前候选的最终全量/部署结果。**最终全量、部署与重启决策由根代理收尾**；本文不写未复核的最终数字。

### 1. 本轮合并清单（f4207cb → 2d3ca60）

- `9da3fd8`（合并 `27f86a8`）：刷新本文件与 `docs/delivery-checklist.md` 到 f4207cb 合并状态
  （即下一节保存的历史版本）。
- `a6c4c4a`（合并 `0c00e15`）：水位复审补两条直写路径回归——`PUT /api/sessions/{id}/directives`
  与 `ScheduleRunner` 直接落库 `schedule.fired` 后，transient 水位都能推进。sub-review 以
  `0c00e15` 做了 1007 passed 与干净基线部署预演。
- `d65d0bb`（合并 `1d5a549`）：独立 QA 复核输入区/菜单合并，新增
  `docs/ui-qa/visual-verify-report.md`、`visual_verify.py`、metrics 与截图；被测版本是
  `6b4ba94`（59e9c9d + 64b49a2），不是当前 2d3ca60。
- `0a989c2`（合并 `36a47a2`）：修复历史回放里 reasoning / tool 与 assistant 正文的先后顺序：
  在 assistant 消息中持久化 `reasoning_after_text` / `tool_calls_after_text`，前端按记录重放；
  `test_runtime_extra.py` 新增 2 条，`test_ui_conversation_zcode.py` 同步顺序契约。关闭上一阶段
  “分段语义”的顺序缺口。
- `32566bb`（合并 `5fcf8c9`）：修复超预算单事件丢弃后 WS sender 永久阻塞——队列为空时压入
  `OVERFLOW_WAKEUP` 哨兵，sender 见到 `dropped_events > 0` 以 1013 结束且不外发哨兵；
  `test_ws_budget.py` 新增 2 条（含 WS 端到端 1013），更新原断言。关闭上一阶段“后端队列修复”。
- `538b443`（合并 `2d3ca60`）：zchrome 状态层——状态胶囊/状态面板从 48px 顶栏移到 composer
  上方，顶栏不再放 `top-task` / `statusPreview`，完成后仍可打开状态面板；状态行合并 reasoning
  token 并保留 elapsed。新增 `test_ui_composer_status_zcode.py` 5 条，更新 CSS / home /
  composer / parity 契约。关闭上一阶段“zchrome 状态”部分；标题栏本身仍是 P1 决策。

### 2. 上一阶段待补的闭合情况

- zchrome 头部/状态：状态层已合入；**头部 / 48px 可见标题栏仍未处理**，见下节。
- 后端队列修复：`32566bb` 已合入。
- 水位复审：`a6c4c4a` 已合入；sub-review 在 `0c00e15` 有 1007 passed / 干净基线部署预演记录。
- 分段语义：`0a989c2` 已关闭历史回放顺序缺口，本候选不再单列。
- 最终全量/部署：历史上尚未收尾；最终结果见顶部“最终交付”。

### 3. 当时未关闭项

- **zchrome P1 标题栏**：ZCode 无 48px 可见会话标题栏；当时 Harness 仍保留 48px `.topbar`
  与标题，属宿主壳层差异。**最终未合入**（见顶部“收尾状态”）。
- **最终全量/部署/重启决策**：最终结果见顶部“最终交付”。

## 更早阶段（2026-12-15 晚间至深夜 · f4207cb 合并收口）

> 历史快照：保留 f4207cb 阶段的合并清单与原待补；其中状态层、后端队列、水位复审与
> 分段语义已由后续候选关闭，当前状态见顶部“最终候选”。

> 集成基线：`f4207cb`（含 `7ca9ed4`、`b36be56`、`64b49a2`、`fe270df`、`60ccd11` 等）。
> 视觉线主要改动已合入；剩余待补收敛到本节第 8 条。
> 测试：上一阶段 `59e9c9d` 曾实测 **993 passed / 7:00**（审计 5 条前 988），仅作历史快照，
> 不代表当前合并结果。**最终全量与部署数字由根代理收尾**；本轮不写未复核的最终数字。

### 1. ZCode 对话页源码级复刻（首页 / 对话 / 输入区）

- **范围**：按 ZCode 源码（截图只作证据）复刻首页、对话页、输入区和模型选择器；用户气泡、
  过程/正文槽位、动作行、composer 外壳、工具栏、模型菜单等按源码规格重做。
- **已合入 f4207cb**：
  - 首页：`6ca854f`（合并 `d74c831`）落地 ZCode home shell；欢迎语测量/拟合有界，
    无活动时隐藏 `top-task`，保留定时任务与检查器统计入口；守卫
    `test_ui_home_shell_zcode.py`（6 条）。
  - 对话页：`49bbf8a`（合并 `4aa94d9`）落地 user / trace / answers / actions / deliverables / agents
    槽位，增量 patch 保持 answer 根节点与 trace 开合状态；当前 `test_ui_conversation_zcode.py`
    共 14 条（含下节过程分段的 3 条和 `fe270df` 新增 1 条）。
  - 输入区/模型选择器：`e24aa0b`（合并 `c5abc84`）落地 ZCode composer 与模型菜单，
    含 1152/672 内容列、独立模型列表滚动区、额度/档位与触控路径；当前
    `test_ui_composer_picker_zcode.py` 共 15 条。
  - `622c17d` 汇总首页/对话/输入区重做并同步更新上述契约。
  - 对话内容：`fe270df`（合并 `aa6fdfc`）按 ZCode 历史与行样式细化 user bubble
    （去边框、12px 圆角、改用 `--zd-user-bubble`）、answer 字体/Markdown/代码/表格/
    推理与工具行、过程间距、hover 才显示的折叠箭头、24px 动作行 + 40px 命中区；
    streaming 期间隐藏动作行（含分段 active-line）。守卫
    `test_ui_conversation_zcode.py`（新增 `test_conversation_visuals_follow_zcode_source`）。
  - 输入区/模型菜单：`64b49a2`（合并 `ce7f118`）继续对齐 ZCode：padding 12 / gap 12、
    28px 控件与发送键、输入框最大高度 160px、模型/权限/上下文/附件菜单紧凑化，移除触屏
    模型底部抽屉，composer 弹层锚定输入壳上方，移除流星/粒子/刻度标签；同步更新
    `test_css_contract.py`、输入区与用量预设契约。

### 2. P0 运行状态修复（WS 重放、202/409、取消）

- `7c7f853`（合并 `d62382f`）修复“run 已结束但页面永久停在运行中/停止键”：
  - WS 重放：transient 发布时记录已落库最大序号 `anchor_seq`；服务端按回放游标丢弃
    已被终态覆盖的旧 transient，并在 live 持久化事件送达后推进游标；前端再按
    `anchor_seq < meta.lastSeq` 丢弃旧事件。
  - 发送回执：`terminalEpoch` 在终态时推进；迟到的 202 / 409 在点亮 busy 前比较
    请求开始时记录的代次，不能把已终态会话重新点亮。
  - 取消：取消接口返回 `cancelled: false` 且 run 已终态，或返回 404 时，按回执清 busy；
    若期间已换新 run 则不清，避免误伤。
- 守卫：`test_ws_replay_ordering.py`（4 条，含真实 WS 竞态复现）、
  `test_frontend_race_contracts.py` 新增 3 条（旧 transient、202/409、取消回执）。

### 3. 过程按模型说话分段（已实现；语义待收口）

- `3a59c80`（合并 `fdafd31`）在 assistant 正文开始时切分过程段：每个 assistant 回合
  变成“过程段 → 正文段 → 后续过程段”的流程；跨消息合并、流式追加与历史回放用
  `afterText` 保持同一分段，过程段 key 由首步骤 id 决定，节点和开合选择保持稳定。
- **按用户明确要求，保留每段模型正文可见，不采用 ZCode 隐藏中间正文的做法**；
  只对过程做分段和折叠，正文仍完整展示。
- 守卫：`test_ui_conversation_zcode.py` 新增 3 条（分段、bridge 的 `afterText`、
  answer 身份与 trace 覆盖保持）。
- `c86a2e4`（合并 `5a125c6`）补确定性多轮 fixture
  `backend/tests/fixtures/run_ui_mock_multi_turn.py`：以固定触发词生成
  thinking/speech/tool 三段过程，供浏览器复现；pytest 不收集该文件。
- **剩余**：最终分段语义/验收口径待收口，见第 8 条。

### 4. 定时任务面板缩小、键盘焦点与恢复

- `7cf2f2f`（合并 `c4b0417`）：`.schedule-popover` 收到 `min(260px, 100vw - 20px)`，
  头部增加“+”，内联创建表单（标题/内容/频率/时间/星期/间隔）在提交前校验并调用
  `POST /api/schedules`，创建后刷新列表；空白 title/prompt 由后端返回 400。
- `295c4d7`（合并 `082d884`）：面板/表单 `tabIndex=-1` 并接收焦点；Esc 关闭前
  `stopPropagation()`，不让移动端抽屉抢先处理；关闭（含 Esc）后焦点返回侧栏入口。
- 守卫：`test_ui_schedule_panel.py`（4 条）、`test_schedules.py` 新增空白校验与
  重启后任务仍在的 2 条。
- `60ccd11`（合并 `f4207cb`）收紧定时任务恢复：`PATCH` 只在 disabled→enabled 时重算
  `next_run_at`；已启用任务显式 `enabled:true` 保留原排期，避免跳过即将触发或停机欠账；
  跨重启的到期任务只触发一次。守卫：`test_schedules.py` 新增 3 条。

### 5. 协议一次展开与内部版 1.0.1-1215

- `70bad94`（合并 `33691b5`）：用户协议改为正式版八章全文，去掉“草案”；关于页入口
  与首次引导协议链接都一次打开完整全文，不再用 `details` 折叠；设置页与关于页共用
  `INTERNAL_VERSION='1.0.1-1215'`，显示“内部版 · 内部版本号 1.0.1-1215”。
- 守卫：`test_ui_content_contract.py`（4 条）。

### 6. 后端独立审计与 WS 水位硬化

- `7ca9ed4`（合并 `59e9c9d`）：
  - transient 锚点水位：`EventStore` 在直接写库后通知监听器，`Runtime` 把
    `EventBus.observe_persisted` 接上，指令、定时触发、建会话等所有落库事件都推进
    `anchor_seq`，不再滞后到重连后误丢 transient。
  - 重启重复终态：启动对账若事件日志里已有该 run 的终态，就以该终态收尾 DB 行，
    不再补发 `run.interrupted`，避免同一 run 出现两个终态事件。
- 守卫：`test_backend_audit_regressions.py`（3 条）+ `test_schedules.py` 新增 2 条
  （空白 title/prompt、重启后任务仍在），共 5 条。
- `60ccd11`（合并 `f4207cb`）收紧 WS 水位生命周期：`EventStore` 监听器改为弱引用，
  避免共享 store 钉住旧 Runtime/EventBus；`EventBus` 只为活跃订阅者维护水位，最后一个
  订阅者断开即释放，重新订阅由 store 预热；补双订阅者重放/live/独立断开集成测试。
  守卫：`test_backend_audit_regressions.py` 2 条 + `test_ws_multi_subscriber.py` 1 条
  （定时任务 3 条见第 4 节；该提交共新增 6 条）。

### 7. QA parity harness（已合并）

- `b36be56`（合并 `d3b7120`）新增
  `docs/zcode-parity.md`、`docs/ui-qa/README.md`、`docs/ui-qa/baseline-report.md`、
  `docs/ui-qa/zcode_parity_capture.py`、`docs/ui-qa/slow_turn_mock.py`、基线截图与
  `metrics.json`，以及 `test_ui_zcode_parity_contract.py`（4 条）；其中
  `docs/zcode-parity.md` 明确“源码优先、截图只作证据”和 P0/P1/P2 规则。
- 自动检查共 23 项，基线（基于 `622c17d`）移动端 **8/23**、桌面 **11/23** 通过；
  失败表示与 ZCode 目标不一致，不是脚本异常。该基线早于本轮 `fe270df` / `64b49a2`，
  不能当作当前验收结果；合并后的最终采集与部署信息由根代理收尾。

### 8. 上一阶段剩余待补（历史快照）

1. **zchrome 头部/状态**：顶栏/头部是否移除 48px 可见标题栏仍属产品决策
   （见 `docs/zcode-parity.md` P1）；composer 状态层/状态胶囊已有未合入的 `ui-fix-zqa`
   分支，待合并并完成头部/状态整体验收。
2. **后端队列修复**：尚未完成/合入；需按队列审计问题修复并补回归，不能写成已解决。
3. **水位复审**：`60ccd11` 已收紧生命周期（弱引用、活跃订阅者水位、最后断开释放、
   重订阅预热）；未合入的 `ui-review-watermark`（`a6c4c4a`）补了 directives/schedule
   直写路径测试；仍待复审收口。
4. **分段语义**：按正文切段和保留中间正文已实现并有 fixture，但最终分段语义/验收口径
   仍待收口。
5. **最终全量/部署**：由根代理收尾；本文件不写未复核的最终全量、部署数字。

## 已完成（2026-12-15 上午 · 供应商预设菜单锚点与窄屏名称）

- **二级站点菜单锚点**：`choose-preset` 曾把已被 popover 替换的菜单项继续当锚点，
  GLM/MiniMax 的“选择站点”落到左上角（y=15）。改为锚定稳定的“添加供应商”按钮；
  390/320 实测菜单底边 616/634、按钮顶 631/649，位置正常且完全在视口内。
- **手机供应商名**：`OpenCode Go` 在 390/320 被截成 `OpenCode...`（可用 72 / 需要 79px）。
  ≤650px 把供应商列 144→152px、列间距 14→6px，总宽不变；实测可用 79px，完整显示，
  表单宽度 200/130px 不变，无横向溢出。MiniMax 国内站草稿显示 `MiniMax-M4`、
  `DeepSeek-Flash` 和 1214 小字，未保存配置。
- **验证**：CSS 契约 48 passed、provider preset 5 passed；全量 **925 passed / 4:22**。
  加载 `settings-page.js?v=20261215e`、`model-picker.css?v=20261215ae`。

## 已完成（2026-12-15 上午 · 右栏空态真实居中）

- **P2-5 右栏空态**：`.inspector-body` 是 column flex；原 `.inspector-body > .panel-empty`
  `min-height: calc(100dvh - 230px)` 在 900 高窗口里让空态中心比右栏真实中心高 60px。
  改为 `flex: 1 1 auto` 填满真实剩余高度。实测 1440/982/390 中心偏差均为 **-2px**，
  面板高度 786/868/716，无滚动/横向溢出；390 的“任务 → 打开右侧栏”路径正常。
- **对比度（P1-5/P1-6）**：可见项实测最低 5.06:1；缺席实例按 token 对 panel/soft 最坏
  背景计算，最低 4.78:1，全部过 AA。输入框边界按用户决定保持中性，不加黑边。
- **验证**：CSS 契约 47 passed；全量 923 passed（2026-12-15 上午）。加载
  `model-picker.css?v=20261215ad`。

## 已完成（2026-12-15 上午 · 移动端模型控件触控宽度）

- **360px 模型控件**：短名 `Flash` 时控件自然缩到 34×44，低于 44px 命中宽度；
  `model-picker.css` 在 ≤650px 给 `.composer-toolbar .model-control` 补 `min-width: 44px`，
  320px / 200% 的 92px 规则保留；360/390/341/650 实测宽度 44/59/44/123px，均无横向溢出。
- **上下文环热区**：`.context-gauge::after` 热区左右外扩 8px，与模型控件只隔 5px，会吃掉
  模型控件左缘 3px；341–650px 给环补 4px 右间距。≤340 保持原换行布局（320 下 92px 控件
  仍有 89px 有效命中宽度）。360/390/341/650 的横向 1px 扫描全部命中模型控件本身。
- **验证**：CSS 契约 46 passed；全量 922 passed（2026-12-15 上午）。加载
  `model-picker.css?v=20261215ac`。

## 已完成（2026-12-15 上午 · 1214 标识与 MiniMax 接入）

- **选择器 1214 尾标**：OpenCode Go（oc）和 DeepSeek 官方继续使用原模型名/id，静默指向
  DeepSeek-v4.1-1214；选择器对应行显示 `1214` 小尾标。MiniMax 自部署的第三方
  `DeepSeek-Flash` 也纳入 1214 识别，并加入 MiniMax 预设（`MiniMax-M4` 仍保留）。
- **模型页小字**：oc / DeepSeek 官方显示“模型名不变，已静默升级至 DeepSeek-v4.1-1214；
  1M 上下文、384K 最大输出、128K 思考预算，支持图文输入；并行工具调用大幅降低端到端
  （e2e）耗时。”MiniMax 显示“自部署…官方 API 全量开放；1M 上下文、图文输入、可开关思考；
  …”。中英文词典同步；MiniMax 的 384K 输出未经文档确认，能力元数据保持未知。
- **集成范围**：MiniMax 只需在设置里添加供应商并填 Key，预设会自动带出 `DeepSeek-Flash`；
  不改用户已有供应商配置，也不新建已激活的 MiniMax 供应商。
- **验证**：CSS 契约 44 passed；全量 920 passed（2026-12-15 上午）。
  390/320 模型页与选择器无横向溢出；加载 `model-picker.js?v=20261215u`、
  `settings-page.js?v=20261215d`、`app.js?v=20261215f`、`model-picker.css?v=20261215aa`。

## 已完成（2026-12-15 上午 · 发送键与移动端布局收口）

- **发送键形状 + 强调色**：触屏通用 `.composer-toolbar button { min-height:44px !important }`
  把 28px 视觉盒拉成 28×44 椭圆；末尾 `var(--ink)` 又覆盖了 accent。现在 `#send` 固定
  28×28、`border-radius:50%`、`background:var(--accent)`、图标 `color:var(--bg)`；
  隐形命中区仍为 40×44，四边 `elementFromPoint` 实测命中。320/390/1440 × 明暗均通过，
  加载 `model-picker.css?v=20261215z` / `app.js?v=20261215e`。
- **A3 触屏模型弹层**：按 `(hover:none) and (pointer:coarse)` 锚到输入框上方
  （`bottom=container.height+6`）；390/320 实测弹层底部距输入框 7px，输入中心命中
  `TEXTAREA`，桌面分支不变。
- **A4 引导两屏**：配置页 `margin:auto` 与欢迎页共用视觉中心；390/320 中心误差 0；
  内容超高时 auto 退化为 0，保留顶部滚动。
- **P2-4 窄屏主题卡**：≤360px 改两列；320 实测 140.5px/张、无横向溢出，390 仍三列。
- **回归**：CSS 契约 42 passed；全量 918 passed（2026-12-15 上午）。

## 已完成（2026-12-15 上午 · 系统主题卡分割线）

- **黑条根因**：`.theme-system` 外层背景按 50% 分割，而 `.theme-mini-main` 中线在缩略图的
  `61.5% + 0.85px`；暗半区从上下露出黑条。
- **修复**：外层分割改为 `calc(61.5% + 0.85px)` 与主面板中线对齐；只动分割线，三列布局不变。
  1440/390/320 浅色实测黑条消失、无子元素越界、无横向溢出；加载 `model-picker.css?v=20261215w`。
- **回归测试**：新增 `test_system_theme_preview_split_aligns_with_main_pane`；
  全量 914 passed（2026-12-15 上午）。

## 已完成（2026-12-15 上午 · ZCode 组头图标与组内滚动）

- **组头前置图标**：复用现有 spark 图标放进 `.run-trace-overview`，不新增网格项；
  320/390/1440 实测 14×14、与摘要对齐，overview flex 后无横向溢出。
- **已完成组内滚动**：`.run-trace[data-trace-live="false"] > .run-trace-steps` 加
  `max-height:min(calc(16lh + 120px),55dvh)`、`overflow-y:auto`、`scrollbar-width:thin`；
  运行中的组不限高，保留自动展开/跟随。steps 加 `data-trace-scroll="steps"`，
  接入现有 `readTraceView/restoreTraceView` 流程恢复滚动位置。
- **实测**：320/390/1440 的同一个长过程组，scrollHeight 814/814/766，可见高 312/464/478px；
  `scrollTop` 可从 0 改到 120；文档横向溢出 0、无页面错误；加载
  `model-picker.css?v=20261215v` / `app.js?v=20261215d`。
- **回归测试**：新增 `test_trace_group_header_has_leading_icon_and_completed_steps_scroll`；
  全量 913 passed（2026-12-15 上午）。

## 已完成（2026-12-15 上午 · 折叠箭头与窄屏复核）

- **桌面折叠箭头**：仅在 `(hover: hover) and (pointer: fine)` 下默认 `opacity:0`，
  hover、键盘聚焦或打开时显示；触屏保持常显。1440px 实测关闭无 hover 为 `0`、
  hover 为 `1`、打开为 `1`，390px 触屏关闭仍为 `1`；加载 `model-picker.css?v=20261215u`。
- **320/360 设置页复验**：基础 / 模型 / Agents / 关于四个页签在 320 与 360、深色与浅色下
  均无横向溢出；320px 主题卡已于同日上午改两列。
- **非缺陷确认**：会话左侧两条短蓝线是 `nav.timeline` 里的 `.jump-mark` 跳转按钮，
  不是滚动条残影，保留。
- **回归测试**：新增 `test_trace_chevron_uses_hover_reveal_on_fine_pointers`；
  全量 912 passed（2026-12-15 上午）。

## 已完成（2026-12-15 上午 · 工具卡滚动条）

- **桌面端 `.trace-scroll` 滚动条**：补 `scrollbar-width:thin`，与 `.code` / `.inspector-body`
  统一；1440px 真实会话实测 22 个 `.trace-scroll` 全部可见且计算值为 `thin`，
  加载 `model-picker.css?v=20261215t`，未引入布局变化。
- **回归测试**：`test_scroll_containers_use_thin_scrollbars` 增补 `.trace-scroll` 断言；
  全量 911 passed（2026-12-15 上午）。

## 已完成（2026-12-15 上午 · 设置页文案与 i18n）

- **自定义指令说明**：原“保存后会写入本机设置…”会让用户找不存在的保存按钮；改为
  “离开输入框后自动保存到本机，并注入系统提示。”，与 `change` 事件失焦自动保存一致。
- **英文说明纠正**：旧词典把行为写成草稿（“Kept as a draft only for this page session;
  never sent to the backend system prompt.”），与已上线的保存/注入行为相反；改为
  “Saved to this device when you leave the field, then injected into the system prompt.”。
  同时补齐 `自定义指令已保存/保存失败` 的英文 toast，英文界面不再回退成中文。
- **复核**：390px 深/浅色下设置页四个页签（基础、模型、Agents、关于）均无横向溢出；
  英文设置页的说明与两个 toast 词条实测正确，加载的是 `settings-page.js?v=20261215a`。
- **回归测试**：新增 `test_custom_instruction_copy_is_accurate_and_localized`；全量
  911 passed（2026-12-15 上午）。

## 已完成（2026-12-15 上午 · 继续打磨）

- **浅色 composer 聚焦**：浅色首页/会话的聚焦也统一为 ZCode 式中性边界
  `rgba(13,13,13,.18)` + `rgba(13,13,13,.05)` 3px 轻环，移除蓝框与蓝色发光；
  实测 `rgba(13, 13, 13, 0.18)` / `0 0 0 3px`，浅色无横向溢出。
- **侧栏会话操作**：会话菜单改为优先在“…”下方展开（间距 6px），下方放不下才回退到上方并
  限制在视口内，不再总是盖住“新建对话/定时任务”；实测顶部行向下、底部会话向上，均不出屏。
  暗色下“…” hover 走 `var(--hover)`，不再出现浅蓝白块（实测 `rgb(37,39,46)`）。
- **空置顶分组**：没有置顶会话时不再渲染空的“置顶”标题；在审计副本上置顶/取消置顶各一次，
  “置顶”分组随之出现/消失，会话总数保持 75。
- **运行失败文案**：`RetryingProvider` 的传输异常没有 detail 时不再拼出空冒号
  （由 `network error after 1 attempt(s):` 变为 `network error after 1 attempt(s)`）。
- **回归测试**：新增 5 条契约（浅色中性聚焦、暗色会话 hover、会话菜单向下优先、
  空置顶分组、空异常无尾冒号）；全量 910 passed（2026-12-15 上午）。

## 已完成（2026-12-15 早晨 · 按 ZCode UI 对齐）

- **过程分段**：已完成轮次的过程默认展开，思考/工具各自成行（对齐 ZCode
  `buildAssistantWorkRenderItems` 的 timeline rows 与 `ConversationRowView`）。
  外层 `details.trace` 仍可手动收起，收起状态保留。验证真实会话「写一个垃圾桶」：
  2 个 trace 默认 open、26 行步骤、12 个思考按钮可见。
- **思考正文补回**：后端只实时发 `assistant.reasoning.delta`，历史里只有
  `assistant.message.reasoning`；旧回放找不到 `think-…` 步骤，刷新后「思考」没有正文、
  也无法展开。现在 `assistant.message` 回放时按 `message_id + step` 重建 thinking 步骤并挂
  reasoning；有 `thinking_ms` 才显示秒数，没有就只显示「思考了」。真实会话验证 12 个按钮
  expand:false→true、cot:0→1，再点收起 true→false、1→0。
- **展开状态缓存**：分段缓存签名加入 thinking 行的展开/收起状态，修复点击后
  `assistantSignature` 未变而复用旧 HTML 的问题（此前看起来点了没反应）。
- **流式行为**：实时思考自动展开、追加时滚到底、`assistant.message` 收尾后自动折叠；
  完成后仍可手动展开/收起（沿用原逻辑，未改）。
- **发送钮**：按 ZCode `PromptInputSubmit` 的 `icon-sm` 对齐——视觉 28×28px、图标 16px；
  移除 `#2868d7` 蓝色覆盖，恢复墨色反转盘（暗色近白盘墨箭头），`::before` 另给
  约 40×44px 隐形命中区（左侧只扩 4px，不压 model-control）。实测两种主题均 28×28、
  图标 16px；浅色 rgb(32,36,45)/white，暗色 rgb(230,230,239)/(27,28,41)。
  此前 44px 和 38px 的裁定作废。
- **暗色 composer 聚焦**：用户反馈输入框边的高饱和蓝难看；按 ZCode Zai Dark 将
  `border-color` 从 `var(--accent)` 改为 `rgba(255,255,255,.22)`、蓝色外发光改为
  `rgba(255,255,255,.06)` 轻环，保留清晰焦点反馈。
- **流式端到端**：临时 mock 实例注入长 reasoning，实测：首帧自动展开
  （`thinking-toggle aria-expanded=true`、trace open）、内容 112px 视口滚动到
  scrollHeight 177 / scrollTop 65（贴底）、收尾后自动折叠（aria=false、正文卸载）、
  刷新后思考步骤与正文仍在、可手动展开。
- **参考**：`zcode-ui-extract/docs/DESIGN.md` 的克制、紧凑、每步成行原则，
  `ui/src/v4/ConversationRowView.tsx`、`components/ai-elements/reasoning.tsx`。
  未改整体视觉语言与外层布局。

## 已完成（2026-12-14 · 真实模型全量复核）

真实模型跑了 15 项功能矩阵（`docs/e2e-real.md` 新章节）：**15/15 PASS**，339,419 token，
306.9 s。首轮 4 项失败，只有 1 项是产品策略问题，其余是测试谓词、环境缺失、模型主观命名。

| 变更 | 内容 | 证据 |
| --- | --- | --- |
| 自动审批（改名 + 放宽） | 「替我审批」→「自动审批」；策略改为默认放行、只拒明显恶意；审计员提示词、前端文案、后端文档同步 | `test_css_contract.py::test_permission_menu_uses_auto_approval_copy`、`test_approval_auditor.py::test_auditor_prompt_only_blocks_obvious_malice` |
| 未经审查模型不作裁决 | 模型名带「未经审查」时换模型裁决：同供应商组优先、组内 Flash 优先、无候选沿用当前模型 | `test_approval_auditor.py` 4 条选模型用例 |
| 矩阵测试修正 | `agents` 改看 `synthetic`；`image` 改成读图内文字（确定性） | `scripts/e2e_real_matrix.py` |

## 已完成（2026-12-14 下班前 · 第 6 轮）

### 对比度收口（从「自称全过」改成实测全过）
之前「全部 ≥4.5」的结论是按白底算的，而 11–12px 小字实际落在 `--soft`(#f3f5f7) 上。

| 位置 | 修前 | 修后 | 修法 |
| --- | --- | --- | --- |
| `--muted`（浅色 12px） | 4.45 | 4.62 | `#697280` → `#686f7d` |
| `--hint`（浅色 11px） | 4.35 | 4.62 | `#6b7385` → `#686f7d`，层级改由字号承担 |
| diff `+N` 绿 | 4.37 | 4.73 | `#36805c` → `#337a57` |
| 侧栏 11px 分组名 | 4.42 | 5.23 | 换 `--muted-strong`（`.chat-mode .nav-label` 特异性 0,2,0 要一起提） |
| 权限菜单「完全权限」 | 3.69 | 5.13 | `#d85f28` → `--danger-text` |
| 工作区菜单标题 | 2.87 | 5.23 | `--muted-strong` |
| 工作区「添加/新建文件夹」 | 4.13 | 5.00 | `--accent-text` |
| 模型选择器 `--mp-muted`（11 处） | 2.74–3.26 | 4.71–5.10 | `#8e8e93` → `#67676f` |

口径：首页/对话页 × 浅色/深色 × 1512/390 八种组合 + 弹层内部（权限/工作区/模型选择器/设置页）
全部 0 处不达标。回归测试 `test_light_theme_secondary_text_meets_aa_on_tinted_surfaces`。

### 触控命中区（冻结区，已获准）
- 首启引导「开始使用」132×40 → 132×44（`#onboardingContent button[data-do=start]` 特异性
  高于类选择器，得用同选择器覆盖）。
- 协议勾选行 186×19 → 186×44（内边距撑开，视觉间距不变）。

### 竞态修复（子代理只读审查 + 逐条复核后落地）
1. **运行中回不到正在运行的会话（高）**：`case 'home'` 不拦 `busy`，出去后 `case 'session'`
   对「所有」会话都拦，只能按发送键取消运行。改为 `if(busy&&value!==active)`。实测用挂住
   POST 造出运行中状态：别的会话仍被拦，点回运行中的会话正常进入。
2. **队列「立即发送」用旧索引取 id（中）**：`app.js` 只 splice 本地文本数组，`bridge.queueIds`
   没同步，索引错位会把另一条 promote 出去。现在同索引一起 splice。
3. **队列撤回按文本匹配（中）**：重复文本会撤错，改为按 id DELETE，拿不到 id 才退回文本。
4. **弱网重复用户消息（中）**：错误分支先删 pending 又保留气泡，回执到达就再 push 一次。
   改为只在「没有活跃 run」时清 pending。
5. **事件处理失败永久丢事件（低）**：`lastSeq` 在 switch 之前前移，抛错时不回滚，重连也不补发。
   改为 catch 里退回 `prevSeq`。

### 读屏播报
新增视觉隐藏 live region（`#liveNote`，`role=status`），run 完成时播报「回复已完成」。
用事件 `created_at` 判断新旧（10s 内算实时），重放历史不播报——实测历史会话 `liveNote`
为空、实时 run 为「回复已完成」。

### 其它
- 代码索引 `01-backend-core.md` R12 行号漂移 12 行已更正，补记显式 `GET /` 路由。
- 大会话重放基线写进 `docs/performance-tuning.md`：6001 事件、首屏 0.81s、稳定 2.32s、
  最长任务 375ms、DOM 10,548 节点、JS 堆 10MB。
- 手机端 Escape 可收起左侧抽屉（原来只能点背板）。
- 测试 824 → **871 passed**（12-14 收工前实测）。

## 2026-12-15 · 重放渲染 200ms（已完成，2026-12-14 深夜实测）

原计划只有这一项；其余（冻结区 A3/A4/P2-3/P2-4、剩余对比度、C 回放工具输出、审计截图入库）
均已在前几轮收口；P2-3 随后按用户点名在 12-15 凌晨重做（见下），其余三件仍等你拍板。

- 做法：`renderFeed` 改增量——turn 拆段 + 内容签名，只替换变化的段；DOM 窗口化只挂最近
  120 段，滚到顶再补载；回填期间跳过时间线/侧栏/底栏/滚动读取。
- 实测（12,000 事件冷开）：`replay.completed` 42.8s → **35.0s**，最长任务 919ms → **210ms**，
  总阻塞 16.0s → **2.5s**，长任务 68 → 29，DOM 54,265 → 2,430 节点。
- 未达 200ms 目标（210ms），但已把阻塞降一个量级；手机被其他 App 占用时同份代码波动在
  230–289ms。详见 `performance-tuning.md` §7.2。
- 验证：12k 会话冷开只挂 120 轮、scrollTop≤80 再补 120 轮、无 console error；小实例实时
  发送 0→2 轮正常；`test_frontend_race_contracts.py`、`test_css_contract.py`、
  `test_background_marker.py` 共 39 passed。

### 思考滑块流星雨（2026-12-15 凌晨，用户点名重做，多轮迭代到 v6）
- 旧实现：粒子只在 Ultra 可见，是 fixed 的静止圆点；非 Ultra 被 `opacity:0 !important`
  隐藏，Ultra 走 3.2s 慢漂浮（`nebula-exhaust`），渐变色被 2026-12-12「品牌蓝收口」
  压成统一蓝。
- 用户逐轮要求：要真正的流星 → 太廉价 → 星星太少 → 不能斜着飞、要火箭发射的疯狂感
  → 尾焰方向反了且不够夸张 → 星星只显示在已填充的彩色区间、最高档铺满全条
  → 速度按档位 Low 1× / High 5× / Max 10× / Ultra 20× → 火星数量也成倍增加。
- 最终 v6（`model-picker.css` 末尾 + `model-picker.js`）：
  - 20 枚火箭从左向右水平发射（不再斜飞）：右端亮头 + 向左收尖的锥形尾焰
    （4px 高、18–82px 长），头部 2.5–5px、白热尾焰核心 + 分档次色，亮头光晕加大；
    每颗 `--tempo` 0.86–1.31。用户反馈「流星不明显」后，飞行在途占比由约 38% 提到约 80%，
    同时把基准周期减半，让飞行速度与 v5 基本相当、同屏火箭约翻倍。
  - 速度倍率按档位标签：Low 1× / High 5× / Max 10× / Ultra 20×（周期 2.0 / 0.4 / 0.2 / 0.1s；
    在途约 80%），其余档位 medium 3×、xhigh 7×，未知标签按位置线性兜底；飞行段
    cubic-bezier(.42,0,.9,.5) 持续加速，尾焰 0.16s 亮度快抖（只动 opacity）。
  - 火星池 40 颗：Low/High/Max/Ultra 显示 2 / 10 / 20 / 40 颗，切换档位用 hidden 实时
    增减，隐藏项不参与动画；火星尺寸同时放大约 0.5px，速度更快且带纵向漂移。
  - 显示范围：粒子按 `--progress` 裁剪，只在已填充的彩色区间出现；Ultra 整条填满，
    clip 取消、火星全开，星星铺满整条。
  - 渐变：每档独立三色，由 JS 写入 `--fill-a/b/c`：Low 蓝 `#3479e3→#7aa8f2`、
    High 靛蓝 `#3f5fdf→#9c6bdc`、Max 紫 `#5a4bd2→#bd63c4`、Ultra 5 段靛紫→玫瑰粉
    （`ultra-flow` 保留）。Max 不再与 High/Ultra 混在一起；轨道/填充保留很轻的顶部高光
    和内阴影。
  - `prefers-reduced-motion`：火箭静止为静态尾迹、火星隐藏，Ultra 选择器也覆盖到。
- 验证（Chromium，mock 8795）：Low/High/Max/Ultra 的 `--meteor-duration`
  2.0 / 0.4 / 0.2 / 0.1s（1:5:10:20）、火星可见 2 / 10 / 20 / 40、clip 从填充区到全条、
  Max 填充 rgb(90,75,210)→rgb(189,99,196)、Ultra 5 段、无 console error；截图
  `docs/ui-review/picker-meteor-low.png`、`picker-meteor-ultra.png`、
  `picker-meteor-ultra-dark.png`，另加 Max 深色对比 `picker-meteor-max-dark.png`。

## 2026-12-14 晚 · 明日清单全部收口（A/B 两类）

原「明天的任务清单」9 项已全部处理完毕，其中 A 类 4 项按你的决定落地或搁置。

### B 类（可直接做，已全部完成）

| # | 事项 | 结果 | 验证 |
| --- | --- | --- | --- |
| 5 | 定时任务 | `schedules` 表 + `ScheduleRunner`（20s tick，停机只补最近一次）+ `schedule_task` 工具（create/**update**/list/pause/resume/cancel）+ REST CRUD；侧栏「新建对话」下方入口 + 任务浮层（暂停/恢复/删除） | `test_schedules.py` 12 条；真机 60s 间隔实测 09:53:19 自动建会话并跑完 mock 回复 |
| 6 | 交付物 | `present_files` 工具（限工作区、去重、50MB 上限）+ `deliverables.presented` 事件 + 会话级下载接口 + 对话卡片 | `test_deliverables.py` 7 条 + 卡片契约；Playwright 实测下载 200 `attachment; filename="report.md"` |
| 7 | 免责小字 | 输入框下「AI 可能有误，请注意甄别」，中英切换 | 11px、对比度 5.48–5.72（浅）/7.49–7.56（深），1440/390/360/320 均可见 |
| 8 | 重放二阶验证 | 12,000 事件冷开：回填 49.4s、最长任务 906ms；合批后 42.8s / 919ms，总阻塞 20.0→16.0s。结论：先合批、暂不上虚拟化 | `performance-tuning.md` §7、§7.1 |
| 9 | code-index | 补前端竞态契约、审批审计（n=6）、交付物/调度新文件与行号 | 索引与 `.py` 计数一致 |

### A 类（需你拍板，已定）

| # | 事项 | 你的决定 | 落地情况 |
| --- | --- | --- | --- |
| 1 | 字体 | 自带 woff2 | Inter 变量字体 latin 子集（normal 48KB + italic 52KB）入仓，`--font` 首选 `"Inter Bundled"`；实测字体加载成功、字宽与 Arial 不同，CJK 仍走系统字体 |
| 2 | 深色 composer 边框 | 「黑边好丑」 | 量过：浅 1.46:1、深 1.87:1；试过 3.1:1 token 后按你的反馈**整体回退**，保持原来的浅边框 |
| 3 | 360/320 模型控件截断 | 用短名称 | ≤430px 去掉供应商前缀，显示 `V4.1 Flash`（60px，不截断）；桌面仍显示全名，改宽后自动重算 |
| 4 | 桌面分发方向 | 「桌面端和编译先算了」 | **搁置**：不签名、不做自动更新，日常交付保持 `./start.sh` 一键起后端 + 浏览器 |

## 已完成（2026-12-14 · 严苛审计批次）

独立审查代理（只读）对全仓做了正确性/安全/一致性审计，9 条发现全部修复并带回归测试：

| # | 严重度 | 问题 | 修法 | 测试 |
| --- | --- | --- | --- | --- |
| 1 | P0 | 只读白名单按「命令名」放行：`uniq IN OUT`、`date -s`、`rg --pre`、`sort --compress-program`、`git grep -O` 零审批执行 | `approval_rules.py` 增加 argv 级校验（按命令的禁用参数、短参数合写、位置参数上限、带值参数跳过） | `test_approval_argv.py`（13 条负例 + 9 条正例） |
| 2 | P1 | 子代理完成时把子代理的 model/effort 写回父会话 | `_notify_parent` 改用父会话自己的 model/effort | `test_child_summary.py::test_child_completion_keeps_parent_model` |
| 3 | P1 | `active_run()→start_run()` TOCTOU：抢占失败时问题答案 500、后台/子代理结果被 `except: pass` 吞掉 | 统一 `_wake_or_inject()`，失败落持久注入账本；fire-and-forget 任务纳入 shutdown | `test_wake_fallback.py`（3 条） |
| 4 | P1 | `read_file` 可读 `data_dir/secrets.json`，`cat` 还命中白名单 | 工具层 data_dir 硬隔离（读/写/编辑/列目录）+ shell/shell_start 拒绝密钥路径 | `test_approval_argv.py`（4 条） |
| 5 | P2 | 队列对账用文本回退，重复文本会把丢失行误判为已投递 | 一条历史只认领一条队列行；会话出现 queue_id 后停用文本回退 | `test_queue_drain_recovery.py`（2 条） |
| 6 | P2 | 后台任务等 stdout EOF：`npm run dev &` 永远 running，stop 因 leader 被 reap 而失败 | 以进程退出为准；记录 pgid，stop 按 pgid 清后代 | `test_shell_background.py`（2 条） |
| 7 | P2 | `shell.completed` 重复写整段输出；`tool-outputs` 永不回收 | 事件只留头尾摘要 + `output_chars`；外置文件 30 天保留期 GC | `test_tool_output_retention.py`（3 条） |
| 8 | P2 | `finish_reason` 生产但不消费，max_tokens 截断静默 | 持久化 `finish_reason`；UI 显示「输出达到长度上限被截断」 | `test_finish_reason.py` + 契约测试 |
| 9 | P2 | 同名子代理按名字路由到已结束的旧代理 | `_find_child` 优先 running/idle 且取最新 | `test_agents_runtime.py` |

另外两项自查优化：
- **会话统计增量聚合**：`StatsAccumulator` 每会话 LRU 缓存，只喂新事件；2 万事件下轮询 68ms → 8.9ms，
  无新事件时只查一次 `MAX(seq)`；seq 倒退（库被重建）自动重建。
- **桌面端输入框对齐正文列**：820 → 780，输入框左右边缘与正文/工具卡一致（手机端本来就一致）。

测试：782 → **824 passed / 3:53**。

## 已完成（2026-12-14）

### 视觉审计 A 组
- **A5 暗色 composer 聚焦边框**：原为 `border-color:var(--accent)!important`（实测
  rgb(126,166,255)）。**2026-12-15 早晨已按用户反馈与 ZCode 撤回**：暗色聚焦改为中性
  `rgba(255,255,255,.22)` 亮边 + `rgba(255,255,255,.06)` 轻环；仍在 `model-picker.css`
  末尾且用 `!important` 覆盖 ui.css。浅色随后也在 2026-12-15 上午收口时统一为中性。
- **A1 统计浮窗明细换行**：浮窗 300 → 320px，明细字号 11 → 10.5px、列间距 12 → 10px。
  实测 1440/390/360 三档明细均为 1 行（`detailRows:1`，无溢出）。
- **A2 Markdown 表格**：`dist/app.js` 新增 `mdTableCells/mdTableSeparator/mdTableMarkup`，3×3 + 4×4
  管道表渲染为真表格，不再漏 `| --- |`；`ui.css` 补 `.md-table-wrap`/`table/th/td` 样式，窄屏横向滚动。

### P2 组
- **P2-6 子代理卡**：`turnAgentCards()` 增加 `.agent-card-copy` 第二行 description（单行省略），
  状态改用 `margin-left:auto` 靠右，不再孤悬。
- **P2-7 命令回执**：统一为带左边线的系统行卡片，左对齐；纯命令回显（`/model`、`/context`）
  渲染成胶囊标签，不再占整张卡片。
- **P2-8 触屏目标**：`ui.css` 末尾的 `.composer .text-btn{min-height:30px}` 与移动端
  `.top-stats{min-height:28px}` 压掉了更早的 44px 可及性规则（真 bug）。在最后加载的样式表里重新断言：
  移动端 `.composer-toolbar` 内控件 44px、`.reveal-left` 44×44、`.top-stats` 44 高、
  统计浮窗关闭键 32 → 40px。实测 390/360 全部达标（会话「…」保持 40×40）。
- **P2-12 首页输入框悬空**：`.home-mode .stage` 改为 `justify-content:flex-end`，
  composer 底部留 14vh（手机 8vh）。实测下方空白 283 → 136px（1440）、321 → 78px（390）。
- **P2-13 代码块**：新增 `.md-code-wrap` + 语言标签 + 一键复制按钮（clipboard API，
  非安全上下文回退 `execCommand`），正文 11.5 → 12.5px。实测复制成功、按钮回显「已复制」。
- **右栏 5 个 tab 挤成「子…」**：徽标不再占据 tab 宽度（`.inspector .inspector-tab small{display:none}`），
  5 个标签全量显示；运行数量由顶栏胶囊与右栏内容承担。
- **右栏子代理用量换行以「·」开头**：去掉 `::before` 分隔符，改列间距，换行不再出现孤立的「·」。

### 工程
- `ruff --select F,E9` 清零：删除无用导入（`CORSMiddleware`、`KeychainSecretStore`、`sqlite3`、
  `dataclasses.field`、`TYPE_CHECKING` 下的 `httpx`）、无占位符 f-string、行尾空白。
- `runtime.broadcast_agent_message()` 的死变量 `delivered_to_parent` 写入 `agent.broadcast` 事件
  （`parent_woken`），排障时能区分「父代理是否也被唤醒」。
- **`ShellManager.shutdown()` 漏杀竞态（真 bug）**：`echo $$ > pid` 可能早于父任务恢复执行，
  shutdown 在「进程已起、还没登记 `_foreground`」的窗口里直接跳过，进程被孤儿化。负载下约 1/8 复现。
  修法：`run_foreground` 在 `create_subprocess_shell()` 之前 `_spawning += 1`、登记后 `-= 1`；
  `shutdown()` 先等 `_spawning` 归零（最多 2s）再杀。新增 `test_shutdown_waits_for_in_flight_spawn`
  （去掉修复必失败，加上必过）。
- 前端资源版本号 `?v=20261214a`。
- 契约测试新增：`test_markdown_table_and_dark_focus_contract`、`test_code_block_copy_contract`。

## 待办（下一轮）

第二轮独立 UI 审查（只读，171 张截图）报告的 15 条现已全部关闭（2026-12-15 复核）：

- **对比度（P1-5 / P1-6）**：已关闭（2026-12-15）。可见项实测最低 5.06:1；缺席实例按
  token 对 panel/soft 最坏背景计算，最低 4.78:1，全部 AA。
- **深色输入框边界 1.39:1**：保留现状（2026-12-14 用户明确“黑边好丑”）；用中性边界，
  不改成高对比描边。
- **360/320 模型控件**：已修复（2026-12-15 上午）——短名展示 + 触控宽度 44px，详见顶部本轮记录。
- **桌面端工具卡内滚动条 2px**（2026-12-15 已修）：`.trace-scroll` 已补 `scrollbar-width:thin`，
  桌面 1440 实测 22 个容器均为 `thin`。
- 复验方式：修完再派一次只读 UI 审查（重点看对比度与 320/360）。

## 本轮已关闭的冻结区（2026-12-15 上午）

- **A3（已修）**：触屏模型弹层锚到输入框上方；390/320 实测底部距输入框 7px，
  输入中心命中 `TEXTAREA`，桌面分支不变。
- **A4（已修）**：配置页 `margin:auto` 与欢迎页共用视觉中心；390/320 中心误差 0；
  内容超高时 auto 退化为 0，保留顶部滚动。
- **P2-4（已修）**：≤360px 主题卡两列；320 实测 140.5px/张、无横向溢出，390 仍三列。

## 未动

- **P2-5 右栏空态居中**：已关闭（2026-12-15 上午）——改为 `flex:1 1 auto` 填满右栏真实剩余高度，
  1440/982/390 实测中心偏差 -2px（原 -60px）；见顶部本轮记录。
- **P2-10 字体**：已关闭（2026-12-15 复核）：`dist/assets/fonts/inter-latin-wght-normal.woff2` /
  `inter-latin-wght-italic.woff2` 已随包，`ui.css` 的 `Inter Bundled` 生效。
- **P2-9 任务胶囊**：已加宽到 150px，本次 1440/390/360 未再见裁切，可关闭。
- **C. 事件回放工具输出**：已关闭（2026-12-14 深夜）——按 `tool.call` 的 seq 回查、
  用 `outputFetched` 而不是 `output` 非空判断，并补 `background` 标记。
- **审计截图未入库**：`docs/ui-review-2026-12-13/` 仍为空；本轮截图在 `/tmp/ui-audit/shots/today/`。

## 建议顺序

1. 冻结区 A3/A4/P2-4 已于 2026-12-15 上午按用户要求收口。
2. 当前没有确认的 UI 待办；下一轮按新审查结果继续。
3. 每次视觉改动后：跑 `backend/tests/test_css_contract.py` + 390/360 截图，再跑全量。

## 2026-12-14 Apple HIG 适配（MacBook + iPhone）

按 `/apple-hig` 技能（release 2026-09-27）的 tier-1 基础 + `designing-for-ios` /
`designing-for-macos` / `gestures` 复核，实测后落地：

- **iPhone 触控 44×44 pt**：附件键曾被 `ui.css` 的 `.composer-toolbar .tools > .icon-btn`
  (0,3,0) 压回 36×36，提高特异性后修复；输入框 38→44px。
- **横屏**：CSS 宽度 844 > 650 时宽度断点把触屏当桌面，控件退回 26×32。改为按
  `(hover: none) and (pointer: coarse)` 判定，`!important` 压过 `#permission` 这类 id 选择器。
  实测竖屏/横屏均为 0 个 <44 目标。
- **文字放大**：等效 195px 宽（200% 放大）时模型控件只剩 2px；≤340px 允许工具栏换行 +
  `min-width:92px`，现为 97px。
- **macOS 28×28**：`.session > .icon-btn` 实测 26×32，在 `(hover:hover) and (pointer:fine)`
  下补到 28×28；触屏仍 44。
- **首页构图**：欢迎页整体垂直居中，输入框上移半个偏移量更接近视觉中心；对话页输入框
  仍贴底不变。
- **工作区选择器**：从工具栏移到输入框卡片之外的正上方，做成无边框三角按钮（△/▽），
  点击展开原有菜单，`aria-expanded` 同步翻转。

契约保护：`backend/tests/test_css_contract.py` 新增 3 条（触屏下限与方向无关、200% 放大
的工具栏下限、输入框 44 高）。全量 855 passed。

已关闭：P2-10 字体（Inter 已随包，`Inter Bundled` 生效）。

已关闭（2026-12-14 深夜）：
- **C 事件回放工具输出**：不是「空」而是「只有回执」。三处根因已修——按 tool.call 的
  seq 回查、用 outputFetched 而不是 output 非空判断、事件补 background 标记。
  实测 136 → 28,956 字符。守卫：`backend/tests/test_background_marker.py`。
- **P2-5 右栏空态**：2026-12-14 建空会话确认可渲染；2026-12-15 复核发现原固定减 230px
  在 900 高窗口会让内容偏上 60px，已改 `flex:1 1 auto` 真正居中（-2px），见顶部记录。
