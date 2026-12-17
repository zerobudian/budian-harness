# 04 · 入口、桌面壳与测试矩阵

> 索引对象：启动入口链、Tauri 桌面壳、第三方集成、`backend/tests/` 全量测试、`docs/` 文档地图。
> 仓库：`/root/workspace/budian-harness`（只读通读，未改代码）。行号以通读时工作树为准。

---

## 1. 入口与启动

### 1.1 完整启动链路

```
./start.sh mock|real                     start.sh:8,22-25
  └─(首次)→ python3.12 -m venv backend/.venv + pip install -e backend   start.sh:15-20
  └─→ backend/.venv/bin/budian-harness    ← console script            pyproject.toml:21-22
        → budian_harness.main:main                                     main.py:12
        → argparse: --host/--port/--data-dir/--mock/--no-ui/--open     main.py:13-23
        → Settings()（全部从环境变量取默认）                            config.py:23-90
        → 覆盖 5 个字段                                                main.py:25-35
        → settings.ensure_dirs()                                       main.py:37
        → create_app(settings)                                         main.py:38 → app.py:325
        → uvicorn.run(app, host, port)                                 main.py:41
```

`python -m budian_harness` 走 `__main__.py:1-3`，效果等同 console script；`__init__.py:3` 仅声明 `__version__ = "0.1.0"`。`backend/budian_harness/` 下无任何 `*.toml`（已确认）。

### 1.2 `main.py` 参数 → 生效位置

| 参数 | 默认 | 落到 | 说明 |
| --- | --- | --- | --- |
| `--host` | `BUDIAN_HOST` 或 `127.0.0.1` | `settings.host` (main.py:26) | 仅当非空才覆盖 |
| `--port` | `BUDIAN_PORT` 或 `8787` | `settings.port` (main.py:28) | `if args.port:` → **端口 0 无法表达** |
| `--data-dir` | `BUDIAN_DATA_DIR` 或 `~/.budian-harness` | `settings.data_dir` (main.py:30) | 会 `expanduser()`；`ensure_dirs()` 再 `resolve()` (config.py:101-102) |
| `--mock` | 关 | `settings.provider = "mock"` (main.py:32) | **不是权威开关**，见 §1.4-① |
| `--no-ui` | 关 | `settings.serve_ui = False` (main.py:34) | 影响静态挂载 app.py:1726 |
| `--open` | 关 | `_open_browser_later()` (main.py:39-40) | 与 `serve_ui` 联动；睡 1.2s 后 `webbrowser.open` (main.py:44-65) |

`--open` 的 URL 拼装：`0.0.0.0/::/*/""` 归一为 `127.0.0.1`，IPv6 加方括号，再拼 `:port`（main.py:51-56）。

### 1.3 `create_app` 里与启动相关的关键行为

- `lifespan` 内建 `EventStore(settings.db_path)` 与 `SettingsStore(data_dir/settings.json)`，settings 缺失时写 `default_settings()`（app.py:339-349）。
- 供应商选择：`router_mode` 下按 settings 里的启用供应商收集模型预设，否则回退 `active_presets()`（app.py:370-398）。
- 鉴权：仅当 `BUDIAN_API_TOKEN` 存在才启用。HTTP 侧 `auth()` 支持 `Bearer` 或登录 cookie，并要求同源/写操作带 `Origin`（app.py:754-776）；登录页 `GET/POST /auth/login`（app.py:780-790）；`GET /` 无 cookie 时 303 到登录页（app.py:792-795）。
- WebSocket `/ws/sessions/{id}` **不吃 HTTP 中间件**，握手处独立做 Host 白名单 + token/cookie + Origin 校验，失败用 1008/4401 关闭（app.py:1546-1573）。
- 静态 UI：`serve_ui` 且 `ui_dir/index.html` 存在才 `mount("/")`（app.py:1726-1727）；否则 `GET /` 404 "UI not available"（app.py:797）。

### 1.4 启动参数缺陷（通读发现）

