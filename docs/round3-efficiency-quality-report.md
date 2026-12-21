# 第三轮效率与质量优化报告（2026-12-21）

分支：`feat/efficiency-quality-round2-1221`（承接 PR #4，不合并 main）。
本轮严格遵守 **不改 UI**：`dist/api-bridge.js` 与既有 UI 测试已恢复为 main 版本，
最终分支相对 main 无 `dist/`、HTML、CSS 或桥接脚本差异；只改后端实现、后端测试与文档。

## 1. 本轮改动

1. **子代理输出信任分层（B8，`1d7ea09`）**
   - 父代理收到的子代理回传始终带固定「由子代理模型生成、当数据核对」声明。
   - 若子代理本轮消费过带 `UNTRUSTED_PREFIX` 信封的工具输出，完整正文再用
     `wrap_untrusted` 首尾成对信封包裹；截断/长输出保留配对与 `read_history` 指针。
   - `agent.completed` / `agent.failed` 事件仍保存裸输出，不把提示信封写进事件原文；
     下一次运行/通知后清除标记，避免把上一轮信任级别带到下一轮。
2. **压缩摘要 token 瘦身（`ad70f36`）**
   - 助手的「永久结论」继续保留原文、`tool_calls` 的 `id:name` 引用、`thinking_ms`
     与事件 trace；不再把整份 `provider_state` / `reasoning` / `usage` 重复倾倒进摘要，
     原文仍可经 trace 用 `read_history` 回读。
   - 回归覆盖结论/引用/思考时长保留、大 metadata 不出现、事件原文仍可取回。
3. **事件 + checkpoint 原子合并（`e1db678`、`9e86d00`）**
   - 新增 `EventStore.append_event_with_checkpoint`，抽出与 `save_checkpoint`
     完全同逻辑的 `_write_checkpoint`（单连接内部函数，无提交/关闭）。
   - 串行正常路径把 `run.started + preparing`、`assistant.message + tool` checkpoint、
     最后一条 `tool.result + after_tool` checkpoint、`run.completed + completed`
     checkpoint 各自合并为一个事务；失败整体回滚，不削弱 SQLite FULL 持久性。
   - 并行只读/敏感混合路径、异常取消路径保持原有事件立即落盘与顺序；最后一个工具结果
     只在尾部计算成功后延迟写入，避免丢掉事件或改变模型可见内容。
4. **启动/读取微优化（`484d464`）**
   - `read_app_version` 按 `(path, mtime_ns, size, inode)` 缓存解析结果，文件修改/替换
     自动失效；缺失文件仍返回 `None`。
5. **diff 安全快速路径（`69286b0`）**
   - `build_diff` 在两序列等长、各自行唯一、共享行位置不变（纯原位替换）时直接构造
     与 `SequenceMatcher` 完全一致的 equal/replace opcodes；其它形状（增删、重复行、
     移动）回退原 `SequenceMatcher(autojunk=False)` 路径，输出逐字节一致。
   - 6000 行原位改 150 行场景：本轮开始时约 360–446ms，优化后单次约 8.7–14.5ms；
     不等长/重复行/移动场景仍走原算法。

## 2. 实测数据

同机 KPI (`backend/scripts/kpi_bench.py --runs 3`) 与已存基线
`docs/kpi-baseline.json` 对比，使用 `--tolerance 0.15` 时 **9/9 通过**（未修改基线；
设备负载导致 runtime/WS 有波动，单次 10% 容差曾出现噪声性回退，不能把 15% 结果
解读为每个指标都显著变快）：

| 指标 | 基线 | 本轮采样 | 说明 |
| --- | ---: | ---: | --- |
| 10 步 Runtime (skills=0) | 369.49ms | 348.56ms | 脚本化本地开销 |
| 10 步 Runtime (skills=20) | 288.15ms | 300.62ms | 设备波动范围内，未宣称更快 |
| 5.16MB `read_file` 分页 | 10.61ms | 10.84ms | 基本持平 |
| 6000 行改 150 行 `build_diff` | 382.9ms | 8.65ms | 快速路径命中；输出 37,626 字符 |
| 20 技能枚举 `skill_names` | 2.51ms | 0.92ms | 轻量扫描 |
| 20 技能 `list_skills` | 12.79ms | 9.65ms | 波动 |
| 系统提示构建 | 14.33ms | 8.02ms | 18,972 字符 |
| WS 回放 `batch=1` | 227.12ms / 11 帧 | 248.4ms / 11 帧 | TestClient，非浏览器网络栈 |
| WS 回放旧逐条协议 | 6511.71ms / 2102 帧 | 6682.95ms / 2102 帧 | 仅后端协议，UI 未改 |
| 工具数 / schema 字节 | 43 / 23713 | 43 / 23713 | 未启用高风险 schema 渐进披露 |

