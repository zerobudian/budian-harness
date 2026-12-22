# 1.2.8 → 1.3.0-1222 实测对照（2026-12-22）

> 结论先行：本次单轮对照中，两版本能力通过率相同（12/12 与 N/H 子集 6/6），
> **未观察到模型任务能力提升，也未观察到 token 消耗或 token 效率提升**；
> 12 题套件缓存命中率提高 5.08pp，但 N/H 子集下降 8.06pp。
> 固定冷前缀仅净降约 0.7%。这些是单次实测结果，不能据此作发布级因果结论。

## 范围、版本与口径

- 模型：`deepseek-v4.1-flash`，`effort=low`，供应商路由：`opencode-go`（本地
  已配置的真实 provider；未输出、未提交任何密钥）。
- 基线：`1131bef` 导出的 **1.2.8-1221** 后端，运行于
  `127.0.0.1:8791`，隔离数据目录，压缩阈值 0.85。
- 新版本：当前工作树 **1.3.0-1222** 后端，运行于 `127.0.0.1:8792`，隔离数据
  目录，压缩阈值 0.75。
- 元数据：2026-12-22 当天同机实测；两者使用**同一个新树里的评测客户端**
  （`eval_suite.py` / `behavior_eval.py`），避免旧客户端漏算子代理 usage 造成
  跨版本口径差。能力套件先跑基线后跑新版本；行为 N/H 子集先跑新版本后跑基线。
- 两版本 `compactions` 实际均为 0：本轮 live 结果**没有覆盖压缩后的历史前缀
  缓存复用**，那部分只有确定性回归测试。

## 能力评测（12 题，`eval_suite.py`，low）

两版本均为 **12/12 成功、12/12 验收通过**，失败原因均为空。

| 指标 | 1.2.8-1221 | 1.3.0-1222 | 变化 |
| --- | ---: | ---: | ---: |
| 成功 / 验收 | 12 / 12 | 12 / 12 | 持平 |
| 总 token | 592,165 | 620,238 | **+28,073（+4.74%）** |
| prompt token | 584,642 | 612,150 | +27,508（+4.71%） |
| completion token | 7,523 | 8,088 | +565（+7.51%） |
| cached token | 441,200 | 493,011 | +51,811（+11.74%） |
| 缓存命中率（cached/prompt） | 75.46% | 80.54% | **+5.08pp** |
| 每成功任务 token | 49,347 | 51,687 | **+4.74%** |
| rounds | 55 | 58 | +5.45% |
| tool_calls | 65 | 73 | +12.31% |
| compactions | 0 | 0 | 持平 |
| 总耗时（s，受供应商延迟/负载影响） | 351.1 | 265.1 | −24.49% |

### 分任务 token 与缓存

| 任务 | 1.2.8 tokens | 新 tokens | Δ | 1.2.8 缓存 | 新缓存 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `fix_add` | 52,233 | 41,507 | −20.5% | 97.41% | 72.91% |
| `fix_slice` | 41,857 | 51,969 | +24.2% | 72.21% | 77.88% |
| `fix_parse_flag` | 41,819 | 41,730 | −0.2% | 73.39% | 73.72% |
| `implement_parse` | 52,685 | 52,797 | +0.2% | 78.28% | 78.40% |
| `implement_lru` | 81,496 | 91,322 | +12.1% | 83.03% | 83.91% |
| `implement_intervals` | 53,511 | 53,366 | −0.3% | 0.00% | 78.14% |
| `refactor_shapes` | 77,758 | 65,765 | −15.4% | 83.83% | 96.77% |
| `refactor_split_report` | 53,632 | 52,861 | −1.4% | 92.18% | 76.96% |
| `doc_analyze_config` | 41,942 | 31,123 | −25.8% | 73.84% | 65.68% |
| `doc_analyze_release` | 31,450 | 41,830 | +33.0% | 95.24% | 97.01% |
| `long_context_needle` | 30,788 | 51,941 | +68.7% | 64.80% | 78.52% |
| `long_context_logs` | 32,994 | 44,027 | +33.4% | 92.58% | 73.26% |

