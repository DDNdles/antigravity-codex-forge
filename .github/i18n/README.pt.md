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
  <strong>Português</strong> ·
  <a href="README.ru.md">Русский</a>
</p>
<p>
  <a href="#visão-geral">01 Visão geral</a> &nbsp;&nbsp;
  <a href="#instalação-e-uso">02 Instalação</a> &nbsp;&nbsp;
  <a href="#ferramentas-mcp-e-skills">03 Ferramentas e Skills</a> &nbsp;&nbsp;
  <a href="#arquitetura">04 Arquitetura</a> &nbsp;&nbsp;
  <a href="#estrutura-do-repositório">05 Repositório</a>
</p>
</div>

**Execute o OpenAI Codex localmente como subagente nativo do Google Antigravity** por meio de um plugin MCP App SEP-1865 puro. Conecta-se diretamente ao `codex app-server --stdio` e exibe raciocínio, comandos de shell, diffs de arquivos e respostas em Markdown em um **painel lateral direito nativo 1:1 do Antigravity (`aux_pane`)**, com reutilização persistente de `thread_id`, ajuste de rota ao vivo via `turn/steer` e troca imediata de modelos Codex registrados, esforço de raciocínio e permissões de sandbox.

<p align="center">
  <img alt="Prévia do painel lateral do Codex Forge" src="../../docs/preview.svg" width="100%" />
</p>

> **Limite limpo e não invasivo**: Licenciado sob [MIT](../../LICENSE), com **zero patches no host (sem edição de `.asar`, sem injeção CDP), backend puro em biblioteca padrão Python (0 dependências pip) e interface HTML autocontida em arquivo único (0 CDNs externos)**. Por padrão atua como um subagente nativo puro; o workflow opcional em múltiplas etapas 9,5/10 (`codex-forge-workflow`) roda estritamente na camada de orquestração e não adiciona nenhum elemento visual extra.

<img alt="01" src="../assets/route-01.svg" width="100%" />

## Visão geral

| Dimensão | MCP Codex genérico | Terminal externo | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **Modelo de execução** | Chamada bloqueante única, sujeita a timeout | Fora do contexto do Antigravity | **Subagente nativo persistente do Antigravity** |
| **UI em tempo real** | Nenhuma até concluir | Saída bruta de terminal | **Painel lateral nativo 1:1 em streaming (`aux_pane`)** |
| **Continuidade da thread** | Reinicia a cada chamada | Retomada manual | **`thread_id` persistente em todas as continuações** |
| **Controle em execução** | Nenhum | Reinício com Ctrl+C | **`turn/steer` ao vivo + `turn/interrupt` imediato** |
| **Modelo e permissões** | Editar config manualmente | Flags de CLI | **Cartões nativos para modelos Codex, esforço e permissões** |
| **Tarefas longas e contexto** | Timeouts MCP / excesso de logs | Copiar e colar manual | **Continuação via `forge_wait_stage` + recibo determinístico + trace sob demanda** |

- **Subagente nativo por padrão**: `forge_invoke` segue o mesmo padrão de `invoke_subagent` / `send_message` — omita `run_id` para iniciar um novo subagente persistente ou informe um `run_id` existente para continuar a mesma thread. Os turnos terminam de forma limpa em `completed`, sem entrevistas obrigatórias nem telas de pontuação.
- **Seletor de sessões no cabeçalho e sincronização de projetos**: Clique em `Codex Forge ⌄` para alternar ou criar sessões persistentes sem barra lateral aninhada; a tela inicial lê seus projetos reais do Antigravity em `~/.gemini/config/projects/*.json` com busca instantânea.
- **Aprovações interativas e cartões nativos do compositor**:
  - **Aprovação `on-request` ao vivo**: Pedidos de confirmação de comandos ou gravações em `Workspace` / `Read-only` exibem um cartão nativo `Allow / Deny` acima do compositor.
  - **Seletor de modelos e esforço**: Lê `~/.codex/config.toml`, `model_catalog_json` e `model/list`, exibindo **somente modelos registrados no Codex** com submenu ao passar o mouse para o esforço de raciocínio (`None / Low / Medium / High / Extra High / Max / Ultra`).
  - **Permissões, contexto e temas**: Mapeia `Read-only`, `Workspace`, `Auto` e `Full Access` para `sandbox` e `approval_policy` reais, oferece inserção `+` (`@` / `/`) e suporte completo a temas claro/escuro com fonte `Google Sans Flex` embutida.
- **Recibo de verificação determinístico (Verification Receipt)**: Cada turno gera um resumo objetivo em disco (tamanho real dos arquivos, alertas de arquivos de 0 B ou ausentes, comandos com código de saída diferente de zero e indícios suspeitos), mantendo o contexto do chat principal enxuto e confiável.

<img alt="02" src="../assets/route-02.svg" width="100%" />

## Instalação e uso

### Requisitos

| Dependência | Requisito | Observações |
| --- | --- | --- |
| Google Antigravity | Suporte a MCP App (SEP-1865) | Descoberta automática em `~/.gemini/config/plugins/` |
| Python | `>= 3.11` (`3.13` recomendado) | Apenas biblioteca padrão (`tomllib`), **0 dependências pip** |
| OpenAI Codex CLI | Suporte a `codex app-server --stdio` | `codex` / `codex.exe` no `PATH` e autenticado |

