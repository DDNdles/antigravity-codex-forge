---
name: codex-forge-workflow
description: >-
  Multi-stage Codex orchestration preset with milestone staging and 9.5/10
  deduction gating over codex-forge_forge. Use ONLY when explicitly asked for
  multi-stage milestone review, 9.5/10 scoring, or codex-forge-workflow /
  锻造工作流.
---

# Codex Forge Workflow — Multi-Stage Orchestration Preset

Activate this skill **only when the user explicitly requests** multi-stage orchestration (`codex-forge-workflow` / 锻造工作流 / 9.5/10 scoring). For normal Codex subagent delegation, use the default `codex-forge` skill.

This preset runs purely in the Gemini ↔ Codex orchestration layer and **adds zero extra frontend UI** (the side pane remains 100% identical to the native Antigravity subagent UI).

> **Single-Pass Fast Path ("不用评分 / 一轮出")**: If the user explicitly says to skip scoring or run single-pass stages, **do NOT call `forge_create_run` or `forge_record_review`** (zero wasted bookkeeping turns!). Simply plan the 2–4 milestones in Gemini (`update_steps`) and dispatch each phase via **`forge_invoke(run_id=..., prompt=..., reasoning_effort="medium"|"high")`** + `wait_command` on the same persistent `thread_id`.

## Tools (`codex-forge_forge`)

- **`forge_create_run`** (`mode="review_preset"`): Initialize a scored multi-stage run with explicit `stages`, `acceptance_criteria`, `target_score` (default `9.5`), and optional `git_snapshot`.
- **`forge_open_panel`**: Open the native live `aux_pane` streaming side pane for `run_id`.
- **`forge_invoke`**: Unified stage & revision dispatcher (`run_id`, `stage_id`, `prompt`, `reasoning_effort`, optional `parent_steps`) on the exact same persistent `thread_id`. Returns `transcript_path` and `wait_command` immediately (<20ms).
- **`forge_steer`**: Redirect (`steer`) or stop (`interrupt`) an active Codex turn mid-flight.
- **`forge_record_review`**: Persist itemized 10-point deductions and `pass`/`revise` verdict (ONLY in scored mode — skip completely when scoring is disabled).

## 5-Step Workflow (Gemini Plans → Codex Executes Fast)

1. **Intent Alignment (Compact Grill-Me)**
   - If requirements are underspecified, ask 2–4 high-leverage questions in one compact batch (deliverables, layout/UX details, non-goals, `cwd`, target score). Skip immediately if already clear.
2. **Gemini Research & Lean Stage Spec**
   - Inspect reference files/APIs once in Gemini and split work into **2–4 crisp milestones**. Record exact file paths, API signatures, and **explicit non-goals** (no unrequested settings pages, slash commands, or defensive fallbacks) so Codex never has to re-explore or guess.
3. **Create Run (Scored Mode Only) & Open Panel**
   - In scored mode, call **`forge_create_run(title, cwd, goal, stages, mode="review_preset", target_score=9.5, conversation_id=...)`**.
   - Launch Stage 1 with **`forge_invoke(run_id, stage_id="stage-1", prompt, conversation_id, parent_steps="0-N", reasoning_effort=...)`** (passes parent research steps directly!).
   - Call **`forge_open_panel(run_id, conversation_id)`** and **`run_command(CommandLine=wait_command, WaitMsBeforeAsync=10000, NotificationTimeoutSeconds=300, toolSummary="Wait for Codex stage")`** in parallel, then **end your turn**.
4. **Persistent Single-Thread Stage Execution (Zero Polling)**
   - Antigravity wakes you automatically with the compact Verification Receipt (`files_touched`, `failed_commands`, `suspicious_clues`, `step_range`, `transcript_path`).
   - Every stage and revision round reuses the exact same `run_id` and `thread_id` via **`forge_invoke(run_id=..., stage_id=..., prompt=..., reasoning_effort=...)`**.
   - Use **`forge_steer`** mid-turn if live progress shows Codex drifting or stalling.
5. **Objective Verification & Native `step x~xxx` Inspection**
   - Verify via the deterministic **Verification Receipt**, read key edited files directly, and inspect any Codex step range **`X..Y`** via native **`read_file(Path=transcript_path, StartLine=X, EndLine=Y)`** (reading the matching line in `events.jsonl` or `diffs/` only when `truncated_fields` is present).
   - In scored mode, start from **10.0**, list itemized `{points, location, reason}` deductions, and call **`forge_record_review(run_id, stage_id, score, deductions, verdict, note)`**:
     - If `score < target_score` (`verdict="revise"`): send the exact deduction list back via `forge_invoke(run_id, stage_id, prompt=...)` in the same turn.
     - If `score >= target_score` (`verdict="pass"`): dispatch the next stage immediately via `forge_invoke` in the same turn!
     - **Human early sign-off**: If the user accepts/advances early, honor it immediately without blocking on 9.5/10.

## Anti-Bloat & Speed Guardrails

- **Match `reasoning_effort` per stage**: Always pass `reasoning_effort="medium"` on scaffold, UI/CSS, i18n, packaging, and docs/SVG stages; use `"high"` ONLY on core logic/architecture or hard debugging stages. Never use `xhigh`/`max` unless explicitly requested.
- **No Duplicate Research / No Local `web_search`**: Hand off Gemini's findings via concrete contracts + `parent_steps`; explicitly forbid `web_search` for local/workspace frameworks and instruct Codex to batch read-only inspections into 1–2 commands.
- **Strict Minimalism (YAGNI)**: Explicitly ban unrequested settings pages, slash commands, or defensive fallback chains.
- **Cap Tests Explicitly**: Defer full test runs to the verification stage or cap early-stage tests at **≤5–8 focused smoke tests**. Never deduct points for lean, focused test suites when required behaviors are genuinely verified.
- **Enforce `HARD STOP` Stage Isolation**: State explicitly: `HARD STOP: Do NOT install/symlink node_modules, do NOT run build/test/pack, and do NOT run web_search in this stage.`
