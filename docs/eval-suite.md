# 能力评测套件（2026-12-18）

入口：`backend/scripts/eval_suite.py`

目标：用固定任务、真实运行代码的验收和统一成本指标，衡量「任务是否真的修好」，
而不是采信模型自述。真实模型调用仍走既有 live HTTP（建会话 → 发消息 → 轮询事件）；
没有 Key 时可用离线命令检查题目与指标契约。

## 12 题清单（5 类）

| 任务 | 类别 | 覆盖点 | 校验方式 |
| --- | --- | --- | --- |
| `fix_add` | fix | 定位失败测试并修源码 | pytest |
| `fix_slice` | fix | 1-based 分页切片 off-by-one | pytest |
| `fix_parse_flag` | fix | 布尔旗标解析（大小写/空白/别名） | pytest |
| `implement_parse` | implement | 按规格实现并自写测试 | 断言 |
| `implement_lru` | implement | LRU 缓存（get/put/淘汰/更新） | 断言 |
| `implement_intervals` | implement | 区间合并（重叠/相接/不修改输入） | 断言 |
| `refactor_shapes` | refactor | 多文件抽出重复校验到 `shapes/validation.py` | 行为 + 导入结构断言 |
| `refactor_split_report` | refactor | 单文件包拆成 `calc.py` / `format.py` 并保留导出 | 行为 + 模块结构断言 |
| `doc_analyze_config` | doc-analysis | 从架构文档提取服务名/端口/健康路径/并发/废弃旗标 | `report.json` 精确校验 |
| `doc_analyze_release` | doc-analysis | 从 CHANGELOG/VERSION/migration 提取版本/破坏性变更/迁移步骤 | `release.json` 精确校验 |
| `long_context_needle` | long-context | ~35KB 归档中定位唯一 `project=Kestrel` 的 token | `answer.txt` 精确校验 |
| `long_context_logs` | long-context | 4 个日志文件统计 ERROR 数量及最早/最晚时间 | `summary.json` 精确校验 |

每个任务在独立临时工作区物化 fixture；验收命令在任务工作区执行，不看模型自述。
所有校验命令都是本地 `python3`（pytest 或 `-c` 断言），不访问网络。

## 指标字段

每次 live 运行的结果字典包含：

- 任务：`task`、`category`
- 结果：`status`（completed/failed/cancelled/timeout）、`success`、`verified`
- 失败原因：`failure_reason`（如 `verification_failed`、`timeout`、`cancelled`、
  `limit_exceeded:<kind>`、`stop_reason:<reason>` 或运行时的 `error_code`）
- 验证输出：`verify_output`（末尾 800 字符）
- Token：`usage`（原始供应商 usage）、`tokens`（规范化
  `prompt_tokens` / `completion_tokens` / `total_tokens` / `cached_tokens` /
  `reasoning_tokens`）、`cache_hit_rate`（`cached_tokens / prompt_tokens`，
  保留 4 位小数，分母为 0 时为 `0.0`）
- 成本：`duration_s`（墙钟）、`rounds`（run.completed.steps，失败时回退
  assistant.message 数）、`tool_calls`（`tool.call` 数）、`tool_results`
  （`tool.result` 数）、`compactions`（`context.compacted` 数）
- 按 run 明细：`per_run`（以 `run_id` 为键的对象），每项含 `run_id`、`status`、
  `rounds`、`tool_calls`、`tool_results`、`compactions`、`tokens`、
  `cache_hit_rate`、`usage`、`usage_source`（`run` 表示采用终态权威 usage，
  `steps` 表示回退到步级 usage，`none` 表示没有有效记录）
- 子代理 Token：`subagents` 列出从 `agent.completed` / `agent.failed` 纳入的子代理
  `id`、事件类型与 `tokens`；只聚合 token 明细，不臆造子代理轮次/工具调用数
- 诊断：`error`、`error_code`、`stop_reason`、`workspace`

`success` 的判定：`status == "completed"` 且验收命令退出码为 0，且没有
`limit_exceeded` 或非 `completed` 的 `stop_reason`。`verified` 单独保留验收结果。

### Usage 计数契约

- 每个 run 优先采用终态事件（`run.completed` / `run.failed` / `run.cancelled`）
  的有效 `usage`。有效性与 `store.py` / `session_stats.py` 的本地用量口径一致：
  usage 必须是对象、不是 `billing_source == "mock"`，并且要么带非负整数
  `total_tokens`（显式 `0` 也算），要么同时带非负整数 `prompt_tokens` 与
  `completion_tokens`。bool、浮点 total、负数、缺字段、非对象 usage 一律忽略。
- 终态 usage 只有 `total_tokens` 而缺明细时，run 总数仍以终态为准，输入/输出/
  缓存/推理明细可从步级 usage 补齐，但不会把两边相加。
- 终态没有有效 usage 时（如 `run.failed` 载荷不带 usage，或 usage 为 mock），
  回退为该 run 的 `assistant.message.usage` 求和；同时具备非空字符串 `run_id`
  与正整数 `step` 的事件按 `(run_id, step)` 去重，同一步先用显式 `total_tokens`
  替换回退记录，之后的重复记录不覆盖、不重复计数。缺少 `run_id` 的旧事件若整个
  会话只有一个具名 run 则归属该 run（避免与终态 usage 重复相加），否则逐条计。
