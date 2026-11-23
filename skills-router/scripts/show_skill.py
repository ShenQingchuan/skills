#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按技能名精确定位入口。技能文档中写的 `/技能名` 用它解析，不必再搜索。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

from list_skills import collect_tree, shorten
from search_skills import iter_skill_nodes
from skill_boss_profiles import load_profiles


def normalize_name(raw: str) -> str:
    return raw.strip().lstrip("/").strip().casefold()


def find_skills(tree: dict, raw_name: str) -> list[dict]:
    """frontmatter 中的 name 或技能目录名任一相同即命中，忽略大小写与开头的 /。"""
    name = normalize_name(raw_name)
    if not name:
        raise ValueError("请提供技能名，例如：boss show-skill create-spec")
    return [
        node
        for node, _ in iter_skill_nodes(tree)
        if name in {node["meta"]["name"].casefold(), node["path"].name.casefold()}
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boss show-skill",
        description="按技能名输出入口 SKILL.md 的绝对路径；可直接传入文档中的 /技能名。",
    )
    parser.add_argument("name", help="技能名，例如 create-spec 或 /create-spec")
    args = parser.parse_args(argv)

    try:
        matches = find_skills(collect_tree(load_profiles(REPO_ROOT)), args.name)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    if not matches:
        print(f"❌ 没有名为「{normalize_name(args.name)}」的技能。", file=sys.stderr)
        print(f'可改用 boss search-skills "{normalize_name(args.name)}" 模糊搜索。', file=sys.stderr)
        return 1

    if len(matches) > 1:
        print(f"⚠️  有 {len(matches)} 个同名技能，请按描述选择：")
    for node in matches:
        print(f"🎯 {node['path'] / 'SKILL.md'}")
        print(f"   {shorten(node['meta']['desc'], 80)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