### Instalação em um comando (UI pré-compilada incluída)

O repositório já inclui o arquivo único pré-compilado `ui/dist/app.html`, bastando clonar diretamente na pasta de plugins do Antigravity:

**Windows (PowerShell)**:

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**:

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# Se o sistema tiver apenas `python3` (sem `python`), ajuste o mcp_config.json automaticamente:
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

Em seguida:
1. Ative o **Codex Forge** no **Plugins Manager** do Antigravity (ou recarregue os servidores MCP).
2. Peça ao Antigravity para delegar uma tarefa ao Codex ou abra **`+` → Codex Forge** no painel lateral para conversar diretamente.

### Recompilar o frontend a partir do código-fonte (opcional)

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> `run_server.py` lê `ui/dist/app.html` diretamente do disco a cada `resources/read`; basta reabrir o painel para ver alterações no frontend. Após mudanças em Python, desative e reative o plugin.

<img alt="03" src="../assets/route-03.svg" width="100%" />

## Ferramentas MCP e Skills

Todas as ferramentas ficam sob o servidor MCP `codex-forge_forge` (além das ferramentas internas `forge_app_*` ocultas para o modelo).

### Ferramentas nativas padrão

| Ferramenta | Finalidade | Observações |
| --- | --- | --- |
| `forge_invoke` | **Entrada principal**: invocar ou continuar o Codex | Sem `run_id` inicia novo subagente; com `run_id` continua na mesma `thread_id` |
| `forge_open_panel` | Abrir ou atualizar o painel lateral | Expõe o ponto de entrada `aux_pane` para streaming e chat direto |
| `forge_wait_stage` | Continuação anti-timeout | Retoma a espera sempre que um turno longo retorna `status: "running"` |
| `forge_steer` | Ajuste de rota ou parada ao vivo | Envia `turn/steer` ou interrompe imediatamente com `turn/interrupt` |
| `forge_search_trace` | Busca sob demanda no trace | Filtra eventos persistidos por regex, tipo ou `only_errors` |
| `forge_read_trace` | Leitura paginada de logs e diffs | Inspeciona saídas completas ou unified diffs por `event_id` / `file_path` |

### Workflow Skill separado: `codex-forge-workflow` (Workflow multi-etapas 9,5/10)

O plugin entrega dois skills independentes: [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) para delegação nativa padrão e [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md), ativado **somente quando você solicita explicitamente** planejamento por marcos com avaliação rigorosa por dedução em 10 pontos:

- Define de 2 a 4 etapas verificáveis com `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)`.
- Despacha etapas e rodadas de revisão na mesma `thread_id` persistente via `forge_run_stage`, registrando deduções com `forge_record_review`.
- **Zero UI extra**: roda estritamente na camada de orquestração Gemini ↔ Codex, sem adicionar cápsulas de nota ou botões de aprovação ao painel.

<img alt="04" src="../assets/route-04.svg" width="100%" />

## Arquitetura

```text
Chat principal do Antigravity (Gemini)
        │  Chamadas MCP (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (Servidor Stdio SEP-1865 MCP App concorrente com ThreadPool)
   ├──► server/app_server_client.py ──► codex app-server --stdio local (thread_id persistente)
   ├──► server/run_manager.py       ──► Registro de modelos Codex / config ao vivo / estados
   ├──► server/trace_store.py       ──► Trace persistido + Verification Receipt determinístico
   └──► ui/dist/app.html            ──► Painel direito aux_pane 1:1 em streaming nativo
```

- **Concorrência sem bloqueio**: `run_server.py` distribui requisições JSON-RPC com `ThreadPoolExecutor`, garantindo resposta instantânea para atualização da UI (`forge_app_state`) e ações do usuário (`forge_app_user_action`) mesmo durante chamadas longas.
- **Isolamento de dados**: Os traces de execução são gravados em `${PLUGIN_DATA}`, separados do repositório de código.

<img alt="05" src="../assets/route-05.svg" width="100%" />

## Estrutura do repositório

```text
antigravity-codex-forge/
├── plugin.json                      # Manifesto do plugin Antigravity
├── mcp_config.json                  # Configuração portátil MCP App (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Ícone flor Codex de 6 pétalas com gradiente Google 4 cores
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # Skill padrão: subagente nativo Codex
│   └── codex-forge-workflow/
│       └── SKILL.md                 # Workflow Skill opcional: orquestração multi-etapas 9,5/10
├── server/
│   ├── app_server_client.py         # Cliente JSON-RPC bidirecional codex app-server --stdio
│   ├── run_manager.py               # Threads persistentes, registro de modelos e config ao vivo
│   ├── run_server.py                # Servidor SEP-1865 MCP App concorrente (stdlib Python)
│   └── trace_store.py               # Persistência de traces, diffs e recibos de verificação
├── ui/
│   ├── src/                         # Código-fonte da UI nativa 1:1 (TS / CSS / HTML)
│   ├── build.mjs                    # Empacotador de arquivo único sem CDNs
│   └── dist/app.html                # Bundle pré-compilado pronto para uso
├── tests/
│   └── test_forge.py                # Suíte unittest sem dependências externas
├── docs/                            # Prévias vetoriais da UI (ZH & EN)
└── LICENSE                          # Licença MIT
```

Executar testes locais:

```bash
python -m unittest discover -s tests -v
```