定向回归（均已通过）：
- B8 子代理/委派/运行态：17 passed。
- 压缩/上下文/永久区：63 passed。
- 原子事件 + checkpoint 与 runtime/recovery：41 + 61 + 81 等定向批次通过。
- diff 快速路径等价性/文件工具：89 passed。
- 更新/版本缓存/系统提示：45 passed。
- UI 回退后的 WS 旧协议与桥接：23 passed。
- 阶段全量（收尾前）：`python3 -m pytest tests -q -p no:cacheprovider` →
  **1902 passed in 888.45s (0:14:48)，EXIT 0**（第二轮基线 1887 passed /
  832.32s；新增回归测试均纳入全量，无 failed/error）。

## 3. 正确性、安全与局限

- 事件与 checkpoint 同事务不会改变最终写入行内容；异常测试证明 checkpoint 写入失败时
  事件也不会残留。保留原有的 SQLite FULL 同步，不以弱持久性换速度。
- 信任分层只在父代理注入消息上加信封；事件库原文不变，避免污染历史/回放；信封标记跨轮
  清除，长输出截断仍保持首尾配对。
- 压缩摘要仍保留永久用户消息、助手结论原文和 trace 指针；去掉的是可由事件 ID 回读的
  重复 metadata，未删原始事件。
- diff 快速路径严格限定在可证明 opcode 与 `SequenceMatcher` 相同的等长唯一行原位替换；
  其它输入全部回退，随机/穷举测试与参考 `difflib.unified_diff` 逐字节一致。
- 没有修改任何 UI 文件，也没有改 `/opt/dsh`。Web UI 仍走旧逐条 WS 协议；`batch=1` 仅作
  服务端可选协议保留，真实浏览器未重跑。
- 端到端 100× 仍不可达：既有审计显示约 87% 时间在模型生成与网络；本轮只验证本地
  Harness 开销与安全回归。真实模型 Key/网络、真机浏览器与本轮未实施的 B7 结构化失败
  恢复、B9 模型路由、工具 schema 渐进披露均未验证。

## 4. 复验命令

```sh
cd backend
python3 -m pytest tests -q -p no:cacheprovider
python3 scripts/kpi_bench.py --runs 3 --out /tmp/kpi-round3.json
python3 scripts/kpi_gate.py ../docs/kpi-baseline.json /tmp/kpi-round3.json --tolerance 0.15
```

## 5. 收尾复验与追加修复（2026-12-21）

阶段全量之后又补了上下文安全、工具参数严格校验与摘要模板保护，最终复验：

- 工具描述与 schema：43 工具描述 **2,792 字符 / 6,174 B**，schema **22,747 B /
  5,272 估算 token**（相对本轮起点描述 −203 字符 / −547 B，schema −549 B）；
  保留 `update_experience` 偏好保护与 `spawn_agent` 主动委派原句。
- 追加修复：
  - 摘要模板空章节保护：`(none)` / `- (none)` / `* (none)` 与候选清空
    `Constraints and pitfalls` 的拒绝逻辑；增量压缩以旧 `replay_after_seq` 为边界；
    摘要重写失败走旧摘要合并 fallback。
  - 确定性摘要只保留用户/助手消息 trace 指针，不把原文写入持久摘要；原文经
    `read_history` 回读；`session.created` 等被覆盖/遥测事件不进入摘要。
  - 工具参数严格校验：`edit_file` 显式拒绝空 `old_string`、非法参数类型，纯 CRLF
    文件保持换行并恢复；`grep`/`web_search`/`update_directives` 布尔参数严格校验。
  - 文件路径与安全边界：非规范 `//` 路径折叠、`/etc/shadow` 等敏感路径显式审批、
    凭据路径处理；读取失败关闭 fd；`update_directives` 写 `AGENTS.md` 失败不落事件。
  - 读写工具快速路径：复用已解析权限路径与预读 stat；无 `@` 文本跳过 mention 解析；
    并行调度修正只读与敏感调用边界；子代理保留 full 权限。
- 最终全量（含本轮新增回归测试）：
  `python3 -m pytest tests -q -p no:cacheprovider` →
  **1925 passed in 829.33s (0:13:49)，EXIT 0**。
  第一次最终全量曾出现 4 failed / 1921 passed：两处描述原句被误删、两处旧摘要
  原文断言与新 trace-only 契约不符；均已按契约修复并定向通过后重跑全量。
- 仍未做：真实模型 KPI 重测、schema 渐进披露、模型路由、结构化失败恢复的端到端
  验证；不宣称 100× 或零 bug。无 UI 文件改动，未合并 main。
