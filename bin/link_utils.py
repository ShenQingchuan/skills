#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把用户目录下的文件或目录换成指向本仓库的链接时共用的小工具。"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable, Optional

Confirm = Callable[[str], Optional[bool]]


def is_link(path: Path) -> bool:
    """软链接与 Windows 目录联接都视为链接，替换时只删链接本身。"""
    isjunction = getattr(os.path, "isjunction", None)
    return path.is_symlink() or bool(isjunction and isjunction(path))


def points_to(path: Path, target: Path) -> bool:
    try:
        return os.path.realpath(path) == os.path.realpath(target)
    except OSError:
        return False


def backup_path(dest: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = dest.with_name(f"{dest.name}.backup-{stamp}")
    index = 1
    while candidate.exists() or is_link(candidate):
        candidate = dest.with_name(f"{dest.name}.backup-{stamp}-{index}")
        index += 1
    return candidate


def tty_confirm(question: str) -> Optional[bool]:
    """有交互终端时询问；没有终端时返回 None，由调用方跳过。"""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    try:
        answer = input(f"{question} [y/N] ")
    except EOFError:
        return None
    return answer.strip().lower() in {"y", "yes"}
