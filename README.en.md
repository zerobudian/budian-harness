# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight, local-first agent runtime.

Current version: **1.3.1-1223**

- **Model efficiency** — delta prompt updates, handoff compaction, per-model 384K mode.
- **Tool safety** — real execution, approvals, interruption and replay.
- **Agent teams** — up to 8 parallel sub-agents by default, with dispatch, acceptance and worktree isolation.

Quick start · Capabilities · Changelog · Docs · [简体中文](README.md)

## Quick start

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh
```

Router mode by default; first run installs and opens `http://127.0.0.1:8787`.

## Capabilities

- Chat: segmented traces, model/effort switching, usage, light/dark themes, Xiaolan pet.
- Tools: files, shell, browser, web search/fetch, MCP.
- Context & models: 85% auto-compaction, large-output externalization, untrusted-content isolation; multi-provider compatibility, local keys, mid-run switching.
- Automation & safety: commands, sub-agents, scheduled tasks, ACP, LAN sharing, approvals and update verification.

## ACP

Built-in standard ACP (Agent Client Protocol) stdio server, compatible with dsh-go (tested with DSH Go 2.0.0) and other clients; protocol and launch details in [`backend/README.md`](backend/README.md).

## LAN HTTPS

Set `BUDIAN_HTTPS=1` (or CLI `--https`); first launch generates a local CA and devices must trust `<data-dir>/tls/lan-ca.crt`. Not a publicly trusted certificate; the desktop sidecar still defaults to HTTP.

## Desktop build

The Tauri 2 desktop app is built and checksum-verified by `.github/workflows/desktop-build.yml`; see [`docs/desktop.md`](docs/desktop.md). On the target platform run `./desktop/build-sidecar.sh` (Python 3.12+, Node.js 22+ / npm, PyInstaller, bundled pinned `agent-browser`) then `cargo tauri build`; macOS needs Xcode CLT and Linux needs webkit2gtk-4.1 and related dev libraries.

## Changelog

### 1.3.1-1223

- Improved token efficiency.
- Reduced overly defensive behavior.
- Fixed some known issues.
- Added Quick commands in Settings: type `#` in the input to open presets, with Chinese/English prompts and custom add/delete/enable/disable.
- Added a few little Easter eggs — Merry Christmas in advance.

### 1.3.0-1222

Thanks for waiting — today's update is finally here o(^▽^)o

1. Hardened file, image, web, repo-map and external-content propagation boundaries, and fixed summary, sub-agent status, directive/experience persistence and version-cache issues.
2. Improved token efficiency, reducing token consumption in some scenarios, strengthening Agents capabilities and easing overthinking.
3. Fixed some known issues and improved the user experience.

### 1.2.8-1221

- Fixed some known issues.
- Improved the user experience.

### 1.2.7-1221

- Audited 340 files / 114,156 lines: handled 201 findings and fixed 3 source bugs; fixed approval, tool/runtime, storage/update, desktop and frontend issues, with regression tests.
- Unified the version at 1.2.7-1221 across all four desktop builds.
- Auto-update checks now run hourly instead of daily (version remains 1.2.7-1221).

### 1.2.5-1221

- Improved the model picker, turn collapse and summary, composer, status capsules, sidebar resize and message index.
- Unified the version at 1.2.5-1221 across all four desktop builds.
- The next release will be a major update — stay tuned.

### 1.2.3-1220

- Experience polish; added jump-to-bottom and auto-follow.

### 1.2.2-1220

- Unified palette and interactions; desktop window 1080×720 with embedded web UI; fixed provider and frontend test issues; switched the license to ApacheNC-1.0.

## Docs

- [Backend reference](backend/README.md) · [Desktop build](docs/desktop.md) · [Update-site publishing](docs/update-site.md)
- [Optimization & QA](docs/optimization-report.md) · [Delivery checklist](docs/delivery-checklist.md) · [Repo audit](docs/repo-audit-100x.md) · [Real E2E](docs/e2e-real.md) · [UI QA](docs/ui-qa/final-qa-report.md)

## Known limits

- Auto-update supports only a Git source checkout; no prebuilt desktop package is available yet.
- ACP lacks audio input and client-provided `mcpServers`; compaction token counts are estimates.
- Linux ARM64 browser needs system Chromium or Playwright Chromium; the web Xiaolan is an in-page overlay and does not stay above other apps.

## Terms

Provided as-is; read the in-app agreement key points before use.

## License

[Apache 2.0 + NO CLAUDE License (ApacheNC-1.0)](LICENSE): Apache 2.0 plus Section 10 excluding Anthropic, PBC, its affiliates, agents and automated systems it operates; ordinary users and developers are unaffected. This is a modified, non-OSI license; third-party licenses are in [NOTICE](NOTICE).
