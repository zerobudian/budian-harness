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
  <img src="https://img.shields.io/badge/tests-527%20passed%20(2026--12--06)-2ea44f" alt="tests 527 passed on 2026-12-06"/>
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
- **Agent toolset** — file read/write with diffs, foreground and background shell, image understanding, web search/fetch, plan and goal state machines, user questions, history search; sensitive operations require approval first (`allow` / `allow_always` / `deny`).
- **Sub-agent teams** — up to 8 concurrent agents with `read-only` / `full` permissions that report back on completion.
- **Deterministic compaction** — triggered at 80%; user and model messages are kept verbatim, older tool results carry a `[trace:]` marker; CJK-weighted estimation does not undercount Chinese.
- **Security model** — binds to `127.0.0.1` by default; Host allowlist against DNS rebinding, cross-origin rejected with 403, CSP / nosniff / X-Frame-Options on every response, WS Origin checks, optional Bearer login.
- **Bilingual UI** — Chinese/English in one click; static and runtime strings both go through the dictionary.

## Testing

```sh
cd backend && sh scripts/test.sh              # full pytest + six browser E2E suites
SKIP_E2E=1 sh scripts/test.sh                 # non-browser part only
```

Non-browser full regression: **527 passed** (measured 2026-12-06; re-run for your checkout), covering event replay, SSE contracts, approval states, queue CAS, compaction quality, security boundaries, red-team R2B regressions, sub-agent concurrency, and the browser-free frontend contracts.

## Desktop client (Tauri 2)

The work-in-progress desktop design bundles the backend and UI as a sidecar, starting it on an independent random local port without an existing 8787 service. UI settings persistence, a security race, and installer verification remain unresolved.
Builds go through the three-platform GitHub Actions matrix or `cargo tauri build` on a desktop machine — installers are not produced by this repo's development environment.
See [`docs/desktop.md`](docs/desktop.md) for both build paths and the acceptance checklist.

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Full backend reference: env vars, tool table, API/event catalog, known limits |
| [`docs/opencode-go-contract.md`](docs/opencode-go-contract.md) | OpenCode Go API contract and preset-model conventions |
| [`backend/docs/frontend-integration.md`](backend/docs/frontend-integration.md) | Frontend integration contract (REST/WS/events) |
| [`backend/docs/prd-coverage.md`](backend/docs/prd-coverage.md) | Page-by-page PRD coverage and gaps |
| [`docs/harness-todo.md`](docs/harness-todo.md) / [`docs/prompt-design.md`](docs/prompt-design.md) | Implementation notes / system-prompt design |

## Status and known limits (honest)

- The Tauri 2.x desktop scaffold is now in the repo ([docs/desktop.md](docs/desktop.md)), but the dev environment has no Rust toolchain, so it is **not compile-verified locally**; builds and acceptance run on CI / real desktops. The day-to-day deliverable remains the responsive web UI.
- Remote device control is a `501` placeholder ("under development"); it never returns fabricated data.
- Compaction token counts are CJK-weighted deterministic estimates, not tokenizer-exact; original events are never deleted and can always be re-read.
- Streaming chain-of-thought is neither pushed nor persisted — only reasoning-token counts are kept; surfacing it is an open product decision.
- The `@` mention parser is implemented and tested but not yet wired into runtime prompt building.
- The six browser E2E suites auto-SKIP where Chromium is unavailable; visual acceptance is done manually on real hardware.
- The repository does not include a `LICENSE` file yet.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.
