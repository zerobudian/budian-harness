# 01 · 后端核心代码索引

逐行通读 `runtime.py`(3164) / `context.py`(804) / `store.py`(752) / `db.py`(225) / `app.py`(1730) / `config.py`(107) / `ids.py`(22)，共 6804 行。
快照口径：写于 2026-12-14，行号已按当日 09:49 的工作树内容逐条校正；写作期间 `git status` 显示 app.py / config.py / runtime.py 正被并发编辑（`mock_only` 等改动已并入），若之后继续改动请用 `grep -n '<符号名>'` 重新定位。
`文件:行号` 均对应当前工作树；未亲自核实处标「待确认」。只描述现状，建议只出现在风险清单。
分层：`app.py`（HTTP/WS、鉴权、装配）→ `runtime.py`（会话状态机/run/工具/注入/子代理）→ `context.py`（确定性压缩投影）→ `store.py`（事件日志与投影/对账）→ `db.py`（schema、连接池）；旁支 `config.py`、`ids.py`。
不变量：事件日志 append-only，SQLite 唯一真相（`store.py:152-157`）；run 终态只允许写一次（`store.py:441-465`）。

---

## 1. runtime.py（3164 行）

职责：会话级并发控制 + 一次 run 的完整生命周期（用户消息→provider 流→工具并行/串行→压缩→收尾续跑/子代理通知）+ 注入账本 + 子代理编排。整个后端状态机都在这里。

### 1.1 模块级常量与异常
- `QueuePromoteError` 42（立即发送失败但消息保留）、`QueueItemMissing` 46（**继承 KeyError**，路由必须先捕获 `app.py:1114`）、`ActiveRunError` 50（带 `.run_id`）。
- `READ_ONLY_TOOLS` 61-74：只读子代理白名单 14 个（含 `update_plan/wait/ask_user`）。
- `_WS_QUEUE_MAX_BYTES` 77=8MB；`MAX_PARALLEL_READ_ONLY_TOOL_CALLS` 81=4。
- `_EVENT_SINK` 86-88：`ContextVar`，并发只读任务事件先入私有缓冲再统一冲刷（保序关键）。
- `DEEPSEEK_RECENCY_NOTE` 255、`CONTEXT_REMINDER_MARKER` 342（`<context-reminder>`）。

### 1.2 辅助类
- `BudgetedEventQueue(asyncio.Queue)` 91：事件数 4000 + 字节 8MB 双上限；`put_budgeted` 119 超限丢最旧并 `dropped_events+=1`；`get_nowait` 113 是唯一记账点（`get` 108 故意不重复扣）。
- `EventBus` 143：`subscribe` 153 / `unsubscribe` 158 / `publish` 166（按 session 分桶，先序列化测字节）。

### 1.3 模块级函数
- `_read_agents_md` 175：5 种大小写找 AGENTS.md，截 20000 字符。`_iso_datetime` 188 / `_elapsed_ms` 202：容错解析时间戳。
- `_format_agent_roster(agents,*,is_child)` 210：代理团队文本（status 只认 running/idle）。
- `sanitize_custom_instructions` 237：剔 Cc（保留 \n\t）与 Cf 字符，防提示注入。
- `build_system_prompt(...)` 260：**冻结的静态 system 头**（身份/诚实/系统/语言/自定义指令/directives/guidance/AGENTS.md/Skills/MCP）；子代理时覆写 `parts[0]` 308-313。参数 workspace、ultra、agent_name、agent_permission、parent_session_id、skills、model、effort、language、custom_instructions、mcp_servers、directives_block。
- `build_context_reminder(...)` 345：**每请求末尾合成的 user 消息**（today/model_change/compaction_summary/goal_text/directives/extras_changed/roster/plan_mode），不落库。
- `_message_from_history` 412：dict→`Message`，回传 `reasoning_content`。

### 1.4 `Runtime`（427）状态
`__init__` 428-503：装配 `bus`450、`shells`451、`mcp`453、`tools`454、`permissions`455（`auditor` 460）、`questions`461、`queues`462。
内存字典（**全无淘汰上限**，见 R1）：`_tasks`463、`_loose_tasks`465、`_session_locks`466、`_goal_continuations`467、`_pending_injections`468、`_pending_injection_ids`470、`_last_compaction_summaries`472、`_session_languages`475、`_session_models`477、`_last_directives`479、`_history_cache`483、`_tool_render_cache`486、`_token_stats`489、`_provider_cache`491、`_prompt_freeze`494、`_read_cache`496、`_basic_settings_cache`498、`_rebuild_pending`500、`prewarmer`503。

### 1.5 方法清单
**运行生命周期**
- `_lock_for` 505：会话级 `asyncio.Lock`（**不可重入**）。
- `start_run(...)` 865：参数 text/model/effort/mode/images/synthetic/goal_continuation/injection/language/queue_id → `{run,user_event,message_id}`(+命令字段)。
- `_start_run_locked` 889：持锁实现（校验→斜杠解析→user.message→create_run→launch）。
- `_launch_run_locked` 1248：写 run.started；compact 同步收尾 1265-1281；否则 `create_task(_execute)` 并登记 `_tasks` 1295。
- `_execute` 1298：一次 run 主循环（流 2）。`cancel` 3143、`shutdown` 3155。

