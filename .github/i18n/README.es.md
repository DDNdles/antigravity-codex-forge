<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/hero-en-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="../assets/hero-en.svg" />
  <img alt="antigravity-codex-forge" src="../assets/hero-en.svg" width="100%" />
</picture>
<p>
  <a href="../../LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="../../plugin.json"><img alt="Antigravity MCP App" src="https://img.shields.io/badge/antigravity-MCP%20App-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="../../server/run_server.py"><img alt="Protocol SEP-1865" src="https://img.shields.io/badge/protocol-SEP--1865-3A7BE0?style=flat-square&labelColor=24292F" /></a>
  <a href="../../server/run_server.py"><img alt="Python Stdlib Only" src="https://img.shields.io/badge/python%20deps-0-3A7BE0?style=flat-square&labelColor=24292F" /></a>
</p>
<p>
  <img alt="Codex Forge" src="../../assets/logo.svg" width="22" height="22" align="absmiddle" />
  &nbsp;<strong>Antigravity · Codex Forge</strong>
</p>
<p>
  <a href="../../README.md">简体中文</a> ·
  <a href="README.en.md">English</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <strong>Español</strong> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.pt.md">Português</a> ·
  <a href="README.ru.md">Русский</a>
</p>
<p>
  <a href="#visión-general">01 Visión general</a> &nbsp;&nbsp;
  <a href="#instalación-y-uso">02 Instalación</a> &nbsp;&nbsp;
  <a href="#herramientas-mcp-y-skills">03 Herramientas y Skills</a> &nbsp;&nbsp;
  <a href="#arquitectura">04 Arquitectura</a> &nbsp;&nbsp;
  <a href="#estructura-del-repositorio">05 Repositorio</a>
</p>
</div>

**Ejecuta OpenAI Codex en local como un subagente nativo de Google Antigravity** mediante un plugin MCP App SEP-1865 puro. Se conecta directamente a `codex app-server --stdio` y muestra razonamiento, comandos de shell, diffs de archivos y respuestas en Markdown en un **panel lateral derecho nativo 1:1 de Antigravity (`aux_pane`)**, con reutilización persistente de `thread_id`, corrección de rumbo en vivo con `turn/steer` y cambio en caliente de modelos Codex registrados, nivel de razonamiento y permisos de sandbox.

<p align="center">
  <img alt="Vista previa del panel lateral de Codex Forge" src="../../docs/preview.svg" width="100%" />
</p>

> **Frontera limpia y sin parches**: Distribuido bajo [Licencia MIT](../../LICENSE), con **cero modificaciones al host (sin parches `.asar` ni inyección CDP), backend puro en la biblioteca estándar de Python (0 dependencias pip) e interfaz HTML autocontenida en un solo archivo (0 CDNs externos)**. Por defecto funciona como un subagente nativo puro; el flujo opcional multietapa 9.5/10 (`codex-forge-workflow`) opera únicamente en la capa de orquestación y no añade elementos visuales extra.

<img alt="01" src="../assets/route-01.svg" width="100%" />

## Visión general

| Dimensión | MCP genérico de Codex | Terminal externa | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **Modelo de ejecución** | Llamada bloqueante única, propensa a timeouts | Desconectado del contexto de Antigravity | **Subagente nativo persistente de Antigravity** |
| **Interfaz en tiempo real** | Ninguna hasta terminar | Scrollback crudo de terminal | **Panel lateral nativo 1:1 en streaming (`aux_pane`)** |
| **Continuidad del hilo** | Se reinicia en cada llamada | Reanudación manual | **Misma `thread_id` persistente entre turnos** |
| **Control en ejecución** | Ninguno | Reinicio con Ctrl+C | **`turn/steer` en vivo + `turn/interrupt` inmediato** |
| **Modelo y permisos** | Editar archivos de configuración a mano | Flags de CLI | **Tarjetas nativas para modelos Codex, esfuerzo y permisos** |
| **Tareas largas y contexto** | Timeouts MCP / volcado de logs | Copiar y pegar a mano | **Relevo con `forge_wait_stage` + recibo de verificación + trace bajo demanda** |

