<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/hero-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/hero.svg" />
  <img alt="antigravity-codex-forge" src=".github/assets/hero.svg" width="100%" />
</picture>
<p>
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="plugin.json"><img alt="Antigravity MCP App" src="https://img.shields.io/badge/antigravity-MCP%20App-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="server/run_server.py"><img alt="Protocol SEP-1865" src="https://img.shields.io/badge/protocol-SEP--1865-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="server/run_server.py"><img alt="Python Stdlib Only" src="https://img.shields.io/badge/python%20deps-0-3A7BE0?style=flat-square&labelColor=24292F" /></a>
</p>
<p>
  <img alt="Codex Forge" src="assets/logo.svg" width="22" height="22" align="absmiddle" />
  &nbsp;<strong>Antigravity · Codex Forge</strong>
</p>
<p>
  <strong>简体中文</strong> ·
  <a href=".github/i18n/README.en.md">English</a> ·
  <a href=".github/i18n/README.ja.md">日本語</a> ·
  <a href=".github/i18n/README.de.md">Deutsch</a> ·
  <a href=".github/i18n/README.es.md">Español</a> ·
  <a href=".github/i18n/README.fr.md">Français</a> ·
  <a href=".github/i18n/README.pt.md">Português</a> ·
  <a href=".github/i18n/README.ru.md">Русский</a>
</p>
<p>
  <a href="#设计概览">01 设计概览</a> &nbsp;&nbsp;
  <a href="#安装与使用">02 安装与使用</a> &nbsp;&nbsp;
  <a href="#mcp-工具与预设">03 MCP 工具与预设</a> &nbsp;&nbsp;
  <a href="#架构与数据流">04 架构与数据流</a> &nbsp;&nbsp;
  <a href="#仓库结构">05 仓库结构</a>
</p>
</div>

面向 **Google Antigravity** 的**原生 Codex 子代理插件**（SEP-1865 MCP App）。将本地 `codex app-server --stdio` 无缝接入为 Antigravity 的原生子代理，在右侧辅助面板（`aux_pane`）中以 **1:1 复刻 Antigravity 原生子代理的流式界面**呈现思考过程、命令执行、文件 Diff 与回复，支持持久化 `thread_id` 续聊、运行中 `turn/steer` 实时纠偏，以及直接在面板底部切换本地 Codex 已注册模型、思考强度与沙箱权限。

<p align="center">
  <img alt="Codex Forge 右侧子代理面板预览" src="docs/preview.zh.svg" width="100%" />
</p>

> **单一职责与纯净边界**：插件采用 [MIT License](LICENSE)，**零宿主侵入（不改 `.asar`、不注入 CDP）、纯 Python 标准库后端（0 第三方 pip 依赖）、单文件自包含前端（0 外链 CDN）**。默认就是纯粹的 Antigravity 原生子代理模式；可选内置的「多阶段 10 分扣分制评审工作流（`codex-forge-workflow`）」仅运行在编排协议层，不新增任何额外前端控件。

<img alt="01" src=".github/assets/route-01.svg" width="100%" />

## 设计概览

| 对比维度 | 普通 Codex MCP | 手动切终端跑 Codex | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **执行形态** | 单次黑盒阻塞，易超时 | 脱离 Antigravity 上下文 | **Antigravity 原生持久化子代理** |
| **实时可视化** | 无，完成后才吐大段文本 | 原始终端滚动日志 | **1:1 复刻 Antigravity 流式右侧面板 (`aux_pane`)** |
| **会话连续性** | 每次重新开线程 | 需手工切回会话 | **永久复用同一 `thread_id`，无缝多轮续聊** |
| **中途干预** | 不可打断或纠偏 | 只能 Ctrl+C 重来 | **原生 `turn/steer` 实时纠偏 + `turn/interrupt` 中止** |
| **模型与权限切换** | 需手工改配置文件 | 命令行传参 | **底部原生卡片实时切 Codex 注册模型 / 思考强度 / 沙箱权限** |
| **防超时与上下文控制** | 长任务直接 MCP 超时 | 手工复制日志 | **异步后台响应式唤醒 + 客观验收回执 + 按需查 Trace** |

