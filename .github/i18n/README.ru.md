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
  <a href="README.fr.md">Français</a> ·
  <a href="README.pt.md">Português</a> ·
  <strong>Русский</strong>
</p>
<p>
  <a href="#обзор">01 Обзор</a> &nbsp;&nbsp;
  <a href="#установка-и-использование">02 Установка</a> &nbsp;&nbsp;
  <a href="#mcp-инструменты-и-скиллы">03 Инструменты и скиллы</a> &nbsp;&nbsp;
  <a href="#архитектура">04 Архитектура</a> &nbsp;&nbsp;
  <a href="#структура-репозитория">05 Репозиторий</a>
</p>
</div>

**Запускайте локальный OpenAI Codex как нативный субагент Google Antigravity** через чистый плагин MCP App (SEP-1865). Подключается напрямую к `codex app-server --stdio` и в реальном времени отображает рассуждения, shell-команды, diff-изменения и Markdown-ответы в **правой боковой панели (`aux_pane`), воспроизводящей нативный интерфейс Antigravity 1:1** — с постоянным `thread_id`, корректировкой на лету через `turn/steer` и переключением зарегистрированных моделей Codex, уровня рассуждений и прав песочницы прямо в панели.

<p align="center">
  <img alt="Превью боковой панели Codex Forge" src="../../docs/preview.svg" width="100%" />
</p>

> **Чистая неинвазивная архитектура**: Распространяется под [лицензией MIT](../../LICENSE), **без модификации хоста (без патчей `.asar` и CDP-инъекций), с бэкендом на чистой стандартной библиотеке Python (0 pip-зависимостей) и автономным однофайловым HTML UI (0 внешних CDN)**. По умолчанию работает как чистый нативный субагент; опциональный многоэтапный workflow 9.5/10 (`codex-forge-workflow`) выполняется только на уровне оркестрации и не добавляет никаких лишних элементов интерфейса.

<img alt="01" src="../assets/route-01.svg" width="100%" />

## Обзор

| Критерий | Обычный Codex MCP | Внешний терминал | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **Модель выполнения** | Одиночный блокирующий вызов с риском таймаута | Оторван от контекста Antigravity | **Нативный персистентный субагент Antigravity** |
| **Стриминг-интерфейс** | Нет вывода до завершения | Сырой лог терминала | **Нативная боковая панель 1:1 (`aux_pane`)** |
| **Непрерывность треда** | Сброс на каждом вызове | Ручное возобновление | **Единый персистентный `thread_id` между шагами** |
| **Управление в процессе** | Недоступно | Перезапуск через Ctrl+C | **Живой `turn/steer` + мгновенный `turn/interrupt`** |
| **Модель и права** | Ручная правка конфига | Флаги CLI | **Нативные карточки моделей Codex, усилий и прав доступа** |
| **Долгие задачи и контекст** | Таймауты MCP / дампы логов | Ручное копирование | **Эстафета `forge_wait_stage` + чек верификации + trace по запросу** |

- **Нативный субагент по умолчанию**: `forge_invoke` повторяет поведение `invoke_subagent` / `send_message` — без `run_id` запускает новый субагент, с `run_id` продолжает тот же `thread_id`. Ходы завершаются чисто со статусом `completed`, без навязанных опросов и панелей оценок.
- **Переключатель сессий в шапке и синхронизация проектов Antigravity**: Нажмите `Codex Forge ⌄` в шапке, чтобы переключать или создавать персистентные сессии без вложенной боковой панели; пустой стартовый экран автоматически читает локальные проекты Antigravity из `~/.gemini/config/projects/*.json` с живым поиском.
- **Интерактивные подтверждения и нативные карточки ввода**:
  - **Живые подтверждения `on-request`**: При запросе подтверждения команд или записи файлов в режимах `Workspace` / `Read-only` прямо над полем ввода появляется нативная карточка `Allow / Deny`.
  - **Выбор модели и глубины рассуждений**: Считывает `~/.codex/config.toml`, `model_catalog_json` и `model/list`, показывая **только зарегистрированные модели Codex** с выпадающим при наведении меню глубины (`None / Low / Medium / High / Extra High / Max / Ultra`).
  - **Права, контекст и темы**: Связывает `Read-only`, `Workspace`, `Auto` и `Full Access` с реальными `sandbox` и `approval_policy`, поддерживает `+` (`@` / `/`) и полную адаптацию к светлой/тёмной темам со встроенным шрифтом `Google Sans Flex`.
- **Детерминированный чек верификации (Verification Receipt)**: По завершении каждого хода фиксируются реальные размеры изменённых файлов на диске (с предупреждениями о 0-байтных или отсутствующих файлах), команды с ненулевым кодом возврата и подозрительные ошибки — главный агент проверяет факты точно и без раздувания контекста.

<img alt="02" src="../assets/route-02.svg" width="100%" />

## Установка и использование

### Требования

| Зависимость | Требование | Примечания |
| --- | --- | --- |
| Google Antigravity | Поддержка MCP App (SEP-1865) | Автоматическое обнаружение в `~/.gemini/config/plugins/` |
| Python | `>= 3.11` (рекомендуется `3.13`) | Только стандартная библиотека (`tomllib`), **0 pip-зависимостей** |
| OpenAI Codex CLI | Поддержка `codex app-server --stdio` | `codex` / `codex.exe` должен быть в `PATH` и настроен |

