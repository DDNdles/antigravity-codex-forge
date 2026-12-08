---
name: codex-forge
description: >-
  Delegate coding tasks to local Codex as a persistent native Antigravity
  subagent via codex-forge_forge, with live side-pane streaming, mid-turn steer,
  and trace inspection. Use for normal Codex subagent tasks; use
  codex-forge-workflow only when multi-stage 9.5/10 gating is explicitly
  requested.
---

# Codex Forge — Native Codex Subagent

Use local `codex app-server --stdio` through the `codex-forge_forge` MCP App server the exact same way you use Antigravity's native subagents (`invoke_subagent` / `send_message`): **instant background launch, zero wait-polling loops, reactive host wakeup on completion**, plus a 1:1 Antigravity live streaming side pane (`aux_pane` + inline status cards).

## Tools (`codex-forge_forge`)

- **`forge_invoke`**: Primary entrypoint. Launches Codex asynchronously in the background (<20ms) and returns `run_id` plus `wait_command`. Omit `run_id` to launch a fresh persistent Codex subagent; pass an existing `run_id` to send a follow-up message on the same `thread_id` (like `send_message`). Supports Antigravity-style `workspace` isolation: `"inherit"` (default), `"share"` (git worktree sharing parent repo storage), or `"branch"` (fully isolated clone on branch `codex-forge/<run_id>`).
- **`forge_open_panel`**: Open or refresh the live `aux_pane` streaming side pane for `run_id`.
- **`forge_steer`**: Send live mid-turn `steer` course corrections or `interrupt` to stop Codex immediately.
- **`forge_workspace`**: Inspect (`status`), view net diff (`diff`), integrate edits back to the parent workspace (`apply`), or delete (`cleanup`) an isolated `share`/`branch` workspace.
- **`forge_search_trace`** / **`forge_read_trace`**: Search or paginate persisted command outputs and unified file diffs on demand.

## Standard Subagent Workflow (Reactive Background Wakeup)

0. **Respect Trigger Mode**:
   - Check the active `Codex Forge Subagent Trigger Policy` rule (and tool schema). In **`auto`** mode (`模型可自行触发`), you may delegate suitable coding tasks proactively; in **`manual`** mode (`必须用户命令触发`), **never** invoke Codex on your own — only invoke when the user explicitly commands or asks to use Codex, and pass `user_requested=true`.

1. **Launch Codex asynchronously**:
   - Call **`forge_invoke(prompt, cwd, title, conversation_id)`**. Always pass your current `Conversation ID` from `<user_information>` as `conversation_id` so the Codex subagent is strictly scoped to this conversation (invisible/unopenable in other conversations and auto-archived when this conversation is archived). Omit `model`, `reasoning_effort`, `sandbox`, and `approval_policy` unless the user specifies overrides so the subagent inherits `~/.codex/config.toml` or live panel settings.
   - `forge_invoke` returns immediately with `run_id` and `wait_command` (no blocking).
2. **Open live side pane & hand off wakeup to the host**:
   - Call **`forge_open_panel(run_id=..., conversation_id=...)`** so the user can watch Codex's reasoning, shell commands, file edits, and streaming output live in the side pane.
   - In the same turn, call **`run_command(CommandLine=wait_command, WaitMsBeforeAsync=10000, toolSummary="Wait for Codex subagent")`** (leave `IsDaemon=false`).
   - If Codex finishes within 10s, `run_command` returns the Verification Receipt immediately. Otherwise it runs silently in the background — **end your turn (or do independent parallel work)** and wait for Antigravity to wake you up automatically with the complete Verification Receipt. **Never poll, sleep, or call wait tools in a loop.**
3. **Continue on the same `thread_id` or steer mid-flight**:
   - For follow-up work on the same task, always pass the existing `run_id` to **`forge_invoke(run_id=..., prompt=...)`** rather than spawning a fresh subagent, then run the new `wait_command` the same way.
   - To redirect or stop an active turn, call **`forge_steer(run_id, action="steer", message="...")`** or `action="interrupt"`.
4. **Verify concisely**:
   - Inspect the deterministic **Verification Receipt** delivered when the background waiter finishes (`files_touched`, `failed_commands`, `suspicious_clues`, `codex_reply_excerpt`).
   - Only call **`forge_search_trace`** / **`forge_read_trace`** when you need to inspect a specific failing command output or file diff.
   - Stay in pure native subagent mode: do **not** run Grill-Me interviews, force multi-stage splits, or call `forge_record_review` here. (Only use the separate `codex-forge-workflow` skill if the user explicitly asks for the full multi-stage 10-point deduction workflow.)

## Execution Efficiency & Scope Discipline

High-latency/high-reasoning Codex sessions slow down dramatically when prompts invite dozens of serial shell round-trips or bloated test suites. Always apply these guardrails when briefing Codex:

- **Right-size `reasoning_effort`**: Inherit `high` for complex architecture or hard debugging; pass `reasoning_effort="medium"` for scaffolding, UI/CSS tweaks, docs, or straightforward edits. Reserve `xhigh`/`max` strictly for explicit user requests.
- **Cap test scope explicitly (anti-over-testing)**: Never leave testing open-ended ("write comprehensive tests"). For scaffolding/foundation tasks, either skip tests until the verification step or cap at **3–8 focused smoke tests** covering only the core contract — explicitly forbid exhaustive edge-case matrices, per-locale loops, or >15 tests unless the user asked for full test coverage.
- **Minimize serial tool round-trips**: Instruct Codex to **batch read-only inspections** (inspect multiple reference files/patterns in 1–2 commands rather than 20+ single-file reads/greps), finish cohesive file edits before running typecheck/tests once at the end, and **skip `web_search`** unless external live docs are strictly required.
- **Use `HARD STOP` boundaries, not soft hints**: Avoid vague phrasing like *"feel free to..."* or *"unless a quick check is needed"*. When build, `npm install`, or tests belong to a later step, state explicitly: `HARD STOP: Do NOT install/symlink dependencies, do NOT run build/test/pack, and do NOT modify files outside the listed scope.`
