# Budian Harness 接续交接

日期：2026-11-29（UTC）
工作分支：`backend/runtime`；本轮基线 `87ebc5e`，`main` 为 `1f1f1a6`。已 fetch 所有远程分支。实际最终提交以 `git log -1` 为准。

## 本轮结果

- 重新创建 Python 3.12 虚拟环境并安装 `backend/pyproject.toml` 的开发依赖。完整测试 `cd backend && .venv/bin/python -m pytest -q`：**267 passed，1 warning，10.91s**。警告是 Starlette 的 TestClient/httpx 弃用提示。
- 首次运行 265 passed、2 failed：两个子代理用户 API 测试的模拟供应商等待 1.5 秒，而 `_wait` 仅按 200 次请求计数，快速机器上提前超时。改为最多 5 秒、10ms 间隔的时间上限后全套通过；未修改运行时行为。
- mock 服务在 `127.0.0.1:18787` 启动成功，`/api/health` 返回 provider=mock；无头 Chromium 打开首页、标题正确且无 pageerror。此项仅为页面加载冒烟，不是下列完整交互的验收。
- 旧根交接从当前树移除，历史可通过 Git 找回；宪法 v1.1 原文独立保存在 `docs/budian-ai-constitution-v1.1.md`。原 `docs/backend-handoff.md` 已改名 `docs/opencode-go-contract.md`，保留其协议和交互资料；其中历史要求需结合当前代码判断。逐页矩阵 `backend/docs/prd-coverage.md` 的历史数字及验收记录未在本轮全部复核。

## 尚未完成 / 优先事项

1. **令牌鉴权未闭环**：设置 `BUDIAN_API_TOKEN` 时，`dist/model-picker.js`、`dist/settings-page.js` 和图片预览等路径没有统一携带令牌；部分前端使用 localStorage，WebSocket URL 查询参数可能进入日志。应先设计并实现安全的一致鉴权方案，再做 REST、WebSocket、上传和图片的端到端验证；不要对不可信网络暴露当前服务。默认未配置令牌时应仅在可信本机使用。
2. **浏览器完整验收未完成**：需要验证图片附件上传与发送、审批/提问、子代理卡片/详情/消息/停止、文本和图片预览。当前 cloud desktop 启动报 `the gaas-browser node_repl sandbox cannot be disabled`；无头首页冒烟不能证明这些流程。
3. **真实服务与长期运行未重新验证**：本环境没有配置 OpenCode Go 或 DeepSeek API key。历史交接曾记录真实模型与工具调用成功，不代表本轮重测；图片原图对照、长期真实流量压缩与并发稳定性仍待验证。旧交接记录此前会话中曾出现供应商 key，应由持有人撤销并轮换；本轮无法确认完成。
4. **产品降级仍存在**：PRD P6-3 的第三个自定义参数无已确认契约；OpenCode Go 无已核实的原生搜索接口（DeepSeek key 可供相关工具使用）。远程控制按已确认范围仅为“此功能开发中”占位。不要把这些描述成已完整实现。
5. 审核 `backend/docs/prd-coverage.md` 的历史测试数、前端验收状态及其他陈旧陈述，依据新的实测证据更新。`docs/opencode-go-contract.md` 和 `docs/harness-todo.md` 包含原型时期的背景，不应覆盖当前代码与最新用户决定。

## 启动与定位

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/budian-harness --mock --data-dir /tmp/budian-runtime --port 18787
```

运行时入口 `backend/budian_harness/runtime.py`，HTTP/WS `backend/budian_harness/app.py`，存储 `backend/budian_harness/store.py`，前端桥接 `dist/api-bridge.js`；详细协议见 `backend/docs/frontend-integration.md`。真实服务仅使用各用户自己的密钥，不要将密钥写入文件、命令记录或交接文档。