**斜杠命令**
- `_command_models` 1015（router 供应商→`model_contexts`→PRESETS，去重保序）、`_model_listing` 1047、`_resolve_model_choice` 1057（序号/精确/`a/b` 尾段/唯一前缀，歧义抛错）。
- `_note_model_change` 1100：唯一换模型通知点（置 `_rebuild_pending` + 写 session.model.changed）。
- `_context_status_text` 1113：`/context` 文本（容错 0-100 旧 percent）。
- `_run_slash_command_locked` 1150：`/model` `/context` 同步完成，不调 provider、不写原始命令为用户轮。

**历史与上下文**
- `_provider_history` 663：`_provider_cache` 增量 + `repair_tool_call_pairs`。
- `_history_messages(session_id, model)` 674：投影 + 阈值判定 + 自动压缩 + 图片/tool 截断 + 写缓存。
- `compact_session` 799：手动压缩（threshold=0.0 强制；`after>=before` 记 no_gain）。

**工具**
- `_cached_read` 1899 / `_remember_read` 1921：`read_file` 短路，键 `(workspace,path,offset,limit)`+`(mtime_ns,size)`。
- `_tool_call_arguments` 1935（解析失败→None→不并行）、`_tool_is_parallel_safe` 1949（`read_only and not sensitive` 1962-1965，或规则判只读 shell 1969）。
- `_emit_tool_call_event` 1972：发 tool.call，arguments 截 `max_stored_tool_chars`，带 `sensitive`。
- `_run_read_only_tool_call` 2005（semaphore 内 + `_EVENT_SINK.set`）、`_finish_read_only_tool_call` 2024（按序 await 并冲刷，异常路径也冲刷 2037）。
- `_execute_tool_calls` 2042→分组调度（流 3）；`_execute_tool_call` 2120→单次执行（权限→缓存→run→file.changed/shell→外置→tool.result→返回模型可见内容）。
- `_merge_tool_call` 2291 / `_finalize_tool_calls` 2313：按 `index` 拼流式碎片，无 name 丢弃，空 id 补 `new_id("call")`。

**用量/面板**：`_ensure_reasoning_usage` 2324（未上报则 CJK 估算）、`_merge_usage` 2348（prompt/completion/cost/reasoning/cached/opencode.cache_read/server_tool_use）、`_publish_context` 2392（无 limit 直接 return 2401）。

**目标/队列/注入**
- `_maybe_continue_goal` 2434：**持锁**；触顶→`goal.continuation.stopped`+置 paused 2453-2468；否则 `goal.continued`+`_start_run_locked` 续跑。
- `enqueue_message` 2490、`queue_snapshot/cancel_queued/clear_queue` 2533/2536/2539、`promote_queued` 2542（CAS 抢占，失败必 revert，持锁调 `_start_run_locked`）。
- `set_session_language` 2508 / `_session_language` 2526（默认 zh）、`on_question_answered` 2585。
- `_wake_or_inject` 512：先查 active_run→start_run→仍失败入账本，返回 `"woken"/"queued"`。
- `_queue_injection` 553（text 截 50000）、`_mark_injection_delivered` 571、`_pop_injections` 579、`restore_pending_injections` 588（幂等，跳过已删会话）。
- `_flush_injections` 2597（多条并 1 run，失败原样放回）、`_deliver_queued_midrun` 2629（工具轮后插 1 条，媒体失败 mark_failed 继续）、`_drain_queue` 2680（ActiveRunError→revert，其它→mark_failed 继续）。

**子代理**
- `_notify_parent` 2769（>4000 字符截断并给事件 id，`_wake_or_inject(parent,source="child")`）、`spawn_agent` 2810（权限枚举/重名/开关/并发上限→建会话→agent.spawned→start_run）。
- `_agents_root` 2883、`_find_child` 2905（id 或名字，优先 running/idle 最新 2920-2922）、`_agent_roster` 2890（回填 spawn description）。
- `send_agent_message` 2924（子→父/父→子，运行中入队或注入，已结束抛 RuntimeError）、`broadcast_agent_message` 2982（子代理 @all 也唤醒父 2990）。
- `_usage_totals` 3010、`_spawned_event` 3048、`list_agents` 3054、`active_background_tasks` 3089、`agent_overview` 3118、`kill_agent` 3126。

**杂项**：`_basic_settings` 1803（键 `((mtime_ns,size,ino),generation)`）、`_approval_auditor_enabled` 1836、`_parse_audit_verdict` 1839、`_audit_approval` 1853（无工具模型调用，异常→None 回退人工）、`_agent_limits` 2514、`_custom_instructions` 2522、`_skill_summaries` 2761、`_tool_ir/_rendered_tools/_tool_specs` 2729/2732/2750、`_server_tools` 2753、`_shell_event/_on_shell_completed` 636/648、`_append/_flush_buffered_events` 618/630。

### 1.6 关键数据流

> 「一次 run 的事件序列」= 下面的流 1（HTTP→落库）+ 流 2（循环与收尾）；压缩边界见流 4。

