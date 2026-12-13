# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness" />
</p>
<p align="center">
  <strong>A lightweight local runtime that optimizes the agent and the substrate together</strong><br/>
  Ultra Agent Team · aggressive token savings · direct real-API access
</p>
<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#capabilities">Capabilities</a> ·
  <a href="#performance">Performance</a> ·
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

Not a chat box. When the model edits a file, runs a command, drives a browser or talks to MCP, the runtime really does it and feeds the result back; every step can be approved, replayed or interrupted.

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh
```

Open **`http://127.0.0.1:8787`**; the first-run onboarding walks you through connecting a model.

## Capabilities

- **Ultra Agent Team** — sub-agents run as a team (up to 8 by default); the parent sees a roster every round and gets a summary plus an event id on completion, so large tasks really split.
- **Agent and substrate together** — tools, shell, a built-in browser and MCP are all scheduled by the runtime; read-only calls run in parallel, sensitive ones ask every time, without weakening capability or precision.
- **Token efficiency** — frozen system prompt with delta-only updates; compaction hands over (the old trajectory is dropped, requirements and conclusions keep trace ids); large outputs externalized; per-model economy mode at 384K.
- **Direct real APIs** — DeepSeek, OpenCode Go, any OpenAI or Anthropic-compatible endpoint; keys stay in environment variables or local settings, never through a third-party relay.
- **Controllable and replayable** — three-state approvals plus read-only rule short-circuits and an AI auditor; interrupt anytime, move a running command to the background with one click, every event persisted and replayable.
- **Lightweight single process** — FastAPI plus a zero-build static frontend; no Node build chain, no system browser or sandbox dependency.

## Performance

| Metric | Before | Now |
| --- | --- | --- |
| Session create | 115 ms | 4.3 ms |
| Event append | 47 ms | 1.4 ms |
| 1000-event context rebuild | 124 ms | 7.3 ms |
| First-screen transfer | 642 KB | 170 KB |

87% of end-to-end time is model generation plus network; zeroing all local work yields only 1.147x, so we do not promise 100x — we promise to push every local layer down to the floor. Details: [`docs/optimization-report.md`](docs/optimization-report.md).

## Documentation

| Doc | Contents |
| --- | --- |
| [`backend/README.md`](backend/README.md) | Backend reference: env vars, tool table, API/events |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | Delivery checklist: every requirement mapped to code / tests / docs |
| [`docs/optimization-report.md`](docs/optimization-report.md) | Before/after optimization tables and measurement basis |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | Full-repo audit: opportunities, evidence, risk |
| [`docs/e2e-real.md`](docs/e2e-real.md) | Feature matrix with a real model and a real MCP server |

## Known limits

- The desktop scaffold is in the repo, but this environment has no Rust toolchain, so it is not compile-verified; the day-to-day deliverable is the responsive web UI.
- Remote device control is a `501` placeholder and never returns fabricated data.
- Compaction token counts are CJK-weighted estimates, not tokenizer-exact; original events are never deleted.
- Streaming chain-of-thought is shown and counted as the provider returns it; the runtime never fabricates reasoning the model did not produce.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.
