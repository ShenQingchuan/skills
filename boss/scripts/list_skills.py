#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描默认与已启用 Profile 的 registry，并合并成一棵逻辑技能树。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

from skill_boss_profiles import Profile, load_profiles

MAX_DESC = 110


def shorten(text: str, limit: int = MAX_DESC) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def parse_skill_meta(skill_dir: Path) -> dict:
    """从 SKILL.md 解析名称与描述；分类完全由目录位置决定。"""
    skill_file = skill_dir / "SKILL.md"
    name = skill_dir.name
    desc = "（无描述）"

    try:
        content = skill_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {"name": name, "desc": desc}

    frontmatter_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if frontmatter_match:
        fm_text = frontmatter_match.group(1)
        name_match = re.search(r"^name:\s*(.+)$", fm_text, re.MULTILINE)
        if name_match:
            name = name_match.group(1).strip().strip("\"'")
        desc_block_match = re.search(
            r"^description:[ \t]*([>|][+-]?)?[ \t]*\n((?:[ \t]+[^\n]*(?:\n|$)|[ \t]*\n)+)",
            fm_text,
            re.MULTILINE,
        )
        if desc_block_match and desc_block_match.group(2).strip():
            desc = " ".join(
                line.strip() for line in desc_block_match.group(2).splitlines() if line.strip()
            )
        else:
            desc_match = re.search(r"^description:[ \t]*(.+)$", fm_text, re.MULTILINE)
            if desc_match:
                desc = desc_match.group(1).strip().strip("\"'").split("\n")[0].strip()
    else:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        for line in lines:
            if line.startswith("#"):
                name = line.lstrip("#").strip()
            elif desc == "（无描述）":
                desc = line
                break

    return {"name": name, "desc": desc}


def category_key(raw_path: str, source: str) -> str:
    """分类说明使用与 install.to 相同的逻辑目录，不含 Profile 名。"""
    if not isinstance(raw_path, str):
        raise ValueError(f"{source} 的 categories 必须是「目录路径 → 一句话」")
    text = raw_path.strip().replace("\\", "/")
    normalized = text.strip("/")
    parts = normalized.split("/") if normalized else []
    if text.startswith("/") or not normalized or any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"{source} 中的分类路径无效：{raw_path}")
    return normalized


def load_category_descriptions(profiles: list[Profile]) -> dict[str, str]:
    """读取各 Profile 清单里的分类说明。键是技能树上的逻辑路径。"""
    descriptions: dict[str, str] = {}
    for profile in profiles:
        manifest_file = profile.manifest_file
        if not manifest_file.is_file():
            continue
        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"技能清单不是有效 JSON：{manifest_file}\n{exc}") from exc
        if not isinstance(manifest, dict):
            raise ValueError(f"技能清单必须是对象：{manifest_file}")

        raw = manifest.get("categories", {})
        if not isinstance(raw, dict):
            raise ValueError(f"{manifest_file} 的 categories 必须是对象")

        prefix = "" if profile.name == "default" else f"{profile.name}/"
        for path, desc in raw.items():
            if not isinstance(desc, str) or not desc.strip():
                raise ValueError(f"{manifest_file} 的 categories 必须是「目录路径 → 一句话」")
            key = prefix + category_key(path, str(manifest_file))
            descriptions[key] = " ".join(desc.split())
    return descriptions


def stamp_category_descriptions(node_dict: dict, descriptions: dict[str, str]) -> None:
    for node in node_dict.values():
        if node["is_skill"]:
            continue
        desc = descriptions.get(node["rel_path"].as_posix())
        if desc:
            node["desc"] = desc
        stamp_category_descriptions(node["children"], descriptions)


def scan_registry(base_dir: Path, logical_prefix: Path = Path()) -> dict:
    """遇到一个 SKILL.md 就停止深入；rel_path 始终是不含存储前缀的逻辑路径。"""
    if not base_dir.is_dir():
        return {}

    items = {}
    for entry in sorted(base_dir.iterdir(), key=lambda path: (path.is_file(), path.name)):
        if entry.name.startswith(".") or entry.name in {"__pycache__", "node_modules", "venv", ".venv"}:
            continue
        if not entry.is_dir():
            continue

        rel_path = logical_prefix / entry.name
        if (entry / "SKILL.md").is_file():
            items[entry.name] = {
                "is_skill": True,
                "path": entry,
                "rel_path": rel_path,
                "meta": parse_skill_meta(entry),
            }
        else:
            items[entry.name] = {
                "is_skill": False,
                "path": entry,
                "rel_path": rel_path,
                "children": scan_registry(entry, rel_path),
            }
    return items


def merge_trees(target: dict, incoming: dict) -> None:
    """合并分类；同一逻辑技能只能有一个实际来源。"""
    for key, node in incoming.items():
        if key not in target:
            target[key] = node
            continue

        current = target[key]
        if current["is_skill"] or node["is_skill"]:
            raise ValueError(f"技能逻辑路径冲突：{node['rel_path']}")
        merge_trees(current["children"], node["children"])


