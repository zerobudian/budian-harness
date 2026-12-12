# 性能调优开关（用户可用）

这些开关都**默认关闭**，默认行为与之前完全一致；打开后是显式取舍，不改变功能契约。

## 1. SQLite 同步模式

```sh
BUDIAN_SQLITE_SYNC=normal budian-harness --data-dir .runtime
```

- 默认：`FULL`，每次提交都落盘。
- `normal`：每次提交从约 1.9ms 降到 0.2ms。本机实测：`read_file` 4.6→2.1ms、
  `shell true` 24.9→15.3ms。
- 代价：**机器断电或内核崩溃**可能丢最近若干次提交（进程崩溃不会丢，也不会损坏数据库）。
- 取舍由你决定；生产环境如果在意断电一致性，保持默认。

## 2. 审批「AI 审计员」

`basic.json`：

```json
{"approval_auditor": true}
```

- 「替我审批」模式下，没有被记住规则覆盖的敏感调用，交给一次**无工具**的模型调用裁决：
  只读/可逆/工作区内 → 放行；删除、写入工区外、外发敏感数据 → 拒绝；不确定 → 拒绝。
- 裁决记录为 `approval.audited` 事件；模型调用失败或返回无法解析时，**回退到人工审批**。
- 默认关闭，行为不变。

## 3. 其它已默认启用的优化（无需开关）

- 只读工具同轮并行（写入/shell 仍串行保序）
- `read_file` 结果复用（mtime+size 未变时）
- 历史投影缓存 / provider 消息增量投影 / Token 增量统计
- 工具 schema 渲染缓存、工具描述精简（schema −9.8%）
- 子代理长输出摘要 + 事件 ID 回读

## 4. 如何看效果

```sh
cd backend
python3 scripts/tool_bench.py --runs 15     # 工具调用延迟
python3 scripts/bench.py --runs 3           # 冷启动 / 热请求 / 内存
python3 scripts/e2e_bench.py --runs 10      # 端到端（keep-alive + 整轮 run）
```

数字以本机实测为准，换机型会变化；README 与 `docs/master-plan.md` 记录了口径与地板。