1. **`--mock` 会被静默升级成真实网络。** `main.py:32-33` 只设 `provider="mock"`，但 `app.py:358-369` 一旦发现「有启用且密钥存在的供应商」就改判 `router`；本仓 `backend/.runtime/secrets.json` 里已有 `deepseek`、`opencode-go` 两把 Key，而 `start.sh:23` 恰好用 `backend/.runtime` 作 data-dir → **`./start.sh mock` 在本机会走真实 API**。该升级是有意设计（app.py:356-357 注释 P1-01，且在 app.py:428 自认「`--mock` 启动会自动升级为 router」，测试 test_secret_store.py:123），但 `start.sh:3` 注释「offline mock provider (no API key needed)」与 README 的「离线体验」没提示这个前提。
2. **data-dir 双轨。** `start.sh:13` 用 `backend/.runtime`，而桌面 sidecar 不传 `--data-dir`（见 §2.4），落到 `~/.budian-harness`（config.py:24-26）→ 同一台机器两套会话/密钥库。
3. **token 只能靠环境变量传**，`main.py` 没提供 `--api-token`；桌面端想显式下发令牌只能依赖父进程环境继承。
4. `--port 0`（随机端口）被 `if args.port:` 吞掉，与「端口可配」的直觉不符（main.py:28）。

---

## 2. 桌面壳（Tauri 2）

### 2.1 组成

| 文件 | 作用 | 关键行 |
| --- | --- | --- |
| `src-tauri/Cargo.toml` | 包 `budian-harness`、lib `budian_harness_lib`；**只依赖 tauri，无插件** | 12-20 |
| `src-tauri/src/main.rs` | Windows 去控制台 + 调 `run()` | 1-6 |
| `src-tauri/src/lib.rs` | 全部逻辑：探测端口、找 sidecar、拉起进程 | 1-95 |
| `src-tauri/build.rs` | `tauri_build::build()` | 1-3 |
| `src-tauri/tauri.conf.json` | 单窗口、`frontendDist=../dist`、`url=desktop-splash.html`、`csp=null`、6 种 bundle 目标 | 7,14,22-24,26-43 |
| `src-tauri/capabilities/default.json` | 仅 `core:default`，窗口 `main` | 5-6 |
| `src-tauri/icons/gen_icons.py` | 一次性品牌图标生成（Pillow，1024 超采样） | 1-15 |
| `desktop/sidecar_entry.py` | PyInstaller 入口，仅 `from budian_harness.main import main` | 10-14 |
| `desktop/build-sidecar.sh` | venv + PyInstaller `--onefile` 产出 `budian-harness-sidecar` | 12-49 |
| `dist/desktop-splash.html` | 等待页：600ms 探 `/api/health`，就绪 `location.replace` | 52,59-76 |

### 2.2 Tauri 如何拉起 sidecar

1. `run()` 先起**后台线程**（lib.rs:80-90）：最多等 1200ms，每 150ms 探测 `127.0.0.1:8787` 是否可连；已开就直接返回（尊重「后端先起」契约）。
2. 仍未开则 `ensure_backend()`（lib.rs:59-76）：`sidecar_path()` 找不到二进制就**静默 return**（lib.rs:63-66），窗口停在 splash 并显示手动启动命令（dist/desktop-splash.html:46-49）。
3. 找二进制顺序（lib.rs:29-56）：`BUDIAN_BACKEND_BIN` → 同目录 `budian-harness-sidecar[.exe]` → 同目录任何以该名开头的文件（兼容 target-triple 后缀）。
4. 启动参数**硬编码**：`--host 127.0.0.1 --port 8787`，stdin/stdout/stderr 全部 `Stdio::null()`（lib.rs:67-74）。**不传 `--data-dir`**。
5. 端口/鉴权传递：**没有显式传递机制**。端口是双端硬编码常量（lib.rs:19 与 desktop-splash.html:52 各写一遍 8787）；令牌靠子进程继承父进程环境变量，若设置了 `BUDIAN_API_TOKEN`，主窗口跳到 `/` 会被 303 到 `/auth/login`（app.py:792-795），用户手输令牌，cookie 带 `samesite=strict`（app.py:788）。

### 2.3 鉴权与跨域配套

