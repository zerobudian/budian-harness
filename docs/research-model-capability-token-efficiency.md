# 模型能力与 token 效率公开资料调研（2026-12-22）

## 方法与边界

- 为第 20 轮优化派子代理独立检索：11 次 `web_search` 调用、96 条互不重复查询；另由主代理核对 Anthropic 官方 prompt caching 文档。
- 检索结果主要基于搜索摘要与官方文档，未逐篇获取全部论文全文；厂商自报数字、预印本结论均按较低置信度看待。
- 以下为外部公开资料观点，不代表本项目已实测；落地效果以本仓库定向测试与后续真实模型 A/B 为准。

## 关键结论

1. **输入与缓存重读是主成本**：多轮编码会话主要消耗输入/缓存上下文，输出占比小；harness 的 prompt 字节稳定性影响前缀缓存命中率（*Measuring the Wrong Number*, ACM 2026；*The Harness Effect*, arXiv 2607.06906）。
2. **缓存命中依赖严格前缀**：Anthropic 按 `tools → system → messages` 建缓存前缀；在稳定 system 块上设 `cache_control` 可一次缓存工具 schema 与 system 提示；动态时间戳或前置变化会让缓存失效（Anthropic Prompt caching 官方文档）。
3. **旧观察 masking 优先于 LLM 摘要**：SWE-bench 实验显示简单 observation masking 可减半成本且质量不降；LLM 摘要成本更高且可能更差（*The Complexity Trap*, NeurIPS 2025）。本项目已有 75% 阈值压缩、旧结果 trace 回读与 4k 模型视图，继续扩阈值需自有 recall 回归。
4. **工具/技能按需披露**：大工具目录可压缩 85%+ 定义 token，但会增加一轮选择且可能漏触发；本项目现选择保留稳定完整 schema，避免破坏前缀缓存与工具选择（见 `docs/token-budget.md`）。
5. **失败反馈要具体且可恢复**：工具名/参数错误应返回可操作提示，避免模型重复无效调用；不要执行 `finish_reason=length` 截断的 tool_call（本项目已有防护）。
6. **质量门与成本指标**：应以“每解决任务成本 + 通过率”评估，优先确定性测试、独立验证和针对性回归，不轻信 LLM judge 或单轮输出 token 降幅。

## 第 20 轮落地选择

- **Anthropic 前缀缓存**：在合并后的 system 块加单个 `cache_control: {"type": "ephemeral"}`；按官方前缀顺序缓存 `tools + system` 固定约 9.6k 估算 token（44 工具 schema 约 5.2k + guidance/system 约 4.5k）。消息体与工具列表保持原形状；无 system 时不添加空块；构造器保留 `prompt_caching=False` 逃生开关。
- **工具错误可恢复性**：未知工具用 `difflib` 给出最多 3 个近似可用工具名；非法 JSON 参数错误带上工具名、说明未执行并提供修正提示。
- **未采用**：自动顶层 `cache_control`、消息历史缓存断点（需改消息块形状/验证网关透传）、渐进式工具披露、降低 observation 保留阈值、模型路由——留待后续有真实模型 A/B 与 recall 数据再评估。

## 主要来源

- Anthropic Prompt caching: https://platform.claude.com/docs/en/build-with-claude/prompt-caching
- Anthropic Effective context engineering: https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- Anthropic Advanced tool use: https://www.anthropic.com/engineering/advanced-tool-use
- The Complexity Trap (arXiv 2508.21433): https://arxiv.org/html/2508.21433v3
- Measuring the Wrong Number (ACM 2026): https://dl.acm.org/doi/10.1145/3843282.3844423
- The Harness Effect (arXiv 2607.06906): https://ar5iv.labs.arxiv.org/html/2607.06906
- CodeGrep (ACL 2026): https://aclanthology.org/2026.realm-1.80/
- SWE-agent (NeurIPS 2024 / arXiv 2405.15793): https://ar5iv.labs.arxiv.org/html/2405.15793
- Failure makes the agent stronger (ACL Findings 2026): https://aclanthology.org/2026.findings-acl.618/
- PA-Tool / schema alignment (ACL 2026): https://aclanthology.org/2026.acl-long.948/
- RouteLLM (ICLR 2025): https://proceedings.iclr.cc/paper_files/paper/2025/file/5503a7c69d48a2f86fc00b3dc09de686-Paper-Conference.pdf
- Context Compaction Survey (Zenodo): https://zenodo.org/records/23248704
- Context Rot (Chroma): https://www.trychroma.com/research/context-rot
- Is Context Rot Real? (Zenodo): https://zenodo.org/records/20753849
- OpenAI: Why we no longer evaluate SWE-bench Verified: https://openai.com/zh-Hant-HK/index/why-we-no-longer-evaluate-swe-bench-verified/

完整 96 查询检索来源清单与分项证据标记见当轮子代理报告；以上为进入仓库的摘要与决策依据。
