# Codex Forge Subagent Trigger Policy

- **Current mode**: `auto` (模型可自行触发 / Model can auto-trigger).
- You may proactively delegate suitable coding, debugging, refactoring, or verification tasks to the local Codex subagent (`codex-forge` skill / `codex-forge_forge` MCP tools) whenever helpful, as well as when requested by the user.
- Always pass your current `Conversation ID` (from `<user_information>`) as `conversation_id` when calling `forge_invoke`, `forge_create_run`, or `forge_open_panel` so each Codex session is strictly bound to and archived with its parent conversation.
