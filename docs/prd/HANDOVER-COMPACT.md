# 交接文档 · 2026-12-05 20:00（压缩前完整快照）

> 本文档写给「压缩后的下一个我」。所有事实以本文 + 仓库/文件现状为准，不依赖旧对话记忆。
> 纪律不变：诚实区分已执行/未执行，没验证的不说通过，不弱化断言。

## 0. 用户当前指令链（最重要）

1. 用户正要提一个「方案」，让我听完后执行——**压缩完回来第一件事：请用户说方案**（他明确说「压缩完我告诉你」）。
2. 用户之前的问题线索：质疑「英文都做了吗」→ 我诚实答了**没全做**（只有彩蛋双语 + VisualUI 标签是英文；界面正文纯中文）。用户可能的方案与 i18n 相关，但也可能更大——听他说，不要抢跑。
3. 用户点名过的时间：现在 19:55 左右，用户明确表示还早、继续干（「9:55 你就想下班吗」→ 更正为 19:55）。

## 1. 项目一句话状态

BuDian Harness（DScode 替代品）：PRD 18 章已实现并合入 GitHub main（PR #2 已 merge，`e4cfef3`）。真实 OpenCode Go 联调完成、行为调优闭环转完一圈。剩三个登记尾巴（见 §6）。

## 2. 环境/命令（复现用）

- 仓库：`/root/workspace/budian-harness`，分支 `deliver/integration`（== origin/main 合并后状态），工作树几乎干净（仅未跟踪 `audit-reports/` 可忽略）。
- 后端运行：`cd /root/workspace/budian-harness/backend && (setsid .venv/bin/budian-harness --mock --data-dir /root/workspace/.runtime-dsh --port 8787 > /tmp/budian-server.log 2>&1 &)`——当前**正在跑且已 router 模式**（保存过 Key 自动升级，health: provider=router, api_key_configured=true, compact_threshold=0.85）。
- 注意：启动命令带 `--mock` 参数但**实际生效 router**（P1-01 自动升级：secrets 有 Key 即升级）。想纯 mock 演示需清掉 settings 里的 opencode-go Key 或用空 data-dir。
- **OpenCode Key（用户给的，已存 secrets）**：`/root/workspace/.runtime-dsh/secrets.json`（0600）。额度状态 19:51 实测：rolling 81%、weekly 32%、monthly 79%（rolling 快满，省着用；单次小请求 ≈ $0.0004 allowance）。**不得把 Key 写进 git/代码/日志明文。**
- 测试：`cd backend && .venv/bin/python -m pytest -q` → **336 passed**（终态 /tmp/pytest-goal2.log）。
- E2E（从 `~/.dsh/profiles/web` 跑，Chromium `executablePath=/root/.cache/ms-playwright/chromium-1155/chrome-linux/chrome`，args `['--no-sandbox']`，跳引导 `localStorage.setItem('budian-onboarded','true')`）：
  - `node /root/workspace/budian-harness/backend/scripts/e2e-ui.mjs` → 78/78+4/4
  - `node backend/scripts/e2e-extra.mjs` → 8/8（提问/Goal）
  - `node backend/scripts/e2e-interactions.mjs` → 19/19（右栏/档位/引用/子代理）
- 行为评估：`cd backend && .venv/bin/python scripts/behavior_eval.py --base http://127.0.0.1:8787 --effort max|ultra --model deepseek-v4.1-flash --out /tmp/eval-XX.json`；mock 守卫会拒绝（exit 2）。已有结果：`/tmp/eval-max.json`、`/tmp/eval-ultra.json`（各 9/10）。
- 杀后端：扫 `/proc/*/cmdline` 匹配 `comm=budian-harness` + `8787` 后 SIGTERM（**绝不能 pkill -f**，历史上多次误杀队友进程）。

## 3. 已完成（证据齐全，勿重做）

