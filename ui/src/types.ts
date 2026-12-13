export interface Deduction {
  points: number;
  location?: string;
  reason: string;
}

export interface ReviewEntry {
  round: number;
  score: number;
  target_score: number;
  verdict: "pass" | "revise" | string;
  deductions: Deduction[];
  note?: string;
  best_git_ref?: string | null;
  timestamp?: string;
  ts_ms?: number;
}

export interface StageMeta {
  stage_id: string;
  title: string;
  acceptance_criteria?: string;
  status: "pending" | "running" | "awaiting_review" | "passed" | "user_approved" | string;
  current_round: number;
  best_score: number | null;
  latest_score: number | null;
  best_git_ref?: string | null;
  reviews: ReviewEntry[];
}

export interface TokenUsage {
  input_tokens?: number;
  output_tokens?: number;
  cached_input_tokens?: number;
  reasoning_tokens?: number;
  total_tokens?: number;
  context_used_tokens?: number;
  context_window?: number | null;
  source?: "last" | "total" | "direct" | string;
  cumulative_input_tokens?: number;
  cumulative_output_tokens?: number;
  cumulative_cached_input_tokens?: number;
  cumulative_reasoning_tokens?: number;
  cumulative_total_tokens?: number;
}

export interface PlanStep {
  step: string;
  status: string;
}

export interface CodexReasoningEffortOption {
  effort: string;
  description?: string;
}

export interface CodexRegisteredModel {
  id: string;
  display_name: string;
  provider_tag?: string;
  family?: "openai" | "other" | string;
  description?: string;
  is_default?: boolean;
  default_reasoning_effort?: string;
  supported_reasoning_efforts: CodexReasoningEffortOption[];
}

export interface CodexDefaults {
  model: string;
  reasoning_effort: string;
  sandbox: string;
  approval_policy: string;
  model_provider?: string;
  source?: string;
}

export interface CodexRateLimitWindow {
  slot: "primary" | "secondary" | string;
  label: string;
  used_percent: number;
  remaining_percent: number;
  window_duration_mins?: number | null;
  resets_at?: number | null;
}

export interface CodexCreditsSnapshot {
  has_credits: boolean;
  unlimited: boolean;
  balance?: string | null;
}

export interface CodexIndividualLimit {
  used: string;
  limit: string;
  remaining_percent: number;
  resets_at?: number | null;
}

export interface CodexUsageBucket {
  limit_id: string;
  limit_name: string;
  plan_type?: string | null;
  windows: CodexRateLimitWindow[];
  credits?: CodexCreditsSnapshot | null;
  individual_limit?: CodexIndividualLimit | null;
  rate_limit_reached_type?: string | null;
  spend_control_reached?: boolean | null;
}

export interface CodexUsage {
  available: boolean;
  plan_type?: string | null;
  plan_label?: string;
  email?: string | null;
  workspace_name?: string | null;
  ordinary_usage_allowed?: boolean | null;
  buckets: CodexUsageBucket[];
  fetched_at_ms?: number;
}

export interface RunMeta {
  run_id: string;
  conversation_id?: string;
  archived?: boolean;
  archived_at?: string | null;
  mode?: "subagent" | "review_preset" | string;
  title: string;
  cwd: string;
  workspace_mode?: "inherit" | "share" | "branch" | string;
  workspace_backend?: string;
  workspace_parent_cwd?: string;
  workspace_root?: string;
  workspace_branch?: string;
  workspace_cleaned?: boolean;
  goal: string;
  target_score: number;
  sandbox: string;
  approval_policy?: string | null;
  model?: string | null;
  reasoning_effort?: string | null;
  git_snapshot?: boolean;
  thread_id?: string | null;
  status: "created" | "running" | "awaiting_review" | "completed" | "interrupted" | "failed" | string;
  active_stage_id?: string | null;
  active_round: number;
  active_turn_id?: string | null;
  active_focus: string;
  turn_started_at_ms?: number | null;
  plan_steps?: PlanStep[];
  token_usage?: TokenUsage;
  steer_deliveries?: Record<string, "pending" | "delivered" | "dropped" | string>;
  stages: StageMeta[];
  created_at?: string;
  updated_at?: string;
  updated_at_ms?: number;
}

export interface RunSummary {
  run_id: string;
  conversation_id?: string;
  archived?: boolean;
  title: string;
  cwd: string;
  status: string;
  active_stage_id?: string | null;
  active_round: number;
  active_focus: string;
  target_score: number;
  stages_total: number;
  stages_done: number;
  latest_score: number | null;
  thread_id?: string | null;
  updated_at?: string;
  updated_at_ms?: number;
}

export interface TraceEvent {
  seq: number;
  event_id: string;
  ts_ms: number;
  stage_id?: string | null;
  round: number;
  turn_id?: string | null;
  item_id?: string | null;
  kind:
    | "stage_prompt"
    | "reasoning"
    | "command"
    | "file_change"
    | "mcp_tool"
    | "web_search"
    | "plan"
    | "compaction"
    | "message"
    | "steer"
    | "interrupt"
    | "approval"
    | "error"
    | "receipt"
    | "review"
    | "user_approve"
    | string;
  status: string;
  summary: string;
  payload: Record<string, any>;
}

export interface LiveItem {
  item_id: string;
  stage_id?: string | null;
  round: number;
  turn_id?: string | null;
  kind: string;
  status: string;
  summary: string;
  started_at_ms: number;
  updated_at_ms: number;
  payload: Record<string, any>;
}

export interface AntigravityProject {
  id: string;
  name: string;
  cwd: string;
}

export interface PendingApproval {
  approval_id: string;
  run_id: string;
  method: string;
  kind: "command" | "file_change" | "permissions" | string;
  title: string;
  detail: string;
  created_at_ms: number;
}

export type SubagentTriggerMode = "auto" | "manual";

export interface PluginSettings {
  subagent_trigger_mode: SubagentTriggerMode;
}

export interface AppStatePayload {
  has_run: boolean;
  run: RunMeta | null;
  conversation_id?: string;
  events: TraceEvent[];
  live_items: LiveItem[];
  pending_approvals?: PendingApproval[] | null;
  latest_seq: number;
  stream_seq: number;
  runs?: RunSummary[] | null;
  workspace_cwd?: string | null;
  projects?: AntigravityProject[] | null;
  codex_models?: CodexRegisteredModel[] | null;
  codex_defaults?: CodexDefaults | null;
  codex_usage?: CodexUsage | null;
  plugin_settings?: PluginSettings | null;
  focused_run_id?: string | null;
  focus_seq?: number | null;
  server_time_ms: number;
  view_mode?: "inline" | "panel";
}
