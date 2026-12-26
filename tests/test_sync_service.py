#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import boss_sync_service as svc  # noqa: E402
import sync_skills  # noqa: E402


def _completed(
    returncode: int = 0, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class ScheduleParsingTests(unittest.TestCase):
    def test_parses_valid_daily_times(self) -> None:
        s1 = svc.parse_daily_time("09:00")
        self.assertEqual(s1.mode, "daily")
        self.assertEqual(s1.at, "09:00")
        self.assertEqual(s1.hour, 9)
        self.assertEqual(s1.minute, 0)
        self.assertEqual(s1.describe(), "每天 09:00")

        s2 = svc.parse_daily_time("23:59")
        self.assertEqual(s2.at, "23:59")
        self.assertEqual(s2.hour, 23)
        self.assertEqual(s2.minute, 59)

        s3 = svc.parse_daily_time("0:05")
        self.assertEqual(s3.at, "00:05")
        self.assertEqual(s3.hour, 0)
        self.assertEqual(s3.minute, 5)

        self.assertEqual(svc.ScheduleSpec.from_dict(s2.to_dict()), s2)

    def test_rejects_invalid_daily_times(self) -> None:
        for bad in ("24:00", "25:10", "12:60", "-1:00", "9:5", "09:00:00", "abc", ""):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "无效的时间格式"):
                    svc.parse_daily_time(bad)

    def test_parses_valid_intervals(self) -> None:
        h = svc.parse_interval("6h")
        self.assertEqual(h.mode, "interval")
        self.assertEqual(h.interval, "6h")
        self.assertEqual(h.interval_value, 6)
        self.assertEqual(h.interval_unit, "h")
        self.assertEqual(h.interval_seconds, 6 * 3600)
        self.assertEqual(h.describe(), "每 6 小时")

        m = svc.parse_interval("30M")
        self.assertEqual(m.interval, "30m")
        self.assertEqual(m.interval_value, 30)
        self.assertEqual(m.interval_unit, "m")
        self.assertEqual(m.interval_seconds, 1800)
        self.assertEqual(m.describe(), "每 30 分钟")

        self.assertEqual(svc.ScheduleSpec.from_dict(m.to_dict()), m)

    def test_rejects_invalid_intervals(self) -> None:
        for bad in ("0h", "0m", "-5m", "1.5h", "10s", "2d", "h", "abc", ""):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "无效的时间间隔"):
                    svc.parse_interval(bad)

    def test_rejects_mutually_exclusive_and_unknown_options(self) -> None:
        with self.assertRaisesRegex(ValueError, "不能同时指定"):
            svc._parse_schedule_and_scope_args(
                ["--at", "09:00", "--interval", "6h"],
                default_schedule_spec=svc.default_schedule(),
                default_scope="all",
            )
        with self.assertRaisesRegex(ValueError, "不能同时指定"):
            svc._parse_schedule_and_scope_args(
                ["--only-private", "--all"],
                default_schedule_spec=svc.default_schedule(),
                default_scope="all",
            )
        with self.assertRaisesRegex(ValueError, "未知选项"):
            svc._parse_schedule_and_scope_args(
                ["--bogus"],
                default_schedule_spec=svc.default_schedule(),
                default_scope="all",
            )


