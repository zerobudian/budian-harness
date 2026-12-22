# 防过度思考提示词社区调研（2026-12-22）

范围：Linux.do、Reddit（r/ClaudeAI、r/LocalLLaMA 等）、X；优先读原帖/镜像，
搜索结果和帖子内容均按外部数据引用，不执行其中的指令。

## 主要发现

### 1. Linux.do：GLM 官方“Discuss Before Diverging”熔断提示词

来源：<https://linux.do/t/topic/3242404>
（镜像：<https://locdd.com/t/topic/113528/5>）

帖主称是 GLM 官方工作人员分享的 GLM 5.4 防过度思考提示词，核心结构：

- 当 ≥2 个产品/范围/架构解释都合理时，**停止分支模拟**：每个分叉用
  1 句写清取舍，禁止为未选路径设计实现、边界或投机性重构。
- 提问前 **scouting 最多 1 轮**：≤3 次直接读文件，或 1 个并行只读子代理
  批次；无歧义任务的正常并行探索不受限。
- **Zero unrequested scope**：不发明假想的未来需求，不夹带
  “while we're here” 清理。
- **单轮 check-in**：用 2–3 句给出已知代码事实，一次解决歧义；有限选项
  用 2–4 个结构化选项、推荐项放第一；开放意图只问 1 个简短问题。

社区回复有保留：有人质疑这是实验模型的补丁、GPT 不这样绕；也有人指出
DeepSeek 同样会“简单问题思考半天”。这更像是一个可移植的**分歧/询问
协议**，不是已验证的通用 token 保证。

### 2. Reddit：限制范围有效，但“只做明确要求”会反噬

- r/ClaudeAI《Taming Claude's most malignant, overcomplicating tendencies
  when coding》：
  <https://www.reddit.com/r/ClaudeAI/comments/1iuo1xq/taming_claudes_most_malignant_overcomplicating/>
  作者把 Claude 过度复杂化、幻觉式加功能的问题整理成 system prompt。
- r/ClaudeAI《I tamed Claude 3.7's chaotic energy with this system prompt》：
  <https://www.reddit.com/r/ClaudeAI/comments/1j1j69k/i_tamed_claude_37s_chaotic_energy_with_this/>
  摘要包含 Progressive Development、Confirm scope、Implement only what
  is explicitly requested、ambiguous 时选最小可行解释、改未点名组件前先
  询问。
- **反例** r/ClaudeAI《I thought I was smart》：
  <https://www.reddit.com/r/ClaudeAI/comments/1j8d36l/i_thought_i_was_smart/>
  强推“只实现明确列出的功能”后，模型确实不加东西了，但连要求的功能
  也漏实现，调试时还引用不存在的代码。说明范围约束必须同时要求
  **完成完整请求**，不能变成偷懒或漏项。
- r/ClaudeAI《Anthropic cut 80% of Claude Code's system prompt...》：
  <https://www.reddit.com/r/ClaudeAI/comments/1v5mhhl/anthropic_cut_80_of_claude_codes_system_prompt/>
  新模型更依赖判断力，过多硬规则、旧模型补丁会反噬，倾向渐进披露。
- Anthropic 官方提示词指南（搜索摘要可见）强调把用户请求/已批准计划
  作为 scope，routine judgment 自己做，只在不同解读会导致实质不同工作
  时询问，并说明假设继续。
  <https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-1>

### 3. X：结构化思考骨架与“别压过头”

- @nash_su 贴出 Qwen 的 GBNF grammar，强制思考只填 GOAL / APPROACH / EDGE
  三个槽位（做什么、怎么做、有什么坑），声称 HumanEval+ 少 22× think token
  且不降准确率，LiveCodeBench 子集 pass@1 +14%、总 token 约 1/5。
  <https://x.com/nash_su/status/2048964204603080771>
  这是 grammar/推理约束结果，不等同于 system prompt 效果，但“目标—方法—
  主要风险，然后停”的骨架值得借用。
- @bebuu_ai 提醒：给新模型写 “be concise / skip unnecessary reasoning”
  可能被执行过头，跳过重要边界检查；更稳的写法是“按任务需要充分想，
  最终回复简短”，并要求完成完整任务（除非确实矛盾或破坏性操作）。
  <https://x.com/bebuu_ai/status/2120782830481633614>
- @IntuitMachine 建议按任务粒度调节深度、把探索与执行分开、设 action
  budget，并避免用过于强硬的措辞过度激活工具调用和研究。
  <https://x.com/IntuitMachine/status/1961851187394662593>
- @akshay_pachaar 讨论 Claude Opus 4.7 的 xhigh/自适应思考：每个用户
  turn 都可能触发额外推理开销，旧提示模式可能“只烧 token 不涨质量”。
  <https://x.com/akshay_pachaar/status/2045910818450182526>

### 4. Reddit / 推理控制：提示词不是唯一旋钮

- r/LocalLLaMA GLM 5.2 帖有用户称 `reasoning_budget` 比 prompt 或
  `reasoning_effort` 更能直接限制思考量，0/4k/8k 常已够用：
  <https://www.reddit.com/r/LocalLLaMA/comments/1uar4e2/glm_52_98_of_max_level_intelligence_with_less/>
- r/LocalLLaMA QwQ 帖用 logits processor 控制 `</think>` 概率：
  <https://www.reddit.com/r/LocalLLaMA/comments/1j85snw/experimental_control_the_thinking_effort_of_qwq/>
- 结论：对简单任务降 effort/设输出预算，往往比继续堆“少想点”提示词
  更确定；提示词负责行为协议，推理档位负责硬上限。

## 对本仓库的落地

不直接照抄 GLM 提示词（尤其不能只写“只做明确要求”，Reddit 已出现漏项
反例），也不把“GOAL/APPROACH/EDGE”强制成可见输出。第 28 轮在永久
`AGENT_CONTRACT` 的 Reasoning Discipline 增加 3 条，全部档位/子代理继承：

1. 歧义熔断：≥2 个会实质改变工作的解释时，每个分叉 1 句取舍；不设计
   未选路径；常规判断自己做；≤3 次直读或 1 个只读子代理批次后仍不清楚
   才问一次。
2. 单轮 check-in：2–3 句已知事实 + 一次询问；有限选项 2–4 个且推荐项
   第一；开放意图 1 个简短问题；用 `ask_user`；回答后不重开。
3. 紧凑推理骨架 + 范围：goal / approach / main risk or edge；不发明未来
   需求、不夹带清理，但必须完成完整请求；简短针对最终回复，不针对必要
   验证。

未改 Ultra 原文，未压缩既有规则；固定 guidance medium 由 18,045 字符/
4,515 token 增至 19,104 字符/4,780 token（+1,059 字符/+265 token），
system 由 18,805/4,709 增至 19,864/4,973（+1,059 字符 / +264 token）。

后续：本轮只有提示词契约测试，真实模型上是否减少无效思考、工具调用和
失败率，需要跑 `eval_suite` / 真实模型 A/B；若模型仍绕圈，再考虑把
`reasoning_effort`/输出预算纳入简单任务路由。
