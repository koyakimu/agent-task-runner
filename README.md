# Agent Task Runner

Kiro IDEで作成した仕様・タスクを元に、Claude Codeで並行開発するためのフレームワーク。

## 概要

**ハイブリッド構成：**
- **Kiro IDE（ローカル）** → 仕様・タスク作成、デイリースクラム
- **Claude Code（コンテナ）** → Node.jsタスクの並行実行
- **Claude Code（ローカル）** → Swiftタスクの実行（Xcode必要）

```
[Kiro IDEで仕様・タスク作成]
        ↓
[Agent Hookでtasks.md → tasks.yaml自動変換]
        ↓
[リモートリポジトリにpush]
        ↓
[オーケストレーターでスプリント実行]
    ┌───────────────┬───────────────┐
    ↓               ↓               ↓
[Container A]   [Container B]   [Local]
 Node.js #1      Node.js #2      Swift #1
 (Claude Code)   (Claude Code)   (Claude Code)
    ↓               ↓               ↓
[それぞれfeatureブランチでpush]
        ↓
[デイリースクラム（Kiro IDE + 人間）]
  - PRレビュー
  - コンフリクト解消
  - tasks.md更新
        ↓
[次のスプリントへ]
```

## 設計原則

| 項目 | 決定内容 |
|------|----------|
| コンテナの状態管理 | 毎回クリーンclone（再現性重視） |
| タスクの粒度 | Task単位（Kiro IDEのtasks.mdと対応） |
| 仕様の参照方式 | 環境変数で引数として渡す |
| タスクのパース | Agent Hookでtasks.md → tasks.yaml自動変換 |
| オーケストレーター | Python asyncioで並列管理 |
| コンフリクト検知 | スプリント完了時のdiffチェック |
| Node.jsタスク | コンテナで実行（Claude Code） |
| Swiftタスク | ローカルで実行（Claude Code + Xcode） |

## ディレクトリ構成

```
agent-task-runner/
├── README.md
├── pyproject.toml           # パッケージ設定
├── LICENSE
├── src/
│   └── agent_task_runner/
│       ├── __init__.py
│       ├── cli.py           # CLIエントリポイント
│       └── orchestrator.py  # オーケストレーター本体
├── docker/
│   ├── Dockerfile           # Claude Code用イメージ（Node.js + Swift）
│   └── entrypoint.sh        # エントリポイント
├── examples/
│   ├── tasks.yaml.example   # タスク定義のサンプル
│   └── .env.example         # シークレット設定のサンプル
└── .kiro/
    └── hooks/
        └── sync-tasks-yaml.kiro.hook  # 自動変換フック
```

## セットアップ

### 1. インストール

```bash
# uvでインストール（推奨）
uv tool install git+https://github.com/koyakimu/agent-task-runner

# またはpipでインストール
pip install git+https://github.com/koyakimu/agent-task-runner
```

### 2. シークレットの準備

```bash
# プロジェクトディレクトリで
cp path/to/agent-task-runner/examples/.env.example .env.secrets
# .env.secrets を編集してAPIキー等を設定
```

**.env.secrets の内容：**
```bash
# 必須
ANTHROPIC_API_KEY=sk-ant-...
GITHUB_TOKEN=ghp_...

# 任意（MCP用）
BRAVE_API_KEY=...
CONTEXT7_API_KEY=...
```

### 3. Agent Hookの設定（オプション）

Kiro IDEでtasks.md → tasks.yaml自動変換を使う場合：

```bash
mkdir -p .kiro/hooks
cp path/to/agent-task-runner/.kiro/hooks/sync-tasks-yaml.kiro.hook .kiro/hooks/
```

### 4. Dockerイメージのビルド

```bash
# agent-task-runnerのリポジトリで
docker build -f docker/Dockerfile -t agent-claude-code .
```

## 使い方

### スプリントの実行（Node.jsタスク）

```bash
# インストール済みの場合
agent-task-runner \
  --repo https://github.com/your/project.git \
  --branch main \
  --tasks path/to/tasks.yaml \
  --env-file .env.secrets

# uvxで毎回最新版を実行（自動更新）
uvx --from git+https://github.com/koyakimu/agent-task-runner agent-task-runner \
  --repo https://github.com/your/project.git \
  --branch main \
  --tasks path/to/tasks.yaml \
  --env-file .env.secrets
```

**オプション:**

| オプション | 説明 | デフォルト |
|-----------|------|-----------|
| `--repo` | リポジトリURL（必須） | - |
| `--branch` | ベースブランチ | `main` |
| `--tasks` | tasks.yamlのパス | `tasks.yaml` |
| `--env-file` | シークレット設定ファイル | `.env.secrets` |
| `--image` | Dockerイメージ名 | `agent-claude-code` |

