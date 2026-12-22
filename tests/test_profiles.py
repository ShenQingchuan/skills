#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

from skill_boss_profiles import Profile, load_profiles
from sync_skills import sync_profile

LIST_SCRIPT = REPO_ROOT / "boss" / "scripts" / "list_skills.py"
SPEC = importlib.util.spec_from_file_location("list_skills", LIST_SCRIPT)
list_skills = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(list_skills)


def write_skill(skill_dir: Path, name: str) -> None:
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} test skill\n---\n\n# {name}\n",
        encoding="utf-8",
    )


class ProfileConfigTests(unittest.TestCase):
    def test_loads_default_and_active_profiles_with_same_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "config.json").write_text(
                json.dumps({"activeProfiles": ["company", "company"]}), encoding="utf-8"
            )
            profiles = load_profiles(root)

            self.assertEqual([profile.name for profile in profiles], ["default", "company"])
            company = profiles[1]
            self.assertEqual(company.manifest_file, root / "profiles" / "company" / "sources.json")
            self.assertEqual(company.lock_file, root / "profiles" / "company" / "sources.lock.json")
            self.assertEqual(company.registry_dir, root / "profiles" / "company" / "registry")
            self.assertEqual(company.synced_dir, company.registry_dir / ".synced")

    def test_missing_config_means_default_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual([p.name for p in load_profiles(Path(tmp))], ["default"])

    def test_rejects_profile_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({"activeProfiles": ["../outside"]}), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                load_profiles(root)

    def test_lists_default_active_inactive_and_missing_profiles(self) -> None:
        import list_profiles

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            write_skill(root / "registry/dev/shared", "shared")
            write_skill(root / "profiles/company/registry/skills/a", "a")
            write_skill(root / "profiles/company/registry/.synced/dev/b", "b")
            write_skill(root / "profiles/lab/registry/skills/c", "c")
            (root / "profiles/.hidden").mkdir()
            (root / "config.json").write_text(
                json.dumps({"activeProfiles": ["ghost", "company"]}), encoding="utf-8"
            )

            statuses = list_profiles.collect_profile_statuses(root)

            self.assertEqual(
                [(s.profile.name, s.status, s.skill_count) for s in statuses],
                [
                    ("default", "内置，始终加载", 1),
                    ("ghost", "已启用，但目录不存在", None),
                    ("company", "已启用", 2),
                    ("lab", "未启用", 1),
                ],
            )
            output = "\n".join(list_profiles.render(statuses))
            self.assertIn("共 4 个，已加载 3 个", output)


