#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import client_hooks
import doctor
import session_start_hook


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def create_skill(directory: Path, name: str) -> None:
    write(directory / "SKILL.md", f"---\nname: {name}\ndescription: 测试技能\n---\n\n# {name}\n")


class DoctorEnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.repo = self.home / ".agents" / "skills"
        create_skill(self.repo / "boss", "boss")
        self.hook_script = self.repo / "bin" / "session_start_hook.py"
        write(self.hook_script, "#!/usr/bin/env python3\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_clean_environment_has_no_issues(self) -> None:
        (self.home / ".claude").mkdir(parents=True)
        os.symlink(self.repo, self.home / ".claude" / "skills")
        (self.home / ".gemini" / "config").mkdir(parents=True)

        ok_claude, _ = client_hooks.install_client_hook("claude", home=self.home, hook_script=self.hook_script)
        ok_agy, _ = client_hooks.install_client_hook("antigravity", home=self.home, hook_script=self.hook_script)
        self.assertTrue(ok_claude)
        self.assertTrue(ok_agy)

        _, issues = doctor.diagnose_environment(home=self.home, repo_root=self.repo, hook_script=self.hook_script)
        self.assertEqual(issues, [])

    def test_detects_flat_skill_leaks_including_symlinks(self) -> None:
        # 在仓库根目录通过软链接泄露一个平铺技能
        external_skill = self.home / "external" / "ego-browser"
        create_skill(external_skill, "ego-browser")
        os.symlink(external_skill, self.repo / "ego-browser")

        # ~/.claude/skills 为独立目录且含平铺技能
        claude_skills_dir = self.home / ".claude" / "skills"
        claude_skills_dir.mkdir(parents=True)
        os.symlink(external_skill, claude_skills_dir / "ego-browser")

        # 其他客户端目录存在平铺技能
        create_skill(self.home / ".gemini" / "config" / "skills" / "ego-browser", "ego-browser")
        create_skill(self.home / ".pi" / "agent" / "skills" / "lark-doc", "lark-doc")
        create_skill(self.home / ".codex" / "skills" / "legacy", "legacy")
        create_skill(self.home / ".cursor" / "skills" / "old-skill", "old-skill")

        _, issues = doctor.check_skill_directories(home=self.home, repo_root=self.repo)
        targets = {issue.target for issue in issues}

        self.assertEqual(len(issues), 6)
        self.assertTrue(any("~/.agents/skills" in t for t in targets))
        self.assertTrue(any("~/.claude/skills" in t for t in targets))
        self.assertTrue(any("~/.gemini/config/skills" in t for t in targets))
        self.assertTrue(any("~/.pi/agent/skills" in t for t in targets))
        self.assertTrue(any("~/.codex/skills" in t for t in targets))
        self.assertTrue(any("~/.cursor/skills" in t for t in targets))

    def test_client_hooks_install_is_idempotent_and_preserves_existing_config(self) -> None:
        claude_cfg = self.home / ".claude" / "settings.json"
        write(
            claude_cfg,
            json.dumps(
                {
                    "model": "opus",
                    "hooks": {
                        "SessionStart": [
                            {"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}
                        ],
                        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo guard"}]}],
                    },
                }
            ),
        )
        agy_cfg = self.home / ".gemini" / "config" / "hooks.json"
        write(agy_cfg, json.dumps({"custom-lint": {"PostToolUse": []}}))

        for _ in range(2):
            ok_c, _ = client_hooks.install_client_hook("claude", home=self.home, hook_script=self.hook_script)
            ok_a, _ = client_hooks.install_client_hook("antigravity", home=self.home, hook_script=self.hook_script)
            self.assertTrue(ok_c)
            self.assertTrue(ok_a)

        claude_data = json.loads(claude_cfg.read_text(encoding="utf-8"))
        self.assertEqual(claude_data["model"], "opus")
        self.assertEqual(len(claude_data["hooks"]["PreToolUse"]), 1)
        # 原有 1 条 + boss 1 条，重复安装不会变成 3 条
        self.assertEqual(len(claude_data["hooks"]["SessionStart"]), 2)

        agy_data = json.loads(agy_cfg.read_text(encoding="utf-8"))
        self.assertIn("custom-lint", agy_data)
        self.assertIn(client_hooks.ANTIGRAVITY_HOOK_NAME, agy_data)
        self.assertEqual(len(agy_data[client_hooks.ANTIGRAVITY_HOOK_NAME]["SessionStart"]), 1)

    def test_hook_inspection_detects_missing_disabled_and_broken(self) -> None:
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".gemini" / "config").mkdir(parents=True)

        # 未注入
        self.assertEqual(client_hooks.inspect_client_hook("claude", home=self.home).state, "missing")
        self.assertEqual(client_hooks.inspect_client_hook("antigravity", home=self.home).state, "missing")

        # 注入后改为禁用 / 脚本缺失
        client_hooks.install_client_hook("antigravity", home=self.home, hook_script=self.hook_script)
        agy_cfg = self.home / ".gemini" / "config" / "hooks.json"
        data = json.loads(agy_cfg.read_text(encoding="utf-8"))
        data[client_hooks.ANTIGRAVITY_HOOK_NAME]["enabled"] = False
        write(agy_cfg, json.dumps(data))
        self.assertEqual(client_hooks.inspect_client_hook("antigravity", home=self.home).state, "disabled")

        # Claude 指向不存在的脚本
        client_hooks.install_client_hook("claude", home=self.home, hook_script=self.home / "gone" / "session_start_hook.py")
        self.assertEqual(client_hooks.inspect_client_hook("claude", home=self.home).state, "broken")

    def test_session_start_hook_payload_and_leak_warning(self) -> None:
        # 干净环境不含告警
        clean_msg = session_start_hook.build_startup_message(home=self.home, repo_root=self.repo)
        self.assertIn("boss 技能框架已就绪", clean_msg)
        self.assertNotIn("自检告警", clean_msg)

        # 制造泄露后应包含告警
        create_skill(self.repo / "leaked-skill", "leaked-skill")
        warn_msg = session_start_hook.build_startup_message(home=self.home, repo_root=self.repo)
        self.assertIn("自检告警", warn_msg)
        self.assertIn("leaked-skill", warn_msg)

        claude_payload = session_start_hook.format_hook_payload("claude", warn_msg)
        self.assertEqual(claude_payload["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertEqual(claude_payload["hookSpecificOutput"]["additionalContext"], warn_msg)

        agy_payload = session_start_hook.format_hook_payload("antigravity", warn_msg)
        self.assertEqual(agy_payload["injectSteps"][0]["systemMessage"]["systemMessage"], warn_msg)

    def test_cli_replaces_skill_doctor_with_doctor(self) -> None:
        removed = subprocess.run(
            [sys.executable, str(BIN_DIR / "boss"), "skill-doctor"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(removed.returncode, 0)
        self.assertIn("未知命令", removed.stderr)

        skill_check = subprocess.run(
            [sys.executable, str(BIN_DIR / "boss"), "doctor", "-s"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(skill_check.returncode, 0, skill_check.stderr)
        self.assertIn("检查", skill_check.stdout)


if __name__ == "__main__":
    unittest.main()
