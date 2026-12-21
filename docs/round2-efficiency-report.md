# 第二轮效率与质量优化报告（2026-12-21）

> 分支：`feat/efficiency-quality-round2-1221`（基于 main `1131bef`，仅提交 PR，不合并 main）。
> 环境：Android 手机 Ubuntu proot，aarch64，Python 3.12；`/opt/dsh/` 未改动。
> 口径：数字均为本机实测；脚本化 10 步基准只测 Harness 本地开销，不含真实模型/网络延迟。

## 1. 本轮改动

1. **路径/权限解析去重**：`path_policy.py` 增加已解析路径变体
   （`is_pseudo_fs_resolved` / `is_in_data_read_dir_resolved` /
   `is_credential_path_resolved` / `read_access_reason_resolved`）；
   `permission_rules.build_scope`、`permissions.dynamic_sensitive_reason`、
   `approval_rules` 复用已解析路径。`_file_scope` 在无 `..` 且各路径段均非符号
   链接时直接使用词法绝对路径（此前工作区已由 `validate_session_workspace`
   返回 realpath）。`read_file` 由 Runtime 预先解析一次并传给工具与读缓存，
   避免同一步重复 `realpath`。
2. **系统提示/AGENTS.md/技能缓存**：`Runtime._system_prompt_for` 按会话缓存
   冻结系统提示，key 覆盖工作区、语言、模型/effort、ultra、自定义指令、
   MCP、冻结技能（名称+描述）、directives/experience 等；AGENTS.md 按
   lstat 指纹（不存在时按工作区根目录指纹）验证并缓存，仍拒绝 symlink、
   符号链接工作区与凭据位置；`SkillManager.skill_names()` 提供轻量变更检测
   （保留 `runtime._skill_names` 对无该方法的测试替身回退）；
   `sanitize_custom_instructions` 加 LRU。`save_checkpoint` 改为单连接单事务
   读写并直接返回与 `get_checkpoint` 一致的字典。
3. **文件工具**：`read_file` 分页在仅 LF 的 UTF-8 文本上只解码选中行
   （单次 `bytes.find` 检测非 LF 行分隔符；大 offset 用 `bytes.split` 定位），
   其它 Unicode 行分隔符回退到原 `decode().splitlines()` 语义；
   `build_diff` 只跑一次 `SequenceMatcher`，用 `_unified_from_opcodes`
   复刻 `difflib.unified_diff` 的分组/格式与 120000 字符截断。
4. **WebSocket 历史回放批量帧**：服务端支持可选 `?batch=1`，每帧最多 200
   条历史事件（`replay.batch`），前端 `dist/api-bridge.js` 连接带
   `&batch=1` 并按序展开应用；未带 `batch=1` 的旧客户端保持逐条协议。

## 2. 实测数据（同一台手机，改动前/后对照）

| 场景 | 优化前/旧实现 | 优化后 | 说明 |
| --- | --- | --- | --- |
| 脚本化 10 步 Runtime（skills=0/20 各 2 次） | 584–745ms/10 步 | 271.5–318.4ms/10 步 | 不含真实模型时间；优化后范围含两档技能数 |
| `read_file` 分页，5.16MB / 12 万行 | 34.0–36.7ms/次（完整 decode+splitlines） | 13.2–25.5ms/次（offset=1/500/5000/60000） | 小 offset 约 2.5×，大 offset 约 1.4× |
| `build_diff`，6000 行改 150 行 | 147.5ms/次（两次 SequenceMatcher + unified_diff） | 98.5ms/次 | 输出逐字节一致，42,526 字符 |
| 20 个技能枚举 | `list_skills` 8.07ms/次 | `skill_names` 1.42ms/次 | 约 5.7×（热缓存下） |
| AGENTS.md 读取/校验（约 1.3 万字符） | 直接 `build_system_prompt` 冷读 16.02ms/次 | `_agents_md_cached` 热校验 0.59ms/次 | 约 27×；完整 `_system_prompt_for` 热命中约 1.3ms |
| `save_checkpoint` | 3 次连接借还 1.18ms/次 | 单事务 1.04ms/次 | 池化连接下省一次读取往返；提交同步仍是主要耗时 |
| WS 回放 2101 条事件（TestClient） | 5.32–6.58s，2102 帧 | 0.218–0.304s，12 帧 | 约 20–24×；含进程内 TestClient 编解码开销 |

> 端到端 100× 在物理上不可达：既有审计测得真实矩阵中约 87% 时间是模型生成与网络。
> 本轮提升的是本地 Harness 开销、重连回放与读文件/枚举热路径，不宣称端到端 100×。

## 3. 正确性与回归验证

- `test_round2_efficiency.py`：`build_diff` 随机/边界与参考 `difflib` 逐字节一致
  （含 120000 截断）；`_page_lines` 对 LF/CRLF/CR/VT/FF/FS/GS/RS/NEL/LS/PS/
  非法 UTF-8 及各 offset/limit 与 `decode().splitlines()` 一致（覆盖 >1000
  行 `split` 分支）；path_policy resolved 变体、`build_scope` 与
  `dynamic_sensitive_reason` 快速路径结果一致；AGENTS.md 缓存新增/修改/删除/
  symlink/凭据目录；系统提示缓存命中及 AGENTS.md/自定义指令修改后刷新；
  `skill_names` 安装/卸载后与 `list_skills` 一致；checkpoint 返回值与落库一致；
  `~` 路径缓存目标展开。
- `test_ws_replay_batch.py`：2101 条事件按 `batch=1` 无误乱序/重复送达，
  帧数受控；不带 `batch=1` 仍逐条发送；`test_phase3_bridge.py` 覆盖前端
  `replay.batch` 按序应用与重复 seq 忽略。
- 既有权限、文件、提示冻结、前缀缓存、技能、WS 回放等目标测试均通过；
  最终全量：`python3 -m pytest tests -q -p no:cacheprovider` →
  **1887 passed in 832.32s (0:13:52)，EXIT 0**（基线 1875 passed in 930.70s，
  本轮新增 12 项测试；无 failed/error）。

## 4. 已知边界与未做项

- `_agents_md_cached` 依赖 lstat 指纹，与既有技能缓存一样假设文件系统
  时间戳/元数据能反映修改；在时间戳粒度很粗的介质上，同 tick 内同大小
  原位改写理论上可能延迟到下次指纹变化才刷新。symlink、凭据路径、
  越界工作区仍按原策略拒绝。
- WebSocket 批量回放数字来自 TestClient，不含真实浏览器网络栈；旧协议
  保留并由测试覆盖。客户端仍逐事件执行既有 `handleEvent` 顺序。
- 本轮没有改 `token-context` 相关 compaction 提示边界与子代理输出信任
  包装（任务树中已标记 retired/暂缓），避免扩大安全面。
- 真实模型 Key/网络与真机浏览器未在本轮重跑；脚本化基准与微基准数字
  在设备负载波动时可能有 ±10–30% 波动，但均给出同一轮的旧/新对照。

## 5. 复验命令

```sh
cd backend
python3 -m pytest tests -q -p no:cacheprovider
python3 -m pytest tests/test_round2_efficiency.py tests/test_ws_replay_batch.py \
  tests/test_phase3_bridge.py tests/test_ws_replay_ordering.py \
  tests/test_ws_replay_complete.py -q -p no:cacheprovider
```