**流 1：start_run（HTTP→落库）**
1. `app.py:1043` 调用（附件先转 `[File reference]` 文本 1034-1041）。
2. `runtime.py:880` 空文本校验 → `882` `async with _lock_for`。
3. `897` 取会话（无→KeyError）；`900` `active_run` 存在→`ActiveRunError` 902。
4. `904` `build_content` 校验图片（**在任何事件写入前**）。
5. `906` 非 synthetic 才重置 `_goal_continuations`。
6. `908-937` 斜杠识别：`/plan`、`/goal`（**先写 goal.updated** 921）、`/compact|/compress`、`/model`、`/context`。
7. `941-950` `/model` `/context` → `_run_slash_command_locked`（同步、不调 provider）。
8. `952-967` 定 model/effort/mode/workspace + `resolve_mentions`（异常吞 966）。
9. `985` 写 `user.message`（含 `queue_id` 983）；`988` `create_run`（runs.status=running）。
10. `994` `_launch_run_locked`：1254 写 run.started；1263 模型/effort 变化回写会话；1283-1295 起 `_execute` task 并登记。
11. 异常兜底 999-1012：仅当 run 非终态时 `finish_run(failed)`+`run.failed`，再抛出（否则会话被 running 行永久锁死）。

**流 2：`_execute` 主循环 1298-1799**
1. 1322-1330 读会话、算 `allowed_tools`（read-only 子代理→白名单；其它子代理→全部减 `spawn_agent`）；1332-1346 `native_search_note`；1348 `_history_messages`。
2. 1352-1363 `ultra` 传输档归一（固定 high 或该模型最高档）；1364-1374 路由 + `RetryingProvider`。
3. `while step < max_tool_steps` 1378：
   - 1384-1399 运行中重压缩：`step>1` 且上轮 `prompt_tokens>limit*threshold` → 重建 messages + `context.recompacted`（失败吞）。
   - 1403-1411 冲刷注入：每条写 `user.message(synthetic,injection)` + `injection.delivered`。
   - 1418-1430 瞬态 `run.status`。
   - 1437-1503 组装 reminder：goal（仅主会话 1438）、model_change 1443-1452、directives 1457-1466、prompt 冻结与 extras_changed 1469-1489、roster 1491。
   - 1506-1528 `ChatRequest`：`[system]+messages+[reminder]`（reminder 永远最后，满足 tool 配对 1520）。
   - 1531-1544 `step==1` 时 `prewarmer.record`（异常吞）。
   - 1553-1594 流式：text→`assistant.delta`；reasoning→`assistant.reasoning.delta`；tool_call→`_merge_tool_call`；usage→`_merge_usage`（**到账即并**）。
   - 1598-1627 reasoning token 补算；1630-1655 无工具调用：空流→`ProviderError(retryable=True)` 1635，否则 assistant.message 后 break。
   - 1657-1692 有工具调用：assistant.message(tool_calls)→`messages+assistant`→`_execute_tool_calls`→按序 `messages+tool`；1694 `_deliver_queued_midrun`；1696-1699 超步数→RuntimeError。
4. 1705-1713 写 `run.completed` + `finish_run(completed)`；1716 `_publish_context`。
5. 1717-1744 **收尾仍在同一 task**：`_flush_injections`→`_drain_queue`→都空时才 `_notify_parent`（子代理）或 `_maybe_continue_goal`（主会话）。
6. 1745-1767 `CancelledError`：已终态直接 raise 1751；未落库文本补记 assistant.message(interrupted) 1756；`run.cancelled`→`finish_run(cancelled)`。
7. 1768-1799 `Exception`：已终态 return 1776；子代理失败通知；`run.failed`→`finish_run(failed, usage)`。
8. 1800-1801 finally 清 `_tasks[run_id]`。

**流 3：工具并行分组 `_execute_tool_calls` 2042**
1. 2059 `len(calls)<=1` → 纯串行；2062 算可并行下标；2065 一个都没有 → 全串行（保留原交错顺序）。
2. 2074-2077 **先按模型顺序**发整轮 tool.call（顺序不依赖执行先后）。
3. 2084 本轮一个 `Semaphore(4)`；2085-2094 只读任务各自 `create_task`，事件写任务私有 sink。
4. 2097-2105 主循环按序**串行**处理敏感组（审批逐次 await）。
5. 2107-2110 按序 await 只读结果并冲刷 sink；2111-2117 任何 BaseException → cancel 未完成只读任务 + gather。
6. 返回数组顺序恒等于 `calls` 顺序 2118。

**流 4：压缩与交接边界**
- 自动（695-757）：无摘要时 `before_tokens >= threshold*limit` 725 触发；有摘要时按 `compaction_seq` 之后重算「摘要+新轨迹」715-723；`compact_events(threshold=0.0, rebuild_after_seq=compaction_seq or None)` 730-736；`same_projection` 时不写事件 741-745。
- 手动（799-863）：同样 threshold=0.0；`after>=before` → `no_gain` 事件且 summary="" 822-840；否则写正式事件并更新内存摘要 841-855。
- 运行中（1384-1397）：只写 `context.recompacted`，重建由 `_history_messages` 完成。
- 边界语义 `context.py:535-549`：`rebuild_after_seq=None` = 全部折进摘要（首次重建），否则第一条 `seq>rebuild_after_seq` 才是新轨迹起点。

