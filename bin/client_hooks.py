#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为 Claude Code / Antigravity 注入与检查 SessionStart 生命周期钩子。

- Claude Code: ~/.claude/settings.json -> hooks.SessionStart
- Antigravity: ~/.gemini/config/hooks.json -> boss-session-start.SessionStart

写入时完整保留用户原有配置与其他钩子，重复执行幂等。
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = BIN_DIR.parent
HOOK_SCRIPT = BIN_DIR / "session_start_hook.py"
ANTIGRAVITY_HOOK_NAME = "boss-session-start"
HOOK_MARKER = "session_start_hook.py"
SUPPORTED_CLIENTS = ("claude", "antigravity")


@dataclass(frozen=True)
class HookStatus:
    client: str
    label: str
    config_path: Path
    state: str  # "not-installed" | "installed" | "missing" | "disabled" | "broken" | "invalid"
    detail: str


def client_config_path(client: str, home: Path | None = None) -> Path:
    base = home or Path.home()
    if client == "claude":
        return base / ".claude" / "settings.json"
    if client == "antigravity":
        return base / ".gemini" / "config" / "hooks.json"
    raise ValueError(f"不支持的客户端: {client}")


def client_label(client: str) -> str:
    return {"claude": "Claude Code", "antigravity": "Antigravity"}[client]


def build_hook_command(client: str, hook_script: Path = HOOK_SCRIPT, python_exe: str | None = None) -> str:
    if sys.platform.startswith("win"):
        exe = python_exe or sys.executable
        return f'"{exe}" "{hook_script}" --client {client}'
    exe = python_exe or "python3"
    return f"{shlex.quote(exe)} {shlex.quote(str(hook_script))} --client {client}"


def _command_matches_boss(command: Any) -> bool:
    return isinstance(command, str) and HOOK_MARKER in command


def _load_json_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.exists():
        return {}, None
    try:
        raw = path.read_text(encoding="utf-8")
        if not raw.strip():
            return {}, None
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"无法解析 JSON（{exc}）"
    if not isinstance(data, dict):
        return None, "顶层结构不是 JSON 对象"
    return data, None


