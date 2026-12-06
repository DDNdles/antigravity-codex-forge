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
  <strong>日本語</strong> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.pt.md">Português</a> ·
  <a href="README.ru.md">Русский</a>
</p>
<p>
  <a href="#概要">01 概要</a> &nbsp;&nbsp;
  <a href="#インストールと使い方">02 インストール</a> &nbsp;&nbsp;
  <a href="#mcp-ツールとスキル">03 ツールとスキル</a> &nbsp;&nbsp;
  <a href="#アーキテクチャ">04 アーキテクチャ</a> &nbsp;&nbsp;
  <a href="#リポジトリ構成">05 リポジトリ構成</a>
</p>
</div>

**Google Antigravity** 向けの**ネイティブ Codex サブエージェントプラグイン**（SEP-1865 MCP App）です。ローカルの `codex app-server --stdio` に直接接続し、思考過程・シェルコマンド実行・ファイル Diff・Markdown 出力を **Antigravity ネイティブ UI を 1:1 で再現した右サイドペイン（`aux_pane`）** にリアルタイム表示します。永続的な `thread_id` の再利用、実行中の `turn/steer` による軌道修正、パネル下部からの Codex 登録モデル・思考強度・サンドボックス権限の即時切り替えに対応しています。

<p align="center">
  <img alt="Codex Forge 右サイドペインのプレビュー" src="../../docs/preview.svg" width="100%" />
</p>

> **クリーンで非侵入な設計境界**：[MIT License](../../LICENSE) で公開され、**ホスト改変ゼロ（`.asar` パッチなし・CDP 注入なし）、Python 標準ライブラリのみのバックエンド（pip 依存 0）、単一ファイル自己完結型 HTML UI（外部 CDN なし）**を実現しています。デフォルトは純粋なネイティブサブエージェントとして動作し、オプションの多段階 9.5/10 ワークフロー（`codex-forge-workflow`）はオーケストレーション層のみで動作し、余分な UI 要素を一切追加しません。

<img alt="01" src="../assets/route-01.svg" width="100%" />

## 概要

| 比較項目 | 一般的な Codex MCP | 外部ターミナルで手動実行 | `antigravity-codex-forge` |
| --- | --- | --- | --- |
| **実行形態** | 単発ブロック実行・タイムアウトしやすい | Antigravity の文脈から分断 | **永続的な Antigravity ネイティブサブエージェント** |
| **リアルタイム表示** | なし（完了後に長文出力） | 生のターミナルログ | **1:1 再現の Antigravity ストリーミング右パネル (`aux_pane`)** |
| **スレッド継続性** | 呼び出しごとにリセット | 手動でセッション再開 | **同一 `thread_id` を永続再利用してシームレスに継続** |
| **実行中の介入** | 不可 | Ctrl+C でやり直し | **ライブ `turn/steer` 軌道修正 + `turn/interrupt` 中断** |
| **モデルと権限切替** | 設定ファイルを手動編集 | CLI 引数で指定 | **パネル下部のネイティブカードで Codex モデル・思考強度・権限を即時切替** |
| **長時間タスクと文脈制御** | MCP タイムアウト・ログ肥大化 | 手動コピー＆ペースト | **`forge_wait_stage` 継続待機 + 検証レシート + オンデマンド Trace 調査** |

- **デフォルトはネイティブサブエージェント動作**：`forge_invoke` は Antigravity 標準の `invoke_subagent` / `send_message` と同じ操作感を提供し、`run_id` を省略すれば新規起動、指定すれば同一 `thread_id` で継続します。ターン終了時は強制インタビューや採点 UI なしで素直に `completed` になります。
- **ヘッダーセッション切替と Antigravity プロジェクト同期**：ヘッダー左上の `Codex Forge ⌄` ポップオーバーからネストされたサイドバーなしで複数セッションを切替・新規作成可能。空のホーム画面は `~/.gemini/config/projects/*.json` からローカルの Antigravity プロジェクトを自動読み込みし、検索・切替に対応します。
- **リアルタイム承認カードとネイティブ下部コンポーザー**：
  - **対話式 `on-request` 承認**：`Workspace` / `Read-only` 権限で承認が必要なコマンドや変更が発生すると、コンポーザー上部に `Allow / Deny` 承認カードを即時表示します。
  - **モデル＆思考強度ピッカー**：`~/.codex/config.toml`、`model_catalog_json`、および `codex app-server` の `model/list` を自動読み込みし、**Codex 登録済みモデルのみ**を表示。ホバーメニューでモデルごとの思考強度（`None / Low / Medium / High / Extra High / Max / Ultra`）を切り替えられます。
  - **ローカル権限・コンテキスト・テーマ**：`Read-only` / `Workspace` / `Auto` / `Full Access` を Codex の実 `sandbox` と `approval_policy` に直結し、`+`（`@` / `/`）挿入やダーク／ライトテーマ・内蔵 `Google Sans Flex` に対応します。
