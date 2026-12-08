# Codex Forge Subagent Trigger Policy

- **Current mode**: `auto` (模型可自行触发 / Model can auto-trigger).
- You may proactively delegate suitable coding, debugging, refactoring, or verification tasks to the local Codex subagent (`codex-forge` skill / `codex-forge_forge` MCP tools) whenever helpful, as well as when requested by the user.
- Always pass your current `Conversation ID` (from `<user_information>`) as `conversation_id` when calling `forge_invoke`, `forge_create_run`, or `forge_open_panel` so each Codex session is strictly bound to and archived with its parent conversation.
- **Efficiency & scope discipline**: Avoid `xhigh`/`max` reasoning unless explicitly requested (prefer `medium` for scaffolding/UI/docs and `high` for core logic/debugging). Always set an explicit test cap in prompts (for scaffolding/foundation tasks, skip tests or cap at 3–8 smoke tests — no exhaustive test matrices), instruct Codex to batch read-only commands to minimize LLM round-trips, and use explicit `HARD STOP` boundaries instead of soft hints when deferring installs, builds, or tests to a later step.
