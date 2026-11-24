#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成全局系统上下文，并链接到各 Agent 工具读取的位置。

合成顺序固定：BOOTSTRAP.md → 默认 Profile 的 SYSTEM.md → config.json 中按顺序启用的
私有 Profile 的 SYSTEM.md。结果写入 .local/SYSTEM.md，再把 config.json 的
systemTargets 逐个链接过去。目标已有内容时先征得确认，并移到备份而不是删除。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from link_utils import Confirm, backup_path, is_link, tty_confirm
from skill_boss_profiles import load_profiles, load_system_targets

REPO_ROOT = Path(__file__).resolve().parents[1]
REPLACE_FLAG = "--replace-system-targets"
HEADER = (
    "<!-- 由 boss build-system-prompt 根据 BOOTSTRAP.md 与各 Profile 的 SYSTEM.md 合成，"
    "请修改源文件后重新运行，不要直接编辑本文件 -->"
)


def output_file(repo: Path) -> Path:
    return repo / ".local" / "SYSTEM.md"


def source_files(repo: Path) -> list[Path]:
    """按合成顺序返回实际存在的源文件。"""
    candidates = [repo / "BOOTSTRAP.md"]
    candidates += [profile.system_file for profile in load_profiles(repo)]
    return [path for path in candidates if path.is_file()]


def compose(repo: Path) -> str:
    parts = [HEADER]
    for path in source_files(repo):
        text = path.read_text(encoding="utf-8").strip()
        if text:
            parts.append(text)
    return "\n\n".join(parts) + "\n"


def write_output(path: Path, text: str) -> bool:
    """内容不变时不写；变化时原地覆写，保留 Windows 硬链接回退的同一文件。"""
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return True


def same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def inspect_target(dest: Path, source: Path) -> str:
    """返回 linked / missing / foreign-link / occupied 之一。"""
    if dest.exists() and same_file(dest, source):
        return "linked"
    if is_link(dest):
        return "foreign-link"
    if not dest.exists():
        return "missing"
    return "occupied"


def create_file_link(dest: Path, source: Path) -> None:
    """优先使用软链接；Windows 无权限时退回硬链接（同一磁盘即可，无需管理员）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(source, dest)
    except OSError:
        if not sys.platform.startswith("win"):
            raise
        os.link(source, dest)


def link_target(
    dest: Path,
    source: Path,
    replace: bool = False,
    confirm: Confirm = tty_confirm,
) -> str:
    """把一个目标链接到合成文件，返回说明。用户拒绝或无法询问时保留原样。"""
    state = inspect_target(dest, source)
    if state == "linked":
        return f"✓ 已指向合成的系统上下文: {dest}"
    if state == "missing":
        create_file_link(dest, source)
        return f"✓ 已链接: {dest} → {source}"

    if state == "foreign-link":
        current = os.readlink(dest) if dest.is_symlink() else os.path.realpath(dest)
        question = f"⚠️  {dest} 当前是指向 {current} 的链接，改为指向合成的系统上下文吗？"
    else:
        question = f"⚠️  {dest} 已有内容。替换前会先把它移到同级备份文件，继续吗？"

    if not replace:
        decision = confirm(question)
        if decision is None:
            return f"⏭  未替换 {dest}：当前没有交互终端。需要替换时运行 boss build-system-prompt {REPLACE_FLAG}"
        if not decision:
            return f"⏭  已保留现有的 {dest}"

    if state == "foreign-link":
        dest.unlink()
        create_file_link(dest, source)
        return f"✓ 已将 {dest} 改为指向合成的系统上下文（原链接指向的文件未改动）"

    backup = backup_path(dest)
    os.replace(dest, backup)
    create_file_link(dest, source)
    return f"✓ 已将原文件移到 {backup}，并把 {dest} 链接到合成的系统上下文"


def build_system(
    repo: Path = REPO_ROOT,
    link: bool = True,
    replace: bool = False,
    confirm: Confirm = tty_confirm,
) -> list[str]:
    """合成并（可选）链接，返回逐行说明。"""
    output = output_file(repo)
    changed = write_output(output, compose(repo))
    messages = [f"{'✓ 已更新' if changed else '✓ 无变化'}: {output}"]
    if link:
        for dest in load_system_targets(repo / "config.json"):
            messages.append(link_target(dest, output, replace=replace, confirm=confirm))
    return messages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boss build-system-prompt",
        description="合成 BOOTSTRAP.md 与各 Profile 的 SYSTEM.md，并链接到 config.json 的 systemTargets。",
    )
    parser.add_argument(REPLACE_FLAG, dest="replace", action="store_true", help="目标已有内容时不再询问，备份后直接替换")
    parser.add_argument("--no-link", dest="link", action="store_false", help="只合成，不处理 systemTargets")
    args = parser.parse_args(argv)
    try:
        messages = build_system(link=args.link, replace=args.replace)
    except (OSError, ValueError) as exc:
        print(f"❌ 系统上下文合成失败: {exc}", file=sys.stderr)
        return 1
    print("\n".join(messages))
    return 0


if __name__ == "__main__":
    sys.exit(main())