class RegistryTreeTests(unittest.TestCase):
    def test_parses_folded_yaml_description_with_chomp_indicator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = Path(tmp) / "demo"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text(
                "---\nname: demo\ndescription: >-\n  第一行描述\n  第二行描述\n---\n",
                encoding="utf-8",
            )
            meta = list_skills.parse_skill_meta(skill_dir)
            self.assertEqual(meta["desc"], "第一行描述 第二行描述")

    def test_merges_default_sources_and_namespaces_private_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = Profile("default", root)
            company = Profile("company", root / "profiles" / "company")
            write_skill(default.registry_dir / "dev" / "frontend" / "manual", "manual")
            write_skill(default.synced_dir / "dev" / "frontend" / "remote", "remote")
            write_skill(company.registry_dir / "skills" / "private", "private")
            write_skill(company.synced_dir / "skills" / "downloaded", "downloaded")

            tree = list_skills.collect_tree([default, company])
            output = "\n".join(list_skills.render_tree(tree))

            self.assertIn("🎯 manual", output)
            self.assertIn("🎯 remote", output)
            self.assertIn("🎯 private", output)
            self.assertIn("🎯 downloaded", output)
            self.assertIn("📂 company/", output)
            self.assertIn(
                f"入口: {default.synced_dir / 'dev/frontend/remote/SKILL.md'}", output
            )
            self.assertIn(
                f"入口: {company.registry_dir / 'skills/private/SKILL.md'}", output
            )
            self.assertIn(
                f"入口: {company.synced_dir / 'skills/downloaded/SKILL.md'}", output
            )
            self.assertNotIn("📂 .synced/", output)
            self.assertNotIn("📂 skills/", output)

    def test_root_overview_shows_only_first_level_with_recursive_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = Profile("default", root)
            default.manifest_file.write_text(
                json.dumps(
                    {
                        "categories": {
                            "dev": "  开发技能\n项目规约  ",
                            "dev/frontend": "前端写法参考",
                        }
                    }
                ),
                encoding="utf-8",
            )
            for index in range(11):
                write_skill(default.synced_dir / "dev" / "frontend" / f"ui-{index}", f"ui-{index}")
            for index in range(3):
                write_skill(default.synced_dir / "office" / "lark" / f"doc-{index}", f"doc-{index}")

            company = Profile("company", root / "profiles" / "company")
            for index in range(11):
                write_skill(company.synced_dir / "artwork" / f"art-{index}", f"art-{index}")

            tree = list_skills.collect_tree([default, company])
            output = "\n".join(list_skills.render_overview(tree))

            self.assertIn("📂 dev/（11 个技能） - 开发技能 项目规约", output)
            self.assertIn("📂 office/（3 个技能）", output)
            self.assertIn("📂 company/（11 个技能）", output)
            self.assertNotIn("frontend/", output)
            self.assertNotIn("🎯 ui-0", output)
            self.assertNotIn("🎯 art-0", output)

    def test_selected_category_recursively_expands_all_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Profile("default", Path(tmp))
            profile.manifest_file.write_text(
                json.dumps({"categories": {"dev/plain": "普通技能"}}), encoding="utf-8"
            )
            for index in range(11):
                write_skill(profile.synced_dir / "dev" / "plain" / f"item-{index}", f"item-{index}")

            tree, _ = list_skills.select_category(list_skills.collect_tree([profile]), "dev")
            output = "\n".join(list_skills.render_tree(tree))

            self.assertIn("📂 plain/ - 普通技能", output)
            self.assertIn("🎯 item-0", output)
            self.assertIn("🎯 item-10", output)
            self.assertNotIn("已折叠", output)

    def test_rejects_invalid_category_description(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Profile("default", Path(tmp))
            profile.manifest_file.write_text(
                json.dumps({"categories": {"../outside": "越界"}}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "分类路径无效"):
                list_skills.collect_tree([profile])

    def test_rejects_duplicate_logical_skill_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Profile("default", Path(tmp))
            write_skill(profile.registry_dir / "dev" / "demo", "manual")
            write_skill(profile.synced_dir / "dev" / "demo", "remote")
            with self.assertRaisesRegex(ValueError, "dev/demo"):
                list_skills.collect_tree([profile])


class SyncProfileTests(unittest.TestCase):
    def test_sync_writes_only_synced_registry_and_profile_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upstream = root / "upstream"
            write_skill(upstream / "skills" / "demo", "demo")
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(upstream)], check=True)
            subprocess.run(["git", "-C", str(upstream), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(upstream), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(upstream), "add", "."], check=True)
            subprocess.run(["git", "-C", str(upstream), "commit", "--quiet", "-m", "test"], check=True)

            profile = Profile("company", root / "profiles" / "company")
            profile.root_dir.mkdir(parents=True)
            profile.manifest_file.write_text(
                json.dumps(
                    {
                        "sources": {
                            "local": {"repo": str(upstream), "ref": "main", "skillsDir": "skills"}
                        },
                        "install": [{"skill": "demo", "from": "local", "to": "dev/demo"}],
                    }
                ),
                encoding="utf-8",
            )
            write_skill(profile.registry_dir / "workflow" / "manual", "manual")
            gitignore = root / ".gitignore"
            original_gitignore = "/profiles/\n/registry/.synced/\n"
            gitignore.write_text(original_gitignore, encoding="utf-8")

            initial_output = io.StringIO()
            with contextlib.redirect_stdout(initial_output):
                needs_update = sync_profile(profile)
                self.assertTrue(needs_update)
                self.assertFalse(sync_profile(profile, check=True))
            self.assertIn("↓ local: 尚未下载", initial_output.getvalue())

            downloaded = profile.synced_dir / "dev" / "demo" / "SKILL.md"
            self.assertTrue(downloaded.is_file())
            self.assertTrue(profile.lock_file.is_file())
            self.assertTrue((profile.registry_dir / "workflow" / "manual" / "SKILL.md").is_file())
            self.assertEqual(gitignore.read_text(encoding="utf-8"), original_gitignore)

            downloaded.write_text("local change", encoding="utf-8")
            modified_output = io.StringIO()
            with contextlib.redirect_stdout(modified_output):
                self.assertTrue(sync_profile(profile, check=True))
            self.assertIn("本地内容被修改，同步会覆盖修改", modified_output.getvalue())

            with contextlib.redirect_stdout(io.StringIO()):
                sync_profile(profile)
            downloaded.unlink()
            missing_output = io.StringIO()
            with contextlib.redirect_stdout(missing_output):
                self.assertTrue(sync_profile(profile, check=True))
            self.assertIn("本地文件缺失，需要重新下载", missing_output.getvalue())

            with contextlib.redirect_stdout(io.StringIO()):
                sync_profile(profile)
            (upstream / "skills" / "demo" / "SKILL.md").write_text("upstream update", encoding="utf-8")
            subprocess.run(["git", "-C", str(upstream), "add", "."], check=True)
            subprocess.run(["git", "-C", str(upstream), "commit", "--quiet", "-m", "update"], check=True)
            update_output = io.StringIO()
            with contextlib.redirect_stdout(update_output):
                self.assertTrue(sync_profile(profile, check=True))
            self.assertIn("需要更新（上游版本", update_output.getvalue())


