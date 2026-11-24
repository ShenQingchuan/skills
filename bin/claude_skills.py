#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Claude Code 的用户技能目录 ~/.claude/skills 指向本仓库。

Claude Code 只扫描该目录的第一层，因此指向仓库根目录后，它只会发现 skills-router，
registry/ 下的技能仍由路由器按需加载。已有内容时先征得确认，并移到备份目录而不是删除。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from link_utils import Confirm, backup_path, is_link, points_to, tty_confirm

REPO_ROOT = Path(__file__).resolve().parents[1]
REPLACE_FLAG = "--replace-claude-skills"


def default_skills_dir() -> Path:
    return Path.home() / ".claude" / "skills"


def inspect(dest: Path, repo: Path) -> str:
    """返回 linked / missing / empty / foreign-link / occupied 之一。"""
    if is_link(dest):
        if dest.exists() and points_to(dest, repo):
            return "linked"
        return "foreign-link"
    if not dest.exists():
        return "missing"
    if dest.is_dir() and not any(dest.iterdir()):
        return "empty"
    return "occupied"


def create_link(dest: Path, repo: Path) -> None:
    """优先使用目录软链接；Windows 无权限时退回目录联接（无需管理员）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(repo, dest, target_is_directory=True)
    except OSError:
        if not sys.platform.startswith("win"):
            raise
        import _winapi

        _winapi.CreateJunction(str(repo), str(dest))


def remove_link(dest: Path) -> None:
    if dest.is_symlink():
        dest.unlink()
    else:
        os.rmdir(dest)


def link_claude_skills(
    dest: Path,
    repo: Path = REPO_ROOT,
    replace: bool = False,
    confirm: Confirm = tty_confirm,
) -> tuple[int, str]:
    """返回 (退出码, 说明)。用户拒绝或无法询问时不算失败，退出码仍为 0。"""
    state = inspect(dest, repo)
    if state == "linked":
        return 0, f"✓ Claude Code 技能目录已指向本仓库: {dest}"

    if state == "missing":
        create_link(dest, repo)
        return 0, f"✓ 已将 Claude Code 技能目录链接到本仓库: {dest} → {repo}"

    if state == "empty":
        dest.rmdir()
        create_link(dest, repo)
        return 0, f"✓ 已用指向本仓库的链接替换空目录: {dest}"

    if state == "foreign-link":
        current = os.readlink(dest) if dest.is_symlink() else os.path.realpath(dest)
        question = f"⚠️  {dest} 当前是指向 {current} 的链接，替换为指向本仓库的链接吗？"
    else:
        question = (
            f"⚠️  {dest} 已有内容。替换后会先把它移到同级备份目录，"
            "再改为指向本仓库的链接。继续吗？"
        )

    if not replace:
        decision = confirm(question)
        if decision is None:
            return 0, (
                f"⏭  未替换 {dest}：当前没有交互终端。"
                f"需要替换时重新运行并加上 {REPLACE_FLAG}"
            )
        if not decision:
            return 0, f"⏭  已保留现有的 {dest}，Claude Code 暂时看不到 skills-router"

    if state == "foreign-link":
        remove_link(dest)
        create_link(dest, repo)
        return 0, f"✓ 已将 {dest} 改为指向本仓库"

    backup = backup_path(dest)
    os.replace(dest, backup)
    create_link(dest, repo)
    return 0, f"✓ 已将原目录移到 {backup}，并把 {dest} 链接到本仓库"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boss link-claude-skills",
        description="把 ~/.claude/skills 指向本仓库，让 Claude Code 发现 skills-router。",
    )
    parser.add_argument(
        REPLACE_FLAG,
        dest="replace",
        action="store_true",
        help="已有内容时不再询问，直接备份并替换",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        code, message = link_claude_skills(default_skills_dir(), replace=args.replace)
    except OSError as exc:
        print(f"❌ 无法设置 Claude Code 技能目录: {exc}", file=sys.stderr)
        return 1
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
