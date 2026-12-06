# budian harness

**[English](README.en.md) · [简体中文](README.md)**

A local-first AI coding-agent runtime: a FastAPI backend plus a zero-dependency static web UI that unifies the official DeepSeek API, the OpenCode Go gateway, and custom providers into one auditable, approval-gated, replayable workbench.

> The name means "unbroken" (不断): sessions, queues, injections, and goal state are written to SQLite before they take effect, so a crash and restart does not lose work in flight.

## What it does

- **Multi-provider routing**: `mock` / `deepseek` / `opencode-go` / `router` run modes; a settings UI manages providers and models (≤5 models per provider, per-model protocol, context window, image support, thinking tiers).
- **Agent toolset**: file read/write with diffs, foreground and background shell, image understanding, web search/fetch, plan and goal state machines, user questions, history search — sensitive operations require approval first.
- **Sub-agent teams**: up to 8 concurrent sub-agents with `read-only` / `full` permissions that report back to the main agent on completion.
- **Deterministic context compaction**: triggered at 80%; user and model messages are kept verbatim, older tool results are truncated with a `[trace:]` marker for later retrieval; CJK-weighted estimation avoids undercounting Chinese context.
- **Security model**: binds to `127.0.0.1` by default; Host allowlist against DNS rebinding, cross-origin requests rejected with 403; CSP / nosniff / X-Frame-Options on every response; WS Origin checks; optional Bearer-token login.
- **Bilingual UI**: Chinese/English switch in one click, static and runtime strings both go through the dictionary.

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness/backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Offline demo (no key required)
.venv/bin/budian-harness --mock --data-dir .runtime
```

Open `http://127.0.0.1:8787`. To use real models:

```sh
# Official DeepSeek
BUDIAN_PROVIDER=deepseek BUDIAN_DEEPSEEK_API_KEY='sk-...' \
.venv/bin/budian-harness --data-dir .runtime

# OpenCode Go (your own key)
BUDIAN_PROVIDER=opencode-go BUDIAN_OPENCODE_API_KEY='oc_sk_...' \
.venv/bin/budian-harness --data-dir .runtime

# router: manage providers and models in the settings UI
BUDIAN_PROVIDER=router .venv/bin/budian-harness --data-dir .runtime
```

Keys enter only via environment variables or the settings UI (macOS Keychain, 0600 files elsewhere); they never land in the repo or the logs.

## Testing

```sh
cd backend
sh scripts/test.sh             # full pytest + six browser E2E suites
SKIP_E2E=1 sh scripts/test.sh  # non-browser part only
```

Non-browser full regression: **527 passed** (measured 2026-12-06; re-run for your checkout), covering event replay, SSE contracts, approval states, queue CAS, compaction quality, security boundaries (rebinding / cross-origin / injection sanitization), red-team R2B regressions, sub-agent concurrency, and the browser-free frontend contract scripts.

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Full backend reference: env vars, tool table, API/event catalog, known limits |
| [`docs/opencode-go-contract.md`](docs/opencode-go-contract.md) | OpenCode Go API contract and preset-model conventions |
| [`backend/docs/frontend-integration.md`](backend/docs/frontend-integration.md) | Frontend integration contract (REST/WS/events) |
| [`backend/docs/prd-coverage.md`](backend/docs/prd-coverage.md) | Page-by-page PRD coverage and gaps |
| [`docs/harness-todo.md`](docs/harness-todo.md) | Implementation notes and todos |
| [`docs/prompt-design.md`](docs/prompt-design.md) | System-prompt design |

## Status and known limits (honest)

- The desktop client (Tauri 2.x candidate) is **planned but not started**; the current deliverable is the responsive web UI.
- Remote device control is a `501` placeholder ("under development"); it never returns fabricated data.
- Compaction token counts are CJK-weighted deterministic estimates, not tokenizer-exact; original events are never deleted and can always be re-read.
- Streaming chain-of-thought is neither pushed nor persisted — only reasoning-token counts are kept; whether to surface it is an open product decision.
- The `@` mention parser is implemented and tested but not yet wired into runtime prompt building.
- The six browser E2E suites auto-SKIP where Chromium is unavailable; visual acceptance is currently done manually on real hardware.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.