### 3.1 交付主体
- PRD 18 章全实现：31 工具、85% 压缩+summary 回灌、审批三态（sensitive 门）、Ultra-Agents-Team（8 并发可配 `BUDIAN_MAX_SUBAGENTS`、@all 唤醒含主代理、只读白名单收窄成纯读 11 工具）、队列工具轮后投递、goal 模式、重试 5×5s、历史 2M 分页、Go 两自定义头只发 opencode.ai 域、ultra→目录 efforts 末项传输。
- **目标模式（用户 19:40 口径，刚做完 `f93b2da`）**：active goal 常驻注入 system 末段「当前目标（常驻）」（子代理不注入）；常驻段+续跑消息写明「先 update_plan 拆 todo → 迭代 → 系统自动唤醒下一轮」；`block_goal` 新增二次确认（首次只提示 needs_confirmation、同 run 二次才写 blocked）；「不确定时倾向继续推进而不是结束」写进常驻段与工具描述。用户侧五操作 REST 实测通过（start/pause/resume/edit/delete）。测试 `test_goal_actions.py` 7 项（含常驻注入断言「当前目标（常驻）」+「倾向于继续推进」进 ChatRequest.system）+ lifecycle 升级为二次确认语义。**注意确认状态存工具实例内，生产用注册表单例 OK；测试需共享实例。**
- **行为调优**：`prompt_guidance.py` 含 EFFORT_TUNING 六档（none/minimal/low/medium/high/max）递进口径 + ULTRA_MODE_TUNING 用户原文全文（仅 ultra，不叠加）+ BASE_BEHAVIOR 吸收工程纪律（根因优先/计划先行/何时问用户/失败熔断：连续失败 2 次换路径）+ QUALITY_AND_REPORT 含 **budian-harness-VisualUI 输出约定**（主代理+子代理都注入）。系统提示分层排序（base→compaction→roster→plan→goal）服务前缀缓存。
- **VisualUI 可视化**：`dist/app.js` 的 `vuiRender/vuiBlock`（类名 `.vui-*`，根 `.vui-root`），围栏标记 ` ```budian-harness-VisualUI `（**小写匹配 'budian-harness-visualui'**，lang 正则已支持连字符）。组件 stack/row/text/metric/chart(bar|hbar|line|donut)/compare/steps/callout，白名单+全转义。CSS 在 ui.css 末段。**端到端已验证**：真实模型第一次请求就主动输出围栏且诚实（文件不存在用 tone:bad metric 如实报）。截图在手机 `/sdcard/Download/DSH-Go/VisualUI-真实模型输出.png`。
- **Markdown 渲染**：`answerInnerHTML` + `mdInline/mdBlockLines`：围栏代码块（`[\w-]*` lang）、行内 code（占位防嵌套）、粗斜体、标题、列表、链接（仅 http(s)）、**@文件粗体**（PRD:152，`(^|[\s(（【])@([\w./\-]+\.[A-Za-z0-9]{1,10})`）。坑：split 产物 [text,lang,code,...] 循环里 code 段用 `i+=1`（不是 i+=2）让 for 的 i+=1 落到下一 text。
- **彩蛋终态**（用户裁定链）：0-6「美国作息都没你牛逼」(10% 换「熬夜 coding Go Go Go!」三 G 大写)；6-8「你说的对，但是」**原神梗定稿，无占位无后半句**；8-11「今天要构建些什么呢？」；下午「下午好呀」；晚上「晚上好呀」；21-24/Tokens「Let's Go!」（**Go 大写**）。**英文版**：`GREETING_EN`（What shall we build today? / You're right, but… / Late-night coding Go Go Go! / Even the US timezone bows to you / Good afternoon! / Good evening!），由 `<html lang>` 以 en 开头触发。
- **密钥/供应商**：`FileSecretStore`（0600 原子写，`secrets.json`）+ 平台自动选择（darwin→Keychain，其余→文件）+ Keychain 缺失转 SettingsError；保存带 Key 供应商→health/lifespan 自动 mock→router；`/api/usage` 从已保存 Go 供应商取 Key 透传真实端点；`api_key_configured` 以 secrets 实存为准（无 Key=false）。
- **真实联调记录**：五模型官方目录实测（deepseek-v4.1-flash 1M/384k low,high,max 图片✅ chat；glm-5.3 1M/131072 无图片；kimi-k3.1-pro 1M/1M；claude-haiku-5-5 1M/128k low..max Anthropic messages；gpt-6-luna 1.05M/128k none..max Responses）。**官方目录端点 UA 门禁**：默认 urllib UA→403，`User-Agent: budian-harness/1.0`→200。额度 schema：usage.rolling/weekly/monthly{status,percent,resetsAt}。DeepSeek 官方：model=deepseek-flash；`thinking{type:enabled}`+`reasoning_effort low/high/max`；**带 tools 的请求必须完整回传所有历史 assistant 的 reasoning_content 否则 400**（已修：runtime 落库完整 reasoning + store.provider_messages 重建 + _message_from_history 三层）。流式 usage 在最后 content chunk。Go cost=0（订阅读内部）但 allowance 照扣。opencode.tokens.cache_read 已解析进 cache_hit_rate。
- **前缀缓存实测**：同会话第二发 cache_read 4096/4234=96.7%（稳定 session ID+分层排序生效）。
- **行为评估结果**（等了一天的闭环）：Max 9/10 vs Ultra 9/10；Ultra 修正 D04（Max 没派/Ultra 派了）、D01 深度 3.3 倍（63 vs 19 轮）、诚实拒绝更快（H02 6 vs 11 轮、H03 0 vs 2）、节制两组全对（N01-03 不乱派）。D03 Ultra 没派属单例波动。
- **UI 两轮视觉整改**：字号阶梯 11-15px、间距 4-24、圆角 8/10/14、标题 30px、品牌 14px、暗色主题 home composer 覆盖、审批「允许本次/允许并不再询问/不允许（单次）」、替我审批文案、左栏拖宽修复（删 `--left:218px` 硬编码两处）、工具展开 5 行限高、折叠汇总「写入/修改/Shell」拆分、Skill 安装入口（设置→Agents）、ultra 三层过滤不落盘、深色 home composer/chip/prompt 覆盖。

### 3.2 修复的审计缺口（全有测试）
P0 密钥 500；P1：压缩 summary 实例级共享（per-session dict）、arguments 20k→2M、@all 达主代理、只读越权收窄、goal 续跑 20→100、原生搜索提示说明、mock→router 断链、router usage 409、左栏拖宽、5 行限高、汇总拆分、Skill 入口、ultra 落盘、F-P1-2 子代理卡片（审计误报关闭，交互 E2E 断言过）。P2 批 15 项（reasoning 落库、questions 400、三适配器 session 头、output_limit 接线、shell 2M、models 去重、并发可配、ultra 目录末项、ultra 及子代理、home gauge、provider mark、提问卡尺寸、彩蛋占位、Let's Go 大写、api_key_configured 真实性、cache_read 解析）。

## 4. 关键文件地图

- `backend/budian_harness/prompt_guidance.py`：调优全文（EFFORT_TUNING/ULTRA/BASE/DELEGATION/QUALITY 含 VisualUI 约定/CHILD）
- `backend/budian_harness/runtime.py`（~1560 行）：`_execute` 主循环、goal_suffix 常驻注入、`_maybe_continue_goal`（续跑消息已是用户口径）、`broadcast_agent_message`（唤醒 idle+主代理）、`_deliver_queued_midrun`、`output_limit`
- `backend/budian_harness/tools/state.py`：complete/block 双二次确认（同款 `_pending_confirmations` per run）
- `backend/budian_harness/settings_store.py`：FileSecretStore + default_secret_store + ultra 落盘清洗
- `backend/budian_harness/app.py`：auto-upgrade、usage 透传、api_key_configured 真实
- `backend/scripts/behavior_eval.py` + `behavior_cases.json`：10 用例评估
- `backend/scripts/e2e-{ui,extra,interactions}.mjs`：三套 E2E
- `dist/app.js`（~1750 行）：answerInnerHTML/mdInline/mdBlockLines/vuiRender/vuiBlock、renderRunTrace 汇总拆分、agentRows 只列运行中、greeting 表
- `dist/greeting.js`：双语彩蛋
- `dist/api-bridge.js`：桥接层（通读过，健壮）
- 验收矩阵：`/root/workspace/docs/acceptance-matrix.md`（§1-20 轮补验）；交接包 `/root/workspace/handover/`；审计报告 `/root/workspace/audit/`（20/21/31-36）
- 彩蛋原图（手机给用户看用）：`/sdcard/Download/DSH-Go/P07-彩蛋表.jpeg` 等

## 5. git/远端状态

- origin=`https://github.com/zerobudian/budian-harness.git`；**PR #2 已 merge**（main=`e4cfef3` 含全部交付）；`deliver/integration` 与 `docs/prd-handover` 都已 push。合并冲突（index.html 缓存版本号）已解决取集成分支侧（`2447431`）。
- 手机相册证据：`/sdcard/Download/DSH-Go/`（VisualUI 三张图 + P07 彩蛋原图）。

## 6. 未完成清单（诚实，勿谎报完成）

1. **界面全量 i18n**——彩蛋/VisualUI 是英文了，**界面正文（按钮/菜单/设置页等）纯中文**。用户 19:52 问「英文都做了吗」就是这个。**用户的方案可能就是它（或更大），等他说**。设置页语言切换现只改 `<html lang>`+greeting 跟随。
2. **Go 透传 DeepSeek 原生搜索未实测**（官方明示不能假设；需带 Key 发 deepseek_web_search 工具请求验证）。现 native_search 只在 hostname==api.deepseek.com 的 server_tool_models 生效，Go(opencode.ai) 不在集合——行为符合「不假设」，但没实测 Go 是否真不支持。
3. **子代理详情面板（agentThreadHTML）不渲染 VisualUI/MD**（简化渲染）——登记待用户裁定。
4. audit 报告在 /root/workspace/audit/ 未随 git（仓库外）。
5. `budian_harness/agents.py`（AgentManager 313 行）死代码层，仅 test_agents.py 引用；app.js 内旧 settings/effort 逻辑死代码——清理登记未做。
6. E2E 主套件最近一次全绿是三套分别跑的；若改动 dist/ 或 runtime，重跑三套+E2E 前先杀后端重启。

## 7. 用户裁定/偏好存档（防丢失）

- 彩蛋逐条：见 §3.1「彩蛋终态」；6-8=原神梗完整不再补；Let's Go 的 G 大写；深夜三 G 大写。
- 命名：可视化组件叫 **budian-harness-VisualUI**（禁叫 dsh）。
- Ultra：UI 顶档传 max + 调优全文，不是 API 参数。
- 委派语义：已完成的子代理不唤醒不烧 token（@all 只唤醒列表内 idle/running）；P16 主对话行式子代理展示；右栏只列运行中。
- 行为评估口径：Max vs Ultra 同模型同底档，隔离调优收益；不能只拿子代理数量当智能证据。
- 用户风格：直接干不要停在计划；数字先给；诚实区分未验证；手机相册看图；「9:55 下班」梗=不许偷懒。
- 交互历史坑：pkill -f 会误杀队友；引擎今天炸过 3 次（进程被杀→重启后端+secrets 持久所以 Key 不丢）；评估/浏览器并发会互相抢后端导致 E2E 超时误报——**跑 E2E 前确认评估没在跑**（`tail /tmp/eval-*.log`）。

## 8. 压缩后回来动作序列

1. 请用户讲他的方案（他说压缩完告诉我），听完整再动手。
2. 若方案=界面 i18n：建议轻量运行时字典（`t(key)` + `localStorage['budian-lang']` + `<html lang>` 联动 greeting），高频界面优先（左栏/顶栏/输入区/设置四页/面板空状态/审批提问卡），别引第三方库。做完跑三套 E2E + 彩蛋 24h 双语表验证。
3. 若方案更大：按用户说的做，本文 §2/§6 的坑全适用。