### 1.7 缓存与失效
- `_history_cache` 483/675-683/791：键 `(last_event_seq, model, summary)` 全等才复用。
- `_token_stats` 489/703-713：累加 `(seq,wide,narrow,count)`；`cached_seq>latest` 视为库重建→清零 705。
- `_provider_cache` 491/663-672：只 append；`last_seq<after` 才整体丢弃 667。
- `_tool_render_cache` 486/2732-2748：键 `frozenset(allowed_tools)` 或 None，**无失效逻辑**。
- `_prompt_freeze` 494/1469-1489：仅 `frozen is None or rebuild` 重建，否则只产 `extras_changed` 文本。
- `_read_cache` 496/1899-1933（`(workspace,path,offset,limit)+(mtime_ns,size)`）、`_basic_settings_cache` 498/1803-1834（`((mtime,size,ino),generation)`）、`_rebuild_pending` 500（1100/738 置位，1457-1459 消费）。

### 1.8 事件清单（`_append` 写出）
| 事件 | 行 | 触发 / 关键字段 |
|---|---|---|
| user.message | 985 | 真实用户提交：message_id,text,model,effort,mode,synthetic,goal_continuation,images,injection,mentions,(queue_id) |
| user.message | 1212 | 斜杠命令结果（不回流模型）：text,synthetic,command_result |
| user.message | 1404 / 2658 | 注入投递 / 队列中途投递（queued,queue_id,images） |
| assistant.message | 1638 / 1657 / 1756 | 终局 / 带 tool_calls / 取消补记(interrupted)；字段 message_id,run_id,text,tool_calls,step,usage,thinking_ms,reasoning,reasoning_tokens,finish_reason |
| tool.call | 1995 | 每次调用（并发路径先在 2074 统一发）：tool_call_id,run_id,name,arguments,step,sensitive |
| tool.result | 2271 | 执行完成：tool_call_id,run_id,name,content,is_error,duration_ms,step,trace_id,content_chars,storage_truncated,(externalized),(images) |
| file.changed | 2211 | 工具 `data.file_change` + run_id,tool_call_id,step,trace_id |
| shell.*（动态） | 2219 / 641 | 工具 `shell_event.type` / `ShellManager.emit` 回调 |
| run.started | 1254 / 1188 | 普通 run / 斜杠 run：run_id,model,effort,mode,user_message_id,command,plan_mode |
| run.completed | 1705 / 1267 / 1218 | 正常结束(run_id,message_id,steps,duration_ms,usage) / compact(command,result) / 命令 |
| run.failed | 1792 / 1005 / 1232 | run 异常 / 启动兜底 / 命令兜底：run_id,error,retryable |
| run.cancelled / run.interrupted | 1765 / `app.py:505` | 取消 / 启动对账孤儿 run（reason=process_restart） |
| context.updated | 4958 | 每次 run 结束：used_tokens,context_limit,percent,threshold,compaction_required,completion_tokens,reasoning_tokens,cached_tokens,input_tokens,cache_hit_rate,generation_ms,tokens_per_second,duration_ms,cost；缓存命中率为会话累计，输出速度为带计时步的输出阶段加权平均 |
| context.compacted | 746 / 822 / 841 | 自动(投影有变) / 手动 no_gain(summary="") / 手动生效：before-,after_tokens,kept_events,compacted_events,summary |
| context.recompacted | 1392 | 运行中重压缩：step,prompt_tokens,context_limit,threshold |
| goal.updated | 921 / 2468 | `/goal`（goal_id,text,status=active,source=command）/ 触顶转 paused(source=system,reason) |
| goal.continued / goal.continuation.stopped | 2471 / 2453 | goal_id,count,(reason=max_continuations) |
| session.model.changed / session.language | 1109 / 2511 | from,to / language |
| injection.queued / injection.delivered | 563 / 575 | injection_id,source,text / injection_id |
| agent.spawned | 2853（父会话） | agent_id,name,description,prompt,permission,started_at |
| agent.completed / agent.failed | 2784 | agent_id,name,permission,output,usage,failed |
| agent.message | 2941 / 2961 | 子→父 / 父→子：from_agent,from_id,to,to_id,kind,message |
| agent.broadcast / agent.killed | 3001 / 3137 | from_agent,message,count,parent_woken / agent_id,name |

瞬态（bus.publish，不落库、无 seq）：`run.status` 1418、`assistant.delta` 1556、`assistant.reasoning.delta` 1571、`queue.updated` 2578/2652/2672/2711/2721。
工具可经 `ToolContext.emit` 2191 写**任意**事件类型，清单在 `tools/` 下，不在本文范围。

---

## 2. context.py（804 行）

职责：把 append-only 事件**确定性**投影成下次上下文与交接摘要——不调模型、不改输入、同参可复现（715-731）。