- **決定的な検証レシート（Verification Receipt）**：各ターン終了時に変更ファイルの実サイズ（0 バイトや欠損ファイルの警告付き）、終了コード非ゼロのコマンド、不審なエラー手がかりを自動集計。オーケストレーターは必要な時だけ Trace や Diff を参照でき、メイン会話のコンテキスト肥大化を防ぎます。

<img alt="02" src="../assets/route-02.svg" width="100%" />

## インストールと使い方

### 動作要件

| 依存環境 | 要件 | 補足 |
| --- | --- | --- |
| Google Antigravity | MCP App（SEP-1865）対応 | `~/.gemini/config/plugins/` 配下から自動検出 |
| Python | `>= 3.11`（`3.13` 推奨） | 標準ライブラリのみ（`tomllib` 使用）、**pip 依存ゼロ** |
| OpenAI Codex CLI | `codex app-server --stdio` 対応 | `codex` / `codex.exe` に PATH が通り認証済みであること |

### ワンコマンド導入（ビルド済み UI 同梱・そのまま利用可能）

リポジトリにはビルド済みの単一ファイルフロントエンド `ui/dist/app.html` が含まれているため、Antigravity のプラグインディレクトリへクローンするだけで即座に動作します。

**Windows (PowerShell)**：

```powershell
git clone https://github.com/DDNdles/antigravity-codex-forge.git "$env:USERPROFILE\.gemini\config\plugins\codex-forge"
```

**macOS / Linux**：

```bash
git clone https://github.com/DDNdles/antigravity-codex-forge.git ~/.gemini/config/plugins/codex-forge
# `python` コマンドがなく `python3` のみの環境では mcp_config.json を自動で切り替えます:
command -v python >/dev/null 2>&1 || python3 -c 'import pathlib; p = pathlib.Path.home()/".gemini/config/plugins/codex-forge/mcp_config.json"; p.write_text(p.read_text().replace("\"python\"", "\"python3\""))'
```

導入後の手順：
1. Antigravity の **Plugins Manager** で **Codex Forge** を有効化（または MCP サーバーを再読み込み）します。
2. メインチャットから Codex へタスクを委任するか、右サイドペイン右上の **`+` → Codex Forge** からパネルを開いて直接やり取りできます。

### フロントエンドをソースから再ビルド（任意）

```bash
cd ui
npm install
npm run typecheck
npm run build
```

> `run_server.py` は `resources/read` ごとにディスクから `ui/dist/app.html` を直接読み込むため、フロントエンド変更後はパネルを開き直すだけで反映されます。Python 側を変更した場合はプラグイン管理で一度オン・オフしてください。

<img alt="03" src="../assets/route-03.svg" width="100%" />

## MCP ツールとスキル

すべてのツールは `codex-forge_forge` プラグイン MCP サーバー配下で公開されます（フロントエンド専用の `forge_app_*` ツールはモデルのコンテキストを消費しません）。

### デフォルトのネイティブサブエージェントツール

| ツール | 役割 | 説明 |
| --- | --- | --- |
| `forge_invoke` | **メイン入口**：Codex の起動・メッセージ送信 | `run_id` 省略で新規起動、既存 `run_id` 指定で同一 `thread_id` を継続 |
| `forge_open_panel` | 右サイドペインの起動・更新 | `aux_pane` エントリポイントを開きライブ表示と直接チャットを提供 |
| `forge_wait_stage` | 長時間タスクのタイムアウト回避待機 | `wait_sec`（既定 120 秒）超過で `status: "running"` が返った際に待機を継続 |
| `forge_steer` | 実行中のリアルタイム軌道修正・中断 | 実行中ターンへ `turn/steer` を送信、または `turn/interrupt` で即時停止 |
| `forge_search_trace` | 永続 Trace のオンデマンド検索 | 正規表現・キーワード・イベント種別・`only_errors` でログを絞り込み |
| `forge_read_trace` | 個別イベント・Diff のページ取得 | `event_id` や `file_path` 指定でコマンド全出力や Unified Diff を閲覧 |

