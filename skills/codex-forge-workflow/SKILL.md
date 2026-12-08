---
name: codex-forge-workflow
description: >-
  Multi-stage Codex orchestration preset with milestone staging and 9.5/10
  deduction gating over codex-forge_forge. Use ONLY when explicitly asked for
  multi-stage milestone review, 9.5/10 scoring, or codex-forge-workflow /
  锻造工作流.
---

# Codex Forge Workflow — Multi-Stage 9.5/10 Orchestration Preset

Activate this workflow skill **only when the user explicitly requests** the full multi-stage Codex workflow (milestone planning, 10-point deduction scoring, 9.5/10 iterative quality gating, or `codex-forge-workflow` / 锻造工作流). For normal Codex subagent delegation, use the default `codex-forge` skill instead.

This workflow runs strictly in the Gemini ↔ Codex orchestration and bookkeeping layer and **adds zero extra frontend UI** (no score pills, no scoreboard drawer, no approve buttons — the side pane remains 100% identical to the native Antigravity subagent UI).

## Tools (`codex-forge_forge`)

- **`forge_create_run`** (`mode="review_preset"`): Initialize a multi-stage workflow run with explicit `stages`, `acceptance_criteria`, `target_score` (default `9.5`), and optional `git_snapshot`.
- **`forge_open_panel`**: Open the native live `aux_pane` streaming side pane for `run_id`.
- **`forge_run_stage`**: Dispatch a stage or revision round asynchronously on the same persistent `thread_id`; returns immediately with `wait_command`.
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
4. **Persistent Single-Thread Stage Execution (Reactive Background Wakeup)**
   - Dispatch each stage with **`forge_run_stage(run_id, stage_id, prompt)`** — returns immediately with `wait_command`.
   - Run **`run_command(CommandLine=wait_command, WaitMsBeforeAsync=10000, toolSummary="Wait for Codex stage")`** (leave `IsDaemon=false`), then **end your turn** and let Antigravity wake you automatically with the full Verification Receipt when Codex finishes. Never poll or sleep.
   - Every stage and every revision round reuses the exact same persistent `thread_id`; use **`forge_steer`** anytime mid-turn course correction or interruption is needed.
5. **Objective Verification & 10-Point Deduction Gating**
   - Never trust self-reported claims alone: inspect the deterministic **Verification Receipt** (`files_touched`, `empty_files`, `missing_files`, `failed_commands`, `suspicious_clues`), read real files/test results directly, and drill down via **`forge_search_trace`** / **`forge_read_trace`** for any red flags.
   - Start from **10.0** and list itemized `{points, location, reason}` deductions, then call **`forge_record_review(run_id, stage_id, score, deductions, verdict, note)`**:
     - If **`score < target_score`** (`verdict="revise"`): send the exact deduction items and file locations back to the same `stage_id` and `thread_id` via `forge_run_stage` + `run_command(wait_command)` for targeted revision.
     - If **`score >= target_score`** (`verdict="pass"`): the stage passes and advances to the next pending stage until all stages complete.
     - **Human early sign-off**: If the user says in chat to accept/advance a stage early, honor it immediately without blocking on 9.5/10.

## Execution Efficiency & Anti-Bloat Guardrails

Strict 9.5/10 gating can trigger defensive over-engineering in Codex (dozens of redundant tests, repeated early builds, and 50+ serial inspection commands). Enforce these rules across every stage:

- **Match `reasoning_effort` to the stage**: Pass `reasoning_effort="medium"` for scaffold, boilerplate, locale/UI wiring, packaging, and docs stages; use `"high"` for core architecture/logic or tricky debugging stages. Never default to `xhigh`/`max` unless the user explicitly asks for it.
- **Prevent test bloat**: Do **not** demand large unit-test suites during early scaffold/foundation stages. Either defer tests to the dedicated verification stage or cap early-stage tests at **≤5–8 focused smoke tests** covering core contracts only (explicitly forbid exhaustive edge-case matrices or per-locale loops unless requested).
- **Enforce `HARD STOP` stage isolation**: Never write soft escape hatches like *"feel free to..."* or *"unless a quick check is needed"*. When `npm install`, `typecheck`, `vitest`, or `build` belong to a later stage, include: `HARD STOP: Do NOT install or symlink node_modules, do NOT run build/test/pack, and do NOT run web_search in this stage.`
- **Batch inspections to cut LLM round-trips**: Remind Codex in every stage brief to batch reference file reads/greps into 1–2 commands and run verification checks once after completing the stage's edits rather than after every individual file.
- **Grade pragmatically**: Deduct points only for real functional, contract, security, or verification defects — **never** deduct for lean, focused test suites when the required behaviors are genuinely verified.