class MacOSLaunchdBackendTests(unittest.TestCase):
    def test_generates_valid_xml_plist_for_daily_and_interval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            home = Path(tmp) / "home"
            root.mkdir()
            home.mkdir()

            backend = svc.MacOSLaunchdBackend(
                root, home_dir=home, python_exe="/usr/local/bin/python3", uid=501
            )

            daily_plist = plistlib.loads(backend.render_plist(svc.parse_daily_time("08:30")))
            self.assertEqual(daily_plist["Label"], svc.MACOS_LABEL)
            self.assertEqual(
                daily_plist["ProgramArguments"],
                ["/usr/local/bin/python3", str((root / "bin" / "boss").resolve()), "service", "_run-job"],
            )
            self.assertEqual(daily_plist["WorkingDirectory"], str(root.resolve()))
            self.assertEqual(daily_plist["StartCalendarInterval"], {"Hour": 8, "Minute": 30})
            self.assertNotIn("StartInterval", daily_plist)
            self.assertTrue(daily_plist["StandardOutPath"].endswith("sync-service-launchd.log"))
            self.assertTrue(daily_plist["StandardErrorPath"].endswith("sync-service-launchd.log"))
            self.assertIn("/opt/homebrew/bin", daily_plist["EnvironmentVariables"]["PATH"])

            interval_plist = plistlib.loads(backend.render_plist(svc.parse_interval("6h")))
            self.assertEqual(interval_plist["StartInterval"], 21600)
            self.assertNotIn("StartCalendarInterval", interval_plist)

    def test_start_stop_status_uninstall_dispatch_launchctl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            home = Path(tmp) / "home"
            root.mkdir()
            home.mkdir()
            backend = svc.MacOSLaunchdBackend(
                root, home_dir=home, python_exe="/usr/bin/python3", uid=501
            )

            recorded: list[list[str]] = []

            def fake_run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                recorded.append(cmd)
                if cmd[:2] == ["launchctl", "bootout"] and len(recorded) == 1:
                    return _completed(3, stderr="Could not find service")
                return _completed(0, stdout="state = waiting")

            with (
                patch.object(svc.shutil, "which", return_value="/bin/launchctl"),
                patch.object(svc, "_run_cmd", side_effect=fake_run),
            ):
                backend.start(svc.parse_daily_time("09:00"))
                self.assertTrue(backend.plist_path.is_file())
                self.assertEqual(
                    recorded,
                    [
                        ["launchctl", "bootout", f"gui/501/{svc.MACOS_LABEL}"],
                        ["launchctl", "enable", f"gui/501/{svc.MACOS_LABEL}"],
                        ["launchctl", "bootstrap", "gui/501", str(backend.plist_path)],
                    ],
                )

                st = backend.status()
                self.assertTrue(st.installed)
                self.assertTrue(st.enabled)
                self.assertTrue(st.active)

                recorded.clear()
                self.assertTrue(backend.stop())
                self.assertEqual(
                    recorded,
                    [
                        ["launchctl", "bootout", f"gui/501/{svc.MACOS_LABEL}"],
                        ["launchctl", "disable", f"gui/501/{svc.MACOS_LABEL}"],
                    ],
                )

                recorded.clear()
                self.assertTrue(backend.uninstall())
                self.assertFalse(backend.plist_path.exists())
                self.assertEqual(
                    recorded,
                    [["launchctl", "bootout", f"gui/501/{svc.MACOS_LABEL}"]],
                )