- 常量：`_TOKEN_OVERHEAD` 26=4、`_ARGS_PREVIEW_CHARS` 27=400、`_RUNTIME_PREVIEW_CHARS` 28=500、`_MESSAGE_EVENT_TYPES` 30、`PERMANENT_EVENT_TYPES` 34（user/assistant 永久保留）、`PINNED_IN_SUMMARY_TYPES` 40（goal/plan/file.changed）、`_HANDLED_EVENT_TYPES` 45（7 类，其余归 Runtime events）、`_TEXT_KEYS` 54。
- `CompactionResult` 57：triggered、messages、summary、kept/compacted/permanent_event_ids、before/after_tokens、threshold。
- `char_stats` 76 / `estimate_tokens_from_stats` 82（`4+max(1,wide*0.6+narrow/4)`）/ `estimate_tokens` 87（CJK≈0.6 token/字）。
- helpers：`_json_text` 104、`_data` 108、`_event_id` 113（缺失→`event-N`）、`_trace` 122、`_is_command_result` 126、`_as_text` 132、`_arguments_text` 142、`_summarize_args` 150、`_compact_json` 164、`_number` 171、`_extract_call_id` 178、`_extract_tool_name` 196、`_extract_args` 217、`_normalize_tool_calls` 236（缺 id 补 `call_{event}_{n}`）、`_tool_result_content` 265。
- `_build_messages(events,*,triggered,cutoff,max_tool_chars)` 279-397：`call_meta` 索引 296；user（旧图转 `[Image reference]` 路径 325-331）；assistant 带 `reasoning_content` 343；tool.result 未被声明时**合成** assistant.tool_calls 361-382；旧且超长→截断+`[trace:]` 385。
- 摘要片段：`_latest_event` 403、`_pick_text` 412、`_describe_goal` 420、`_describe_plan` 444、`_describe_file_change` 481（`+N -N`）、`_describe_tool_call` 503、`_describe_truncated_results` 510。
- `_boundary_index` 535：`None`→`len(events)`（全摘要）；`_user_requirements` 552（2600 字符预算，从旧往新丢）、`_assistant_conclusions` 585（12×200）、`_experience` 603（20×140，is_error 加 `ERROR:`）。
- `_build_summary` 622-689：11 段（User requirements / Assistant conclusions / Experience / Current goal / Current plan / File changes / Thinking duration / Tool calls / Runtime events / Truncated tool results）678-687。
- `_recent_cutoff` 695、`_generated_text` 708。
- `compact_events(events,*,context_limit,threshold=0.85,keep_recent_turns=4,max_tool_chars=800,before_tokens=None,measure_after=True,rebuild_after_seq=None)` 715-801：`triggered=before_tokens>=threshold*context_limit` 741；触发时 messages 只取 boundary 之后、summary 覆盖全部 743-767；未触发全量投影、summary 空 768-779；`measure_after=False` 复用 before 783-785。`__all__` 804。
- 注意：threshold 默认 0.85（719）与 `config.py:68` 一致，但 `config.py:67` 注释写「80%」——文档漂移。

---

## 3. store.py（752 行）

职责：事件日志（唯一真相）+ 会话/run/队列投影 + 崩溃对账 + provider 消息重建。

- `utc_now` 13（UTC ISO 毫秒）、`TERMINAL_RUN_STATUSES` 21、`is_terminal_run_status` 24、`_loads` 28。
- `repair_tool_call_pairs` 38-73：给每个 assistant.tool_calls 补缺失 tool 消息（`[interrupted: no tool result was recorded]`），修 append-only 历史永久缺口。
- `_map_provider_event` 77-149：user.message（`command_result` 直接丢 82；mentions 拼文本 88-108；images 110）、assistant.message（reasoning→`reasoning_content` 121）、tool.result（images→`build_content` 135）。
- `EventStore` 152：`__init__` 159（`init_db`+`_write_lock`）、`create_session` 165（12 参数 + `session.created` 195）、`events_of_type` 204（newest-first 默认 200）、`event_data_since` 225（**排除 context.compacted** 231）、`last_event_seq` 238 / `last_seq` 365（重复实现）、`get_session` 249、`list_sessions` 257（pinned desc, updated_at desc）、`update_session` 268（白名单 269）。
- `append_event` 290-320：`_write_lock`→`BEGIN IMMEDIATE`→`MAX(seq)+1` 297→INSERT→更新 session.updated_at→COMMIT；返回 `{id,session_id,seq,type,data,created_at}`。
- `list_events` 322（clamp 1..2000）、`all_events` 344。
- `list_runs` 377、`session_runs` 391、`create_run` 403（status=running + started_at）、`get_run` 418（usage 反序列化）、`active_run` 430（最新 running）、`finish_run` 441-465（SQL 守卫 `WHERE status NOT IN (...)` 460 → 终态不可改写）。
- `local_token_usage` 468-508：按 `(run_id,step)` 去重、跳过 `billing_source=="mock"` 489、优先显式 total。
- `list_children` 510、`count_active_children` 521（JOIN runs running）、`provider_messages` 534 / `provider_messages_since` 544（3 类事件，返回 `(items,last_seq)`）。
- `reconcile_sent_queue` 568-638：「sent 但无 user.message」→failed；先按 `queue_id` 精确匹配 605，老数据才用文本**精确相等**且每行只认领一次 612-621。
- `undelivered_injections` 640、`remember_tool` 672 / `is_tool_remembered` 684、`event_by_id` 695、`latest_event` 712、`search_events` 732（只搜 events.data）。

---

## 4. db.py（225 行）

职责：SQLite schema + 每线程连接池。