- **Subagente nativo por defecto**: `forge_invoke` replica el comportamiento de `invoke_subagent` / `send_message` de Antigravity — omite `run_id` para iniciar un nuevo subagente persistente o pasa un `run_id` existente para continuar el mismo hilo. Los turnos finalizan limpiamente como `completed`, sin entrevistas forzadas ni paneles de puntuación.
- **Selector de sesiones en cabecera y sincronización de proyectos**: Haz clic en `Codex Forge ⌄` para cambiar o crear sesiones persistentes sin barra lateral anidada; la pantalla de inicio lee tus proyectos reales de Antigravity desde `~/.gemini/config/projects/*.json` con búsqueda instantánea.
- **Aprobaciones interactivas y tarjetas nativas del compositor**:
  - **Aprobación `on-request` en vivo**: Las solicitudes de confirmación de comandos o escritura en `Workspace` / `Read-only` muestran una tarjeta nativa `Allow / Deny` justo encima del compositor.
  - **Selector de modelos y esfuerzo**: Lee `~/.codex/config.toml`, `model_catalog_json` y `model/list` de `codex app-server`, mostrando **solo modelos registrados en Codex** con submenú desplegable al pasar el cursor para el esfuerzo (`None / Low / Medium / High / Extra High / Max / Ultra`).
  - **Permisos, contexto y temas**: Mapea `Read-only`, `Workspace`, `Auto` y `Full Access` a `sandbox` y `approval_policy` reales, incluye inserción `+` (`@` / `/`) y soporte completo para temas claro/oscuro con fuente `Google Sans Flex` integrada.
- **Recibo de verificación determinista (Verification Receipt)**: Al terminar cada turno genera un resumen objetivo con tamaños reales en disco (marcando archivos vacíos de 0 B o ausentes), comandos fallidos y pistas sospechosas, evitando saturar el contexto del chat principal.

<img alt="02" src="../assets/route-02.svg" width="100%" />

## Instalación y uso

### Requisitos

| Dependencia | Requisito | Notas |
| --- | --- | --- |
| Google Antigravity | Soporte MCP App (SEP-1865) | Autodescubrimiento en `~/.gemini/config/plugins/` |
| Python | `>= 3.11` (recomendado `3.13`) | Solo biblioteca estándar (`tomllib`), **0 dependencias pip** |
| OpenAI Codex CLI | Soporte para `codex app-server --stdio` | `codex` / `codex.exe` disponible en `PATH` y autenticado |

### Instalación en un comando (UI precompilada incluida)

El repositorio incluye la interfaz autocontenida `ui/dist/app.html`, lista para usar nada más clonar en el directorio de plugins de Antigravity:

**Windows (PowerShell)**:

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**:

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# Si tu sistema solo tiene `python3` (sin alias `python`), actualiza mcp_config.json automáticamente:
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

Después:
1. Activa **Codex Forge** en el **Plugins Manager** de Antigravity (o recarga los servidores MCP).
2. Pide a Antigravity que delegue una tarea a Codex o abre **`+` → Codex Forge** en el panel lateral para chatear directamente.

### Recompilar el frontend desde el código fuente (opcional)

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> `run_server.py` lee `ui/dist/app.html` directamente del disco en cada `resources/read`; basta con reabrir el panel para ver cambios del frontend. Si modificas Python, desactiva y vuelve a activar el plugin.

<img alt="03" src="../assets/route-03.svg" width="100%" />

## Herramientas MCP y Skills

Todas las herramientas se exponen en el servidor MCP `codex-forge_forge` (junto con herramientas internas `forge_app_*` invisibles para el modelo).

### Herramientas nativas por defecto

