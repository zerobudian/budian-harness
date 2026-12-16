# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight local runtime that optimizes the agent and the substrate together.

- **Model efficiency** — a frozen system prompt with delta-only updates, handoff compaction (the old trajectory is dropped), per-model economy mode at 384K: fewer tokens for the same work.
- **Agent quality** — tools really run, every step can be approved and replayed, read-only commands are short-circuited by rules and grey areas go to an AI auditor. Capability and precision are not traded away.
- **Ultra Agent Team** — sub-agents run as a team (up to 8 by default); the parent sees a roster every round and gets a summary plus an event id on completion, so large tasks really split.

Quick start · Capabilities · Performance · Docs · Known limits · [简体中文](README.md)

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

- **Interface** — a ZCode v4 conversation experience: segmented trace/reasoning, composer status capsule, model/effort picker and usage details page; responsive at 390/1280/1440 in light and dark themes.
- **Tools** — file edits with diffs, shell (foreground/background/interruptible), image understanding, web search/fetch, a vendored browser (`agent-browser`, Apache-2.0), an MCP client. Web fetch falls back to the DeepSeek Fetch API on ordinary failure when a key is configured (the URL is sent to that service; policy failures never fall back).
- **Control** — three-state approvals, read-only rule short-circuits, an AI auditor, interrupt anytime, move a running command to the background; every event is persisted and replayable.
- **Context** — automatic 85% compaction with handoff, the old trajectory is never replayed; large outputs externalized; untrusted-content envelope.
- **Models** — DeepSeek, OpenCode Go, GLM (bigmodel.cn domestic / z.ai international) and MiniMax (minimax.cn domestic / minimax.io international) presets, plus any OpenAI / Anthropic-compatible endpoint; preset models include GLM-5.4, GLM-5.3-Flash and MiniMax-M4; keys stay local; a mid-run model switch rebuilds the context and says so.
- **Observability** — a 统计 floating panel from the top bar: duration, steps, files, input/output/reasoning/cached tokens, context level and threshold, compaction count, tokens/second, cache hit rate and rounds.
- **Slash commands** — five commands: `/plan` `/goal` `/compact` `/model` (by id or index) and `/context`; receipts render as system notes and never pollute the user history.
- **Teams** — sub-agent roster, concurrency cap, completion summaries and token stats; background jobs expose name, runtime and usage.
- **Automation** — `schedule_task` runs a prompt on an interval (30m/2h/1d), every N hours aligned to the hour, or at a daily time with optional weekdays (missed runs collapse to the latest); the agent can create tasks and edit existing ones (title, prompt, trigger, target session), and the sidebar **Scheduled tasks** panel pauses, resumes or deletes them. `present_files` registers deliverables, renders download cards in the conversation, and the download endpoint re-validates the path against the recorded event on every request.
- **Lightweight** — FastAPI plus a zero-build static frontend; no Node build chain, no system browser or sandbox dependency.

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

Verification on 2026-12-16: **1233 tests passed**; ZCode v4 parity QA **23/23** in all four groups (390/1440 x light/dark) with 52 screenshots; visual checks ran in headless Chromium, not on real Safari/WKWebView devices. See [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md).

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Backend reference: env vars, tool table, API/events |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Before/after optimization tables and measurement basis |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: opportunities, evidence, risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | Feature matrix with a real model and a real MCP server |
| [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md) | Final four-group visual/interaction QA, 52 screenshots and metrics |

## Known limits

- The desktop scaffold is in the repo, but by decision it is not compiled, signed or auto-updated for now; the day-to-day deliverable is the responsive web UI (`./start.sh` + browser).
- Remote device control remains a `501` API placeholder and never returns fabricated data; the ZCode v4 conversation shell no longer shows the experimental front-end entry.
- The chat page still keeps a visible 48px title bar; an sr-only header remains a follow-up P1 (not part of this release).
- Compaction token counts are CJK-weighted estimates, not tokenizer-exact; original events are never deleted.
- Streaming chain-of-thought is shown and counted as the provider returns it; the runtime never fabricates reasoning the model did not produce.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.

## License

This project is licensed under the [Apache License 2.0](LICENSE). Third-party components (agent-browser and the Inter font) are covered in [NOTICE](NOTICE).
