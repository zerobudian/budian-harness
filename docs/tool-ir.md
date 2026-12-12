# 工具定义 IR（ToolIR）

工具只在 `backend/budian_harness/tool_ir.py` 定义一次，供应商适配器各自渲染。
新增供应商 = 新增一个渲染函数，不再重写工具定义。

## IR

```python
ToolIR(name, description, parameters, read_only, sensitive, strict)
```

- `parameters` 是 JSON Schema，**根必须是 `type: "object"`**：`normalize_schema()`
  统一补齐，空 schema、裸 `properties`、非 object 根都会被规范成对象根。
  这是 OpenCode 在 `tool-schema.ts` 里的做法（object root），几乎所有供应商都
  拒绝非对象根的工具 schema。
- `strict=True` 时 OpenAI / Responses / Anthropic 渲染都会带 `strict: true`，
  并在参数上补 `additionalProperties: false`（官方文档的严格模式要求）。

## 渲染器

| 渲染器 | 输出 | 依据 |
| --- | --- | --- |
| `render_openai` | `{"type":"function","function":{name,description,parameters}}` | OpenAI Chat Completions、DeepSeek Tool Calls |
| `render_responses` | `{"type":"function",name,description,parameters}` | OpenAI Responses API、DeepSeek `/responses` |
| `render_anthropic` | `{name,description,input_schema}` | Anthropic Messages API |
| `render_xml` | `<tools><tool name=…><parameters><![CDATA[…]]>` | 需要把工具 IR 交给推理端自行解释为原生 XML 的端点 |

引用：
- https://api-docs.deepseek.com/zh-cn/guides/tool_calls/
- https://developers.openai.com/zh-Hans/api/docs/guides/function-calling
- https://platform.claude.com/docs/en/agents-and-tools/tool-use/strict-tool-use

## 兼容性检查

`tests/test_tool_ir.py` 断言：

1. `render_openai` 与旧的 `openai_tool_spec` 字节一致（不改变现有供应商行为）；
2. 三个渲染器的字段形状符合官方文档；
3. XML 渲染做转义、参数可被 JSON 反解；
4. 所有注册工具（含 browser/MCP/指令工具）的 schema 都有对象根；
5. strict 模式正确附加 `strict` 与 `additionalProperties: false`；
6. Runtime 请求携带 `tool_ir`，同时保留 `tools` 兼容字段。

## 按模型族的投影（`tool_schema.py`）

移植自 OpenCode 的 `tool-schema.ts` / `gemini-json-schema.ts`：

- **Gemini**：`required` 只保留已声明字段；draft-04 布尔 `exclusiveMinimum/Maximum`
  转数值并去掉成对的 `minimum/maximum`；数组型 `items` 转 `prefixItems`
  （`additionalItems` 转 `items`）；不安全的递归 `$ref` 环截断为 `{}`。
- **Moonshot / Kimi**：无 `type` 的 `enum` 推导类型（两个类型含 null 时写
  `["string","null"]`）；`$ref` 丢弃兄弟字段；元组 `items`/`prefixItems` 折叠成
  `anyOf`。
- 模型名匹配（`gemini` / `kimi|moonshot`）或显式 `sanitizer` 选择；`render_*`
  接收模型名后自动投影。

## 尚未做

- 运行中的工具集变更（OpenCode 的 tool-updates 折叠）；当前每请求整表发送。
- Gemini 之外的供应商族（如部分网关）尚未做专门规则，按 `none` 处理。