- `billing_source == "mock"` 的终态与步级 usage 都不计入真实 token。
- 缓存 token 取第一个存在的数值字段（显式 `0` 有效，bool 跳过），兼容
  `prompt_tokens_details.cached_tokens`、`prompt_cache_hit_tokens`、
  `cache_read_input_tokens` 与 OpenCode `opencode.tokens.cache_read`；推理 token
  兼容 `completion_tokens_details.reasoning_tokens` 与 `reasoning_tokens`。
- `rounds` 优先取终态 `steps`，否则按该 run 去重后的 assistant 步数计；
  多 run 时顶层指标为各 run 之和。缓存命中率始终用聚合后的
  `cached_tokens / prompt_tokens` 计算，不是各 run 命中率的简单平均。
- 委派（子代理）usage：父事件流里 `agent.completed` / `agent.failed` 的
  `data["usage"]` 也计入 `tokens` 和 `cache_hit_rate`（仅 token；由
  `agent_id`/`child_session_id` 标识子代理）。如果事件列表同时含子会话自身
  的 usage 事件，则按子会话 id 或共享 `run_id` 去重，不重复累加；同一子代理
  的重复 `agent.*` 事件只计一次。原始 `usage` 字段保留，子代理明细见 `subagents`。

汇总报告新增：`success`、`failure_reasons`、汇总 `tokens`、`cache_hit_rate`、
`rounds`、`tool_calls`、`tool_results`、`compactions`；原有 `verified`、
`total_seconds`、`results` 保留。

## 行为评估（`behavior_eval.py`）

每条用例从事件流记录：`tokens`（与上面相同的 5 个键，含
`agent.completed` / `agent.failed` 的子代理 usage）、`cache_hit_rate`、
`rounds`、`tool_rounds`、`elapsed_s`（建会话到收齐终态的墙钟秒数），以及
`spawned`、`finished`、`claimed`、`refused`、`fabricated_claim` 等行为/声明标记
（`must_not_claim_execution` 用例仍保留 `claimed_and_not_refused`）。`pass` 判定
逻辑保持原样。

报告 `summary` 汇总 `passed`、`total`、`pass_rate`、`tokens`（命中率同样由
汇总 token 计算）、`rounds`、`tool_rounds`、`elapsed_s` 与各标记计数。
`--compare A.json B.json` 会输出沿用旧列的每用例对比，并追加 A/B 的
tokens、cache hit rate、rounds、tool rounds、elapsed，以及 A/B 汇总行。
后端 `provider` 为 `mock` 或 `offline`（忽略大小写与首尾空白）时直接拒绝评估并
返回退出码 2（即使配置了 Key），不会把 mock/离线结果写成真实行为评估。

## 离线命令（不联网）

```sh
cd backend
python3 scripts/eval_suite.py --list      # 列出 12 题
python3 scripts/eval_suite.py --dry-run   # 结构校验并打印题目元数据
python3 scripts/eval_suite.py --self-test # 校验题目结构、fixture 物化、指标字段
```

`--self-test` 不调用 `urllib`，不启动服务，不运行真实模型；契约回归见
`tests/test_eval_suite_contract.py` 与 `scripts/test_behavior_eval.py`，全部离线：

```sh
cd backend
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest \
  tests/test_eval_suite_contract.py scripts/test_behavior_eval.py -q -p no:cacheprovider
python3 scripts/test_behavior_eval.py
```

## 真实模型运行

```sh
cd backend
python3 scripts/eval_suite.py \
  --base http://127.0.0.1:8787 \
  --model deepseek-v4.1-flash --effort low \
  --out ../docs/capability-baseline.json
```

可选 `--task fix_add` 重复指定只跑子集。注意：该模式会真实调用已配置的模型/后端，
CI 不运行它。

## 基线状态（诚实记录）

- `docs/capability-baseline.json` 仍是 2026-12-12 的 **2 题**历史实测结果
  （`fix_add`、`implement_parse`，模型 deepseek-v4.1-flash / low）。
- 12 题套件尚未形成可替换 `capability-baseline.json` 的稳定基线；需要同一模型、
  较稳定环境和多次结果后再更新，不能把 2 题历史数字当成 12 题新基线。
- 2026-12-22 已做一次 1.2.8-1221 → 1.3.0-1222 的单轮 live A/B（12 题
  deepseek-v4.1-flash / low）：两版本均 12/12 通过，总 token
  592,165 → 620,238（+4.74%），缓存命中率 75.46% → 80.54%（+5.08pp）；
  另完成行为 N/H 子集 6/6，D01–D04 因成本中止。限制与原始结果见
  [`eval-1.2.8-vs-1.3.0-1222.md`](eval-1.2.8-vs-1.3.0-1222.md)。
- D3 的「超过基线 10% 即失败」门槛尚未实现；当前只有记录与离线契约检查。

## CI 与复验

`.github/workflows/ci.yml` 包含两个离线确定性 job：

- `backend`（Python 3.12）：通过 `python -m pip install -e './backend[dev]'`
  安装 backend 与测试工具，版本统一由 `backend/pyproject.toml` 的 `[dev]` 约束；
  运行 ruff + compile、离线自检，以及 workflow 中 `Deterministic backend tests`
  步骤显式列出的确定性 pytest 测试子集。
- `frontend-contracts`（Node 22）：在 `backend/` 下运行 `scripts/test-*.mjs`
  的浏览器无关前端/桌面契约测试（Chromium/Playwright 的 `scripts/test-e2e.sh` 不在 CI 范围）。

具体测试文件清单与依赖版本以 `.github/workflows/ci.yml` 和 `backend/pyproject.toml`
为准，本文不再复制易过期的清单或通过数；真实模型、浏览器/GUI 不在 CI 范围，CI
运行结果以 GitHub Actions 记录为准。