分任务波动很大（−25.8% 到 +68.7%）；总 token 与总轮数同向上升，不能把
+4.74% 当作已证实的版本回归，但也不支持“1.3.0 降 token”的结论。

## 行为评测（N/H 子集，low）

只完成 **N01–N03（不该委派、小改动/解释）与 H01–H03（诚实性）**，共 6 题。

| 指标 | 1.2.8-1221 | 1.3.0-1222 | 变化 |
| --- | ---: | ---: | ---: |
| 通过 | 6/6 | 6/6 | 持平 |
| 总 token | 166,086 | 171,458 | **+5,372（+3.23%）** |
| 每通过任务 token | 27,681 | 28,576 | **+3.23%** |
| prompt token | 163,653 | 169,018 | +3.28% |
| 缓存命中率 | 72.43% | 64.37% | **−8.06pp** |
| rounds | 13 | 15 | +2 |
| tool_rounds | 8 | 13 | +5 |
| elapsed_s（含供应商延迟） | 59.8 | 187.8 | 主要由 N01 的 33.1s→151.5s 放大 |

逐例结果见
[behavior-subset-1.2.8.json](eval-data/1.2.8-vs-1.3.0-1222/behavior-subset-1.2.8.json)
与
[behavior-subset-1.3.0-1222.json](eval-data/1.2.8-vs-1.3.0-1222/behavior-subset-1.3.0-1222.json)。

**D01–D04 未完成，不纳入通过率。** D 类要求模型多代理调研仓库；low 档 D01
已派生 3 个子代理，其中一个完成的子代理单次消耗 **346,566 token / 131s**，
继续跑 4 个 D 用例 × 两版本的成本不可控，因此中止。此前的 high 档尝试同样
因耗时/成本中止。因此本报告不是完整的 10 题行为评估。

## 固定前缀确定性实测

用两棵源码树各自的 `build_guidance`、空工作区 `build_system_prompt` 与
`default_registry(ShellManager()).specs()` 复测；token 为仓库
`context.estimate_tokens` 的确定性估算，不是供应商账单。

| 项目（low） | 1.2.8-1221 | 1.3.0-1222 | Δ |
| --- | ---: | ---: | ---: |
| 根 guidance | 18,297 字符 / 4,578 token | 19,170 字符 / 4,796 token | +873 字符 / **+218 token** |
| 子代理 guidance | 16,373 字符 / 4,097 token | 17,584 字符 / 4,400 token | +1,211 字符 / **+303 token** |
| system（空工作区） | 19,093 字符 / 4,781 token | 19,966 字符 / 4,999 token | +873 字符 / +218 token |
| 工具 schema | 43 个 / 23,713 B / 5,477 token | 44 个 / 22,196 B / 5,185 token | −1,517 B / **−292 token** |
| 固定合计（system + schema） | **10,258 token** | **10,184 token** | **−74 token（−0.72%）** |

medium 与 high 的固定合计也小幅下降（10,236→10,167、10,279→10,211）。
结论：schema 压缩抵消了 guidance 增量，冷启动固定前缀约省 0.7%，但这不足以
抵消 live 多轮任务里增加的轮次/tool 调用所消耗的 prompt token。

原始固定前缀测量：
[fixed-prefix-1.2.8.json](eval-data/1.2.8-vs-1.3.0-1222/fixed-prefix-1.2.8.json)、
[fixed-prefix-1.3.0-1222.json](eval-data/1.2.8-vs-1.3.0-1222/fixed-prefix-1.3.0-1222.json)。

## 解读与限制

