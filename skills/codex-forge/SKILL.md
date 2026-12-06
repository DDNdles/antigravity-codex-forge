---
name: codex-forge
description: >-
  Run local Codex as a native Antigravity subagent via the Codex Forge MCP App
  plugin (codex-forge_forge), with 1:1 live streaming UI, persistent thread_id
  reuse, anti-timeout wait continuation, mid-turn steer/interrupt, objective
  verification receipts, and on-demand trace inspection. Also includes an
  optional multi-stage 10-point deduction review preset (9.5/10 gate) when the
  user explicitly requests strict milestone scoring.
---

# Codex Forge — Native Codex Subagent (Default) + Optional Review Preset

The underlying plugin exposes local `codex.exe app-server --stdio` as a **native Antigravity subagent** with a 1:1 Antigravity live streaming side pane (`aux_pane` + inline status cards).

**Default behavior is pure Antigravity native subagent delegation.**
Only switch to the **Optional Preset: Multi-Stage 9.5/10 Review Workflow (`review_preset`)** below when the user explicitly asks for multi-stage milestone planning, 10-point deduction scoring, or strict 9.5/10 iterative gating.

All MCP tools live on the plugin server `codex-forge_forge`:
- **Default native subagent tools**: `forge_invoke`, `forge_open_panel`, `forge_wait_stage`, `forge_steer`, `forge_search_trace`, `forge_read_trace`
- **Optional review preset tools**: `forge_create_run` (`mode="review_preset"`), `forge_run_stage`, `forge_record_review`

---

## Default Mode · Native Antigravity Subagent

Use Codex the exact same way you use Antigravity's native subagents (`invoke_subagent` / `send_message`):

1. **Invoke a Codex subagent directly**:
   - Call **`forge_invoke(prompt, cwd, title)`** (optionally passing `model`, `reasoning_effort`, `sandbox`, or `approval_policy`; omit them to inherit the user's `~/.codex/config.toml` or panel settings).
   - Call **`forge_open_panel(run_id=...)`** so the user can watch Codex's thinking, commands, file edits, and streaming output live in the side pane (`aux_pane`).
2. **Continue the same subagent (persistent `thread_id`)**:
   - For follow-up work on the same task, pass the existing `run_id` to **`forge_invoke(run_id=..., prompt=...)`** — never spawn a fresh subagent and lose context when continuing the same work.
3. **Long-running turns & live steering**:
   - If `forge_invoke` returns `status: "running"` after `wait_sec` (default `120`), call **`forge_wait_stage(run_id, wait_sec=120)`** until `status: "completed"`. Never treat `running` as an error.
   - To redirect or stop Codex mid-turn, call **`forge_steer(run_id, action="steer", message="...")`** or `action="interrupt"`.
4. **Verify concisely**:
   - Read the compact **Verification Receipt** returned by `forge_invoke` / `forge_wait_stage` (`files_touched`, `failed_commands`, `suspicious_clues`, `codex_reply_excerpt`).
   - Drill down with **`forge_search_trace`** / **`forge_read_trace`** only when you need to inspect a specific command output or file diff.
   - **Do NOT** run Grill-Me interviews, split into mandatory stages, or call `forge_record_review` in default subagent mode.

---

## Optional Preset · `review_preset` (Multi-Stage 9.5/10 Deduction Workflow)

Activate this preset **only when the user explicitly requests** strict multi-stage milestone planning, 10-point deduction review, 9.5/10 quality gating, or "review preset / 锻造评审模式".
This preset runs purely in the Gemini ↔ Codex orchestration layer and **adds zero extra frontend UI** (no score pills, no scoreboard drawer, no approve buttons — the side pane stays 100% identical to the native Antigravity subagent UI):

1. **Intent Alignment (Grill-Me)**: If requirements are underspecified, ask 2–4 high-leverage clarifying questions in one compact batch (deliverables, `cwd`, sandbox level, target score override, optional `git_snapshot`). Skip if already clear.
2. **Research & Stage Spec**: Research best practices (`search_web` if needed), inspect local files/toolchain directly, and break the work into 2–4 independently verifiable milestone stages with crisp `acceptance_criteria`.
3. **Create Review Run & Open Panel**:
   - Call **`forge_create_run(title, cwd, goal, stages, mode="review_preset", target_score=9.5, ...)`**.
   - Call **`forge_open_panel(run_id=...)`** to open the native live subagent side pane.
4. **Persistent Stage Execution**:
   - Dispatch each stage with **`forge_run_stage(run_id, stage_id, prompt, wait_sec=120)`** (reusing one persistent `thread_id` across all stages and revision rounds; resume long turns with `forge_wait_stage`).
5. **Objective Verification & 10-Point Deduction Scoring**:
   - Inspect the deterministic Verification Receipt, read real files/outputs directly, and use `forge_search_trace` / `forge_read_trace` on demand for any red flags.
   - Score from **10.0** with itemized `{points, location, reason}` deductions and call **`forge_record_review(run_id, stage_id, score, deductions, verdict, note)`** (pure bookkeeping, no extra UI).
   - If the user says to advance/accept early in chat, respect that immediately; if `score < target_score`, send exact deductions back to the same `stage_id` and `thread_id` via `forge_run_stage`; if `score >= target_score`, advance to the next stage until all stages pass.
