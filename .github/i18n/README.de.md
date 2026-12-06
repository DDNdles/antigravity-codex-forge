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
  <strong>Deutsch</strong> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.pt.md">Português</a> ·
  <a href="README.ru.md">Русский</a>
</p>
<p>
  <a href="#überblick">01 Überblick</a> &nbsp;&nbsp;
  <a href="#installation--nutzung">02 Installation</a> &nbsp;&nbsp;
  <a href="#mcp-tools--skills">03 Tools &amp; Skills</a> &nbsp;&nbsp;
  <a href="#architektur">04 Architektur</a> &nbsp;&nbsp;
  <a href="#repository-struktur">05 Repository</a>
</p>
</div>

**Lokales OpenAI Codex als nativer Subagent für Google Antigravity** über ein reines SEP-1865-MCP-App-Plugin. Verbindet sich direkt mit `codex app-server --stdio` und stellt Gedankengänge, Shell-Befehle, Datei-Diffs und Markdown-Ausgaben in einem **1:1 nachgebildeten nativen Antigravity-Seitenpanel (`aux_pane`)** live dar — inklusive persistenter `thread_id`-Wiederverwendung, Live-Kurskorrektur per `turn/steer` sowie direkter Auswahl registrierter Codex-Modelle, Reasoning-Stufen und Sandbox-Berechtigungen im Panel.

<p align="center">
  <img alt="Vorschau des Codex-Forge-Seitenpanels" src="../../docs/preview.svg" width="100%" />
</p>

> **Saubere, nicht-invasive Architektur**: Unter [MIT-Lizenz](../../LICENSE) veröffentlicht, mit **null Host-Eingriffen (kein `.asar`-Patching, keine CDP-Injektion), reinem Python-Stdlib-Backend (0 pip-Abhängigkeiten) und einer eigenständigen Einzeldatei-HTML-UI (0 externe CDNs)**. Standardmäßig arbeitet das Plugin als reiner nativer Subagent; der optionale mehrstufige 9,5/10-Workflow (`codex-forge-workflow`) läuft ausschließlich in der Orchestrierungsschicht ohne zusätzliche UI-Elemente.

<img alt="01" src="../assets/route-01.svg" width="100%" />

## Überblick

| Vergleich | Generisches Codex-MCP | Externes Terminal | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **Ausführungsmodell** | Einzelner blockierender Aufruf, Timeout-anfällig | Vom Antigravity-Kontext getrennt | **Nativer, persistenter Antigravity-Subagent** |
| **Live-Streaming-UI** | Keine Ausgabe bis zum Abschluss | Rohe Terminal-Ausgabe | **1:1 natives Antigravity-Seitenpanel (`aux_pane`)** |
| **Thread-Kontinuität** | Neustart bei jedem Aufruf | Manuelles Fortsetzen | **Persistente `thread_id` über Folgeaufträge hinweg** |
| **Eingriff während des Laufs** | Nicht möglich | Abbruch per Ctrl+C | **Live-`turn/steer` + sofortiges `turn/interrupt`** |
| **Modell & Berechtigungen** | Konfigurationsdatei manuell editieren | CLI-Flags | **Native Popovers für Codex-Modelle, Reasoning-Stufe & Rechte** |
| **Lange Jobs & Kontext** | MCP-Timeouts / Log-Flut | Manuelles Kopieren | **`forge_wait_stage`-Fortsetzung + Prüfbeleg + On-Demand-Trace** |