- `SCHEMA_VERSION` 7=4（**只写不校验**，见 R11）；`SCHEMA` 9-109：sessions 10、events 27（PK `(session_id,seq)`、id UNIQUE）、索引 37/39、runs 42、queue_messages 58（`UNIQUE(session_id,dedup_key)`）、schedules 77（`next_run_at` 存 UTC ISO，字符串比较排序）、meta 99、auto_approvals 104。
- `_PooledConnection` 91-145：`close()` 先 rollback 再归还池 118-126；`__exit__` 委托真连接 115（保留 `with conn` 原子语义）；显式转发 execute/commit/rollback/cursor 129-145。
- `_local` 148 / `_pool` 151（线程本地 `dict[str,Conn]`）；`_open` 159（timeout=30、Row factory、foreign_keys=ON、busy_timeout=30000、`BUDIAN_SQLITE_SYNC=normal|off` 169-171）。
- `connect` 175-190：取池连接→`SELECT 1` 探活 181→坏连接丢弃重开；`close_pool` 193（测试/关停用，**app 从未调用**）。
- `init_db` 204-225：WAL→executescript→4 个 agent 列**加法** ALTER 210-217→upsert `schema_version` 218-222。

---

## 5. app.py（1729 行）

职责：FastAPI 装配（lifespan：store/router/runtime/prewarmer/对账/GC）、安全中间件与鉴权、全部 HTTP/WS 路由、设置与供应商 CRUD。

### 5.1 模块级
`VERSION` 74；`ECONOMY_CONTEXT_LIMIT` 77=384_000；`effective_context` 80（只压低不抬高）；`__getattr__` 94（惰性 httpx，便于打桩）；`active_presets` 106 / `active_api_key` 114；`_provider_payload` 211（`api_key_configured` 真查 secrets 215-219）；`_STATS_ACCUMULATOR_LIMIT` 248=24、`_STATS_FEED_BATCH` 249=2000、`_session_stats_accumulator` 252（OrderedDict LRU 282，`last_seq` 回退即重算 270）；`make_provider` 287。
请求体：`SessionCreate` 120、`WorkspaceCreate` 128、`SessionPatch` 133、`AttachmentRef` 143、`MessageCreate` 148（text 1..200000、images≤8、attachments≤8、language）、`ApprovalDecision` 159、`ModelConfigBody` 164、`BasicSettingsBody` 177（max_subagents 1..8）、`ProviderBody` 187、`QuestionAnswerBody` 196、`DirectivesBody` 200、`GoalActionBody` 206。

### 5.2 `create_app` 325 / lifespan 334-553
1. 339-356 ensure_dirs→`EventStore`→`SettingsStore`（无配置写默认）→`ProviderRouter`。
2. 358-371 **mock 自动升级 router**：存在「已启用+有 Key」供应商时 `effective_provider="router"`；361-362 新增 `and not settings.mock_only` 门控（`--mock` 时禁止升级）。
3. 372-402 presets（router 取设置页模型去重保序，否则 `active_presets`）+ base_provider。
4. 403-423 `SkillManager`；搜索 Key：环境变量优先，否则反查 `api.deepseek.com` 已存 Key 408-418。
5. 424-440 `server_tool_models`；441-457 构造 `Runtime`（`model_contexts` 用 `effective_context`）。
6. 462-482 `CachePrewarmer`（环境变量与设置页开关同时为真）+ 后台 `loop()`。
7. 483-496 `app.state.*`（catalog/deepseek_catalog/skill_manager/search_client/settings_store/provider_router/router_mode）。
8. 500-516 启动对账：running 孤儿 run→`run.interrupted`+`finish_run(interrupted)`，子会话 agent_status=failed。
9. 519-522 注入恢复；523-531 队列 sent 对账（广播 queue.updated）；534-543 `gc_uploads`/`gc_tool_outputs`。
10. 546-553 关停：cancel 预热→`runtime.shutdown()`→`router.aclose()`。

### 5.3 安全与鉴权
`allowed_hosts` 565-572（本机 + `BUDIAN_ALLOWED_HOSTS` + 绑定 host）；`_hostname_of` 577（拒 `@ / \ ? #` 空白与非法端口）；`host_header_allowed` 604；`client_is_in_process` 612（`testserver`）。
CSP 632-638（`script-src 'self'`、`style-src` 含 `unsafe-inline`、显式列 ws 623）；`security_headers` 639；`_with_security_headers` 646（setdefault 不覆盖）。
`guard_cross_origin` 655-705：Host 白名单 661→跨源 403（`/api/health` GET 例外 667-673）→`/api/*` 写请求必须带 content-length 411 且 ≤2MB（`/api/skills` 6.1MB）678-696。
异常处理器 717/723/729（都带安全头）；`cors_preflight` 736；`limit_upload_request` 741（uploads ≤10_065_536）。
`same_origin` 752、`valid_bearer` 755、`valid_cookie` 758、`auth` 761-774（无 token 放行；cookie 路径要求同源 Origin，写操作必须带 Origin）。

