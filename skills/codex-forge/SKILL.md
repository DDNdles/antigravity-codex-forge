---
name: codex-forge
description: >-
  Run local Codex as a native Antigravity subagent via the Codex Forge MCP App
  plugin (codex-forge_forge), with 1:1 live streaming UI, persistent thread_id
  reuse, anti-timeout wait continuation, mid-turn steer/interrupt, objective
  verification receipts, and on-demand trace inspection. Use this for normal
  Codex subagent delegation; for the full multi-stage workflow with 10-point
  deduction gating, use the separate `codex-forge-workflow` skill instead.
---

# Codex Forge — Native Codex Subagent

Use local `codex app-server --stdio` through the `codex-forge_forge` MCP App server the exact same way you use Antigravity's native subagents (`invoke_subagent` / `send_message`), with a 1:1 Antigravity live streaming side pane (`aux_pane` + inline status cards).

## Tools (`codex-forge_forge`)

- **`forge_invoke`**: Primary entrypoint. Omit `run_id` to launch a new persistent Codex subagent; pass an existing `run_id` to send a follow-up message on the same `thread_id`.
- **`forge_open_panel`**: Open or refresh the live `aux_pane` streaming side pane for `run_id`.
- **`forge_wait_stage`**: Resume waiting when a long-running turn returns `status: "running"`.
- **`forge_steer`**: Send live mid-turn `steer` course corrections or `interrupt` to stop Codex immediately.
- **`forge_search_trace`** / **`forge_read_trace`**: Search or paginate persisted command outputs and unified file diffs on demand.

## Standard Subagent Workflow

1. **Delegate directly**:
   - Call **`forge_invoke(prompt, cwd, title)`**. Omit `model`, `reasoning_effort`, `sandbox`, and `approval_policy` unless the user specifies overrides so the subagent inherits `~/.codex/config.toml` or live panel settings.
   - Call **`forge_open_panel(run_id=...)`** so the user can watch Codex's reasoning, shell commands, file edits, and streaming output live in the side pane.
2. **Continue on the same `thread_id`**:
   - For follow-up work on the same task, always pass the existing `run_id` to **`forge_invoke(run_id=..., prompt=...)`** rather than spawning a fresh subagent.
3. **Handle long turns & mid-turn control**:
   - If `forge_invoke` returns `status: "running"` after `wait_sec` (default `120`), keep calling **`forge_wait_stage(run_id, wait_sec=120)`** until `status: "completed"`. Never treat `running` as an error.
   - To redirect or stop an active turn, call **`forge_steer(run_id, action="steer", message="...")`** or `action="interrupt"`.
4. **Verify concisely**:
   - Inspect the deterministic **Verification Receipt** returned by `forge_invoke` / `forge_wait_stage` (`files_touched`, `failed_commands`, `suspicious_clues`, `codex_reply_excerpt`).
   - Only call **`forge_search_trace`** / **`forge_read_trace`** when you need to inspect a specific failing command output or file diff.
   - Stay in pure native subagent mode: do **not** run Grill-Me interviews, force multi-stage splits, or call `forge_record_review` here. (Only use the separate `codex-forge-workflow` skill if the user explicitly asks for the full multi-stage 10-point deduction workflow.)
