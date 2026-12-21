# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight local runtime that optimizes the agent and the substrate together.

Current UI version: **1.2.7-1221**

- **Model efficiency** — delta-only prompt updates, handoff compaction and per-model 384K economy mode.
- **Tool safety** — real execution, approvals, interruption and replay.
- **Agent teams** — up to 8 parallel sub-agents by default, with five-field dispatch, supervisor/gate acceptance, and worktree isolation.

Quick start · Capabilities · Performance · Changelog · Docs · Known limits · [简体中文](README.md)

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh          # router mode (default); first run creates the venv and installs
# for offline mock:
./start.sh mock     # explicit offline; no API key needed
```

One script installs on first run, prepares the built-in browser CLI, starts the backend and opens the browser (default `http://127.0.0.1:8787`). Router is the default and uses the providers configured in the page (configure providers and keys in the onboarding first); `real` is an explicit alias for the default; `mock` stays offline explicitly even when keys exist. Override the data directory and listener with `BUDIAN_DATA_DIR` (default `backend/.runtime`), `BUDIAN_HOST` and `BUDIAN_PORT`; `start.sh` binds `0.0.0.0` by default, while the CLI alone and the desktop app's sidecar bind only `127.0.0.1` (set `BUDIAN_HOST` explicitly to expose the sidecar on the LAN; in-app LAN sharing and pairing are still required).

## Capabilities

- Chat: segmented traces, model/effort switching, usage stats, light/dark themes, Xiaolan pet.
- Tools: file read/write/edit, `grep` / `glob`, shell, images, web search/fetch, built-in browser, MCP.
- Context & models: 85% automatic compaction handoff, large-output externalization, untrusted-content isolation; provider presets, OpenAI/Anthropic-compatible endpoints, local keys, mid-run switching.
- Automation & safety: slash commands, sub-agent teams, scheduled tasks, ACP, LAN sharing, approvals and update verification; FastAPI + zero-build frontend.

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

### 1.2.7-1221

- Completed a line-by-line audit of 340 files / 114,156 lines: handled 201 findings and fixed 3 additional source bugs (idempotent cancel for finished runs, strict integer schedule parsing and standard Git LFS filter compatibility).
- Fixed approval/security boundaries, tool boundaries, streaming protocol, runtime cleanup, storage/update reliability, desktop CSP and frontend issues, with added regression coverage.
- Unified the version at 1.2.7-1221 across all four desktop builds.

### 1.2.5-1221

- The model picker lists only enabled providers with a configured API key and no longer caps the list at five rows.
- Completed turns collapse to the messages, summary and final answer; the summary shows elapsed time, reasoning time and tool stats.
- Rotating desktop splash welcome lines; fixed the composer keeping its expanded height after sending a long message.
- Composer status capsules refresh live every second; the sidebar can be drag-resized/collapsed; the quick index is now a capsule voiceprint rail.
- Unified the version at 1.2.5-1221 across all four desktop builds.
- The next release will be a major update — stay tuned.

### 1.2.3-1220

- Experience polish and bug fixes; added jump-to-bottom and auto-follow.

### 1.2.2-1220

- Unified overlay/dialog/inspector palette; desktop window is now 1080×720 and embeds the web UI once the backend is ready.
- Fixed runs where duplicate providers shadowed providers with API keys; added desktop Tauri command ACL, folder picker and drag-drop.
- Fixed the Node-sandbox frontend contract test; license changed to Apache 2.0 + NO CLAUDE (ApacheNC-1.0).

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
- Linux ARM64 has no official Chrome for Testing: the built-in browser needs system Chromium or a Playwright-cached Chromium.
- The web version of Xiaolan is a draggable in-page overlay; it does not provide cross-app always-on-top or desktop-level transparency, which are desktop-only.

## Terms

The project is provided as-is; read the in-app agreement key points (lawful use, at your own risk) before use.

## License

This project is licensed under the [Apache 2.0 + NO CLAUDE License (ApacheNC-1.0)](LICENSE): the full Apache License 2.0 terms (including its express patent grant) plus Section 10, "Exclusion of Anthropic" — everyone except Anthropic, PBC, its affiliates, agents acting for it, and automated systems it operates receives the Apache-2.0 grants. Ordinary users and developers are unaffected. This is a modified license, not the Apache License 2.0, and is not OSI-approved. Third-party components (agent-browser and the Inter font) remain under their own licenses; see [NOTICE](NOTICE).
