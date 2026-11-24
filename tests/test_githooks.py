#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 .githooks 会先调用原有钩子目录，再执行 boss 自己的逻辑。"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def git(cwd: Path, *args: str, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=check, capture_output=True, text=True, env=env
    )


def write_hook(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)


@unittest.skipIf(os.name == "nt", "钩子脚本测试依赖 POSIX sh")
class ChainedHooksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "BOSS_HOOK_DRY_RUN": "1",
        }
        shutil.copytree(REPO_ROOT / ".githooks", self.repo / ".githooks")
        self.chained = self.tmp / "global-hooks"
        self.log = self.tmp / "calls.log"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "core.hooksPath", ".githooks")
        self.git("config", "boss.chainedHooksPath", str(self.chained))

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return git(self.repo, *args, check=check, env=self.env)

    def test_failing_chained_pre_commit_blocks_commit(self) -> None:
        write_hook(self.chained / "pre-commit", 'echo blocked >&2\nexit 3\n')
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", "a.txt")

        result = self.git("commit", "-q", "-m", "a", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("blocked", result.stderr)

    def test_chained_hook_receives_args_and_stdin(self) -> None:
        write_hook(self.chained / "commit-msg", f'echo "commit-msg $(cat "$1")" >> "{self.log}"\n')
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "hello")

        self.assertEqual(self.log.read_text(encoding="utf-8").strip(), "commit-msg hello")

    def test_post_merge_runs_chained_then_boss_refresh(self) -> None:
        write_hook(self.chained / "post-merge", f'echo chained >> "{self.log}"\n')
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("checkout", "-q", "-b", "feature")
        (self.repo / "sources.json").write_text("{}", encoding="utf-8")
        self.git("add", "sources.json")
        self.git("commit", "-q", "-m", "manifest")
        self.git("checkout", "-q", "main")

        result = self.git("merge", "-q", "--ff-only", "feature")

        self.assertEqual(self.log.read_text(encoding="utf-8").strip(), "chained")
        self.assertIn("boss-refresh: sync", result.stdout + result.stderr)

    def test_missing_chained_dir_is_harmless(self) -> None:
        self.git("config", "boss.chainedHooksPath", str(self.tmp / "nope"))
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", "a.txt")
        self.assertEqual(self.git("commit", "-q", "-m", "a").returncode, 0)

    def test_chained_pointing_to_itself_does_not_recurse(self) -> None:
        self.git("config", "boss.chainedHooksPath", str(self.repo / ".githooks"))
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", "a.txt")
        self.assertEqual(self.git("commit", "-q", "-m", "a").returncode, 0)


if __name__ == "__main__":
    unittest.main()