### 独立したオプション Workflow Skill：`codex-forge-workflow`（多段階 9.5/10 品質ゲート）

このプラグインには責務を分離した 2 つのスキルが同梱されています。通常時は純粋なネイティブサブエージェント用スキル [skills/codex-forge/SKILL.md](../../skills/codex-forge/SKILL.md) が使われ、厳格な多段階マイルストーン計画や 10 点減点方式（9.5/10 合格ライン）を**明示的に指定した場合のみ** [skills/codex-forge-workflow/SKILL.md](../../skills/codex-forge-workflow/SKILL.md) が起動します。

- `forge_create_run(..., mode="review_preset", stages=[...], target_score=9.5)` で 2〜4 個の独立検証可能なマイルストーンを定義します。
- `forge_run_stage` により単一の永続 `thread_id` 上で各段階の実装・修正を行い、`forge_record_review` で減点項目と合否を記録します。
- **追加 UI ゼロ**：すべて Gemini ↔ Codex 間のオーケストレーション層で完結し、サイドペインにはスコアバッジや承認ボタンを一切増やしません。

<img alt="04" src="../assets/route-04.svg" width="100%" />

## アーキテクチャ

```text
Antigravity メインチャット (Gemini)
        │  MCP ツール呼び出し (forge_invoke / forge_open_panel / forge_steer / ...)
        ▼
server/run_server.py (ThreadPool 並列 SEP-1865 MCP App Stdio サーバー)
   ├──► server/app_server_client.py ──► ローカル codex app-server --stdio (永続 thread_id)
   ├──► server/run_manager.py       ──► Codex モデル一覧・ライブ設定・状態管理
   ├──► server/trace_store.py       ──► 永続 Trace・増分カーソル・決定的な検証レシート
   └──► ui/dist/app.html            ──► 右 aux_pane 1:1 ネイティブストリーミング UI
```

- **非ブロッキング並列処理**：`run_server.py` は `ThreadPoolExecutor` で JSON-RPC リクエストを並列ディスパッチするため、`forge_invoke` や `forge_wait_stage` の待機中でも UI ポーリング（`forge_app_state`）やユーザーによる途中介入（`forge_app_user_action`）が遅延しません。
- **データ分離**：実行時の Trace とメタデータは Antigravity が割り当てる `${PLUGIN_DATA}` に保存され、ソースリポジトリを汚しません。

<img alt="05" src="../assets/route-05.svg" width="100%" />

## リポジトリ構成

```text
antigravity-codex-forge/
├── plugin.json                      # Antigravity プラグインマニフェスト
├── mcp_config.json                  # ポータブル MCP App 設定 (${PLUGIN_ROOT} / ${PLUGIN_DATA})
├── assets/
│   └── logo.svg                     # Google 4 色グラデーションの Codex 6 弁花アイコン
├── skills/
│   ├── codex-forge/
│   │   └── SKILL.md                 # デフォルトスキル：ネイティブ Codex サブエージェント
│   └── codex-forge-workflow/
│       └── SKILL.md                 # オプション Workflow スキル：多段階 9.5/10 品質ゲート
├── server/
│   ├── app_server_client.py         # codex app-server --stdio 双方向 JSON-RPC クライアント
│   ├── run_manager.py               # 永続スレッド管理・Codex モデル登録・ライブ設定
│   ├── run_server.py                # Python 標準ライブラリ並列 SEP-1865 MCP App サーバー
│   └── trace_store.py               # Trace 永続化・Diff 保存・検証レシート生成
├── ui/
│   ├── src/                         # 1:1 Antigravity ネイティブ UI ソース (TS / CSS / HTML)
│   ├── build.mjs                    # 単一ファイル・ゼロ CDN バンドラー
│   └── dist/app.html                # ビルド済み単一ファイル MCP App UI（クローン即利用可）
├── tests/
│   └── test_forge.py                # 外部依存ゼロの unittest テストスイート
├── docs/                            # ベクター UI プレビュー (ZH / EN)
└── LICENSE                          # MIT License
```

ローカル単体テストの実行：

```bash
python -m unittest discover -s tests -v
```
