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
  <a href="README.es.md">Español</a> ·
  <strong>Français</strong> ·
  <a href="README.pt.md">Português</a> ·
  <a href="README.ru.md">Русский</a>
</p>
<p>
  <a href="#aperçu">01 Aperçu</a> &nbsp;&nbsp;
  <a href="#installation-et-utilisation">02 Installation</a> &nbsp;&nbsp;
  <a href="#outils-mcp-et-skills">03 Outils et Skills</a> &nbsp;&nbsp;
  <a href="#architecture">04 Architecture</a> &nbsp;&nbsp;
  <a href="#structure-du-dépôt">05 Dépôt</a>
</p>
</div>

**Exécutez OpenAI Codex en local comme sous-agent natif de Google Antigravity** grâce à un plugin MCP App SEP-1865 pur. Il se connecte directement à `codex app-server --stdio` et affiche le raisonnement, les commandes shell, les diffs de fichiers et les réponses Markdown dans un **panneau latéral droit natif 1:1 d'Antigravity (`aux_pane`)**, avec réutilisation persistante du `thread_id`, réorientation en direct via `turn/steer` et changement à chaud des modèles Codex enregistrés, du niveau de raisonnement et des permissions de sandbox.

<p align="center">
  <img alt="Aperçu du panneau latéral Codex Forge" src="../../docs/preview.svg" width="100%" />
</p>

> **Frontière propre et non invasive** : Publié sous [licence MIT](../../LICENSE), avec **zéro modification de l'hôte (aucun patch `.asar`, aucune injection CDP), un backend en bibliothèque standard Python pure (0 dépendance pip) et une interface HTML autonome en fichier unique (0 CDN externe)**. Le comportement par défaut est celui d'un pur sous-agent natif ; le workflow optionnel multi-étapes 9,5/10 (`codex-forge-workflow`) s'exécute uniquement dans la couche d'orchestration sans aucun élément d'interface supplémentaire.

<img alt="01" src="../assets/route-01.svg" width="100%" />

## Aperçu

| Dimension | MCP Codex générique | Terminal externe | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **Modèle d'exécution** | Appel bloquant unique, sujet aux timeouts | Coupé du contexte Antigravity | **Sous-agent natif persistant Antigravity** |
| **Interface temps réel** | Aucune avant la fin | Journaux bruts du terminal | **Panneau latéral natif 1:1 en streaming (`aux_pane`)** |
| **Continuité de session** | Réinitialisée à chaque appel | Reprise manuelle | **Même `thread_id` persistant sur toute la tâche** |
| **Contrôle en cours** | Aucun | Arrêt Ctrl+C | **`turn/steer` en direct + `turn/interrupt` immédiat** |
| **Modèle et permissions** | Édition manuelle de la config | Options CLI | **Cartes natives pour modèles Codex, effort et droits** |
| **Tâches longues et contexte** | Timeouts MCP / logs massifs | Copier-coller manuel | **Relais `forge_wait_stage` + reçu de vérification + trace à la demande** |

- **Sous-agent natif par défaut** : `forge_invoke` reprend la sémantique de `invoke_subagent` / `send_message` — omettez `run_id` pour lancer un nouveau sous-agent persistant, ou transmettez un `run_id` existant pour poursuivre le même fil. Les tours se terminent proprement en `completed`, sans entretien imposé ni interface de notation.
- **Sélecteur de sessions en en-tête et synchronisation de projets** : Cliquez sur `Codex Forge ⌄` pour changer de session ou en créer une nouvelle sans barre latérale imbriquée ; l'écran d'accueil lit automatiquement vos projets Antigravity locaux depuis `~/.gemini/config/projects/*.json` avec recherche instantanée.
- **Approbations interactives et cartes natives du compositeur** :
  - **Validation `on-request` en direct** : Les demandes d'autorisation de commandes ou d'écritures en mode `Workspace` / `Read-only` affichent une carte native `Allow / Deny` juste au-dessus du compositeur.
  - **Sélecteur de modèles et d'effort** : Lit `~/.codex/config.toml`, `model_catalog_json` et `model/list`, en affichant **uniquement les modèles enregistrés dans Codex** avec un sous-menu au survol pour le niveau de raisonnement (`None / Low / Medium / High / Extra High / Max / Ultra`).
  - **Permissions, contexte et thèmes** : Relie `Read-only`, `Workspace`, `Auto` et `Full Access` aux vrais paramètres `sandbox` et `approval_policy`, propose l'insertion `+` (`@` / `/`) et s'adapte aux thèmes clair et sombre avec la police `Google Sans Flex` intégrée.
- **Reçu de vérification déterministe (Verification Receipt)** : Chaque tour produit un bilan objectif sur disque (tailles réelles des fichiers, alertes 0 octet ou fichier manquant, commandes en échec et indices suspects) pour vérifier les résultats sans saturer le contexte principal.

<img alt="02" src="../assets/route-02.svg" width="100%" />

## Installation et utilisation

### Prérequis

| Dépendance | Exigence | Remarques |
| --- | --- | --- |
| Google Antigravity | Support MCP App (SEP-1865) | Découverte automatique dans `~/.gemini/config/plugins/` |
| Python | `>= 3.11` (`3.13` recommandé) | Bibliothèque standard uniquement (`tomllib`), **0 dépendance pip** |
| OpenAI Codex CLI | Support de `codex app-server --stdio` | `codex` / `codex.exe` dans le `PATH` et configuré |

