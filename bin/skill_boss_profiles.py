#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Profile 路径与本机启用配置的统一定义。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Profile:
    """一个同构技能空间：清单、锁文件和 registry 都位于同一目录。"""

    name: str
    root_dir: Path

    @property
    def manifest_file(self) -> Path:
        return self.root_dir / "sources.json"

    @property
    def lock_file(self) -> Path:
        return self.root_dir / "sources.lock.json"

    @property
    def registry_dir(self) -> Path:
        return self.root_dir / "registry"

    @property
    def synced_dir(self) -> Path:
        return self.registry_dir / ".synced"

    @property
    def system_file(self) -> Path:
        """该 Profile 贡献给全局系统上下文的片段，可以不存在。"""
        return self.root_dir / "SYSTEM.md"


def validate_profile_name(name: str) -> None:
    """Profile 名必须是单层、非隐藏的目录名，避免路径穿越。"""
    if (
        not name
        or name.strip() != name
        or name.startswith(".")
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
    ):
        raise ValueError(f"无效的 Profile 名称：{name!r}")


def load_config(config_file: Path) -> dict:
    """读取本机 config.json；文件不存在时视为空配置。"""
    if not config_file.is_file():
        return {}
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"本机配置不是有效 JSON：{config_file}\n{exc}") from exc
    if not isinstance(config, dict):
        raise ValueError(f"本机配置必须是对象：{config_file}")
    return config


def load_system_targets(config_file: Path) -> list[Path]:
    """读取需要链接到合成系统上下文的位置，支持 ~ 开头的路径。"""
    targets = load_config(config_file).get("systemTargets", [])
    if not isinstance(targets, list) or not all(isinstance(t, str) and t for t in targets):
        raise ValueError(f"本机配置的 systemTargets 必须是路径字符串数组：{config_file}")
    paths: list[Path] = []
    for target in targets:
        path = Path(target).expanduser()
        if not path.is_absolute():
            raise ValueError(f"systemTargets 只接受绝对路径或 ~ 开头的路径：{target}")
        if path not in paths:
            paths.append(path)
    return paths


def load_active_profile_names(config_file: Path) -> list[str]:
    """读取本机启用的 Profile；没有 config.json 时只使用默认 Profile。"""
    config = load_config(config_file)
    if not isinstance(config.get("activeProfiles", []), list):
        raise ValueError(f"本机配置的 activeProfiles 必须是字符串数组：{config_file}")

    names: list[str] = []
    for name in config.get("activeProfiles", []):
        if not isinstance(name, str):
            raise ValueError(f"本机配置的 activeProfiles 必须是字符串数组：{config_file}")
        validate_profile_name(name)
        if name == "default":
            raise ValueError("default 是内置 Profile，不需要写入 activeProfiles")
        if name not in names:
            names.append(name)
    return names


def discover_profile_names(repo_root: Path) -> list[str]:
    """列出 profiles/ 下所有本机 Profile 目录（不论是否启用），按名称排序。"""
    profiles_dir = repo_root / "profiles"
    if not profiles_dir.is_dir():
        return []
    names: list[str] = []
    for entry in sorted(profiles_dir.iterdir()):
        if not entry.is_dir():
            continue
        try:
            validate_profile_name(entry.name)
        except ValueError:
            continue
        names.append(entry.name)
    return names


def load_profiles(repo_root: Path) -> list[Profile]:
    """默认 Profile 始终加载，其后按 config.json 中的顺序叠加私有 Profile。"""
    repo_root = repo_root.resolve()
    profiles = [Profile(name="default", root_dir=repo_root)]
    config_file = repo_root / "config.json"
    profiles_dir = repo_root / "profiles"
    for name in load_active_profile_names(config_file):
        profiles.append(Profile(name=name, root_dir=profiles_dir / name))
    return profiles
