# Backend handoff · budian harness

This repository is a UI prototype. Session persistence, model requests, tools, context accounting, file changes, and agent execution still need runtime implementation. Fixtures and simulated events in `dist/app.js` are examples only.

## PRD source and OpenCode Go presets

The curated five are in `IMG_9800.jpeg` in the uploaded [hand-drawn PRD archive](https://drive.google.com/file/d/1RVL7yY85r-ofZ7tL-NeGPFGXGWpo2jsN/view?usp=drivesdk). The IDs and fields below were checked against OpenCode's Go API catalog and Go documentation on 2026-11-27. **Use the exact ID in the `model` request field and show that same ID in the selector.** Do not substitute a provider/brand label or send `opencode-go/` as an HTTP model ID.

| Actual `model` value | API family / native endpoint | Exact catalog reasoning effort values | Context / output limit | Input modalities |
| --- | --- | --- | --- | --- |
| `deepseek-v4.1-flash` | Chat Completions · `https://opencode.ai/inference/go/openai/v1/chat/completions` | `low`, `high`, `max` | 1,000,000 / 384,000 | text, image |
| `glm-5.3` | Chat Completions · `https://opencode.ai/inference/go/openai/v1/chat/completions` | `low`, `high`, `max` | 1,000,000 / 131,072 | text |
| `kimi-k3.1-pro` | Chat Completions · `https://opencode.ai/inference/go/openai/v1/chat/completions` | `low`, `high`, `max` | 1,048,576 / 1,048,576 | text, image, video |
| `claude-haiku-5-5` | Anthropic Messages · `https://opencode.ai/inference/go/anthropic/v1/messages` | `low`, `medium`, `high`, `xhigh`, `max` | 1,000,000 / 128,000 | text, image, PDF |
| `gpt-6-luna` | Responses · `https://opencode.ai/inference/go/openai/v1/responses` | `none`, `low`, `medium`, `high`, `xhigh`, `max` | 1,050,000 / 128,000 | text, image, PDF |

These are the PRD's five curated defaults, not the whole Go catalog. At runtime fetch `GET https://opencode.ai/inference/go/v1/models`; each model record includes `id`, `name`, `limit.context`, `limit.output`, `modalities`, `capabilities.reasoning.effort`, and `api`. Use `id` as the request model; use `api`'s protocol key and `base_url` to choose the endpoint. Keep the effort values exactly as returned and offer only the selected model's levels. Do not flatten them into one app-wide enum or assume the same request field carries effort for all three API families. The list is dynamic and may omit models unavailable to the key/workspace.

For example, the live Go catalog record for Kimi has `id: "kimi-k3.1-pro"`, `name: "Kimi K3.1 Pro"`, `capabilities.reasoning.effort: ["low", "high", "max"]`, `limit.context: 1048576`, `limit.output: 1048576`, and `api.chat-completions.base_url: "https://opencode.ai/inference/go/openai/v1"`. The UI and request use the `id`; `name` is descriptive metadata. The selected effort must come from this record's exact `effort` array.

Translate effort slugs only for the human-readable label (for example, `xhigh` → “极高” and `max` → “最高”); persist and send the original catalog slug. These are separate levels and must not collapse into one setting.

> 2026-12-05 update (supersedes the Chinese labels above): model-picker effort labels are **English, first letter capitalized, and only for levels configured on that model** — `None / Minimal / Low / Medium / High / Xhigh / Max / Ultra`. Chinese labels (低/中/高/极高/最高) are retired. `Ultra` is a UI-only level appended after the model's configured levels; it is persisted locally as `ultra` but **sent as the native top value `max`**.

### Go API request contract

OpenCode Go is a direct API client here; the backend being handed off is OpenCode's Go API, not an intermediary brand selector.

| HTTP field | Value / rule |
| --- | --- |
| `Authorization` | `Bearer <OpenCode Go API key>` |
| `Content-Type` | `application/json` |
| `User-Agent` | `budian-harness/1.0` (or the shipped application version); identify the client truthfully rather than using a generic SDK/HTTP-library name. |
| `x-opencode-session` | A stable session ID for the conversation on every chat request, including auxiliary requests and every API adapter path. Missing this header causes Go to reject the request. |
| JSON `model` | The exact catalog ID from the table above, for example `kimi-k3.1-pro`; no provider prefix. |
| URL | The model's native `api` base URL plus that API family's route. Prefer the native endpoint in the table. |

Request bodies follow the selected API family. The minimum shapes in OpenCode's API docs are:

```json
{"model":"deepseek-v4.1-flash","messages":[{"role":"user","content":"..."}]}
```

```json
{"model":"gpt-6-luna","input":"..."}
```

```json
{"model":"claude-haiku-5-5","max_tokens":1024,"messages":[{"role":"user","content":"..."}]}
```

These are Chat Completions, Responses, and Anthropic Messages shapes, respectively. Add streaming and tool fields according to the chosen API family. Map a selected reasoning effort using that model's native API/adapter settings; do not send one guessed `reasoning_effort` field to every protocol. `none` is a supported GPT-6 Luna catalog value and must remain distinct from `low`.

Concrete Go request example for the PRD's Kimi preset (the effort shown in the UI is catalog metadata; add its transport field only through the matching, documented adapter):

```http
POST /inference/go/openai/v1/chat/completions HTTP/1.1
Host: opencode.ai
Authorization: Bearer <OpenCode Go API key>
Content-Type: application/json
User-Agent: budian-harness/1.0
x-opencode-session: <stable-conversation-id>

{"model":"kimi-k3.1-pro","messages":[{"role":"user","content":"..."}],"stream":true}
```

For comparison, OpenCode's own config notation is `opencode-go/<model-id>`; that provider prefix belongs only in OpenCode config, not in a direct HTTP request body. The current frontend picker renders the actual IDs (including `kimi-k3.1-pro`).

Primary references: [OpenCode Go API docs](https://opencode.ai/docs/console/go/), [Go model list API](https://opencode.ai/docs/console/api/models/), [Inference API request shapes](https://opencode.ai/docs/console/api/inference/), and [Harness session headers](https://opencode.ai/docs/console/harnesses/).

### Subscription use and account boundary (OpenCode Support, 2026-11-27)

- No application or separate approval filing is required. A Go API key from the user's Go workspace handles authentication.
- A person may use their own Go subscription to develop and test their own harness using typical coding-agent traffic.
- Do not operate Go as a service for other people or route other users' requests through the maintainer's subscription/key. If other people use budian harness, each person must connect their own Go subscription and API key.
- Go is one subscription per person. For team testing, Go Teams gives each member their own limits; usage and limits are not pooled under one maintainer account.
- Send a descriptive client User-Agent such as `budian-harness/1.0`. Send the same stable `x-opencode-session` value for the conversation on every chat request, including auxiliary requests; Go rejects requests missing the header.

### OpenCode Go request details

- Usage endpoint: `GET https://opencode.ai/inference/go/v1/usage`. Parse `usage.rolling`, `weekly`, and `monthly`, including `status`, `percent`, and `resetsAt`. Never log the key.

DeepSeek's direct preset is separate from OpenCode Go. Its official thinking levels are `low`, `high`, and `max`; use the vendor's current API documentation for request fields and tool-call round trips: <https://api-docs.deepseek.com/guides/thinking_mode/>.

## Frontend interaction contract

- The compact `.top-task` capsule is the primary entry to the right workbench. It reflects the active area and opens the persistent right pane. The pane has browser-like tabs: `task` (To Do), `goal`, `agents`, and `files`; `agent` is an agent detail view under the Agents tab.
- Clicking a file name or inline diff opens that file in the existing Files pane. Clicking the already-selected diff again closes the pane. Multiple changed-file previews are shown together in that pane. Do not route this action to a second file-diff page or recreate a detached task-detail popup.
- The conversation timeline is a quick index. Each marker previews the corresponding user/assistant turn and jumps to that turn.
- Goal changes use the existing goal panel and the `goalForm` editor. Editing proposes a revised goal; the Send action puts that revision into the conversation. Do not add static Save/Edit/Cancel/Delete chrome in the overview.
- Progress stays attached to the assistant turn. Tool events are preceded by elapsed “thinking” status; while a run is active, the Budian mark, “工作中”, and elapsed time remain visible. Durations display hours, minutes, and seconds.
- A trace summary reports the distinct modified-file count and aggregate changed lines. Each read/modify/tool event is individually expandable. Modified files show additions/deletions; selecting the file or diff opens the Files pane.
- The expanded thinking row currently uses the literal placeholder `思考过程` only. It is a visual placeholder, not chain-of-thought data. Do not expose or persist hidden reasoning; use approved user-visible status/progress summaries instead.

The current mock fixtures include `files`, `sessions`, `tasks`, example agent records, tool traces, file diffs, streaming text, durations, and context values. Replace those with ordered runtime events and real session data. Keep file totals derived from actual unique changed files and their line deltas.

## Runtime work still needed

- Preserve original message order and durable IDs for user/model messages, tool calls, file paths and line deltas, commands, run statuses, and durations. Implement `search_history` and `read_history` by trace/message ID.
- Implement deterministic trace compaction at the configured 85% threshold while retaining protected context and original history. Truncated commands/results need a reference to their full record. Measure compaction efficiency, recovery accuracy, and long-run stability rather than assuming success.
- Agents settings are currently browser-local preferences. Implement the Ultra Agents Team toggle, bounded maximum concurrency, inherited runtime/CLI authentication, shared workspace and inter-agent communication. Each child agent's permission is selected by the parent agent at launch; do not add a child-agent Skills setting.
- Keep provider credentials in secure runtime storage. The OpenCode Go provider selector must use per-model catalog metadata for protocol and capabilities.

## Follow-up placeholders

- The About page links to the selected repository: https://github.com/zerobudian/budian-harness.
- The user agreement is an in-product draft and must be reviewed against applicable local law before release.