- CSP 关闭（tauri.conf.json:22-24），因为 webview 里直接跑后端静态 UI。
- splash 从 `tauri://` 源跨域读 `/api/health`，后端只对该只读端点放行，其余仍拦（测试 test_health_probe_cors.py:23）。

### 2.4 桌面壳缺陷（通读发现，均为「代码与文档不一致」级）

1. **安装包里根本没有 sidecar。** `tauri.conf.json:26-43` 的 `bundle` 没有 `externalBin` 字段（全仓 grep 无一处），`src-tauri/binaries/` 目录也不存在；CI 只跑 `tauri-action`（.github/workflows/desktop-build.yml:60-69），从不调 `build-sidecar.sh`。→ 正式安装包必然走 lib.rs:63-66 的静默放弃分支，用户看到 splash 的手动启动提示。
2. **冻结后 sidecar 没有 UI 可服务。** `ui_dir` 默认 `Path(__file__).resolve().parents[2]/"dist"`（config.py:89-90）；PyInstaller onefile 里 `__file__` 在临时解包目录，于是指向 `/tmp/dist`，而 `build-sidecar.sh:31-38` 既没 `--add-data` 打包 dist，也没设 `BUDIAN_UI_DIR` → sidecar 只提供 API，`GET /` 404（app.py:795-798）。
3. **孤儿进程 + 数据目录漂移。** `Command::spawn()` 的 `Child` 被 `let _ =` 丢弃（lib.rs:67-75），应用退出不 kill sidecar；且不传 `--data-dir` → 写 `~/.budian-harness`，与 `start.sh` 的 `backend/.runtime` 不是同一份数据。
4. **「端口开着」被当成「后端就绪」。** `port_is_open` 只做 TCP connect（lib.rs:22-27），任何占用 8787 的进程都会让壳跳过启动，splash 再把窗口导向该服务（desktop-splash.html:62-65）。
5. **splash 的 4s 阈值偏紧**（desktop-splash.html:70）：PyInstaller onefile 冷启动解包常超过 4 秒，属误报「后端没起来」。
6. Rust 代码**从未在本机编译**（lib.rs:10-12 自认，docs/desktop.md:10-15 也自认）；本仓库唯一门禁是 CI。
7. `src-tauri/binaries/` 未进 `.gitignore`（仅忽略 `/target/` 与 `/gen/schemas/`，src-tauri/.gitignore:2-5），构建产物有误提交风险。

---

## 3. 第三方集成

### 3.1 目录结构

```
third_party/
├── README.md                     唯一归属/许可/构建说明
└── agent-browser/                上游源码整棵 vendored（无 .git）
    ├── LICENSE                   Apache-2.0 原文
    ├── package.json              version 0.45.0（与 README 一致）
    ├── bin/  cli/  packages/  skills/  skill-data/  evals/  examples/
    ├── docs/  test/  benchmarks/  docker/  scripts/  patches/
    └── .github/ .husky/ .claude-plugin/
```

### 3.2 事实与许可

| 项 | 值 | 出处 |
| --- | --- | --- |
| 上游 | `github.com/vercel-labs/agent-browser` | third_party/README.md:8 |
| 版本 / 提交 | `0.45.0` / `8e9f220d…`（2026-12-11） | README.md:9；package.json 实测一致 |
| 许可 | Apache-2.0，`LICENSE` 原样保留 | README.md:10；LICENSE:1-3 |
| 改动状态 | 声明为**未修改上游源码** | README.md:13-14 |
| 用途 | 后端原生 `browser` 工具通过 argv 调用 CLI，不经 shell | README.md:11-12；budian_harness/tools/browser.py:13 |
| 解析顺序 | `BUDIAN_BROWSER_CLI` → vendored `bin/`、`cli/target/release` → PATH | browser.py:55-85（与 docs/mcp-and-browser.md 描述一致） |
| 平台限制 / 兜底 | Chrome for Testing 无 Linux ARM64；优先系统 Chrome/Chromium，缺失时复用 Playwright 缓存或自动安装 | README.md:30-36；browser.py |

许可证义务提醒：README.md:13-14 明确「改动必须记录改动点/原因/同步方式，并保留版权与 NOTICE 要求」，当前无 NOTICE 文件。