### Установка одной командой (готовый UI уже в комплекте)

Репозиторий содержит предсобранный однофайловый интерфейс `ui/dist/app.html` — достаточно клонировать его в каталог плагинов Antigravity:

**Windows (PowerShell)**:

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**:

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# Если в системе есть только `python3` (без `python`), автоматически переключите mcp_config.json:
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

Далее:
1. Включите **Codex Forge** в **Plugins Manager** Antigravity (или перезагрузите MCP-серверы).
2. Поручите задачу Codex из основного чата или откройте **`+` → Codex Forge** в боковой панели для прямого диалога.

### Пересборка фронтенда из исходников (опционально)

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> `run_server.py` читает `ui/dist/app.html` прямо с диска при каждом `resources/read`: после сборки достаточно заново открыть панель. После изменений в Python выключите и снова включите плагин.

<img alt="03" src="../assets/route-03.svg" width="100%" />

## MCP-инструменты и скиллы

Все инструменты предоставляются под MCP-сервером `codex-forge_forge` (плюс внутренние UI-инструменты `forge_app_*`, скрытые от контекста модели).

### Базовые инструменты нативного субагента

| Инструмент | Назначение | Примечания |
| --- | --- | --- |
| `forge_invoke` | **Основная точка входа**: запуск и продолжение Codex | Без `run_id` — новый субагент; с `run_id` — продолжение в том же `thread_id` |
| `forge_open_panel` | Открыть или обновить боковую панель | Подключает `aux_pane` для живого стриминга и прямого чата |
| `forge_wait_stage` | Продолжение ожидания без таймаута | Возобновляет ожидание, когда долгий ход возвращает `status: "running"` |
| `forge_steer` | Корректировка курса или прерывание | Отправляет `turn/steer` либо мгновенно останавливает через `turn/interrupt` |
| `forge_search_trace` | Поиск по персистентному trace | Фильтрует события по regex, типу или `only_errors` |
| `forge_read_trace` | Постраничное чтение логов и diff | Показывает полный вывод команд или unified diff по `event_id` / `file_path` |

### Отдельный Workflow Skill: `codex-forge-workflow` (Многоэтапный гейт 9.5/10)

Плагин содержит два разделённых скилла: [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) для стандартного делегирования субагенту и [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md), который активируется **только по явному запросу** многоэтапного планирования со строгой 10-балльной системой вычетов:

- Задаёт 2–4 независимо проверяемых этапа через `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)`.
- Запускает этапы и итерации доработки на едином `thread_id` через `forge_run_stage` и фиксирует вычеты через `forge_record_review`.
- **Ноль лишнего UI**: весь процесс выполняется на уровне оркестрации Gemini ↔ Codex без капсул оценок, табло и кнопок подтверждения в панели.

<img alt="04" src="../assets/route-04.svg" width="100%" />

## Архитектура

```text
Основной чат Antigravity (Gemini)
        │  Вызовы MCP-инструментов (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (Многопоточный Stdio-сервер SEP-1865 MCP App на ThreadPool)
   ├──► server/app_server_client.py ──► локальный codex app-server --stdio (единый thread_id)
   ├──► server/run_manager.py       ──► Реестр моделей Codex / живые настройки / состояния
   ├──► server/trace_store.py       ──► Персистентный trace + детерминированный чек верификации
   └──► ui/dist/app.html            ──► Правая панель aux_pane 1:1 с нативным стримингом
```

- **Неблокирующая многопоточность**: `run_server.py` распределяет JSON-RPC-запросы через `ThreadPoolExecutor`, поэтому обновление UI (`forge_app_state`) и действия пользователя (`forge_app_user_action`) не блокируются долгими вызовами `forge_invoke` или `forge_wait_stage`.
- **Изоляция данных**: Рабочие trace-журналы сохраняются в `${PLUGIN_DATA}`, отдельно от исходного кода.

<img alt="05" src="../assets/route-05.svg" width="100%" />

## Структура репозитория

```text
antigravity-codex-forge/
├── plugin.json                      # Манифест плагина Antigravity
├── mcp_config.json                  # Портативная конфигурация MCP App (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Шестилепестковая иконка Codex в 4-цветном градиенте Google
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # Базовый скилл: нативный субагент Codex
│   └── codex-forge-workflow/
│       └── SKILL.md                 # Опциональный Workflow-скилл: многоэтапный гейт 9.5/10
├── server/
│   ├── app_server_client.py         # Двусторонний JSON-RPC клиент codex app-server --stdio
│   ├── run_manager.py               # Персистентные треды, реестр моделей и живые настройки
│   ├── run_server.py                # Многопоточный SEP-1865 MCP App сервер (stdlib Python)
│   └── trace_store.py               # Хранилище trace, diff-патчей и чеков верификации
├── ui/
│   ├── src/                         # Исходники нативного UI 1:1 (TS / CSS / HTML)
│   ├── build.mjs                    # Однофайловый сборщик без CDN
│   └── dist/app.html                # Предсобранный однофайловый MCP App UI
├── tests/
│   └── test_forge.py                # Набор тестов unittest без внешних зависимостей
├── docs/                            # Векторные превью интерфейса (ZH и EN)
└── LICENSE                          # Лицензия MIT
```

Запуск локальных тестов:

```bash
python -m unittest discover -s tests -v
```