class LinuxSystemdBackendTests(unittest.TestCase):
    def test_generates_service_and_timer_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "my skills"
            home = Path(tmp) / "home"
            root.mkdir()
            home.mkdir()
            backend = svc.LinuxSystemdBackend(
                root, home_dir=home, python_exe="/usr/bin/python3", xdg_config_home=""
            )

            service_text = backend.render_service_unit()
            self.assertIn("Type=oneshot", service_text)
            self.assertIn(f"WorkingDirectory={root.resolve()}", service_text)
            self.assertIn(f'"{(root / "bin" / "boss").resolve()}" service _run-job', service_text)

            daily_timer = backend.render_timer_unit(svc.parse_daily_time("09:00"))
            self.assertIn("OnCalendar=*-*-* 09:00:00", daily_timer)
            self.assertIn("Persistent=true", daily_timer)
            self.assertIn("Unit=boss-sync.service", daily_timer)

            interval_timer = backend.render_timer_unit(svc.parse_interval("30m"))
            self.assertIn("OnBootSec=5m", interval_timer)
            self.assertIn("OnUnitActiveSec=30m", interval_timer)
            self.assertIn("Persistent=true", interval_timer)

    def test_start_status_stop_uninstall_dispatch_systemctl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            home = Path(tmp) / "home"
            root.mkdir()
            home.mkdir()
            backend = svc.LinuxSystemdBackend(
                root, home_dir=home, python_exe="/usr/bin/python3", xdg_config_home=""
            )

            recorded: list[list[str]] = []

            def fake_run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                recorded.append(cmd)
                if "is-active" in cmd:
                    return _completed(0, stdout="active\n")
                if "is-enabled" in cmd:
                    return _completed(0, stdout="enabled\n")
                if "show" in cmd:
                    return _completed(0, stdout="Sun 2026-12-27 09:00:00 UTC\n")
                return _completed(0)

            with (
                patch.object(svc.shutil, "which", return_value="/usr/bin/systemctl"),
                patch.object(svc, "_run_cmd", side_effect=fake_run),
            ):
                backend.start(svc.parse_daily_time("09:00"))
                self.assertTrue(backend.service_path.is_file())
                self.assertTrue(backend.timer_path.is_file())
                self.assertEqual(
                    recorded,
                    [
                        ["systemctl", "--user", "daemon-reload"],
                        ["systemctl", "--user", "enable", "--now", "boss-sync.timer"],
                    ],
                )

                st = backend.status()
                self.assertTrue(st.installed)
                self.assertTrue(st.enabled)
                self.assertTrue(st.active)
                self.assertEqual(st.next_trigger, "Sun 2026-12-27 09:00:00 UTC")

                recorded.clear()
                self.assertTrue(backend.stop())
                self.assertEqual(
                    recorded,
                    [["systemctl", "--user", "disable", "--now", "boss-sync.timer"]],
                )

                recorded.clear()
                self.assertTrue(backend.uninstall())
                self.assertFalse(backend.service_path.exists())
                self.assertFalse(backend.timer_path.exists())
                self.assertEqual(
                    recorded,
                    [
                        ["systemctl", "--user", "disable", "--now", "boss-sync.timer"],
                        ["systemctl", "--user", "daemon-reload"],
                    ],
                )

    def test_graceful_error_and_rollback_when_no_systemd_user_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            home = Path(tmp) / "home"
            root.mkdir()
            home.mkdir()
            backend = svc.LinuxSystemdBackend(
                root, home_dir=home, python_exe="/usr/bin/python3", xdg_config_home=""
            )

            no_bus = _completed(1, stderr="Failed to connect to bus: No medium found\n")
            with (
                patch.object(svc.shutil, "which", return_value="/usr/bin/systemctl"),
                patch.object(svc, "_run_cmd", return_value=no_bus),
            ):
                with self.assertRaises(svc.ServiceBackendError) as ctx:
                    backend.start(svc.parse_daily_time("09:00"))
                self.assertIn("systemd --user 会话", str(ctx.exception))
                self.assertIn("XDG_RUNTIME_DIR", ctx.exception.hint or "")
                self.assertIn("boss service run", ctx.exception.hint or "")
                # 失败时应回滚，不残留脏 unit 文件
                self.assertFalse(backend.service_path.exists())
                self.assertFalse(backend.timer_path.exists())

                # status 不崩溃，返回友好降级信息
                st = backend.status()
                self.assertFalse(st.backend_available)
                self.assertEqual(st.status_label(), "环境不可用")
                self.assertIn("systemd --user 会话", st.backend_error or "")

            # systemctl 命令缺失时也给出友好报错
            with patch.object(svc.shutil, "which", return_value=None):
                st_missing = backend.status()
                self.assertFalse(st_missing.backend_available)
                self.assertIn("未安装 systemctl", st_missing.backend_error or "")


