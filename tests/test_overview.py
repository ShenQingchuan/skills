#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import contextlib
import curses
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import overview  # noqa: E402


def write_skill(skill_dir: Path, name: str, desc: str | None = None) -> None:
    skill_dir.mkdir(parents=True, exist_ok=True)
    description = desc or f"{name} test skill"
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n",
        encoding="utf-8",
    )


def flatten_skills(tree_nodes: list[dict]) -> dict[str, dict]:
    """递归提取技能树中的全部技能节点，按 name 建立索引。"""
    found: dict[str, dict] = {}
    for node in tree_nodes:
        if "origin" in node or "entryPath" in node:
            found[node["name"]] = node
        children = node.get("children")
        if isinstance(children, list):
            found.update(flatten_skills(children))
    return found


def build_overview_fixture(root: Path) -> str:
    """构建涵盖内置激活、私有已激活、幽灵缺失与未激活 Profile 的完整测试仓库。"""
    config_text = json.dumps(
        {
            "activeProfiles": ["ghost", "company"],
            "systemTargets": ["~/.claude/CLAUDE.md"],
        },
        ensure_ascii=False,
        indent=2,
    )
    (root / "config.json").write_text(config_text, encoding="utf-8")

    # 1. default Profile：内置已激活，含 SYSTEM.md、手写技能与同步技能
    (root / "SYSTEM.md").write_text("# Default System Context\n", encoding="utf-8")
    (root / "sources.json").write_text(
        json.dumps(
            {
                "sources": {
                    "antfu": {
                        "repo": "https://github.com/antfu/skills",
                        "ref": "main",
                        "skillsDir": "skills",
                    }
                },
                "categories": {
                    "dev": "开发工具与工程规约",
                    "dev/frontend": "前端框架写法参考",
                },
                "install": [
                    {"skill": "vite", "from": "antfu", "to": "dev/frontend/vite"}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (root / "sources.lock.json").write_text(
        json.dumps(
            {
                "sources": {
                    "antfu": {
                        "repo": "https://github.com/antfu/skills",
                        "ref": "main",
                        "commit": "abcdef1234567890abcdef1234567890abcdef12",
                    }
                },
                "installed": {
                    "dev/frontend/vite": {
                        "from": "antfu",
                        "skill": "vite",
                        "digest": "111111",
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_skill(root / "registry" / "dev" / "local-lint", "local-lint", "本地代码规范检查")
    write_skill(
        root / "registry" / ".synced" / "dev" / "frontend" / "vite",
        "vite",
        "Vite 前端构建指南",
    )

    # 2. company Profile：私有已激活，含分类说明、自定义同步源、普通分类与未分类同步技能
    company_root = root / "profiles" / "company"
    company_root.mkdir(parents=True, exist_ok=True)
    (company_root / "sources.json").write_text(
        json.dumps(
            {
                "sources": {
                    "corp-git": {
                        "repo": "https://git.example.com/corp/skills",
                        "ref": "release",
                        "skillsDir": "skills",
                    },
                    "corp-hub": {"method": "internal_hub"},
                },
                "categories": {
                    "ops": "企业运维与发布流程",
                },
                "install": [
                    {"skill": "deploy", "from": "corp-git", "to": "ops/deploy"},
                    {"skill": "sso-helper", "from": "corp-hub", "to": "skills/sso-helper"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (company_root / "sources.lock.json").write_text(
        json.dumps(
            {
                "sources": {
                    "corp-git": {
                        "repo": "https://git.example.com/corp/skills",
                        "ref": "release",
                        "commit": "99887766554433221100fedcba9876543210abcd",
                    },
                    "corp-hub": {"method": "internal_hub"},
                },
                "installed": {
                    "ops/deploy": {
                        "from": "corp-git",
                        "skill": "deploy",
                        "digest": "222222",
                    },
                    "skills/sso-helper": {
                        "from": "corp-hub",
                        "method": "internal_hub",
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_skill(company_root / "registry" / "skills" / "onboard", "onboard", "新人入职指引")
    write_skill(
        company_root / "registry" / ".synced" / "ops" / "deploy",
        "deploy",
        "生产环境发布流水线",
    )
    write_skill(
        company_root / "registry" / ".synced" / "skills" / "sso-helper",
        "sso-helper",
        "企业单点登录排障助手",
    )

    # 3. ghost Profile：在 config.json 中已激活，但 profiles/ghost 目录不存在

    # 4. lab Profile：在 profiles/lab 下存在，但未在 config.json 中激活
    lab_root = root / "profiles" / "lab"
    lab_root.mkdir(parents=True, exist_ok=True)
    (lab_root / "SYSTEM.md").write_text("# Lab Rules\n", encoding="utf-8")
    (lab_root / "sources.json").write_text(
        json.dumps(
            {
                "sources": {
                    "research": {
                        "repo": "https://github.com/example/research",
                        "ref": "main",
                        "skillsDir": "skills",
                    }
                },
                "categories": {"ai": "实验性评测与提示词工程"},
                "install": [
                    {"skill": "eval-bench", "from": "research", "to": "ai/eval-bench"}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_skill(lab_root / "registry" / "ai" / "prompt-lab", "prompt-lab", "提示词对比实验")
    write_skill(
        lab_root / "registry" / ".synced" / "ai" / "eval-bench",
        "eval-bench",
        "模型基准评测套件",
    )

    # 隐藏目录不应被识别为 Profile
    (root / "profiles" / ".hidden").mkdir(parents=True, exist_ok=True)

    return config_text


def _render_text(
    report: overview.OverviewReport,
    *,
    expand_tree: bool = False,
    profile_name: str | None = None,
) -> str:
    renderer = getattr(overview, "render_overview", None) or getattr(overview, "render_plain")
    return "\n".join(renderer(report, expand_tree=expand_tree, profile_name=profile_name))


class OverviewCollectionTests(unittest.TestCase):
    def test_collects_all_profile_states_and_counts_only_active_skills_in_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            original_config = build_overview_fixture(root)

            report = overview.collect_overview(root)
            data = report.to_dict()

            self.assertIn("summary", data)
            self.assertIn("profiles", data)

            profiles_by_name = {item["name"]: item for item in data["profiles"]}
            self.assertEqual(
                [item["name"] for item in data["profiles"]],
                ["default", "ghost", "company", "lab"],
            )

            summary = data["summary"]
            self.assertEqual(summary["totalProfiles"], 4)
            self.assertEqual(summary["activeProfiles"], 3)
            # activeSkills 只统计已激活 Profile（default 2 + company 3 = 5），不含未激活的 lab（2）
            self.assertEqual(summary["activeSkills"], 5)

            # 1. default
            default_info = profiles_by_name["default"]
            self.assertTrue(default_info["active"])
            self.assertTrue(default_info["builtin"])
            self.assertTrue(default_info["exists"])
            self.assertEqual(default_info["status"], "内置，已激活")
            self.assertEqual(Path(default_info["rootDir"]).resolve(), root)
            self.assertTrue(default_info["hasSystemMd"])
            self.assertEqual(default_info["sourceCount"], 1)
            self.assertEqual(len(default_info["sources"]), 1)
            self.assertEqual(default_info["skillCount"], 2)
            self.assertEqual(default_info["manualSkillCount"], 1)
            self.assertEqual(default_info["syncedSkillCount"], 1)

            # 2. ghost（目录缺失的幽灵 Profile）
            ghost_info = profiles_by_name["ghost"]
            self.assertTrue(ghost_info["active"])
            self.assertFalse(ghost_info["builtin"])
            self.assertFalse(ghost_info["exists"])
            self.assertEqual(ghost_info["status"], "已激活，但目录不存在")
            self.assertFalse(ghost_info["hasSystemMd"])
            self.assertIsNone(ghost_info["skillCount"])
            self.assertEqual(ghost_info["manualSkillCount"], 0)
            self.assertEqual(ghost_info["syncedSkillCount"], 0)
            self.assertEqual(ghost_info["tree"], [])

            # 3. company（已激活私有 Profile）
            company_info = profiles_by_name["company"]
            self.assertTrue(company_info["active"])
            self.assertFalse(company_info["builtin"])
            self.assertTrue(company_info["exists"])
            self.assertEqual(company_info["status"], "已激活")
            self.assertFalse(company_info["hasSystemMd"])
            self.assertEqual(company_info["sourceCount"], 2)
            self.assertEqual(company_info["skillCount"], 3)
            self.assertEqual(company_info["manualSkillCount"], 1)
            self.assertEqual(company_info["syncedSkillCount"], 2)
            categories_dump = json.dumps(company_info["categories"], ensure_ascii=False)
            self.assertIn("ops", categories_dump)
            self.assertIn("企业运维与发布流程", categories_dump)

            # 4. lab（未激活私有 Profile，纵览中依然只读扫描其技能树与计数）
            lab_info = profiles_by_name["lab"]
            self.assertFalse(lab_info["active"])
            self.assertFalse(lab_info["builtin"])
            self.assertTrue(lab_info["exists"])
            self.assertEqual(lab_info["status"], "未激活")
            self.assertTrue(lab_info["hasSystemMd"])
            self.assertEqual(lab_info["sourceCount"], 1)
            self.assertEqual(lab_info["skillCount"], 2)
            self.assertEqual(lab_info["manualSkillCount"], 1)
            self.assertEqual(lab_info["syncedSkillCount"], 1)
            lab_skills = flatten_skills(lab_info["tree"])
            self.assertEqual(set(lab_skills), {"prompt-lab", "eval-bench"})

            # 只读保证：config.json 内容完全不变
            self.assertEqual((root / "config.json").read_text(encoding="utf-8"), original_config)

    def test_identifies_manual_and_synced_skill_origins_including_promoted_skills_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            build_overview_fixture(root)

            data = overview.collect_overview(root).to_dict()
            profiles_by_name = {item["name"]: item for item in data["profiles"]}

            # default 普通分类下的手写技能 vs 同步技能
            default_skills = flatten_skills(profiles_by_name["default"]["tree"])
            local_lint = default_skills["local-lint"]
            self.assertEqual(local_lint["origin"], "manual")
            self.assertIsNone(local_lint["sourceFrom"])
            self.assertEqual(local_lint["desc"], "本地代码规范检查")
            self.assertTrue(local_lint["entryPath"].endswith("registry/dev/local-lint/SKILL.md"))

            vite = default_skills["vite"]
            self.assertEqual(vite["origin"], "synced")
            self.assertEqual(vite["sourceFrom"], "antfu")
            self.assertTrue(vite["sourceDetail"])
            self.assertIn("antfu", vite["sourceFrom"])
            self.assertTrue(
                vite["entryPath"].endswith("registry/.synced/dev/frontend/vite/SKILL.md")
            )

            # company 私有 Profile：普通分类同步技能 + 未分类手写技能 + 未分类同步技能（skills/<name> 提升到根）
            company_skills = flatten_skills(profiles_by_name["company"]["tree"])
            onboard = company_skills["onboard"]
            self.assertEqual(onboard["origin"], "manual")
            self.assertIsNone(onboard["sourceFrom"])
            self.assertNotIn("skills/", onboard["logicalPath"])

            deploy = company_skills["deploy"]
            self.assertEqual(deploy["origin"], "synced")
            self.assertEqual(deploy["sourceFrom"], "corp-git")
            self.assertTrue(deploy["sourceDetail"])

            sso_helper = company_skills["sso-helper"]
            self.assertEqual(sso_helper["origin"], "synced")
            self.assertEqual(sso_helper["sourceFrom"], "corp-hub")
            self.assertNotIn("skills/", sso_helper["logicalPath"])
            self.assertTrue(
                sso_helper["entryPath"].endswith(
                    "profiles/company/registry/.synced/skills/sso-helper/SKILL.md"
                )
            )

            # lab 私有 Profile：无 sources.lock.json 时从 sources.json install 兜底识别来源
            lab_skills = flatten_skills(profiles_by_name["lab"]["tree"])
            self.assertEqual(lab_skills["prompt-lab"]["origin"], "manual")
            self.assertEqual(lab_skills["eval-bench"]["origin"], "synced")
            self.assertEqual(lab_skills["eval-bench"]["sourceFrom"], "research")

    def test_suite_wildcard_install_resolves_synced_origin_in_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "sources.json").write_text(
                json.dumps(
                    {
                        "sources": {
                            "larksuite": {
                                "repo": "https://github.com/larksuite/cli",
                                "ref": "main",
                                "skillsDir": "skills",
                            }
                        },
                        "install": [{"skill": "*", "from": "larksuite", "to": "office/lark"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            write_skill(
                root / "registry" / ".synced" / "office" / "lark" / "lark-doc",
                "lark-doc",
                "飞书云文档技能",
            )

            stdout_buf = io.StringIO()
            with patch.object(overview, "ROOT_DIR", root), contextlib.redirect_stdout(stdout_buf):
                code = overview.main(["--json"])
            self.assertEqual(code, 0)
            data = json.loads(stdout_buf.getvalue())
            skills = flatten_skills(data["profiles"][0]["tree"])
            self.assertEqual(skills["lark-doc"]["origin"], "synced")
            self.assertEqual(skills["lark-doc"]["sourceFrom"], "larksuite")
            self.assertIn("larksuite/cli", skills["lark-doc"]["sourceDetail"])


class OverviewDisplayWidthTests(unittest.TestCase):
    def test_display_width_handles_ascii_cjk_and_control_chars(self) -> None:
        self.assertEqual(overview.display_width(""), 0)
        self.assertEqual(overview.display_width("boss-overview"), 13)
        self.assertEqual(overview.display_width("纵览"), 4)
        self.assertEqual(overview.display_width("Profile 纵览"), 12)
        # 制表符按 2 空格计，换行转单空格
        self.assertEqual(overview.display_width("a\tb\nc"), 6)

    def test_pad_or_truncate_never_exceeds_target_width_on_cjk_boundaries(self) -> None:
        self.assertEqual(overview.pad_or_truncate("纵览", 0), "")
        self.assertEqual(overview.pad_or_truncate("纵览", 1), "…")
        self.assertEqual(overview.display_width(overview.pad_or_truncate("纵览", 1)), 1)

        padded = overview.pad_or_truncate("纵览", 8)
        self.assertEqual(padded, "纵览    ")
        self.assertEqual(overview.display_width(padded), 8)

        # CJK 双宽字符跨边界截断时不得超过目标列宽，并用空格补齐剩余 1 列
        for target_width in range(2, 16):
            sample = "默认内置Profile技能纵览测试"
            clipped = overview.pad_or_truncate(sample, target_width)
            self.assertEqual(
                overview.display_width(clipped),
                target_width,
                f"target_width={target_width}, clipped={clipped!r}",
            )
            if overview.display_width(sample) > target_width:
                self.assertIn("…", clipped)


class OverviewInteractiveSwitchAndFallbackTests(unittest.TestCase):
    def _parse(self, argv: list[str]):
        return overview.build_parser().parse_args(argv)

    def test_default_never_enters_tui_even_in_real_interactive_tty(self) -> None:
        # 核心契约：无参数运行 boss overview（即使在真实交互式 TTY 下）默认始终返回 False！
        args_default = self._parse([])
        self.assertFalse(
            overview.should_use_tui(
                args_default,
                stdin_isatty=True,
                stdout_isatty=True,
                term="xterm-256color",
            )
        )

        # 指定单个 Profile 但未传 -i/--interactive 时同样返回 False
        args_profile = self._parse(["default"])
        self.assertFalse(
            overview.should_use_tui(
                args_profile,
                stdin_isatty=True,
                stdout_isatty=True,
                term="xterm-256color",
            )
        )

        # 在模拟真实 TTY 环境下调用 main([])，绝不能触发 run_tui，必须直接输出简略静态纵览并退出
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            build_overview_fixture(root)
            fake_stdin = MagicMock()
            fake_stdin.isatty.return_value = True
            fake_stdout = io.StringIO()
            fake_stdout.isatty = lambda: True  # type: ignore[method-assign]

            with (
                patch.object(overview, "ROOT_DIR", root),
                patch.object(overview, "run_tui") as mock_run_tui,
                patch.object(sys, "stdin", fake_stdin),
                patch.object(sys, "stdout", fake_stdout),
                patch.dict(os.environ, {"TERM": "xterm-256color"}),
            ):
                code = overview.main([])

            self.assertEqual(code, 0)
            mock_run_tui.assert_not_called()
            self.assertIn("纵览", fake_stdout.getvalue())

    def test_interactive_flag_enables_tui_only_in_valid_tty_without_static_flags(self) -> None:
        # 显式传入 -i / --interactive（含带 profile 参数）且 TTY 与 TERM 有效时返回 True
        for argv in (["-i"], ["--interactive"], ["default", "-i"], ["default", "--interactive"]):
            args = self._parse(argv)
            self.assertTrue(
                overview.should_use_tui(
                    args,
                    stdin_isatty=True,
                    stdout_isatty=True,
                    term="xterm-256color",
                ),
                f"Expected should_use_tui=True for argv={argv}",
            )

        # 同时传入 --tree 或 --json 时，静态/结构化输出优先，不进 TUI
        for argv in (["--interactive", "--tree"], ["-i", "--json"], ["default", "-i", "--json"]):
            args = self._parse(argv)
            self.assertFalse(
                overview.should_use_tui(
                    args,
                    stdin_isatty=True,
                    stdout_isatty=True,
                    term="xterm-256color",
                ),
                f"Expected should_use_tui=False for argv={argv}",
            )

        # 显式传入 --interactive 但在非 TTY 或无效 TERM 下返回 False
        args_interactive = self._parse(["--interactive"])
        self.assertFalse(
            overview.should_use_tui(
                args_interactive,
                stdin_isatty=False,
                stdout_isatty=True,
                term="xterm-256color",
            )
        )
        self.assertFalse(
            overview.should_use_tui(
                args_interactive,
                stdin_isatty=True,
                stdout_isatty=False,
                term="xterm-256color",
            )
        )
        self.assertFalse(
            overview.should_use_tui(
                args_interactive,
                stdin_isatty=True,
                stdout_isatty=True,
                term="",
            )
        )
        self.assertFalse(
            overview.should_use_tui(
                args_interactive,
                stdin_isatty=True,
                stdout_isatty=True,
                term="dumb",
            )
        )

    def test_interactive_mode_invokes_tui_and_falls_back_gracefully_on_curses_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            build_overview_fixture(root)

            fake_stdin = MagicMock()
            fake_stdin.isatty.return_value = True

            # 1. TTY 正常且 run_tui 成功：进入 TUI 并干净返回 0，不输出静态文本
            tty_stdout_ok = io.StringIO()
            tty_stdout_ok.isatty = lambda: True  # type: ignore[method-assign]
            with (
                patch.object(overview, "ROOT_DIR", root),
                patch.object(overview, "run_tui", return_value=True) as mock_tui_ok,
                patch.object(sys, "stdin", fake_stdin),
                patch.object(sys, "stdout", tty_stdout_ok),
                patch.dict(os.environ, {"TERM": "xterm-256color"}),
            ):
                code = overview.main(["default", "--interactive"])
            self.assertEqual(code, 0)
            mock_tui_ok.assert_called_once()
            self.assertEqual(mock_tui_ok.call_args.kwargs.get("profile_name"), "default")
            self.assertEqual(tty_stdout_ok.getvalue(), "")

            # 2. TTY 下显式传 -i，但 curses.wrapper 抛出 curses.error：run_tui 返回 False 并平滑回退静态输出
            tty_stdout_fallback = io.StringIO()
            tty_stdout_fallback.isatty = lambda: True  # type: ignore[method-assign]
            with (
                patch.object(overview, "ROOT_DIR", root),
                patch.object(curses, "wrapper", side_effect=curses.error("initscr failed")),
                patch.object(sys, "stdin", fake_stdin),
                patch.object(sys, "stdout", tty_stdout_fallback),
                patch.dict(os.environ, {"TERM": "xterm-256color"}),
            ):
                code = overview.main(["-i"])
            self.assertEqual(code, 0)
            self.assertIn("纵览", tty_stdout_fallback.getvalue())

            # 3. 非 TTY 下显式传 --interactive：不崩溃、不卡死，直接回退静态输出
            non_tty_stdout = io.StringIO()
            with (
                patch.object(overview, "ROOT_DIR", root),
                patch.object(overview, "run_tui") as mock_tui_nontty,
                contextlib.redirect_stdout(non_tty_stdout),
            ):
                code = overview.main(["--interactive"])
            self.assertEqual(code, 0)
            mock_tui_nontty.assert_not_called()
            self.assertIn("纵览", non_tty_stdout.getvalue())

    def test_rejects_removed_plain_and_tui_flags(self) -> None:
        for bad_flag in ("--plain", "--tui"):
            stderr_buf = io.StringIO()
            with (
                contextlib.redirect_stderr(stderr_buf),
                self.assertRaises(SystemExit) as cm,
            ):
                overview.main([bad_flag])
            self.assertNotEqual(cm.exception.code, 0, f"Flag {bad_flag} should fail")
            self.assertIn("unrecognized arguments", stderr_buf.getvalue())


class OverviewRenderAndMainTests(unittest.TestCase):
    def _run_main(self, root: Path, argv: list[str]) -> tuple[int, str, str]:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with (
            patch.object(overview, "ROOT_DIR", root),
            contextlib.redirect_stdout(stdout_buf),
            contextlib.redirect_stderr(stderr_buf),
        ):
            code = overview.main(argv)
        return code, stdout_buf.getvalue(), stderr_buf.getvalue()

    def test_default_summary_profile_drilldown_tree_and_json_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            original_config = build_overview_fixture(root)
            report = overview.collect_overview(root)

            # 1. 无参数运行：直接输出静态纵览（展示激活/未激活/目录缺失、手写/同步计数、顶层分类，不展开深层子技能）
            code, default_out, default_err = self._run_main(root, [])
            self.assertEqual(code, 0, default_err)
            self.assertEqual(default_out.strip(), _render_text(report).strip())
            self.assertIn("纵览", default_out)
            for profile_name in ("default", "ghost", "company", "lab"):
                self.assertIn(profile_name, default_out)
            self.assertIn("内置，已激活", default_out)
            self.assertIn("已激活", default_out)
            self.assertIn("未激活", default_out)
            self.assertIn("目录不存在", default_out)
            self.assertIn("手写 1 个 / 同步 1 个", default_out)
            self.assertIn("手写 1 个 / 同步 2 个", default_out)
            self.assertIn("📂 dev/", default_out)
            self.assertIn("开发工具与工程规约", default_out)
            self.assertIn("📂 ops/", default_out)
            self.assertIn("企业运维与发布流程", default_out)
            self.assertIn("📂 ai/", default_out)
            # 提升到逻辑根的未分类技能在顶层可见，但分类内部的深层子技能默认不展开
            self.assertIn("onboard", default_out)
            self.assertIn("sso-helper", default_out)
            for nested_skill in ("local-lint", "vite", "deploy", "prompt-lab", "eval-bench"):
                self.assertNotIn(nested_skill, default_out)

            # 2. 指定单个 Profile（含未激活 Profile lab）：默认完整展开分类树、描述、来源标签与 SKILL.md 路径
            code, lab_out, lab_err = self._run_main(root, ["lab"])
            self.assertEqual(code, 0, lab_err)
            self.assertIn("lab", lab_out)
            self.assertIn("未激活", lab_out)
            self.assertIn("📂 ai/", lab_out)
            self.assertIn("prompt-lab", lab_out)
            self.assertNotIn("[手写]", lab_out)
            self.assertIn("提示词对比实验", lab_out)
            self.assertIn("eval-bench", lab_out)
            self.assertIn("[同步:research]", lab_out)
            self.assertIn("模型基准评测套件", lab_out)
            self.assertIn(
                str(root / "profiles" / "lab" / "registry" / "ai" / "prompt-lab" / "SKILL.md"),
                lab_out,
            )
            self.assertIn(
                str(
                    root
                    / "profiles"
                    / "lab"
                    / "registry"
                    / ".synced"
                    / "ai"
                    / "eval-bench"
                    / "SKILL.md"
                ),
                lab_out,
            )
            self.assertNotIn("sso-helper", lab_out)
            self.assertNotIn("local-lint", lab_out)

            # 指定 default Profile 同样默认完整展开多层分类树（dev -> frontend -> vite）
            code, def_prof_out, def_prof_err = self._run_main(root, ["default"])
            self.assertEqual(code, 0, def_prof_err)
            self.assertIn("📂 dev/", def_prof_out)
            self.assertIn("📂 frontend/", def_prof_out)
            self.assertIn("🎯 local-lint - 本地代码规范检查", def_prof_out)
            self.assertNotIn("[手写]", def_prof_out)
            self.assertIn("vite [同步:antfu]", def_prof_out)
            self.assertIn("SKILL.md", def_prof_out)

            # 未知 Profile：返回退出码 1 并向 stderr 报错
            bad_code, bad_out, bad_err = self._run_main(root, ["unknown-profile"])
            self.assertEqual(bad_code, 1)
            self.assertEqual(bad_out, "")
            self.assertIn("未找到 Profile: unknown-profile", bad_err)

            # 3. --tree：展开全部 Profile 的完整技能树
            code, tree_out, tree_err = self._run_main(root, ["--tree"])
            self.assertEqual(code, 0, tree_err)
            for expected_fragment in (
                "local-lint",
                "本地代码规范检查",
                "vite",
                "[同步:antfu]",
                "deploy",
                "[同步:corp-git]",
                "sso-helper",
                "[同步:corp-hub]",
                "prompt-lab",
                "eval-bench",
                "[同步:research]",
                "SKILL.md",
            ):
                self.assertIn(expected_fragment, tree_out)

            # 4. --json 与 <profile> --json：输出完整准确的 JSON
            code, json_out, json_err = self._run_main(root, ["--json"])
            self.assertEqual(code, 0, json_err)
            full_json = json.loads(json_out)
            self.assertEqual(full_json["summary"]["totalProfiles"], 4)
            self.assertEqual(full_json["summary"]["activeProfiles"], 3)
            self.assertEqual(full_json["summary"]["activeSkills"], 5)
            self.assertEqual(
                [p["name"] for p in full_json["profiles"]],
                ["default", "ghost", "company", "lab"],
            )

            required_profile_keys = {
                "name",
                "active",
                "builtin",
                "exists",
                "status",
                "rootDir",
                "hasSystemMd",
                "sourceCount",
                "sources",
                "skillCount",
                "manualSkillCount",
                "syncedSkillCount",
                "categories",
                "tree",
            }
            required_skill_keys = {
                "name",
                "logicalPath",
                "desc",
                "entryPath",
                "origin",
                "sourceFrom",
                "sourceDetail",
            }
            for item in full_json["profiles"]:
                self.assertTrue(required_profile_keys.issubset(item.keys()), item.keys())
                for skill in flatten_skills(item["tree"]).values():
                    self.assertTrue(required_skill_keys.issubset(skill.keys()), skill.keys())

            company_json = next(p for p in full_json["profiles"] if p["name"] == "company")
            company_skills = flatten_skills(company_json["tree"])
            self.assertEqual(company_skills["onboard"]["logicalPath"], "onboard")
            self.assertEqual(company_skills["sso-helper"]["logicalPath"], "sso-helper")
            self.assertEqual(company_skills["sso-helper"]["origin"], "synced")
            self.assertEqual(company_skills["sso-helper"]["sourceFrom"], "corp-hub")

            code, lab_json_out, lab_json_err = self._run_main(root, ["lab", "--json"])
            self.assertEqual(code, 0, lab_json_err)
            filtered_json = json.loads(lab_json_out)
            self.assertEqual([p["name"] for p in filtered_json["profiles"]], ["lab"])
            self.assertEqual(filtered_json["summary"]["totalProfiles"], 1)
            self.assertEqual(filtered_json["summary"]["activeProfiles"], 0)
            self.assertEqual(filtered_json["summary"]["activeSkills"], 0)

            # 5. 运行前后 config.json 严格只读不变
            self.assertEqual((root / "config.json").read_text(encoding="utf-8"), original_config)


class OverviewCliAndCompletionsTests(unittest.TestCase):
    def _run_boss(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(REPO_ROOT / "bin" / "boss"), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_boss_overview_cli_commands_reject_removed_flags_and_keep_config_readonly(self) -> None:
        config_path = REPO_ROOT / "config.json"
        config_existed = config_path.exists()
        config_before = config_path.read_bytes() if config_existed else None

        help_res = self._run_boss("overview", "--help")
        self.assertEqual(help_res.returncode, 0, help_res.stderr)
        self.assertIn("boss overview", help_res.stdout)
        for flag in ("--tree", "--json", "-i", "--interactive"):
            self.assertIn(flag, help_res.stdout)
        for removed_flag in ("--tui", "--plain"):
            self.assertNotIn(removed_flag, help_res.stdout)

        root_help = self._run_boss("--help")
        self.assertEqual(root_help.returncode, 0, root_help.stderr)
        self.assertIn("overview", root_help.stdout)
        self.assertIn("--interactive", root_help.stdout)
        for removed_flag in ("--tui", "--plain"):
            self.assertNotIn(removed_flag, root_help.stdout)

        # 传入已删除参数时返回非 0 退出码
        for removed_flag in ("--tui", "--plain"):
            bad_flag_res = self._run_boss("overview", removed_flag)
            self.assertNotEqual(
                bad_flag_res.returncode,
                0,
                f"Expected non-zero exit code for {removed_flag}",
            )

        # 无参数静态纵览（默认直接输出简略纵览并退出）
        summary_res = self._run_boss("overview")
        self.assertEqual(summary_res.returncode, 0, summary_res.stderr)
        self.assertIn("纵览", summary_res.stdout)
        self.assertIn("default", summary_res.stdout)

        # 非 TTY 子进程下传 --interactive / -i 平滑回退静态纵览输出
        fallback_res = self._run_boss("overview", "--interactive")
        self.assertEqual(fallback_res.returncode, 0, fallback_res.stderr)
        self.assertIn("纵览", fallback_res.stdout)

        # 单 Profile 完整展开
        default_res = self._run_boss("overview", "default")
        self.assertEqual(default_res.returncode, 0, default_res.stderr)
        self.assertIn("default", default_res.stdout)
        self.assertIn("SKILL.md", default_res.stdout)

        # --tree 全量展开
        tree_res = self._run_boss("overview", "--tree")
        self.assertEqual(tree_res.returncode, 0, tree_res.stderr)
        self.assertIn("SKILL.md", tree_res.stdout)

        # --json 与 <profile> --json
        json_res = self._run_boss("overview", "--json")
        self.assertEqual(json_res.returncode, 0, json_res.stderr)
        payload = json.loads(json_res.stdout)
        self.assertGreaterEqual(payload["summary"]["totalProfiles"], 1)
        self.assertEqual(payload["profiles"][0]["name"], "default")

        default_json_res = self._run_boss("overview", "default", "--json")
        self.assertEqual(default_json_res.returncode, 0, default_json_res.stderr)
        default_payload = json.loads(default_json_res.stdout)
        self.assertEqual([p["name"] for p in default_payload["profiles"]], ["default"])

        # 未知 Profile 返回退出码 1 并向 stderr 报错
        missing_res = self._run_boss("overview", "__nonexistent_profile_test__")
        self.assertEqual(missing_res.returncode, 1)
        self.assertIn("未找到 Profile", missing_res.stderr)

        # 验证真实仓库 config.json 完全只读未被触碰
        self.assertEqual(config_path.exists(), config_existed)
        if config_existed:
            self.assertEqual(config_path.read_bytes(), config_before)

    def test_boss_complete_profiles_and_shell_completion_scripts(self) -> None:
        comp_all = self._run_boss("_complete", "profiles")
        self.assertEqual(comp_all.returncode, 0, comp_all.stderr)
        names = [line.strip() for line in comp_all.stdout.splitlines() if line.strip()]
        self.assertIn("default", names)
        self.assertEqual(len(names), len(set(names)))

        comp_prefix = self._run_boss("_complete", "profiles", "def")
        self.assertEqual(comp_prefix.returncode, 0, comp_prefix.stderr)
        self.assertEqual(comp_prefix.stdout.splitlines(), ["default"])

        comp_none = self._run_boss("_complete", "profiles", "__no_match_prefix__")
        self.assertEqual(comp_none.returncode, 0, comp_none.stderr)
        self.assertEqual(comp_none.stdout.strip(), "")

        completions_dir = REPO_ROOT / "completions"
        for filename in ("boss.zsh", "boss.bash", "boss.ps1"):
            content = (completions_dir / filename).read_text(encoding="utf-8")
            self.assertIn("overview", content, f"{filename} 缺少 overview 子命令补全")
            self.assertIn("_complete profiles", content, f"{filename} 缺少 profiles 动态补全")
            for required_opt in ("--interactive", "-i", "--tree", "--json"):
                self.assertIn(required_opt, content, f"{filename} 缺少 {required_opt} 选项补全")
            for removed_opt in ("--tui", "--plain"):
                self.assertNotIn(removed_opt, content, f"{filename} 仍残留已删除参数 {removed_opt}")

        if shutil.which("zsh"):
            zsh_check = subprocess.run(
                ["zsh", "-n", str(completions_dir / "boss.zsh")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(zsh_check.returncode, 0, zsh_check.stderr)

        if shutil.which("bash"):
            bash_check = subprocess.run(
                ["bash", "-n", str(completions_dir / "boss.bash")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(bash_check.returncode, 0, bash_check.stderr)


if __name__ == "__main__":
    unittest.main()
