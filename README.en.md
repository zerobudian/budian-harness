# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight local runtime that optimizes the agent and the substrate together.

Current UI version: **1.0.4-1217** (2026-12-16)

- **Model efficiency** — a frozen system prompt with delta-only updates, handoff compaction (the old trajectory is dropped), per-model economy mode at 384K: fewer tokens for the same work.
- **Agent quality** — tools really run, every step can be approved and replayed, read-only commands are short-circuited by rules and grey areas go to an AI auditor. Capability and precision are not traded away.
- **Ultra Agent Team** — sub-agents run as a team (up to 8 by default); the parent sees a roster every round and gets a summary plus an event id on completion, so large tasks really split.

Quick start · Capabilities · Performance · Changelog · Docs · Known limits · [简体中文](README.md)

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh          # offline mock (default); first run creates the venv and installs
# or for real models:
./start.sh real     # router mode; configure providers and keys in the web onboarding
```

One script installs on first run, starts the backend and opens the browser (default `http://127.0.0.1:8787`). `mock` passes `--mock` and stays offline even when keys exist; `real` uses router and the providers configured in the page. Override the data directory and listener with `BUDIAN_DATA_DIR` (default `backend/.runtime`) and `BUDIAN_HOST` / `BUDIAN_PORT` (default `127.0.0.1:8787`).

## Capabilities

- **Chat UI** — responsive ZCode v4 experience: segmented trace, composer status, model/effort picker, usage details, light/dark themes and the Xiaolan desktop pet.
- **Tools** — file read/write/edit, dedicated read-only `grep` / `glob` (regex search and pattern discovery), shell, images, web search/fetch, built-in browser and MCP; every event is persisted, approvable, interruptible and replayable.
- **Context** — automatic 85% compaction with handoff, large-output externalization, untrusted-content envelope.
- **Models** — DeepSeek, OpenCode Go, GLM and MiniMax presets plus any OpenAI/Anthropic-compatible endpoint; keys stay local; mid-run model switching.
- **Automation** — `/plan` `/goal` `/compact` `/model` `/context` commands, sub-agent teams, scheduled tasks and deliverable file cards.
- **Native ACP** — built-in ACP stdio server that the latest **dsh-go** can attach to natively as a custom Agent, with model/effort selection, session resume, approvals and streaming events.
- **Auto-update** — About can check for updates or update manually; startup checks are throttled to once per 24 hours and a new version offers **Update / Skip this version**; the source archive is pulled from the pinned GitHub repository and verified by sha256, then a maintenance process applies it, restarts and rolls back on failure.
- **Lightweight** — FastAPI plus a zero-build static frontend; no Node build chain, no system browser or sandbox dependency.

## ACP integration (dsh-go)

The backend ships a standard Agent Client Protocol (ACP) stdio server. The latest **dsh-go** can use it natively as a custom ACP Agent — no extra bridge or proxy process. Verified with **DSH Go 2.0.0 (12160327)** (original author ccch1mneyyy · [chimneys.ai](https://chimneys.ai)).

```sh
# The venv is created by the first ./start.sh run, or create it yourself
./backend/.venv/bin/budian-harness --acp --data-dir backend/.runtime
# offline mock:
./backend/.venv/bin/budian-harness --acp --mock --data-dir backend/.runtime
```

In dsh-go open 「自定义 Agent → 添加 Agent」 and put the launch command above in the command field (an absolute path is recommended, e.g. `/your/path/budian-harness/backend/.venv/bin/budian-harness --acp --data-dir /your/path/budian-harness/backend/.runtime`).

Standard ACP features exposed:

- **Models and reasoning effort** — `configOptions` on `session/new` (model and thought level selectors), persisted per session, plus `session/set_config_option` and `session/options`.
- **Session management** — `session/load` (history replay), `session/resume`, `session/list`, `session/set_title`, `session/close`, `session/delete`, `session/set_mode` (approval / full access).
- **Interaction** — streamed thoughts and messages, tool calls/results, plans, context usage, available slash commands; sensitive tool approvals and `ask_user` map to `session/request_permission`.
- **Inputs** — `text`, `resource_link`, `resource` (text and image blobs) and `image`.

See [`backend/README.md`](backend/README.md) for protocol details and known limits; client-supplied `mcpServers`, audio input and boolean config options are not supported yet.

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

87% of end-to-end time is model generation plus network; zeroing all local work yields only 1.147x, so we do not promise 100x — we promise to push every local layer down to the floor. Details: [`docs/optimization-report.md`](docs/optimization-report.md).

Verification on 2026-12-16 (asset version `20261216`): **1233 tests passed**; ZCode v4 parity QA **23/23** in all four groups (390/1440 x light/dark) with 52 screenshots; visual checks ran in headless Chromium, not on real Safari/WKWebView devices. See [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md).

## Changelog

### 1.0.4-1217 (2026-12-16)

- About now offers **Check for updates / Manual update**; startup checks are throttled to once every 24 hours.
- The new-version dialog offers **Update / Skip this version**; skipping suppresses automatic prompts for that version only, while higher versions still notify.
- The update manifest pins the official GitHub repository, commit and source-archive `sha256`; the client downloads the archive from the official repository and verifies `sha256`, the packaged version and backend syntax.
- The maintenance worker only fast-forwards; a local branch that is ahead or diverged, a dirty working tree or a mismatched branch is rejected. It restarts the service and health-checks it, rolling back on failure. Source checkouts (`.git`) only for now.
- Added read-only `grep` / `glob` file tools: regex line search (with `include` filtering) and glob file/directory discovery; they never follow symlinks, skip the app data directory and common dependency directories, and are available to read-only sub-agents.
- README documents auto-update behavior, boundaries and this changelog.

### 1.0.3-1216 (2026-12-16)

- Added the ACP stdio integration so dsh-go can attach to it natively as a custom Agent.
- Condensed the README capabilities and synced verification notes.

### 1.0.2-1216 (2026-12-16)

- Completed audit remediation phases 2A, 2B and 3 with offline regression tests.
- Added Xiaolan desktop-pet settings, event-driven state and Tauri window integration.

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Backend reference: env vars, tool table, API/events |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Before/after optimization tables and measurement basis |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: opportunities, evidence, risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | Feature matrix with a real model and a real MCP server |
| [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md) | Final four-group visual/interaction QA, 52 screenshots and metrics |
| [`docs/update-site.md`](docs/update-site.md) | Update site, sha256 manifest verification and publishing flow |

## Known limits

- The desktop scaffold is in the repo, but by decision it is not compiled, signed or auto-updated for now; the day-to-day deliverable is the responsive web UI (`./start.sh` + browser).
- Source auto-update currently supports only a Git source checkout whose branch can fast-forward; desktop package updates are not wired yet.
- Remote device control remains a `501` API placeholder and never returns fabricated data; the ZCode v4 conversation shell no longer shows the experimental front-end entry.
- The chat page still keeps a visible 48px title bar; an sr-only header remains a follow-up P1 (not part of this release).
- Compaction token counts are CJK-weighted estimates, not tokenizer-exact; original events are never deleted.
- Streaming chain-of-thought is shown and counted as the provider returns it; the runtime never fabricates reasoning the model did not produce.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.

## License

This project is licensed under the [Apache License 2.0](LICENSE). Third-party components (agent-browser and the Inter font) are covered in [NOTICE](NOTICE).