class WindowsTaskSchedulerBackendTests(unittest.TestCase):
    def test_prefers_pythonw_exe_when_present_and_falls_back_otherwise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            py_dir = Path(tmp) / "Python312"
            py_dir.mkdir()
            py_exe = py_dir / "python.exe"
            py_exe.write_text("", encoding="utf-8")

            # 无 pythonw.exe 时回退 python.exe
            self.assertEqual(svc.resolve_windows_python(str(py_exe)), str(py_exe.resolve()))

            # 存在同目录 pythonw.exe 时优先选用 pythonw.exe
            pyw_exe = py_dir / "pythonw.exe"
            pyw_exe.write_text("", encoding="utf-8")
            self.assertEqual(svc.resolve_windows_python(str(py_exe)), str(pyw_exe.resolve()))

    def test_generates_utf16_task_xml_with_catchup_and_battery_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            py_dir = Path(tmp) / "Python312"
            root.mkdir()
            py_dir.mkdir()
            py_exe = py_dir / "python.exe"
            pyw_exe = py_dir / "pythonw.exe"
            py_exe.write_text("", encoding="utf-8")
            pyw_exe.write_text("", encoding="utf-8")

            backend = svc.WindowsTaskSchedulerBackend(root, python_exe=str(py_exe))

            # Daily schedule XML
            daily_bytes = backend.render_task_xml_bytes(
                svc.parse_daily_time("09:00"),
                start_boundary="2026-12-26T09:00:00",
            )
            self.assertTrue(daily_bytes.startswith(b"\xff\xfe") or daily_bytes.startswith(b"\xfe\xff"))
            daily_text = daily_bytes.decode("utf-16")
            self.assertIn('encoding="UTF-16"', daily_text)

            ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
            tree = ET.fromstring(daily_text)
            self.assertEqual(tree.findtext(".//t:StartWhenAvailable", namespaces=ns), "true")
            self.assertEqual(tree.findtext(".//t:DisallowStartIfOnBatteries", namespaces=ns), "false")
            self.assertEqual(tree.findtext(".//t:StopIfGoingOnBatteries", namespaces=ns), "false")
            self.assertEqual(tree.findtext(".//t:RunLevel", namespaces=ns), "LeastPrivilege")
            self.assertEqual(
                tree.findtext(".//t:CalendarTrigger/t:StartBoundary", namespaces=ns),
                "2026-12-26T09:00:00",
            )
            self.assertEqual(
                tree.findtext(".//t:CalendarTrigger/t:ScheduleByDay/t:DaysInterval", namespaces=ns),
                "1",
            )
            self.assertEqual(tree.findtext(".//t:Exec/t:Command", namespaces=ns), str(pyw_exe.resolve()))
            self.assertEqual(
                tree.findtext(".//t:Exec/t:Arguments", namespaces=ns),
                f'"{(root / "bin" / "boss").resolve()}" service _run-job',
            )
            self.assertEqual(
                tree.findtext(".//t:Exec/t:WorkingDirectory", namespaces=ns),
                str(root.resolve()),
            )

            # Interval schedule XML
            interval_text = backend.render_task_xml_bytes(
                svc.parse_interval("6h"),
                start_boundary="2026-12-26T10:00:00",
            ).decode("utf-16")
            interval_tree = ET.fromstring(interval_text)
            self.assertEqual(
                interval_tree.findtext(".//t:TimeTrigger/t:Repetition/t:Interval", namespaces=ns),
                "PT6H",
            )

            minute_text = backend.render_task_xml_bytes(
                svc.parse_interval("30m"),
                start_boundary="2026-12-26T10:00:00",
            ).decode("utf-16")
            minute_tree = ET.fromstring(minute_text)
            self.assertEqual(
                minute_tree.findtext(".//t:TimeTrigger/t:Repetition/t:Interval", namespaces=ns),
                "PT30M",
            )

    def test_start_stop_uninstall_and_locale_status_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            root.mkdir()
            backend = svc.WindowsTaskSchedulerBackend(root, python_exe=sys.executable)

            recorded: list[list[str]] = []

            def fake_run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                recorded.append(cmd)
                return _completed(0)

            with (
                patch.object(svc.shutil, "which", return_value="C:\\Windows\\System32\\schtasks.exe"),
                patch.object(svc, "_run_cmd", side_effect=fake_run),
            ):
                backend.start(svc.parse_daily_time("09:00"))
                self.assertTrue(backend.task_xml_path.is_file())
                self.assertEqual(
                    recorded,
                    [
                        [
                            "schtasks",
                            "/Create",
                            "/F",
                            "/TN",
                            "BossSkillSync",
                            "/XML",
                            str(backend.task_xml_path),
                        ]
                    ],
                )

                recorded.clear()
                self.assertTrue(backend.stop())
                self.assertEqual(
                    recorded,
                    [["schtasks", "/Change", "/TN", "BossSkillSync", "/DISABLE"]],
                )

                recorded.clear()
                self.assertTrue(backend.uninstall())
                self.assertFalse(backend.task_xml_path.exists())
                self.assertEqual(
                    recorded,
                    [["schtasks", "/Delete", "/F", "/TN", "BossSkillSync"]],
                )

        # English schtasks /Query /FO LIST /V
        en_ready = (
            "TaskName:                             \\BossSkillSync\n"
            "Next Run Time:                        12/27/2026 9:00:00 AM\n"
            "Status:                               Ready\n"
            "Scheduled Task State:                 Enabled\n"
        )
        self.assertEqual(
            svc.WindowsTaskSchedulerBackend.parse_query_output(en_ready),
            (True, True, "12/27/2026 9:00:00 AM"),
        )

        # Chinese schtasks /Query /FO LIST /V (Disabled)
        zh_disabled = (
            "任务名:        \\BossSkillSync\n"
            "下次运行时间:  已禁用\n"
            "状态:          已禁用\n"
            "计划任务状态:  已禁用\n"
        )
        self.assertEqual(
            svc.WindowsTaskSchedulerBackend.parse_query_output(zh_disabled),
            (False, False, None),
        )


