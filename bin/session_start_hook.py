#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 客户端 SessionStart 钩子执行入口。

在会话最开始时注入：
1. 简短的 boss 技能路由引导（提醒按需查用技能、不要预加载）；
2. 快速本地自检：若检测到平铺技能泄露或目录链接异常，追加告警提示。

严格按目标客户端协议输出 JSON，且永不因异常阻断会话启动。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = BIN_DIR.parent
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

from doctor import detect_skill_leaks  # noqa: E402


def build_startup_message(home: Path | None = None, repo_root: Path = REPO_ROOT) -> str:
    base = home or Path.home()
    lines = [
        "【boss 技能框架已就绪】",
        "- 需要技能时按需路由：`boss search-skills \"<关键词>\"` 或 `boss list-skills`，最多选 1+1 个并只读其 SKILL.md。",
    ]
    system_prompt = repo_root / ".local" / "SYSTEM.md"
    if system_prompt.is_file():
        lines.append(f"- 全局系统上下文：{system_prompt}")

    leaks = detect_skill_leaks(home=base, repo_root=repo_root)
    if leaks:
        lines.append("")
        lines.append("⚠️ boss 环境自检告警（发现违背单一入口原则的配置）：")
        for issue in leaks:
            lines.append(f"- {issue.target}: {issue.message}")
        lines.append("请运行 `boss doctor` 查看详情并按提示修复。")

    return "\n".join(lines)


def format_hook_payload(client: str, message: str) -> dict:
    if client == "claude":
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": message,
            }
        }
    if client == "antigravity":
        return {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": message,
                    }
                }
            ]
        }
    raise ValueError(f"不支持的客户端: {client}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="boss SessionStart 钩子")
    parser.add_argument("--client", choices=("claude", "antigravity"), required=True)
    args = parser.parse_args(argv)

    # 消费 stdin（部分客户端在管道未读完时会报 EPIPE），忽略内容错误
    try:
        if not sys.stdin.isatty():
            sys.stdin.read()
    except OSError:
        pass

    try:
        message = build_startup_message()
        payload = format_hook_payload(args.client, message)
        print(json.dumps(payload, ensure_ascii=False))
    except Exception:
        # SessionStart 钩子必须 fail-open，不能阻断会话
        print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
