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
  `reasoning_tokens`）
- 成本：`duration_s`（墙钟）、`rounds`（run.completed.steps，失败时回退
  assistant.message 数）、`tool_calls`（`tool.call` 数）、`tool_results`
  （`tool.result` 数）、`compactions`（`context.compacted` 数）
- 诊断：`error`、`error_code`、`stop_reason`、`workspace`

`success` 的判定：`status == "completed"` 且验收命令退出码为 0，且没有
`limit_exceeded` 或非 `completed` 的 `stop_reason`。`verified` 单独保留验收结果。

事件的 usage 优先取终态事件的权威 usage；终态事件没有 usage 时（如当前
`run.failed` 载荷）回退为逐条 `assistant.message.usage` 求和。缓存 token 解析顺序与
`session_stats.py` 保持一致，兼容 `prompt_tokens_details.cached_tokens`、
`prompt_cache_hit_tokens`、`cache_read_input_tokens` 与 OpenCode `opencode.tokens.cache_read`。

汇总报告新增：`success`、`failure_reasons`、汇总 `tokens`、`rounds`、`tool_calls`、
`compactions`；原有 `verified`、`total_seconds`、`results` 保留。

## 离线命令（不联网）

```sh
cd backend
python3 scripts/eval_suite.py --list      # 列出 12 题
python3 scripts/eval_suite.py --dry-run   # 结构校验并打印题目元数据
python3 scripts/eval_suite.py --self-test # 校验题目结构、fixture 物化、指标字段
```

`--self-test` 不调用 `urllib`，不启动服务，不运行真实模型；可用
`tests/test_eval_suite_contract.py` 作为契约回归（8 项，全部离线）。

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
- 12 题套件的真实模型基线尚未重跑；需要同一模型、较稳定环境和多次结果后再更新，
  不能把 2 题历史数字当成 12 题新基线。
- D3 的「超过基线 10% 即失败」门槛尚未实现；当前只有记录与离线契约检查。

## CI 与复验

`.github/workflows/ci.yml`（Python 3.12）：通过 `python -m pip install -e './backend[dev]'`
安装 backend 与测试工具，版本统一由 `backend/pyproject.toml` 的 `[dev]` 约束（当前
`pytest==9.2.0`、`pytest-asyncio==1.5.0`、`ruff==0.17.7`），运行 ruff + compile、离线自检和
明确确定性测试子集：

```
tests/test_eval_suite_contract.py
tests/test_prompt_guidance.py
tests/test_child_summary.py
tests/test_permission_rules.py
tests/test_workspaces.py
tests/test_worktrees.py
tests/test_workspace_integration.py
tests/test_assignments.py
tests/test_assignment_runtime.py
tests/test_assignment_api.py
tests/test_agent_user_api.py
tests/test_startup_recovery.py
tests/test_runtime_recovery_limits.py
tests/test_cli.py
tests/test_env_isolation.py
tests/test_acp.py
tests/test_turn_projection.py
tests/test_exec_cli.py
tests/test_sdk.py
tests/test_token_stats.py
tests/test_parallel_tools.py
tests/test_compaction_quality.py
tests/test_ui_zcode_parity_contract.py
```

本地同一子集已验证为 **257 passed**（pytest 9.2.0 / pytest-asyncio 1.5.0）。
**GitHub Actions 上的 ci.yml 尚未实际运行过**；真实模型、浏览器/GUI 不在 CI 范围。