- **Standardmäßig nativer Subagent**: `forge_invoke` verhält sich wie Antigravitys `invoke_subagent` / `send_message` — ohne `run_id` startet ein neuer persistenter Codex-Subagent, mit bestehender `run_id` wird derselbe Thread fortgesetzt. Läufe enden sauber im Status `completed`, ohne erzwungene Rückfragen oder Bewertungs-UI.
- **Header-Sitzungswechsel & Antigravity-Projektsynchronisation**: Über `Codex Forge ⌄` im Kopfbereich lassen sich Subagent-Sitzungen kompakt ohne verschachtelte Seitenleiste wechseln oder neu anlegen; der Startbildschirm liest reale lokale Antigravity-Projekte aus `~/.gemini/config/projects/*.json` samt Live-Suche.
- **Interaktive Freigaben & native Composer-Karten**:
  - **Live-`on-request`-Freigaben**: Bei bestätigungspflichtigen Befehlen oder Schreibvorgängen unter `Workspace` / `Read-only` erscheint direkt über dem Eingabefeld eine native `Allow / Deny`-Karte.
  - **Modell- & Reasoning-Auswahl**: Liest `~/.codex/config.toml`, `model_catalog_json` und `model/list` aus, zeigt **nur registrierte Codex-Modelle** und öffnet per Hover die jeweilige Reasoning-Stufe (`None / Low / Medium / High / Extra High / Max / Ultra`).
  - **Berechtigungen, Kontext & Themes**: Bildet `Read-only`, `Workspace`, `Auto` und `Full Access` direkt auf Codex `sandbox` und `approval_policy` ab, bietet `+` (`@` / `/`) Kontext-Einfügung sowie vollständige Hell-/Dunkelmodus-Unterstützung mit eingebetteter `Google Sans Flex`-Schrift.
- **Deterministischer Prüfbeleg (Verification Receipt)**: Nach jedem Durchlauf werden reale Dateigrößen (inkl. Warnung bei 0-Byte- oder fehlenden Dateien), fehlgeschlagene Befehle und verdächtige Fehlerhinweise protokolliert, sodass der Hauptagent präzise verifizieren kann, ohne den Kontext zu überladen.

<img alt="02" src="../assets/route-02.svg" width="100%" />

## Installation & Nutzung

### Voraussetzungen

| Abhängigkeit | Anforderung | Hinweise |
| --- | --- | --- |
| Google Antigravity | MCP-App-Unterstützung (SEP-1865) | Automatische Erkennung unter `~/.gemini/config/plugins/` |
| Python | `>= 3.11` (`3.13` empfohlen) | Reine Standardbibliothek (`tomllib`), **0 pip-Abhängigkeiten** |
| OpenAI Codex CLI | Unterstützt `codex app-server --stdio` | `codex` / `codex.exe` muss im `PATH` liegen und konfiguriert sein |

### Ein-Befehl-Installation (Vorkompiliertes UI enthalten)

Das Repository enthält bereits das gebündelte Einzeldatei-UI `ui/dist/app.html` und ist direkt nach dem Klonen einsatzbereit:

**Windows (PowerShell)**:

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**:

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# Falls nur `python3` (ohne `python`) vorhanden ist, mcp_config.json automatisch umstellen:
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

Anschließend:
1. **Codex Forge** im Antigravity **Plugins Manager** aktivieren (oder MCP-Server neu laden).
2. Aufgaben im Hauptchat an Codex delegieren oder im Seitenpanel über **`+` → Codex Forge** direkt chatten.

### Frontend aus dem Quellcode neu bauen (optional)

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> `run_server.py` liest `ui/dist/app.html` bei jedem `resources/read` direkt von der Festplatte; UI-Änderungen werden beim erneuten Öffnen des Panels sofort wirksam. Nach Python-Änderungen das Plugin einmal deaktivieren und wieder aktivieren.

<img alt="03" src="../assets/route-03.svg" width="100%" />

## MCP-Tools & Skills

Alle Tools werden über den MCP-Server `codex-forge_forge` bereitgestellt (App-interne `forge_app_*`-Tools bleiben für das Modell unsichtbar und kosten keinen Kontext).

### Standard-Tools für den nativen Subagenten

| Tool | Zweck | Hinweise |
| --- | --- | --- |
| `forge_invoke` | **Haupteinstieg**: Codex starten oder fortsetzen | Ohne `run_id` neuer Subagent; mit `run_id` Fortsetzung auf derselben `thread_id` |
| `forge_open_panel` | Live-Seitenpanel öffnen oder aktualisieren | Bindet den `aux_pane`-Einstieg für Streaming und direkten Chat |
| `forge_wait_stage` | Timeout-sicheres Weiterwarten | Setzt das Warten fort, wenn lange Läufe `status: "running"` liefern |
| `forge_steer` | Kurskorrektur oder Abbruch im laufenden Turn | Sendet `turn/steer` oder bricht sofort per `turn/interrupt` ab |
| `forge_search_trace` | On-Demand-Suche im Trace | Filtert persistierte Events nach Regex, Typ oder `only_errors` |
| `forge_read_trace` | Seitenweises Lesen von Logs & Diffs | Liest vollständige Befehlsausgaben oder Unified Diffs nach `event_id` / `file_path` |

