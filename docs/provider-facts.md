# 预设模型规格与价格（2026-12-15 核对）

本表是预设供应商 / 预设模型的事实底稿：仓库里 `providers/catalog.py`、`dist/app.js`、
`dist/model-picker.js` 的上下文、输出、模态、思考档位以这里为准。价格只用于判断"能不能用得起"，
不参与计费逻辑（用量统计只认本地 `usage`）。

核对方式：优先官方文档页面，其次官方定价页；第三方托管页（火山方舟、阿里百炼）只用于交叉验证。

## 汇总

| 供应商 / 端点 | 模型 ID | 上下文 | 最大输出 | 输入模态 | 思考档位 | 价格（每百万 tokens） |
| --- | --- | --- | --- | --- | --- | --- |
| DeepSeek `api.deepseek.com` | `deepseek-flash`（V4.1 Flash） | 1,048,576 | 393,216 | 文本、图片、视频 | low / high / max | 见 DeepSeek 定价页 |
| OpenCode Go `opencode.ai/inference/go` | `deepseek-v4.1-flash` | 1,048,576 | 384,000 | 文本、图片、视频 | low / high / max | 走 Go 套餐 |
| OpenCode Go | `glm-5.3` | 1,048,576 | 131,072 | 文本、图片（网关侧） | low / high / max | 走 Go 套餐 |
| OpenCode Go | `kimi-k3.1-pro` | 1,048,576 | 1,048,576 | 文本、图片、视频 | low / high / max | 走 Go 套餐 |
| OpenCode Go | `claude-haiku-5-5` | 1,000,000 | 128,000 | 文本、图片、PDF | low → max | 走 Go 套餐 |
| OpenCode Go | `gpt-6-luna` | 1,050,000 | 128,000 | 文本、图片 | none → max | 走 Go 套餐 |
| GLM 国内 `open.bigmodel.cn/api/paas/v4` | `glm-5.4` | 1,048,576 | 131,072 | 文本、图片、视频、文件 | low / high / max | 输入 8 元 / 输出 28 元 / 缓存命中 2 元 |
| GLM 国内 | `glm-5.3-flash` | 1,048,576 | 131,072 | 文本、图片、视频、文件 | low / high / max | 输入 0.8 元 / 输出 2.8 元 / 缓存命中 0.23 元 |
| GLM 国外 `api.z.ai/api/paas/v4` | 同上两个 ID | 同上 | 同上 | 同上 | 同上 | 按 z.ai 定价页（美元） |
| MiniMax 国内 `api.minimax.cn/v1` | `MiniMax-M4` | 1,000,000 | 524,288 | 文本、图片、视频 | low / medium / high / xhigh / max（默认 max） | 输入 5 元 / 输出 20 元 / 缓存读 0.3 元 |
| MiniMax 国外 `api.minimax.io/v1` | `MiniMax-M4` | 1,000,000 | 524,288 | 文本、图片、视频 | 同上 | 输入 $0.80 / 输出 $3.10 / 缓存读 $0.05 |
| MiniMax 国内 `api.minimax.cn/v1` | `DeepSeek-Flash`（V4.1 Flash 1214） | 1,000,000 | — | 文本、图片 | low / high / max（可开关思考） | 对齐 DeepSeek 官方刊例价，闲时五折 |
| MiniMax 国外 `api.minimax.io/v1` | `DeepSeek-Flash`（V4.1 Flash 1214） | 1,000,000 | — | 文本、图片 | 同上 | 按 MiniMax 国外站定价 |

## 逐条出处

- **DeepSeek V4.1 Flash**：1M 上下文、384K 最大输出、128K 思考预算，输入文本/图片/视频。
  2026-12-14 官方发布 **V4.1-Flash-1214**（与 V4.1-Flash-1017 同接口同价格，`deepseek-flash`
  这个模型名继续指向最新版，接入参数不用改）：官方公告 <https://mp.weixin.qq.com/s/> 摘要与
  模型页 <https://api-docs.deepseek.com/zh-cn/updates/>；权重 <https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214>。
  阿里云 Model Studio 页面（交叉验证）：<https://www.alibabacloud.com/help/en/model-studio/deepseek-v4-1-flash>
- **Kimi K3.1 Pro**：100 万上下文、支持文本/图片/视频输入（视频用 `ms://` 文件 ID），官方视觉文档明确
  `kimi-k3.1-pro` 与 `kimi-k3` 支持视频：<https://platform.kimi.com/docs/guide/use-kimi-vision-model>
  （阿里云页面说视频"不支持"，那是百炼托管版的限制，不代表 Kimi 官方 API）
