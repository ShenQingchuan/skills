#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""boss 综合健康自检（boss doctor）。

- 默认模式 (`boss doctor`)：
  1. 检查本机各 AI 客户端技能目录是否存在平铺技能泄露、违背「单一入口」原则；
  2. 检查 Claude Code / Antigravity 是否已正确注入 SessionStart 钩子。
- 技能检查模式 (`boss doctor -s` / `--skill`)：
  检查技能 frontmatter 规范、手写技能 Markdown 死链、锚点与 `/技能名` 引用。
- 全面模式 (`boss doctor --all`)：
  同时执行环境自检与技能健康检查。
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = BIN_DIR.parent
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import claude_skills  # noqa: E402
import client_hooks  # noqa: E402
import skill_doctor  # noqa: E402
from link_utils import is_link, points_to  # noqa: E402

OTHER_CLIENT_SKILL_DIRS: tuple[tuple[str, str, Path], ...] = (
    ("antigravity", "Antigravity (~/.gemini/config/skills)", Path(".gemini/config/skills")),
    ("pi", "Pi (~/.pi/agent/skills)", Path(".pi/agent/skills")),
    ("codex", "Codex (~/.codex/skills)", Path(".codex/skills")),
    ("cursor", "Cursor (~/.cursor/skills)", Path(".cursor/skills")),
)

ROUTER_SKILL_NAME = "boss"


@dataclass(frozen=True)
class EnvIssue:
    level: str  # "error" | "warning"
    category: str  # "skills" | "hooks"
    target: str
    message: str
    fix: str = ""


@dataclass(frozen=True)
class CheckItem:
    category: str  # "skills" | "hooks"
    target: str
    ok: bool
    message: str
    fix: str = ""


def _same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _find_exposed_skills(directory: Path) -> list[Path]:
    """扫描目录第一层（跟随软链接），找出所有包含 SKILL.md 的技能条目。"""
    if not directory.exists() or not directory.is_dir():
        return []
    found: list[Path] = []
    try:
        entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                found.append(entry)
        except OSError:
            continue
    return found


def _format_skill_names(entries: list[Path], limit: int = 5) -> str:
    names = [entry.name for entry in entries]
    if len(names) <= limit:
        return "、".join(names)
    shown = "、".join(names[:limit])
    return f"{shown} 等 {len(names)} 个"


