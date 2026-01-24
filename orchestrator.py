#!/usr/bin/env python3
"""
Parallel Agent Development Orchestrator

Claude Codeでタスクを並列実行するオーケストレーター。
git worktreeを使用して独立したワーキングディレクトリで各タスクを実行し、
スプリント単位で完了後にデイリースクラム用のプロンプトを生成する。

Note: Swiftタスクはローカルで実行する必要があるため、スキップされます。
"""

import asyncio
import argparse
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import yaml


class TaskStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class Platform(Enum):
    NODEJS = "nodejs"
    SWIFT = "swift"


@dataclass
class Task:
    id: str
    title: str
    status: TaskStatus
    platform: Platform
    details: list[str]
    requirements: list[str]
    depends_on: list[str]


@dataclass
class TaskResult:
    task_id: str
    success: bool
    error: str | None = None
    branch: str | None = None


def load_env_file(env_file: str) -> dict[str, str]:
    """Load environment variables from a file."""
    env_vars = {}
    if not Path(env_file).exists():
        return env_vars

    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, value = line.split("=", 1)
                env_vars[key.strip()] = value.strip()

    return env_vars


def _generate_prompt(task: Task) -> str:
    """Claude Code用のプロンプトを生成"""
    prompt_parts = [task.title]
    if task.details:
        prompt_parts.append("\n\n## 詳細")
        for detail in task.details:
            prompt_parts.append(f"- {detail}")
    if task.requirements:
        prompt_parts.append("\n\n## 関連要件")
        prompt_parts.append(", ".join(task.requirements))
    return "\n".join(prompt_parts)