### Swiftタスクの実行（ローカル）

Swiftタスクはコンテナで実行できないため、オーケストレーターはスキップします。
ローカルでClaude Codeを使って手動実行してください：

```bash
cd your-project
claude -p "タスク内容..."
```

### 出力例

```
==================================================
Sprint Start: 3 tasks (1 skipped: swift)
==================================================
  - [8] 決済時の在庫連動実装 (nodejs)
  - [9] 管理者機能API実装 (nodejs)
  - [SKIP] [10] SwiftUIコンポーネント実装 (swift) → ローカルで実行してください

▶ Starting: 8 - 決済時の在庫連動実装
▶ Starting: 9 - 管理者機能API実装
✓ Done: 9
✓ Done: 8

==================================================
DAILY SCRUM PROMPT
==================================================
# スプリント完了レポート
...

📋 Saved to: sprint-review.md
```

### デイリースクラム

1. `sprint-review.md` の内容をKiro IDEに貼り付け
2. PRレビュー・コンフリクト解消を議論
3. tasks.mdを更新（完了タスクをdone、次のタスクを調整）
4. 次のスプリントを実行

## ワークフロー

```
┌─────────────────────────────────────────────────────────┐
│                    Sprint Cycle                         │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  1. [計画] Kiro IDE + 人間                              │
│     └─ tasks.md を更新                                  │
│     └─ Agent Hook が tasks.yaml を自動生成              │
│     └─ git push                                         │
│                                                         │
│  2. [実行] agent-task-runner (または uvx ...)          │
│     └─ 依存関係を解決                                   │
│     └─ Node.jsタスクを並列実行（コンテナ）              │
│     └─ Swiftタスクはスキップ（ローカル実行を促す）      │
│     └─ 各タスクがfeatureブランチにpush                  │
│                                                         │
│  3. [ローカル] Swiftタスク実行                          │
│     └─ Claude Code（ローカル）で手動実行                │
│     └─ Xcode + XcodeBuildMCPを活用                      │
│                                                         │
│  4. [完了] スプリント終了                               │
│     └─ コンフリクト検知                                 │
│     └─ sprint-review.md 生成                            │
│                                                         │
│  5. [レビュー] デイリースクラム                         │
│     └─ sprint-review.md を Kiro IDE に貼り付け          │
│     └─ PRレビュー                                       │
│     └─ コンフリクト解消                                 │
│     └─ マージ                                           │
│                                                         │
│  6. 次のスプリントへ → 1 に戻る                         │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

## tasks.yaml スキーマ

```yaml
tasks:
  - id: "8"                           # 必須: タスクID
    title: "決済時の在庫連動実装"      # 必須: タスクタイトル
    status: "pending"                 # pending / running / done / failed
    platform: "nodejs"                # nodejs / swift（省略時はnodejs）
    details:                          # タスクの詳細（サブタスク）
      - "決済成功時の在庫減少処理"
      - "トランザクション管理"
    requirements:                     # 関連する要件ID
      - "4.1"
      - "4.4"
    depends_on:                       # 依存タスクID（これらがdoneになるまで実行されない）
      - "7"
```

## シークレット管理

| シークレット | 用途 | 必須 |
|-------------|------|------|
| `ANTHROPIC_API_KEY` | Claude Code認証 | ✅ |
| `GITHUB_TOKEN` | Git clone/push | ✅ |
| `BRAVE_API_KEY` | Web検索MCP | |
| `CONTEXT7_API_KEY` | Context7 MCP | |

## トラブルシューティング

### タスクが実行されない

- `tasks.yaml` の `status` が `pending` になっているか確認
- `depends_on` のタスクが全て `done` になっているか確認
- `platform` が `swift` になっていないか確認（Swiftはスキップされる）

### コンテナが失敗する

- `sprint-review.md` のエラーメッセージを確認
- `.env.secrets` のAPIキーが正しいか確認
- コンテナログを確認: `docker logs <container_id>`

### Git pushが失敗する

- `GITHUB_TOKEN` が正しいか確認
- トークンに `repo` スコープがあるか確認

### コンフリクトが多発する

- タスクの粒度を見直す（より独立性の高い単位に分割）
- 共通で触るファイルは先に1タスクで対応してからdependsに追加

## 今後の拡張予定

- [ ] Slack/Discord通知
- [ ] Web UI（ダッシュボード）
- [ ] タスク自動リトライ
- [ ] コンフリクト自動解消の提案
- [ ] macOSセルフホストランナー対応（Swiftタスクのリモート実行）