def check_skill_directories(
    home: Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> tuple[list[CheckItem], list[EnvIssue]]:
    """检查 boss 仓库与各 AI 客户端技能目录是否遵守单一入口原则。"""
    base = home or Path.home()
    router_dir = repo_root / ROUTER_SKILL_NAME
    items: list[CheckItem] = []
    issues: list[EnvIssue] = []

    # 1. boss 仓库根目录（通常为 ~/.agents/skills）
    repo_label = "boss 仓库 (~/.agents/skills)" if _same_path(repo_root, base / ".agents/skills") else f"boss 仓库 ({repo_root})"
    exposed = _find_exposed_skills(repo_root)
    exposed_names = {entry.name for entry in exposed}
    extra = [entry for entry in exposed if entry.name != ROUTER_SKILL_NAME]

    if ROUTER_SKILL_NAME not in exposed_names:
        msg = f"缺少入口技能 {ROUTER_SKILL_NAME}/SKILL.md"
        items.append(CheckItem("skills", repo_label, False, msg))
        issues.append(EnvIssue("error", "skills", repo_label, msg))
    elif extra:
        msg = f"暴露了多余的平铺技能：{_format_skill_names(extra)}（应仅暴露 {ROUTER_SKILL_NAME}）"
        fix = "移除多余目录/软链接；如需保留请收纳到 profiles/<name>/registry/skills/"
        items.append(CheckItem("skills", repo_label, False, msg, fix))
        issues.append(EnvIssue("error", "skills", repo_label, msg, fix))
    else:
        items.append(CheckItem("skills", repo_label, True, f"仅暴露单一入口 {ROUTER_SKILL_NAME}"))

    # 2. Claude Code (~/.claude/skills)
    claude_root = base / ".claude"
    claude_dir = claude_root / "skills"
    claude_label = "Claude Code (~/.claude/skills)"
    if claude_root.exists() or claude_dir.exists() or is_link(claude_dir):
        state = claude_skills.inspect(claude_dir, repo_root)
        if state == "linked":
            items.append(CheckItem("skills", claude_label, True, "已软链到 boss 仓库（单一入口）"))
        elif state in ("missing", "empty"):
            msg = "未链接到 boss 仓库，Claude Code 无法发现 boss"
            fix = "boss link-claude-skills"
            items.append(CheckItem("skills", claude_label, False, msg, fix))
            issues.append(EnvIssue("error", "skills", claude_label, msg, fix))
        elif state == "foreign-link":
            target = os.readlink(claude_dir) if claude_dir.is_symlink() else os.path.realpath(claude_dir)
            leaked = _find_exposed_skills(claude_dir)
            suffix = f"，且暴露了平铺技能：{_format_skill_names(leaked)}" if leaked else ""
            msg = f"指向其他位置 ({target}) 而非 boss 仓库{suffix}"
            fix = "boss link-claude-skills --replace-claude-skills"
            items.append(CheckItem("skills", claude_label, False, msg, fix))
            issues.append(EnvIssue("error", "skills", claude_label, msg, fix))
        else:  # occupied
            leaked = _find_exposed_skills(claude_dir)
            if leaked:
                msg = f"未链接到 boss 仓库，且存在平铺技能泄露：{_format_skill_names(leaked)}"
            else:
                msg = "是独立目录而非指向 boss 仓库的链接，Claude Code 无法发现 boss"
            fix = "boss link-claude-skills --replace-claude-skills"
            items.append(CheckItem("skills", claude_label, False, msg, fix))
            issues.append(EnvIssue("error", "skills", claude_label, msg, fix))

    # 3. 其他常见 AI 客户端技能目录
    for _, label, rel_path in OTHER_CLIENT_SKILL_DIRS:
        client_dir = base / rel_path
        if not client_dir.exists() and not is_link(client_dir):
            continue
        if is_link(client_dir) and client_dir.exists() and points_to(client_dir, repo_root):
            items.append(CheckItem("skills", label, True, "已软链到 boss 仓库（单一入口）"))
            continue

        leaked = [entry for entry in _find_exposed_skills(client_dir) if not _same_path(entry, router_dir)]
        if leaked:
            msg = f"发现 {len(leaked)} 个平铺技能泄露：{_format_skill_names(leaked)}"
            fix = "移除该目录中的平铺技能，改由 boss 统一按需路由"
            items.append(CheckItem("skills", label, False, msg, fix))
            issues.append(EnvIssue("error", "skills", label, msg, fix))
        else:
            items.append(CheckItem("skills", label, True, "无平铺技能泄露"))

    return items, issues


def detect_skill_leaks(
    home: Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> list[EnvIssue]:
    """供 SessionStart 钩子调用的快速泄露检测入口。"""
    _, issues = check_skill_directories(home=home, repo_root=repo_root)
    return issues


def check_client_hooks(
    home: Path | None = None,
    hook_script: Path = client_hooks.HOOK_SCRIPT,
) -> tuple[list[CheckItem], list[EnvIssue]]:
    """检查各已安装 AI 客户端是否已注入 SessionStart 钩子。"""
    items: list[CheckItem] = []
    issues: list[EnvIssue] = []

    for status in client_hooks.inspect_all_hooks(home=home, hook_script=hook_script):
        if status.state == "not-installed":
            continue
        label = f"{status.label} ({status.config_path})"
        if status.state == "installed":
            items.append(CheckItem("hooks", label, True, status.detail))
        else:
            fix = "boss install-hooks"
            items.append(CheckItem("hooks", label, False, status.detail, fix))
            issues.append(EnvIssue("error", "hooks", label, status.detail, fix))

    return items, issues


def diagnose_environment(
    home: Path | None = None,
    repo_root: Path = REPO_ROOT,
    hook_script: Path = client_hooks.HOOK_SCRIPT,
) -> tuple[list[CheckItem], list[EnvIssue]]:
    skill_items, skill_issues = check_skill_directories(home=home, repo_root=repo_root)
    hook_items, hook_issues = check_client_hooks(home=home, hook_script=hook_script)
    return skill_items + hook_items, skill_issues + hook_issues


def render_environment(items: list[CheckItem], issues: list[EnvIssue]) -> list[str]:
    lines = ["🩺 boss 环境自检"]

    skill_items = [item for item in items if item.category == "skills"]
    hook_items = [item for item in items if item.category == "hooks"]

    lines.append("")
    lines.append("1. 客户端技能目录（单一入口检查）")
    for item in skill_items:
        icon = "✓" if item.ok else "❌"
        lines.append(f"  {icon} {item.target}: {item.message}")
        if not item.ok and item.fix:
            lines.append(f"     修复建议：{item.fix}")

    lines.append("")
    lines.append("2. 客户端 SessionStart 钩子")
    if not hook_items:
        lines.append("  ⏭  未检测到支持 SessionStart 钩子的客户端（Claude Code / Antigravity）")
    else:
        for item in hook_items:
            icon = "✓" if item.ok else "❌"
            lines.append(f"  {icon} {item.target}: {item.message}")
            if not item.ok and item.fix:
                lines.append(f"     修复建议：{item.fix}")

    lines.append("")
    errors = sum(issue.level == "error" for issue in issues)
    warnings = len(issues) - errors
    if not issues:
        lines.append("✓ 环境健康，未发现问题")
    else:
        lines.append(f"结果：{errors} 个错误，{warnings} 个警告")
    return lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boss doctor",
        description="boss 综合自检：默认检查平铺技能泄露与客户端钩子；传 -s/--skill 检查技能规范与死链。",
    )
    parser.add_argument(
        "-s",
        "--skill",
        action="store_true",
        help="执行技能健康检查（frontmatter 规范、Markdown 死链、锚点与 /技能名 引用）",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="同时执行环境自检与技能健康检查",
    )
    parser.add_argument(
        "--include-synced",
        action="store_true",
        help="配合 -s/--skill 或 --all：同步来的技能也做链接检查",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="有警告时也以非零退出码结束",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    run_env = args.all or not args.skill
    run_skills = args.all or args.skill

    exit_code = 0

    if run_env:
        items, issues = diagnose_environment()
        for line in render_environment(items, issues):
            print(line)
        has_errors = any(issue.level == "error" for issue in issues)
        if has_errors or (args.strict and issues):
            exit_code = 1

    if run_skills:
        if run_env:
            print("")
        skill_argv: list[str] = []
        if args.include_synced:
            skill_argv.append("--include-synced")
        if args.strict:
            skill_argv.append("--strict")
        skill_code = skill_doctor.main(skill_argv)
        if skill_code != 0:
            exit_code = 1

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