class WholeRepoSkillTests(unittest.TestCase):
    """技能就是整个仓库（skillsDir 为 『.』）时，子目录也必须一起下载。"""

    def test_syncs_repo_root_skill_with_its_subdirectories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upstream = root / "upstream"
            write_skill(upstream, "whole-repo")
            (upstream / "references" / "shots").mkdir(parents=True)
            (upstream / "references" / "shots" / "demo.md").write_text("shot card", encoding="utf-8")
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(upstream)], check=True)
            subprocess.run(["git", "-C", str(upstream), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(upstream), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(upstream), "add", "."], check=True)
            subprocess.run(["git", "-C", str(upstream), "commit", "--quiet", "-m", "test"], check=True)

            profile = Profile("company", root / "profiles" / "company")
            profile.root_dir.mkdir(parents=True)
            profile.manifest_file.write_text(
                json.dumps(
                    {
                        "sources": {"local": {"repo": str(upstream), "ref": "main", "skillsDir": "."}},
                        "install": [{"skill": ".", "from": "local", "to": "artwork/whole-repo"}],
                    }
                ),
                encoding="utf-8",
            )

            with contextlib.redirect_stdout(io.StringIO()):
                sync_profile(profile)

            installed = profile.synced_dir / "artwork" / "whole-repo"
            self.assertTrue((installed / "SKILL.md").is_file())
            self.assertTrue((installed / "references" / "shots" / "demo.md").is_file())
            self.assertFalse((installed / ".git").exists())

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(sync_profile(profile, check=True))


class CustomSourceSyncTests(unittest.TestCase):
    def make_profile(self, root: Path, name: str = "company") -> Profile:
        profile = Profile(name, root if name == "default" else root / "profiles" / name)
        profile.root_dir.mkdir(parents=True, exist_ok=True)
        profile.manifest_file.write_text(
            json.dumps(
                {
                    "sources": {"private": {"method": "dummy"}},
                    "install": [{"skill": "demo", "from": "private", "to": "skills/demo"}],
                }
            ),
            encoding="utf-8",
        )
        return profile

    def write_plugin(self, profile: Profile) -> None:
        plugin = profile.root_dir / "bin" / "sync_dummy.py"
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(
            '''import json
from dataclasses import dataclass


@dataclass
class SyncResult:
    source: dict
    installed: dict
    needs_update: bool
    touched: list


def sync_source(repo_root, source_id, source, entries, lock_installed, registry_dir, workdir, check):
    profile_root = registry_dir.parent.parent
    (profile_root / "plugin-call.json").write_text(json.dumps({
        "sourceId": source_id,
        "workdir": workdir.name,
        "check": check,
    }), encoding="utf-8")
    installed = {}
    if not check:
        installed = {
            entry["to"]: {"from": source_id, "method": source["method"]}
            for entry in entries
        }
    return SyncResult(
        source={"method": source["method"]},
        installed=installed,
        needs_update=not check,
        touched=list(installed),
    )
''',
            encoding="utf-8",
        )

    def test_loads_sync_handler_from_private_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            self.write_plugin(profile)

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(sync_profile(profile))

            call = json.loads((profile.root_dir / "plugin-call.json").read_text(encoding="utf-8"))
            self.assertEqual(call, {"sourceId": "private", "workdir": "custom-0", "check": False})
            lock = json.loads(profile.lock_file.read_text(encoding="utf-8"))
            self.assertEqual(lock["sources"], {"private": {"method": "dummy"}})
            self.assertEqual(lock["installed"]["skills/demo"]["method"], "dummy")

    def test_default_profile_cannot_use_custom_sync_handler(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp), name="default")
            self.write_plugin(profile)
            with self.assertRaisesRegex(ValueError, "只能由私有 Profile 提供"):
                sync_profile(profile)

    def test_missing_sync_handler_has_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            with self.assertRaisesRegex(ValueError, "缺少同步插件"):
                sync_profile(profile)

    def test_rejects_invalid_sync_method(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = self.make_profile(Path(tmp))
            manifest = json.loads(profile.manifest_file.read_text(encoding="utf-8"))
            manifest["sources"]["private"]["method"] = "../outside"
            profile.manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "无效的自定义下载方法"):
                sync_profile(profile)



