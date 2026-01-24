# Agent Task Runner

Kiro IDEで作成した仕様・タスクを元に、Claude Codeで並行開発するためのフレームワーク。

## 概要

**ローカル実行方式：**
- **Kiro IDE（ローカル）** → 仕様・タスク作成、デイリースクラム
- **Claude Code（ローカル）** → git worktreeを使用した並行実行

```
[Kiro IDEで仕様・タスク作成]
        ↓
[Agent Hookでtasks.md → tasks.yaml自動変換]
        ↓
[オーケストレーターでスプリント実行]
    ┌───────────────┬───────────────┬───────────────┐
    ↓               ↓               ↓               ↓
[Worktree A]    [Worktree B]    [Worktree C]    [Local]
 task-1          task-2          task-3          Swift
 (Claude Code)   (Claude Code)   (Claude Code)   (手動)
    ↓               ↓               ↓               ↓
[それぞれfeatureブランチでcommit/push]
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
| 実行環境 | ローカル（git worktree使用） |
| タスクの粒度 | Task単位（Kiro IDEのtasks.mdと対応） |
| 仕様の参照方式 | プロンプトとして直接渡す |
| タスクのパース | Agent Hookでtasks.md → tasks.yaml自動変換 |
| オーケストレーター | Python asyncioで並列管理 |
| コンフリクト検知 | スプリント完了時のdiffチェック |
| Swiftタスク | ローカルで手動実行（Claude Code + Xcode） |

## ディレクトリ構成

```
agent-task-runner/
├── README.md
├── pyproject.toml           # パッケージ設定
├── LICENSE
├── orchestrator.py          # オーケストレーター本体
├── examples/
│   ├── tasks.yaml.example   # タスク定義のサンプル
│   └── .env.example         # シークレット設定のサンプル
└── .kiro/
    └── hooks/
        └── sync-tasks-yaml.kiro.hook  # 自動変換フック
```

## セットアップ

### 前提条件

- Python 3.11以上
- Git 2.5以上（git worktree機能）
- Claude Code CLI（`claude`コマンド）がインストール済み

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

# プッシュ時のみ必須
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

## 使い方

### 基本的な使用方法

```bash
agent-task-runner \
  --repo /path/to/my-project \
  --branch main \
  --tasks tasks.yaml \
  --env-file .env.secrets
```

### プッシュなし（ローカルテスト用）

```bash
agent-task-runner \
  --repo /path/to/my-project \
  --branch main \
  --tasks tasks.yaml \
  --env-file .env.secrets \
  --no-push
```

### Worktreeを保持（デバッグ用）

```bash
agent-task-runner \
  --repo /path/to/my-project \
  --branch main \
  --tasks tasks.yaml \
  --env-file .env.secrets \
  --no-cleanup
```

### カスタムWorktreeディレクトリを指定

```bash
agent-task-runner \
  --repo /path/to/my-project \
  --branch main \
  --tasks tasks.yaml \
  --env-file .env.secrets \
  --worktree-dir /tmp/worktrees
```

**オプション:**

| オプション | 説明 | デフォルト |
|-----------|------|-----------|
| `--repo` | ローカルリポジトリのパス（必須） | - |
| `--branch` | ベースブランチ | `main` |
| `--tasks` | tasks.yamlのパス | `tasks.yaml` |
| `--env-file` | シークレット設定ファイル | `.env.secrets` |
| `--worktree-dir` | Worktree作成先ディレクトリ | `<repo>/.worktrees` |
| `--no-push` | プッシュをスキップ | - |
| `--no-cleanup` | Worktreeを削除しない | - |
| `--output` | レビュープロンプトの出力先 | `sprint-review.md` |

### Swiftタスクの実行（ローカル手動）

Swiftタスクはオーケストレーターではスキップされます。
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
│                                                         │
│  2. [実行] agent-task-runner                            │
│     └─ 依存関係を解決                                   │
│     └─ 各タスクをgit worktreeで並列実行                 │
│     └─ 各worktreeでClaude Codeを実行                    │
│     └─ 変更をコミット・プッシュ                         │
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
| `GITHUB_TOKEN` | Git push（--no-pushなら不要） | プッシュ時のみ |
| `BRAVE_API_KEY` | Web検索MCP | |
| `CONTEXT7_API_KEY` | Context7 MCP | |

## トラブルシューティング

### タスクが実行されない

- `tasks.yaml` の `status` が `pending` になっているか確認
- `depends_on` のタスクが全て `done` になっているか確認
- `platform` が `swift` になっていないか確認（Swiftはスキップされる）

### Claude Codeが失敗する

- `sprint-review.md` のエラーメッセージを確認
- `ANTHROPIC_API_KEY` が正しいか確認
- `claude` コマンドがPATHに通っているか確認

### Git pushが失敗する

- `GITHUB_TOKEN` が正しいか確認
- トークンに `repo` スコープがあるか確認
- `--no-push` オプションでローカルテストを試す

### Worktree作成が失敗する

- 同名のブランチが既に存在していないか確認
- 同じworktreeパスが既に使われていないか確認
- `git worktree list` で状態を確認

### コンフリクトが多発する

- タスクの粒度を見直す（より独立性の高い単位に分割）
- 共通で触るファイルは先に1タスクで対応してからdependsに追加

## 今後の拡張予定

- [ ] Slack/Discord通知
- [ ] Web UI（ダッシュボード）
- [ ] タスク自動リトライ
- [ ] コンフリクト自動解消の提案