### 5.4 路由表（行号为装饰器行）
| 行 | 方法 | 路径 → 作用 |
|---|---|---|
| 778/782 | GET/POST | `/auth/login`→登录页 / 校验 token→303+cookie |
| 792 | GET | `/`→无 cookie 跳登录，否则 index.html |
| 800 | GET | `/api/health`→provider/version/api_key_configured/compact_threshold |
| 829/837 | GET | `/api/cache-prewarm`（只回聚合计数）/ `/api/remote`（局域网共享状态；另有 `/api/remote/*` 与本机专属门禁） |
| 842 | GET | `/api/models`→router 读设置页，否则实时目录并回填 model_contexts 877 |
| 882/907 | POST | `/api/sessions`（workspace 必须绝对路径且存在）/ `/api/workspaces`（可 mkdir） |
| 928/933/973 | GET/GET/PATCH | 会话列表 / 单会话 / 修改（title,workspace,model,effort,mode,archived,pinned） |
| 941/949 | GET/PUT | 会话 directives；`persist_rules` 写 AGENTS.md 966-970 |
| 981/998/1005 | GET | events(after,limit)+last_seq / provider_messages / stats（增量累加器） |
| 1022 | POST | messages→`start_run` 1043；ActiveRunError→入队并 **202** 1071 |
| 1089/1100/1107/1125 | GET/DELETE/POST/DELETE | 队列：读 / 取消单条 / promote（QueueItemMissing 先于 KeyError 1114-1115）/ 清空 |
| 1129/1138 | POST | run 取消 / 前台 shell 转后台（3s 等 detach） |
| 1150/1154/1158/1178 | GET/GET/POST/POST | 审批列表 / 问题列表 / 回答 / 裁决 |
| 1192/1202 | POST | 手动 compact（ValueError→400）/ goal 动作（edit,start,pause,resume,delete；**持 `runtime._lock_for` 1208 直调 `_start_run_locked`** 1230） |
| 1244/1255/1274 | GET/POST/POST | 代理总览 / 给子代理发消息 / 杀子代理 |
| 1286/1290/1309/1316 | GET/POST/GET/DELETE | skills：列表 / 上传(.md/.zip ≤6MB) / 读取 / 卸载 |
| 1323/1332/1373/1457/1464/1476 | GET/PUT/POST/DELETE/PATCH/GET | providers：列表 / 新增改（改 base_url 未重填 Key 回 warning 1368）/ 同步模型（**合并非替换** 1378）/ 删 / 启停 / 明文取 Key |
| 1485/1490/1500/1505 | GET/PUT/GET/GET | basic 设置读/写（即时改预热门控 1497）/ 本地 token 统计 / Go 额度 |
| 1547 | WS | `/ws/sessions/{id}`（见 5.5） |
| 1653/1684/1715 | POST/GET/GET | 上传（image 归一化，attachment 存 .bin）/ 文件预览（禁 data_dir 非 uploads 1703，≤50MB 1710）/ playground |

`TextGZipMiddleware` 1725（最后注册=最外层）；`StaticFiles` 挂 `/` 1728（**吞掉之后未匹配路径**）。

### 5.5 WebSocket 1547-1651
1. Host 白名单（握手不吃 HTTP 中间件）→失败 `close(1008)` 1554-1558。
2. 鉴权：bearer 或（cookie 且同源）；无 token 模式仍校验 Origin，异源先 accept 再 `close(1008)` 1569-1575。会话不存在→`close(4404)` 1579；`after` clamp `[0,2^63-1]` 1587。
3. accept 后 `bus.subscribe`（**先订阅再回放** 1589）。
4. `sender` 1591：2000/批分页拉完整历史（旧实现只拉 2000 会静默丢尾 1592-1594）；>2000 发 `replay.completed` 1611-1615；随后转发 live，按 `seq<=cursor` 去重 1626（transient 无 seq 照转）；`dropped_events>0`→`close(1013,"slow consumer")` 1621。
5. `receiver` 1630：`ping`→`pong`；`cancel`+run_id→`runtime.cancel`。finally cancel sender→`unsubscribe` 1645-1651。

---

## 6. config.py（107 行）

职责：`Settings`（`@dataclass(slots=True)`，全字段 `default_factory` 读环境变量）。`_env_bool` 8（`1/true/yes/on`）、`_env_int` 15（空串回退）。
字段（行/默认）：data_dir 24（`~/.budian-harness`）、host 27/port 28（8787）/api_token 29、**mock_only 32**（`BUDIAN_MOCK_ONLY`，「--mock 明确要求离线，不要自动升级 router」，注释 30-31）、provider 34（mock）、opencode_* 35-38、deepseek_* 39-42、default_model 43、user_agent 44、request_timeout 45（600）、retry_attempts 46（5）、retry_delay 47（5）、max_tool_steps 48（50）、max_subagents 50（8）、approval_timeout 52/question_timeout 53（600）、native_search 54、goal_auto_continue 55、max_goal_continuations 59（100，防失控阀门）、tool_output_limit 60（50k）、max_stored_tool_chars 62（2M）、tool_output_externalize_threshold 66（32768，0=关闭）、compact_threshold 71（**0.85，注释 70 却写 80%**）、upload_retention_days 74（7）、tool_output_retention_days 77（30）、cache_prewarm 81/interval 82（300）/max_sessions 85（3）/max_tokens 88（1）、serve_ui 91、ui_dir 92（`<repo>/dist`）。
`db_path` 97、`tool_outputs_dir` 101、`ensure_dirs` 104（resolve+mkdir，tool-outputs 权限 0700）。