async def _commit_changes(worktree_path: Path, task: Task) -> bool:
    """worktree内の変更をコミット。変更があればTrue、なければFalseを返す"""
    # Check for changes
    proc = await asyncio.create_subprocess_exec(
        "git", "status", "--porcelain",
        cwd=worktree_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()

    if not stdout.decode().strip():
        return False  # No changes to commit

    # Stage all changes
    proc = await asyncio.create_subprocess_exec(
        "git", "add", "-A",
        cwd=worktree_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await proc.wait()

    # Commit
    commit_message = f"[Task {task.id}] {task.title}"
    proc = await asyncio.create_subprocess_exec(
        "git", "commit", "-m", commit_message,
        cwd=worktree_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await proc.wait()

    return proc.returncode == 0


async def _push_branch(worktree_path: Path, branch: str, env_vars: dict) -> bool:
    """ブランチをリモートにプッシュ。成功時True"""
    # Set up git credentials if GITHUB_TOKEN is provided
    env = os.environ.copy()
    if "GITHUB_TOKEN" in env_vars:
        env["GIT_ASKPASS"] = "echo"
        env["GIT_USERNAME"] = "x-access-token"
        env["GIT_PASSWORD"] = env_vars["GITHUB_TOKEN"]

    proc = await asyncio.create_subprocess_exec(
        "git", "push", "-u", "origin", branch,
        cwd=worktree_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    stdout, stderr = await proc.communicate()

    return proc.returncode == 0


async def _cleanup_worktree(repo_path: str, worktree_path: Path) -> None:
    """worktreeを削除"""
    proc = await asyncio.create_subprocess_exec(
        "git", "worktree", "remove", "--force", str(worktree_path),
        cwd=repo_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await proc.wait()


def load_tasks(yaml_path: str) -> dict[str, Task]:
    """tasks.yamlからタスクを読み込む"""
    with open(yaml_path) as f:
        data = yaml.safe_load(f)

    tasks = {}
    for t in data.get("tasks", []):
        # platformの判定（省略時はnodejs）
        platform_str = t.get("platform", "nodejs").lower()
        try:
            platform = Platform(platform_str)
        except ValueError:
            platform = Platform.NODEJS
        
        task = Task(
            id=str(t["id"]),
            title=t["title"],
            status=TaskStatus(t.get("status", "pending")),
            platform=platform,
            details=t.get("details", []),
            requirements=t.get("requirements", []),
            depends_on=[str(d) for d in t.get("depends_on", [])],
        )
        tasks[task.id] = task

    return tasks


def get_runnable_tasks(tasks: dict[str, Task]) -> tuple[list[Task], list[Task]]:
    """
    依存が全て完了しているpendingタスクを返す。
    
    Returns:
        tuple: (実行可能なタスク, スキップするSwiftタスク)
    """
    runnable = []
    skipped_swift = []

    for task in tasks.values():
        if task.status != TaskStatus.PENDING:
            continue

        # 依存タスクが全てdoneかチェック
        deps_done = all(
            tasks[dep].status == TaskStatus.DONE
            for dep in task.depends_on
            if dep in tasks
        )

        if deps_done:
            if task.platform == Platform.SWIFT:
                skipped_swift.append(task)
            else:
                runnable.append(task)

    return runnable, skipped_swift


async def run_task(
    task: Task,
    repo_path: str,
    base_branch: str,
    worktree_dir: str,
    env_vars: dict[str, str],
    push: bool = True,
    cleanup: bool = True,
) -> TaskResult:
    """1タスクをworktreeで実行"""

    task_branch = f"task-{task.id}"
    worktree_path = Path(worktree_dir) / task_branch

    print(f"▶ Starting: [{task.id}] {task.title}")

    # 1. Create worktree with new branch
    proc = await asyncio.create_subprocess_exec(
        "git", "worktree", "add", str(worktree_path), "-b", task_branch, base_branch,
        cwd=repo_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        error_msg = stderr.decode().strip()[-500:]
        print(f"✗ Failed to create worktree: [{task.id}] {task.title}")
        return TaskResult(
            task_id=task.id,
            success=False,
            error=f"Failed to create worktree: {error_msg}",
            branch=task_branch,
        )

    try:
        # 2. Run claude -p in worktree
        prompt = _generate_prompt(task)

        # Set up environment for Claude
        env = os.environ.copy()
        for key, value in env_vars.items():
            env[key] = value

        proc = await asyncio.create_subprocess_exec(
            "claude", "-p", prompt, "--dangerously-skip-permissions",
            cwd=worktree_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            error_msg = stderr.decode().strip()[-500:]
            print(f"✗ Claude failed: [{task.id}] {task.title}")
            return TaskResult(
                task_id=task.id,
                success=False,
                error=f"Claude execution failed: {error_msg}",
                branch=task_branch,
            )

        # 3. Commit changes
        has_changes = await _commit_changes(worktree_path, task)
        if not has_changes:
            print(f"⚠ No changes: [{task.id}] {task.title}")
            return TaskResult(
                task_id=task.id,
                success=True,
                error="No changes were made",
                branch=task_branch,
            )

        # 4. Push branch (optional)
        if push:
            push_success = await _push_branch(worktree_path, task_branch, env_vars)
            if not push_success:
                print(f"⚠ Push failed: [{task.id}] {task.title}")
                return TaskResult(
                    task_id=task.id,
                    success=True,
                    error="Push failed (changes committed locally)",
                    branch=task_branch,
                )

        print(f"✓ Done: [{task.id}] {task.title}")
        return TaskResult(
            task_id=task.id,
            success=True,
            branch=task_branch,
        )

    finally:
        # 5. Cleanup worktree (optional)
        if cleanup:
            await _cleanup_worktree(repo_path, worktree_path)


async def check_conflicts(
    repo_path: str,
    task_branches: list[str],
    base_branch: str,
) -> list[dict]:
    """各タスクブランチの変更ファイルを比較し、重複を検出"""

    if len(task_branches) < 2:
        return []

    branch_files: dict[str, set[str]] = {}

    for branch in task_branches:
        proc = await asyncio.create_subprocess_exec(
            "git", "diff", "--name-only", f"{base_branch}...{branch}",
            cwd=repo_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()

        if proc.returncode == 0:
            files = set(
                f for f in stdout.decode().strip().split("\n") if f
            )
            branch_files[branch] = files

    # 重複検出
    conflicts = []
    branches = list(branch_files.keys())

    for i, b1 in enumerate(branches):
        for b2 in branches[i + 1:]:
            overlap = branch_files.get(b1, set()) & branch_files.get(b2, set())
            if overlap:
                conflicts.append({
                    "branches": (b1, b2),
                    "files": sorted(list(overlap)),
                })

    return conflicts


def generate_review_prompt(
    results: list[TaskResult],
    skipped_swift: list[Task],
    conflicts: list[dict],
    tasks: dict[str, Task],
) -> str:
    """デイリースクラム用のプロンプトを生成"""

    success = [r for r in results if r.success]
    failed = [r for r in results if not r.success]

    prompt = f"""# スプリント完了レポート

## 実行結果
- 成功: {len(success)}件
- 失敗: {len(failed)}件
- スキップ（Swift）: {len(skipped_swift)}件

## 成功したタスク
"""
    for r in success:
        task = tasks.get(r.task_id)
        title = task.title if task else "Unknown"
        prompt += f"- [{r.task_id}] {title}\n"
        prompt += f"  - ブランチ: `{r.branch}`\n"

    if failed:
        prompt += "\n## 失敗したタスク\n"
        for r in failed:
            task = tasks.get(r.task_id)
            title = task.title if task else "Unknown"
            prompt += f"- [{r.task_id}] {title}\n"
            prompt += f"  - ブランチ: `{r.branch}`\n"
            if r.error:
                prompt += f"  - エラー:\n```\n{r.error}\n```\n"

    if skipped_swift:
        prompt += "\n## スキップしたSwiftタスク（ローカルで実行してください）\n"
        for task in skipped_swift:
            prompt += f"- [{task.id}] {task.title}\n"
            for detail in task.details:
                prompt += f"  - {detail}\n"
            prompt += "\n  **実行コマンド例:**\n"
            task_content = f"{task.title}\\n" + "\\n".join(f"- {d}" for d in task.details)
            prompt += f"  ```bash\n  claude -p \"{task_content}\"\n  ```\n"

    if conflicts:
        prompt += "\n## ⚠ コンフリクトの可能性\n"
        for c in conflicts:
            prompt += f"- `{c['branches'][0]}` ↔ `{c['branches'][1]}`\n"
            for f in c["files"]:
                prompt += f"  - `{f}`\n"

    prompt += "\n## レビュー対象ブランチ\n"
    for r in success:
        prompt += f"- `{r.branch}`\n"

    prompt += """
## 依頼事項
1. 上記の成功したタスクブランチのPRをレビューしてください
2. コンフリクトがある場合は解消方針を提案してください
3. 失敗したタスクがあれば原因を分析し、再実行の可否を判断してください
4. Swiftタスクがスキップされている場合、ローカルで実行してください
5. 完了したタスクのstatusをdoneに更新してください
6. 次のスプリントで実行可能なタスクを特定してください
"""

    return prompt


async def run_sprint(
    repo_path: str,
    base_branch: str,
    tasks_yaml: str,
    env_file: str,
    worktree_dir: str,
    push: bool = True,
    cleanup: bool = True,
    output_file: str = "sprint-review.md",
) -> list[TaskResult]:
    """スプリントを実行: 並列実行可能なタスクを全て実行し、完了したら終了"""

    # リポジトリパスの検証
    repo_git_dir = Path(repo_path) / ".git"
    if not repo_git_dir.exists():
        print(f"Error: {repo_path} is not a git repository")
        return []

    # 環境変数の読み込み
    env_vars = load_env_file(env_file)

    # 必須の環境変数チェック
    if "ANTHROPIC_API_KEY" not in env_vars:
        print("Error: ANTHROPIC_API_KEY is required in env file")
        return []
    if push and "GITHUB_TOKEN" not in env_vars:
        print("Error: GITHUB_TOKEN is required in env file when pushing")
        return []

    # worktreeディレクトリの初期化
    worktree_path = Path(worktree_dir)
    worktree_path.mkdir(parents=True, exist_ok=True)

    # タスク読み込み
    tasks = load_tasks(tasks_yaml)
    runnable, skipped_swift = get_runnable_tasks(tasks)

    if not runnable and not skipped_swift:
        print("\nNo runnable tasks found.")
        print("Check:")
        print("  - Are there tasks with status: pending?")
        print("  - Are all dependencies (depends_on) marked as done?")
        return []

    # スプリント開始
    print()
    print("=" * 60)
    skip_info = f" ({len(skipped_swift)} skipped: swift)" if skipped_swift else ""
    print(f"Sprint Start: {len(runnable)} tasks{skip_info}")
    print("=" * 60)

    for t in runnable:
        deps_str = f" (depends: {t.depends_on})" if t.depends_on else ""
        print(f"  - [{t.id}] {t.title} ({t.platform.value}){deps_str}")

    for t in skipped_swift:
        print(f"  - [SKIP] [{t.id}] {t.title} (swift) → ローカルで実行してください")

    print()

    # 並列実行
    results = []
    if runnable:
        results = await asyncio.gather(*[
            run_task(t, repo_path, base_branch, worktree_dir, env_vars, push, cleanup)
            for t in runnable
        ])
        results = list(results)

    # コンフリクトチェック
    successful_branches = [r.branch for r in results if r.success and r.branch]
    conflicts = []
    if len(successful_branches) >= 2:
        print("\nChecking for conflicts...")
        conflicts = await check_conflicts(
            repo_path, successful_branches, base_branch
        )

    # プロンプト生成
    prompt = generate_review_prompt(results, skipped_swift, conflicts, tasks)

    # サマリー出力
    print()
    print("=" * 60)
    print("DAILY SCRUM PROMPT")
    print("=" * 60)
    print(prompt)

    # ファイル保存
    Path(output_file).write_text(prompt)
    print(f"\n📋 Saved to: {output_file}")

    return results


def main():
    parser = argparse.ArgumentParser(
        description="Parallel Agent Development Orchestrator"
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Path to local repository",
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Base branch (default: main)",
    )
    parser.add_argument(
        "--tasks",
        default="tasks.yaml",
        help="Path to tasks.yaml (default: tasks.yaml)",
    )
    parser.add_argument(
        "--env-file",
        default=".env.secrets",
        help="Path to environment file (default: .env.secrets)",
    )
    parser.add_argument(
        "--worktree-dir",
        default=None,
        help="Directory for worktrees (default: <repo>/.worktrees)",
    )
    parser.add_argument(
        "--no-push",
        action="store_true",
        help="Skip pushing branches to remote",
    )
    parser.add_argument(
        "--no-cleanup",
        action="store_true",
        help="Keep worktrees after completion (for debugging)",
    )
    parser.add_argument(
        "--output",
        default="sprint-review.md",
        help="Output file for review prompt (default: sprint-review.md)",
    )

    args = parser.parse_args()

    # Determine worktree directory
    worktree_dir = args.worktree_dir
    if worktree_dir is None:
        worktree_dir = str(Path(args.repo) / ".worktrees")

    asyncio.run(
        run_sprint(
            repo_path=args.repo,
            base_branch=args.branch,
            tasks_yaml=args.tasks,
            env_file=args.env_file,
            worktree_dir=worktree_dir,
            push=not args.no_push,
            cleanup=not args.no_cleanup,
            output_file=args.output,
        )
    )


if __name__ == "__main__":
    main()
