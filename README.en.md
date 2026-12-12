# budian harness

[English](README.en.md) | [简体中文](README.md)

<div align="center">
  <img src="dist/assets/xiaolan.svg" width="110" alt="budian mascot" />
</div>
<p align="center">
  <strong>A local-first AI coding-agent runtime</strong><br/>
  A FastAPI backend plus a zero-dependency static web UI that unifies the official DeepSeek API,<br/>
  the OpenCode Go gateway, and custom providers into one approval-gated, replayable workbench.
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/tests-739%20passed%20(2026--12--13)-2ea44f" alt="tests 739 passed on 2026-12-13"/>
</p>

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness/backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Offline demo, no key required
.venv/bin/budian-harness --mock --data-dir .runtime
```

Open **`http://127.0.0.1:8787`** and you are running.

<details>
<summary>Using real models (three modes)</summary>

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
</details>

## What it does

- **Multi-provider routing** — `mock` / `deepseek` / `opencode-go` / `router` modes; a settings UI manages providers and models (≤5 per provider, per-model protocol / context / image / thinking tiers).
- **Agent toolset** — file read/write with diffs, foreground and background shell, image understanding, web search/fetch, a built-in browser ([`agent-browser`](third_party/agent-browser) vendored, Apache-2.0), an MCP client (`mcp_list` / `mcp_call`), plan and goal state machines, user questions, history search.
- **Approval and audit** — sensitive calls need approval (`allow` / `allow_always` / `deny`); provably read-only commands are short-circuited by rules, grey areas go to a tool-less AI auditor, and failures fall back to the user.
- **Sub-agent teams** — up to 8 concurrent agents with `read-only` / `full` permissions; the parent sees a roster every round and, on completion, gets a summary plus an event id instead of a system-prompt rewrite.
- **Deterministic compaction** — triggered at 85%; user and model messages are kept verbatim, older tool results carry a `[trace:]` marker; the summary becomes the new context. CJK-weighted estimation does not undercount Chinese.
- **Layered prompt** — the system prompt is frozen; skill/MCP/instruction changes are announced as a tail delta only, and the prompt is rebuilt (then merged) on compaction or a mid-run model switch.
- **Economy mode** — per model, caps the context window at 384K; turning it off restores the original value, and models already below 384K stay unchanged.
- **Large outputs and untrusted content** — tool output over 32,768 chars is externalized to a file (the model sees head and tail); browser/search/MCP output is wrapped in an `[UNTRUSTED EXTERNAL CONTENT]` envelope.
- **Detachable background jobs** — a running foreground command can be moved to the background by an explicit user click, with a receipt carrying the job id.
- **Security model** — binds to `127.0.0.1` by default; Host allowlist against DNS rebinding, cross-origin rejected with 403, CSP / nosniff / X-Frame-Options on every response, WS Origin checks, optional Bearer login.
- **Bilingual UI** — Chinese/English in one click; static and runtime strings both go through the dictionary.

## Testing

```sh
cd backend && sh scripts/test.sh              # full pytest + six browser E2E suites
SKIP_E2E=1 sh scripts/test.sh                 # non-browser part only
```

Non-browser full regression: **739 passed in 3:06** (measured 2026-12-13), covering event replay, SSE contracts, approval states and rule short-circuits, queue CAS, compaction quality, prompt freezing, tool-output externalization, mixed-round parallelism, gzip and streaming passthrough, security boundaries, red-team R2B regressions, sub-agent concurrency, and the browser-free frontend contracts.

## Performance (measured on this aarch64 phone proot)

| Metric | Before | Now |
| --- | --- | --- |
| Session create | 115 ms | 4.3 ms |
| Event append | 47 ms | 1.4 ms |
| 1000-event context rebuild | 124 ms | 7.3 ms |
| Skill directory per step | 109 ms | ~10 ms |
| First-screen transfer | 642 KB | 170 KB |

**87% of end-to-end time is model generation plus network** (209.8 s of 240.6 s in the real matrix);
zeroing all local work would only yield 1.147x, so the project does not promise 100x.
Full before/after tables and repro commands: [`docs/optimization-report.md`](docs/optimization-report.md).

## Desktop client (Tauri 2)

The repo ships a `src-tauri/` desktop scaffold: a single main window loading `http://127.0.0.1:8787`; the backend must be started first (no sidecar auto-launch yet).
Builds go through the three-platform GitHub Actions matrix or `cargo tauri build` on a desktop machine — installers are not produced by this repo's development environment.
See [`docs/desktop.md`](docs/desktop.md) for both build paths and the acceptance checklist.

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Full backend reference: env vars, tool table, API/event catalog, known limits |
| [`docs/opencode-go-contract.md`](docs/opencode-go-contract.md) | OpenCode Go API contract and preset-model conventions |
| [`backend/docs/frontend-integration.md`](backend/docs/frontend-integration.md) | Frontend integration contract (REST/WS/events) |
| [`backend/docs/prd-coverage.md`](backend/docs/prd-coverage.md) | Page-by-page PRD coverage and gaps |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Optimization ledger (before / after / ratio / measurement basis) |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: 23 opportunities with evidence and risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 14-item feature matrix with a real model and a real MCP server |
| [`docs/highlights.md`](docs/highlights.md) | Citable measured numbers and honest limits |
| [`docs/harness-todo.md`](docs/harness-todo.md) / [`docs/prompt-design.md`](docs/prompt-design.md) | Implementation notes / system-prompt design |

## Status and known limits (honest)

- The Tauri 2.x desktop scaffold is now in the repo ([docs/desktop.md](docs/desktop.md)), but the dev environment has no Rust toolchain, so it is **not compile-verified locally**; builds and acceptance run on CI / real desktops. The day-to-day deliverable remains the responsive web UI.
- Remote device control is a `501` placeholder ("under development"); it never returns fabricated data.
- Compaction token counts are CJK-weighted deterministic estimates, not tokenizer-exact; original events are never deleted and can always be re-read.
- Streaming chain-of-thought is neither pushed nor persisted — only reasoning-token counts are kept; surfacing it is an open product decision.
- `@` mentions (files and skills) are wired into runtime prompt building.
- The six browser E2E suites auto-SKIP where Chromium is unavailable; visual acceptance is done manually on real hardware.
- The repository root has no `LICENSE` file yet (`third_party/agent-browser` ships its own Apache-2.0 license).

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.