---

## 4. 测试矩阵

**规模实测（2026-12-14 晚）：`tests/` 下 116 个 `.py`，其中 115 个 `test_*.py` + 1 个 `conftest.py`；`pytest` 收集 **893 条**，全量 `893 passed`（272.8s，机器负载偏高）。**（若别处写「451 / 663 / 824 / 871 个后端测试」，都是旧数字。）

### 4.1 共享夹具（tests/conftest.py）

| 夹具 | 作用 | 行 |
| --- | --- | --- |
| `isolated_env` (autouse) | 每个测试前删除**所有** `BUDIAN_*` 环境变量，防止本机真 Key 打网络 | 18-22 |
| `settings` | `tmp_path` + `provider=mock` + `serve_ui=False` + 重试 3 次/0 延迟 | 25-33 |
| `client` | `create_app(settings, provider=MockProvider())` + `TestClient` | 36-39 |

`pyproject.toml:31-33`：`asyncio_mode = "auto"`、`testpaths = ["tests"]`。

### 4.2 文件 → 主题对照表

> 依赖列：`MT`=httpx.MockTransport（离线假网络）；`TC`=TestClient；`tmp`=tmp_path；`WS`=WebSocket；`端口`=真绑定本地端口；`子进程`=真 subprocess；`skip`=含 skipif。

