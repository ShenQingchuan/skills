#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按一个查询字符串中的多个关键词搜索全部已加载技能。"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

from list_skills import collect_tree, shorten
from skill_boss_profiles import load_profiles


def parse_keywords(query: str) -> list[str]:
    """按空白拆分查询并去重，忽略大小写但保留原始关键词用于匹配。"""
    keywords = []
    seen = set()
    for keyword in query.split():
        normalized = keyword.casefold()
        if normalized not in seen:
            seen.add(normalized)
            keywords.append(normalized)
    if not keywords:
        raise ValueError("请提供搜索关键词，例如：boss search-skills \"vue testing\"")
    return keywords


def iter_skill_nodes(node_dict: dict, category_text: str = ""):
    """展开技能节点，并携带祖先分类说明作为搜索文本。"""
    for key in sorted(node_dict):
        node = node_dict[key]
        if node["is_skill"]:
            yield node, category_text
        else:
            child_category_text = " ".join(
                part for part in (category_text, node.get("desc", "")) if part
            )
            yield from iter_skill_nodes(node["children"], child_category_text)


# 字段权重：技能名 > 逻辑路径 > 描述 > 祖先分类说明
FIELD_WEIGHTS = (("name", 4), ("path", 3), ("desc", 2), ("category", 1))
EXACT_NAME_WEIGHT = 5
# 不超过此长度的英文关键词按整词匹配，避免 pr 命中 prompt、api 命中 rapid
SHORT_WORD_LENGTH = 3


def contains(keyword: str, text: str) -> bool:
    if keyword.isascii() and len(keyword) <= SHORT_WORD_LENGTH:
        pattern = rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])"
        return re.search(pattern, text) is not None
    return keyword in text


def skill_fields(node: dict, category_text: str) -> dict[str, str]:
    return {
        "name": node["meta"]["name"].casefold(),
        "path": node["rel_path"].as_posix().casefold(),
        "desc": node["meta"]["desc"].casefold(),
        "category": category_text.casefold(),
    }


def field_weight(keyword: str, fields: dict[str, str]) -> int:
    """取关键词在各字段中的最高权重；精确技能名最高。"""
    if keyword == fields["name"]:
        return EXACT_NAME_WEIGHT
    for field, weight in FIELD_WEIGHTS:
        if contains(keyword, fields[field]):
            return weight
    return 0


def rarity(keyword: str, documents: list[dict[str, str]]) -> float:
    """关键词越少见越有区分度，取值 (0, 1]；只出现在一个技能里时为 1。"""
    total = len(documents)
    hits = sum(any(contains(keyword, text) for text in fields.values()) for fields in documents)
    if not hits:
        return 0.0
    return math.log(1 + total / hits) / math.log(1 + total)


def rank_skills(tree: dict, query: str) -> list[dict]:
    """至少命中一个关键词即可入选；命中关键词数优先，其次比较得分。

    得分为字段权重乘以关键词的少见程度：多数技能都含有的词区分度低，分量也低。
    """
    keywords = parse_keywords(query)
    entries = [
        (node, skill_fields(node, category_text))
        for node, category_text in iter_skill_nodes(tree)
    ]
    documents = [fields for _, fields in entries]
    rarities = {keyword: rarity(keyword, documents) for keyword in keywords}

    ranked = []
    for node, fields in entries:
        weights = [field_weight(keyword, fields) for keyword in keywords]
        matched_count = sum(weight > 0 for weight in weights)
        if matched_count:
            score = sum(weight * rarities[keyword] for weight, keyword in zip(weights, keywords))
            ranked.append((matched_count, score, node))

    ranked.sort(
        key=lambda item: (-item[0], -item[1], item[2]["rel_path"].as_posix())
    )
    return [node for _, _, node in ranked]


def render_results(matches: list[dict], limit: int) -> list[str]:
    """每个候选用绝对入口作为标识，只补充一段短描述。"""
    selected = matches[:limit]
    summary = f"🔎 {len(matches)} 个匹配技能"
    if len(selected) < len(matches):
        summary += f"，显示前 {len(selected)} 个"
    lines = [summary]
    for index, node in enumerate(selected, start=1):
        lines.append(f"{index}. 🎯 {node['path'] / 'SKILL.md'}")
        lines.append(f"   {shorten(node['meta']['desc'], 80)}")
    return lines


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("必须大于 0")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boss search-skills",
        description="搜索全部技能；查询字符串可包含多个以空白分隔的关键词。"
    )
    parser.add_argument("query", help='带引号的关键词字符串，例如 "vue testing"')
    parser.add_argument("--limit", type=positive_int, default=5, help="最多显示几条结果（默认 5）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        matches = rank_skills(collect_tree(load_profiles(REPO_ROOT)), args.query)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    if not matches:
        print(f'未找到匹配技能："{args.query}"')
        print("可把查询拆成更短的词，并同时给出中英文说法，例如 \"单测 unit test\"；或运行 boss list-skills 查看分类。")
        return 0

    for line in render_results(matches, args.limit):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
