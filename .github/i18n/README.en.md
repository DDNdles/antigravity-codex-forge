<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/hero-en-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="../assets/hero-en.svg" />
  <img alt="antigravity-codex-forge" src="../assets/hero-en.svg" width="100%" />
</picture>
<p>
  <a href="../../LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="../../plugin.json"><img alt="Antigravity MCP App" src="https://img.shields.io/badge/antigravity-MCP%20App-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="../../server/run_server.py"><img alt="Protocol SEP-1865" src="https://img.shields.io/badge/protocol-SEP--1865-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="../../server/run_server.py"><img alt="Python Stdlib Only" src="https://img.shields.io/badge/python%20deps-0-3A7BE0?style=flat-square&labelColor=24292F" /></a>
</p>
<p>
  <img alt="Codex Forge" src="../../assets/logo.svg" width="22" height="22" align="absmiddle" />
  &nbsp;<strong>Antigravity · Codex Forge</strong>
</p>
<p>
  <a href="../../README.md">简体中文</a> ·
  <strong>English</strong> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.pt.md">Português</a> ·
  <a href="README.ru.md">Русский</a>
</p>
<p>
  <a href="#overview">01 Overview</a> &nbsp;&nbsp;
  <a href="#install--usage">02 Install &amp; Usage</a> &nbsp;&nbsp;
  <a href="#mcp-tools--preset">03 Tools &amp; Preset</a> &nbsp;&nbsp;
  <a href="#architecture">04 Architecture</a> &nbsp;&nbsp;
  <a href="#repository-layout">05 Repository</a>
</p>
</div>

**Run local OpenAI Codex as a native Google Antigravity subagent** via a pure SEP-1865 MCP App plugin. Connects directly to `codex app-server --stdio` and renders reasoning, shell commands, file diffs, and streaming Markdown in a **1:1 Antigravity-native right side pane (`aux_pane`)**—with persistent `thread_id` reuse, live mid-turn `turn/steer` course correction, and in-panel Codex model, reasoning-effort, and sandbox switching.

<p align="center">
  <img alt="Codex Forge side pane preview" src="../../docs/preview.svg" width="100%" />
</p>

> **Clean, zero-hack boundary**: Licensed under [MIT](../../LICENSE) with **zero host patching (no `.asar` edits, no CDP injection), a pure Python stdlib backend (0 pip dependencies), and a self-contained single-file HTML UI (0 external CDNs)**. Native subagent delegation is the default behavior; the optional multi-stage 9.5/10 workflow (`codex-forge-workflow`) lives strictly at the orchestration layer and adds zero extra UI chrome.

<img alt="01" src="../assets/route-01.svg" width="100%" />

## Overview

| Dimension | Generic Codex MCP | External Terminal | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **Execution Model** | Single blocking call, timeout-prone | Outside Antigravity context | **Native persistent Antigravity subagent** |
| **Live Streaming UI** | None until completion | Raw terminal scrollback | **1:1 Antigravity native side pane (`aux_pane`)** |
| **Thread Continuity** | Resets every call | Manual resume | **Persistent `thread_id` across follow-ups** |
| **Mid-Turn Control** | None | Ctrl+C restart | **Live `turn/steer` + `turn/interrupt`** |
| **Model & Permissions** | Edit config files manually | CLI flags | **Live popovers for registered Codex models, effort & permissions** |
| **Long Jobs & Context** | MCP timeouts / log dumps | Manual copy-paste | **`forge_wait_stage` relay + Verification Receipt + on-demand trace** |

- **Native Subagent by Default**: `forge_invoke` mirrors Antigravity's native `invoke_subagent` / `send_message`—omit `run_id` to spawn a fresh persistent Codex subagent, or pass `run_id` to continue the exact same thread. Turns complete cleanly as `completed` with no forced interviews or scoring UI.
- **Header Session Switcher & Antigravity Project Sync**: Click `Codex Forge ⌄` in the header to switch or create persistent subagent sessions without a nested sidebar; the empty home screen reads your real local Antigravity projects from `~/.gemini/config/projects/*.json` with live search and instant switching.
- **Interactive Approvals & Native Bottom Composer**:
  - **Live `on-request` Approvals**: Command and file-write approval requests under `Workspace` / `Read-only` surface an inline `Allow / Deny` card directly above the composer.
  - **Model & Hover Effort Picker**: Reads `~/.codex/config.toml`, `model_catalog_json`, and live `codex app-server` `model/list`—showing **only Codex-registered models** with a hover flyout for per-model reasoning effort (`None / Low / Medium / High / Extra High / Max / Ultra`).
  - **Permissions, Context & Themes**: Maps `Read-only`, `Workspace`, `Auto`, and `Full Access` directly to real Codex `sandbox` and `approval_policy`, provides native `+` (`@` / `/`) context insertion, and adapts cleanly to both light and dark Antigravity themes with embedded `Google Sans Flex`.
- **Deterministic Verification Receipts**: Every turn produces a compact on-disk receipt (real file sizes, empty/missing file flags, failed commands, suspicious clues) so the orchestrator stays accurate without flooding context.