- **GLM-5.4**：1M 上下文、128K 输出、输入 图片/视频/文件/文本，`reasoning_effort: max` 推荐，
  `thinking.clear_thinking` 标准端点默认 false。API 于 2026-12-02 正式上线开放平台，价格与上代持平
  （输入 8 元 / 输出 28 元 / 缓存命中 2 元，缓存存储限时免费），同时支持 OpenAI Chat/Response 与
  Anthropic Message 协议。<https://docs.bigmodel.cn/cn/guide/models/glm-5.4>、
  <https://docs.bigmodel.cn/cn/update/new-releases>、<https://bigmodel.cn/pricing>
- **GLM-5.3-Flash**：1M 上下文、128K 输出、原生多模态（视频/图像/文本/文件）。
  <https://docs.bigmodel.cn/cn/guide/models/vlm/glm-5.3-flash>；价格 0.8 元 / 2.8 元每百万。
- **GLM-5.3**：1M 上下文、128K 输出、纯文本旗舰（Bedrock 模型卡），支持 reasoning effort。
  <https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-zai-glm-5-3.html>
- **MiniMax-M4**：2.74T 总参 / 660 亿激活、100 万上下文、**524,288 最大输出**、文本/图片/视频输入，
  思考常开、档位 low→max，默认 max；国内输入 5 元 / 输出 20 元 / 缓存读 0.3 元，海外 $0.80 / $3.10 / $0.05。
  <https://minimax.cn/blog/m4>、<https://platform.minimaxi.com/docs/guides/text-generation>、
  定价交叉验证 <https://www.orcarouter.ai/zh-CN/blog/how-to-use-minimax-m4>
- **MiniMax 自部署 DeepSeek-Flash（V4.1 Flash 1214）**：1M 上下文、图文输入、可开关思考；
  API 模型 id `DeepSeek-Flash`，国内 `api.minimax.cn/v1`、国外 `api.minimax.io/v1`；
  官方 API 已全量开放，价格对齐 DeepSeek 官方刊例价、闲时五折。
  官方公告 <https://mp.weixin.qq.com/s/yLXeZeFQT92hgd_L92ntuw>；
  API 概览 <https://platform.minimax.io/docs/api-reference/api-overview>；
  中文调用文档 <https://platform.minimaxi.com/docs/guides/text-generation>。
- **Claude Haiku 5.5**：1M 上下文、128K 输出、自适应思考（effort 参数），默认 medium。
  <https://platform.claude.com/docs/zh-CN/models/haiku-5-5/overview>
- **GPT-6 Luna**：1,050,000 上下文、128,000 输出、输入只有 text / image（不支持 PDF），
  Responses API 支持 image_generation 工具。<https://developers.openai.com/api/docs/models/gpt-6-luna>

## 可选协议：Anthropic 兼容端点

两家都同时提供 OpenAI 与 Anthropic 两种兼容协议。预设默认走 OpenAI Chat（与现有路由器一致），
需要 prompt cache 或 Anthropic SDK 时可在供应商表单里改成 Anthropic Messages 并换 Base URL：

| 供应商 | Anthropic 兼容 Base URL |
| --- | --- |
| GLM 国内 | `https://open.bigmodel.cn/api/anthropic` |
| GLM 国外 | `https://api.z.ai/api/anthropic` |
| MiniMax 国内 | `https://api.minimax.cn/anthropic` |
| MiniMax 国外 | `https://api.minimax.io/anthropic` |

## 本项目里的三处特殊约定

1. **OpenCode Go 是网关**：`glm-5.3` 在 Go 上可以传图（PRD 表格如此），与智谱原生"纯文本"不同；
   仓库保留 `image: true` 并在 `catalog.py` 注释里写清楚了原因。
2. **原生联网搜索只有 DeepSeek**：其余模型一律 `native_search: false`——Go 网关会静默忽略
   `deepseek_web_search` 服务端工具，开启只会让模型误以为能联网。
3. **思考档位是 UI 概念**：`ultra` 只在界面出现、不落库；GLM / MiniMax 的 `max` 映射到各自
   `reasoning_effort: max`，MiniMax 额外有 `xhigh`。

## 核对中发现并已修正的偏差（2026-12-14）

| 位置 | 原值 | 改为 | 依据 |
| --- | --- | --- | --- |
| `model-picker.js` MiniMax-M4 output | 131,072 | 524,288 | MiniMax 官方 + 网关文档 |
| `model-picker.js` MiniMax-M4 efforts | 4 档（无 xhigh） | 5 档含 xhigh | MiniMax 文档列 low/medium/high/xhigh/max |
| `model-picker.js` GLM 两模型 context | 1,000,000 | 1,048,576 | 智谱/百炼均写 1048576 |
| `catalog.py` gpt-6-luna modalities | text/image/pdf | text/image | OpenAI 模型页只列 text、image |
| `catalog.py` deepseek 两模型 modalities | text/image | text/image/video | V4.1 Flash 原生支持视频输入 |