- **默认原生子代理模式**：通过 `forge_invoke` 直接拉起或续聊 Codex 子代理（与 Antigravity 原生 `invoke_subagent` / `send_message` 行为一致），回合结束自动置为 `completed`，不做强制访谈、不强拆阶段、不强加评分。
- **顶部会话切换与 Antigravity 项目同步**：点击左上角 `Codex Forge ⌄` 下拉卡片即可切换或新建持久子代理会话（无冗余嵌套侧边栏）；空白首页自动读取 `~/.gemini/config/projects/*.json` 中的 Antigravity 本地项目，支持搜索、一键切换或脱离项目工作。
- **实时交互审批与底部原生卡片**：
  - **交互式审批卡片**：在 `Workspace` / `Read-only` 模式下遇到 `on-request` 命令或文件写入审批时，面板底部直接弹出原生 `Allow / Deny` 确认卡片。
  - **模型选择卡片**：自动读取 `~/.codex/config.toml`、`model_catalog_json` 与 `codex app-server` 的 `model/list`，**仅展示 Codex 已注册模型**，并支持悬停二级菜单切换对应思考强度（`None / Low / Medium / High / Extra High / Max / Ultra`）。
  - **本地权限与上下文**：`Read-only` / `Workspace` / `Auto` / `Full Access` 直接映射 Codex 真实 `sandbox` 与 `approval_policy`；`+` 对齐原生 `Add Context` 快捷插入 `@` / `/`；完整适配深浅色主题与内嵌 `Google Sans Flex` 字体。
- **客观验收回执（Verification Receipt）**：每次回合结束自动落盘真实磁盘文件大小（标注 0 字节或缺失异常）、非零退出码命令以及可疑线索扫描结果；主模型只在有疑问时按需检索 Trace 与 Diff，避免主对话上下文膨胀。

<img alt="02" src=".github/assets/route-02.svg" width="100%" />

## 安装与使用

### 运行要求

| 依赖 | 要求 | 说明 |
| --- | --- | --- |
| Google Antigravity | 支持 MCP App（SEP-1865） | 通过 `~/.gemini/config/plugins/` 自动发现 |
| Python | `>= 3.11`（推荐 `3.13`） | 仅使用 Python 标准库（含 `tomllib`），**0 外部 pip 依赖** |
| OpenAI Codex CLI | 支持 `codex app-server --stdio` | 确保 `codex`（或 Windows 下 `codex.exe`）已在 `PATH` 中并完成登录/配置 |

### 一键安装（推荐，免构建开箱即用）

仓库已包含预编译好的单文件前端 `ui/dist/app.html`，直接克隆到 Antigravity 插件目录即可被自动发现：

**Windows (PowerShell)**：

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**：

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# 若系统仅提供 python3（无 python 命令），将 mcp_config.json 中的命令切为 python3：
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

安装完成后：
1. 在 Antigravity 的 **插件管理（Plugins）** 中启用 **Codex Forge**（或刷新 MCP 服务器）。
2. 在对话中直接让 Antigravity 委托任务给 Codex，或点击右侧辅助面板右上角 **`+` → Codex Forge** 打开实时流式面板直接对话。
3. 在已有对话中手动打开面板会优先恢复该对话绑定的 Codex 会话；点击消息中的 Codex 卡片则直接打开那张卡片对应的会话。若宿主未提供上下文且有多个活动对话，可在空面板选项目后从顶部会话菜单找回历史。

### 从源码二次开发前端（可选）

如果需要修改 `ui/src/` 中的 TypeScript / CSS 并重新打包单文件 `ui/dist/app.html`：

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> 后端 `run_server.py` 每次响应 `resources/read` 都会直接从磁盘读取 `ui/dist/app.html`，修改前端后重新打开面板即可热生效；修改 Python 后端后在插件管理中开关一次插件即可重载。

<img alt="03" src=".github/assets/route-03.svg" width="100%" />

## MCP 工具与预设

插件以 `codex-forge_forge` 命名空间向 Antigravity 暴露以下工具（另含仅前端可见的 `forge_app_*` 工具，零模型上下文开销）：

### 默认原生子代理工具

| 工具 | 作用 | 说明 |
| --- | --- | --- |
| `forge_invoke` | **默认主入口**：拉起或续聊 Codex 子代理 | 不传 `run_id` 启动新子代理；传入已有 `run_id` 复用同一持久化 `thread_id` |
| `forge_open_panel` | 打开或刷新右侧实时流式面板 | 绑定 `aux_pane` 入口，实时流式渲染思考、命令、Diff 与底部交互 |
| `forge_steer` | 运行中实时纠偏 / 中止 | 向活跃回合注入 `turn/steer` 指令或执行 `turn/interrupt` |
| `forge_search_trace` | 按需搜索持久化轨迹 | 按关键字/正则、事件类型或 `only_errors` 精准定位日志 |
| `forge_read_trace` | 按需分页读取单条日志或 Diff | 按 `event_id` 或 `file_path` 读取完整输出与统一 Diff |