class ListSkillsCliTests(unittest.TestCase):
    def test_help_flag_prints_usage(self) -> None:
        for flag in ("--help", "-h"):
            result = subprocess.run(
                [sys.executable, str(LIST_SCRIPT), flag],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("usage: boss list-skills", result.stdout)
            self.assertNotIn("指定分类不存在", result.stderr)

    def test_root_overview_lists_private_categories_directly_and_groups_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = Profile("default", root)
            write_skill(default.synced_dir / "dev" / "ui", "ui")
            write_skill(default.synced_dir / "artwork" / "a1", "a1")

            private = Profile("private", root / "profiles" / "private")
            write_skill(private.synced_dir / "artideck" / "route", "route")
            write_skill(private.synced_dir / "artwork" / "a2", "a2")

            buf = io.StringIO()
            with patch.object(list_skills, "load_profiles", return_value=[default, private]):
                with contextlib.redirect_stdout(buf):
                    code = list_skills.main([])

            output = buf.getvalue()
            self.assertEqual(code, 0)
            self.assertIn("📂 artideck/（1 个技能）", output)
            self.assertIn("📂 dev/（1 个技能）", output)
            self.assertIn("📂 artwork/（1 个技能）[default]", output)
            self.assertIn("📂 artwork/（1 个技能）[private]", output)
            self.assertNotIn("📂 private/", output)

    def test_select_category_without_profile_prefix_and_groups_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = Profile("default", root)
            write_skill(default.synced_dir / "artwork" / "a1", "a1")

            private = Profile("private", root / "profiles" / "private")
            write_skill(private.synced_dir / "artideck" / "route", "route")
            write_skill(private.synced_dir / "artwork" / "a2", "a2")

            with patch.object(list_skills, "load_profiles", return_value=[default, private]):
                buf_single = io.StringIO()
                with contextlib.redirect_stdout(buf_single):
                    code_single = list_skills.main(["artideck"])
                self.assertEqual(code_single, 0)
                self.assertIn("🎯 route", buf_single.getvalue())

                buf_prefixed = io.StringIO()
                with contextlib.redirect_stdout(buf_prefixed):
                    code_prefixed = list_skills.main(["private/artideck"])
                self.assertEqual(code_prefixed, 0)
                self.assertIn("🎯 route", buf_prefixed.getvalue())

                buf_dup = io.StringIO()
                with contextlib.redirect_stdout(buf_dup):
                    code_dup = list_skills.main(["artwork"])
                dup_output = buf_dup.getvalue()
                self.assertEqual(code_dup, 0)
                self.assertIn("[default]", dup_output)
                self.assertIn("[private]", dup_output)
                self.assertIn("🎯 a1", dup_output)
                self.assertIn("🎯 a2", dup_output)

    def test_completions_include_unprefixed_private_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = Profile("default", root)
            write_skill(default.synced_dir / "artwork" / "a1", "a1")
            private = Profile("private", root / "profiles" / "private")
            write_skill(private.synced_dir / "artideck" / "route", "route")

            completions = list_skills.skill_directory_completions([default, private], "art")
            self.assertIn("artideck/", completions)
            self.assertIn("artwork/", completions)

if __name__ == "__main__":
    unittest.main()
