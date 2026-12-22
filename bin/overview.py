#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Boss 纵览（overview）：汇总全部 Profile、激活状态、下属技能树、描述与来源。

默认输出简略静态纵览（方便 Agent 与命令行直接查看），支持单 Profile 下钻、
完整技能树展开（--tree）、结构化输出（--json），以及显式开启只读交互式终端界面（-i / --interactive）。
严格只读：不写入或修改任何配置、清单、锁文件或技能目录。
"""

from __future__ import annotations

import argparse
import curses
import json
import os
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BIN_DIR = Path(__file__).resolve().parent
ROOT_DIR = BIN_DIR.parent
ROUTER_SCRIPTS_DIR = ROOT_DIR / "boss" / "scripts"
for _directory in (BIN_DIR, ROUTER_SCRIPTS_DIR):
    if str(_directory) not in sys.path:
        sys.path.insert(0, str(_directory))

from list_skills import category_key, parse_skill_meta, shorten  # noqa: E402
from skill_boss_profiles import (  # noqa: E402
    Profile,
    discover_profile_names,
    load_active_profile_names,
)

SKIPPED_DIRS = {"__pycache__", "node_modules", "venv", ".venv"}


# ----------------------------------------------------------------------
# CJK 终端显示宽度与安全截断
# ----------------------------------------------------------------------


def _char_width(ch: str) -> int:
    if not ch:
        return 0
    code = ord(ch)
    if code < 32 or (0x7F <= code < 0xA0):
        return 0
    if unicodedata.combining(ch) or unicodedata.category(ch) in {"Mn", "Me", "Cf"}:
        return 0
    if unicodedata.east_asian_width(ch) in {"W", "F"}:
        return 2
    return 1


def display_width(text: str) -> int:
    """计算字符串在终端中的显示列宽（基于 East Asian Width 处理中文与符号）。"""
    if not text:
        return 0
    sanitized = text.replace("\t", "  ").replace("\r", " ").replace("\n", " ")
    return sum(_char_width(ch) for ch in sanitized)


def pad_or_truncate(text: str, width: int) -> str:
    """将字符串按终端显示列宽填充空格或截断（带省略号），确保列宽不越界。"""
    if width <= 0:
        return ""
    sanitized = (text or "").replace("\t", "  ").replace("\r", " ").replace("\n", " ")
    total = display_width(sanitized)
    if total <= width:
        return sanitized + (" " * (width - total))

    if width == 1:
        return "…"

    budget = width - 1  # 预留 1 列给 '…'
    out: list[str] = []
    used = 0
    for ch in sanitized:
        w = _char_width(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    result = "".join(out) + "…"
    used += 1
    if used < width:
        result += " " * (width - used)
    return result


def _wrap_display_lines(text: str, width: int) -> list[str]:
    """按终端显示列宽对多行文本自动换行。"""
    if width <= 1:
        return [text] if text else [""]
    paragraphs = (text or "").splitlines() or [""]
    wrapped: list[str] = []
    for para in paragraphs:
        if not para:
            wrapped.append("")
            continue
        current: list[str] = []
        used = 0
        for ch in para.replace("\t", "  "):
            w = _char_width(ch)
            if current and used + w > width:
                wrapped.append("".join(current))
                current = [ch]
                used = w
            else:
                current.append(ch)
                used += w
        wrapped.append("".join(current))
    return wrapped or [""]


# ----------------------------------------------------------------------
# 数据模型
# ----------------------------------------------------------------------


@dataclass
class TreeNode:
    """Profile 技能树中的分类节点或技能节点。"""

    is_skill: bool
    name: str
    logical_path: str
    desc: str | None = None
    entry_path: str | None = None
    origin: str | None = None  # "manual" | "synced" | None (分类节点)
    source_from: str | None = None
    source_detail: str | None = None
    children: list[TreeNode] = field(default_factory=list)

    @property
    def skill_count(self) -> int:
        if self.is_skill:
            return 1
        return sum(child.skill_count for child in self.children)

    @property
    def manual_skill_count(self) -> int:
        if self.is_skill:
            return 1 if self.origin == "manual" else 0
        return sum(child.manual_skill_count for child in self.children)

    @property
    def synced_skill_count(self) -> int:
        if self.is_skill:
            return 1 if self.origin == "synced" else 0
        return sum(child.synced_skill_count for child in self.children)

    def to_dict(self) -> dict[str, Any]:
        if self.is_skill:
            return {
                "type": "skill",
                "isSkill": True,
                "name": self.name,
                "logicalPath": self.logical_path,
                "desc": self.desc or "（无描述）",
                "entryPath": self.entry_path or "",
                "origin": self.origin or "manual",
                "sourceFrom": self.source_from,
                "sourceDetail": self.source_detail,
            }
        return {
            "type": "category",
            "isSkill": False,
            "name": self.name,
            "logicalPath": self.logical_path,
            "desc": self.desc,
            "skillCount": self.skill_count,
            "manualSkillCount": self.manual_skill_count,
            "syncedSkillCount": self.synced_skill_count,
            "children": [child.to_dict() for child in self.children],
        }


@dataclass
class ProfileOverview:
    """单个 Profile 的完整纵览信息。"""

    name: str
    active: bool
    builtin: bool
    exists: bool
    status: str
    root_dir: Path
    has_system_md: bool
    sources: list[dict[str, Any]]
    skill_count: int | None
    manual_skill_count: int
    synced_skill_count: int
    categories: list[dict[str, Any]]
    nodes: list[TreeNode]

    @property
    def source_count(self) -> int:
        return len(self.sources)

    @property
    def tree(self) -> list[dict[str, Any]]:
        return [node.to_dict() for node in self.nodes]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "active": self.active,
            "builtin": self.builtin,
            "exists": self.exists,
            "status": self.status,
            "rootDir": str(self.root_dir),
            "hasSystemMd": self.has_system_md,
            "sourceCount": self.source_count,
            "sources": list(self.sources),
            "skillCount": self.skill_count,
            "manualSkillCount": self.manual_skill_count,
            "syncedSkillCount": self.synced_skill_count,
            "categories": list(self.categories),
            "tree": self.tree,
        }


@dataclass(frozen=True)
class OverviewSummary:
    total_profiles: int
    active_profiles: int
    active_skills: int

    @property
    def totalProfiles(self) -> int:  # noqa: N802
        return self.total_profiles

    @property
    def activeProfiles(self) -> int:  # noqa: N802
        return self.active_profiles

    @property
    def activeSkills(self) -> int:  # noqa: N802
        return self.active_skills

    def to_dict(self) -> dict[str, int]:
        return {
            "totalProfiles": self.total_profiles,
            "activeProfiles": self.active_profiles,
            "activeSkills": self.active_skills,
        }


@dataclass
class OverviewReport:
    repo_root: Path
    summary: OverviewSummary
    profiles: list[ProfileOverview]

    def find_profile(self, name: str) -> ProfileOverview | None:
        for profile in self.profiles:
            if profile.name == name:
                return profile
        return None

    def to_dict(self, *, profile_name: str | None = None) -> dict[str, Any]:
        selected = _select_profiles(self, profile_name)
        summary = (
            self.summary.to_dict()
            if profile_name is None
            else {
                "totalProfiles": len(selected),
                "activeProfiles": sum(1 for p in selected if p.active),
                "activeSkills": sum((p.skill_count or 0) for p in selected if p.active),
            }
        )
        return {
            "summary": summary,
            "profiles": [profile.to_dict() for profile in selected],
        }


# ----------------------------------------------------------------------
# 核心只读扫描引擎
# ----------------------------------------------------------------------


def _read_json_dict_lenient(file_path: Path) -> dict[str, Any]:
    """只读加载可选 JSON 对象文件；不存在或损坏时安全回退为空字典。"""
    if not file_path.is_file():
        return {}
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_manifest_strict_or_empty(manifest_file: Path) -> dict[str, Any]:
    """读取 Profile 的 sources.json；不存在时返回空字典。"""
    if not manifest_file.is_file():
        return {}
    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"技能清单不是有效 JSON：{manifest_file}\n{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"技能清单必须是对象：{manifest_file}")
    return data


def _collect_profile_sources(
    manifest: dict[str, Any], lock: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """合并 sources.json 与 sources.lock.json 中的上游源元数据。"""
    raw_manifest_sources = manifest.get("sources")
    manifest_sources = raw_manifest_sources if isinstance(raw_manifest_sources, dict) else {}

    raw_lock_sources = lock.get("sources")
    lock_sources = raw_lock_sources if isinstance(raw_lock_sources, dict) else {}

    ordered_ids: list[str] = []
    for source_id in manifest_sources:
        if isinstance(source_id, str) and source_id not in ordered_ids:
            ordered_ids.append(source_id)
    for source_id in sorted(lock_sources):
        if isinstance(source_id, str) and source_id not in ordered_ids:
            ordered_ids.append(source_id)

    sources_list: list[dict[str, Any]] = []
    sources_by_id: dict[str, dict[str, Any]] = {}
    for source_id in ordered_ids:
        m_spec = manifest_sources.get(source_id)
        m_dict = m_spec if isinstance(m_spec, dict) else {}
        l_spec = lock_sources.get(source_id)
        l_dict = l_spec if isinstance(l_spec, dict) else {}

        method = (
            m_dict.get("method")
            or m_dict.get("type")
            or l_dict.get("method")
            or l_dict.get("type")
            or "git"
        )
        repo = m_dict.get("repo") or l_dict.get("repo") or m_dict.get("url") or l_dict.get("url")
        ref = m_dict.get("ref") or l_dict.get("ref")
        commit = l_dict.get("commit") or l_dict.get("version") or l_dict.get("revision")

        item: dict[str, Any] = {
            "id": source_id,
            "type": str(method),
            "method": str(method),
            "repo": str(repo) if repo else None,
            "ref": str(ref) if ref else None,
            "commit": str(commit) if commit else None,
        }
        sources_list.append(item)
        sources_by_id[source_id] = item

    return sources_list, sources_by_id


def _format_source_detail(source_info: dict[str, Any] | None) -> str | None:
    if not source_info:
        return None
    repo = source_info.get("repo")
    commit = source_info.get("commit")
    ref = source_info.get("ref")
    method = source_info.get("method") or source_info.get("type") or "git"

    parts: list[str] = []
    if repo:
        parts.append(str(repo))
    if commit:
        parts.append(f"@ {str(commit)[:8]}")
    elif ref:
        parts.append(f"@ {ref}")
    if method:
        parts.append(f"({method})")
    return " ".join(parts) if parts else None


def _resolve_synced_source(
    *,
    storage_rel_path: str,
    logical_path: str,
    lock_installed: dict[str, Any],
    manifest_install: list[Any],
    sources_by_id: dict[str, dict[str, Any]],
) -> tuple[str | None, str | None]:
    """为同步技能匹配上游来源 from 与详情，兼容 skills/<name> 与提升后的 <name>。"""
    candidates: list[str] = []
    for raw in (storage_rel_path, logical_path, f"skills/{logical_path}"):
        norm = raw.strip().replace("\\", "/").strip("/")
        if norm and norm not in candidates:
            candidates.append(norm)

    source_from: str | None = None

    # 1. 优先从 sources.lock.json 的 installed 精确匹配
    for key in candidates:
        record = lock_installed.get(key)
        if isinstance(record, dict) and record.get("from"):
            source_from = str(record["from"])
            break

    # 2. 兜底从 sources.json 的 install 列表匹配（含精确 to 与套件 skill == "*"）
    if source_from is None:
        for entry in manifest_install:
            if not isinstance(entry, dict):
                continue
            entry_from = entry.get("from")
            entry_to = entry.get("to")
            if not isinstance(entry_from, str) or not entry_from:
                continue
            if not isinstance(entry_to, str) or not entry_to.strip():
                continue
            norm_to = entry_to.strip().replace("\\", "/").strip("/")
            if norm_to in candidates:
                source_from = entry_from
                break
            if entry.get("skill") == "*":
                prefix = f"{norm_to}/"
                if any(cand.startswith(prefix) for cand in candidates):
                    source_from = entry_from
                    break

    source_info = sources_by_id.get(source_from) if source_from else None
    return source_from, _format_source_detail(source_info)


def _scan_dir_with_origin(
    base_dir: Path,
    storage_root: Path,
    origin: str,
    logical_prefix: Path = Path(),
) -> dict[str, dict[str, Any]]:
    """扫描存储目录，保留磁盘相对路径（storage_rel_path）用于同步来源追踪。"""
    if not base_dir.is_dir():
        return {}

    items: dict[str, dict[str, Any]] = {}
    for entry in sorted(base_dir.iterdir(), key=lambda p: (p.is_file(), p.name)):
        if entry.name.startswith(".") or entry.name in SKIPPED_DIRS:
            continue
        if not entry.is_dir():
            continue

        rel_path = logical_prefix / entry.name
        if (entry / "SKILL.md").is_file():
            items[entry.name] = {
                "is_skill": True,
                "path": entry,
                "rel_path": rel_path,
                "storage_rel_path": entry.relative_to(storage_root).as_posix(),
                "origin": origin,
                "meta": parse_skill_meta(entry),
            }
        else:
            items[entry.name] = {
                "is_skill": False,
                "path": entry,
                "rel_path": rel_path,
                "children": _scan_dir_with_origin(entry, storage_root, origin, rel_path),
            }
    return items


def _merge_raw_trees(target: dict[str, dict[str, Any]], incoming: dict[str, dict[str, Any]]) -> None:
    for key, node in incoming.items():
        if key not in target:
            target[key] = node
            continue
        current = target[key]
        if current["is_skill"] or node["is_skill"]:
            raise ValueError(f"技能逻辑路径冲突：{node['rel_path']}")
        _merge_raw_trees(current["children"], node["children"])


def _scan_storage_with_origin(storage_dir: Path, origin: str) -> dict[str, dict[str, Any]]:
    """扫描单个存储源，并将 skills/ 下的未分类技能提升到该 Profile 的逻辑根。"""
    tree = _scan_dir_with_origin(storage_dir, storage_dir, origin, Path())
    uncategorized = tree.get("skills")
    if uncategorized and not uncategorized["is_skill"]:
        del tree["skills"]
        promoted = _scan_dir_with_origin(storage_dir / "skills", storage_dir, origin, Path())
        _merge_raw_trees(tree, promoted)
    return tree


def _load_profile_category_descriptions(
    manifest: dict[str, Any], manifest_file: Path
) -> dict[str, str]:
    raw = manifest.get("categories", {})
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{manifest_file} 的 categories 必须是对象")
    descriptions: dict[str, str] = {}
    for path, desc in raw.items():
        if not isinstance(desc, str) or not desc.strip():
            raise ValueError(f"{manifest_file} 的 categories 必须是「目录路径 → 一句话」")
        key = category_key(path, str(manifest_file))
        descriptions[key] = " ".join(desc.split())
    return descriptions


def _build_tree_nodes(
    raw_dict: dict[str, dict[str, Any]],
    *,
    category_descs: dict[str, str],
    lock_installed: dict[str, Any],
    manifest_install: list[Any],
    sources_by_id: dict[str, dict[str, Any]],
) -> list[TreeNode]:
    nodes: list[TreeNode] = []
    for key in sorted(raw_dict):
        raw = raw_dict[key]
        logical_path = raw["rel_path"].as_posix()
        if raw["is_skill"]:
            meta = raw["meta"]
            origin = raw["origin"]
            source_from: str | None = None
            source_detail: str | None = None
            if origin == "synced":
                source_from, source_detail = _resolve_synced_source(
                    storage_rel_path=raw["storage_rel_path"],
                    logical_path=logical_path,
                    lock_installed=lock_installed,
                    manifest_install=manifest_install,
                    sources_by_id=sources_by_id,
                )
            nodes.append(
                TreeNode(
                    is_skill=True,
                    name=meta["name"],
                    logical_path=logical_path,
                    desc=meta["desc"],
                    entry_path=str(raw["path"] / "SKILL.md"),
                    origin=origin,
                    source_from=source_from,
                    source_detail=source_detail,
                )
            )
        else:
            children = _build_tree_nodes(
                raw["children"],
                category_descs=category_descs,
                lock_installed=lock_installed,
                manifest_install=manifest_install,
                sources_by_id=sources_by_id,
            )
            nodes.append(
                TreeNode(
                    is_skill=False,
                    name=key,
                    logical_path=logical_path,
                    desc=category_descs.get(logical_path),
                    children=children,
                )
            )
    return nodes


def _scan_single_profile(
    profile: Profile,
    *,
    active: bool,
    builtin: bool,
    status: str,
) -> ProfileOverview:
    exists = profile.root_dir.is_dir()
    if not exists:
        return ProfileOverview(
            name=profile.name,
            active=active,
            builtin=builtin,
            exists=False,
            status=status,
            root_dir=profile.root_dir,
            has_system_md=False,
            sources=[],
            skill_count=None,
            manual_skill_count=0,
            synced_skill_count=0,
            categories=[],
            nodes=[],
        )

    has_system_md = profile.system_file.is_file()
    manifest = _read_manifest_strict_or_empty(profile.manifest_file)
    lock = _read_json_dict_lenient(profile.lock_file)

    sources_list, sources_by_id = _collect_profile_sources(manifest, lock)
    category_descs = _load_profile_category_descriptions(manifest, profile.manifest_file)

    raw_lock_installed = lock.get("installed")
    lock_installed = raw_lock_installed if isinstance(raw_lock_installed, dict) else {}
    raw_manifest_install = manifest.get("install")
    manifest_install = raw_manifest_install if isinstance(raw_manifest_install, list) else []

    merged_raw: dict[str, dict[str, Any]] = {}
    _merge_raw_trees(merged_raw, _scan_storage_with_origin(profile.registry_dir, "manual"))
    _merge_raw_trees(merged_raw, _scan_storage_with_origin(profile.synced_dir, "synced"))

    nodes = _build_tree_nodes(
        merged_raw,
        category_descs=category_descs,
        lock_installed=lock_installed,
        manifest_install=manifest_install,
        sources_by_id=sources_by_id,
    )

    manual_count = sum(n.manual_skill_count for n in nodes)
    synced_count = sum(n.synced_skill_count for n in nodes)
    total_count = manual_count + synced_count

    categories = [
        {
            "name": node.name,
            "logicalPath": node.logical_path,
            "desc": node.desc,
            "skillCount": node.skill_count,
            "manualSkillCount": node.manual_skill_count,
            "syncedSkillCount": node.synced_skill_count,
        }
        for node in nodes
        if not node.is_skill
    ]

    return ProfileOverview(
        name=profile.name,
        active=active,
        builtin=builtin,
        exists=True,
        status=status,
        root_dir=profile.root_dir,
        has_system_md=has_system_md,
        sources=sources_list,
        skill_count=total_count,
        manual_skill_count=manual_count,
        synced_skill_count=synced_count,
        categories=categories,
        nodes=nodes,
    )


def collect_overview(repo_root: Path = ROOT_DIR) -> OverviewReport:
    """只读收集仓库下全部 Profile（默认、已激活、未激活）及其技能树与来源信息。"""
    repo_root = Path(repo_root).resolve()
    active_names = load_active_profile_names(repo_root / "config.json")
    discovered_names = discover_profile_names(repo_root)

    profiles: list[ProfileOverview] = [
        _scan_single_profile(
            Profile("default", repo_root),
            active=True,
            builtin=True,
            status="内置，已激活",
        )
    ]

    for name in active_names:
        prof = Profile(name, repo_root / "profiles" / name)
        status = "已激活" if prof.root_dir.is_dir() else "已激活，但目录不存在"
        profiles.append(
            _scan_single_profile(
                prof,
                active=True,
                builtin=False,
                status=status,
            )
        )

    for name in discovered_names:
        if name not in active_names:
            prof = Profile(name, repo_root / "profiles" / name)
            profiles.append(
                _scan_single_profile(
                    prof,
                    active=False,
                    builtin=False,
                    status="未激活",
                )
            )

    summary = OverviewSummary(
        total_profiles=len(profiles),
        active_profiles=sum(1 for p in profiles if p.active),
        active_skills=sum((p.skill_count or 0) for p in profiles if p.active),
    )
    return OverviewReport(repo_root=repo_root, summary=summary, profiles=profiles)


# ----------------------------------------------------------------------
# 静态终端渲染与 JSON 渲染
# ----------------------------------------------------------------------


def _coerce_report(report: OverviewReport | dict[str, Any]) -> OverviewReport:
    if isinstance(report, OverviewReport):
        return report
    raise TypeError(f"期望 OverviewReport，收到 {type(report).__name__}")


def _select_profiles(
    report: OverviewReport, profile_name: str | None
) -> list[ProfileOverview]:
    if not profile_name:
        return list(report.profiles)
    matched = report.find_profile(profile_name)
    if matched is None:
        raise ValueError(f"未找到 Profile: {profile_name}")
    return [matched]


def _skill_origin_tag(node: TreeNode) -> str:
    if node.origin == "synced":
        return f"[同步:{node.source_from}]" if node.source_from else "[同步]"
    return ""


def _render_skill_line(node: TreeNode, prefix: str, connector: str) -> str:
    tag = _skill_origin_tag(node)
    tag_part = f" {tag}" if tag else ""
    desc = shorten(node.desc or "（无描述）")
    return f"{prefix}{connector}🎯 {node.name}{tag_part} - {desc} (入口: {node.entry_path})"


def _render_top_nodes(nodes: list[TreeNode], prefix: str) -> list[str]:
    """渲染 Profile 顶层分类概览（含提升到根层的未分类技能）。"""
    lines: list[str] = []
    for idx, node in enumerate(nodes):
        connector = "└── " if idx == len(nodes) - 1 else "├── "
        if node.is_skill:
            lines.append(_render_skill_line(node, prefix, connector))
            continue
        if not node.children:
            label = f"{prefix}{connector}📂 {node.name}/（空）"
        else:
            label = (
                f"{prefix}{connector}📂 {node.name}/"
                f"（{node.skill_count} 个技能：手写 {node.manual_skill_count} / 同步 {node.synced_skill_count}）"
            )
        if node.desc:
            label += f" - {shorten(node.desc)}"
        lines.append(label)
    return lines


def _render_expanded_nodes(nodes: list[TreeNode], prefix: str) -> list[str]:
    """递归完整展开分类与下属全部技能。"""
    lines: list[str] = []
    for idx, node in enumerate(nodes):
        is_last = idx == len(nodes) - 1
        connector = "└── " if is_last else "├── "
        child_prefix = prefix + ("    " if is_last else "│   ")
        if node.is_skill:
            lines.append(_render_skill_line(node, prefix, connector))
            continue
        count_text = "（空）" if not node.children else f"（{node.skill_count} 个技能）"
        label = f"{prefix}{connector}📂 {node.name}/{count_text}"
        if node.desc:
            label += f" - {shorten(node.desc)}"
        lines.append(label)
        lines.extend(_render_expanded_nodes(node.children, child_prefix))
    return lines


def render_plain(
    report: OverviewReport,
    *,
    expand_tree: bool = False,
    profile_name: str | None = None,
) -> list[str]:
    """将纵览结果渲染为静态终端文本行列表。"""
    report = _coerce_report(report)
    selected = _select_profiles(report, profile_name)
    lines: list[str] = []

    if profile_name:
        target = selected[0]
        count_str = "目录缺失" if target.skill_count is None else f"{target.skill_count} 个技能"
        lines.append(f"🧭 Boss 纵览 [Profile: {target.name}]（{target.status} · {count_str}）")
    else:
        s = report.summary
        lines.append(
            f"🧭 Boss 纵览（共 {s.total_profiles} 个 Profile，"
            f"已激活 {s.active_profiles} 个，当前激活 {s.active_skills} 个技能）"
        )

    for p_idx, prof in enumerate(selected):
        is_last_prof = p_idx == len(selected) - 1
        p_conn = "└── " if is_last_prof else "├── "
        body_prefix = "    " if is_last_prof else "│   "

        if not prof.active:
            mark = "💤"
        elif not prof.exists:
            mark = "⚠️"
        else:
            mark = "🟢"

        count_badge = "目录不存在" if prof.skill_count is None else f"{prof.skill_count} 个技能"
        lines.append(f"{p_conn}📦 {mark} {prof.name} [{prof.status}] · {count_badge}")
        sys_label = "已配置" if prof.has_system_md else "无"
        lines.append(f"{body_prefix}目录: {prof.root_dir} · SYSTEM.md: {sys_label}")

        if not prof.exists:
            lines.append(f"{body_prefix}提示: 目录不存在，请检查路径或编辑 config.json 的 activeProfiles")
            continue

        source_names = ", ".join(src["id"] for src in prof.sources[:6])
        if len(prof.sources) > 6:
            source_names += f" 等 {prof.source_count} 个"
        source_suffix = f"（{source_names}）" if prof.sources else ""
        lines.append(
            f"{body_prefix}统计: 手写 {prof.manual_skill_count} 个 / "
            f"同步 {prof.synced_skill_count} 个 · 上游来源 {prof.source_count} 个{source_suffix}"
        )

        if not prof.nodes:
            lines.append(f"{body_prefix}└── （当前未安装任何技能）")
        elif expand_tree:
            lines.extend(_render_expanded_nodes(prof.nodes, body_prefix))
        else:
            lines.extend(_render_top_nodes(prof.nodes, body_prefix))

    if not profile_name:
        lines.append(
            "提示：查看单 Profile 详情 boss overview <Profile名>；"
            "展开全部技能树 boss overview --tree；"
            "交互浏览 boss overview --interactive"
        )
    return lines


def render_json(report: OverviewReport, *, profile_name: str | None = None) -> str:
    """将纵览结果渲染为 UTF-8 JSON 字符串。"""
    report = _coerce_report(report)
    payload = report.to_dict(profile_name=profile_name)
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ----------------------------------------------------------------------
# TUI 模式判定
# ----------------------------------------------------------------------


def _arg_value(args: Any, name: str, default: Any = None) -> Any:
    if isinstance(args, dict):
        return args.get(name, default)
    return getattr(args, name, default)


def should_use_tui(
    args: Any,
    *,
    stdin_isatty: bool | None = None,
    stdout_isatty: bool | None = None,
    term: str | None = None,
) -> bool:
    """判定是否应启动交互式 curses TUI；默认静态输出，仅显式传 -i/--interactive 且终端有效时启动。"""
    if not bool(_arg_value(args, "interactive", False)):
        return False
    if bool(_arg_value(args, "tree", False)) or bool(_arg_value(args, "json", False)):
        return False

    in_tty = sys.stdin.isatty() if stdin_isatty is None else bool(stdin_isatty)
    out_tty = sys.stdout.isatty() if stdout_isatty is None else bool(stdout_isatty)
    term_value = os.environ.get("TERM", "") if term is None else term
    if not in_tty or not out_tty:
        return False
    if not term_value or term_value.strip().lower() == "dumb":
        return False
    return True


# ----------------------------------------------------------------------
# 只读交互式 Curses TUI（「🧭 Boss 纵览」）
# ----------------------------------------------------------------------


@dataclass
class _FlatRow:
    kind: str  # "profile" | "category" | "skill"
    node_id: str
    parent_id: str | None
    depth: int
    expandable: bool
    expanded: bool
    profile: ProfileOverview
    node: TreeNode | None = None


def _profile_badge(prof: ProfileOverview) -> str:
    if prof.builtin:
        return "[已激活·内置]"
    if prof.active and prof.exists:
        return "[已激活]"
    if prof.active and not prof.exists:
        return "[目录缺失]"
    return "[未激活]"


def _node_matches_query(prof: ProfileOverview, node: TreeNode, q: str) -> bool:
    haystacks = [
        node.name,
        node.logical_path,
        node.desc or "",
        node.source_from or "",
        node.source_detail or "",
        prof.name,
    ]
    if node.is_skill:
        haystacks.append("手写" if node.origin == "manual" else "同步")
    return any(q in text.lower() for text in haystacks)


def _filter_tree_nodes(prof: ProfileOverview, nodes: list[TreeNode], q: str) -> list[TreeNode]:
    filtered: list[TreeNode] = []
    for node in nodes:
        if node.is_skill:
            if _node_matches_query(prof, node, q):
                filtered.append(node)
        else:
            if _node_matches_query(prof, node, q):
                filtered.append(node)
            else:
                matched_children = _filter_tree_nodes(prof, node.children, q)
                if matched_children:
                    filtered.append(
                        TreeNode(
                            is_skill=False,
                            name=node.name,
                            logical_path=node.logical_path,
                            desc=node.desc,
                            children=matched_children,
                        )
                    )
    return filtered


class _OverviewTui:
    def __init__(self, report: OverviewReport, initial_profile: str | None = None) -> None:
        self.report = report
        self.initial_profile = initial_profile
        self.expanded_ids: set[str] = set()
        self.cursor: int = 0
        self.tree_scroll: int = 0
        self.detail_scroll: int = 0
        self.filter_query: str = ""
        self.filter_editing: bool = False

        if initial_profile:
            self.expanded_ids.add(f"p:{initial_profile}")
        else:
            for prof in report.profiles:
                if prof.active and prof.exists:
                    self.expanded_ids.add(f"p:{prof.name}")

    def _collect_all_expandable_ids(self) -> set[str]:
        ids: set[str] = set()

        def walk(prof_name: str, nodes: list[TreeNode]) -> None:
            for n in nodes:
                if not n.is_skill and n.children:
                    ids.add(f"c:{prof_name}:{n.logical_path}")
                    walk(prof_name, n.children)

        for prof in self.report.profiles:
            if prof.exists and prof.nodes:
                ids.add(f"p:{prof.name}")
                walk(prof.name, prof.nodes)
        return ids

    def _build_rows(self) -> list[_FlatRow]:
        rows: list[_FlatRow] = []
        q = self.filter_query.strip().lower()

        def append_nodes(
            prof: ProfileOverview,
            nodes: list[TreeNode],
            parent_id: str,
            depth: int,
            force_expand: bool,
        ) -> None:
            for node in nodes:
                if node.is_skill:
                    rows.append(
                        _FlatRow(
                            kind="skill",
                            node_id=f"s:{prof.name}:{node.logical_path}",
                            parent_id=parent_id,
                            depth=depth,
                            expandable=False,
                            expanded=False,
                            profile=prof,
                            node=node,
                        )
                    )
                else:
                    cid = f"c:{prof.name}:{node.logical_path}"
                    expandable = bool(node.children)
                    is_expanded = expandable and (force_expand or cid in self.expanded_ids)
                    rows.append(
                        _FlatRow(
                            kind="category",
                            node_id=cid,
                            parent_id=parent_id,
                            depth=depth,
                            expandable=expandable,
                            expanded=is_expanded,
                            profile=prof,
                            node=node,
                        )
                    )
                    if is_expanded:
                        append_nodes(prof, node.children, cid, depth + 1, force_expand)

        for prof in self.report.profiles:
            pid = f"p:{prof.name}"
            if q:
                prof_self_match = q in prof.name.lower() or q in prof.status.lower()
                matched_nodes = (
                    prof.nodes if prof_self_match else _filter_tree_nodes(prof, prof.nodes, q)
                )
                if not prof_self_match and not matched_nodes:
                    continue
                expandable = prof.exists and bool(matched_nodes)
                is_expanded = expandable
                rows.append(
                    _FlatRow(
                        kind="profile",
                        node_id=pid,
                        parent_id=None,
                        depth=0,
                        expandable=expandable,
                        expanded=is_expanded,
                        profile=prof,
                    )
                )
                if is_expanded:
                    append_nodes(prof, matched_nodes, pid, 1, True)
            else:
                expandable = prof.exists and bool(prof.nodes)
                is_expanded = expandable and (pid in self.expanded_ids)
                rows.append(
                    _FlatRow(
                        kind="profile",
                        node_id=pid,
                        parent_id=None,
                        depth=0,
                        expandable=expandable,
                        expanded=is_expanded,
                        profile=prof,
                    )
                )
                if is_expanded:
                    append_nodes(prof, prof.nodes, pid, 1, False)

        return rows

    def _format_row_label(self, row: _FlatRow) -> str:
        indent = "  " * row.depth
        if row.kind == "profile":
            prof = row.profile
            arrow = ("▾ " if row.expanded else "▸ ") if row.expandable else "• "
            badge = _profile_badge(prof)
            count = "—" if prof.skill_count is None else f"{prof.skill_count}"
            return f"{indent}{arrow}{prof.name} {badge} ({count})"
        assert row.node is not None
        node = row.node
        if row.kind == "category":
            arrow = ("▾ " if row.expanded else "▸ ") if row.expandable else "• "
            return f"{indent}{arrow}{node.name}/ ({node.skill_count})"
        tag = _skill_origin_tag(node)
        return f"{indent}  · {node.name} {tag}" if tag else f"{indent}  · {node.name}"

    def _build_detail_lines(self, row: _FlatRow | None, width: int) -> list[tuple[str, bool]]:
        """构建详情面板行列表：每项为 (文本, 是否高亮标题)。"""
        wrap_w = max(12, width - 2)
        if row is None:
            return [("（无匹配结果，按 Esc 清空过滤条件）", True)]

        out: list[tuple[str, bool]] = []

        def add_heading(title: str) -> None:
            if out:
                out.append(("", False))
            out.append((title, True))

        def add_wrapped(text: str, prefix: str = "") -> None:
            sub_w = max(8, wrap_w - display_width(prefix))
            for idx, line in enumerate(_wrap_display_lines(text, sub_w)):
                lead = prefix if idx == 0 else (" " * display_width(prefix))
                out.append((f"{lead}{line}", False))

        prof = row.profile
        if row.kind == "profile":
            add_heading(f"Profile: {prof.name}")
            add_wrapped(f"{_profile_badge(prof)}  ({prof.status})", "激活状态: ")
            dir_state = "存在" if prof.exists else "不存在"
            add_wrapped(f"{prof.root_dir} ({dir_state})", "根目录:   ")
            sys_text = (
                f"存在 ({prof.root_dir / 'SYSTEM.md'})"
                if prof.has_system_md
                else "未配置 (无 SYSTEM.md)"
            )
            add_wrapped(sys_text, "SYSTEM.md: ")
            if prof.exists:
                add_wrapped(
                    f"共 {prof.skill_count} 个（手写 {prof.manual_skill_count} / 同步 {prof.synced_skill_count}）",
                    "技能统计: ",
                )
                add_wrapped(f"{len(prof.categories)} 个顶层分类", "分类数量: ")
            else:
                add_wrapped("目录缺失，无法扫描技能树与清单", "技能统计: ")

            add_heading(f"上游来源清单 ({prof.source_count})")
            if not prof.sources:
                add_wrapped("（未配置上游来源 sources.json）")
            else:
                for src in prof.sources:
                    ver = (
                        f"@ {src['commit'][:8]}"
                        if src.get("commit")
                        else (f"@ {src['ref']}" if src.get("ref") else "")
                    )
                    repo_text = src.get("repo") or ""
                    detail = " ".join(p for p in (f"[{src['method']}]", repo_text, ver) if p)
                    add_wrapped(detail, f"• {src['id']}: ")

            add_heading("启停说明（只读视图）")
            if prof.builtin:
                add_wrapped("default 为内置默认 Profile，始终处于激活状态。本纵览界面严格只读。")
            else:
                add_wrapped(
                    f"本纵览界面严格只读，不会修改任何配置。如需启用或停用「{prof.name}」，"
                    f"请编辑 {self.report.repo_root / 'config.json'} 中的 activeProfiles 数组。"
                )
            return out

        assert row.node is not None
        node = row.node
        prof_state = "已激活" if prof.active else "未激活"

        if row.kind == "category":
            add_heading(f"分类: {node.name}/")
            add_wrapped(f"{prof.name} ({prof_state})", "所属 Profile: ")
            add_wrapped(node.logical_path, "逻辑路径:     ")
            if prof.name != "default":
                add_wrapped(f"{prof.name}/{node.logical_path}", "路由路径:     ")
            add_wrapped(
                f"共 {node.skill_count} 个（手写 {node.manual_skill_count} / 同步 {node.synced_skill_count}）",
                "递归技能数:   ",
            )
            add_heading("分类说明")
            add_wrapped(node.desc or "（未在 sources.json 的 categories 中配置说明）")
            return out

        # 技能详情
        add_heading(f"技能: {node.name}")
        add_wrapped(f"{prof.name} ({prof_state})", "所属 Profile: ")
        add_wrapped(node.logical_path, "逻辑路径:     ")
        if node.origin == "synced":
            from_label = f"同步自 {node.source_from}" if node.source_from else "同步技能"
            add_wrapped(from_label, "技能来源:     ")
            if node.source_detail:
                add_wrapped(node.source_detail, "上游详情:     ")
        else:
            add_wrapped("手写（本地直接维护）", "技能来源:     ")

        add_heading("技能描述 (description)")
        add_wrapped(node.desc or "（无描述）")

        add_heading("入口路径 (SKILL.md)")
        add_wrapped(node.entry_path or "")
        return out

    @staticmethod
    def _safe_addstr(
        stdscr: Any, y: int, x: int, text: str, max_width: int, attr: int = 0
    ) -> None:
        h, w = stdscr.getmaxyx()
        if y < 0 or y >= h or x < 0 or x >= w or max_width <= 0:
            return
        # 避免写入右下角最后一格引发 curses.error
        avail = (w - 1 - x) if y == h - 1 else (w - x)
        limit = min(max_width, avail)
        if limit <= 0:
            return
        rendered = pad_or_truncate(text, limit)
        try:
            stdscr.addstr(y, x, rendered, attr)
        except curses.error:
            pass

    def run(self, stdscr: Any) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass

        attr_header = curses.A_BOLD | curses.A_REVERSE
        attr_selected = curses.A_REVERSE | curses.A_BOLD
        attr_bold = curses.A_BOLD
        attr_dim = getattr(curses, "A_DIM", 0)

        if curses.has_colors():
            try:
                curses.start_color()
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_GREEN, -1)
                curses.init_pair(3, curses.COLOR_YELLOW, -1)
                attr_bold |= curses.color_pair(1)
            except curses.error:
                pass

        # 若指定了初始 Profile，光标定位到该 Profile
        if self.initial_profile:
            init_rows = self._build_rows()
            for idx, r in enumerate(init_rows):
                if r.kind == "profile" and r.profile.name == self.initial_profile:
                    self.cursor = idx
                    break

        while True:
            rows = self._build_rows()
            if not rows:
                self.cursor = 0
                self.tree_scroll = 0
            else:
                self.cursor = max(0, min(self.cursor, len(rows) - 1))

            selected_row = rows[self.cursor] if rows else None
            self._render(
                stdscr,
                rows,
                selected_row,
                attr_header=attr_header,
                attr_selected=attr_selected,
                attr_bold=attr_bold,
                attr_dim=attr_dim,
            )

            try:
                key = stdscr.get_wch()
            except curses.error:
                continue
            except KeyboardInterrupt:
                break

            if key == curses.KEY_RESIZE:
                continue

            if self.filter_editing:
                if self._handle_filter_key(key):
                    continue

            if not self._handle_nav_key(key, rows, stdscr):
                break

    def _handle_filter_key(self, key: Any) -> bool:
        """处理过滤输入态按键；返回 True 表示已消费该按键。"""
        if key == "\x1b":
            self.filter_query = ""
            self.filter_editing = False
            self.cursor = 0
            self.tree_scroll = 0
            self.detail_scroll = 0
            return True
        if key in ("\r", "\n") or key == curses.KEY_ENTER:
            self.filter_editing = False
            return True
        if key in (curses.KEY_BACKSPACE, "\b", "\x7f"):
            self.filter_query = self.filter_query[:-1]
            self.cursor = 0
            self.tree_scroll = 0
            self.detail_scroll = 0
            return True
        if isinstance(key, str) and key.isprintable():
            self.filter_query += key
            self.cursor = 0
            self.tree_scroll = 0
            self.detail_scroll = 0
            return True
        return False

    def _handle_nav_key(self, key: Any, rows: list[_FlatRow], stdscr: Any) -> bool:
        """处理导航态按键；返回 False 表示退出 TUI。"""
        h, _ = stdscr.getmaxyx()
        page_step = max(3, (h - 4) // 2)

        if key in ("q", "Q"):
            return False
        if key == "\x1b":
            if self.filter_query:
                self.filter_query = ""
                self.cursor = 0
                self.tree_scroll = 0
                self.detail_scroll = 0
                return True
            return False

        if key == "/":
            self.filter_editing = True
            return True

        if key in (curses.KEY_UP, "k"):
            if rows and self.cursor > 0:
                self.cursor -= 1
                self.detail_scroll = 0
            return True

        if key in (curses.KEY_DOWN, "j"):
            if rows and self.cursor < len(rows) - 1:
                self.cursor += 1
                self.detail_scroll = 0
            return True

        if key in ("\r", "\n", " ", curses.KEY_ENTER):
            if rows:
                cur = rows[self.cursor]
                if cur.expandable and not self.filter_query:
                    if cur.node_id in self.expanded_ids:
                        self.expanded_ids.remove(cur.node_id)
                    else:
                        self.expanded_ids.add(cur.node_id)
                    self.detail_scroll = 0
            return True

        if key in (curses.KEY_RIGHT, "l"):
            if rows:
                cur = rows[self.cursor]
                if cur.expandable:
                    if not cur.expanded and not self.filter_query:
                        self.expanded_ids.add(cur.node_id)
                        self.detail_scroll = 0
                    elif self.cursor + 1 < len(rows):
                        self.cursor += 1
                        self.detail_scroll = 0
            return True

        if key in (curses.KEY_LEFT, "h"):
            if rows:
                cur = rows[self.cursor]
                if cur.expandable and cur.expanded and not self.filter_query:
                    self.expanded_ids.discard(cur.node_id)
                    self.detail_scroll = 0
                elif cur.parent_id:
                    for idx, r in enumerate(rows):
                        if r.node_id == cur.parent_id:
                            self.cursor = idx
                            self.detail_scroll = 0
                            break
            return True

        if key == "a":
            if not self.filter_query:
                all_ids = self._collect_all_expandable_ids()
                if all_ids and not all_ids.issubset(self.expanded_ids):
                    self.expanded_ids |= all_ids
                else:
                    self.expanded_ids.clear()
                self.detail_scroll = 0
            return True

        if key in (curses.KEY_PPAGE, "u"):
            if self.detail_scroll > 0:
                self.detail_scroll = max(0, self.detail_scroll - page_step)
            elif rows:
                self.cursor = max(0, self.cursor - page_step)
                self.detail_scroll = 0
            return True

        if key in (curses.KEY_NPAGE, "d"):
            self.detail_scroll += page_step
            return True

        return True

    def _render(
        self,
        stdscr: Any,
        rows: list[_FlatRow],
        selected_row: _FlatRow | None,
        *,
        attr_header: int,
        attr_selected: int,
        attr_bold: int,
        attr_dim: int,
    ) -> None:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        s = self.report.summary

        # 极小窗口保护（不抛 curses.error，清晰提示并仍支持按键退出）
        if h < 10 or w < 36:
            lines = [
                "Boss 纵览 (Overview) [只读]",
                f"Profile: {s.active_profiles}/{s.total_profiles} | 技能: {s.active_skills}",
                f"窗口较小 ({w}x{h})，建议调整至 >=60x12",
                "按 q 或 Esc 退出",
            ]
            for idx, line in enumerate(lines[:h]):
                attr = attr_header if idx == 0 else 0
                self._safe_addstr(stdscr, idx, 0, line, w, attr)
            stdscr.refresh()
            return

        # 顶部标题栏
        header = (
            f" Boss 纵览 (Overview)  |  Profile: {s.active_profiles}/{s.total_profiles} 已激活"
            f"  |  当前激活技能: {s.active_skills}  |  [只读模式]"
        )
        self._safe_addstr(stdscr, 0, 0, header, w, attr_header)

        # 第二行：快捷键提示 或 实时过滤栏
        if self.filter_editing:
            sub = f" 过滤关键词: {self.filter_query}▌   (Enter:完成输入  Esc:清空过滤)"
            self._safe_addstr(stdscr, 1, 0, sub, w, attr_bold)
        elif self.filter_query:
            sub = f" [过滤中: {self.filter_query}]  (/:修改过滤  Esc:清空过滤  ↑↓/jk:移动  q:退出)"
            self._safe_addstr(stdscr, 1, 0, sub, w, attr_bold)
        else:
            sub = " ↑↓/jk:移动  Enter/Space/→l:展开  ←h:折叠  a:全展/折  /:过滤  PgUp/Dn(u/d):滚动  q:退出"
            self._safe_addstr(stdscr, 1, 0, sub, w, attr_dim)

        body_top = 2
        body_bottom = h - 2  # 留最后一行给状态栏
        body_h = max(1, body_bottom - body_top + 1)

        if w >= 90:
            # 宽终端：左右分栏
            left_w = max(34, min(w * 44 // 100, 58))
            right_x = left_w + 1
            right_w = max(10, w - right_x)

            self._draw_tree_pane(
                stdscr,
                rows,
                top=body_top,
                left=0,
                height=body_h,
                width=left_w,
                attr_selected=attr_selected,
                attr_bold=attr_bold,
            )
            for y in range(body_top, body_top + body_h):
                self._safe_addstr(stdscr, y, left_w, "│", 1, attr_dim)
            self._draw_detail_pane(
                stdscr,
                selected_row,
                top=body_top,
                left=right_x,
                height=body_h,
                width=right_w,
                attr_bold=attr_bold,
            )
        else:
            # 窄终端：上下分栏
            tree_h = max(3, body_h // 2)
            div_y = body_top + tree_h
            detail_top = div_y + 1
            detail_h = max(2, body_top + body_h - detail_top)

            self._draw_tree_pane(
                stdscr,
                rows,
                top=body_top,
                left=0,
                height=tree_h,
                width=w,
                attr_selected=attr_selected,
                attr_bold=attr_bold,
            )
            self._safe_addstr(stdscr, div_y, 0, "─" * w, w, attr_dim)
            self._draw_detail_pane(
                stdscr,
                selected_row,
                top=detail_top,
                left=0,
                height=detail_h,
                width=w,
                attr_bold=attr_bold,
            )

        # 底部状态栏
        if selected_row is None:
            pos_info = " 0/0"
        elif selected_row.kind == "profile":
            pos_info = f" [{self.cursor + 1}/{len(rows)}] Profile: {selected_row.profile.name}"
        else:
            assert selected_row.node is not None
            pos_info = (
                f" [{self.cursor + 1}/{len(rows)}] "
                f"{selected_row.profile.name} > {selected_row.node.logical_path}"
            )
        footer = f"{pos_info}  |  只读浏览（启停 Profile 请编辑 config.json）"
        self._safe_addstr(stdscr, h - 1, 0, footer, w, attr_header)
        stdscr.refresh()

    def _draw_tree_pane(
        self,
        stdscr: Any,
        rows: list[_FlatRow],
        *,
        top: int,
        left: int,
        height: int,
        width: int,
        attr_selected: int,
        attr_bold: int,
    ) -> None:
        if not rows:
            self._safe_addstr(stdscr, top, left, " （无匹配项）", width, 0)
            return

        if self.cursor < self.tree_scroll:
            self.tree_scroll = self.cursor
        elif self.cursor >= self.tree_scroll + height:
            self.tree_scroll = self.cursor - height + 1
        max_scroll = max(0, len(rows) - height)
        self.tree_scroll = max(0, min(self.tree_scroll, max_scroll))

        visible = rows[self.tree_scroll : self.tree_scroll + height]
        for offset, row in enumerate(visible):
            idx = self.tree_scroll + offset
            label = " " + self._format_row_label(row)
            if idx == self.cursor:
                attr = attr_selected
            elif row.kind == "profile":
                attr = attr_bold
            else:
                attr = 0
            self._safe_addstr(stdscr, top + offset, left, label, width, attr)

    def _draw_detail_pane(
        self,
        stdscr: Any,
        selected_row: _FlatRow | None,
        *,
        top: int,
        left: int,
        height: int,
        width: int,
        attr_bold: int,
    ) -> None:
        detail_lines = self._build_detail_lines(selected_row, width)
        max_scroll = max(0, len(detail_lines) - height)
        self.detail_scroll = max(0, min(self.detail_scroll, max_scroll))

        visible = detail_lines[self.detail_scroll : self.detail_scroll + height]
        for offset, (line, is_heading) in enumerate(visible):
            attr = attr_bold if is_heading else 0
            self._safe_addstr(stdscr, top + offset, left + 1, line, max(0, width - 1), attr)


def run_tui(report: OverviewReport, *, profile_name: str | None = None) -> bool:
    """启动只读交互式 TUI；若终端/curses 初始化失败返回 False 以便平滑回退。"""
    os.environ.setdefault("ESCDELAY", "25")
    if hasattr(curses, "set_escdelay"):
        try:
            curses.set_escdelay(25)
        except curses.error:
            pass
    app = _OverviewTui(report, initial_profile=profile_name)
    try:
        curses.wrapper(app.run)
        return True
    except (curses.error, OSError):
        return False


# ----------------------------------------------------------------------
# CLI 入口
# ----------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boss overview",
        description="查看全部 Profile、激活状态及下属技能树、描述与来源（默认简略输出，严格只读）。",
    )
    parser.add_argument(
        "profile",
        nargs="?",
        default=None,
        help="可选：仅查看指定 Profile 并展开其技能树（即使未激活也可查看）",
    )
    parser.add_argument(
        "--tree",
        action="store_true",
        help="静态输出并完整展开所展示 Profile 的分类与技能树",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 UTF-8 JSON 格式输出完整纵览结构",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        dest="interactive",
        action="store_true",
        help="启动只读交互式纵览界面",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        report = collect_overview(ROOT_DIR)
        if args.profile:
            _select_profiles(report, args.profile)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(render_json(report, profile_name=args.profile))
        return 0

    if should_use_tui(args):
        if run_tui(report, profile_name=args.profile):
            return 0

    expand_tree = bool(args.tree or args.profile)
    print("\n".join(render_plain(report, expand_tree=expand_tree, profile_name=args.profile)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
