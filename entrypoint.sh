#!/bin/bash
set -e

# 環境変数の確認
: "${REPO_URL:?REPO_URL is required}"
: "${BASE_BRANCH:?BASE_BRANCH is required}"
: "${TASK_BRANCH:?TASK_BRANCH is required}"
: "${TASK_ID:?TASK_ID is required}"
: "${TASK_CONTENT:?TASK_CONTENT is required}"
: "${ANTHROPIC_API_KEY:?ANTHROPIC_API_KEY is required}"
: "${GITHUB_TOKEN:?GITHUB_TOKEN is required}"

echo "=================================="
echo "Task: ${TASK_ID}"
echo "Branch: ${TASK_BRANCH}"
echo "=================================="

# Git認証の設定（HTTPS）
git config --global url."https://${GITHUB_TOKEN}@github.com/".insteadOf "https://github.com/"

# リポジトリをクローン
echo "Cloning repository..."
git clone "${REPO_URL}" /workspace
cd /workspace

# ベースブランチから新しいブランチを作成
echo "Creating branch ${TASK_BRANCH} from ${BASE_BRANCH}..."
git checkout "${BASE_BRANCH}"
git pull origin "${BASE_BRANCH}"
git checkout -b "${TASK_BRANCH}"

# プロンプトファイルを作成
cat > /tmp/task-prompt.md << 'PROMPT_EOF'
# タスク実行指示

以下のタスクを実行してください。

## タスク内容
PROMPT_EOF

echo "${TASK_CONTENT}" >> /tmp/task-prompt.md

cat >> /tmp/task-prompt.md << 'PROMPT_EOF'

## 指示
1. 上記のタスクを実装してください
2. 必要に応じてテストも追加してください
3. コードの品質を確保してください（lint、型チェックなど）
4. 実装が完了したら、変更をコミットしてください
5. コミットメッセージは明確で具体的にしてください

## 注意事項
- 既存のコードスタイルに従ってください
- 破壊的な変更は避けてください
- 不明な点があれば、安全な選択をしてください
PROMPT_EOF

echo ""
echo "Task prompt:"
echo "---"
cat /tmp/task-prompt.md
echo "---"
echo ""

# Claude Codeを実行（非対話モード）
echo "Running Claude Code..."
claude -p "$(cat /tmp/task-prompt.md)" \
    --allowedTools "Edit,Write,Bash,Read,Glob,Grep" \
    --dangerously-skip-permissions \
    --output-format text

# 変更をコミット（未コミットの変更がある場合）
if [ -n "$(git status --porcelain)" ]; then
    echo ""
    echo "Committing changes..."
    git add -A
    
    # コミットメッセージを生成
    COMMIT_MSG="[Task ${TASK_ID}] $(echo "${TASK_CONTENT}" | head -n 1)"
    git commit -m "${COMMIT_MSG}"
else
    echo ""
    echo "No changes to commit."
fi

# リモートにプッシュ
echo ""
echo "Pushing branch ${TASK_BRANCH}..."
git push -u origin "${TASK_BRANCH}"

echo ""
echo "=================================="
echo "Task ${TASK_ID} completed!"
echo "Branch: ${TASK_BRANCH}"
echo "=================================="