### Separater Workflow-Skill: `codex-forge-workflow` (Mehrstufiges 9,5/10-Qualitätsgate)

Das Plugin liefert zwei klar getrennte Skills mit: [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) für den normalen Subagenten-Betrieb und [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md), der **nur auf ausdrücklichen Wunsch** für mehrstufige Meilensteinplanung mit 10-Punkte-Abzugssystem aktiviert wird:

- Definiert 2–4 unabhängig prüfbare Meilensteine per `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)`.
- Führt jede Phase und Nachbesserung über `forge_run_stage` auf derselben persistenten `thread_id` aus und protokolliert Abzüge über `forge_record_review`.
- **Null zusätzliche UI-Elemente**: Läuft vollständig in der Gemini ↔ Codex-Orchestrierungsschicht ohne Score-Badges, Scoreboard-Drawer oder Freigabe-Buttons.

<img alt="04" src="../assets/route-04.svg" width="100%" />

## Architektur

```text
Antigravity Hauptchat (Gemini)
        │  MCP-Tool-Aufrufe (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (Nebenläufiger ThreadPool SEP-1865 MCP-App-Stdio-Server)
   ├──► server/app_server_client.py ──► lokales codex app-server --stdio (persistente thread_id)
   ├──► server/run_manager.py       ──► Codex-Modellregister / Live-Konfiguration / Zustandsautomat
   ├──► server/trace_store.py       ──► Persistenter Trace + deterministischer Prüfbeleg
   └──► ui/dist/app.html            ──► Rechtes aux_pane 1:1 natives Streaming-UI
```

- **Blockierfreie Nebenläufigkeit**: `run_server.py` verarbeitet JSON-RPC-Anfragen über einen `ThreadPoolExecutor`, sodass UI-Polling (`forge_app_state`) und Benutzereingriffe (`forge_app_user_action`) auch während langer `forge_invoke`- oder `forge_wait_stage`-Aufrufe verzögerungsfrei reagieren.
- **Datenisolation**: Laufzeit-Traces werden im von Antigravity verwalteten `${PLUGIN_DATA}`-Verzeichnis abgelegt.

<img alt="05" src="../assets/route-05.svg" width="100%" />

## Repository-Struktur

```text
antigravity-codex-forge/
├── plugin.json                      # Antigravity-Plugin-Manifest
├── mcp_config.json                  # Portable MCP-App-Konfiguration (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Codex-Sechsblatt-Icon im Google-4-Farben-Verlauf
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # Standard-Skill: nativer Codex-Subagent
│   └── codex-forge-workflow/
│       └── SKILL.md                 # Optionaler Workflow-Skill: mehrstufiges 9,5/10-Qualitätsgate
├── server/
│   ├── app_server_client.py         # Bidirektionaler codex app-server --stdio JSON-RPC-Client
│   ├── run_manager.py               # Persistente Threads, Codex-Modellregister, Live-Konfiguration
│   ├── run_server.py                # Nebenläufiger Python-Stdlib SEP-1865 MCP-App-Server
│   └── trace_store.py               # Trace-Speicher, Streaming-Cursor, Diffs & Prüfbelege
├── ui/
│   ├── src/                         # 1:1 natives Antigravity-UI (TS / CSS / HTML)
│   ├── build.mjs                    # Einzeldatei-Bundler ohne CDNs
│   └── dist/app.html                # Vorkompiliertes Einzeldatei-MCP-App-UI
├── tests/
│   └── test_forge.py                # Abhängigkeitsfreie unittest-Testsuite
├── docs/                            # Vektor-UI-Vorschauen (ZH & EN)
└── LICENSE                          # MIT-Lizenz
```

Lokale Tests ausführen:

```bash
python -m unittest discover -s tests -v
```