def _save_json_object(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _extract_script_from_command(command: str) -> Path | None:
    try:
        tokens = shlex.split(command, posix=not sys.platform.startswith("win"))
    except ValueError:
        return None
    for token in tokens:
        if HOOK_MARKER in token:
            return Path(token).expanduser()
    return None


def inspect_client_hook(
    client: str,
    home: Path | None = None,
    hook_script: Path = HOOK_SCRIPT,
) -> HookStatus:
    config_path = client_config_path(client, home)
    label = client_label(client)
    if not config_path.parent.exists():
        return HookStatus(client, label, config_path, "not-installed", "未检测到该客户端配置目录")

    if not config_path.exists():
        return HookStatus(client, label, config_path, "missing", "配置文件不存在，尚未注入 SessionStart 钩子")

    data, error = _load_json_object(config_path)
    if error or data is None:
        return HookStatus(client, label, config_path, "invalid", error or "配置文件无效")

    if client == "claude":
        hooks_obj = data.get("hooks")
        session_start = hooks_obj.get("SessionStart") if isinstance(hooks_obj, dict) else None
        if not isinstance(session_start, list):
            return HookStatus(client, label, config_path, "missing", "未配置 hooks.SessionStart")

        matched_commands: list[str] = []
        for group in session_start:
            if not isinstance(group, dict):
                continue
            handlers = group.get("hooks")
            if not isinstance(handlers, list):
                continue
            for handler in handlers:
                if isinstance(handler, dict) and _command_matches_boss(handler.get("command")):
                    matched_commands.append(str(handler["command"]))

        if not matched_commands:
            return HookStatus(client, label, config_path, "missing", "SessionStart 中未找到 boss 钩子")

        script_path = _extract_script_from_command(matched_commands[0])
        if script_path is None or not script_path.is_file():
            return HookStatus(
                client,
                label,
                config_path,
                "broken",
                f"钩子指向的脚本不存在: {script_path or matched_commands[0]}",
            )
        return HookStatus(client, label, config_path, "installed", "已注入 SessionStart 钩子")

    # Antigravity
    entry = data.get(ANTIGRAVITY_HOOK_NAME)
    if not isinstance(entry, dict):
        return HookStatus(client, label, config_path, "missing", f"未找到 {ANTIGRAVITY_HOOK_NAME} 钩子")
    if entry.get("enabled") is False:
        return HookStatus(client, label, config_path, "disabled", f"{ANTIGRAVITY_HOOK_NAME} 已被禁用 (enabled: false)")

    handlers = entry.get("SessionStart")
    if not isinstance(handlers, list):
        return HookStatus(client, label, config_path, "missing", f"{ANTIGRAVITY_HOOK_NAME} 缺少 SessionStart 配置")

    matched = [h for h in handlers if isinstance(h, dict) and _command_matches_boss(h.get("command"))]
    if not matched:
        return HookStatus(client, label, config_path, "missing", f"{ANTIGRAVITY_HOOK_NAME}.SessionStart 未指向 boss 钩子")

    script_path = _extract_script_from_command(str(matched[0]["command"]))
    if script_path is None or not script_path.is_file():
        return HookStatus(
            client,
            label,
            config_path,
            "broken",
            f"钩子指向的脚本不存在: {script_path or matched[0]['command']}",
        )
    return HookStatus(client, label, config_path, "installed", "已注入 SessionStart 钩子")


def inspect_all_hooks(home: Path | None = None, hook_script: Path = HOOK_SCRIPT) -> list[HookStatus]:
    return [inspect_client_hook(client, home=home, hook_script=hook_script) for client in SUPPORTED_CLIENTS]


def install_client_hook(
    client: str,
    home: Path | None = None,
    hook_script: Path = HOOK_SCRIPT,
    python_exe: str | None = None,
    force_create: bool = False,
) -> tuple[bool, str]:
    """为单个客户端注入 SessionStart 钩子。返回 (是否成功, 说明)。"""
    config_path = client_config_path(client, home)
    label = client_label(client)
    if not config_path.parent.exists() and not force_create:
        return True, f"⏭  跳过 {label}：未检测到配置目录 {config_path.parent}"

    data, error = _load_json_object(config_path)
    if error or data is None:
        return False, f"❌ 无法更新 {label} 配置 {config_path}：{error}"

    command = build_hook_command(client, hook_script=hook_script, python_exe=python_exe)

    if client == "claude":
        hooks_obj = data.setdefault("hooks", {})
        if not isinstance(hooks_obj, dict):
            return False, f"❌ {config_path} 中的 hooks 字段不是对象"
        session_start = hooks_obj.setdefault("SessionStart", [])
        if not isinstance(session_start, list):
            return False, f"❌ {config_path} 中的 hooks.SessionStart 不是数组"

        new_handler = {"type": "command", "command": command}
        updated = False
        for group in session_start:
            if not isinstance(group, dict):
                continue
            handlers = group.get("hooks")
            if not isinstance(handlers, list):
                continue
            for idx, handler in enumerate(handlers):
                if isinstance(handler, dict) and _command_matches_boss(handler.get("command")):
                    handlers[idx] = new_handler
                    updated = True
                    break
            if updated:
                break

        if not updated:
            session_start.append({"matcher": "startup", "hooks": [new_handler]})

        _save_json_object(config_path, data)
        action = "已更新" if updated else "已注入"
        return True, f"✓ {action} {label} SessionStart 钩子: {config_path}"

    # Antigravity
    existed = ANTIGRAVITY_HOOK_NAME in data
    data[ANTIGRAVITY_HOOK_NAME] = {
        "SessionStart": [
            {
                "type": "command",
                "command": command,
                "timeout": 10,
            }
        ]
    }
    _save_json_object(config_path, data)
    action = "已更新" if existed else "已注入"
    return True, f"✓ {action} {label} SessionStart 钩子: {config_path}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="boss install-hooks",
        description="为本机已安装的 AI 客户端（Claude Code / Antigravity）注入 SessionStart 钩子。",
    )
    parser.add_argument(
        "--client",
        choices=("all", *SUPPORTED_CLIENTS),
        default="all",
        help="指定目标客户端（默认 all，自动检测本机已安装的客户端）",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="只检查钩子注入状态，不修改任何文件",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    targets = SUPPORTED_CLIENTS if args.client == "all" else (args.client,)

    if args.check:
        has_problem = False
        for client in targets:
            status = inspect_client_hook(client)
            if status.state == "installed":
                print(f"✓ {status.label}: {status.detail} ({status.config_path})")
            elif status.state == "not-installed":
                print(f"⏭  {status.label}: {status.detail}")
            else:
                has_problem = True
                print(f"❌ {status.label}: {status.detail} ({status.config_path})")
        return 1 if has_problem else 0

    all_ok = True
    explicit_single = args.client != "all"
    for client in targets:
        ok, message = install_client_hook(client, force_create=explicit_single)
        print(message, file=sys.stdout if ok else sys.stderr)
        if not ok:
            all_ok = False
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