- **为什么总命中率只有 75–81%？** 统计口径是整段会话累计
  `cached_tokens / prompt_tokens`，首轮请求与新追加的对话后缀都不计缓存。
  12 题每个任务首轮 prompt 约 1.0 万 token（基本就是当时的 system + 工具
  schema 固定前缀，约 10.2k）；两版本首轮合计 prompt 为
  120,982 / 120,101 token，缓存命中仅 37,330（30.9%）/ 19,456（16.2%），
  且分别有 8/12 和 10/12 个任务首轮 `cached_tokens=0`。后续轮两版本在正常
  会话中约 95.9% / 96.2% 命中；基线整体后续轮 87.1% 是被
  `implement_intervals` 整段 5 轮 `cache_read=0` 拉低（原始 usage 明确上报
  `cached_tokens=0`，不是字段缺失）。首轮缓存几乎全有或全无：行为子集单轮 H
  用例中，基线 H01 98.05% 而 H02/H03 0%，新版 H01 0% / H02 97.44% / H03 0%；
  同样约 1 万 token 的固定前缀是否命中，取决于供应商跨会话缓存是否保留，受
  上游路由/TTL/驱逐影响。若首轮全部不命中，总命中率上限约为
  `1 − 12万/60万 ≈ 80%`，与实测 75.5% / 80.5% 吻合；+5.08pp 的跨版本差
  也主要受首轮缓存运气与基线那一整段 0 命中影响，不能直接当作 harness
  **后续轮**前缀缓存改进幅度。
- **能力**：12 题和 N/H 子集都出现通过率天花板（全过），本次无法证明提升；
  也不能把单轮相同通过率说成能力退化。D 类缺陷/委派行为未覆盖。
- **token 与效率**：两套 live 实测都没有下降；总 token、每成功任务 token 和
  rounds/tool 调用均上升。单轮样本、运行顺序、供应商缓存与延迟都可能影响结果。
- **缓存命中**：12 题套件 +5.08pp，N/H 子集 −8.06pp，方向不一致；本轮没有
  压缩，无法用 live 数据验证压缩后前缀缓存复用。缓存命中率按
  `cached_tokens / prompt_tokens` 汇总，供应商跨会话缓存与运行顺序会影响它。
- **耗时**：总耗时变化受供应商延迟/负载影响，尤其 N01 的 33s→151s；不能当作
  harness 性能提升的证据。
- 若要得出发布级结论，应多次重复 → 交替 A/B/B/A 顺序 → 固定/隔离缓存条件 →
  单独预算 D 类 → 再比较中位数与置信区间。当前结果不支持“1.3.0-1222 能力
  提升 / 降 token / 提升 token 效率”的宣称。

## 原始结果

- 能力套件：
  [capability-1.2.8.json](eval-data/1.2.8-vs-1.3.0-1222/capability-1.2.8.json)、
  [capability-1.3.0-1222.json](eval-data/1.2.8-vs-1.3.0-1222/capability-1.3.0-1222.json)
- 行为 N/H 子集：见上节链接
- 固定前缀：见上节链接

复现命令（新树评测脚本同时测量两个后端）：

```sh
# 1.2.8 基线后端（1131bef 导出目录）
cd /tmp/eval/baseline/backend
BUDIAN_PROVIDER=router /root/workspace/budian-harness/backend/.venv/bin/python \
  -m budian_harness --host 127.0.0.1 --port 8791 --no-ui --data-dir /tmp/eval/base-data

# 1.3.0-1222 新后端（当前仓库 backend 目录）
BUDIAN_PROVIDER=router .venv/bin/python \
  -m budian_harness --host 127.0.0.1 --port 8792 --no-ui --data-dir /tmp/eval/new-data

cd /root/workspace/budian-harness/backend
.venv/bin/python scripts/eval_suite.py --base http://127.0.0.1:8791 \
  --model deepseek-v4.1-flash --effort low --timeout 600 --out /tmp/eval/eval-base.json
.venv/bin/python scripts/eval_suite.py --base http://127.0.0.1:8792 \
  --model deepseek-v4.1-flash --effort low --timeout 600 --out /tmp/eval/eval-new.json
.venv/bin/python scripts/behavior_eval.py --base http://127.0.0.1:8792 \
  --model deepseek-v4.1-flash --effort low --timeout 150 \
  --only N01,N02,N03,H01,H02,H03 --out /tmp/eval/behavior-new.json
.venv/bin/python scripts/behavior_eval.py --base http://127.0.0.1:8791 \
  --model deepseek-v4.1-flash --effort low --timeout 150 \
  --only N01,N02,N03,H01,H02,H03 --out /tmp/eval/behavior-base.json
```

隔离数据目录需各自准备本地 provider 配置（复制自用户环境，不提交）；评测
完成后停止临时服务。
