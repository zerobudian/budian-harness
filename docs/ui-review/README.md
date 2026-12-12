# UI 真实浏览器评审（2026-12-12T16:03:36+00:00）

浏览器：Playwright Chromium（linux-arm64）。后端：mock，`127.0.0.1:8795`。

## 截图

- `desktop-home.png` — 1280x800 · home / new chat
- `desktop-chat.png` — 1280x800 · after sending 你好 (mock reply)
- `desktop-picker.png` — 1280x800 · model picker open
- `picker-min.png` — 1280x800 · picker, slider at lowest tier
- `picker-max.png` — 1280x800 · picker, slider at highest tier
- `desktop-settings.png` — 1280x800 · settings page (基础 tab)
- `mobile-home.png` — 390x844@2x · mobile home

- `dark-home.png` / `dark-chat.png` — 1280×800 · 暗色主题（首页/对话）

## 实测计算样式（桌面 1280×800）

| 元素 | 字号 | 行高 | 高度 | 内边距 |
| --- | --- | --- | --- | --- |
| body | 14px | 22.4px | 772 | 0px |
| answer | 14px | 22.4px | 53 | 0px |
| sidebarItem | 13px | 18.2px | 30 | 6px 10px 6px 20px |
| composer | 14px | 21px | 40 | 1px 5px 7px |
| homeTitle | 25px | 31.25px | 0 | 0px |
| mobile body | 14px | 22.4px | 844 | - |

## 检查结果

- onboarding 关闭：True
- 选择器最低/最高档可拖：True
- WebSocket 连接：True
- 控制台错误为空：True

## 本轮修掉的问题

1. 最高档滑轨滑到紫红渐变（`--nebula-hue` 的弹层规则覆盖）→ 统一回品牌蓝，保留档位亮度差。
2. 选中档标签被滑块圆点压住 → 滑轨高度 44→54px，标签下移。
3. 手机 390px 底栏「完全权限 / 模型名 / 档位」挤成一行重叠 → 移动端隐藏重复的档位字样、模型名省略号、控件不再互相挤压（截图 `mobile-home.png` 已复核）。

## 仍不能验证

- 真机手势、软键盘弹出、Safari/WKWebView 与 Windows WebView2 的渲染差异。
- 未签名安装包的首启体验（需桌面端产物）。