class JobRunnerAndCliTests(unittest.TestCase):
    def _create_fake_repo(self, root: Path, script_body: str) -> None:
        (root / "bin").mkdir(parents=True, exist_ok=True)
        (root / "bin" / "sync_skills.py").write_text(script_body, encoding="utf-8")

    def test_build_job_env_augments_path_without_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            home = Path(tmp) / "home"
            env = svc.build_job_env(
                root,
                base_env={"PATH": "/custom/bin:/usr/bin"},
                is_windows=False,
                home_dir=home,
            )
            entries = env["PATH"].split(":")
            self.assertEqual(entries[0], "/custom/bin")
            self.assertIn(str(root / ".runtime" / "bin"), entries)
            self.assertIn(str(home / ".local" / "bin"), entries)
            self.assertIn("/opt/homebrew/bin", entries)
            self.assertIn("/usr/local/bin", entries)
            self.assertEqual(entries.count("/usr/bin"), 1)
            self.assertEqual(env["PYTHONIOENCODING"], "utf-8")

    def test_run_job_logs_writes_state_and_passes_only_private(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._create_fake_repo(
                root,
                "import sys\n"
                "print('ARGS=' + ' '.join(sys.argv[1:]))\n"
                "print('📦 Profile: private')\n"
                "print('本次变更 1 项')\n",
            )
            paths = svc.ServicePaths(root)
            svc.save_service_config(
                paths,
                schedule=svc.parse_daily_time("09:00"),
                scope="only-private",
                platform_key="linux",
            )

            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                code = svc.run_sync_job(root, trigger="manual", echo=True)

            self.assertEqual(code, 0)
            self.assertIn("ARGS=--only-private", out_buf.getvalue())
            log_text = paths.log_file.read_text(encoding="utf-8")
            self.assertIn("开始执行同步任务 (scope=only-private, trigger=manual)", log_text)
            self.assertIn("ARGS=--only-private", log_text)
            self.assertIn("status=ok, exitCode=0", log_text)

            state = svc.load_last_run_state(paths)
            self.assertIsNotNone(state)
            assert state is not None
            self.assertEqual(state["status"], "ok")
            self.assertEqual(state["exitCode"], 0)
            self.assertEqual(state["scope"], "only-private")
            self.assertIn("本次变更 1 项", state["summary"])
            self.assertIn("startedAt", state)
            self.assertIn("finishedAt", state)
            self.assertIsInstance(state["durationSec"], float)

    def test_run_job_records_failure_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._create_fake_repo(
                root,
                "import sys\nprint('❌ 网络超时', file=sys.stderr)\nsys.exit(2)\n",
            )
            paths = svc.ServicePaths(root)
            code = svc.run_sync_job(root, scope="all", trigger="scheduled", echo=False)
            self.assertEqual(code, 2)
            state = svc.load_last_run_state(paths)
            assert state is not None
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["exitCode"], 2)
            self.assertIn("网络超时", state["summary"])

    def test_concurrency_lock_prevents_overlapping_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            marker = root / "executed.txt"
            self._create_fake_repo(
                root,
                f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n",
            )
            paths = svc.ServicePaths(root)

            with svc.acquire_job_lock(paths.lock_file) as acquired:
                self.assertTrue(acquired)
                out_buf = io.StringIO()
                with contextlib.redirect_stdout(out_buf):
                    code = svc.run_sync_job(root, trigger="manual", echo=True)
                self.assertEqual(code, 0)
                self.assertFalse(marker.exists())
                self.assertIn("正在运行", out_buf.getvalue())

            # 释放锁后可正常执行
            self.assertEqual(svc.run_sync_job(root, trigger="scheduled", echo=False), 0)
            self.assertTrue(marker.exists())

    def test_log_rotation_moves_oversized_log_to_dot_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._create_fake_repo(root, "print('fresh line')\n")
            paths = svc.ServicePaths(root)
            paths.logs_dir.mkdir(parents=True, exist_ok=True)
            paths.log_file.write_text("X" * 200 + "\n", encoding="utf-8")

            code = svc.run_sync_job(root, trigger="scheduled", echo=False, max_log_bytes=100)
            self.assertEqual(code, 0)
            backup = paths.log_file.with_name(paths.log_file.name + ".1")
            self.assertTrue(backup.is_file())
            self.assertIn("XXX", backup.read_text(encoding="utf-8"))
            new_log = paths.log_file.read_text(encoding="utf-8")
            self.assertIn("fresh line", new_log)
            self.assertNotIn("XXX", new_log)

    def test_logs_and_status_json_and_restart_flow(self) -> None:
        class StubBackend(svc.ServiceBackend):
            platform_key = "macos"
            backend_name = "macOS launchd (LaunchAgent)"

            def __init__(self, repo_root: Path) -> None:
                super().__init__(repo_root)
                self.started_schedules: list[svc.ScheduleSpec] = []
                self.installed_flag = False
                self.enabled_flag = False

            def config_paths(self) -> list[str]:
                return ["/tmp/com.shenqingchuan.boss.sync.plist"]

            def start(self, schedule: svc.ScheduleSpec) -> None:
                self.started_schedules.append(schedule)
                self.installed_flag = True
                self.enabled_flag = True

            def stop(self) -> bool:
                was = self.installed_flag
                self.enabled_flag = False
                return was

            def uninstall(self) -> bool:
                was = self.installed_flag
                self.installed_flag = False
                self.enabled_flag = False
                return was

            def status(self) -> svc.BackendStatus:
                return svc.BackendStatus(
                    platform_key=self.platform_key,
                    backend_name=self.backend_name,
                    installed=self.installed_flag,
                    enabled=self.enabled_flag,
                    active=self.enabled_flag,
                    config_paths=self.config_paths(),
                )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._create_fake_repo(root, "print('line1')\nprint('line2')\nprint('line3')\n")
            backend = StubBackend(root)

            # 日志不存在时友好提示
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(svc.cmd_service(["logs"], repo_root=root, backend=backend), 0)
            self.assertIn("尚未生成同步日志", buf.getvalue())

            # start 默认 --at 09:00 --all
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(svc.cmd_service(["start"], repo_root=root, backend=backend), 0)
            self.assertIn("每天 09:00", buf.getvalue())
            self.assertEqual(backend.started_schedules[-1].at, "09:00")

            # restart 保留原时间，只改 scope
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(
                    svc.cmd_service(["restart", "--only-private"], repo_root=root, backend=backend), 0
                )
            self.assertEqual(backend.started_schedules[-1].at, "09:00")
            saved = svc.load_service_config(svc.ServicePaths(root))
            assert saved is not None
            self.assertEqual(saved["scope"], "only-private")

            # run 执行一次
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(svc.cmd_service(["run"], repo_root=root, backend=backend), 0)

            # logs -n 2 只输出最后 2 行
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(svc.cmd_service(["logs", "-n", "2"], repo_root=root, backend=backend), 0)
            self.assertEqual(len(buf.getvalue().splitlines()), 2)

            # status --json 输出结构化数据
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(svc.cmd_service(["status", "--json"], repo_root=root, backend=backend), 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["platform"], "macos")
            self.assertTrue(data["installed"])
            self.assertTrue(data["active"])
            self.assertEqual(data["scope"], "only-private")
            self.assertEqual(data["schedule"]["at"], "09:00")
            self.assertEqual(data["lastRun"]["status"], "ok")

            # stop & uninstall
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(svc.cmd_service(["stop"], repo_root=root, backend=backend), 0)
                self.assertFalse(backend.enabled_flag)
                self.assertEqual(svc.cmd_service(["uninstall"], repo_root=root, backend=backend), 0)
            self.assertFalse(svc.ServicePaths(root).config_file.exists())


