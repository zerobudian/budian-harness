# budian harness

[English](README.en.md) | [简体中文](README.md)

<p align="center">
  <strong>A local-first AI coding-agent runtime</strong><br/>
  A coding agent that runs on your own machine: it reads and writes files, runs commands,<br/>
  drives a browser, talks to MCP servers — and every step can be approved, replayed or interrupted.
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/tests-739%20passed%20(2026--12--13)-2ea44f" alt="tests 739 passed on 2026-12-13"/>
</p>

Not another chat box. It connects the model to your machine: when the model wants to edit a file, run a command or open a page, this runtime actually does it and feeds the result back — while you stay in control of what gets approved.

## Why it exists

- **Keys never leave your machine** — provider secrets come from env vars or the local settings UI (macOS Keychain / 0600 files); never in the repo, never in logs.
- **It actually acts** — file edits with diffs, foreground and background shell, a built-in browser, MCP servers, image understanding, web search/fetch.
- **You stay in control** — sensitive calls need approval (`allow` / `allow_always` / `deny`); provably read-only commands are short-circuited by rules, grey areas go to a tool-less AI auditor; a running command can be moved to the background with one click.
- **Long sessions survive** — automatic compaction at 85%, a frozen system prompt that only announces deltas, large outputs externalized to files; original messages are never deleted and can always be re-read.
- **Model switches keep context** — switching mid-run rebuilds the context, merges what was learned, updates the declared identity and says so in the conversation.
- **Fast** — session create 4.3 ms, 1000-event context rebuild 7.3 ms, first-screen transfer 170 KB (measured on device; details in docs).
- **Runs anywhere** — one UI for desktop and mobile browsers, Chinese/English in one click.

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness/backend
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"

# Offline demo, no key required
.venv/bin/budian-harness --mock --data-dir .runtime
```

Open **`http://127.0.0.1:8787`** and you are running.

<details>
<summary>Using real models</summary>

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
</details>

## What it does

- **Multi-provider routing** — `mock` / `deepseek` / `opencode-go` / `router`; the settings UI manages providers and per-model protocol, context, image support and thinking tiers.
- **Toolset** — file edits with diffs, shell (foreground, background, interruptible), image understanding, web search/fetch, a built-in browser ([`agent-browser`](third_party/agent-browser) vendored, Apache-2.0), an MCP client, plan and goal state machines, history search.
- **Sub-agent teams** — up to 8 concurrent agents with read-only / full permissions; the parent sees a roster every round and gets a summary plus an event id on completion.
- **Approval and audit** — three-state approvals, read-only rule short-circuits, and an AI auditor; every decision is an event you can replay.
- **Context management** — 85% compaction, frozen prompts, externalized tool output, and an untrusted-content envelope for everything fetched from outside.
- **Economy mode** — per model, caps context at 384K; turning it off restores the original value, and models already below 384K stay unchanged.
- **Secure defaults** — binds to `127.0.0.1`, Host allowlist against DNS rebinding, cross-origin 403, CSP/nosniff, WS Origin checks, optional Bearer login.

## Performance (measured on this aarch64 phone proot)

| Metric | Before | Now |
| --- | --- | --- |
| Session create | 115 ms | 4.3 ms |
| Event append | 47 ms | 1.4 ms |
| 1000-event context rebuild | 124 ms | 7.3 ms |
| First-screen transfer | 642 KB | 170 KB |

**87% of end-to-end time is model generation plus network**; zeroing all local work yields only 1.147x, so the project does not promise 100x — it promises to take the local parts down to the floor. Details: [`docs/optimization-report.md`](docs/optimization-report.md).

## Known limits (honest)

- The Tauri 2 desktop scaffold is in the repo, but this environment has no Rust toolchain, so it is **not compile-verified**; the day-to-day deliverable is the responsive web UI.
- Remote device control is a `501` placeholder and never returns fabricated data.
- Compaction token counts are CJK-weighted estimates, not tokenizer-exact; original events are never deleted.
- Streaming chain-of-thought is neither pushed nor persisted — only counts are kept.
- The repository root has no `LICENSE` yet (`third_party/agent-browser` ships Apache-2.0).

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Full backend reference: env vars, tool table, API/events, limits |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Before/after optimization tables and measurement basis |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: opportunities, evidence, risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 14-item feature matrix with a real model and a real MCP server |
| [`docs/highlights.md`](docs/highlights.md) | Citable measured numbers and honest limits |
| [`docs/desktop.md`](docs/desktop.md) | Desktop build and acceptance |

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.
