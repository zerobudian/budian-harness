# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight local runtime that optimizes the agent and the substrate together.

Current UI version: **1.2.3-1220**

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

One script installs on first run, prepares the built-in browser CLI, starts the backend and opens the browser (default `http://127.0.0.1:8787`). Router is the default and uses the providers configured in the page (configure providers and keys in the onboarding first); `real` is an explicit alias for the default; `mock` stays offline explicitly even when keys exist. Override the data directory and listener with `BUDIAN_DATA_DIR` (default `backend/.runtime`), `BUDIAN_HOST` and `BUDIAN_PORT`; `start.sh` binds `0.0.0.0` by default, while the CLI alone binds only `127.0.0.1`.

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

### 1.2.1-1220

- Desktop builds now show "Download from GitHub" when an update exists, opening the GitHub Releases page in a new tab; source checkouts keep sha256-verified self-update.
- macOS bundles use free ad-hoc signing for both Apple Silicon (arm64) and Intel (x64); fixed the PyInstaller `Python.framework` re-signing failure.
- GitHub Actions now builds four targets from the same version: macOS arm64, macOS Intel, Windows, and Linux deb, all attached to the Release.

### 1.2.0-1219

- Added Ultra Agents Team: every dispatch states background, role, required context, work, and delivery conditions; sub-agents are supervisors and gates and may form subteams within depth/concurrency limits.
- Added the Assignment workflow: sub-agents auto-report on completion; parents accept or request rework (rework wakes the original agent), with cancel and worktree diff/merge support.
- Added project roots, session bind/rebind, and isolated git worktrees; startup reconciliation and automatic worktree escalation for concurrent full sub-agents.
- Recovery and limits: startup recovery/manual resume, structured terminal states and error codes, length continuation, emergency compaction, tool-loop detection, and max steps.
- Permissions: narrow remembered grants (path, argv/cwd, URL origin, argument hash) and a plan-mode hard gate.
- Added non-interactive JSONL `exec` and a Python SDK; TurnProjection unifies public events; ACP completes pending tool calls exactly once on cancel/failure and returns usage and turn meta.
- Added the 12-task eval suite, offline self-test, and deterministic CI checks; docs updated.

### 1.1.5-1218

- Added a "Memory" tab to the inspector for viewing, editing and clearing the current session's user instructions, session rules and experience; scoped per session, with an experience read/write API.
- Unified client state and routing in the client store/router for more reliable refresh, history navigation, session switching and draft restoration.
- Context compaction now uses a fixed five-section handoff template and keeps the last 4 turns verbatim; it falls back to a deterministic summary when model output does not match the template.
- The working-style contract is now injected in English and adds: answer directly and briefly when you can; keep simple or confidently determined answers short; keep tool calls fast and concise without losing quality, and verify anything uncertain with tools.
- Frontend tests now exercise real behavior scenarios, replacing fragile source-string assertions while keeping necessary safety and performance contracts.

### 1.1.4-1218

- Added the Persistent tier above Ultra: the frontend and ACP declare `persistent`; the backend transports `max` (or the highest supported effort when `max` is unavailable) and injects the persistent workflow prompt with a 24-hour time budget refreshed every 12 hours.
- Fixed page refresh returning to home from a conversation or settings; the URL now restores the active conversation and settings page.
- Fixed the opaque white pet frame in dark theme. Xiaolan now ranges 48–72px (default 48, medium preset 64), the settings dialog is centered and aligned, and tool/status bubbles are restored.
- GLM-5.3 is now text-only; GLM-5.4 gains vision but stays disabled by default (5.3 has 140 USD more quota).

### 1.1.3-1217

- Fixed Ultra falling back to Max after sending a message and reopening the picker. Effort sync, catalog refresh and the local preference now preserve Ultra, including after a page refresh.
- ACP thought-level options now also declare Ultra; the backend still transports `high` and applies the Ultra prompt tuning.

### 1.1.2-1217

- The selected model, thinking effort and provider are remembered in the browser; refreshing or reopening the page restores the last choice, or falls back to the current available catalog when it is no longer offered.

### 1.1.1-1217

- The Remote Control dialog is now centered on mobile with shared typography, radii, button heights and warning/trust tokens; duplicate notes were removed for a cleaner disabled state.
- Added internal-CA HTTPS: run the CLI with `--https` or `BUDIAN_HTTPS=1 ./start.sh`. The server generates a certificate for `localhost` and the current LAN IPv4 addresses; each client device must install and trust the CA once. The Remote Control dialog shows an `https://` address and an encryption/CA-trust note in HTTPS mode.

### 1.1.0-1217

- New Remote Control entry beside Settings: reuses the same 8787 service to enable LAN sharing, so phones and desktops can access the same workspaces, conversation list, conversations and chat capabilities after pairing.
- Pairing code format `XXX-XXX`, valid for 15 minutes, case-insensitive, also accepting 6 characters without a hyphen; automatic/manual refresh never drops connected devices, and each IP gets at most 15 attempts in 15 minutes.
- Up to 3 devices online by default; adjust the limit, view online devices, disconnect, remember a device for code-free access, or revoke that trust. A disconnected untrusted device must pair again; a trusted one recovers without a code.
- First enable shows the HTTP plaintext risk warning; paired clients cannot reach local-only auth, provider-key, update and similar endpoints; disabling sharing immediately clears sessions and trust.
- The shared workspace list persists and syncs across devices; `start.sh` and desktop bind `0.0.0.0` by default, and first-time pairing is no longer rejected as cross-origin in some browsers.

### 1.0.8-1217

- Xiaolan now works on the web: the same settings switch shows a draggable pet inside the page and remembers its position; the desktop app keeps the native pet, and both use the same description.
- Pet scripts now load as same-origin external files, and only the pet page may be framed by the same origin, keeping the existing security policy intact.
- The system prompt now includes the current local version (for example `Budian Harness version: 1.0.8-1217`); it never reads the latest remote version.
- Added the read-only `check_harness_update` tool: the model can fetch the latest version and changelog from the Cloudflare update site and the latest GitHub README, then compare them with the current local version; it does not install or change update state, and returns the remaining source if either one fails.

### 1.0.6-1217

- Built-in browser reuses system Chrome/Chromium, falling back to a Playwright-cached browser or auto-install; the first run prepares the `agent-browser` CLI.
- Removed 69 historical UI-audit WebP screenshots (~3.1 MB).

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