def scan_storage(storage_dir: Path, logical_prefix: Path) -> dict:
    """扫描一种存储来源，并将 skills/ 中的未分类技能提升到逻辑根目录。"""
    tree = scan_registry(storage_dir, logical_prefix)
    uncategorized = tree.get("skills")
    if uncategorized and not uncategorized["is_skill"]:
        del tree["skills"]
        merge_trees(tree, scan_registry(storage_dir / "skills", logical_prefix))
    return tree


def collect_profile_trees(profiles: list[Profile]) -> list[tuple[Profile, dict]]:
    """按 Profile 分别构建逻辑技能树（不含 Profile 顶层命名空间，并贴好分类说明）。"""
    result: list[tuple[Profile, dict]] = []
    for profile in profiles:
        profile_tree: dict = {}
        merge_trees(profile_tree, scan_storage(profile.registry_dir, Path()))
        merge_trees(profile_tree, scan_storage(profile.synced_dir, Path()))
        if not profile_tree:
            continue
        descriptions = load_category_descriptions([Profile("default", profile.root_dir)])
        stamp_category_descriptions(profile_tree, descriptions)
        result.append((profile, profile_tree))
    return result


def collect_tree(profiles: list[Profile]) -> dict:
    """手写与下载存储分离，逻辑分类合并；私有 Profile 使用顶层命名空间。"""
    tree: dict = {}
    for profile in profiles:
        prefix = Path() if profile.name == "default" else Path(profile.name)
        profile_tree: dict = {}
        merge_trees(profile_tree, scan_storage(profile.registry_dir, prefix))
        merge_trees(profile_tree, scan_storage(profile.synced_dir, prefix))

        if profile.name == "default":
            merge_trees(tree, profile_tree)
        elif profile_tree:
            merge_trees(
                tree,
                {
                    profile.name: {
                        "is_skill": False,
                        "path": profile.registry_dir,
                        "rel_path": Path(profile.name),
                        "children": profile_tree,
                    }
                },
            )
    stamp_category_descriptions(tree, load_category_descriptions(profiles))
    return tree


def normalize_category_path(raw_path: str) -> list[str]:
    normalized_input = raw_path.strip().replace("\\", "/")
    normalized = normalized_input.strip("/")
    if not normalized:
        if normalized_input.startswith("/"):
            raise ValueError(f"无效的技能分类路径：{raw_path}")
        return []

    parts = normalized.split("/")
    if normalized_input.startswith("/") or any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"无效的技能分类路径：{raw_path}")
    return parts


def lookup_category(tree: dict, parts: list[str]) -> dict | None:
    current = tree
    for part in parts:
        node = current.get(part)
        if not node or node["is_skill"]:
            return None
        current = node["children"]
    return current


def select_category(tree: dict, raw_path: str) -> tuple[dict, Path]:
    parts = normalize_category_path(raw_path)
    if not parts:
        return tree, Path()

    current = lookup_category(tree, parts)
    if current is None:
        raise ValueError(f"指定分类不存在：{'/'.join(parts)}")
    return current, Path(*parts)


def select_profile_categories(
    profile_trees: list[tuple[Profile, dict]], raw_path: str
) -> tuple[list[tuple[str, dict]], Path]:
    """按路径在各 Profile 中查找分类；支持不带 Profile 前缀，同名时返回多组。"""
    parts = normalize_category_path(raw_path)
    if not parts:
        return [(profile.name, tree) for profile, tree in profile_trees], Path()

    # 兼容显式带私有 Profile 前缀的路径（如 private/artideck 或 private）
    for profile, tree in profile_trees:
        if profile.name != "default" and parts[0] == profile.name:
            sub = lookup_category(tree, parts[1:])
            if sub is not None:
                return [(profile.name, sub)], Path(*parts)

    matches: list[tuple[str, dict]] = []
    for profile, tree in profile_trees:
        sub = lookup_category(tree, parts)
        if sub is not None:
            matches.append((profile.name, sub))

    if not matches:
        raise ValueError(f"指定分类不存在：{'/'.join(parts)}")
    return matches, Path(*parts)


def count_skills(node_dict: dict) -> int:
    """统计整棵子树的技能数，供概览展示分类体量。"""
    return sum(
        1 if node["is_skill"] else count_skills(node["children"])
        for node in node_dict.values()
    )


def render_skill(node: dict, prefix: str, connector: str) -> str:
    meta = node["meta"]
    skill_file = node["path"] / "SKILL.md"
    line = f"{prefix}{connector}🎯 {meta['name']} - {shorten(meta['desc'])}"
    return f"{line} (入口: {skill_file})"


def render_overview(node_dict: dict, prefix: str = "") -> list[str]:
    """根视图只披露第一层；分类显示递归技能数，不泄露后代细节。"""
    lines = []
    keys = sorted(node_dict)
    for index, key in enumerate(keys):
        connector = "└── " if index == len(keys) - 1 else "├── "
        node = node_dict[key]
        if node["is_skill"]:
            lines.append(render_skill(node, prefix, connector))
            continue

        children = node["children"]
        count = count_skills(children)
        label = f"{prefix}{connector}📂 {key}/"
        label += "（空）" if not children else f"（{count} 个技能）"
        desc = node.get("desc")
        if desc:
            label += f" - {shorten(desc)}"
        lines.append(label)
    return lines


