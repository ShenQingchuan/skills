#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查技能是否符合 Agent Skills 规范与本框架约定。

- 标准检查（全部技能）：frontmatter、name、description 及其格式。
- 链接检查（默认只查手写技能）：Markdown 链接与锚点、`/技能名` 引用。
  同步来的技能由上游维护，默认跳过链接检查，标准检查的问题也只记为警告。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

BIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = BIN_DIR.parent
ROUTER_DIR = REPO_ROOT / "skills-router"
for directory in (BIN_DIR, ROUTER_DIR / "scripts"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

from list_skills import collect_tree, parse_skill_meta
from search_skills import iter_skill_nodes
from skill_boss_profiles import Profile, load_profiles

NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
NAME_MAX = 64
DESCRIPTION_MAX = 1024
SKIPPED_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv"}

FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`[^`\n]*`")
INLINE_LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^)\s]+)(?:\s+[\"'(][^)\n]*)?\)")
REFERENCE_DEF = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*(<[^>\n]+>|\S+)")
HTML_LINK = re.compile(r"<(?:img|a|source)\b[^>]*?\s(?:src|href)=[\"']([^\"']+)[\"']", re.I)
HTML_ANCHOR = re.compile(r"<a\b[^>]*?\s(?:id|name)=[\"']([^\"']+)[\"']", re.I)
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
# 只认带连字符的名字（如 /create-spec），避免把 /tmp、/login 等路径当成技能引用
SKILL_REFERENCE = re.compile(r"`/([a-z0-9]+(?:-[a-z0-9]+)+)`")
URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)


@dataclass(frozen=True)
class Issue:
    level: str  # "error" | "warning"
    path: Path
    line: int
    message: str


@dataclass(frozen=True)
class SkillEntry:
    path: Path
    name: str
    synced: bool


def is_synced(path: Path) -> bool:
    return ".synced" in path.parts


def collect_skills(profiles: list[Profile], extra_dirs: list[Path]) -> list[SkillEntry]:
    entries = [
        SkillEntry(node["path"], node["meta"]["name"], is_synced(node["path"]))
        for node, _ in iter_skill_nodes(collect_tree(profiles))
    ]
    for directory in extra_dirs:
        if (directory / "SKILL.md").is_file():
            entries.append(SkillEntry(directory, parse_skill_meta(directory)["name"], False))
    return entries


# ---------------------------------------------------------------- 标准检查


def check_frontmatter(skill: SkillEntry) -> list[Issue]:
    skill_file = skill.path / "SKILL.md"
    level = "warning" if skill.synced else "error"
    content = skill_file.read_text(encoding="utf-8", errors="ignore")
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", content, re.DOTALL)
    if not match:
        return [Issue(level, skill_file, 1, "缺少 YAML frontmatter（--- 包裹的 name 与 description）")]

    frontmatter = match.group(1)
    issues = []
    name_match = re.search(r"^name:[ \t]*(.*)$", frontmatter, re.MULTILINE)
    name = name_match.group(1).strip().strip("\"'") if name_match else ""
    if not name:
        issues.append(Issue(level, skill_file, 1, "frontmatter 缺少 name"))
    else:
        if len(name) > NAME_MAX or not NAME_PATTERN.match(name):
            issues.append(
                Issue(level, skill_file, 1, f"name「{name}」应为不超过 {NAME_MAX} 字符的小写字母、数字与连字符")
            )
        if name != skill.path.name:
            issues.append(
                Issue("warning", skill_file, 1, f"name「{name}」与目录名「{skill.path.name}」不一致")
            )

    if not re.search(r"^description:", frontmatter, re.MULTILINE):
        issues.append(Issue(level, skill_file, 1, "frontmatter 缺少 description"))
    else:
        description = parse_skill_meta(skill.path)["desc"]
        if not description or description == "（无描述）":
            issues.append(Issue(level, skill_file, 1, "description 为空"))
        elif len(description) > DESCRIPTION_MAX:
            issues.append(
                Issue(level, skill_file, 1, f"description 共 {len(description)} 字符，超过 {DESCRIPTION_MAX}")
            )
    return issues


# ---------------------------------------------------------------- 链接检查


def strip_markup(text: str) -> str:
    """去掉行内格式，保留文字；行内代码中的内容（包括 <path> 这类尖括号）原样保留。"""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"[*_~]{1,3}(\S(?:.*?\S)?)[*_~]{1,3}", r"\1", text)


def github_slug(text: str) -> str:
    """按 GitHub 规则把标题转成锚点：去格式与标点，小写，空格换连字符。"""
    parts = re.split(r"`([^`]*)`", text)
    text = "".join(part if index % 2 else strip_markup(part) for index, part in enumerate(parts))
    text = re.sub(r"[^\w\- ]", "", text.strip().lower())
    return text.replace(" ", "-")


def iter_lines(path: Path):
    """逐行返回 (行号, 去掉行内代码后的文本)，跳过围栏代码块。"""
    in_fence = None
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
        fence = FENCE.match(line)
        if fence:
            marker = fence.group(1)
            if in_fence is None:
                in_fence = marker
            elif in_fence == marker:
                in_fence = None
            continue
        if in_fence is None:
            yield number, line


def collect_anchors(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    if path in cache:
        return cache[path]
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    for _, line in iter_lines(path):
        heading = HEADING.match(line)
        if heading:
            slug = github_slug(heading.group(2))
            seen = counts.get(slug, 0)
            anchors.add(slug if seen == 0 else f"{slug}-{seen}")
            counts[slug] = seen + 1
        anchors.update(match.lower() for match in HTML_ANCHOR.findall(line))
    cache[path] = anchors
    return anchors


def link_targets(line: str) -> list[str]:
    text = INLINE_CODE.sub("", line)
    targets = [match.strip("<>") for match in INLINE_LINK.findall(text)]
    targets += [match.strip("<>") for match in REFERENCE_DEF.findall(text)]
    targets += HTML_LINK.findall(text)
    return targets


def check_link(source: Path, target: str, anchors_cache: dict[Path, set[str]]) -> str | None:
    """返回问题描述；链接有效或无需检查时返回 None。"""
    if URL_SCHEME.match(target) or target.startswith(("//", "~", "{{", "$")):
        return None
    raw_path, _, fragment = target.partition("#")
    raw_path = unquote(raw_path.split("?", 1)[0])

    if raw_path:
        resolved = (source.parent / raw_path) if not raw_path.startswith("/") else Path(raw_path)
        if not resolved.exists():
            stripped = re.sub(r":\d+(?::\d+)?$", "", raw_path)
            if stripped == raw_path or not (source.parent / stripped).exists():
                return f"死链：{target}（文件不存在）"
            resolved = source.parent / stripped
    else:
        resolved = source

    if fragment and resolved.is_file() and resolved.suffix.lower() == ".md":
        if unquote(fragment).lower() not in collect_anchors(resolved, anchors_cache):
            return f"锚点不存在：{target}"
    return None


def iter_markdown_files(skill_dir: Path):
    for path in sorted(skill_dir.rglob("*.md")):
        relative = path.relative_to(skill_dir).parts
        if any(part in SKIPPED_DIRS or part.startswith(".") for part in relative[:-1]):
            continue
        yield path


def check_links(skill: SkillEntry, known_names: set[str], cache: dict[Path, set[str]]) -> list[Issue]:
    issues = []
    level = "warning" if skill.synced else "error"
    for markdown in iter_markdown_files(skill.path):
        for number, line in iter_lines(markdown):
            for target in link_targets(line):
                problem = check_link(markdown, target, cache)
                if problem:
                    issues.append(Issue(level, markdown, number, problem))
            for name in SKILL_REFERENCE.findall(line):
                if name not in known_names:
                    issues.append(
                        Issue(
                            "warning",
                            markdown,
                            number,
                            f"引用的技能 /{name} 不存在（若在未启用的私有 Profile 中可忽略）",
                        )
                    )
    return issues


# ---------------------------------------------------------------- 汇总


def diagnose(
    profiles: list[Profile], extra_dirs: list[Path] | None = None, include_synced: bool = False
) -> tuple[list[SkillEntry], list[Issue]]:
    skills = collect_skills(profiles, extra_dirs or [])
    known_names = {skill.name for skill in skills} | {skill.path.name for skill in skills}
    anchors_cache: dict[Path, set[str]] = {}
    issues: list[Issue] = []
    for skill in skills:
        issues.extend(check_frontmatter(skill))
        if include_synced or not skill.synced:
            issues.extend(check_links(skill, known_names, anchors_cache))
    return skills, issues


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def render(skills: list[SkillEntry], issues: list[Issue], include_synced: bool) -> list[str]:
    synced = sum(skill.synced for skill in skills)
    scope = "同步技能也检查链接" if include_synced else "同步技能跳过链接检查"
    lines = [f"🩺 检查 {len(skills)} 个技能（手写 {len(skills) - synced}，同步 {synced}；{scope}）"]
    ordered = sorted(issues, key=lambda i: (i.level != "error", display_path(i.path), i.line))
    for issue in ordered:
        icon = "❌" if issue.level == "error" else "⚠️ "
        lines.append(f"{icon} {display_path(issue.path)}:{issue.line}  {issue.message}")
    errors = sum(issue.level == "error" for issue in issues)
    warnings = len(issues) - errors
    lines.append("✓ 没有发现问题" if not issues else f"结果：{errors} 个错误，{warnings} 个警告")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boss skill-doctor",
        description="检查技能 frontmatter 是否合规，以及手写技能中的 Markdown 死链与技能引用。",
    )
    parser.add_argument("--include-synced", action="store_true", help="同步来的技能也做链接检查")
    parser.add_argument("--strict", action="store_true", help="有警告时也以非零退出码结束")
    args = parser.parse_args(argv)

    try:
        skills, issues = diagnose(load_profiles(REPO_ROOT), [ROUTER_DIR], args.include_synced)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    for line in render(skills, issues, args.include_synced):
        print(line)
    has_errors = any(issue.level == "error" for issue in issues)
    return 1 if has_errors or (args.strict and issues) else 0


if __name__ == "__main__":
    sys.exit(main())