### Installation en une commande (UI précompilée incluse)

Le dépôt inclut déjà le bundle autonome `ui/dist/app.html` : il suffit de cloner le projet dans le dossier des plugins Antigravity pour l'utiliser immédiatement :

**Windows (PowerShell)** :

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux** :

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# Si votre système ne dispose que de `python3` (sans `python`), basculez mcp_config.json automatiquement :
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

Ensuite :
1. Activez **Codex Forge** dans le **Plugins Manager** d'Antigravity (ou rechargez les serveurs MCP).
2. Demandez à Antigravity de déléguer une tâche à Codex, ou ouvrez **`+` → Codex Forge** dans le panneau latéral pour dialoguer directement.

### Recompiler le frontend depuis les sources (optionnel)

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> `run_server.py` relit `ui/dist/app.html` directement depuis le disque à chaque `resources/read` : il suffit de rouvrir le panneau après modification du frontend. Après modification du backend Python, désactivez puis réactivez le plugin.

<img alt="03" src="../assets/route-03.svg" width="100%" />

## Outils MCP et Skills

Tous les outils sont exposés sous le serveur MCP `codex-forge_forge` (en plus des outils internes `forge_app_*` masqués au modèle).

### Outils natifs par défaut

| Outil | Rôle | Remarques |
| --- | --- | --- |
| `forge_invoke` | **Point d'entrée principal** : lancer ou poursuivre Codex | Sans `run_id` : nouveau sous-agent ; avec `run_id` : suite sur la même `thread_id` |
| `forge_open_panel` | Ouvrir ou actualiser le panneau latéral | Déclare le point d'entrée `aux_pane` pour le streaming et le chat direct |
| `forge_wait_stage` | Continuation anti-timeout | Reprend l'attente lorsqu'un tour long renvoie `status: "running"` |
| `forge_steer` | Réorientation ou arrêt en direct | Envoie `turn/steer` ou stoppe immédiatement via `turn/interrupt` |
| `forge_search_trace` | Recherche à la demande dans la trace | Filtre les événements persistés par regex, type ou `only_errors` |
| `forge_read_trace` | Lecture paginée d'événements / diffs | Consulte la sortie complète d'une commande ou un unified diff par `event_id` / `file_path` |

### Workflow Skill distinct : `codex-forge-workflow` (Workflow multi-étapes 9,5/10)

Le plugin embarque deux skills découplés : [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) pour la délégation native standard, et [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md), activé **uniquement sur demande explicite** d'une planification par jalons avec notation stricte par déduction sur 10 :

- Définit 2 à 4 étapes vérifiables via `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)`.
- Exécute chaque étape et révision sur la même `thread_id` persistante avec `forge_run_stage`, et consigne les déductions via `forge_record_review`.
- **Zéro chrome UI supplémentaire** : entièrement géré dans la couche d'orchestration Gemini ↔ Codex, sans badge de score ni bouton de validation dans le panneau.

<img alt="04" src="../assets/route-04.svg" width="100%" />

## Architecture

```text
Chat principal Antigravity (Gemini)
        │  Appels d'outils MCP (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (Serveur Stdio SEP-1865 MCP App concurrent via ThreadPool)
   ├──► server/app_server_client.py ──► codex app-server --stdio local (thread_id persistant)
   ├──► server/run_manager.py       ──► Registre des modèles Codex / config live / machine à états
   ├──► server/trace_store.py       ──► Trace persistée + Verification Receipt déterministe
   └──► ui/dist/app.html            ──► Panneau droit aux_pane 1:1 en streaming natif
```

- **Concurrence non bloquante** : `run_server.py` répartit les requêtes JSON-RPC via `ThreadPoolExecutor`, afin que l'actualisation UI (`forge_app_state`) et les actions utilisateur (`forge_app_user_action`) restent instantanées même pendant les appels longs.
- **Isolation des données** : Les traces d'exécution sont stockées dans `${PLUGIN_DATA}`, séparément du code source.

<img alt="05" src="../assets/route-05.svg" width="100%" />

## Structure du dépôt

```text
antigravity-codex-forge/
├── plugin.json                      # Manifeste du plugin Antigravity
├── mcp_config.json                  # Configuration portable MCP App (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Icône fleur Codex à 6 pétales en dégradé Google 4 couleurs
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # Skill par défaut : sous-agent natif Codex
│   └── codex-forge-workflow/
│       └── SKILL.md                 # Workflow Skill optionnel : orchestration multi-étapes 9,5/10
├── server/
│   ├── app_server_client.py         # Client JSON-RPC bidirectionnel codex app-server --stdio
│   ├── run_manager.py               # Fils persistants, registre de modèles et config temps réel
│   ├── run_server.py                # Serveur SEP-1865 MCP App concurrent (stdlib Python)
│   └── trace_store.py               # Persistance des traces, diffs et reçus de vérification
├── ui/
│   ├── src/                         # Sources de l'UI native 1:1 (TS / CSS / HTML)
│   ├── build.mjs                    # Bundler mono-fichier sans CDN
│   └── dist/app.html                # Bundle précompilé prêt à l'emploi
├── tests/
│   └── test_forge.py                # Suite unittest sans dépendance externe
├── docs/                            # Aperçus vectoriels de l'UI (ZH & EN)
└── LICENSE                          # Licence MIT
```

Lancer les tests locaux :

```bash
python -m unittest discover -s tests -v
```
