#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""boss upgrade：拉取本仓库的 Git 更新，并按变更内容刷新本机。

刷新规则与 .githooks/boss-refresh 一致：框架代码变化时重新安装，技能清单变化时
同步技能（同步后会重新合成系统上下文），只有 BOOTSTRAP.md 或 SYSTEM.md 变化时只重新合成。拉取时设置 BOSS_SKIP_HOOKS=1，由本命令统一刷新，避免钩子再刷新一遍；
原有的全局钩子仍照常执行。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = BIN_DIR.parent

# 与 .githooks/boss-refresh 中的规则保持一致（tests/test_upgrade.py 会核对）
INSTALL_PATTERN = re.compile(
    r"^(install\.(sh|ps1|cmd)|bin/|completions/|skills-router/|config\.example\.json|\.githooks/)"
)
SYNC_PATTERN = re.compile(r"^sources(\.lock)?\.json$")
SYSTEM_PATTERN = re.compile(r"^(BOOTSTRAP|SYSTEM)\.md$")


def classify_changes(paths: list[str]) -> str | None:
    """返回 install / sync / system / None；前者已包含后者的刷新。"""
    if any(INSTALL_PATTERN.match(path) for path in paths):
        return "install"
    if any(SYNC_PATTERN.match(path) for path in paths):
        return "sync"
    if any(SYSTEM_PATTERN.match(path) for path in paths):
        return "system"
    return None


def git(*args: str, env: dict | None = None, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],
        capture_output=capture,
        text=True,
        env=env,
    )


def git_out(*args: str) -> str:
    result = git(*args)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} 失败")
    return result.stdout.strip()


def changed_files(old: str, new: str) -> list[str]:
    output = git_out("diff", "--name-only", old, new)
    return [line for line in output.splitlines() if line]


def run_refresh(action: str) -> int:
    if action == "install":
        print("🔄 [boss] 检测到框架更新，正在重新安装...")
        if sys.platform.startswith("win"):
            cmd = [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(REPO_ROOT / "install.ps1"),
            ]
        else:
            cmd = ["sh", str(REPO_ROOT / "install.sh")]
    elif action == "sync":
        print("🔄 [boss] 检测到技能清单更新，正在同步技能...")
        cmd = [sys.executable, str(BIN_DIR / "boss"), "sync-skills"]
    else:
        print("🔄 [boss] 检测到系统上下文更新，正在重新合成...")
        cmd = [sys.executable, str(BIN_DIR / "boss"), "build-system-prompt"]
    return subprocess.run(cmd).returncode


def upgrade(check: bool) -> int:
    if git("rev-parse", "--git-dir").returncode != 0:
        print(f"❌ {REPO_ROOT} 不是 Git 仓库，无法升级", file=sys.stderr)
        return 1
    if git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}").returncode != 0:
        print("❌ 当前分支没有设置上游分支，无法拉取更新", file=sys.stderr)
        return 1

    old = git_out("rev-parse", "HEAD")

    if check:
        if git("fetch", "--quiet", capture=False).returncode != 0:
            return 1
        pending = git_out("log", "--oneline", "HEAD..@{u}")
        if not pending:
            print("✓ boss 已是最新")
            return 0
        print("⬆️  有可用更新：")
        print(pending)
        print("运行 boss upgrade 进行升级")
        return 1

    env = {**os.environ, "BOSS_SKIP_HOOKS": "1"}
    print("⬇️  正在拉取 boss 更新...")
    if git("pull", "--ff-only", env=env, capture=False).returncode != 0:
        print("❌ 拉取失败：请先处理本地改动或分叉后再升级", file=sys.stderr)
        return 1

    new = git_out("rev-parse", "HEAD")
    if new == old:
        print("✓ boss 已是最新")
        return 0

    print("\n本次更新：")
    print(git_out("log", "--oneline", f"{old}..{new}"))
    print()

    action = classify_changes(changed_files(old, new))
    if action is None:
        print("✓ 升级完成，本次没有需要刷新的框架代码或技能清单")
        return 0
    code = run_refresh(action)
    if code != 0:
        print("⚠️  自动刷新失败，请手动运行安装脚本或 boss sync-skills", file=sys.stderr)
        return code
    print("✓ 升级完成")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boss upgrade",
        description="拉取本仓库的 Git 更新，并按变更内容重新安装或同步技能。",
    )
    parser.add_argument("--check", action="store_true", help="只检查是否有更新，不拉取（有更新时退出码为 1）")
    args = parser.parse_args(argv)
    # 与 git 子进程交替输出，逐行刷新以免顺序错乱
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    try:
        return upgrade(args.check)
    except RuntimeError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
