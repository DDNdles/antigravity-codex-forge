---
name: codex-forge-workflow
description: >-
  Optional multi-stage orchestration workflow (Grill-Me alignment, milestone
  staging, single-thread execution, and 10-point / 9.5 quality-gate iteration)
  built on top of the Codex Forge MCP App plugin (codex-forge_forge). Use ONLY
  when the user explicitly asks for the full multi-stage workflow, milestone
  planning with 10-point deduction scoring, 9.5/10 iterative gating, or
  "codex-forge-workflow / 锻造工作流". Runs purely in the Gemini ↔ Codex
  orchestration layer with zero extra frontend UI.
---

# Codex Forge Workflow — Multi-Stage 9.5/10 Orchestration Preset

Activate this workflow skill **only when the user explicitly requests** the full multi-stage Codex workflow (milestone planning, 10-point deduction scoring, 9.5/10 iterative quality gating, or `codex-forge-workflow` / 锻造工作流). For normal Codex subagent delegation, use the default `codex-forge` skill instead.

This workflow runs strictly in the Gemini ↔ Codex orchestration and bookkeeping layer and **adds zero extra frontend UI** (no score pills, no scoreboard drawer, no approve buttons — the side pane remains 100% identical to the native Antigravity subagent UI).

## Tools (`codex-forge_forge`)

- **`forge_create_run`** (`mode="review_preset"`): Initialize a multi-stage workflow run with explicit `stages`, `acceptance_criteria`, `target_score` (default `9.5`), and optional `git_snapshot`.
- **`forge_open_panel`**: Open the native live `aux_pane` streaming side pane for `run_id`.
- **`forge_run_stage`**: Dispatch a stage or revision round on the same persistent `thread_id`.
- **`forge_wait_stage`**: Resume waiting whenever a long turn returns `status: "running"`.
- **`forge_steer`**: Redirect (`steer`) or stop (`interrupt`) an active Codex turn mid-flight.
- **`forge_search_trace`** / **`forge_read_trace`**: Inspect specific command logs or unified diffs on demand.
- **`forge_record_review`**: Persist itemized 10-point deductions and stage pass/revise verdict (pure backend bookkeeping, renders no extra UI).

## 5-Step Workflow

1. **Intent Alignment (Grill-Me)**
   - If requirements are underspecified, ask 2–4 high-leverage clarifying questions in one compact batch (deliverables, `cwd`, sandbox level, target score override, optional `git_snapshot`). Skip immediately if requirements are already clear.
2. **Research & Stage Spec**
   - Inspect local files/toolchain directly (and use `search_web` when needed), then break the work into **2–4 independently verifiable milestone stages**, each with crisp, testable `acceptance_criteria`.
3. **Create Workflow Run & Open Panel**
   - Call **`forge_create_run(title, cwd, goal, stages, mode="review_preset", target_score=9.5, ...)`**.
   - Call **`forge_open_panel(run_id=...)`** so the user can watch Codex stream live in the native side pane.
4. **Persistent Single-Thread Stage Execution**
   - Dispatch each stage with **`forge_run_stage(run_id, stage_id, prompt, wait_sec=120)`**.
   - Every stage and every revision round reuses the exact same persistent `thread_id`.
   - Resume long turns with **`forge_wait_stage(run_id, wait_sec=120)`** until the turn completes; use **`forge_steer`** anytime mid-turn course correction or interruption is needed.
5. **Objective Verification & 10-Point Deduction Gating**
   - Never trust self-reported claims alone: inspect the deterministic **Verification Receipt** (`files_touched`, `empty_files`, `missing_files`, `failed_commands`, `suspicious_clues`), read real files/test results directly, and drill down via **`forge_search_trace`** / **`forge_read_trace`** for any red flags.
   - Start from **10.0** and list itemized `{points, location, reason}` deductions, then call **`forge_record_review(run_id, stage_id, score, deductions, verdict, note)`**:
     - If **`score < target_score`** (`verdict="revise"`): send the exact deduction items and file locations back to the same `stage_id` and `thread_id` via `forge_run_stage` for targeted revision.
     - If **`score >= target_score`** (`verdict="pass"`): the stage passes and advances to the next pending stage until all stages complete.
     - **Human early sign-off**: If the user says in chat to accept/advance a stage early, honor it immediately without blocking on 9.5/10.
