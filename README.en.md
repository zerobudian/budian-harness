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

- Chat UI: segmented trace, model/effort switching with last choice remembered, usage details, light/dark themes, Xiaolan pet
- Tools: file read/write/edit, `grep` / `glob`, shell, images, web search/fetch, built-in browser, MCP
- Context: 85% automatic compaction with handoff, large-output externalization, untrusted-content isolation
- Models: provider presets, OpenAI/Anthropic-compatible endpoints, local keys, mid-run switching
- Automation: slash commands, sub-agent teams, scheduled tasks, deliverable cards
- Protocol: standard ACP stdio server, supporting dsh-go and other compatible clients
- Updates: check/manual update, 24-hour throttling, update/skip, sha256 verification, rollback
- LAN sharing: dynamic pairing code on the same service, device limits, trusted devices and immediate disconnect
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

### 1.2.7-1221

- Completed a line-by-line audit of 340 first-party files / 114,156 lines: handled 201 audit findings and fixed 3 additional source bugs exposed by stronger regression tests (idempotent cancel for finished runs, strict integer schedule parsing and compatibility with standard Git LFS filter configuration).
- Fixed issues across approval/security boundaries, tools/Shell/MCP/browser, streaming protocol and usage accounting, runtime cancellation/cleanup, storage/update reliability, desktop CSP and frontend state/layout; repaired many false-green tests and added regression coverage.
- Unified the version at 1.2.7-1221 across the macOS arm64 / Intel, Windows and Linux builds.

### 1.2.5-1221

- The model picker now lists only enabled providers that have a configured API key and usable models, instead of always showing DeepSeek / OpenCode.
- Completed turns automatically collapse their process and keep only the user message, a summary and the final answer; the summary shows total elapsed time, cumulative model reasoning time, edits, shell calls and other stats, and clicking it expands or collapses the whole process.
- Tightened spacing between tools, reasoning blocks and intermediate messages so each turn reads as one continuous process while keeping user messages and final answers clearly separated.
- Added many rotating fade-in welcome lines to the desktop splash, continuing to rotate with the wait time while keeping the backend status and timeout notices.
- Fixed the prompt keeping its expanded height after sending a long message until another character was typed.
- The model picker no longer hard-caps its list at five rows (all seven OpenCode preset models are visible); only the outer popover scrolls when viewport space is insufficient.
- Composer status capsules (To Do, Goal, files, activity) now preview their own real-time content and refresh status, timers and file stats every second.
- The left session sidebar can be drag-resized on desktop and computer web (no fixed 180–440px clamp: it grows with the window up to the edge, collapses on release when dragged very narrow, and remembers the last usable width), collapsed from its own header button and reopened from the topbar; the phone drawer is unchanged.
- The message quick index is now a wider capsule-shaped voiceprint rail (shown when the conversation pane is at least 600px wide): idle marks ripple in a staggered wave, pause on hover/focus to show the turn preview, and stay still under reduced-motion preferences.
- Unified the version at 1.2.5-1221 across the macOS arm64 / Intel, Windows and Linux builds.
- The next release will be a major update — stay tuned.

### 1.2.3-1220

- Polished some experience details and fixed known bugs.
- Jump to bottom: a "Back to bottom" button appears while scrolling through earlier messages; click to jump to the latest message.
- Auto-follow: new messages scroll down automatically while you stay at the bottom; scrolling up pauses it, and returning to the bottom resumes it (web and desktop).

### 1.2.2-1220

- Unified overlay and dialog palette: permission/workspace menus, question cards, timeline previews, status popovers, dialogs and toasts now use neutral overlay tokens (white in light, neutral gray in dark) instead of the old blue-tinted surfaces.
- Inspector cards (diff, todo, goal, empty-panel actions, trace/thinking hover) now follow theme tokens; intentional accents (send button, switches, progress, Ultra gradient) are kept.
- Version unified to 1.2.2-1220 across the settings UI, backend health, desktop config, update manifest and SDK; bumped cache versions for the modified stylesheets.
- Fixed the pre-existing frontend contract test failure caused by the missing `window` in the Node sandbox.
- Desktop window now embeds the web UI: the splash page navigates in-window once the backend is ready; only external pages (API key links, GitHub Releases, the website, etc.) open in the system browser.
- Granted ACL permissions for desktop remote commands (external links, native folder picker, Xiaolan pet); "Add workspace" now launches the system folder picker (manual absolute-path fallback in browsers), and dragging files anywhere shows a full-window overlay (up to 8 images, 10 MB each).
- Fixed "无法解析模型供应商 / provider has no API key reference configured" runs when duplicate providers exist: routing now prefers the enabled provider with a usable API key for the same model, presets reuse existing providers instead of creating duplicates, and the app guides setup automatically when no key exists (send is intercepted with the draft preserved).
- Hid the native macOS titlebar text; the sidebar brand is now uppercase BUDIAN HARNESS, the new-chat action is a filled primary button, and nav/footer button proportions follow DeepSeek Harness.
- Default desktop window is now 1080×720 (min 900×600).
- Overall experience polish: interaction details and visual consistency.
- License changed from Apache-2.0 to the Apache 2.0 + NO CLAUDE License (ApacheNC-1.0): keeps the full Apache 2.0 terms (including the patent grant) and adds Section 10 excluding Anthropic, PBC, its affiliates, agents and automated systems it operates; ordinary users and developers are unaffected, and third-party components keep their own licenses.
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