### 可选独立 Workflow Skill：`codex-forge-workflow`（多阶段 9.5/10 编排工作流）

插件内置两个彼此解耦的 Skill：日常默认使用纯粹的 [skills/codex-forge/SKILL.md](skills/codex-forge/SKILL.md)（原生子代理模式）；当你**明确要求**高标准多阶段开发、10 分扣分制评审或 9.5/10 里程碑把关时，才会激活独立的 [skills/codex-forge-workflow/SKILL.md](skills/codex-forge-workflow/SKILL.md)：

- 通过 `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)` 定义 2–4 个可独立验收的阶段；
- 使用 `forge_run_stage` 逐阶段在同一个持久化 `thread_id` 上派发与返工，并用 `forge_record_review` 记录扣分项与通过状态；
- **零额外前端负担**：该预设完全运行在 Gemini ↔ Codex 编排与记录层，不向右侧面板添加任何评分胶囊、记分板或放行按钮，保持 100% 纯净的原生子代理界面。

<img alt="04" src=".github/assets/route-04.svg" width="100%" />

## 架构与数据流

```text
Antigravity 主对话 (Gemini)
        │  MCP 工具调用 (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (线程池并发 SEP-1865 MCP App Stdio 服务)
   ├──► server/app_server_client.py ──► 本地 codex app-server --stdio (单一持久 thread_id)
   ├──► server/run_manager.py       ──► Codex 模型注册表 / 实时配置 / 状态机
   ├──► server/trace_store.py       ──► 持久化轨迹 + 确定性 Verification Receipt
   └──► ui/dist/app.html            ──► 右侧 aux_pane 1:1 原生流式子代理 UI (60fps 增量渲染)
```

- **并发无阻塞**：`run_server.py` 使用 `ThreadPoolExecutor` 并发派发 JSON-RPC 请求，`forge_invoke` / `forge_run_stage` 异步派发后由轻量 `wait_run.py` 后台唤醒，保证 UI 的长轮询（`forge_app_state`）与用户的中途纠偏（`forge_app_user_action`）始终瞬时响应。
- **数据隔离**：运行时轨迹落盘至 Antigravity 自动分配的 `${PLUGIN_DATA}` 目录，与仓库源码彻底分离。

<img alt="05" src=".github/assets/route-05.svg" width="100%" />

## 仓库结构

```text
antigravity-codex-forge/
├── plugin.json                      # Antigravity 插件清单与展示元数据
├── mcp_config.json                  # 可移植 MCP App 配置（使用 ${PLUGIN_ROOT} / ${PLUGIN_DATA}）
├── assets/
│   └── logo.svg                     # 谷歌四色柔光渐变 Codex 六瓣花结矢量图标
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # 默认 Skill：纯粹的原生 Codex 子代理规范
│   └── codex-forge-workflow/
│       └── SKILL.md                 # 可选 Workflow Skill：多阶段 10 分扣分制 / 9.5 分门禁工作流
├── server/
│   ├── app_server_client.py         # 本地 codex app-server --stdio 双向 JSON-RPC 客户端
│   ├── run_manager.py               # 持久线程管理、Codex 注册模型同步、实时配置与回执
│   ├── run_server.py                # 纯标准库并发 SEP-1865 MCP App 服务端
│   └── trace_store.py               # 轨迹落盘、增量流式游标、Diff 存储与验收回执构建
├── ui/
│   ├── src/                         # 1:1 Antigravity 原生子代理前端源码（TS / CSS / HTML）
│   ├── build.mjs                    # 单文件零外链打包脚本（esbuild + @modelcontextprotocol/ext-apps）
│   └── dist/app.html                # 预编译单文件 MCP App UI，克隆即用
├── tests/
│   └── test_forge.py                # 零依赖 unittest 测试套件（原生子代理、持久线程、回执、MCP 协议）
├── docs/                            # 中英文架构/界面矢量预览图
└── LICENSE                          # MIT License
```

运行本地单元测试：

```bash
python -m unittest discover -s tests -v
```