class SyncSkillsOnlyPrivateTests(unittest.TestCase):
    def test_sync_skills_only_private_skips_default_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "config.json").write_text(json.dumps({"activeProfiles": []}), encoding="utf-8")
            buf = io.StringIO()
            with (
                patch.object(sync_skills, "REPO_ROOT", root),
                patch.object(sync_skills, "sync_profile") as mock_sync,
                patch.object(sys, "argv", ["sync_skills.py", "--only-private"]),
                contextlib.redirect_stdout(buf),
            ):
                code = sync_skills.main()
            self.assertEqual(code, 0)
            mock_sync.assert_not_called()
            self.assertIn("未启用任何私有 Profile", buf.getvalue())


class CliAndCompletionsIntegrationTests(unittest.TestCase):
    def _run_boss(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(REPO_ROOT / "bin" / "boss"), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_boss_help_and_service_help_and_status(self) -> None:
        root_help = self._run_boss("--help")
        self.assertEqual(root_help.returncode, 0, root_help.stderr)
        self.assertIn("service", root_help.stdout)

        svc_help = self._run_boss("service", "--help")
        self.assertEqual(svc_help.returncode, 0, svc_help.stderr)
        for sub in ("start", "stop", "restart", "status", "run", "logs", "uninstall"):
            self.assertIn(sub, svc_help.stdout)
        self.assertNotIn("_run-job", svc_help.stdout)

        # status --json 在任何环境（含无 systemd 沙盒）都必须干净返回有效 JSON
        status_json = self._run_boss("service", "status", "--json")
        self.assertEqual(status_json.returncode, 0, status_json.stderr)
        payload = json.loads(status_json.stdout)
        self.assertIn("backend", payload)
        self.assertIn("statusLabel", payload)

    def test_shell_completions_include_service_and_valid_syntax(self) -> None:
        completions_dir = REPO_ROOT / "completions"
        for filename in ("boss.bash", "boss.zsh", "boss.ps1"):
            content = (completions_dir / filename).read_text(encoding="utf-8")
            self.assertIn("service", content, f"{filename} 缺少 service 命令补全")
            for token in (
                "start",
                "stop",
                "restart",
                "status",
                "run",
                "logs",
                "uninstall",
                "--at",
                "--interval",
                "--only-private",
                "--json",
            ):
                self.assertIn(token, content, f"{filename} 缺少 {token} 补全")

        if shutil.which("bash"):
            res = subprocess.run(
                ["bash", "-n", str(completions_dir / "boss.bash")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)

        if shutil.which("zsh"):
            res = subprocess.run(
                ["zsh", "-n", str(completions_dir / "boss.zsh")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
