#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统上下文：按 Profile 顺序合成，幂等写入，并安全链接到各工具的位置。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import system_context


def never_asked(question: str):
    raise AssertionError(f"不应询问: {question}")


class SystemContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "BOOTSTRAP.md").write_text("bootstrap\n", encoding="utf-8")
        self.output = system_context.output_file(self.repo)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_config(self, **config) -> None:
        (self.repo / "config.json").write_text(json.dumps(config), encoding="utf-8")

    def add_profile(self, name: str, text: str) -> None:
        directory = self.repo / "profiles" / name
        directory.mkdir(parents=True)
        (directory / "SYSTEM.md").write_text(text, encoding="utf-8")

    def build(self, **kwargs):
        return system_context.build_system(self.repo, **kwargs)

    def test_compose_follows_profile_order(self) -> None:
        (self.repo / "SYSTEM.md").write_text("shared\n", encoding="utf-8")
        self.add_profile("work", "work rules\n")
        self.add_profile("home", "home rules\n")
        self.add_profile("unused", "unused rules\n")
        self.write_config(activeProfiles=["home", "work"])

        text = system_context.compose(self.repo)

        body = text.split("\n\n")[1:]
        self.assertEqual(body, ["bootstrap", "shared", "home rules", "work rules\n"])
        self.assertTrue(text.startswith(system_context.HEADER))

    def test_missing_and_empty_sources_are_skipped(self) -> None:
        self.add_profile("blank", "  \n")
        self.write_config(activeProfiles=["blank"])
        self.assertEqual(system_context.compose(self.repo), f"{system_context.HEADER}\n\nbootstrap\n")

    def test_rebuild_is_idempotent(self) -> None:
        first = self.build(link=False)
        second = self.build(link=False)
        self.assertIn("已更新", first[0])
        self.assertIn("无变化", second[0])

    def test_targets_are_linked_and_follow_rebuilds(self) -> None:
        dest = self.root / "home" / ".pi" / "agent" / "SYSTEM.md"
        self.write_config(systemTargets=[str(dest)])

        self.build(confirm=never_asked)
        (self.repo / "SYSTEM.md").write_text("shared\n", encoding="utf-8")
        messages = self.build(confirm=never_asked)

        self.assertIn("已指向", messages[1])
        self.assertIn("shared", dest.read_text(encoding="utf-8"))

    def test_occupied_target_is_backed_up_after_confirmation(self) -> None:
        dest = self.root / "CLAUDE.md"
        dest.write_text("old", encoding="utf-8")
        self.write_config(systemTargets=[str(dest)])

        self.build(confirm=lambda q: True)

        self.assertEqual(system_context.inspect_target(dest, self.output), "linked")
        backups = list(self.root.glob("CLAUDE.md.backup-*"))
        self.assertEqual([b.read_text(encoding="utf-8") for b in backups], ["old"])

    def test_declined_or_non_interactive_keeps_target(self) -> None:
        dest = self.root / "CLAUDE.md"
        dest.write_text("old", encoding="utf-8")
        self.write_config(systemTargets=[str(dest)])
        for answer, hint in ((False, "已保留"), (None, system_context.REPLACE_FLAG)):
            messages = self.build(confirm=lambda q, a=answer: a)
            self.assertIn(hint, messages[1])
            self.assertEqual(dest.read_text(encoding="utf-8"), "old")

    def test_foreign_link_is_replaced_without_touching_its_target(self) -> None:
        other = self.root / "my-pi-config" / "SYSTEM.md"
        other.parent.mkdir()
        other.write_text("rules", encoding="utf-8")
        dest = self.root / "SYSTEM.md"
        os.symlink(other, dest)
        self.write_config(systemTargets=[str(dest)])

        self.build(replace=True, confirm=never_asked)

        self.assertEqual(system_context.inspect_target(dest, self.output), "linked")
        self.assertEqual(other.read_text(encoding="utf-8"), "rules")

    def test_relative_target_is_rejected(self) -> None:
        self.write_config(systemTargets=["relative/SYSTEM.md"])
        with self.assertRaises(ValueError):
            self.build()


if __name__ == "__main__":
    unittest.main()
