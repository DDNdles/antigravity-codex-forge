---
name: codex-forge
description: >-
  Delegate coding tasks to local Codex as a persistent native Antigravity
  subagent via codex-forge_forge, with live side-pane streaming, native
  step-range transcript reading (step x~xxx), parent context handoff, and
  mid-turn steer. Use for normal Codex subagent tasks; use codex-forge-workflow
  only when multi-stage 9.5/10 scoring is explicitly requested.
---

# Codex Forge — Native Codex Subagent

Use local `codex app-server --stdio` through `codex-forge_forge` the exact same way you use Antigravity's native subagents (`invoke_subagent` / `send_message`): **Gemini plans & researches → Codex executes fast in the background → reactive host wakeup → native `read_file` on `transcript.jsonl` (`step x~xxx`)**.

## Tools (`codex-forge_forge`)

- **`forge_invoke`** *(primary)*: Launches a fresh persistent Codex subagent (omit `run_id`), forks an existing session (`fork_from_run_id`), or sends a follow-up / stage message on the same persistent `thread_id` (pass `run_id`; if a turn is already running, auto-routes via live `turn/steer` so prompts are never dropped). Supports `role` (`"builder"` | `"explorer"` | `"reviewer"`, with read-only + `medium` defaults for explorer/reviewer), `workspace` (`"inherit"` | `"share"` | `"branch"`), non-sticky per-turn `reasoning_effort`, `images` (`localImage` paths), and `parent_steps` (e.g. `"0-85"` or `"recent"`). Returns `run_id`, `transcript_path`, and `wait_command` immediately (<20ms).
- **`forge_open_panel`**: Open or refresh the live `aux_pane` streaming side pane for `run_id`.
- **`forge_steer`**: Control Codex turns (`steer`, `interrupt`), proactively compact context (`compact`), or list subagents in the current conversation (`list`).
- **`forge_workspace`**: Inspect (`status`), view net diff (`diff`), integrate edits back (`apply`, UTF-8 safe), or delete (`cleanup`) an isolated `share`/`branch` workspace.

## Standard Subagent Workflow (Minimum Round-Trips)

0. **Respect Trigger Mode**:
   - Check the active `Codex Forge Subagent Trigger Policy` rule. In **`auto`** mode, you may delegate proactively; in **`manual`** mode (`必须用户命令触发`), **never** invoke Codex on your own — only invoke when explicitly asked by the user and pass `user_requested=true`.

1. **Plan & Research in Gemini First (Zero Duplicate Exploration)**:
   - Clarify user intent, inspect key reference files/APIs once in Gemini, and distill exact file paths, layout/API contracts, and strict non-goals.
   - **Never** dump "go inspect 15 reference files first" onto Codex after Gemini already read them. Pass concrete specs + optional `parent_steps="0-N"` (or `"recent"`) so Codex starts editing immediately.

2. **Launch Codex & Hand Off Wakeup in 2 Fast Steps**:
   - Call **`forge_invoke(prompt, cwd, title, conversation_id, reasoning_effort="medium"|"high", parent_steps=...)`** (always pass your current `Conversation ID` from `<user_information>`).
   - In the next turn, call **`forge_open_panel(run_id, conversation_id)`** (only on first launch; follow-ups auto-focus!) and **`run_command(CommandLine=wait_command, WaitMsBeforeAsync=10000, NotificationTimeoutSeconds=300, toolSummary="Wait for Codex subagent")`** in parallel.
   - If Codex finishes within 10s, you get the compact Verification Receipt immediately. Otherwise **end your turn immediately** — Antigravity wakes you automatically on completion (and `wait_run.py` streams live `[step K · Ns]` progress lines if `NotificationTimeoutSeconds` fires). **Never poll or sleep.**

3. **Continue on the Same `thread_id` or Steer Mid-Flight**:
   - For follow-ups or next phases on the same task, pass the existing `run_id` to **`forge_invoke(run_id=..., prompt=...)`** — never spawn a duplicate run.
   - If live progress shows Codex drifting, over-testing, or running `web_search` unnecessarily, call **`forge_steer(run_id, action="steer", message="...")`** immediately!

4. **Verify via Compact Receipt & Native `step x~xxx` Reading**:
   - Inspect the deterministic **Verification Receipt** (`files_touched`, `failed_commands`, `suspicious_clues`, `codex_reply_excerpt`, `step_range`, `transcript_path`).
   - Need to inspect what Codex did in steps `X..Y`? Use native **`read_file(Path=transcript_path, StartLine=X, EndLine=Y)`** — 1 compact JSON line per step (`step 1..N`), identical to Antigravity native subagents! Only read the matching single line in `events.jsonl` or `diffs/` when `truncated_fields` is present.
   - Stay in pure native subagent mode: do **not** call `forge_create_run` or `forge_record_review` here.

## Fast, Minimal Codex Execution Guardrails

Slow, bloated Codex turns almost always come from over-scoping, `high` reasoning on routine work, or unrequested defensive engineering. Enforce these in every brief:

- **Right-size `reasoning_effort`**: Pass `reasoning_effort="medium"` by default for scaffolding, UI/CSS, i18n, docs, packaging, and straightforward edits. Use `"high"` ONLY for complex core architecture or hard debugging. Never use `xhigh`/`max` unless explicitly requested.
- **Strict Minimalism (YAGNI)**: Build **ONLY** what the user explicitly requested. Explicitly forbid unrequested settings pages, extra slash commands, defensive fallback chains, or speculative abstractions.
- **Zero Duplicate Exploration & No Useless `web_search`**: Give Codex the exact file paths and interface signatures Gemini already verified. Explicitly state: *"Do NOT run `web_search` for local/workspace frameworks and batch any read-only checks into 1–2 commands."*
- **Cap Tests Explicitly**: Never write "write comprehensive tests". For scaffolding/foundation tasks, skip tests until the verification step or cap at **3–8 focused smoke tests** covering the core contract only (no exhaustive matrices or per-locale loops).
- **Use `HARD STOP` Boundaries**: Replace soft hints (*"unless a quick check is needed"*) with explicit `HARD STOP: Do NOT install dependencies, do NOT run build/test/pack, and do NOT modify files outside the listed scope.`
