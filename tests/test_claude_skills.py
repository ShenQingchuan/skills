#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import claude_skills


def never_asked(question: str):
    raise AssertionError(f"不应询问: {question}")


class ClaudeSkillsLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.dest = root / "home" / ".claude" / "skills"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def link(self, **kwargs):
        return claude_skills.link_claude_skills(self.dest, repo=self.repo, **kwargs)

    def assert_linked(self) -> None:
        self.assertEqual(claude_skills.inspect(self.dest, self.repo), "linked")

    def test_missing_directory_is_linked_without_asking(self) -> None:
        code, _ = self.link(confirm=never_asked)
        self.assertEqual(code, 0)
        self.assert_linked()

    def test_existing_link_is_left_alone(self) -> None:
        self.link(confirm=never_asked)
        code, message = self.link(confirm=never_asked)
        self.assertEqual(code, 0)
        self.assertIn("已指向本仓库", message)

    def test_empty_directory_is_replaced_without_asking(self) -> None:
        self.dest.mkdir(parents=True)
        self.link(confirm=never_asked)
        self.assert_linked()

    def test_occupied_directory_is_backed_up_after_confirmation(self) -> None:
        self.dest.mkdir(parents=True)
        (self.dest / "old-skill").mkdir()
        questions = []

        code, _ = self.link(confirm=lambda q: questions.append(q) or True)

        self.assertEqual(code, 0)
        self.assertEqual(len(questions), 1)
        self.assert_linked()
        backups = [p for p in self.dest.parent.iterdir() if p.name.startswith("skills.backup-")]
        self.assertEqual(len(backups), 1)
        self.assertTrue((backups[0] / "old-skill").is_dir())

    def test_declined_or_non_interactive_keeps_directory(self) -> None:
        self.dest.mkdir(parents=True)
        (self.dest / "keep.txt").write_text("x", encoding="utf-8")

        for answer, hint in ((False, "已保留"), (None, claude_skills.REPLACE_FLAG)):
            code, message = self.link(confirm=lambda q, a=answer: a)
            self.assertEqual(code, 0)
            self.assertIn(hint, message)
            self.assertTrue((self.dest / "keep.txt").is_file())
            self.assertFalse(self.dest.is_symlink())

    def test_replace_flag_skips_question(self) -> None:
        self.dest.mkdir(parents=True)
        (self.dest / "keep.txt").write_text("x", encoding="utf-8")
        self.link(replace=True, confirm=never_asked)
        self.assert_linked()

    def test_foreign_link_is_replaced_without_touching_its_target(self) -> None:
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        (other / "data.txt").write_text("x", encoding="utf-8")
        self.dest.parent.mkdir(parents=True)
        os.symlink(other, self.dest, target_is_directory=True)

        self.link(confirm=lambda q: True)

        self.assert_linked()
        self.assertTrue((other / "data.txt").is_file())


if __name__ == "__main__":
    unittest.main()