---

## 7. ids.py（22 行）

职责：时间可排序、防碰撞短 ID。`_ALPHABET` 7（base32，去 i/l/o/u）；`_encode(value,width)` 10-15；`new_id(prefix)` 18-22 → `prefix_` + 10 位毫秒 base32 + 16 位（80bit 随机）base32 = 前缀+`_`+26 字符。前缀用例：`ses` `store.py:179`、`evt` 291、`run` 404、`msg` `runtime.py:968`、`trc` 2200、`call` 2320、`inj` 559、`goal` 922。

---

## 8. 风险与陷阱

R1 **会话级内存字典全无淘汰**：`_history_cache`483、`_provider_cache`491、`_token_stats`489、`_session_locks`466、`_last_compaction_summaries`472、`_prompt_freeze`494、`_read_cache`496 只增不减（后者还按「文件×offset/limit」累积），多会话长跑内存单调增长。
R2 **run 终态事件不是该 run 的最后一条事件**：1705 写完 `run.completed` 后，1717-1744 仍会冲刷注入、drain 队列、续跑目标（可能起**新** run 并写 run.started）。把 run.completed 当收尾标记的消费方会漏事件；「终态只写一次」靠 4 处手工预检 1002/1229/1751/1776 + `store.py:460` SQL 守卫双保险，新增收尾路径漏检即产生第二个终态事件。
R3 **队列 pop→建 run 不原子**：`promote_queued`2542 / `_drain_queue`2680 之间崩溃会让行停在 sent，`store.reconcile_sent_queue`568 专为此兜底。`app.py:529` 的 `lost_queue_items` 用 `getattr(app.state,...,0)` 取值从未累加，**丢失条数恒为 0**，监控看不到真实丢失量。
R4 **锁不可重入 + 私有入口**：`_maybe_continue_goal`2442 持锁→2475 `_start_run_locked`；`promote_queued`2560→2567；`app.py:1208`→`1230`；只有 `_flush_injections`2609 走公共 `start_run`。前四处若改成 `start_run`（882 会再取同一把 Lock）即自死锁；`app.py` 直接调运行时私有方法，模块边界已被打破。
R5 **`_history_cache` 键不含设置**：仅 `(last_event_seq, model, summary)` 677-683。`tool_output_limit`、`compact_threshold`、以及被 `app.py:877/1356` 就地改写的 `runtime.model_contexts` 变化都不使缓存失效。
R6 **手动「压缩无收益」后的摘要/历史并存**：`no_gain` 事件 summary=""832，但 `_history_messages` 只在 summary 非空时更新内存摘要 691-692，旧摘要继续被注入 reminder 1499，而历史走全量 759-762 → 模型同时看到旧摘要与全量历史，可能重复或矛盾。
R7 **事件顺序依赖隐式 contextvar**：并发只读靠 `_EVENT_SINK`86/2016 缓冲后统一冲刷；任何绕开 `self._append` 直接 `store.append_event` 的代码会打乱确定性（`app.py:225` 启动对账即这种写法，只手写 publish）。且 sink 模式下 `_append` 不返回 id/seq 625，依赖 `event["id"]` 的调用方会拿到 None（`_notify_parent`2784 即此写法，当前不处于 sink 上下文——待确认）。
R8 **注入与重压缩的顺序依赖**：1403-1411 把注入写事件并 append 到内存 messages；1391 的重建必须在该段**之前**才不重复。把重建挪到注入之后，注入内容会在消息列表出现两次。
R9 **工具结果先外置后截断**：2227 先外置（换回执），2247 才做 `max_stored_tool_chars` 截断；`storage_truncated` 判断 2248 对非 `str` content 直接 `len()`+切片拼接会抛 TypeError（`ToolResult.content` 实际类型待确认）。
R10 **CJK token 估算是启发式**：`context.py:87-98` 按 0.6/0.25 加权、不接分词器，`runtime.py:714` 还把事件条数补进窄字符；阈值判定与真实占用存在系统性偏差，压缩可能早/晚触发。
R11 **没有真正的迁移机制**：`db.py:204-223` 只做加法 ALTER，写 `schema_version=4` 但从不读取比对；连接池线程本地且 `close_pool`（`db.py:193`）在 app 内从未调用，工作线程连接常驻到进程退出。
R12 **根路径静态挂载在最后**：`app.py:1739-1740` `StaticFiles(html=True)` 挂 `/` 会截获所有未匹配请求，之后新增的路由永远不可达。注意 `app.py:795` 还有一个显式的 `GET /` 路由（打包后端用于按 `resolve_ui_dir()` 返回 index.html），它在挂载之前注册，所以优先生效。
R13 **启动对账直接把 running 判死**：`app.py:500-516` 不区分「本进程刚起的 run」，多进程/多 worker 共用一个 DB 时会误杀另一进程的活跃 run（单进程安全；多进程待确认）。
R14 **`_execute` 用的是 run 开始时的会话快照**：`session`1322 循环内不刷新，`agent_name/agent_permission/workspace` 运行中变更不生效；而 goal/directives/roster 每步重读 1439/1454/1491 —— 同一上下文里「半静态半动态」是隐式契约。
