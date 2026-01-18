#!/usr/bin/env python3
"""
Parallel Agent Development Orchestrator

Claude Codeでタスクを並列実行するオーケストレーター。
スプリント単位で実行し、完了後にデイリースクラム用のプロンプトを生成する。

Note: Swiftタスクはコンテナで実行できないため、スキップされます。
"""

import asyncio
import argparse
import tempfile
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
    repo_url: str,
    base_branch: str,
    env_vars: dict[str, str],
    image: str,
) -> TaskResult:
    """1タスクをコンテナで実行"""

    task_branch = f"task-{task.id}"
    task_content = f"{task.title}\n" + "\n".join(f"- {d}" for d in task.details)

    print(f"▶ Starting: [{task.id}] {task.title}")

    # 環境変数の構築
    env_args = []
    for key, value in env_vars.items():
        env_args.extend(["-e", f"{key}={value}"])
    
    # タスク固有の環境変数
    env_args.extend([
        "-e", f"REPO_URL={repo_url}",
        "-e", f"BASE_BRANCH={base_branch}",
        "-e", f"TASK_BRANCH={task_branch}",
        "-e", f"TASK_ID={task.id}",
        "-e", f"TASK_CONTENT={task_content}",
    ])

    # コンテナ実行
    cmd = ["docker", "run", "--rm"] + env_args + [image]
    
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stdout, stderr = await proc.communicate()

    if proc.returncode == 0:
        print(f"✓ Done: [{task.id}] {task.title}")
        return TaskResult(
            task_id=task.id,
            success=True,
            branch=task_branch,
        )
    else:
        error_msg = stderr.decode().strip()[-500:]  # 最後の500文字
        print(f"✗ Failed: [{task.id}] {task.title}")
        return TaskResult(
            task_id=task.id,
            success=False,
            error=error_msg,
            branch=task_branch,
        )


async def check_conflicts(
    repo_url: str,
    task_branches: list[str],
    base_branch: str,
    env_vars: dict[str, str],
) -> list[dict]:
    """各タスクブランチの変更ファイルを比較し、重複を検出"""

    if len(task_branches) < 2:
        return []

    # Git認証用のURL構築
    github_token = env_vars.get("GITHUB_TOKEN", "")
    if github_token and repo_url.startswith("https://"):
        # HTTPSの場合、トークンを埋め込む
        auth_url = repo_url.replace("https://", f"https://{github_token}@")
    else:
        auth_url = repo_url

    # 一時ディレクトリにclone
    with tempfile.TemporaryDirectory() as tmpdir:
        # リポジトリをclone
        proc = await asyncio.create_subprocess_exec(
            "git", "clone", "--bare", auth_url, tmpdir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.wait()

        if proc.returncode != 0:
            print("Warning: Could not clone repository for conflict check")
            return []

        branch_files: dict[str, set[str]] = {}

        for branch in task_branches:
            proc = await asyncio.create_subprocess_exec(
                "git", "diff", "--name-only", f"{base_branch}...{branch}",
                cwd=tmpdir,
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
    repo_url: str,
    base_branch: str,
    tasks_yaml: str,
    env_file: str,
    image: str,
    output_file: str = "sprint-review.md",
) -> list[TaskResult]:
    """スプリントを実行: 並列実行可能なタスクを全て実行し、完了したら終了"""

    # 環境変数の読み込み
    env_vars = load_env_file(env_file)
    
    # 必須の環境変数チェック
    if "ANTHROPIC_API_KEY" not in env_vars:
        print("Error: ANTHROPIC_API_KEY is required in env file")
        return []
    if "GITHUB_TOKEN" not in env_vars:
        print("Error: GITHUB_TOKEN is required in env file")
        return []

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
            run_task(t, repo_url, base_branch, env_vars, image)
            for t in runnable
        ])
        results = list(results)

    # コンフリクトチェック
    successful_branches = [r.branch for r in results if r.success and r.branch]
    conflicts = []
    if len(successful_branches) >= 2:
        print("\nChecking for conflicts...")
        conflicts = await check_conflicts(
            repo_url, successful_branches, base_branch, env_vars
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
        help="Repository URL (e.g., https://github.com/your/project.git)",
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
        "--image",
        default="agent-claude-code",
        help="Docker image name (default: agent-claude-code)",
    )
    parser.add_argument(
        "--output",
        default="sprint-review.md",
        help="Output file for review prompt (default: sprint-review.md)",
    )

    args = parser.parse_args()

    asyncio.run(
        run_sprint(
            repo_url=args.repo,
            base_branch=args.branch,
            tasks_yaml=args.tasks,
            env_file=args.env_file,
            image=args.image,
            output_file=args.output,
        )
    )


if __name__ == "__main__":
    main()
