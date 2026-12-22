# 编码 Agent Token 效率与每 Token 产出调研（2026-12-22）

- 仓库/分支：`/root/workspace/budian-harness` · `feat/efficiency-quality-round2-1221`
- 时间线引用：`tree=tree-f43c1fe0bfaadcad` · `task=r25-research-token`
- 范围：只读检查仓库代码与既有文档；仅新增本调研草稿，未改代码/测试/既有文档，未提交、未推送、未合并、未动 UI 与 `/opt/dsh`。按要求不跑全量测试。
- 方法：12 次成功的 `web_search` 调用（32 条查询，另 1 次调用因网络失败后拆小批重试）+ 17 次成功的 `web_fetch` 抓取（另 1 次 PDF 抓取失败）；仓库侧用只读脚本按 `context.estimate_tokens` 复测固定成本与工具视图。
- 证据分级（下文标注）：
  - **A**：供应商官方文档/定价页、同行评审或权威会议论文；
  - **B**：arXiv 预印本、workshop 论文、有明确实验方法的第三方研究；
  - **C**：厂商工程博客/内部评测、与产品有利益关联的作者自报结果。

---

## 1. 结论摘要

1. **多轮编码 Agent 的主要成本是反复发送的输入上下文，不是模型输出。** 公开研究测得模型自身输出只占会话 token 的约 0.6%（[Measuring the Wrong Number](https://dl.acm.org/doi/10.1145/3843282.3844423)，B）；TurnCost 语料中 98.6% 输入 token 由前缀缓存服务（[TurnCost](https://arxiv.org/html/2610.15093)，B）。因此“让回答更短”“只砍输出 token”不是主杠杆，甚至可能是假节省。
2. **本仓库第 25 轮调研时固定前缀约 9,728 估算 token**（44 工具 schema 5,185 + 完整 system 4,543，medium）；第 26/28 轮提示词规则后 HEAD 复测为 5,185 + 4,973 = **10,158**（guidance 4,780，见 `docs/agent-quality-token-usability-roadmap.md` 当前实测基线）；这还未计 AGENTS.md、技能列表、自定义指令、MCP 名称等可变前缀。工具描述文字只占约 1,183 token，参数描述约 707 token，**固定 schema 的大头在参数结构而非说明文案**。
3. **Anthropic 前缀缓存已覆盖 `tools + system`，但消息历史没有显式断点；OpenAI 路径未设置稳定的 `prompt_cache_key`；DeepSeek 自动磁盘缓存无需客户端字段。** 最大且最确定的公开杠杆是：保持严格字节稳定的前缀，并让不断增长的消息历史进入缓存（Anthropic 消息断点/顶层自动缓存、OpenAI 稳定 `prompt_cache_key`）；不要在会话中途切换模型、effort 或工具集。
4. **工具输出上限已有 4k 模型视图与 trace 回读，变量成本更多由轮次与历史重放决定。** “Where the Tokens Go”测得固定前缀占禁用缓存基线输入 token 的 76.6%，其中工具 schema 占 69.1%；但 [TurnCost](https://arxiv.org/html/2610.15093) 与 [Token Reduction Is Not Cost Reduction](https://arxiv.org/html/2607.12161) 都表明：压缩工具输出未必降低账单，可能因额外检索/诊断轮次而反升。**减少不必要的轮次、避免重放失败调用，与减少历史 observation 同等重要。**
5. **旧 observation 优先 masking，不要动辄 LLM 摘要；压缩摘要会丢关键状态，必须保留可检索的完整记录。** [The Complexity Trap](https://arxiv.org/html/2508.21433v3) 显示 observation masking 在 SWE-bench Verified 上把成本减半且质量不降（甚至略超 LLM 摘要）；[Compact-Bench](https://arxiv.org/abs/2610.31710) 显示摘要式续跑会损伤部分原本可解任务，且 LLM 摘要最多保留 16.0% 的反复出现细节，远低于机械抽取的 79.1%；[You Don’t Need Long Context, You Need the Record](https://arxiv.org/html/2611.39334) 说明有可搜索记录并明确要求检索时，回忆质量显著优于仅看摘要。本仓库已有 append-only 事件库、`read_history`/`search_history` 与 trace 指针，应把“何时必须回读”写进工作规则并验证模型是否照做。
6. **子代理成本要单独记账与控制。** Anthropic 自报 Agent 用 token 约为聊天 4 倍、多代理约 15 倍（[Anthropic multi-agent](https://www.anthropic.com/research/multi-agent-research-system)，C）；本仓库子代理默认继承父会话模型与 effort，没有团队/单代理 token 预算，父会话只看到截断到 4,000 字符的终态输出。先做每 run/每子代理用量聚合与预算护栏，再考虑只读研究子代理降档，不能直接假设“拆子代理=省钱”。
7. **前三项 no-regret 实验（P0）**：
   1. **P0-1** 给官方 Anthropic/OpenAI 端点的**消息历史加入缓存断点/稳定缓存键**，同时锁定会话内工具集、模型、effort 的字节稳定；
   2. **P0-2** 把 **provider usage + 每成功任务成本**做成实验/回归门槛（含缓存写入、缓存读取、轮次、工具调用、子代理）；
   3. **P0-3** 在普通历史裁剪与压缩后强化**记录回读规则**，用 `eval_suite` 的 long-context/压缩题验证依从性与质量，再解锁更激进的 masking/更轻摘要。
8. **这些结论的边界**：2026 年来源中预印本与厂商自报占比高，数字常来自 Claude Code/特定 scaffold/合成任务；本仓库 `estimate_tokens` 是确定性近似，不是供应商 tokenizer；`docs/eval-suite.md` 记录的 12 题真实模型基线还未重跑（只有 2 题历史实测）。所有落地仍以本仓库真实模型 A/B（配对、重复、按成功任务计成本）为准。

---

## 2. 第 25 轮 token 结构与实测（快照）

### 2.1 固定成本（每次请求都位于前缀）

以下复用 `docs/token-budget.md` 的 44 工具基线口径，并在本机用只读脚本复测（`context.estimate_tokens`；ASCII 4 字符≈1 token、CJK/全角约 0.6 token/字，另加 4 固定开销）：

| 组成 | 实测（2026-12-22 第 25 轮） | 说明 |
| --- | --- | --- |
| 44 个内置工具 OpenAI schema（JSON） | **22,196 B / 5,185 估算 token** | `tools/registry.py`；顶层为 `{"type":"function","function":{...}}` |
| 其中：工具 `description` 文本 | 2,589 字符 / **1,183 估算 token** | 单工具均摊约 27 token；描述最长的 `update_directives` 225 字符 |
| 其中：参数 `description` 文本 | 1,480 字符 / **707 估算 token** | 101 个参数描述字符串 |
| 其中：schema 结构、键名、JSON 包装 | 约 3,295 估算 token | 参数定义与 wrapper 是大头；只改描述最多只能碰到约 1,890 token 的上限 |
| `build_guidance` medium | 17,382 字符 / **4,349 估算 token** | `prompt_guidance.py`；low 4,366，high 4,393；child high 3,962 |
| 完整 system（无 AGENTS.md，medium） | 18,142 字符 / **4,543 估算 token** | `runtime.py:build_system_prompt`，含身份/诚实/系统行/语言/guidance |
| 完整 system（high / ultra / persistent） | 4,587 / 4,894 / 5,355 估算 token | persistent 额外加载长程流程指南 |
| 子代理 system（medium） | 16,706 字符 / **4,184 估算 token** | `is_child=True`；仍含完整契约与子代理行为段 |
| 固定前缀（44 schema + system medium） | **9,728 估算 token** | Anthropic 对 system 块的一个 `cache_control` 同时覆盖 `tools → system`；`docs/token-budget.md` 的 9,646 是较早 guidance 口径 |
| 各协议 wire bytes（文档既有实测） | OpenAI 20,956 B；Anthropic 19,680 B；Responses 20,384 B；XML 24,203 B | 未在本轮重测；`docs/token-budget.md:31-33` |

补充：第 25 轮时 `docs/token-budget.md` 的旧口径与本轮测得 complete system 4,543（同一 `medium`，空工作区，含语言/身份行）存在差异（旧口径 guidance 4,349、完整 system 4,654 的记录见该文档第 11 轮基线）；差异来自口径/近期裁剪，本表以第 25 轮实测为准，不把旧数字当精确账单。

注：本表固定成本为第 25 轮快照；第 26/28 轮提示词新增永久规则后，当前 guidance 19,104 字符 / 4,780 token、完整 system 19,864 字符 / 4,973 token、固定合计 10,158 token，详见 `docs/token-budget.md` 的 2026-12-22 当前实测节与 `docs/agent-quality-token-usability-roadmap.md`。

### 2.2 可变成本、上限与触发点

| 机制 | 当前实现（代码/配置） | 本轮实测或推算 |
| --- | --- | --- |
| 工具结果模型视图 | `context.py:331,401,471`；`compact_shell_model_view` / `compact_tool_model_view`；模型当前轮与跨轮历史共用 ≤4,000 字符视图，头 40% + 尾 60%，保留 `read_history` 指针 | 纯 ASCII：1,000 字符 → 254 token；4,000 → **1,004 token**；4,001 → 3,998 字符 / 1,003 token；8k/12k/20k/32k 输出均被压到约 4,000 字符 / **1,003–1,004 token**（较原始 8k/12k/20k 若按 4 字符/token 分别约 2,004/3,004/5,004，节省约 50%/67%/80%） |
| 工具输出上限与落库 | `config.py:99-109`：`tool_output_limit=50,000` 字符；`tool_output_externalize_threshold=32,768` 字符（第 27 轮消融后默认调整为 65,536）；`max_stored_tool_chars=2,000,000`；`tools/base.py:27-31` 有截断；`tools/web.py` `MAX_TEXT_CHARS=80,000`；`tools/files.py` read_file 默认 400 行/最多 2,000 行、grep 单行 400 字符、单文件 2MB、扫描 20,000 项；`tools/repo_map.py` 默认 800 token、上限 4,000 | 超 4k 的工具结果在模型侧已被统一压到 4k 视图；事件仍保存完整内容（>阈值先外置，模型只见头尾+回执）；实际账单还取决于历史重放与缓存 |
| 自动压缩阈值 | `config.py:110` `compact_threshold=0.75`；`runtime.py:1840-1845` 以「交接摘要+新轨迹」或增量估算判断；`runtime.py:2900-2915` 用上一步真实 `prompt_tokens` 判断运行中重压 | 1M 上下文模型默认要到约 75 万估算 token 才触发；小上下文/自定义模型更早触发；大量工具输出在达到阈值前已由 4k 视图限制 |
| 确定性摘要 | `context.py:compact_events`（1115 起）；`summary_memory.py:18` `SUMMARY_MAX_CHARS=6000`；`runtime.py:1214` `COMPACTION_SUMMARY_CHARS`；`summary_memory.py:19` `SUMMARY_INPUT_MAX_CHARS=48_000` | 摘要最多 6,000 字符（按 ASCII 约 1,504 token、纯 CJK 约 3,604 估算 token，仅作量级参考）；原始事件不删除，trace 可回读 |
| 模型摘要重写 | `runtime.py:1399-1463` `_generate_summary`；manual `/compact` 同步调用（`runtime.py:2093-2119`）；auto compaction 在下一次 run 开始或运行中越过阈值时调用 `_refine_auto_compaction`（`runtime.py:1527+`, `2813-2825`, `2905-2913`） | 摘要请求输入是 `SummaryDraft` 拼出的 system + 上一版摘要 + digest（digest 上限 48,000 字符），`max_tokens=2000`。按字符上限推算：纯 ASCII 约 12,000 输入 token，纯 CJK 按 0.6/字符可到约 28,800 输入 token（未计上一版摘要与模板），另加最多 2,000 输出 token；这是**每次压缩的一笔额外请求成本**，应在 A/B 中单列 |
| 子代理输出 | `runtime.py:5864-5972` `_notify_parent`：父模型侧正文上限 4,000 字符，超出后给事件 ID + `read_history` 提示；事件 `output` 最多保存 20,000 字符并记录 `output_chars`/`output_truncated`（`runtime.py:5921-5948`）；`spawn_agent` 继承父会话 model/effort（`runtime.py:6117-6121` 等） | 父会话模型侧单次子代理回传最多约 4,000 字符（约 1,004 ASCII token 量级）；子代理自己的完整轨迹在独立会话里重放。**历史问题，第 25 轮已修复**：超过 20,000 字符时事件里的 `output` 只保存前 20,000 字符，父通知明确说明其余未保存并提示分段发送或落盘，不再谎称“完整内容见事件”；见 `runtime.py:_notify_parent`、`tests/test_round25_child_output_honesty.py`、`docs/backlog.md` 与 `docs/token-budget.md` 第二十五轮 |
| 缓存预热 | `config.py:120-129` 默认开启 `cache_prewarm=True`，间隔 300s，最多 3 个会话，`max_tokens=1`；`prewarm.py:1-24` 解释：重放逐字节相同的前缀 + “OK”，刷新供应商缓存 TTL，不写事件 | 默认最多每 5 分钟对 3 个会话各重放一次完整前缀；按缓存读取费率计费并产生 1 个输出 token。对 5 分钟 TTL 的 Anthropic 可能避免冷启动，但对 TTL 更长的供应商或用户不再回来的闲置会话是纯开销；需用真实 `cache_read`/`cache_write` 与账单数据验证 ROI |
| 图片 token 估算 | `context.py:868-881` 与 `runtime.py:2005-2013` 对历史图片只按路径字符串/文本估算；`docs/token-budget.md:36-37`、`docs/round3-efficiency-quality-report.md` 已明确这是待补口径 | 当前会显著低估多模态消息的真实 token，可能推迟压缩/超限；不是“省钱项”，而是准确性与防溢出项 |

### 2.3 消息/历史去重现状（补全覆盖项）

- `runtime.py:_history_messages`（1782 起）按 `(seq, model, summary, limit, clip_limit, compact_threshold)` 缓存投影；当历史只是严格前缀延长时，通过对象身份逐条复用已映射消息（`runtime.py:1950-1996`），避免每步重新构造全部消息与图像负载。这是**投影层缓存复用**，不是内容去重。
- 压缩摘要构建会跳过被取代的遥测/旧记忆快照事件类型（`context.py:60-67` 的 `context.updated`、`session.created`、`session.directives`、`session.experience`），当前指令/经验/目标单独注入，避免摘要重复堆积旧副本。
- 提醒类消息（`context-reminder`）故意 **append-only、不原地替换**：只追加变化后的新提醒，以保持历史前缀可缓存（`runtime.py:1945-1947` 注释；压缩重建时才自然清理）。这和“去重”有张力，当前取舍正确，不应为了少几行提醒而重写旧前缀。
- 工具调用/结果对由 `repair_tool_call_pairs` 补齐，重复提醒与重复用户消息不做文本去重（用户原文属于永久保留区），重复相同工具调用的抑制目前只有工具循环检测（默认第 3 次提醒、第 5 次终止，`config.py:91-94`），尚无“相同参数且未变化 → 返回事件指针”的语义去重；见 P2-4。
- 子代理回传每次都是独立消息；只有“截断 + 事件 ID”机制，没有对重复的相同子代理报告做引用合并。

### 2.4 计费、缓存与观测现状

- **Anthropic**：`providers/anthropic_messages.py:17-28` 只对 `*.anthropic.com`、`*.opencode.ai` 默认开启 prompt caching；`248-259` 把 system 合并为一个 text block 并加 `{"type":"ephemeral"}`。消息历史无断点；`_normalize_usage`（31-57）把 `cache_read_input_tokens`/`cache_creation_input_tokens` 加回 `prompt_tokens` 并写 `cached_tokens`。
- **OpenAI Chat / Responses**：`providers/openai_chat.py:143-207`、`providers/openai_responses.py:368+` 直接构造请求；未发送 `prompt_cache_key`、`prompt_cache_options` 或显式断点，依赖 OpenAI 自动缓存。`openai_responses.py:14-40` 只做 usage 规范化；Responses 的缓存指标依赖 `input_tokens_details.cached_tokens`。若网关/路由导致每次落到不同机器，缺少稳定 `prompt_cache_key` 会降低命中率（OpenAI 官方文档明确旧模型上稳定 key 用于缓存路由优化）。
- **DeepSeek / OpenCode Go**：走 OpenAI Chat 兼容协议，不做显式缓存字段；DeepSeek 磁盘上下文缓存自动生效，账单按 cache hit/miss 分价。`session_stats.py:83-111` 兼容 `prompt_cache_hit_tokens`、`prompt_tokens_details.cached_tokens` 与 OpenCode `opencode.tokens.cache_read`。
- **评测**：`docs/eval-suite.md:29-79` 已定义 `usage`、`tokens`、`cache_hit_rate`（`cached_tokens / prompt_tokens`）、`rounds`、`tool_calls`、`compactions`、`per_run`、`usage_source`；`docs/eval-suite.md:129-135` 诚实记录 12 题真实基线尚未重跑，且“超过基线 10% 即失败”的门槛尚未实现。
- **文档/代码口径差异**：`docs/token-budget.md:28-30` 的 guidance/system 数字略有滞后；本报告第 2.1 节使用本轮复测。`docs/eval-suite.md` 的 `cache_hit_rate` 分母含缓存读/写，适合看“输入里有多少走了折扣”，但**不能替代缓存写入量、轮次与每成功任务成本**。

---

## 3. 公开证据

### 3.1 缓存、前缀与供应商行为

| 来源 | 关键事实 | 强度与局限 | 对本题的含义 |
| --- | --- | --- | --- |
| [Anthropic Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)（官方） | 缓存按 **tools → system → messages** 前缀匹配；默认 5 分钟 TTL、可 1 小时；5 分钟写入约 1.25×基础输入价、1 小时约 2×，命中约 0.1×；每次命中免费刷新 TTL；最小可缓存长度按模型为 512/1024/2048 token；可用顶层 `cache_control` 自动缓存或块级显式断点 | A（一手文档）；价格因模型变化，且缓存不跨模型/机器/组织 | 现有 system 断点只缓存固定 `tools+system`；要缓存随轮次增长的历史，需消息断点或顶层自动缓存，并保证消息块形状稳定 |
| [OpenAI Prompt caching](https://developers.openai.com/zh-Hans/api/docs/guides/prompt-caching)（官方） | 支持缓存的模型默认启用；前缀可包含指令、工具定义、对话历史；GPT-5.6+ 最小可缓存 1,024 可见输入 token；缓存读取约 0.1×（部分 GPT-6.x 为 0.05×）；旧模型用稳定 `prompt_cache_key` 优化缓存路由；工具定义变化、前缀中任何变化都会打断匹配；新 30m/12h 选项及写入费率 | A（一手文档）；不同代模型断点机制差异大；需按实际模型核对 | 本仓库未设置稳定 `prompt_cache_key`；长会话若模型/工具/effort 不变，自动缓存本应工作，但加稳定 key 与监控可提高路由命中可解释性 |
| [DeepSeek Context Caching on Disk](https://api-docs.deepseek.com/news/news0802.md) 与 [Models & Pricing](https://api-docs.deepseek.com/quick_start/pricing/)（官方） | 上下文缓存落在分布式磁盘、重复输入自动命中；官方定价页（2026-12-22 抓取）`deepseek-flash` 1M 输入：缓存命中 off-peak $0.003 / peak $0.006，未命中 $0.15 / $0.30，输出 $0.60 / $1.20；off-peak 为半价 | A（一手公告/定价）；价格会变；命中率取决于前缀稳定性与供应商调度 | 命中与未命中差约 **50 倍**（off-peak 输入），保持前缀稳定（尤其 system/工具/历史顺序）对本仓库 DeepSeek 路径收益极大；不需要客户端缓存字段 |
| [Don’t Break the Cache](https://ar5iv.labs.arxiv.org/html/2601.06007)（PwC 预印本） | 500+ agent 会话、10k system prompt 的三供应商实验：prompt caching 降低 API 成本 **41–80%**、TTFT **13–31%**；策略性缓存（system 末尾放动态内容、避免动态 function calling、排除动态工具结果）比朴素全上下文缓存更稳，后者可能反而增加延迟 | B（预印本，DeepResearch Bench 单一任务族；实验时间 2025-2026） | 与 Anthropic/OpenAI 文档一致：缓存要“稳前缀、后放动态”，本仓库已把动态日期/roster/goal/摘要移入尾部 context reminder（`runtime.py:661-680`），是对的方向；消息历史缓存应遵循同一原则 |
| [TurnCost](https://arxiv.org/html/2610.15093)（arXiv，ASE/POVC 2026） | 600 条公开编码 agent 轨迹（2 scaffold × 2 模型）：98.6% 输入 token 来自前缀缓存；中位 observation 仅 118–286 token，大构建日志在 99 分位；按平坦输入价估算会高估循环成本约 7×；**轮次数解释 84% 的对数轨迹成本方差，平均 observation 大小只解释 4%**；模型委派在测试的一半设置中反而增本 | B（观察性轨迹分析，作者也承认未证明减轮次能保持成功率） | 优化重点应是减少无效轮次/失败重试、保护前缀缓存；只压 average observation 收益有限 |
| [Token Reduction Is Not Cost Reduction](https://arxiv.org/abs/2607.12161)（arXiv 2026） | 在 Claude Code 上用 provider 账单做配对编码任务：最大压缩把交付的工具输出 token 减少 **38.4%**，但账单成本 **+6.8%**；token 减少与成本降低相关性弱（Pearson r=0.15）；提示缓存创建/读取占输入侧成本大头；压缩会诱发额外检索/诊断/测试/轮次；SWE-bench Go 子集上激进压缩降低补丁成功率 | B（预印本，供应商为 PointFive 的作者自研压缩器对照 Claude Code；但采用 provider-billed 真实成本与成功门槛，方法上有价值） | 直接反例：不能只看本地 `estimate_tokens` 或“输出少了多少”；必须看账单、缓存流量、轨迹变化与任务成功 |

### 3.2 上下文管理、observation 与压缩

| 来源 | 关键事实 | 强度与局限 | 对本题的含义 |
| --- | --- | --- | --- |
| [The Complexity Trap](https://arxiv.org/html/2508.21433v3) / [NeurIPS 2025](https://neurips.cc/virtual/2025/loc/san-diego/131688) | SWE-agent + SWE-bench Verified，5 种模型配置：简单 observation masking 相比原始 Agent 成本减半，并匹配甚至略超 LLM-Summary 的解决率；混合方法较纯 masking 再省 7%、较纯 summary 省 11%；在 OpenHands 上有初步泛化证据 | A（NeurIPS 2025；局限为 SWE-bench Verified 与特定 scaffold） | 旧 observation 先 masking、保留可回读记录，比每次调用 LLM 摘要更划算；本仓库已有 4k 有界视图+trace，下一步是“随年龄进一步折叠”而非每次重写 |
| [Compact-Bench](https://arxiv.org/abs/2610.31710)（arXiv 2026） | 35 个 SWE-bench 修复、146 个 agent 会话、106 条生产链、14 个 summarizer 骨干；仅给摘要继续会使 **5–64%** 原本全历史可解的修复受损；Kimi-K3 作为 summarizer 时 Kimi Code prompt 保留最多续跑（19/22），Claude Code 保留最多反复细节（15.0%）；LLM 摘要最多保留 16.0% 反复细节，机械抽取为 79.1%；生产摘要首个边界只保留 15.7% | B（预印本，单 / 多模型混合，摘要构造与题目有边界） | 压缩不是“无损换短”；需要保留任务进度、pin 关键状态、给可回读指针，并用独立 recall/续跑评测门控 |
| [You Don’t Need Long Context, You Need the Record](https://arxiv.org/html/2611.39334)（arXiv 2026） | 真实编码会话压缩点上，仅凭压缩后上下文只保留 6% 精确答案与 40% 要点答案，agent 回答细节仅 22–35%；50 题中，仅看上轮压缩后历史 56%，加搜索 90%；完整记录+一行搜索指令时四个模型 81–94%，而纯摘要较难回答；删除摘要不会降低观察到的 recall | C/B（作者为 CtrlB 公司，自家 Recall 工具与 grep 基线均测；小样本、题集自建；但“保留可检索记录 + 明确指示使用”方向与 Complexity Trap 一致） | 本仓库 append-only 事件库与 read_history 已有基础设施；缺的是常驻指令与自动化验证，而不是再堆一个摘要器 |
| [Where the Tokens Go](https://aclanthology.org/2026.realm-1.24/)（ACL REALM 2026） | 禁用缓存、954 episodes/4891 requests、单模型 + 合成工具：固定前缀占基线输入 token 76.6%；工具 schema 69.1%、回显的 assistant 输出 6.5%、工具结果残差（含 framing）16.9%；持续回合每步输入增长约 363 token；按任务族裁剪工具 schema 平均省 24.1% 成本，成功率 -1.4pp（95% CI [-3.5, 0.0]）；滚动历史窗口省 2.0% 且结果相同；**把结果截断到 600 字符使成功率从 98.6% 降到 47.2%**，同时因失败回合更长而成本翻倍以上 | A（ACL workshop；局限：禁用缓存、单模型、合成任务、短时程，作者明确声明外推有限） | 两条硬结论：① schema 数量/体积在无缓存时是大头，但本仓库已缓存固定前缀；② **激进字符截断是假节省**，必须保留最近/关键 observation，不能一刀切 |
| [ACON](https://ar5iv.labs.arxiv.org/html/2510.00615)（arXiv 2025） | 面向长程 agent 的上下文压缩优化：压缩 observation 与 history，通过失败轨迹优化压缩指南（无需微调大模型），报告在多种任务上减少 token 并提升/保持成功率 | B（预印本；实验设置与实现复杂，需自有复现） | 可作为“针对失败轨迹优化压缩提示”的后续方向；本项目不应先上复杂学习式压缩，先做确定性 masking 与记录回读 |
| [Context Rot](https://www.trychroma.com/research/context-rot)（Chroma 技术报告） | 18 个模型、不同输入长度下性能显著波动；输入变长会降低模型对中段信息的召回 | C（厂商研究报告；非同行评审，任务较合成） | 支持“更短、更相关上下文优于盲目塞满”，也说明压缩阈值不是越低越好 |
| [Microsoft CompactionBench 预印本](https://www.microsoft.com/en-us/research/wp-content/uploads/2026/10/CompactionBench_preprint.pdf) | 分析 1350 万 GitHub Copilot agent 会话/7.6 亿 LLM 调用；同步压缩位于关键路径、打断前缀缓存复用；讨论压缩时机与成本 | B/C（微软研究院预印本，超大私有语料不可复现） | 支持异步/边界处压缩、避免频繁打断前缀；与本仓库自动压缩在 run 边界/阈值触发的设计一致 |

### 3.3 工具 schema、渐进披露与工具错误

| 来源 | 关键事实 | 强度与局限 | 对本题的含义 |
| --- | --- | --- | --- |
| [Anthropic Advanced tool use](https://www.anthropic.com/engineering/advanced-tool-use)（官方工程博客，2025-11-24） | 五服务器 58 工具约 55k token；Tool Search Tool 按需发现工具，例中保留 191,300 token 上下文 vs 传统 122,800；Programmatic Tool Calling 减少中间结果回注；Tool Use Examples 改善参数使用 | C（厂商自报内部测试）；Tool Search 需模型/平台支持，会多一轮选择且改变工具集合 | 工具数多时渐进披露有效；但本仓库 44 个内置工具共约 5.2k token，且 Anthropic 已能前缀缓存，**不能照搬 55k→按需 的大收益假设**；MCP 已经通过 `mcp_list`/`mcp_call` 延迟加载 |
| [Route, Don’t Overload](https://neurips.cc/virtual/2026/loc/sydney/169814)（NeurIPS 2026） | τ-bench 工具空间加到 400 个干扰工具：让单 agent 拿到所有工具，成功率基本在噪声内，但原始 token 成本约 ×4；按轮检索或 prompt caching 消除大部分额外成本；拆子代理 + 子任务检索在 120 工具时提升准确率，但控制实验说明收益来自分解+检索，且依赖模型 | A（NeurIPS 2026；开放权重模型、测试台有限） | 大工具空间主要是成本问题，**缓存/按需检索可缓解**；子代理收益不是普适的，依赖模型与任务结构 |
| [TERSE Tool Catalog](https://zenodo.org/records/19869008)（规范草案） | 典型 MCP 工具定义 JSON Schema 约 100–270 token；50 个工具即 5,000–13,500 token；提出更紧凑的语义标注目录 | C（Zenodo 规范/数据集，非同行评审） | 量级与本仓库 44 工具/5,185 token 一致；但本仓库工具描述仅约 1.9k token，压缩规范带来的绝对节省有限 |
| [MCP Parameter-Description Ablation](https://zenodo.org/records/22844432)（预注册消融数据集） | 将参数级细节从工具描述字符串移入 `inputSchema.properties[*].description`，盲评未发现可测准确率损失，工具描述 token 约减 45% | B/C（Zenodo 数据集，预印本/非正式同行评审；任务域与样本量需复核） | 支持“参数说明归位到 schema、描述只讲何时用”的方向；但本仓库参数 schema 主体是结构 token，描述文本总量小，预计只省几百 token |
| [SWE-agent](https://arxiv.org/abs/2405.15793)（NeurIPS 2024） | 定制 Agent-Computer Interface（ACI）：简洁命令/反馈格式、限制文件查看与编辑器行长、防止错误编辑，显著提升 SWE-bench 解决率 | A（NeurIPS 2024；模型与基准较旧） | 输出格式与错误反馈会影响成功率；截断策略必须和可操作反馈一起设计，不能只砍长度 |

### 3.4 子代理、多代理、模型路由与 effort

| 来源 | 关键事实 | 强度与局限 | 对本题的含义 |
| --- | --- | --- | --- |
| [Anthropic multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system)（官方，2025-06） | 自报 agent 用 token 约为聊天 **4×**、多代理约 **15×**；多代理在内部 research eval 上比单 Opus 高 90.2%；token 使用解释 BrowseComp 80% 方差；建议子代理用独立工具/提示、给摘要与外部存储引用，降低回传 token | C（厂商内部评测与自报；research 任务不同于编码） | 子代理不是免费并行；必须记账、限额、只回传摘要/引用；不得默认把所有任务都拆多代理 |
| [Towards a Science of Scaling Agent Systems](https://arxiv.org/html/2512.08296v3)（arXiv 2025） | 系统比较 independent/decentralized/centralized/hybrid 等架构；通信开销随 agent 数超线性增长，超过中等团队规模后协调效率下降；不同任务/模型有不同最佳结构 | B（预印本，benchmark 与模型有限） | 团队并发上限（本仓库默认 8、深度 3）是必要的，但还应有 token 预算与收敛规则 |
| [RouteMatrix](https://arxiv.org/html/2612.09311)（arXiv 2026） | 领域路由基准：模型池作为实验变量；切离池内最佳模型会丢任务，路由器常学“何时多用哪个模型”而非“哪个任务配哪个模型”；复杂编码任务多轮调用使路由成本分析更难 | B（预印本，2026-12 预印本，未同行评审） | 不支持“上路由器/便宜模型路由即可省钱”的无条件结论；路由必须按任务类别配对 A/B |
| [RouteLLM](https://proceedings.iclr.cc/paper_files/paper/2025/hash/5503a7c69d48a2f86fc00b3dc09de686-Abstract-Conference.html)（ICLR 2025） | 用偏好数据训练强/弱模型路由，降低调用强模型比例同时保持质量 | A（ICLR 2025；偏聊天/单轮偏好，非编码 agent 轨迹） | 可作为远期方向，但当前更缺“真实成本+成功门控”，不宜先上学习式路由 |
| [Anthropic Optimizing for cost and intelligence](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)（官方） | 将 prompt caching 列为通常最大杠杆；在 Anthropic 内部测试中，低 effort 运行、失败再高 effort 重跑，比全部 high effort 成本低约 **40%** 且通过率相同；约 18,000 回中仅 7 回因 max_tokens 截断，建议输出上限可放宽到 64k；用 elapsed time 提示可省 7–47% 时间但可能掉几分；模型升级常降低每解决任务成本 | C（厂商内部测试，方向性非保证）；成本/模型价格随时间变 | 对本题：低 effort 首跑+失败升级值得作为 P2 选项；但**切模型/effort 会打断缓存**（Claude Code 文档/Anthropic 缓存文档），只能在任务边界或独立子会话做；不要把“降 effort”当无质量风险默认项 |
| [Anthropic Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) 与 [Context engineering cookbook](https://platform.claude.com/cookbook/tool-use-context-engineering-context-engineering-tools) | 推荐上下文压缩、结构化记忆、按需工具、保留关键状态与可检索外部记录；工具清理与 compaction 各有适用边界 | C（官方指南/实验 cookbook，非对照论文） | 与前面论文证据一致：分层记忆 + 可回读记录 + 少而稳定的工具上下文 |
| [The Harness Effect](https://ar5iv.labs.arxiv.org/html/2607.06906)（arXiv 2026，Writer 关联作者） | 同一 22 任务/同一评审下，仅更换 orchestration/harness，六个基础模型共用时 token 少 38%、费用少 41%、时间少 44%；质量提升只发生在足够强的模型上 | C（作者公开披露与 Writer 有关联，预印本；22 任务样本小） | 方向上支持“harness 的缓存、压缩、卸载、预算限制”能显著改变成本；但数字不能直接外推到本仓库，需自测 |
| [Measuring the Wrong Number](https://dl.acm.org/doi/10.1145/3843282.3844423)（ACM 2026） | 热门 “talk-like-a-caveman” skill 宣称省 65% token，但在真实多轮编码会话中输出只占约 0.6% token；省输出 token 对会话总成本几乎无意义 | A（ACM 短文/评测）；具体数值依赖工具与工作负载 | 反对以输出长度/单轮 token 降幅作为 KPI；采用每成功任务成本与缓存视角 |

---

## 4. 优先改进排序（P0/P1/P2）

> 说明：预期节省均为**基于公开证据与当前实测的待验证假设**，不是已实现收益。所有真实模型实验须固定模型/effort/环境，记录 provider usage（含缓存读写）、真实账单估算、任务成功与轮次。仓库触点均为只读调查结论，落地需另行实现和测试。

### 优先级总览

| 编号 | 优先级 | 改进 | 预期节省（固定/每轮） | 质量风险 | 工作量 |
| --- | --- | --- | --- | --- | --- |
| P0-1 | P0 | 消息历史缓存断点 + OpenAI 稳定 `prompt_cache_key` + 会话内前缀稳定性 | 固定前缀（第 25 轮快照约 9.7k，当前约 10.2k）已在 Anthropic 命中；历史部分从 1× 输入变 0.1×/0.05× 读取；收益随历史长度/轮次增长 | 低（若只对官方端点、保留逃生开关） | 中 |
| P0-2 | P0 | 每成功任务成本与缓存遥测门控（含子代理） | 不直接省，但让 10–30% 的浪费可见、可回归 | 无 | 小-中 |
| P0-3 | P0 | 常驻记录回读规则 + 压缩后 trace 提醒，并验证依从性 | 为更轻摘要/旧 observation masking 解锁质量保障；直接省 token 小 | 低-中（可能增加检索轮次） | 小 |
| P1-1 | P1 | 按年龄分层的旧 observation masking（保留最新 4k，旧结果折叠到短摘要+trace） | 每个旧工具结果从约 1,004 降到约 250 估算 token；每 20 个旧结果约省 15k 上下文的估算占用（缓存后账单折扣需实测） | 中-高（截断过狠会掉成功率） | 中 |
| P1-2 | P1 | 压缩摘要模型重写的成本/时机门控 | 每次压缩省一笔摘要请求（按 48k 字符 digest 上限推算约 12k–29k 输入 token + 最多 2k 输出）；同时减少摘要丢信息 | 中（摘要质量/召回） | 中 |
| P1-3 | P1 | 缓存预热 ROI 门控 | 避免每 5 分钟对最多 3 个闲置会话重复重放完整前缀；抵消部分 cached-read 与输出 token 开销 | 低-中（缓存变冷可能更贵） | 小 |
| P1-4 | P1 | 子代理 token 记账、预算与诚实输出契约 | 防止多代理 4×–15× 级别的失控；修正 >20k 输出“见事件”却丢失的缺口 | 中（预算过严会截断任务） | 中 |
| P1-5 | P1 | 多模态真实 token 估算接入压缩/监控 | 不直接省；避免低估导致超限、异常费用与压缩失灵 | 低（估算模型需校准） | 中 |
| P1-6 | P1 | 结构化可恢复错误（参数校验/权限/路径/超时提示） | 减少失败重试与重复工具调用；针对 84% 成本方差的轮次因素 | 低-中（错误提示变长） | 小-中 |
| P2-1 | P2 | 内置工具渐进披露 / 会话级工具 profile | 若 44 工具降到 15–25 个，固定 schema 可省约 2–3k 估算 token/请求；缓存命中时只有 0.1× 等效成本 | 中-高（工具选择失败、额外轮次、前缀变化） | 大 |
| P2-2 | P2 | 工具描述/参数描述微精简 | 文字总量约 1,890 估算 token，实际可无损省的空间是数百 token 级 | 低（需防参数误用） | 小 |
| P2-3 | P2 | 任务级低 effort→失败升级 / 只读子代理降档 | 厂商内部测试低 effort+失败重跑约省 40% 成本且同通过率；本仓库未验证，可能 0–30% | 中-高（难题多轮、切换打断缓存） | 大 |
| P2-4 | P2 | 重复只读工具调用/结果去重引用 | 对相同参数且文件未变的读取返回短引用而非全文，省输出与后续重放；仅覆盖重复调用场景 | 低-中（过期/失效逻辑） | 中 |

### P0（先做，风险最低/证据最稳）

#### P0-1 消息历史前缀缓存与稳定缓存键

- **预期节省**：固定 `tools + system`（第 25 轮约 9.7k，当前约 10.2k token）在 Anthropic 已由 system 断点覆盖；但当前只有 system 被标记 `cache_control`，后续历史输入无断点。按 Anthropic 官方机制，在消息末尾/自动顶层加断点后，每轮前缀可由缓存读取（约 0.1× 输入价）替代重新计费；OpenAI 自动缓存依赖稳定前缀与稳定路由，补 `prompt_cache_key` 可能提升旧模型路由稳定性。收益不固定，随会话轮次/历史长度增长；对首轮或缓存冷启动无收益，且有 1.25× 缓存写入溢价（5 分钟 TTL），短会话可能不划算。
- **质量风险**：低。只改请求元数据/块结构，不改提示内容；风险在第三方兼容端点不接受 `cache_control`/新字段或改变消息块形状导致网关丢缓存。需保留 `prompt_caching=False` 逃生开关与主机白名单。
- **仓库触点**：`backend/budian_harness/providers/anthropic_messages.py:248-259`（现在只给 system 块断点；加消息断点/顶层自动缓存需构造消息块）、`providers/openai_chat.py:143-207`、`providers/openai_responses.py:368+`（加稳定 per-session key/缓存选项，保持请求主体不变）、`runtime.py` 历史投影（保证每轮前缀字节稳定，不重排工具/提醒）。
- **护栏/测试**：只在官方/已知支持主机默认启用；消息内容与 tools 形状不变；`prompt_caching=False` 回归；请求体快照断言（system/tools 在前、messages 字节不被改写）；对模拟网关返回 400/marker 被丢弃时能降级；记录 `cache_read_input_tokens` 与 `cache_creation_input_tokens`（Anthropic）或 `cached_tokens`/`cache_write_tokens`（OpenAI）。测试入口可沿用 `test_round20_prompt_cache_and_tool_errors.py`、`test_prefix_cache.py`，新增消息断点/缓存键契约测试。
- **A/B 测量**：同一会话脚本（长历史、多工具）分别在“仅 system 断点”vs“system+消息断点/自动缓存”下跑；看 provider 返回的 `cached_tokens/prompt_tokens`、`cache_write` 量、总输入/输出 token、轮次、成本估算与任务成功。控制工具/模型/effort 不变，至少 3 次重复；同时测试短会话（1–2 轮）确认写入溢价没有净亏。

#### P0-2 每成功任务成本、缓存与轮次遥测门控

- **预期节省**：不直接省 token；是防止“假节省”和发现浪费的前置设施。基于公开证据，真正可优化的空间常在轮次、历史重放、缓存失效和子代理重复，不在单轮输出。
- **质量风险**：无（只读观测/报告）；注意不要用估算值替代 provider bill。
- **仓库触点**：`docs/eval-suite.md`、`backend/scripts/eval_suite.py`、`backend/scripts/behavior_eval.py`、`session_stats.py`、`store.py`、`runtime.py` 的 run/usage 事件、子代理 `agent.completed` 事件；`docs/capability-baseline.json` 基线更新流程。
- **护栏/测试**：沿用 `usage_source`、`billing_source == "mock"` 排除、按 `(run_id, step)` 去重、缓存命中率按聚合 token 计算等既有契约；新增 `cache_write_tokens`、每轮 `prompt_tokens` 分布、每子代理 token 归因；离线契约测试 + 真实模型运行分离，不把 mock 写进真实基线。
- **A/B 测量**：12 题 `eval_suite`（fix/implement/refactor/doc/long-context）同模型/effort/环境，每题多次；报告字段：`success/verified`、`tokens.prompt/completion/cached/reasoning`、`cache_hit_rate`、`cache_write`、`rounds`、`tool_calls`、`compactions`、`duration_s`、按模型定价的每成功任务成本。把“成本回退 >X% 且质量无提升”设为门控（docs 里 D3 的 10% 门槛尚未实现，可先作为报告 alarm，再决定是否阻断）。

#### P0-3 常驻记录回读规则与压缩后提示

- **预期节省**：直接 token 节省有限（新增规则约几十 token）；核心价值是让旧 observation masking/更轻摘要不会伤害质量。若按“You Don’t Need Long Context”的结果，明确搜索指令能把依赖旧历史的回答从约 22–35%（仅压缩后上下文）提升到 81–94%（完整记录+搜索，厂商自测）；本仓库已有 `read_history` 与 `search_history` 及事件 trace，只缺普适规则与依从性度量。
- **质量风险**：低-中。模型可能过度调用 `read_history`，增加轮次；提示过长会占固定 token；需限定“细节不在摘要/被截断时才查”。
- **仓库触点**：`backend/budian_harness/prompt_guidance.py`（常驻规则；当前压缩交接 `runtime.py:675-680` 已有 `use read_history with trace IDs`，但普通 4k 视图/历史裁剪只在工具输出尾部有标记，未成为一般规则）、`runtime.py:build_context_reminder` / 压缩摘要提醒、`tools/history.py` 工具描述。
- **护栏/测试**：规则限一句；不泄露内部事件 ID 格式给无关场景；压缩后摘要/提醒仍保留 trace；测试 `tests/test_compaction_quality.py`、`test_history*`、`test_round12_tool_model_view.py` 等回归；新增行为题：给定被截断的旧工具结果与一个问题，要求必须调用 `read_history` 找回细节，验证工具调用与最终答案。
- **A/B 测量**：在 `eval_suite` 的 `long_context_needle`/`long_context_logs` 之外增加“压缩后回忆”题（强制触发压缩，问旧细节/旧约束）；对比无规则/有规则/有规则+压缩后 trace 列表，统计成功率、额外 `read_history` 次数、轮次、tokens。

### P1（完成 P0 度量后按顺序验证）

#### P1-1 按年龄分层的旧 observation masking

- **预期节省**：当前每个 >4,000 字符的工具结果无论多旧都以约 1,004 token 的 4k 视图留在历史里；若把“较旧且非最近一轮”的结果进一步压到约 600–1,000 字符（约 150–254 ASCII 估算 token），每个旧结果可省约 750–850 估算 token 的上下文占用；例如 20 个旧结果约省 15k–17k 估算上下文 token（若命中前缀缓存，账单等效约为 1.5k–1.7k token 量级，需按供应商缓存率实测，不能直接当账单节省）。这还未计入减少后续长上下文注意力/失败轮次的间接收益。
- **质量风险**：高，必须严格限定。Where the Tokens Go 显示对所有结果一律截断到 600 字符会把成功率从 98.6% 拉到 47.2%；Complexity Trap 的 masking 是“省略旧 observation”而非随意压缩所有结果。旧结果也可能是唯一证据。
- **仓库触点**：`context.py:_project_tool_result_content`（489 起）、`compact_tool_model_view`（471 起）、`runtime.py:_project_history_content`（1740 附近）与 `_history_messages`（1782 起）；`SHELL_MODEL_VIEW_CHARS=4_000`。
- **护栏/测试**：绝不折叠当前轮/最近 K 轮（K 可配置，先取 4–6 轮）；保留错误/状态/退出码/截断标记与 trace；保留 head+tail；`read_history` 必须可读回；先对 `shell`/`web_fetch` 等大输出启用，`read_file`/`grep` 需验证；属性测试验证不破坏 untrusted envelope 配对与小结果不变；所有 agent 轨迹用 mock 回放确定性测试。
- **A/B 测量**：使用 12 题中 fix/refactor/long-context 子集 + 自建超长工具轨迹（至少 20 轮、含失败日志/文件读取），对比“4k 全部保留”vs“最近 K 轮 4k、旧结果 N 字符”；指标：成功率、轮次、`read_history` 调用次数、tokens、成本/成功、压缩次数。

#### P1-2 压缩摘要模型重写的成本/时机门控

- **预期节省**：每次触发模型摘要重写都会发一笔独立摘要请求：`max_tokens=2000`，digest 上限 48,000 字符；按字符上限估算输入约 12,000（ASCII）至 28,800（纯 CJK）token（未计上一版摘要/模板），再加最多 2,000 输出 token。当前目录主模型多为 1M 上下文、阈值 75%，默认触发较晚，但自定义小上下文或未来模型上会频繁出现；manual `/compact` 必然触发。另外 Compact-Bench 显示摘要可能丢 5–64% 可解修复与反复细节。
- **质量风险**：中。取消/延迟模型摘要可能降低手工 `/compact` 的语义质量；保留确定性摘要可能更机械但更忠实；需要召回与续跑测试。
- **仓库触点**：`runtime.py:1399-1463`（`_generate_summary`）、`runtime.py:1527+`（自动 refine）、`runtime.py:2037-2135`（manual compact）、`summary_memory.py`（模板/约束保护/摘要上限）。
- **护栏/测试**：配置开关（如 `compaction_summary_mode=deterministic|model|off`，默认保持现状）；仅当 digest 非空且超过最小阈值才调用；保留 `rewrite_drops_constraints` 与模板校验；manual `/compact` 与 auto 分开策略；验证 `after_tokens < before_tokens` 防压缩膨胀（`runtime.py:2135`）；测试 `test_compaction_quality.py`、`test_summary_memory.py`、`test_context.py`。
- **A/B 测量**：在受控触发压缩的长会话上比较：确定性摘要 vs 模型摘要（当前）vs 延迟到自然边界；指标：摘要 token 数、总成本（含摘要请求）、任务续跑成功率、旧约束/文件/命令回忆率、压缩次数。若模型摘要质量收益不抵成本，再考虑默认改为手动/自然边界触发。

#### P1-3 缓存预热 ROI 门控

- **预期节省**：`prewarm.py` 默认每 300 秒对最近 3 个会话重放完整前缀 + “OK”（`max_tokens=1`）。若前缀命中缓存，每次只花 cached-read 费 + 1 输出 token，单次看似很小；但长时闲置会话 3 个×每 5 分钟会持续产生 cached token 与请求，且对 TTL 更长（OpenAI 30m/5–10m 惯性；DeepSeek 自动磁盘缓存）或用户已离开的场景是浪费。关闭/按供应商门控可省掉这些无收益请求。
- **质量风险**：低-中。若关闭后恰逢 5 分钟 TTL 过期，下一次真实请求可能按未缓存输入重算，反而更贵；所以应按“是否很快有下一轮”与“供应商 TTL/计费”自适应，而不是全局关。
- **仓库触点**：`backend/budian_harness/prewarm.py`、`config.py:120-129`、`app.py:837-857,1572,2835`、设置页/`ui` 不动（本轮仅调研，未来后端开关）。
- **护栏/测试**：默认保留但不改变现有行为前先测量；增加按供应商/TTL 门控与活跃会话条件；`prewarm` 本身不写事件、不并发会话的约束不变；单测 stats 计数与跳过逻辑；预算上限（每小时最多 N 次/最多 M token）。
- **A/B 测量**：统计一段真实使用期的 `prewarm` attempts/ok/skipped/prompt_tokens/cache_hit_tokens 与接下来真实请求的 `cache_read` 增量；对比开启 vs 仅 Anthropic 开启 vs 关闭，观察总账单与首 token 延迟。

#### P1-4 子代理 token 记账、预算与诚实输出契约

- **预期节省**：不是立即省固定 token，而是防止多代理失控（Anthropic 自报 15× 聊天 token）并让委派决策可证伪。当前子代理继承父模型/effort，`pending` 并发最多 8、嵌套深度 3；子代理自己的长轨迹不进入父上下文（这是节省点），但父会话仍承担其回传与唤醒轮次。加预算/告警可在长任务中阻止无底洞式重试；第 25 轮已修复 >20,000 字符事件截断的通知诚实性（见上表与 `runtime.py:_notify_parent`），避免“以为全文可回读”的隐性失败；预算与分段报告约定仍待落地。
- **质量风险**：中。硬预算可能截断合法长任务；应先做软告警/可见预算，再考虑强制上限与返工。
- **仓库触点**：`runtime.py:_notify_parent`（5864-5972，尤其 `output[:20_000]` 与 4,000 字符摘要）、`spawn_agent`（6037+）、`assignments.py`、`session_stats.py`、`eval_suite.py` 的 `per_run`/usage 聚合、`agent.completed` 事件。
- **护栏/测试**：子代理 token 归因不能丢失、不能重复计入父会话；mock provider 不计真实成本；预算/超限应发事件/状态而非丢结果；修复事件存储（可按 `max_stored_tool_chars` 或外置文件保存完整输出并给出可读指针），同步更新提示文案与测试；保持父会话对子代理输出的 untrusted 声明与信封（B8 回归：17 passed 既有）。
- **A/B 测量**：多代理任务集（可并行探索的研究/修复任务）+ 单代理对照；记录每子代理 prompt/completion/cached token、总轮次、回传字符、父会话 token、成功率与每成功任务成本；先证明“拆子代理净省/提质”，再考虑降档默认值。

#### P1-5 多模态真实 token 估算接入

- **预期节省**：不直接省；修正当前按路径文本估算图片的严重低估，避免多模态会话越过上下文却未触发压缩、或成本面板失真。对大图/截图任务可避免一次昂贵超限重试。
- **质量风险**：低。估算偏差可能导致提前压缩；应标注为估算并在真实 usage 可用时校准。
- **仓库触点**：`context.py:868-881`、`runtime.py:2005-2013`、`context.py:estimate_tokens` 相关调用（压缩阈值/摘要/`after_tokens`）、`media.py` 图片尺寸信息。
- **护栏/测试**：按模型族/图片尺寸计算保守上界或至少 ≥固定 token 下限；未知尺寸用安全默认值；`compact_events` 的 before/after token 估算与真实 usage 对照测试；避免在压缩后把 base64 图片重新塞入历史（`context.py:643-644` 已有注释）。
- **A/B 测量**：带截图的会话在修复前后记录 `prompt_tokens`/实际上下文窗口占用、压缩触发时机、超限错误率；验证不出现过度压缩（无图/小图会话 token 估算不变）。

#### P1-6 结构化可恢复错误

- **预期节省**：减少失败工具调用的重试/重复轮次；公开证据表明轮次解释大部分成本方差，具体节省取决于当前错误率，需要埋点。现代码已对未知工具做 `difflib` 近似建议、非法 JSON 参数报工具名/未执行/重试提示；可扩展到参数类型/范围/缺失必填、权限拒绝、路径不存在、shell 超时与输出截断后的下一步提示。
- **质量风险**：低-中。错误信息过长会占上下文；提示不得泄露密钥/内部路径或伪造成功；不要把内部异常堆栈直接交给模型。
- **仓库触点**：`tools/base.py`、`tools/files.py`、`tools/shell.py`、`tools/web.py`、`permissions.py`/`permission_rules.py`、`runtime.py` 工具执行/参数解析路径；既有 `test_round20_prompt_cache_and_tool_errors.py` 是起点。
- **护栏/测试**：错误消息有最大字符上限；与权限/安全拒绝语义一致（拒绝不因“可恢复提示”变成绕过）；对参数校验构造属性/随机测试；记录重复失败调用次数作为观测指标。
- **A/B 测量**：在 12 题 `eval_suite` + 人为注入工具失败（只读路径错误、非法参数、超时）的脚本中对比错误文案版本；看首错后修复率、重复同一错误次数、总轮次、tokens、成功率。

### P2（有证据但收益/风险比需更多数据）

#### P2-1 内置工具渐进披露 / 会话级工具 profile

- **预期节省**：当前 44 工具固定 schema 5,185 估算 token/请求，是固定前缀最大项；如果按会话模式/任务类型稳定减到 15–25 个工具，按比例约省 2,000–3,500 估算 token/请求（固定前缀从当前约 10.2k 降到约 7–8k 量级；具体需按实际工具集重测）。但在 Anthropic 已缓存固定前缀时，后续轮次等效成本约 0.1×；对无缓存/缓存失效的 DeepSeek 未命中或 OpenAI 冷启动价值更大。MCP 已通过 `mcp_list`/`mcp_call` 做到名称列表+按需加载（`runtime.py:637` 附近），可作为内置工具参考。
- **质量风险**：中-高。证据显示工具检索/动态切换可能增加一轮选择、漏触发或改变工具集合打断前缀缓存（Anthropic 文档与 Claude Code 缓存文档都强调工具定义变化会失效缓存）；[Anthropic Advanced tool use](https://www.anthropic.com/engineering/advanced-tool-use) 的按需发现主要针对 55k–134k token 级的大目录，本仓库 5.2k 小目录不能直接外推大收益。
- **仓库触点**：`tools/registry.py`、`tools/__init__.py`、`tool_ir.py`、`runtime.py` 工具集构建（`READ_ONLY_TOOLS` 已有只读子代理子集）、`prompt_guidance.py` 工具使用说明；如做渐进披露需新增稳定工具 profile/延迟定义机制，并保持 `tool_ir` 契约。
- **护栏/测试**：先做离线 profile 测量与 mock 工具选择回归；工具 profile 在同一会话内**不变**，不因 MCP 连接/权限变化动态改工具列表；保留 `strict`/schema 根约束与未知工具提示；真实 A/B 必须看成功率与额外轮次，不只看 schema 字节。
- **A/B 测量**：同一 12 题+额外“需要浏览器/子代理/计划”的工具丰富任务，比较完整 44 工具 vs coding profile；指标：成功率、首轮工具选择正确率、额外探索轮次、schema token、总成本/成功。

#### P2-2 工具描述/参数描述微精简

- **预期节省**：工具描述 1,183 + 参数描述 707 ≈ **1,890 估算 token** 的文本总量；无损精简/去重最多触及其中一部分，现实可能只有数百 token/固定请求。相比 P2-1 的数千 token 与 P1 masking，收益小；仅在无缓存端点占比高或顺手做时值得。
- **质量风险**：中。参数说明被删可能提高参数错误率；本仓库大量工具的契约依赖描述语义（如 `spawn_agent`、`schedule_task`）。不要用短 description 替换必要契约；mcp 参数细节可归位到 schema 属性描述（参考 [MCP Parameter-Description Ablation](https://zenodo.org/records/22844432)，但样本与预注册结论需独立复核）。
- **仓库触点**：`tools/*.py` 各工具 description/JSON schema、`docs/token-budget.md` 基线、`tool_ir.py` 渲染器、`tests/test_tool_ir.py` / `test_tool_schema*` 契约。
- **护栏/测试**：保留所有必需参数/枚举/默认值/限制语义；固定成本测试阈值只能收紧不能隐藏工具；真实模型参数错误率 A/B；不要为了 token 删掉错误恢复信息。
- **A/B 测量**：对参数易错工具（`spawn_agent`、`schedule_task`、`mcp_call`、`read_history`）做参数填写正确率高对比 + 固定 schema token/字节；无显著收益则放弃。

#### P2-3 任务级低 effort→失败升级 / 只读子代理降档

- **预期节省**：Anthropic 内部测试显示低 effort 首跑、失败失败再 high 重跑，比全部 high 省约 40% 成本且通过率相同（[官方页](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)，C）；但这是供应商内部、不同模型/任务的测试，且 **effort 切换在多数模型上会打断缓存**，只能任务边界/独立子会话尝试。只读研究子代理也可用更低档模型/effort，但子代理的收益依赖模型与任务（Route, Don’t Overload / RouteMatrix）。
- **质量风险**：中-高。RouteMatrix 预印本显示路由器常不能稳定省钱；低 effort 对难题可能增加轮次甚至失败；子代理降档可能使其无法完成探索。
- **仓库触点**：`budian_harness/model_capabilities.py`（effort tiers/`wire_effort`）、`providers/router.py`、`runtime.py` 子代理 model/effort 继承、`providers/effort.py`、`config.py`、UI 设置（未来需要，但本轮不动 UI）。
- **护栏/测试**：默认不变；按任务类别/成功率为门控的 opt-in；不在同一会话中途切 effort/model（除非缓存失效成本已计入）；子代理独立会话可切但要在 `agent.completed` 记账；A/B 必须含任务成功率、每成功成本与缓存命中。
- **A/B 测量**：12 题按难度分层，low 首跑 + 失败升级高 effort vs 全 high；记录首跑成功率、升级率、总成本/成功、轮次、缓存读/写；离线先按 provider price 估算，再小规模真实跑。

#### P2-4 重复只读工具调用/结果去重引用

- **预期节省**：仅命中“同一会话内相同参数 + 文件/状态未变”的重复只读调用（如反复 read_file 同一段、list_dir、repo_map、grep）。当前已有工具循环检测（`tool_loop_reminder_at=3`、`tool_loop_abort_at=5`，`config.py:91-94`），但首次重复仍会返回完整结果；若第二次起返回短引用/同事件指针，可省输出与后续历史重放 token。收益取决于实际重复率，需从事件流统计先证明存在。
- **质量风险**：低-中。失效判断错误会返回陈旧内容；shell 命令非幂等不可轻易缓存。
- **仓库触点**：`runtime.py` 工具执行/历史投影、`tools/files.py`（mtime/大小指纹可复用）、`tools/base.py`、事件 trace。
- **护栏/测试**：仅对白名单只读工具；按文件 `(mtime_ns,size,inode)` 或内容 hash 失效；返回“与事件 evt_X 相同 + 参数 + 时间”并保留 `read_history`；任何写操作后清空/失效；属性测试（修改文件后不命中、不同 offset 不误判）；不做跨会话缓存。
- **A/B 测量**：从真实/回放事件统计重复调用占比；脚本化重复读取任务比较去重前后 tokens、轮次与结果正确性。

---

## 5. 风险与反例

### 5.1 假节省 / 被误导的指标

- **只统计输出 token**：真实编码 agent 中输出仅约 0.6% 会话 token（[Measuring the Wrong Number](https://dl.acm.org/doi/10.1145/3843282.3844423)）；压缩回答、让模型“少说话”几乎不改账单。`eval_suite` 虽记录 prompt/completion，但决策指标应是**每成功任务成本**。
- **只看本地估算或压缩前后 token**：`estimate_tokens` 按字符/类别近似，不是 tokenizer；本地减少 38.4% 工具输出 token 仍可能因缓存 traffic 与额外轮次让账单 +6.8%（[Token Reduction Is Not Cost Reduction](https://arxiv.org/abs/2607.12161)）。
- **忽略缓存写入与 TTL**：Anthropic 5m 缓存写入约 1.25×，读取 0.1×；极短会话/频繁失效时“开缓存”可能不省；prewarm 也产生 cached read 与请求开销。要看到 `cache_creation_input_tokens`/`cache_write_tokens`，不能只看 `cached_tokens`。
- **总 token 降低但成功率下降**：截断到 600 字符成功率 98.6%→47.2%（[Where the Tokens Go](https://aclanthology.org/2026.realm-1.24/)）；压缩摘要损伤 5–64% 修复（[Compact-Bench](https://arxiv.org/abs/2610.31710)）。必须质量门控，不能让“tokens 降了”把失败任务算成收益。
- **平均 observation 大小**：TurnCost 显示轮次解释 84% 成本方差，平均 observation 仅 4%；把优化精力全放在压缩平均日志大小是次优的。

### 5.2 破坏前缀缓存的反模式

- 在系统/工具/历史前部插入每轮变化内容（时间戳、随机 ID、动态 roster/goal、动态工具列表、每轮重写的摘要）。本仓库已把动态内容放进尾部 `context-reminder`（`runtime.py:661-680`），**不要回退**。
- 会话中途切模型、切 effort、增删工具定义（Claude Code/Anthropic 文档说明会重建前缀缓存；新模型某些代可能保持，但需按实际模型验证）。工具多变体应在任务/会话边界选好。
- 动态 MCP 工具每次请求变化；当前 MCP 名称列表放 system、schema 通过 `mcp_list` 按需读取，基本避免工具集变化，应保持该设计，不把 MCP 工具直接塞进前缀。
- 不一致的消息序列化/工具排序/提醒重写：`runtime.py` 的 `_history_cache`、图像前缀复用与历史投影已有针对前缀稳定性的测试，改动需跑 `test_prefix_cache.py`、`test_round15_history_prefix_cache.py`、`test_round18_image_boundary_cache.py` 等。
- 在第三方 Anthropic 兼容端点上默认注入 `cache_control`：可能 400 或静默丢标记；现有主机白名单+显式开关是对的，不要扩大默认范围而不验证。

### 5.3 伤害质量/能力的反模式

- **一刀切激进截断**（600 字符/删掉旧 observation）：公开证据明确会掉成功率；旧 observation 折叠必须保留关键状态、错误、退出码与 trace。
- **只留 LLM 摘要、删掉原始记录**：Compact-Bench 显示反复细节大量丢失；本仓库保留 append-only 事件与 `read_history` 是优势，必须保留，不能为了存储/上下文清理删除事件。
- **过度压缩系统指南/删除工具能力**：本仓库 system 已通过 round24 去重（约 −2.5–2.8%），进一步微调收益小且可能破坏行为契约；不能以“省 token”为由删功能、删安全/诚实规则。
- **压缩摘要重写无上限/无约束**：模型摘要可能丢用户约束；需保留 `rewrite_drops_constraints` 与模板检查，并把摘要请求 token 计入成本。
- **子代理无预算/无归因**：多代理 token 可放大一个数量级，且子代理失败/返工仍消耗父会话轮次；先记账、软预算、输出契约，再谈默认降档。
- **过强/过早模型路由**：路由研究（RouteMatrix/RouteLLM）并未证明在编码 agent 上稳定省钱；低 effort 可能增加轮次并打断缓存。

### 5.4 本仓库特有的已知风险/缺口

1. ~~`runtime.py:5925` 子代理事件 `output` 截到 20,000 字符，但回传摘要说“完整内容见事件”；>20k 时不可回读全文，需修复或更改文案。事件备注称原始完整输出未截断，但代码确实截了。~~ **已在第 25 轮修复**：事件记录 `output_chars`/`output_truncated`；父通知在超过 20,000 字符时明确“仅保存前 20,000 字符，其余未保存”，并提示分段发送或落盘（`runtime.py:_notify_parent`、`tests/test_round25_child_output_honesty.py`；见 `docs/backlog.md` 与 `docs/token-budget.md` 第二十五轮）。
2. 图片 token 仍按路径文本估算（`context.py:868-881`、`runtime.py:2005-2013`），多模态可能低估并延迟压缩。
3. ~~`docs/token-budget.md` 的 guidance/system 数字有轻微滞后（4,461/4,654 vs 当前复测 4,349/4,543）；不应把旧值当精确账单。~~ **已对齐**：`docs/token-budget.md` 的 2026-12-22 当前实测已记为 guidance 4,780 / system 4,973（19,104 / 19,864 字符）；本报告 2.1 为第 25 轮快照（4,349 / 4,543）。
4. `docs/eval-suite.md:129-135`：12 题真实基线未重跑，且 D3 10% 门控未实现；任何优化结论在真实模型基线完成前只能算“方向性”。
5. `prewarm` 默认开启且全供应商、全部最近会话生效；需真实使用数据验证 ROI，特别是 DeepSeek 自动缓存/OpenAI 长 TTL 与用户离开场景。
6. `docs/round3-efficiency-quality-report.md` 末尾列出残余：runtime 图片估算、schema token 仍在工具描述侧等；本轮补充了量化：描述文字并非 schema 大头（结构约 3,295 / 5,185）。

---

## 6. 评测 / 实验设计

### 6.1 离线（无真实账单，必须确定性与快）

1. **固定成本快照**：44 工具 schema 字节/token、`build_guidance`/`build_system_prompt`（main/child/low/medium/high/ultra/persistent）快照；任何工具/提示改动显式更新阈值，禁止悄悄增长。
2. **缓存请求体契约**：Anthropic 消息断点/顶层自动缓存、OpenAI `prompt_cache_key`、`prompt_caching=False`、第三方端点默认不开、无 system 不注入空块；测试改后的 messages/tools 形状与字节稳定。
3. **上下文投影属性测试**：`compact_tool_model_view`/`_project_history_content` 对大小、多字节、存储截断、untrusted 信封、trace 指针、大小阈值随机输入满足不变量；4k 视图、历史与当前轮一致；子代理 >20k 输出修复后事件/摘要/回读三者一致。
4. **压缩/召回测试**：`test_compaction_quality.py`、`test_summary_memory.py`、`test_context.py`、`test_acceptance_compaction.py` 等；新增压缩后问答/旧约束保留/文件变更状态题，避免只看 `after_tokens`。
5. **评测契约**：`tests/test_eval_suite_contract.py`、`scripts/test_behavior_eval.py` 离线保持绿灯；新增 cache_write/每子代理/每成功成本字段的契约测试。

### 6.2 真实模型 A/B（唯一能证明省钱又保质的层级）

- **任务集**：先用 `backend/scripts/eval_suite.py` 12 题（5 类）作为主门控，确保同一模型、同一 effort、同一工作区/环境；另加：
  - 长会话/压缩后回忆题（触发自动/手动压缩后询问旧细节与旧约束）；
  - 重复调用/失败恢复题（相同读请求、非法参数、路径不存在、超时）；
  - 子代理任务（并行探索/多文件修复）单代理 vs 子代理对照。
- **重复与配对**：同题同 seed/环境，每配置至少 3 次重复；报告每任务成功/失败与失败原因，不只看平均值；配对比较成本与成功率。
- **记录字段**：
  - 质量：`success`、`verified`、`failure_reason`、`stop_reason`、最终测试退出码；行为评测的诚实性标记；
  - 成本：`prompt_tokens`、`completion_tokens`、`cached_tokens`、`cache_write_tokens`、`reasoning_tokens`、按模型价目表（`docs/provider-facts.md` 或最新官方价格）计算的每成功任务成本；
  - 轨迹：`rounds`、`tool_calls`、`tool_results`、`compactions`、`duration_s`，子代理 per-agent token；
  - 缓存：`cache_hit_rate`（既有口径）+ cache write 量 + 每轮 prompt token 曲线；真实 provider usage 优先于 `estimate_tokens`。
- **验收规则（建议）**：
  - 质量不得下降（配对任务通过率不显著变差；关键类别 fix/refactor/long-context 不退化）；
  - 每成功任务成本显著下降才算收益；若质量不变但成本回退 >10%（或超过重复测量波动），阻止默认开启；
  - 新机制默认 opt-in 或 switch 可回退；真实模型跑前先跑离线契约与目标回归，不全量跑套件（本轮按要求不跑）。
- **实验顺序**：先基线与 P0-2（测量）→ P0-1（消息缓存/缓存键）与 P0-3（回读规则）→ P1-1/1-2/1-3/1-4 → P2 视结果；每项一次只引入一个主要变量，避免互相掩盖。

### 6.3 关键指标公式

- 缓存命中率（已有）：`cached_tokens / prompt_tokens`（若 provider 分离缓存读/写，也同时报告 `cache_read / (cache_read + cache_write + uncached_input)`，避免分母口径误读）。
- 每成功任务成本：`Σ(各 run 的 provider-billed cost) / Σ(success)`；失败任务成本必须计入分子（否则“把难题失败变成更早放弃”会假省）。
- 每轮输入成本/增长：记录每轮 `prompt_tokens`、`cached_tokens`、`cache_write_tokens` 与新增输出的关系，验证是不是“缓存读取替代了重复输入”，而不是任务被截断。
- 回读效率：`read_history` 调用次数/成功任务、压缩后回忆成功率、因重复调用失败率；与 tokens/轮次共同看。

---

## 7. 局限

- 本调研未调用真实模型、未跑全量测试、未改任何代码；所有“预期节省”是待验证假设，非本仓库实测收益。
- `estimate_tokens` 是确定性字符近似，与各供应商 tokenizer/缓存计费不同；本报告已区分“估算 token”与“provider usage/账单”。
- 公开证据中 2025–2026 年的预印本、workshop、厂商自报占比较大；部分实验局限在 SWE-bench/DeepResearch/合成工具任务，不能直接外推到本仓库的普通编码、真实多模态、长会话与多供应商混合。
- 本次网络检索有 1 次搜索调用失败、1 次 PDF 抓取失败；已用小型重试与其他来源交叉核对，未逐篇获取所有论文全文（部分数字来自摘要/搜索片段）。带“厂商/公司关联”的来源（Anthropic 博客/内部评测、CtrlB 作者、Writer 关联 Harness Effect、PointFive 作者）均按 C 级看待。
- 评测基线限制：`docs/eval-suite.md` 明确 12 题真实模型基线未重跑，只有 2 题历史数据；因此即使实现 P0/P1，也需先建立可重复的真实模型基线再宣称收益。

---

## 8. 来源清单

### 官方文档 / 供应商资料（A/C）

1. [Anthropic Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
2. [Anthropic Optimizing for cost and intelligence](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)
3. [Anthropic Advanced tool use](https://www.anthropic.com/engineering/advanced-tool-use)
4. [Anthropic Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
5. [Anthropic How we built our multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system)
6. [Anthropic Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents)
7. [Anthropic Context engineering cookbook](https://platform.claude.com/cookbook/tool-use-context-engineering-context-engineering-tools)
8. [OpenAI Prompt caching（中文）](https://developers.openai.com/zh-Hans/api/docs/guides/prompt-caching)
9. [DeepSeek Context Caching on Disk](https://api-docs.deepseek.com/news/news0802.md)
10. [DeepSeek Models & Pricing](https://api-docs.deepseek.com/quick_start/pricing/)

### 论文 / 会议 / 预印本 / 研究报告（A/B/C）

11. [SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering](https://arxiv.org/abs/2405.15793)
12. [The Complexity Trap: Simple Observation Masking Is as Efficient as LLM Summarization for Agent Context Management](https://arxiv.org/html/2508.21433v3) · [NeurIPS 2025](https://neurips.cc/virtual/2025/loc/san-diego/131688)
13. [Where the Tokens Go: A Measured Anatomy of LLM Agent Trajectory Costs](https://aclanthology.org/2026.realm-1.24/)
14. [Measuring the Wrong Number: Cost-Aware, Correctness-Gated Evaluation of Efficiency Claims in Multi-turn Agentic Coding](https://dl.acm.org/doi/10.1145/3843282.3844423)
15. [RouteLLM: Learning to Route LLMs from Preference Data](https://proceedings.iclr.cc/paper_files/paper/2025/hash/5503a7c69d48a2f86fc00b3dc09de686-Abstract-Conference.html)
16. [Route, Don’t Overload: Large Tool Spaces Are a Cost Problem, and the Payoff of Subagents Depends on the Model](https://neurips.cc/virtual/2026/loc/sydney/169814)
17. [Context Rot: How Increasing Input Tokens Impacts LLM Performance](https://www.trychroma.com/research/context-rot)
18. [Don’t Break the Cache: An Evaluation of Prompt Caching for Long-Horizon Agentic Tasks](https://ar5iv.labs.arxiv.org/html/2601.06007)
19. [The Harness Effect: How Orchestration Design Sets the Token Economics of Enterprise Agentic AI](https://ar5iv.labs.arxiv.org/html/2607.06906)
20. [Compact-Bench: Measuring What Context Compaction Costs Long-Horizon Coding Agents](https://arxiv.org/html/2610.31710)
21. [You Don’t Need Long Context, You Need the Record](https://arxiv.org/html/2611.39334)
22. [TurnCost: Turns, Not Observations: Cache-Aware Loop Engineering for Coding Agents](https://arxiv.org/html/2610.15093)
23. [Token Reduction Is Not Cost Reduction: An Empirical Study of End-to-End Efficiency in API-Based Coding Agents](https://arxiv.org/html/2607.12161)
24. [Towards a Science of Scaling Agent Systems](https://arxiv.org/html/2512.08296v3)
25. [RouteMatrix（模型路由基准，模型池作为实验变量）](https://arxiv.org/html/2612.09311)
26. [ACON: Optimizing Context Compression for Long-horizon LLM Agents](https://ar5iv.labs.arxiv.org/html/2510.00615)
27. [TERSE Tool Catalog (TTC) — Extension Specification v1.0](https://zenodo.org/records/19869008)
28. [MCP Parameter-Description Ablation: Token Savings Without Accuracy Loss](https://zenodo.org/records/22844432)
29. [Benchmarking Long-Horizon Agent Context Compaction with CompactionBench](https://www.microsoft.com/en-us/research/wp-content/uploads/2026/10/CompactionBench_preprint.pdf)

### 仓库内参考（只读）

- `docs/token-budget.md`
- `docs/research-model-capability-token-efficiency.md`
- `docs/eval-suite.md`
- `docs/provider-facts.md`
- `docs/tool-ir.md`
- `docs/round3-efficiency-quality-report.md`
- `backend/budian_harness/runtime.py`、`context.py`、`summary_memory.py`、`config.py`、`prewarm.py`
- `backend/budian_harness/providers/anthropic_messages.py`、`openai_chat.py`、`openai_responses.py`
- `backend/budian_harness/prompt_guidance.py`、`session_stats.py`、`tools/registry.py`、`tools/files.py`、`tools/shell.py`、`tools/web.py`