<img alt="02" src="../assets/route-02.svg" width="100%" />

## Install & Usage

### Requirements

| Dependency | Requirement | Notes |
| --- | --- | --- |
| Google Antigravity | MCP App (SEP-1865) support | Auto-discovered under `~/.gemini/config/plugins/` |
| Python | `>= 3.11` (`3.13` recommended) | Pure stdlib (uses `tomllib`), **0 pip dependencies** |
| OpenAI Codex CLI | Supports `codex app-server --stdio` | Ensure `codex` / `codex.exe` is in `PATH` and configured |

### One-Command Install (Prebuilt UI Included)

The repository ships a prebuilt single-file `ui/dist/app.html`, so cloning directly into Antigravity's plugins folder works out of the box with no build step:

**Windows (PowerShell)**:

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**:

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# If your system only has `python3` (no `python` alias), switch mcp_config.json automatically:
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

Then:
1. Enable **Codex Forge** in Antigravity's **Plugins Manager** (or reload MCP servers).
2. Ask Antigravity to delegate a task to Codex, or open **`+` → Codex Forge** in the side pane to chat directly.

### Rebuild Frontend from Source (Optional)

```bash
cd ui
npm install
npm run typecheck
npm run build
```

<img alt="03" src="../assets/route-03.svg" width="100%" />

## MCP Tools & Preset

All tools are exposed under the `codex-forge_forge` plugin MCP server (alongside app-only `forge_app_*` tools hidden from the model context):

### Default Native Subagent Tools

| Tool | Purpose | Notes |
| --- | --- | --- |
| `forge_invoke` | **Primary tool**: invoke or message Codex | Omit `run_id` for a new subagent; pass `run_id` to continue the same `thread_id` |
| `forge_open_panel` | Open or refresh the live side pane | Declares the `aux_pane` entrypoint for live streaming & direct chat |
| `forge_wait_stage` | Anti-timeout continuation | Resumes waiting whenever a long turn returns `status: "running"` |
| `forge_steer` | Live mid-turn steer / interrupt | Sends `turn/steer` course corrections or `turn/interrupt` hard stops |
| `forge_search_trace` | On-demand trace search | Filters persisted events by regex/keyword, event kind, or `only_errors` |
| `forge_read_trace` | Paginated event / diff reader | Inspects full command output or unified file diffs by `event_id` / `file_path` |

### Separate Workflow Skill: `codex-forge-workflow` (Multi-Stage 9.5/10 Workflow)

The plugin ships two cleanly decoupled skills: [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) for default native Codex subagent delegation, and [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md) activated **only when you explicitly request** multi-stage milestone planning with strict 10-point deduction scoring:
- Create a milestone run with `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)`;
- Dispatch stages on the same persistent `thread_id` via `forge_run_stage` and record itemized deductions via `forge_record_review`;
- **Zero extra frontend chrome**: the preset runs strictly in the Gemini ↔ Codex protocol layer without adding any score pills, scoreboard drawers, or approval buttons to the UI.

<img alt="04" src="../assets/route-04.svg" width="100%" />

## Architecture

```text
Antigravity Main Chat (Gemini)
        │  MCP tool calls (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (Concurrent ThreadPool SEP-1865 MCP App Stdio Server)
   ├──► server/app_server_client.py ──► local codex app-server --stdio (persistent thread_id)
   ├──► server/run_manager.py       ──► Codex model registry / live config / state machine
   ├──► server/trace_store.py       ──► persisted trace + deterministic Verification Receipt
   └──► ui/dist/app.html            ──► right aux_pane 1:1 native streaming UI (60fps incremental)
```

<img alt="05" src="../assets/route-05.svg" width="100%" />

## Repository Layout

```text
antigravity-codex-forge/
├── plugin.json                      # Antigravity plugin manifest
├── mcp_config.json                  # Portable MCP App config (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Google 4-color gradient Codex 6-petal blossom icon
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # Default skill: pure native Codex subagent workflow
│   └── codex-forge-workflow/
│       └── SKILL.md                 # Optional workflow skill: multi-stage 9.5/10 orchestration preset
├── server/
│   ├── app_server_client.py         # Bidirectional codex app-server --stdio JSON-RPC client
│   ├── run_manager.py               # Persistent threads, Codex model registry, live config
│   ├── run_server.py                # Concurrent Python stdlib SEP-1865 MCP App server
│   └── trace_store.py               # Persisted traces, streaming cursor, diff store & receipts
├── ui/
│   ├── src/                         # 1:1 Antigravity native subagent UI source (TS / CSS / HTML)
│   ├── build.mjs                    # Single-file zero-CDN bundler
│   └── dist/app.html                # Prebuilt single-file MCP App bundle
├── tests/
│   └── test_forge.py                # Zero-dependency unittest suite
├── docs/                            # Vector UI previews (ZH & EN)
└── LICENSE                          # MIT License
```

Run local tests:

```bash
python -m unittest discover -s tests -v
```