| Herramienta | Propósito | Notas |
| --- | --- | --- |
| `forge_invoke` | **Entrada principal**: invocar o continuar Codex | Omite `run_id` para nuevo subagente; pásalo para seguir en la misma `thread_id` |
| `forge_open_panel` | Abrir o refrescar el panel lateral | Expone el punto de entrada `aux_pane` para streaming y chat directo |
| `forge_wait_stage` | Continuación anti-timeout | Reanuda la espera cuando un turno largo devuelve `status: "running"` |
| `forge_steer` | Desvío o interrupción en vivo | Envía correcciones `turn/steer` o detención inmediata `turn/interrupt` |
| `forge_search_trace` | Búsqueda bajo demanda en el trace | Filtra eventos persistidos por regex, tipo o `only_errors` |
| `forge_read_trace` | Lectura paginada de logs y diffs | Inspecciona salidas completas o unified diffs por `event_id` / `file_path` |

### Workflow Skill independiente: `codex-forge-workflow` (Flujo multietapa 9.5/10)

El plugin incluye dos skills desacoplados: [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) para delegación nativa normal, y [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md), que se activa **solo cuando solicitas explícitamente** planificación por hitos con evaluación estricta por deducción sobre 10 puntos:

- Define entre 2 y 4 etapas verificables con `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)`.
- Ejecuta cada etapa y ronda de corrección en la misma `thread_id` persistente mediante `forge_run_stage`, registrando deducciones con `forge_record_review`.
- **Cero UI adicional**: opera únicamente en la capa de orquestación Gemini ↔ Codex, sin añadir cápsulas de puntuación ni botones de aprobación al panel.

<img alt="04" src="../assets/route-04.svg" width="100%" />

## Arquitectura

```text
Chat principal de Antigravity (Gemini)
        │  Llamadas MCP (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (Servidor Stdio SEP-1865 MCP App concurrente con ThreadPool)
   ├──► server/app_server_client.py ──► codex app-server --stdio local (thread_id persistente)
   ├──► server/run_manager.py       ──► Registro de modelos Codex / configuración en vivo / estados
   ├──► server/trace_store.py       ──► Trace persistente + Verification Receipt determinista
   └──► ui/dist/app.html            ──► Panel aux_pane 1:1 en streaming nativo
```

- **Concurrencia sin bloqueos**: `run_server.py` despacha peticiones JSON-RPC con `ThreadPoolExecutor`, garantizando que el sondeo de la UI (`forge_app_state`) y las intervenciones del usuario (`forge_app_user_action`) respondan al instante incluso durante ejecuciones largas.
- **Aislamiento de datos**: Los traces de ejecución se guardan en `${PLUGIN_DATA}`, separados del código fuente.

<img alt="05" src="../assets/route-05.svg" width="100%" />

## Estructura del repositorio

```text
antigravity-codex-forge/
├── plugin.json                      # Manifiesto del plugin de Antigravity
├── mcp_config.json                  # Configuración portable MCP App (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Icono floral de 6 pétalos Codex con degradado Google
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # Skill por defecto: subagente nativo Codex
│   └── codex-forge-workflow/
│       └── SKILL.md                 # Workflow Skill opcional: flujo multietapa 9.5/10
├── server/
│   ├── app_server_client.py         # Cliente JSON-RPC bidireccional codex app-server --stdio
│   ├── run_manager.py               # Hilos persistentes, registro de modelos y configuración en vivo
│   ├── run_server.py                # Servidor SEP-1865 MCP App concurrente (stdlib Python)
│   └── trace_store.py               # Persistencia de traces, diffs y recibos de verificación
├── ui/
│   ├── src/                         # Código fuente de la UI nativa 1:1 (TS / CSS / HTML)
│   ├── build.mjs                    # Empaquetador de archivo único sin CDNs
│   └── dist/app.html                # Bundle precompilado listo para usar
├── tests/
│   └── test_forge.py                # Suite unittest sin dependencias externas
├── docs/                            # Vistas previas vectoriales (ZH y EN)
└── LICENSE                          # Licencia MIT
```

Ejecutar pruebas locales:

```bash
python -m unittest discover -s tests -v
```
