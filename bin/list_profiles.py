#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列出本机全部 Profile：默认 Profile、已启用与未启用的私有 Profile。"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent
ROOT_DIR = BIN_DIR.parent
ROUTER_SCRIPTS_DIR = ROOT_DIR / "skills-router" / "scripts"
for directory in (BIN_DIR, ROUTER_SCRIPTS_DIR):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

from list_skills import collect_tree, count_skills  # noqa: E402
from skill_boss_profiles import (  # noqa: E402
    Profile,
    discover_profile_names,
    load_active_profile_names,
)


@dataclass(frozen=True)
class ProfileStatus:
    profile: Profile
    status: str
    skill_count: int | None


def collect_profile_statuses(repo_root: Path) -> list[ProfileStatus]:
    """默认 Profile 在前，随后是已启用（按 config.json 顺序）和未启用的私有 Profile。"""
    repo_root = repo_root.resolve()
    active = load_active_profile_names(repo_root / "config.json")
    discovered = discover_profile_names(repo_root)

    def status_of(profile: Profile, status: str) -> ProfileStatus:
        if not profile.root_dir.is_dir():
            return ProfileStatus(profile, status, None)
        tree = collect_tree([Profile("default", profile.root_dir)])
        return ProfileStatus(profile, status, count_skills(tree))

    statuses = [status_of(Profile("default", repo_root), "内置，始终加载")]
    for name in active:
        profile = Profile(name, repo_root / "profiles" / name)
        label = "已启用" if profile.root_dir.is_dir() else "已启用，但目录不存在"
        statuses.append(status_of(profile, label))
    for name in discovered:
        if name not in active:
            statuses.append(status_of(Profile(name, repo_root / "profiles" / name), "未启用"))
    return statuses


def render(statuses: list[ProfileStatus]) -> list[str]:
    enabled = sum(1 for s in statuses if s.status != "未启用")
    lines = [f"📦 Profile（共 {len(statuses)} 个，已加载 {enabled} 个）"]
    name_width = max(len(s.profile.name) for s in statuses)
    for index, item in enumerate(statuses):
        connector = "└──" if index == len(statuses) - 1 else "├──"
        mark = "💤" if item.status == "未启用" else ("⚠️" if item.skill_count is None else "🟢")
        count = "—" if item.skill_count is None else f"{item.skill_count} 个技能"
        lines.append(
            f"  {connector} {mark} {item.profile.name.ljust(name_width)}  {item.status} · {count}"
        )
        lines.append(f"  {'    ' if connector == '└──' else '│   '}  {item.profile.root_dir}")
    lines.append("启用或停用：编辑 config.json 的 activeProfiles；查看技能：boss list-skills <Profile 名>")
    return lines


def main() -> int:
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print("用法: boss list-profiles\n列出默认 Profile 与 profiles/ 下全部私有 Profile 的启用状态和技能数。")
        return 0
    if len(sys.argv) > 1:
        print(f"❌ list-profiles 不接受参数: {' '.join(sys.argv[1:])}", file=sys.stderr)
        return 2
    try:
        statuses = collect_profile_statuses(ROOT_DIR)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    print("\n".join(render(statuses)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
