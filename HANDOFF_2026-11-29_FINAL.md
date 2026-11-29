# Budian Harness 交接

日期：2026-11-29（UTC）。工作分支：`backend/runtime`；最终提交以 `git log -1` 为准。

## 本轮完成

- 完成可选服务令牌的浏览器接入。首页登录后使用仅当前服务进程有效的 HttpOnly、SameSite=Strict Cookie；HTTPS 下附加 Secure。REST、文件上传和预览、WebSocket 共用会话；外部客户端可用 Bearer，WS 不再接受查询参数令牌。Cookie 修改请求和浏览器 WS 校验同源；旧版浏览器 localStorage 令牌会清除。细节和迁移说明见 `backend/docs/frontend-integration.md` §1.2。
- Go 直连与 Go 路由均根据实时模型目录选择 Chat Completions、Responses 或 Messages 原生接口，保留精确模型 ID、会话 ID 及各协议思考参数；拒绝向非配置主机的目录端点发送密钥。选择器过滤尚未实现的其他 API 家族。Responses/Messages 现在支持流式工具调用及工具结果、图片输入；非浏览器协议经 mock HTTP 和实际运行时工具回环验证。
- 修复 Go 目录中 `image/png` 等 MIME 类型未被识别为图片能力，以及有 `max` 时选择器未显示 Ultra 的问题；Ultra 传输层仍映射为 `max`。Go 默认设置不再将无已验证契约的原生搜索标为可用。
- 使用带令牌的本地 Chromium、真实 FastAPI 和脚本化供应商验证：图片上传和发送、审批允许及写入、提问作答、子代理卡片/详情/发送消息/停止、文本预览和图片解码；还验证了选择器对 MIME 图片能力及 Ultra 的显示。脚本化供应商是离线 fixture，不是在线模型调用。
- 测试：`cd backend && .venv/bin/python -m pytest -q` → **278 passed，1 条 Starlette/httpx 弃用警告**（11.27 秒）；`node --check` 验证三个改动的前端脚本，`git diff --check` 通过。

## 已知边界与后续

- 用户本轮确认暂不能提供 OpenCode Go 密钥，故本轮没有真实供应商请求；三种 Go 协议目前是离线模拟验证。获得各自订阅密钥后，应复测真实目录、三协议的文本、图片及工具回环，保持 Key 只在安全运行时中使用。用户选择了继续离线验证，不应将此说成真实联调通过。
- 原 PRD P6-3 的第三个自定义参数没有已确认的契约；Go 原生搜索没有已核实的模型接口，保持既定降级。远程控制仍按既定范围显示“此功能开发中”，不提供真实远控。长期真实流量压缩和并发稳定性未验证。
- 历史交接记录此前的供应商 key 曾出现在命令或会话中；持有人应撤销并轮换，本轮无法确认完成。
- 路由模式的持久密钥存储使用 macOS Keychain；Linux 环境不要误以为已有系统密钥环集成。
- 手写 PRD 覆盖矩阵 `backend/docs/prd-coverage.md` 主体是历史快照；不能把其旧测试数和历史实测当作本轮新的证据。项目宪法原文在 `docs/budian-ai-constitution-v1.1.md`，原协议资料在 `docs/opencode-go-contract.md`。

## 启动与代码位置

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/budian-harness --mock --data-dir /tmp/budian-runtime --port 18787
```

`backend/budian_harness/app.py` 负责 HTTP/WS 和会话认证；`providers/opencode_go.py` 和各协议适配器负责路由；`runtime.py` 执行工具和代理；`dist/api-bridge.js` 接入界面。Go 使用用户自己的 Key；不要将访问令牌或供应商 Key 写入仓库、日志或交接文档。
