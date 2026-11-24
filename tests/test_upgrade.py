#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""boss upgrade：变更分类与 boss-refresh 一致，拉取流程在临时仓库中可用。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import boss_upgrade

SAMPLES = [
    (["install.sh"], "install"),
    (["bin/boss"], "install"),
    (["completions/boss.zsh"], "install"),
    (["skills-router/SKILL.md"], "install"),
    (["config.example.json"], "install"),
    ([".githooks/boss-hook"], "install"),
    (["sources.json"], "sync"),
    (["sources.lock.json", "README.md"], "sync"),
    (["BOOTSTRAP.md"], "system"),
    (["SYSTEM.md", "README.md"], "system"),
    (["SYSTEM.md", "sources.json"], "sync"),
    (["profiles/x/SYSTEM.md"], None),
    (["README.md", "registry/dev/x/SKILL.md"], None),
]


class ClassifyTests(unittest.TestCase):
    def test_classify_changes(self) -> None:
        for paths, expected in SAMPLES:
            with self.subTest(paths=paths):
                self.assertEqual(boss_upgrade.classify_changes(paths), expected)

    @unittest.skipIf(os.name == "nt", "boss-refresh 依赖 POSIX sh")
    def test_matches_boss_refresh_hook(self) -> None:
        """两处规则必须一致：在临时仓库里让 boss-refresh 以 dry-run 判断同样的变更。"""
        for paths, expected in SAMPLES:
            with self.subTest(paths=paths), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
                run = lambda *a: subprocess.run(  # noqa: E731
                    ["git", *a], cwd=repo, env=env, check=True, capture_output=True, text=True
                )
                run("init", "-q")
                run("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "--allow-empty", "-m", "base")
                for path in paths:
                    target = repo / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text("x", encoding="utf-8")
                run("add", "-A")
                run("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", "change")
                result = subprocess.run(
                    ["sh", str(REPO_ROOT / ".githooks/boss-refresh"), "HEAD~1", "HEAD"],
                    cwd=repo,
                    env={**env, "BOSS_HOOK_DRY_RUN": "1"},
                    capture_output=True,
                    text=True,
                )
                hook_action = result.stdout.strip().removeprefix("boss-refresh: ") or None
                self.assertEqual(hook_action, expected)


class UpgradeFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e",
        }
        self.origin = self.tmp / "origin.git"
        self.author = self.tmp / "author"
        self.local = self.tmp / "local"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git(self.tmp, "clone", "-q", str(self.origin), str(self.author))
        (self.author / "bin").mkdir()
        shutil.copy(BIN_DIR / "boss_upgrade.py", self.author / "bin" / "boss_upgrade.py")
        (self.author / "README.md").write_text("v1", encoding="utf-8")
        self.git(self.author, "add", "-A")
        self.git(self.author, "commit", "-q", "-m", "v1")
        self.git(self.author, "push", "-q", "origin", "HEAD:main")
        self.git(self.tmp, "clone", "-q", "-b", "main", str(self.origin), str(self.local))

    def git(self, cwd: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True)

    def upgrade(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.local / "bin" / "boss_upgrade.py"), *args],
            env=self.env, capture_output=True, text=True,
        )

    def push_readme_change(self) -> None:
        (self.author / "README.md").write_text("v2", encoding="utf-8")
        self.git(self.author, "commit", "-q", "-am", "docs: v2")
        self.git(self.author, "push", "-q", "origin", "HEAD:main")

    def test_already_up_to_date(self) -> None:
        result = self.upgrade()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("已是最新", result.stdout)

    def test_check_reports_pending_without_pulling(self) -> None:
        self.push_readme_change()
        result = self.upgrade("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("docs: v2", result.stdout)
        self.assertEqual((self.local / "README.md").read_text(encoding="utf-8"), "v1")

    def test_pulls_and_skips_refresh_for_docs_only(self) -> None:
        self.push_readme_change()
        result = self.upgrade()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs: v2", result.stdout)
        self.assertIn("没有需要刷新", result.stdout)
        self.assertEqual((self.local / "README.md").read_text(encoding="utf-8"), "v2")


if __name__ == "__main__":
    unittest.main()
