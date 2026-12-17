# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight local runtime that optimizes the agent and the substrate together.

Current UI version: **1.0.6-1217**

- **Model efficiency** — delta-only prompt updates, handoff compaction and per-model 384K economy mode.
- **Tool safety** — real execution, approvals, interruption and replay.
- **Agent teams** — up to 8 parallel sub-agents by default.

Quick start · Capabilities · Performance · Changelog · Docs · Known limits · [简体中文](README.md)

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh          # offline mock (default); first run creates the venv and installs
# or for real models:
./start.sh real     # router mode; configure providers and keys in the web onboarding
```

One script installs on first run, starts the backend and opens the browser (default `http://127.0.0.1:8787`). `mock` stays offline explicitly even when keys exist; `real` uses the providers configured in the page. Override the data directory and listener with `BUDIAN_DATA_DIR` (default `backend/.runtime`) and `BUDIAN_HOST` / `BUDIAN_PORT` (default `127.0.0.1:8787`).

## Capabilities

- Chat UI: segmented trace, model/effort switching, usage details, light/dark themes, Xiaolan pet
- Tools: file read/write/edit, `grep` / `glob`, shell, images, web search/fetch, built-in browser, MCP
- Context: 85% automatic compaction with handoff, large-output externalization, untrusted-content isolation
- Models: provider presets, OpenAI/Anthropic-compatible endpoints, local keys, mid-run switching
- Automation: slash commands, sub-agent teams, scheduled tasks, deliverable cards
- Protocol: standard ACP stdio server, supporting dsh-go and other compatible clients
- Updates: check/manual update, 24-hour throttling, update/skip, sha256 verification, rollback
- Stack: FastAPI + zero-build static frontend

## ACP integration

Built-in standard ACP (Agent Client Protocol) stdio server. Supports dsh-go and other compatible clients as a custom Agent (tested with DSH Go 2.0.0).

```sh
# first run ./start.sh once to create the venv
./backend/.venv/bin/budian-harness --acp --data-dir backend/.runtime
# offline mock:
./backend/.venv/bin/budian-harness --acp --mock --data-dir backend/.runtime
```

Setup depends on the client. For example, in dsh-go open 「自定义 Agent → 添加 Agent」 and enter the command above (an absolute path is recommended).

Supports model/effort selection, session management, streaming, approvals/questions and text/image input. See [`backend/README.md`](backend/README.md) for protocol details.

## Performance

| Metric | Before | Now | Ratio |
| --- | --- | --- | --- |
| Session create | 115 ms | 4.3 ms | 27x |
| Event append | 47 ms | 1.4 ms | 32x |
| 1000-event context rebuild | 124 ms | 7.3 ms | 17x |
| Tool schema render | 2.1 ms | 0.003 ms | ~700x |
| Skill directory per step | 109 ms | ~10 ms | 10x |
| First-screen transfer | 642 KB | 170 KB | 3.8x |
| Mixed round (3 read-only + 1 sensitive) | 6.25 s | 2.03 s | 3.1x |
| Full test suite | 16:14 | 4:32 | 3.6x |

Source: [`docs/optimization-report.md`](docs/optimization-report.md); verification record: [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md).

## Changelog

### 1.0.6-1217

- The built-in browser now works out of the box: it automatically reuses system Chrome/Chromium; when missing, it first tries a Playwright-cached Chromium/headless shell, then runs `agent-browser install` and retries the original command. Disable auto-install with `BUDIAN_BROWSER_AUTO_INSTALL=0`.
- Removed 69 historical UI-audit WebP screenshots (~3.1 MB) while keeping the audit conclusions and verification notes.

### 1.0.5-1217

- Three independent memory layers: user instructions, model-maintained experience (`update_experience`) and the compaction summary, injected separately without cross-writing.
- System prompts, injected reminders and delta notices now share English wording; only the language-localization line follows the UI language.
- Compaction summaries are rewritten by the model from the previous summary plus the new trajectory digest (falling back to the deterministic summary on failure), keeping the active user message verbatim. During manual and automatic compaction, a small centered “Compacting context…” line appears below the previous message and becomes “Context compacted”; it scrolls with the thread, survives restart replay, and compaction no longer raises a toast.
- Reworked feedback UI: toasts are stackable glass cards with pause/close controls; native `<dialog>` panels share a title bar, close button and mobile drawer styling.

### 1.0.4-1217

- About now offers check for updates / manual update; startup checks are throttled to 24 hours, with update or skip this version.
- The update manifest pins the repository, commit and source-archive `sha256`; a maintenance process verifies and applies it, restarts and rolls back on failure; Git source checkouts only.
- Added read-only `grep` / `glob` file tools: regex search (with `include` filtering) and glob discovery, skipping dependency directories and symlinks.

### 1.0.3-1216

- Added standard ACP stdio integration with dsh-go support as a custom Agent.

### 1.0.2-1216

- Stability and offline-test improvements; added Xiaolan desktop-pet settings and window integration.

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Backend reference: env vars, tool table, API/events |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Before/after optimization tables and measurement basis |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: opportunities, evidence, risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | Feature matrix with a real model and a real MCP server |
| [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md) | Final visual/interaction QA and screenshots |
| [`docs/update-site.md`](docs/update-site.md) | Update site, sha256 manifest verification and publishing flow |

## Known limits

- Auto-update currently supports only a Git source checkout; desktop package updates are not available yet.
- No prebuilt desktop package is provided; run the web UI with `./start.sh`.
- ACP does not yet support audio input or client-provided `mcpServers`.
- Compaction token counts are estimates; original events are never deleted.
- Remote device control is not available yet.
- Linux ARM64 has no official Chrome for Testing: the built-in browser needs system Chromium or a Playwright-cached Chromium.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.

## License

This project is licensed under the [Apache License 2.0](LICENSE). Third-party components (agent-browser and the Inter font) are covered in [NOTICE](NOTICE).
