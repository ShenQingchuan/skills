#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for directory in (REPO_ROOT / "bin", REPO_ROOT / "skills-router" / "scripts"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import list_skills
import show_skill
import skill_doctor
from skill_boss_profiles import Profile


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def skill_md(name: str, body: str = "", description: str = "测试技能") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}"


class SkillDoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.profile = Profile("default", Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def messages(self, include_synced: bool = False) -> list[tuple[str, str, str]]:
        _, issues = skill_doctor.diagnose([self.profile], include_synced=include_synced)
        return [(issue.level, issue.path.name, issue.message) for issue in issues]

    def test_clean_skill_has_no_issues(self) -> None:
        skill = self.profile.registry_dir / "dev/good"
        write(
            skill / "SKILL.md",
            skill_md(
                "good",
                "# 指南\n\n## 使用：`@<path>` 占位符\n\n"
                "[参考](references/a.md) [本节](#使用path-占位符) "
                "[外链](https://example.com) 调用 `/other-skill`\n",
            ),
        )
        write(skill / "references/a.md", "# A\n")
        write(self.profile.registry_dir / "dev/other-skill/SKILL.md", skill_md("other-skill"))

        self.assertEqual(self.messages(), [])

    def test_dead_links_and_missing_anchors_are_errors(self) -> None:
        skill = self.profile.registry_dir / "dev/bad"
        write(
            skill / "SKILL.md",
            skill_md(
                "bad",
                "## 标题\n\n[缺失](references/missing.md)\n"
                "[锚点](references/a.md#不存在)\n"
                '<img src="assets/none.png">\n'
                "[ref]: ./gone.md\n",
            ),
        )
        write(skill / "references/a.md", "# A\n")

        problems = [message for level, _, message in self.messages() if level == "error"]

        self.assertEqual(len(problems), 4)
        self.assertTrue(any("references/missing.md" in m for m in problems))
        self.assertTrue(any("锚点不存在" in m for m in problems))
        self.assertTrue(any("assets/none.png" in m for m in problems))
        self.assertTrue(any("gone.md" in m for m in problems))

    def test_links_in_code_are_ignored(self) -> None:
        write(
            self.profile.registry_dir / "dev/code/SKILL.md",
            skill_md("code", "```md\n[x](missing.md)\n```\n\n`[y](missing.md)`\n"),
        )
        self.assertEqual(self.messages(), [])

    def test_unknown_skill_reference_is_a_warning(self) -> None:
        write(
            self.profile.registry_dir / "dev/ref/SKILL.md",
            skill_md("ref", "调用 `/no-such-skill`，路径 `/tmp` 不算技能引用\n"),
        )
        self.assertEqual(
            [(level, "no-such-skill" in message) for level, _, message in self.messages()],
            [("warning", True)],
        )

    def test_synced_skills_skip_links_and_only_warn(self) -> None:
        synced = self.profile.synced_dir / "dev/upstream"
        write(synced / "SKILL.md", "---\nname: upstream\n---\n[x](missing.md)\n")

        default = self.messages()
        self.assertEqual([level for level, _, _ in default], ["warning"])
        self.assertIn("description", default[0][2])

        with_links = self.messages(include_synced=True)
        self.assertEqual({level for level, _, _ in with_links}, {"warning"})
        self.assertTrue(any("missing.md" in message for _, _, message in with_links))

    def test_handwritten_frontmatter_problems_are_errors(self) -> None:
        write(self.profile.registry_dir / "dev/nofm/SKILL.md", "# 没有 frontmatter\n")
        write(self.profile.registry_dir / "dev/upper/SKILL.md", skill_md("Bad_Name"))

        results = self.messages()

        self.assertIn(("error", "SKILL.md", "缺少 YAML frontmatter（--- 包裹的 name 与 description）"), results)
        self.assertTrue(any(level == "error" and "Bad_Name" in m for level, _, m in results))
        self.assertTrue(any(level == "warning" and "目录名" in m for level, _, m in results))

    def test_github_slug_matches_github_rules(self) -> None:
        self.assertEqual(skill_doctor.github_slug("示例 1: 新增记录"), "示例-1-新增记录")
        self.assertEqual(skill_doctor.github_slug("本地图片：`@<path>` 占位符"), "本地图片path-占位符")
        self.assertEqual(skill_doctor.github_slug("**Bold** [Link](x.md)"), "bold-link")


class ShowSkillTests(unittest.TestCase):
    def test_finds_by_name_or_directory_with_leading_slash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Profile("default", Path(tmp))
            write(profile.registry_dir / "dev/create-spec/SKILL.md", skill_md("create-spec"))
            write(profile.registry_dir / "dev/dir-name/SKILL.md", skill_md("meta-name"))
            tree = list_skills.collect_tree([profile])

            self.assertEqual(len(show_skill.find_skills(tree, "/create-spec")), 1)
            self.assertEqual(len(show_skill.find_skills(tree, "dir-name")), 1)
            self.assertEqual(len(show_skill.find_skills(tree, "META-NAME")), 1)
            self.assertEqual(show_skill.find_skills(tree, "create"), [])
            with self.assertRaises(ValueError):
                show_skill.find_skills(tree, " / ")


if __name__ == "__main__":
    unittest.main()