| 文件 | 覆盖主题 | 关键 fixture/依赖 | 备注 |
| --- | --- | --- | --- |
| `test_acceptance_approvals.py` | PRD 三态审批契约：REST + runtime 副作用、allow 单次不记忆 | tmp,TC | n=5 |
| `test_acceptance_compaction.py` | PRD P2 85% 确定性压缩，阈值边界精确 | tmp | n=6 |
| `test_acceptance_history_shell.py` | 后台 Shell + `search_history` 回读事件 id/limit | tmp | n=5 |
| `test_acceptance_provider_contract.py` | 三家供应商 wire 契约与身份头 | MT,tmp | 全程离线 |
| `test_acceptance_workspaces.py` | PRD §3 工作区选目录/建目录 | tmp | n=5 |
| `test_agent_settings.py` | agent 设置默认值与校验 | tmp,TC | — |
| `test_agent_user_api.py` | 用户消息唤醒子代理、kill 终止 | tmp,TC | 时序敏感 |
| `test_agents_runtime.py` | `spawn_agent` 执行与回传父代理 | tmp,TC | — |
| `test_agents_stress.py` | 8 并发子代理上限、第 9 个被拒 | tmp | 压测，慢 |
| `test_api.py` | 会话/消息基础往返与持久化 | tmp,TC | 时序敏感 |
| `test_api_m1.py` | 供应商 CRUD + 密钥隔离（M1） | tmp,TC | — |
| `test_approval_argv.py` | 只读白名单**参数级**校验（`uniq`/`date -s`/`rg --pre` 等绕过） | tmp | 安全回归 |
| `test_approval_auditor.py` | 自动审批：裁决 JSON 解析、**选模型规则**（未经审查模型换同组 Flash → 同组 → 他组 → 当前模型）、系统提示只拦明显恶意 | tmp | n=6，sleep=3 |
| `test_attachment_content.py` | 附件引用/图片到达 provider，不可信路径拒绝 | tmp,TC | sleep=4，偏慢 |
| `test_browser_auth.py` | 浏览器会话鉴权覆盖 REST/upload/files/WS | 端口,tmp,WS,TC | 真端口 |
| `test_browser_tool.py` | `browser` 工具，缺 CLI 时报可操作错误 | tmp,env | 不依赖真 CLI |
| `test_cache_prewarm.py` | 前缀逐字节重放、不写库/不推 WS、开关生效、循环可停 | tmp,TC | 后台循环，慢 |
| `test_catalog_sync.py` | 默认预设保留 PRD 五模型；工作区禁用不可见 | tmp,TC | — |
| `test_child_summary.py` | 子代理超长输出摘要 + 事件指针 | tmp | — |
| `test_compaction_quality.py` | 压缩率与恢复准确率定量实测 | 无 | 手工构造历史 |
| `test_compaction_stress.py` | 长轨迹压缩不改写历史 | tmp | 偏慢 |
| `test_context.py` | 上下文估算与压缩触发条件 | 无 | — |
| `test_deliverables.py` | 交付物：`present_files` 限工作区/去重/50MB、`deliverables.presented` 事件、下载接口按事件重校验（`../`、data_dir、已删除文件一律 404） | 7 | 真 store + TestClient |
| `test_schedules.py` | 调度：间隔/每天/星期解析、store CRUD、tick 错过只补最近一次、忙线转排队、REST 生命周期与校验、工具/REST 编辑触发条件 | 12 | 真 store + 假 runtime |
| `test_css_contract.py` | `dist/ui.css` 关键选择器契约守卫（防 333 行误删） | 无 | 读真实 dist |
| `test_custom_instructions.py` | 设置里「自定义指令」真正生效 | tmp,TC | — |
| `test_directives.py` | 指令限额与可操作报错 | tmp | n=11 |
| `test_directives_api.py` | 指令 GET/PUT | tmp,TC | — |
| `test_durable_queue.py` | 队列 payload 重启存活 + 精确取消 | tmp,TC | — |
| `test_env_isolation.py` | conftest 必须清干净 `BUDIAN_*` | env | 元测试 |
| `test_extra_adapters.py` | Anthropic/Gemini 等适配器契约与 SSE 解析 | MT | 离线 |
| `test_files_api.py` | 文件预览（图片/文本） | tmp,TC | n=1 |
| `test_finish_reason.py` | `finish_reason=length` 被消费并持久化 | tmp | — |
| `test_frontend_race_contracts.py` | 前端四处竞态源码契约：回切运行中会话、按 queue_id 撤回、本地队列与权威 id 同步、网络错误保留 pending、重放不重复播报、失败事件回滚 seq | 无 | 读 `dist/app.js` 源码 |
| `test_gap_fixes.py` | 审计 GAP-2/3/4/6 最小修复 | tmp,TC | — |
| `test_goal_actions.py` | 目标 pause/resume 保持身份 | tmp | — |
| `test_goal_api.py` | 目标 REST 生命周期 | tmp,TC | n=12 |
| `test_goal_idle_wakeup.py` | 空闲目标动作唤醒模型 | tmp,TC | 时序敏感 |
| `test_goal_loop.py` | 目标自动续跑直至完成 | tmp,TC | 时序敏感 |
| `test_health_probe_cors.py` | 仅 `/api/health` 允许 `tauri://` 跨域 | tmp,TC | 桌面契约 |
| `test_history_cache.py` | 历史缓存随新事件失效 | tmp | — |
| `test_injection_recovery.py` | 注入持久化：子代理结果/后台 shell/问题答案 | tmp,TC | 进程死亡恢复 |
| `test_interrupted_tool_pairs.py` | 悬空 tool_call 修复（P0-A/B「会话砖化」） | tmp,TC | 核心回归 |
| `test_invalid_image_queue.py` | 无效图片拒绝 + 排队消息停止语义 | tmp,TC | — |
| `test_language_follow.py` | 系统提示语言行跟随设置 | tmp,TC | sleep=4，偏慢 |
| `test_local_token_usage.py` | 本地 token 用量需已配置 bearer，与额度分离 | TC | — |
| `test_mcp.py` | MCP 客户端 list/call 工具 | tmp | 假服务器 |
| `test_mcp_robustness.py` | MCP 大结果单行 >64KiB 等真实健壮性 | tmp | 时序敏感 |
| `test_media.py` | MIME 集合与图片解码/缩放 | tmp,TC | n=32，量大 |
| `test_mentions.py` | `@` 文件提及相对路径解析 | tmp | — |
| `test_midrun_compaction.py` | 长工具循环**中途**重压缩 | 无 | n=1 |
| `test_mock_delegation.py` | 离线 mock 也能派子代理并回传 | 无 | sleep=1 |
| `test_mock_question.py` | mock 触发 ask_user → 回答 → 注入 | 无 | 演示链路 |
| `test_model_switch.py` | 切模型时新旧身份说明 | 无 | n=2 |
| `test_opencode_go_routing.py` | 按模型协议路由到 opencode-go | MT,tmp,TC | 离线 |
| `test_parallel_tools.py` | 只读工具并发、敏感工具串行流水 | tmp | sleep=6，慢+时序敏感 |
| `test_permanent_zone.py` | PRD §4 用户/助手消息永久保留区 | 无 | — |
| `test_permissions.py` | 审批模式下的工具门控（ask_user 不被门控） | tmp | — |
| `test_prefix_cache.py` | system 头部冻结、前缀字节稳定 | tmp | 缓存契约 |
| `test_prompt_freeze.py` | skill 变更只通知直到重建 | tmp | n=1 |
| `test_prompt_guidance.py` | 系统提示引导内容（主动委派等） | tmp,TC | n=24，量大 |
| `test_provider.py` | OpenAI chat 契约与 SSE 解析 | MT | 离线 |
| `test_provider_matrix.py` | 空流诚实失败、失败 run 的 usage 落库 | TC | — |
| `test_questions.py` | ask_user 阻塞/回答/事件顺序 | tmp | n=11，时序敏感 |
| `test_queue.py` | 队列 FIFO 与元数据 | 无 | 纯逻辑 |
| `test_queue_drain_recovery.py` | drain 抢锁回滚、sent 行按 queue_id 对账 | 端口,tmp,WS,TC | sleep=7，最慢之一 |
| `test_queue_midrun.py` | 运行中追加消息在本轮工具后投递 | 无 | 时序敏感 |
| `test_queue_promote.py` | 「立即发送」CAS 抢占，失败不丢消息 | tmp,TC | 时序敏感 |
| `test_queue_sent_recovery.py` | 启动时把孤儿 sent 行收成 failed + 事件 | tmp,TC | — |
| `test_read_cache.py` | 重复 read 复用结果并给提示 | tmp | — |
| `test_redteam_r2b.py` | 红队 R2B：附件截断/指令净化/422/WS after 夹取 | tmp,WS,TC | 安全回归 |
| `test_remote_api.py` | 局域网共享状态与仅回环监听拒绝开启 | 无 | n=2 |
| `test_lan_share.py` | 配对页/门禁/动态配对码/设备上限/信任/断开/限速/WS 踢出/共享工作区 | tmp,TC,WS | 6 项 |
| `test_retention.py` | 上传附件回收，排队中的保留 | tmp | — |
| `test_router.py` | ProviderRouter 分派与 DeepSeek 字段 | tmp | n=15 |
| `test_runtime_extra.py` | read_image 多模态工具消息等运行时补充 | tmp,TC | sleep=5，慢 |
| `test_search.py` | 搜索客户端契约（native/REST 回退） | MT,tmp,TC | 离线 |
| `test_secret_store.py` | Linux/Android 0600 文件密钥回退；**保存 Key 后 mock 自动升级 router** | tmp,TC | 见 §1.4-① |
| `test_security_origin.py` | 跨域隔离，凭据不出数据目录 | tmp,TC | 安全回归 |
| `test_security_rebinding.py` | DNS 重绑定 Host 白名单 + WS Origin + 安全头 | 端口,tmp,WS,TC,env | 安全回归 |
| `test_session_stats.py` | 会话统计聚合（空会话/耗时口径） | 无 | — |
| `test_session_stats_api.py` | 统计接口 404 等边界 | 无 | — |
| `test_session_workspace_api.py` | 会话工作区绝对路径参数 | tmp | — |
| `test_settings_store.py` | 设置存储与 PRD 预设（含 skip 分支） | tmp,skip | n=14 |
| `test_shell_background.py` | 前台 shell 转后台、detach 后仍可读输出 | tmp,TC | sleep=8，最慢之一 |
| `test_shell_reader_honesty.py` | 逃逸子进程导致读取超时必须诚实标 truncated | tmp | 时序敏感 |
| `test_shell_streaming.py` | 大输出必须有界并报 dropped_bytes | tmp | — |
| `test_skills.py` | Skill 安装/列表/卸载/多部分上传 | tmp | n=27，量大 |
| `test_skills_compat.py` | 真实第三方 SKILL.md 兼容（用 vendored agent-browser skill） | tmp,skip | 依赖 third_party |
| `test_slash_commands.py` | `/model` 等斜杠命令切换与播报 | tmp | — |
| `test_slash_commands_extra.py` | 斜杠命令错误分支（列出可用模型） | tmp | — |
| `test_sqlite_sync.py` | SQLite 默认同步级别为 FULL | tmp,env | — |
| `test_startup_recovery.py` | 启动回收孤儿 running run，防会话锁死 | tmp,TC | — |
| `test_state_tools.py` | `latest_goal` 必须越过最早 2000 条事件 | tmp | 审计 H-1 |
| `test_static_compression.py` | 文本资源 gzip 且 Content-Length 精确 | tmp,TC | — |
| `test_store.py` | 事件有序、可回放 | tmp | 纯存储 |
| `test_streaming_gzip.py` | 流式响应不被 gzip 缓冲 | tmp,WS | 时序敏感 |
| `test_system_prompt.py` | system 冻结，roster 走 `<context-reminder>` | tmp | — |
| `test_token_stats.py` | 增量 token 统计等于全量估算 | tmp | n=1 |
| `test_tool_ir.py` | ToolIR 元数据与各供应商渲染 | tmp,子进程,env | — |
| `test_tool_loop.py` | 工具循环写文件并回放历史 | tmp,TC | — |
| `test_tool_output_externalize.py` | 大结果落 0600 盘 + 回执，阈值 0 可关 | tmp,env | — |
| `test_tool_output_retention.py` | 外置输出按保留期回收 | tmp | — |
| `test_tool_schema.py` | 工具 schema 适配（Gemini 过滤/独占边界） | 无 | — |
| `test_tools.py` | 写/编辑/读与 diff 统计 | tmp,子进程 | 真文件系统 |
| `test_untrusted_content.py` | 五类外源工具的内容包装**行为**（不数源码） | MT,tmp | n=16 |
| `test_wake_fallback.py` | 唤醒路径 TOCTOU：抢锁失败退回注入 | tmp | 时序敏感 |
| `test_web_fetch.py` | 协议守卫、重定向、大小上限、真端口回环抓取 | MT,端口,env | n=38，最慢 |
| `test_ws_budget.py` | WS 订阅 8MB 字节预算，超限丢最旧并 1013 | 无 | — |
| `test_ws_replay_complete.py` | 重连回放必须超过 2000 条 | 端口,tmp,WS,TC | 回归 |