def render_tree(node_dict: dict, prefix: str = "") -> list[str]:
    """完整展开指定分类下的所有技能，不按数量折叠。"""
    lines = []
    keys = sorted(node_dict)
    for index, key in enumerate(keys):
        is_last = index == len(keys) - 1
        connector = "└── " if is_last else "├── "
        child_prefix = prefix + ("    " if is_last else "│   ")
        node = node_dict[key]

        if node["is_skill"]:
            lines.append(render_skill(node, prefix, connector))
            continue

        children = node["children"]
        label = f"{prefix}{connector}📂 {key}/"
        desc = node.get("desc")
        if desc:
            label += f" - {shorten(desc)}"
        if not children:
            label += "（空）"
        lines.append(label)
        lines.extend(render_tree(children, child_prefix))
    return lines


def render_profiles_overview(
    profile_trees: list[tuple[Profile, dict]], prefix: str = ""
) -> list[str]:
    """根视图直接列出所有已启用 Profile 的第一层条目；同名条目并列展示并标注 Profile。"""
    entries: list[tuple[str, int, str, dict]] = []
    name_counts: dict[str, int] = {}
    for order, (profile, tree) in enumerate(profile_trees):
        for key, node in tree.items():
            entries.append((key, order, profile.name, node))
            name_counts[key] = name_counts.get(key, 0) + 1

    entries.sort(key=lambda item: (item[0], item[1]))
    lines = []
    for index, (key, _, profile_name, node) in enumerate(entries):
        connector = "└── " if index == len(entries) - 1 else "├── "
        tag = f"[{profile_name}]" if name_counts[key] > 1 else ""
        if node["is_skill"]:
            meta = node["meta"]
            skill_file = node["path"] / "SKILL.md"
            line = f"{prefix}{connector}🎯 {meta['name']}{tag} - {shorten(meta['desc'])}"
            lines.append(f"{line} (入口: {skill_file})")
            continue

        children = node["children"]
        count = count_skills(children)
        label = f"{prefix}{connector}📂 {key}/"
        label += "（空）" if not children else f"（{count} 个技能）"
        label += tag
        desc = node.get("desc")
        if desc:
            label += f" - {shorten(desc)}"
        lines.append(label)
    return lines


def skill_directory_completions(profiles: list[Profile], prefix: str) -> list[str]:
    """为 Shell 补全提供与技能树一致的合并分类目录（含无前缀私有分类）。"""
    parent, name_prefix = prefix.rsplit("/", 1) if "/" in prefix else ("", prefix)
    profile_trees = collect_profile_trees(profiles)
    try:
        matches, _ = select_profile_categories(profile_trees, parent)
    except ValueError:
        return []
    parent_prefix = f"{parent}/" if parent else ""
    keys: set[str] = set()
    for _, tree in matches:
        for key, node in tree.items():
            if not node["is_skill"] and key.startswith(name_prefix):
                keys.add(key)
    if not parent:
        for profile, _ in profile_trees:
            if profile.name != "default" and profile.name.startswith(name_prefix):
                keys.add(profile.name)
    return [f"{parent_prefix}{key}/" for key in sorted(keys)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="boss list-skills",
        description="无参数时查看顶层技能概览；指定分类路径时完整展开该子树。",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default="",
        help="分类路径，例如 dev/frontend；省略时显示顶层概览",
    )
    args = parser.parse_args(argv)

    try:
        profiles = load_profiles(REPO_ROOT)
        profile_trees = collect_profile_trees(profiles)
        arg_path = args.path.strip()
        matches, selected_path = select_profile_categories(profile_trees, arg_path)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    if selected_path.parts:
        if len(matches) == 1:
            print(f"📦 boss [子目录视图: {selected_path}]")
            _, tree = matches[0]
            if not tree:
                print("  └── （当前未安装任何技能）")
                return 0
            for line in render_tree(tree, prefix="  "):
                print(line)
            return 0

        print(f"📦 boss [子目录视图: {selected_path}]（匹配 {len(matches)} 个 Profile）")
        for profile_name, tree in matches:
            print()
            print(f"[{profile_name}] {selected_path}/")
            if not tree:
                print("  └── （当前未安装任何技能）")
            else:
                for line in render_tree(tree, prefix="  "):
                    print(line)
        return 0

    total = sum(count_skills(tree) for _, tree in profile_trees)
    active_names = [profile.name for profile in profiles if profile.name != "default"]
    active_text = f"；已启用 Profile: {', '.join(active_names)}" if active_names else ""
    print(f"📦 boss（共 {total} 个技能{active_text}）")

    if not profile_trees:
        print("  └── （当前未安装任何技能）")
        return 0

    for line in render_profiles_overview(profile_trees, prefix="  "):
        print(line)
    print('搜索：boss search-skills "<关键词>"；展开分类：boss list-skills <路径>')
    return 0


if __name__ == "__main__":
    sys.exit(main())
