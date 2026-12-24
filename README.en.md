# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness mascot" />
</p>

A lightweight, local-first agent runtime.

Current version: **1.3.2-1224**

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

## Changelog

### 1.3.2-1224

- Fixed 95 known issues and improved the user experience. 🎄❤️
- Hardened approvals, Shell, file/credential access and desktop startup identity checks, and improved ACP, updater and frontend state handling.
- Improved runtime projection, context compaction, caching and schedule/queue management, with added coverage for evaluation, E2E scripts and regression tests.
- macOS arm64 packages are not included in this release; Linux, Windows and macOS x64 are published.

[View release history](历史更新日志.md)

## Docs

- [Backend reference](backend/README.md) · [Update-site publishing](docs/update-site.md)
- [Optimization & QA](docs/optimization-report.md) · [Delivery checklist](docs/delivery-checklist.md) · [Repo audit](docs/repo-audit-100x.md) · [Real E2E](docs/e2e-real.md) · [UI QA](docs/ui-qa/final-qa-report.md)

## Known limits

- Auto-update supports only a Git source checkout; no prebuilt desktop package is available yet.
- ACP lacks audio input and client-provided `mcpServers`; compaction token counts are estimates.
- Linux ARM64 browser needs system Chromium or Playwright Chromium; the web Xiaolan is an in-page overlay and does not stay above other apps.

## Terms

Provided as-is; read the in-app agreement key points before use.

## License

[Apache 2.0 + NO CLAUDE License (ApacheNC-1.0)](LICENSE): Apache 2.0 plus Section 10 excluding Anthropic, PBC, its affiliates, agents and automated systems it operates; ordinary users and developers are unaffected. This is a modified, non-OSI license; third-party licenses are in [NOTICE](NOTICE).