### 4.3 测试盲区（通读结论）

1. **入口层零覆盖**：全仓测试**没有任何一处** import `budian_harness.main`、也没有 argparse 用例（已 grep 确认）→ `--host/--port/--data-dir/--mock/--no-open` 的覆盖语义、`_open_browser_later` 的 IPv6 归一全部未测。
2. **桌面壳零覆盖**：`desktop/`、`src-tauri/` 无自动化测试；Rust 从未本机编译，CI 只做构建不做烟测。§2.4-①②两条「打包后打不开 UI」的问题没有任何测试或 CI 能发现。
3. **打包产物未验证**：没有用例断言「sidecar 里 `ui_dir` 能找到 index.html」，也没有断言 `tauri.conf` 声明了 `externalBin`。
4. 离线/真实边界靠 conftest 的 `isolated_env` 兜底（test_env_isolation.py:8），但**它只清环境变量**，不清 `~/.budian-harness`；若某测试误用默认 data-dir 仍可能读到本机真实密钥库。

---

## 5. 文档地图

### 5.1 `docs/` 根目录（24 个）

| 路径 | 主题 | 是否仍准确 |
| --- | --- | --- |
| `docs/desktop.md` | Tauri 薄壳、splash→后端→主界面、CI 构建、sidecar 打包 | **过时/自相矛盾**：28-29 行说「尚未提供该打包脚本」，105-110 行就在讲 `desktop/build-sidecar.sh`；97 行「仓库当前未提交任何桌面端文件」显然过时；39 行把「把后端打包成 sidecar」列为后续项，而 lib.rs:59-76 已实现 |
| `docs/performance-tuning.md` | 用户可用的性能开关（SQLite 同步、缓存预热等） | **首句不准确**：3 行称「开关都默认关闭」，但 `BUDIAN_CACHE_PREWARM` 默认 `True`（config.py:78）、间隔 300s（config.py:79-81） |
| `docs/mcp-and-browser.md` | `browser` 工具转发 vendored agent-browser；解析顺序与不裁剪原则 | 准确（与 browser.py:55-85 一致） |
| `docs/e2e-real.md` | 真实模型+真后端+真 MCP 的 14 项功能矩阵 | 历史快照（2026-12-12/13），结论不随时间失效但数字无法复验 |
| `docs/repo-audit-100x.md` | 全仓速度/效率/质量/体验机会审计（1202 行，最长） | 历史审计；其中「451 个后端测试」已被 663 取代 |
| `docs/master-plan.md` | 性能与能力总任务（主文档） | 规划性，仍可作索引 |
| `docs/summary-2026-12-13.md` | 阶段总览入口：做了什么/数字/复验/剩余 | 时间戳快照 |
| `docs/status-2026-12-12.md` | 交付状态（标「已验证」者附复现命令） | 时间戳快照 |
| `docs/delivery-checklist.md` | 7 条交付要求落地清单 | 时间戳快照 |
| `docs/backlog.md` | 长期待办（已完成/待确认/未动三态） | 最新（2026-12-14），可作当前入口 |
| `docs/harness-todo.md` | 早期待办（手写 PRD + 邮件事项） | 多为已完成，历史 |
| `docs/highlights.md` | 可对外引用的本机实测数字 | 需按条目抽查 |
| `docs/optimization-report.md` | 优化前后对比总账（截至 2026-12-13） | 历史 |
| `docs/token-budget.md` | 工具 schema 精简与能力 A/B | 历史实测 |
| `docs/tool-ir.md` | ToolIR：一次定义、各适配器渲染 | 与 tool_ir.py 一致 |
| `docs/prompt-design.md` | 系统提示设计（对应 prompt_guidance.py + build_system_prompt） | 与实现同步 |
| `docs/budian-ai-constitution-v1.1.md` | 项目精神/宪法总纲（权威版在外部路径） | 原则性，不涉实现 |
| `docs/handwritten-prd-notes.md` | 手写 PRD 16 页逐页核对笔记 | 需求基线，仍有效 |
| `docs/minimax-context-notes.md` | MiniMax Code 上下文机制研究（428 行） | 参考资料 |
| `docs/opencode-go-contract.md` | 供应商与前端契约（保留原始契约） | 契约类，稳定 |
| `docs/mcp-real-server.md` | 用官方 filesystem MCP 服务器验证 stdio 客户端 | 实验记录 |
| `docs/system-prompt-standard.txt` | 系统提示文本基线（纯文本） | 与 prompt_guidance 需人工比对，**待确认** |
| `docs/bench-baseline.json` | 性能基准数据 | 数据文件，随 `scripts/bench.py` 更新 |
| `docs/capability-baseline.json` | 能力基线数据 | 数据文件 |
| `docs/ui-review/README.md` + 26 张 PNG + `report.json` | UI 审查图文报告（before/after、桌面/移动/暗色） | 截图类，属历史留档 |

### 5.2 与本索引相邻的其它索引

`docs/code-index/` 通读时为空目录，本文为其中之一（04）；01–03 未见于工作树，**待确认**是否由并行任务生成。

---

## 6. 一眼可查的结论清单

| 结论 | 证据 |
| --- | --- |
| 清单文件数 107 = 106 测试 + 1 conftest；663 个 test 函数 | §4 开头 |
| `./start.sh mock` 在有 Key 的机器上不是离线 | start.sh:23 + app.py:358-369 + .runtime/secrets.json |
| 打包桌面端没有 sidecar、有 sidecar 也没有 UI | tauri.conf.json:26-43；config.py:89-90；build-sidecar.sh:31-38 |
| 桌面端数据目录与 CLI 不一致，且退出不回收进程 | lib.rs:67-75 |
| 文档过时集中在 desktop.md / performance-tuning.md | §5.1 |
