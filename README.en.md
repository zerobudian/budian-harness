# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness" />
</p>
<p align="center">
  <strong>A local-first AI coding-agent runtime</strong><br/>
  It reads and writes files, runs commands, drives a browser, talks to MCP servers —<br/>
  and every step can be approved, replayed or interrupted.
</p>
<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#capabilities">Capabilities</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#development--testing">Development</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="#known-limits">Known limits</a>
</p>
<p align="center">
  <a href="README.md">简体中文</a> | English
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/tests-739%20passed%20(2026--12--13)-2ea44f" alt="tests 739 passed on 2026-12-13"/>
</p>

Not another chat box. When the model wants to edit a file, run a command or open a page, this runtime actually does it and feeds the result back — while you stay in control of what gets approved.

## Quick start

Python 3.12+, three commands, fully offline, no key required:

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness/backend
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/budian-harness --mock --data-dir .runtime
```

Open **`http://127.0.0.1:8787`** and you are running.

<details>
<summary>Using real models (DeepSeek / OpenCode Go / router)</summary>

```sh
# Official DeepSeek
BUDIAN_PROVIDER=deepseek BUDIAN_DEEPSEEK_API_KEY='sk-...' \
.venv/bin/budian-harness --data-dir .runtime

# OpenCode Go (your own key)
BUDIAN_PROVIDER=opencode-go BUDIAN_OPENCODE_API_KEY='oc_sk_...' \
.venv/bin/budian-harness --data-dir .runtime

# router: manage several providers and models in the settings UI
BUDIAN_PROVIDER=router .venv/bin/budian-harness --data-dir .runtime
```

Keys enter only via environment variables or the settings UI (macOS Keychain / 0600 files elsewhere); never in the repo, never in logs.
</details>

## Capabilities

- **Tools** — file edits with diffs, shell (foreground, background, interruptible), image understanding, web search/fetch, a built-in browser ([`agent-browser`](third_party/agent-browser) vendored, Apache-2.0), an MCP client.
- **Control** — three-state approvals (`allow` / `allow_always` / `deny`), read-only rule short-circuits, grey areas to a tool-less AI auditor with human fallback; a running command can be moved to the background with one click.
- **Context** — 85% automatic compaction, frozen system prompt with delta-only announcements, externalized large outputs, untrusted-content envelope; original messages are never deleted and can be re-read.
- **Models** — `mock` / `deepseek` / `opencode-go` / `router`; a mid-run model switch rebuilds context and says so; economy mode caps context at 384K per model.
- **Teams** — up to 8 concurrent sub-agents with read-only / full permissions; the parent sees a roster every round and gets a summary plus an event id on completion.
- **Secure defaults** — binds to `127.0.0.1`, Host allowlist against DNS rebinding, cross-origin 403, CSP/nosniff, WS Origin checks, optional Bearer login.

## Performance

Measured on this aarch64 phone proot:

| Metric | Before | Now |
| --- | --- | --- |
| Session create | 115 ms | 4.3 ms |
| Event append | 47 ms | 1.4 ms |
| 1000-event context rebuild | 124 ms | 7.3 ms |
| First-screen transfer | 642 KB | 170 KB |

**87% of end-to-end time is model generation plus network**; zeroing all local work yields only 1.147x, so the project does not promise 100x — it promises to take the local parts down to the floor. Details: [`docs/optimization-report.md`](docs/optimization-report.md).

## Development & testing

```sh
cd backend
python3 -m pytest -q                 # 739 passed, ~3 minutes
sh scripts/test.sh                   # full suite + browser E2E (auto-SKIP without Chromium)
python3 scripts/bench.py --runs 3    # cold start / hot requests / memory
```

Backend lives in `backend/`, the UI is a zero-build static app in `dist/`, the desktop shell is in `src-tauri/`. Delivery criteria: [`docs/delivery-checklist.md`](docs/delivery-checklist.md).

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Full backend reference: env vars, tool table, API/events, limits |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Before/after optimization tables and measurement basis |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: opportunities, evidence, risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 14-item feature matrix with a real model and a real MCP server |
| [`docs/desktop.md`](docs/desktop.md) | Desktop build and acceptance |

## Known limits

- The Tauri 2 desktop scaffold is in the repo, but this environment has no Rust toolchain, so it is **not compile-verified**; the day-to-day deliverable is the responsive web UI.
- Remote device control is a `501` placeholder and never returns fabricated data.
- Compaction token counts are CJK-weighted estimates, not tokenizer-exact; original events are never deleted.
- Streaming chain-of-thought is neither pushed nor persisted — only counts are kept.
- The repository root has no `LICENSE` yet (`third_party/agent-browser` ships Apache-2.0).

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.
