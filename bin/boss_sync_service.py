#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Boss 跨平台系统级用户态后台定时同步服务。

支持以下用户态后台调度后端（全程无需 sudo / 管理员权限）：
- macOS: launchd LaunchAgent（~/Library/LaunchAgents/com.shenqingchuan.boss.sync.plist）
- Linux: systemd --user（~/.config/systemd/user/boss-sync.{service,timer}）
- Windows: Task Scheduler（schtasks + UTF-16 Task XML，支持休眠补跑与电池运行）
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import time
from typing import Iterator
from xml.sax.saxutils import escape as xml_escape

BIN_DIR = Path(__file__).resolve().parent
ROOT_DIR = BIN_DIR.parent

DEFAULT_DAILY_AT = "09:00"
DEFAULT_SCOPE = "all"
DEFAULT_LOG_LINES = 50
LOG_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB

MACOS_LABEL = "com.shenqingchuan.boss.sync"
LINUX_SERVICE_NAME = "boss-sync.service"
LINUX_TIMER_NAME = "boss-sync.timer"
WINDOWS_TASK_NAME = "BossSkillSync"

SCOPE_LABELS = {
    "all": "全部已启用 Profile（默认 + 私有 Profile）",
    "only-private": "仅已启用的私有 Profile",
}

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_INTERVAL_RE = re.compile(r"^([1-9]\d*)([hmHM])$")

_SYSTEMD_NO_SESSION_PATTERNS = (
    "failed to connect to bus",
    "failed to connect to user scope bus",
    "system has not been booted with systemd",
    "no medium found",
    "dbus_session_bus_address",
    "xdg_runtime_dir",
    "cannot connect to user bus",
    "failed to get d-bus connection",
    "transport endpoint is not connected",
    "connection refused",
)


class ServiceBackendError(RuntimeError):
    """平台服务后端执行失败时抛出的友好异常。"""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class ServicePaths:
    """本机后台同步服务使用的 .local 路径集合。"""

    repo_root: Path

    @property
    def local_dir(self) -> Path:
        return self.repo_root / ".local"

    @property
    def config_file(self) -> Path:
        return self.local_dir / "sync-service.json"

    @property
    def state_file(self) -> Path:
        return self.local_dir / "sync-service-state.json"

    @property
    def lock_file(self) -> Path:
        return self.local_dir / "sync-service.lock"

    @property
    def logs_dir(self) -> Path:
        return self.local_dir / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / "sync-service.log"

    @property
    def launchd_log_file(self) -> Path:
        return self.logs_dir / "sync-service-launchd.log"

    @property
    def windows_task_xml(self) -> Path:
        return self.local_dir / "sync-service-task.xml"


@dataclass(frozen=True)
class ScheduleSpec:
    """定时调度规则（每日固定时间点或按固定时间间隔）。"""

    mode: str  # "daily" | "interval"
    at: str | None = None
    hour: int | None = None
    minute: int | None = None
    interval: str | None = None
    interval_value: int | None = None
    interval_unit: str | None = None  # "h" | "m"
    interval_seconds: int | None = None

    def describe(self) -> str:
        if self.mode == "daily" and self.at:
            return f"每天 {self.at}"
        if self.mode == "interval" and self.interval_value and self.interval_unit:
            unit_label = "小时" if self.interval_unit == "h" else "分钟"
            return f"每 {self.interval_value} {unit_label}"
        return "未知调度规则"

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "at": self.at,
            "hour": self.hour,
            "minute": self.minute,
            "interval": self.interval,
            "intervalValue": self.interval_value,
            "intervalUnit": self.interval_unit,
            "intervalSeconds": self.interval_seconds,
            "description": self.describe(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ScheduleSpec:
        mode = data.get("mode")
        if mode == "daily":
            at = data.get("at")
            if isinstance(at, str):
                return parse_daily_time(at)
        elif mode == "interval":
            interval = data.get("interval")
            if isinstance(interval, str):
                return parse_interval(interval)
        raise ValueError(f"无效的调度配置：{data!r}")


@dataclass
class BackendStatus:
    """系统级后台服务实时状态快照。"""

    platform_key: str
    backend_name: str
    installed: bool
    enabled: bool
    active: bool
    backend_available: bool = True
    backend_error: str | None = None
    backend_hint: str | None = None
    config_paths: list[str] = field(default_factory=list)
    next_trigger: str | None = None
    detail: str | None = None

    def status_label(self) -> str:
        if not self.backend_available:
            return "环境不可用"
        if self.installed and (self.active or self.enabled):
            return "运行中（已启用）"
        if self.installed:
            return "已安装（已停用）"
        return "未安装"


def parse_daily_time(value: str) -> ScheduleSpec:
    """解析 --at HH:MM（24 小时制 00:00~23:59）。"""
    cleaned = value.strip()
    match = _TIME_RE.fullmatch(cleaned)
    if not match:
        raise ValueError(
            f"无效的时间格式：{value!r}（请使用 24 小时制 HH:MM，例如 09:00 或 23:59）"
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    normalized = f"{hour:02d}:{minute:02d}"
    return ScheduleSpec(mode="daily", at=normalized, hour=hour, minute=minute)


def parse_interval(value: str) -> ScheduleSpec:
    """解析 --interval <Nh|Nm>（正整数小时或分钟，如 6h、30m）。"""
    cleaned = value.strip()
    match = _INTERVAL_RE.fullmatch(cleaned)
    if not match:
        raise ValueError(
            f"无效的时间间隔：{value!r}（请使用正整数 + h/m，例如 6h、30m）"
        )
    amount = int(match.group(1))
    unit = match.group(2).lower()
    seconds = amount * (3600 if unit == "h" else 60)
    return ScheduleSpec(
        mode="interval",
        interval=f"{amount}{unit}",
        interval_value=amount,
        interval_unit=unit,
        interval_seconds=seconds,
    )


def default_schedule() -> ScheduleSpec:
    return parse_daily_time(DEFAULT_DAILY_AT)


def resolve_python_executable(python_exe: str | None = None) -> str:
    """返回当前 Python 解释器的绝对路径（保留 venv/shim 路径不做 symlink 穿透）。"""
    return os.path.abspath(python_exe or sys.executable)


def resolve_windows_python(python_exe: str | None = None) -> str:
    """Windows 上优先选用同目录的 pythonw.exe，避免定时执行时闪烁黑窗。"""
    exe = resolve_python_executable(python_exe)
    exe_path = Path(exe)
    if exe_path.name.lower() == "pythonw.exe":
        return str(exe_path)
    candidate = exe_path.with_name("pythonw.exe")
    if candidate.is_file():
        return str(candidate)
    return str(exe_path)


def build_job_env(
    repo_root: Path,
    base_env: dict[str, str] | None = None,
    *,
    is_windows: bool | None = None,
    home_dir: Path | None = None,
) -> dict[str, str]:
    """补全后台任务执行时的 PATH 与编码环境变量，避免 launchd/systemd 找不到 git 等工具。"""
    env = dict(os.environ if base_env is None else base_env)
    windows = sys.platform.startswith("win") if is_windows is None else is_windows
    home = home_dir if home_dir is not None else Path.home()
    sep = ";" if windows else ":"

    existing_raw = env.get("PATH", "")
    existing_entries = [item for item in existing_raw.split(sep) if item]

    if windows:
        system_root = env.get("SystemRoot") or r"C:\Windows"
        extras = [
            str(repo_root / ".runtime" / "bin"),
            str(home / ".local" / "bin"),
            r"C:\Program Files\Git\cmd",
            r"C:\Program Files\Git\bin",
            os.path.join(system_root, "System32"),
        ]
    else:
        extras = [
            str(repo_root / ".runtime" / "bin"),
            str(home / ".local" / "bin"),
            "/opt/homebrew/bin",
            "/opt/homebrew/sbin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ]

    merged: list[str] = []
    seen: set[str] = set()
    for entry in [*existing_entries, *extras]:
        key = entry.lower() if windows else entry
        if key not in seen:
            seen.add(key)
            merged.append(entry)

    env["PATH"] = sep.join(merged)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def _read_json_dict(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def load_service_config(paths: ServicePaths) -> dict | None:
    return _read_json_dict(paths.config_file)


def save_service_config(
    paths: ServicePaths,
    *,
    schedule: ScheduleSpec,
    scope: str,
    platform_key: str,
) -> dict:
    payload = {
        "version": 1,
        "schedule": schedule.to_dict(),
        "scope": scope,
        "platform": platform_key,
        "repoRoot": str(paths.repo_root.resolve()),
        "updatedAt": _iso_now(),
    }
    _atomic_write_json(paths.config_file, payload)
    return payload


def load_last_run_state(paths: ServicePaths) -> dict | None:
    return _read_json_dict(paths.state_file)


def save_last_run_state(paths: ServicePaths, state: dict) -> None:
    _atomic_write_json(paths.state_file, state)


def _iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _log_timestamp() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


def rotate_log_if_needed(log_file: Path, max_bytes: int = LOG_MAX_BYTES) -> bool:
    """日志超过上限时轮转为 .1 备份（覆盖旧备份），防止无限增长。"""
    try:
        if log_file.is_file() and log_file.stat().st_size >= max_bytes:
            backup = log_file.with_name(log_file.name + ".1")
            os.replace(log_file, backup)
            return True
    except OSError:
        return False
    return False


@contextlib.contextmanager
def acquire_job_lock(lock_file: Path) -> Iterator[bool]:
    """非阻塞文件锁，防止后台定时任务与手动执行重叠。"""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with lock_file.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                yield False
                return
            try:
                yield True
            finally:
                handle.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                yield False
                return
            try:
                yield True
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def summarize_output(lines: list[str], max_lines: int = 5) -> str:
    """提取同步输出最后几行非空关键摘要。"""
    non_empty = [line.strip() for line in lines if line.strip()]
    if not non_empty:
        return ""
    return "\n".join(non_empty[-max_lines:])


def _append_log_line(log_file: Path, text: str) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(f"[{_log_timestamp()}] {text}\n")


def run_sync_job(
    repo_root: Path,
    *,
    scope: str | None = None,
    trigger: str = "scheduled",
    echo: bool = False,
    max_log_bytes: int = LOG_MAX_BYTES,
    python_exe: str | None = None,
) -> int:
    """执行一次完整的技能同步并记录日志与状态文件。"""
    repo_root = repo_root.resolve()
    paths = ServicePaths(repo_root)

    effective_scope = scope
    if effective_scope is None:
        saved = load_service_config(paths)
        saved_scope = saved.get("scope") if saved else None
        effective_scope = saved_scope if saved_scope in SCOPE_LABELS else DEFAULT_SCOPE

    with acquire_job_lock(paths.lock_file) as acquired:
        if not acquired:
            msg = "⏳ 检测到另一个同步任务正在运行，已跳过本次重复执行。"
            _append_log_line(paths.log_file, msg)
            if echo:
                print(msg)
            return 0

        paths.logs_dir.mkdir(parents=True, exist_ok=True)
        rotate_log_if_needed(paths.log_file, max_bytes=max_log_bytes)

        sync_script = repo_root / "bin" / "sync_skills.py"
        if not sync_script.is_file():
            err_msg = f"❌ 找不到同步脚本：{sync_script}"
            _append_log_line(paths.log_file, err_msg)
            if echo:
                print(err_msg, file=sys.stderr)
            now = _iso_now()
            save_last_run_state(
                paths,
                {
                    "version": 1,
                    "startedAt": now,
                    "finishedAt": now,
                    "durationSec": 0.0,
                    "exitCode": 1,
                    "status": "failed",
                    "scope": effective_scope,
                    "trigger": trigger,
                    "summary": err_msg,
                },
            )
            return 1

        cmd = [resolve_python_executable(python_exe), str(sync_script)]
        if effective_scope == "only-private":
            cmd.append("--only-private")

        env = build_job_env(repo_root)
        started_iso = _iso_now()
        started_mono = time.monotonic()
        output_lines: list[str] = []

        header = f"=== 开始执行同步任务 (scope={effective_scope}, trigger={trigger}) ==="
        if echo:
            print(f"🔄 正在执行同步任务（范围：{SCOPE_LABELS.get(effective_scope, effective_scope)}）...")

        with paths.log_file.open("a", encoding="utf-8") as log_fh:
            log_fh.write(f"[{_log_timestamp()}] {header}\n")
            log_fh.flush()

            try:
                with subprocess.Popen(
                    cmd,
                    cwd=str(repo_root),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                ) as proc:
                    assert proc.stdout is not None
                    for raw_line in proc.stdout:
                        line = raw_line.rstrip("\r\n")
                        output_lines.append(line)
                        log_fh.write(f"[{_log_timestamp()}] {line}\n")
                        log_fh.flush()
                        if echo:
                            print(line)
                    exit_code = proc.wait()
            except OSError as exc:
                err_line = f"❌ 启动同步进程失败：{exc}"
                output_lines.append(err_line)
                log_fh.write(f"[{_log_timestamp()}] {err_line}\n")
                if echo:
                    print(err_line, file=sys.stderr)
                exit_code = 1

            duration = round(max(0.0, time.monotonic() - started_mono), 2)
            finished_iso = _iso_now()
            status = "ok" if exit_code == 0 else "failed"
            footer = (
                f"=== 同步任务结束 (status={status}, exitCode={exit_code}, "
                f"duration={duration:.2f}s) ==="
            )
            log_fh.write(f"[{_log_timestamp()}] {footer}\n")
            log_fh.flush()

        save_last_run_state(
            paths,
            {
                "version": 1,
                "startedAt": started_iso,
                "finishedAt": finished_iso,
                "durationSec": duration,
                "exitCode": exit_code,
                "status": status,
                "scope": effective_scope,
                "trigger": trigger,
                "summary": summarize_output(output_lines),
            },
        )

        if echo:
            if exit_code == 0:
                print(f"✓ 同步完成（耗时 {duration:.2f}s），日志已写入 {paths.log_file}")
            else:
                print(
                    f"❌ 同步失败（退出码 {exit_code}，耗时 {duration:.2f}s），"
                    f"详情请查看 {paths.log_file}",
                    file=sys.stderr,
                )
        return exit_code


def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _systemd_quote(value: str) -> str:
    """对 systemd ExecStart 中的单个参数进行安全转义。"""
    if not value or any(ch in value for ch in ' \t\n\r"\'\\'):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


class ServiceBackend:
    """跨平台用户态定时服务后端基类。"""

    platform_key: str = "unknown"
    backend_name: str = "Unknown"

    def __init__(
        self,
        repo_root: Path,
        *,
        home_dir: Path | None = None,
        python_exe: str | None = None,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.paths = ServicePaths(self.repo_root)
        self.home_dir = home_dir if home_dir is not None else Path.home()
        self.python_exe = resolve_python_executable(python_exe)
        self.boss_cli = (self.repo_root / "bin" / "boss").resolve()

    def config_paths(self) -> list[str]:
        return []

    def start(self, schedule: ScheduleSpec) -> None:
        raise NotImplementedError

    def stop(self) -> bool:
        """停止并停用服务；返回此前是否处于已安装/启用状态。"""
        raise NotImplementedError

    def uninstall(self) -> bool:
        """停止并删除系统服务配置；返回是否实际清理了配置。"""
        raise NotImplementedError

    def status(self) -> BackendStatus:
        raise NotImplementedError


class MacOSLaunchdBackend(ServiceBackend):
    """macOS launchd LaunchAgent 用户态后端。"""

    platform_key = "macos"
    backend_name = "macOS launchd (LaunchAgent)"

    def __init__(
        self,
        repo_root: Path,
        *,
        home_dir: Path | None = None,
        python_exe: str | None = None,
        uid: int | None = None,
    ) -> None:
        super().__init__(repo_root, home_dir=home_dir, python_exe=python_exe)
        self._uid = uid
        self.label = MACOS_LABEL

    @property
    def uid(self) -> int:
        if self._uid is not None:
            return self._uid
        getuid = getattr(os, "getuid", None)
        return int(getuid()) if callable(getuid) else 501

    @property
    def domain_target(self) -> str:
        return f"gui/{self.uid}"

    @property
    def service_target(self) -> str:
        return f"{self.domain_target}/{self.label}"

    @property
    def plist_path(self) -> Path:
        return self.home_dir / "Library" / "LaunchAgents" / f"{self.label}.plist"

    def config_paths(self) -> list[str]:
        return [str(self.plist_path)]

    def build_plist_dict(self, schedule: ScheduleSpec) -> dict:
        env = build_job_env(self.repo_root, is_windows=False, home_dir=self.home_dir)
        data: dict = {
            "Label": self.label,
            "ProgramArguments": [
                self.python_exe,
                str(self.boss_cli),
                "service",
                "_run-job",
            ],
            "WorkingDirectory": str(self.repo_root),
            "StandardOutPath": str(self.paths.launchd_log_file),
            "StandardErrorPath": str(self.paths.launchd_log_file),
            "EnvironmentVariables": {
                "PATH": env["PATH"],
                "PYTHONIOENCODING": "utf-8",
            },
        }
        if schedule.mode == "daily":
            data["StartCalendarInterval"] = {
                "Hour": schedule.hour,
                "Minute": schedule.minute,
            }
        else:
            data["StartInterval"] = schedule.interval_seconds
        return data

    def render_plist(self, schedule: ScheduleSpec) -> bytes:
        return plistlib.dumps(self.build_plist_dict(schedule), fmt=plistlib.FMT_XML, sort_keys=True)

    def _ensure_launchctl(self) -> None:
        if shutil.which("launchctl") is None:
            raise ServiceBackendError(
                "未找到 launchctl 命令，无法管理 macOS LaunchAgent。",
                hint="请确认在 macOS 用户登录会话中运行；当前仍可执行 boss service run 手动同步。",
            )

    def start(self, schedule: ScheduleSpec) -> None:
        self._ensure_launchctl()
        self.plist_path.parent.mkdir(parents=True, exist_ok=True)
        self.paths.logs_dir.mkdir(parents=True, exist_ok=True)
        self.plist_path.write_bytes(self.render_plist(schedule))

        # 先卸载旧配置（未加载时忽略报错），再重新启用并 bootstrap
        _run_cmd(["launchctl", "bootout", self.service_target])
        _run_cmd(["launchctl", "enable", self.service_target])
        res = _run_cmd(["launchctl", "bootstrap", self.domain_target, str(self.plist_path)])
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()
            raise ServiceBackendError(
                f"启动 macOS LaunchAgent 失败：{detail or f'退出码 {res.returncode}'}",
                hint=(
                    f"请确认当前处于 macOS GUI 用户会话（{self.domain_target}），"
                    "必要时可先执行 boss service uninstall 再重新启动。"
                ),
            )

    def stop(self) -> bool:
        self._ensure_launchctl()
        was_present = self.plist_path.is_file()
        res = _run_cmd(["launchctl", "bootout", self.service_target])
        _run_cmd(["launchctl", "disable", self.service_target])
        return was_present or res.returncode == 0

    def uninstall(self) -> bool:
        removed = False
        if shutil.which("launchctl") is not None:
            res = _run_cmd(["launchctl", "bootout", self.service_target])
            if res.returncode == 0:
                removed = True
        if self.plist_path.exists():
            self.plist_path.unlink()
            removed = True
        return removed

    def status(self) -> BackendStatus:
        installed = self.plist_path.is_file()
        if shutil.which("launchctl") is None:
            return BackendStatus(
                platform_key=self.platform_key,
                backend_name=self.backend_name,
                installed=installed,
                enabled=False,
                active=False,
                backend_available=False,
                backend_error="未找到 launchctl 命令。",
                backend_hint="请确认在 macOS 环境中运行。",
                config_paths=self.config_paths(),
            )

        res = _run_cmd(["launchctl", "print", self.service_target])
        loaded = res.returncode == 0
        return BackendStatus(
            platform_key=self.platform_key,
            backend_name=self.backend_name,
            installed=installed or loaded,
            enabled=loaded,
            active=loaded,
            backend_available=True,
            config_paths=self.config_paths(),
            detail=f"LaunchAgent: {self.service_target}",
        )


class LinuxSystemdBackend(ServiceBackend):
    """Linux systemd --user Timer + Service 用户态后端。"""

    platform_key = "linux"
    backend_name = "Linux systemd --user"

    def __init__(
        self,
        repo_root: Path,
        *,
        home_dir: Path | None = None,
        python_exe: str | None = None,
        xdg_config_home: str | None = None,
    ) -> None:
        super().__init__(repo_root, home_dir=home_dir, python_exe=python_exe)
        self._xdg_config_home = xdg_config_home

    @property
    def unit_dir(self) -> Path:
        xdg = (
            self._xdg_config_home
            if self._xdg_config_home is not None
            else os.environ.get("XDG_CONFIG_HOME")
        )
        base = Path(xdg) if xdg else (self.home_dir / ".config")
        return base / "systemd" / "user"

    @property
    def service_path(self) -> Path:
        return self.unit_dir / LINUX_SERVICE_NAME

    @property
    def timer_path(self) -> Path:
        return self.unit_dir / LINUX_TIMER_NAME

    def config_paths(self) -> list[str]:
        return [str(self.service_path), str(self.timer_path)]

    def render_service_unit(self) -> str:
        exec_start = " ".join(
            [
                _systemd_quote(self.python_exe),
                _systemd_quote(str(self.boss_cli)),
                "service",
                "_run-job",
            ]
        )
        return (
            "[Unit]\n"
            "Description=Boss Agent Skills Auto Sync Service\n"
            "After=network-online.target\n"
            "\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"WorkingDirectory={self.repo_root}\n"
            f"ExecStart={exec_start}\n"
        )

    def render_timer_unit(self, schedule: ScheduleSpec) -> str:
        if schedule.mode == "daily":
            trigger_lines = [
                f"OnCalendar=*-*-* {schedule.at}:00",
                "Persistent=true",
            ]
        else:
            trigger_lines = [
                "OnBootSec=5m",
                f"OnUnitActiveSec={schedule.interval}",
                "Persistent=true",
            ]
        trigger_block = "\n".join(trigger_lines)
        return (
            "[Unit]\n"
            "Description=Boss Agent Skills Auto Sync Timer\n"
            "\n"
            "[Timer]\n"
            f"{trigger_block}\n"
            f"Unit={LINUX_SERVICE_NAME}\n"
            "\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )

    def _is_no_session_error(self, output: str) -> bool:
        lowered = output.lower()
        return any(pattern in lowered for pattern in _SYSTEMD_NO_SESSION_PATTERNS)

    def _run_systemctl(
        self, *args: str, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        if shutil.which("systemctl") is None:
            raise ServiceBackendError(
                "当前系统未安装 systemctl，无法管理 systemd --user 定时服务。",
                hint=(
                    "请确认系统使用 systemd；在容器或无 systemd 环境中，"
                    "仍可通过 boss service run 手动执行同步。"
                ),
            )

        res = _run_cmd(["systemctl", "--user", *args])
        combined = f"{res.stderr}\n{res.stdout}".strip()
        if res.returncode != 0 and self._is_no_session_error(combined):
            raise ServiceBackendError(
                "当前环境没有可用的 systemd --user 会话（常见于容器、WSL 或无 D-Bus 的终端会话）。",
                hint=(
                    "请检查 XDG_RUNTIME_DIR（通常为 /run/user/$(id -u)）并在 systemd 桌面/登录会话中重试；"
                    "当前仍可直接执行 boss service run 手动同步。"
                ),
            )
        if check and res.returncode != 0:
            raise ServiceBackendError(
                f"执行 systemctl --user {' '.join(args)} 失败：{combined or f'退出码 {res.returncode}'}",
                hint="可运行 systemctl --user status boss-sync.timer 排查，或使用 boss service run 手动同步。",
            )
        return res

    def start(self, schedule: ScheduleSpec) -> None:
        if shutil.which("systemctl") is None:
            raise ServiceBackendError(
                "当前系统未安装 systemctl，无法管理 systemd --user 定时服务。",
                hint=(
                    "请确认系统使用 systemd；在容器或无 systemd 环境中，"
                    "仍可通过 boss service run 手动执行同步。"
                ),
            )

        existed_service = self.service_path.exists()
        existed_timer = self.timer_path.exists()
        prev_service = self.service_path.read_text(encoding="utf-8") if existed_service else None
        prev_timer = self.timer_path.read_text(encoding="utf-8") if existed_timer else None

        self.unit_dir.mkdir(parents=True, exist_ok=True)
        self.service_path.write_text(self.render_service_unit(), encoding="utf-8")
        self.timer_path.write_text(self.render_timer_unit(schedule), encoding="utf-8")

        try:
            self._run_systemctl("daemon-reload", check=True)
            self._run_systemctl("enable", "--now", LINUX_TIMER_NAME, check=True)
        except ServiceBackendError:
            # 回滚本次新写入的 unit 文件，避免在无 systemd 环境下残留脏配置
            if existed_service and prev_service is not None:
                self.service_path.write_text(prev_service, encoding="utf-8")
            elif not existed_service and self.service_path.exists():
                self.service_path.unlink()
            if existed_timer and prev_timer is not None:
                self.timer_path.write_text(prev_timer, encoding="utf-8")
            elif not existed_timer and self.timer_path.exists():
                self.timer_path.unlink()
            raise

    def stop(self) -> bool:
        existed = self.timer_path.is_file() or self.service_path.is_file()
        res = self._run_systemctl("disable", "--now", LINUX_TIMER_NAME, check=False)
        if res.returncode != 0:
            combined = f"{res.stderr}\n{res.stdout}".lower()
            if "does not exist" in combined or "not loaded" in combined or "not-found" in combined:
                return existed
            if existed:
                raise ServiceBackendError(
                    f"停止 {LINUX_TIMER_NAME} 失败：{(res.stderr or res.stdout).strip()}",
                    hint="可检查 systemctl --user status boss-sync.timer。",
                )
        return existed or res.returncode == 0

    def uninstall(self) -> bool:
        removed = False
        if shutil.which("systemctl") is not None:
            with contextlib.suppress(ServiceBackendError):
                res = self._run_systemctl("disable", "--now", LINUX_TIMER_NAME, check=False)
                if res.returncode == 0:
                    removed = True

        for path in (self.timer_path, self.service_path):
            if path.exists():
                path.unlink()
                removed = True

        if shutil.which("systemctl") is not None:
            with contextlib.suppress(ServiceBackendError):
                self._run_systemctl("daemon-reload", check=False)
        return removed

    def status(self) -> BackendStatus:
        installed = self.service_path.is_file() and self.timer_path.is_file()
        try:
            active_res = self._run_systemctl("is-active", LINUX_TIMER_NAME, check=False)
            enabled_res = self._run_systemctl("is-enabled", LINUX_TIMER_NAME, check=False)
            active_text = active_res.stdout.strip()
            enabled_text = enabled_res.stdout.strip()
            active = active_res.returncode == 0 and active_text == "active"
            enabled = enabled_res.returncode == 0 and enabled_text in ("enabled", "static")

            next_trigger: str | None = None
            if installed or active or enabled:
                show_res = self._run_systemctl(
                    "show", LINUX_TIMER_NAME, "-p", "NextElapseUSecRealtime", "--value", check=False
                )
                val = show_res.stdout.strip()
                if show_res.returncode == 0 and val and val not in ("n/a", "0"):
                    next_trigger = val

            return BackendStatus(
                platform_key=self.platform_key,
                backend_name=self.backend_name,
                installed=installed,
                enabled=enabled,
                active=active,
                backend_available=True,
                config_paths=self.config_paths(),
                next_trigger=next_trigger,
                detail=f"active={active_text or 'inactive'}, enabled={enabled_text or 'disabled'}",
            )
        except ServiceBackendError as exc:
            return BackendStatus(
                platform_key=self.platform_key,
                backend_name=self.backend_name,
                installed=installed,
                enabled=False,
                active=False,
                backend_available=False,
                backend_error=str(exc),
                backend_hint=exc.hint,
                config_paths=self.config_paths(),
            )


class WindowsTaskSchedulerBackend(ServiceBackend):
    """Windows Task Scheduler 用户态后端（基于 schtasks /XML）。"""

    platform_key = "windows"
    backend_name = "Windows Task Scheduler (schtasks)"

    def __init__(
        self,
        repo_root: Path,
        *,
        home_dir: Path | None = None,
        python_exe: str | None = None,
    ) -> None:
        super().__init__(repo_root, home_dir=home_dir, python_exe=python_exe)
        self.task_name = WINDOWS_TASK_NAME

    @property
    def task_xml_path(self) -> Path:
        return self.paths.windows_task_xml

    def config_paths(self) -> list[str]:
        return [str(self.task_xml_path), f"Task Scheduler: \\{self.task_name}"]

    def task_python_executable(self) -> str:
        return resolve_windows_python(self.python_exe)

    def build_task_xml(
        self,
        schedule: ScheduleSpec,
        *,
        start_boundary: str | None = None,
    ) -> str:
        """构造 Windows Task Scheduler 1.2 XML（支持休眠补跑与电池模式运行）。"""
        now = datetime.now()
        if schedule.mode == "daily":
            boundary = start_boundary or f"{now.strftime('%Y-%m-%d')}T{schedule.at}:00"
            trigger_xml = (
                "    <CalendarTrigger>\n"
                f"      <StartBoundary>{xml_escape(boundary)}</StartBoundary>\n"
                "      <Enabled>true</Enabled>\n"
                "      <ScheduleByDay>\n"
                "        <DaysInterval>1</DaysInterval>\n"
                "      </ScheduleByDay>\n"
                "    </CalendarTrigger>"
            )
        else:
            boundary = start_boundary or now.strftime("%Y-%m-%dT%H:%M:00")
            iso_unit = "H" if schedule.interval_unit == "h" else "M"
            iso_interval = f"PT{schedule.interval_value}{iso_unit}"
            trigger_xml = (
                "    <TimeTrigger>\n"
                "      <Repetition>\n"
                f"        <Interval>{iso_interval}</Interval>\n"
                "        <StopAtDurationEnd>false</StopAtDurationEnd>\n"
                "      </Repetition>\n"
                f"      <StartBoundary>{xml_escape(boundary)}</StartBoundary>\n"
                "      <Enabled>true</Enabled>\n"
                "    </TimeTrigger>"
            )

        command_exe = self.task_python_executable()
        arguments = f'"{self.boss_cli}" service _run-job'

        return (
            '<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            "  <RegistrationInfo>\n"
            "    <Description>Boss Agent Skills Auto Sync Service</Description>\n"
            "  </RegistrationInfo>\n"
            "  <Triggers>\n"
            f"{trigger_xml}\n"
            "  </Triggers>\n"
            "  <Principals>\n"
            '    <Principal id="Author">\n'
            "      <LogonType>InteractiveToken</LogonType>\n"
            "      <RunLevel>LeastPrivilege</RunLevel>\n"
            "    </Principal>\n"
            "  </Principals>\n"
            "  <Settings>\n"
            "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
            "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
            "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
            "    <AllowHardTerminate>true</AllowHardTerminate>\n"
            "    <StartWhenAvailable>true</StartWhenAvailable>\n"
            "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n"
            "    <AllowStartOnDemand>true</AllowStartOnDemand>\n"
            "    <Enabled>true</Enabled>\n"
            "    <Hidden>false</Hidden>\n"
            "    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>\n"
            "  </Settings>\n"
            '  <Actions Context="Author">\n'
            "    <Exec>\n"
            f"      <Command>{xml_escape(command_exe)}</Command>\n"
            f"      <Arguments>{xml_escape(arguments)}</Arguments>\n"
            f"      <WorkingDirectory>{xml_escape(str(self.repo_root))}</WorkingDirectory>\n"
            "    </Exec>\n"
            "  </Actions>\n"
            "</Task>\n"
        )

    def render_task_xml_bytes(
        self,
        schedule: ScheduleSpec,
        *,
        start_boundary: str | None = None,
    ) -> bytes:
        return self.build_task_xml(schedule, start_boundary=start_boundary).encode("utf-16")

    def build_create_command(self, xml_path: Path | None = None) -> list[str]:
        target_xml = xml_path or self.task_xml_path
        return [
            "schtasks",
            "/Create",
            "/F",
            "/TN",
            self.task_name,
            "/XML",
            str(target_xml),
        ]

    def _ensure_schtasks(self) -> None:
        if shutil.which("schtasks") is None:
            raise ServiceBackendError(
                "未找到 schtasks 命令，无法管理 Windows 任务计划程序。",
                hint="请确认在 Windows 环境中运行；当前仍可执行 boss service run 手动同步。",
            )

    def start(self, schedule: ScheduleSpec) -> None:
        self._ensure_schtasks()
        self.task_xml_path.parent.mkdir(parents=True, exist_ok=True)
        self.task_xml_path.write_bytes(self.render_task_xml_bytes(schedule))

        cmd = self.build_create_command(self.task_xml_path)
        res = _run_cmd(cmd)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()
            raise ServiceBackendError(
                f"创建 Windows 计划任务 {self.task_name} 失败：{detail or f'退出码 {res.returncode}'}",
                hint="请确认当前用户可创建普通权限计划任务，或先执行 boss service run 验证同步流程。",
            )

    def stop(self) -> bool:
        self._ensure_schtasks()
        res = _run_cmd(["schtasks", "/Change", "/TN", self.task_name, "/DISABLE"])
        if res.returncode != 0:
            combined = f"{res.stderr}\n{res.stdout}".lower()
            if (
                "cannot find" in combined
                or "does not exist" in combined
                or "找不到" in combined
            ):
                return False
            raise ServiceBackendError(
                f"停用 Windows 计划任务 {self.task_name} 失败：{(res.stderr or res.stdout).strip()}",
                hint="可在任务计划程序中检查 BossSkillSync 任务状态。",
            )
        return True

    def uninstall(self) -> bool:
        removed = False
        if shutil.which("schtasks") is not None:
            res = _run_cmd(["schtasks", "/Delete", "/F", "/TN", self.task_name])
            if res.returncode == 0:
                removed = True
        if self.task_xml_path.exists():
            self.task_xml_path.unlink()
            removed = True
        return removed

    @staticmethod
    def parse_query_output(output: str) -> tuple[bool, bool, str | None]:
        """解析 schtasks /Query /FO LIST /V 输出（兼容中英文 Windows）。

        返回 (enabled, active, next_trigger)。
        """
        status_val = ""
        task_state_val = ""
        next_run: str | None = None

        for raw_line in output.splitlines():
            if ":" not in raw_line and "：" not in raw_line:
                continue
            sep = ":" if ":" in raw_line else "："
            key, val = raw_line.split(sep, 1)
            key_norm = key.strip().lower()
            val_clean = val.strip()

            if key_norm in ("status", "状态"):
                status_val = val_clean
            elif key_norm in ("scheduled task state", "计划任务状态"):
                task_state_val = val_clean
            elif key_norm in ("next run time", "下次运行时间"):
                if val_clean and val_clean.lower() not in ("n/a", "disabled", "不适用", "已禁用"):
                    next_run = val_clean

        disabled_tokens = ("disabled", "已禁用")
        active_tokens = ("ready", "running", "就绪", "正在运行")
        enabled_tokens = ("enabled", "已启用")

        status_lower = status_val.lower()
        state_lower = task_state_val.lower()

        if any(tok in status_lower for tok in disabled_tokens) or any(
            tok in state_lower for tok in disabled_tokens
        ):
            return False, False, next_run

        enabled = any(tok in state_lower for tok in enabled_tokens) or any(
            tok in status_lower for tok in active_tokens
        )
        active = any(tok in status_lower for tok in active_tokens) or enabled
        return enabled, active, next_run

    def status(self) -> BackendStatus:
        if shutil.which("schtasks") is None:
            return BackendStatus(
                platform_key=self.platform_key,
                backend_name=self.backend_name,
                installed=self.task_xml_path.is_file(),
                enabled=False,
                active=False,
                backend_available=False,
                backend_error="未找到 schtasks 命令。",
                backend_hint="请确认在 Windows 环境中运行。",
                config_paths=self.config_paths(),
            )

        res = _run_cmd(
            ["schtasks", "/Query", "/TN", self.task_name, "/FO", "LIST", "/V"]
        )
        if res.returncode != 0:
            return BackendStatus(
                platform_key=self.platform_key,
                backend_name=self.backend_name,
                installed=False,
                enabled=False,
                active=False,
                backend_available=True,
                config_paths=self.config_paths(),
            )

        enabled, active, next_run = self.parse_query_output(res.stdout)
        return BackendStatus(
            platform_key=self.platform_key,
            backend_name=self.backend_name,
            installed=True,
            enabled=enabled,
            active=active,
            backend_available=True,
            config_paths=self.config_paths(),
            next_trigger=next_run,
            detail=f"TaskName: {self.task_name}",
        )


def detect_platform(platform_name: str | None = None) -> str:
    plat = (platform_name or sys.platform).lower()
    if plat == "darwin" or plat == "macos":
        return "macos"
    if plat.startswith("win"):
        return "windows"
    if plat.startswith("linux"):
        return "linux"
    raise ServiceBackendError(
        f"当前操作系统不受支持：{plat}",
        hint="boss service 目前支持 macOS (launchd)、Linux (systemd --user) 与 Windows (Task Scheduler)；你仍可执行 boss service run 手动同步。",
    )


def get_backend(
    repo_root: Path,
    *,
    platform_name: str | None = None,
    home_dir: Path | None = None,
    python_exe: str | None = None,
) -> ServiceBackend:
    key = detect_platform(platform_name)
    if key == "macos":
        return MacOSLaunchdBackend(repo_root, home_dir=home_dir, python_exe=python_exe)
    if key == "windows":
        return WindowsTaskSchedulerBackend(repo_root, home_dir=home_dir, python_exe=python_exe)
    return LinuxSystemdBackend(repo_root, home_dir=home_dir, python_exe=python_exe)


def _parse_schedule_and_scope_args(
    args: list[str],
    *,
    default_schedule_spec: ScheduleSpec | None,
    default_scope: str,
    allow_schedule: bool = True,
) -> tuple[ScheduleSpec | None, str]:
    at_value: str | None = None
    interval_value: str | None = None
    only_private = False
    all_profiles = False

    index = 0
    while index < len(args):
        arg = args[index]
        if allow_schedule and arg == "--at":
            if index + 1 >= len(args):
                raise ValueError("--at 需要提供时间参数（格式 HH:MM，例如 09:00）")
            at_value = args[index + 1]
            index += 2
        elif allow_schedule and arg.startswith("--at="):
            at_value = arg.split("=", 1)[1]
            index += 1
        elif allow_schedule and arg == "--interval":
            if index + 1 >= len(args):
                raise ValueError("--interval 需要提供间隔参数（例如 6h 或 30m）")
            interval_value = args[index + 1]
            index += 2
        elif allow_schedule and arg.startswith("--interval="):
            interval_value = arg.split("=", 1)[1]
            index += 1
        elif arg == "--only-private":
            only_private = True
            index += 1
        elif arg == "--all":
            all_profiles = True
            index += 1
        else:
            raise ValueError(f"未知选项：{arg}")

    if at_value is not None and interval_value is not None:
        raise ValueError("--at 与 --interval 不能同时指定，请二选一")
    if only_private and all_profiles:
        raise ValueError("--only-private 与 --all 不能同时指定，请二选一")

    schedule = default_schedule_spec
    if at_value is not None:
        schedule = parse_daily_time(at_value)
    elif interval_value is not None:
        schedule = parse_interval(interval_value)

    if only_private:
        scope = "only-private"
    elif all_profiles:
        scope = "all"
    else:
        scope = default_scope

    return schedule, scope


def _parse_logs_args(args: list[str]) -> int:
    lines = DEFAULT_LOG_LINES
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("-n", "--lines"):
            if index + 1 >= len(args):
                raise ValueError(f"{arg} 需要提供正整数行数")
            raw = args[index + 1]
            index += 2
        elif arg.startswith("--lines="):
            raw = arg.split("=", 1)[1]
            index += 1
        elif arg.startswith("-n") and len(arg) > 2:
            raw = arg[2:]
            index += 1
        else:
            raise ValueError(f"未知选项：{arg}")

        try:
            lines = int(raw)
        except ValueError as exc:
            raise ValueError(f"行数必须是正整数：{raw}") from exc
        if lines <= 0:
            raise ValueError(f"行数必须大于 0：{lines}")
    return lines


def _wants_help(args: list[str]) -> bool:
    return any(arg in ("-h", "--help") for arg in args)


SERVICE_HELP = """用法: boss service <子命令> [选项...]

管理跨平台系统级用户态后台定时同步服务（无需 sudo / 管理员权限），
用于定期自动执行技能同步（默认每天 09:00 同步全部已启用 Profile）。

子命令:
  start [--at HH:MM | --interval <Nh|Nm>] [--only-private | --all]
                             安装/更新并启用后台定时同步服务（默认 --at 09:00 --all）
  stop                       停止并停用后台定时服务（保留历史日志与状态）
  restart [--at HH:MM | --interval <Nh|Nm>] [--only-private | --all]
                             按已保存配置（或新参数）重新写入并重启服务
  status [--json]            查看平台后端、安装/启用状态、调度规则与最近一次执行记录
  run [--only-private | --all]
                             立即在前台执行一次同步（走同一套日志、锁与状态记录）
  logs [-n 50]               查看最近 N 行同步日志（默认 50 行）
  uninstall                  停止并彻底删除系统级定时服务配置及本地服务配置

示例:
  boss service start                        # 默认每天 09:00 同步全部已启用 Profile
  boss service start --at 08:30             # 每天 08:30 自动同步
  boss service start --interval 6h          # 每 6 小时自动同步一次
  boss service start --only-private         # 仅定时同步私有 Profile
  boss service run                          # 立即验证一次完整同步流程
  boss service status                       # 查看服务状态与上次执行结果
  boss service logs -n 100                  # 查看最近 100 行日志"""

SUBCOMMAND_HELP = {
    "start": """用法: boss service start [--at HH:MM | --interval <Nh|Nm>] [--only-private | --all]

安装或更新操作系统用户态定时服务，并立即启用。

选项:
  --at HH:MM          每天固定时间点同步（24 小时制，默认 09:00）
  --interval <Nh|Nm>  按固定间隔同步（如 6h、30m），与 --at 互斥
  --all               同步默认 Profile 与全部已启用私有 Profile（默认）
  --only-private      仅同步 config.json 中启用的私有 Profile
  -h, --help          显示帮助信息""",
    "stop": """用法: boss service stop

停止并停用后台定时同步服务（取消系统定时触发，保留历史日志与状态文件）。""",
    "restart": """用法: boss service restart [--at HH:MM | --interval <Nh|Nm>] [--only-private | --all]

按上次保存的配置（或本次新传入的选项）重新写入系统服务并重启。""",
    "status": """用法: boss service status [--json]

查看后台定时同步服务的平台后端、启用状态、调度规则、配置文件、日志与最近一次执行结果。

选项:
  --json      以 JSON 格式输出结构化状态
  -h, --help  显示帮助信息""",
    "run": """用法: boss service run [--only-private | --all]

立即在前台执行一次与后台定时任务完全一致的同步流程（包含并发锁、日志与状态记录）。""",
    "logs": """用法: boss service logs [-n <行数> | --lines <行数>]

查看 .local/logs/sync-service.log 最近 N 行日志（默认 50 行）。""",
    "uninstall": """用法: boss service uninstall

停止并彻底删除系统级服务配置文件及 .local/sync-service.json。""",
}


def _print_backend_error(exc: ServiceBackendError) -> None:
    print(f"❌ {exc}", file=sys.stderr)
    if exc.hint:
        print(f"💡 {exc.hint}", file=sys.stderr)


def _handle_start(
    args: list[str],
    paths: ServicePaths,
    backend: ServiceBackend,
    *,
    is_restart: bool = False,
) -> int:
    sub_name = "restart" if is_restart else "start"
    if _wants_help(args):
        print(SUBCOMMAND_HELP[sub_name])
        return 0

    base_schedule = default_schedule()
    base_scope = DEFAULT_SCOPE
    if is_restart:
        saved = load_service_config(paths)
        if saved:
            raw_sched = saved.get("schedule")
            if isinstance(raw_sched, dict):
                with contextlib.suppress(ValueError):
                    base_schedule = ScheduleSpec.from_dict(raw_sched)
            if saved.get("scope") in SCOPE_LABELS:
                base_scope = saved["scope"]

    try:
        schedule, scope = _parse_schedule_and_scope_args(
            args,
            default_schedule_spec=base_schedule,
            default_scope=base_scope,
            allow_schedule=True,
        )
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    assert schedule is not None
    try:
        backend.start(schedule)
    except ServiceBackendError as exc:
        _print_backend_error(exc)
        return 1

    save_service_config(
        paths,
        schedule=schedule,
        scope=scope,
        platform_key=backend.platform_key,
    )

    action_title = "后台定时同步服务已重启！" if is_restart else "后台定时同步服务已启动！"
    config_display = "\n".join(f"  · {p}" for p in backend.config_paths())
    print(
        f"""
==================================================
⏱️  {action_title}
--------------------------------------------------
🖥️  平台后端: {backend.backend_name}
🗓️  调度规则: {schedule.describe()}
📦 同步范围: {SCOPE_LABELS[scope]}
📝 服务配置:
{config_display}
📄 日志文件: {paths.log_file}
💡 立即验证: boss service run
💡 查看状态: boss service status
==================================================
""".strip()
    )
    return 0


def _handle_stop(args: list[str], paths: ServicePaths, backend: ServiceBackend) -> int:
    if _wants_help(args):
        print(SUBCOMMAND_HELP["stop"])
        return 0
    if args:
        print(f"❌ 未知选项：{args[0]}", file=sys.stderr)
        return 1

    try:
        stopped = backend.stop()
    except ServiceBackendError as exc:
        _print_backend_error(exc)
        return 1

    if stopped:
        print("⏹️  后台定时同步服务已停止并停用（历史日志与状态文件已保留）。")
        print(f"💡 如需恢复，可执行 boss service restart；如需彻底删除配置，可执行 boss service uninstall。")
    else:
        print("ℹ️  当前未检测到已安装的后台定时同步服务。")
    return 0


def _handle_uninstall(args: list[str], paths: ServicePaths, backend: ServiceBackend) -> int:
    if _wants_help(args):
        print(SUBCOMMAND_HELP["uninstall"])
        return 0
    if args:
        print(f"❌ 未知选项：{args[0]}", file=sys.stderr)
        return 1

    try:
        removed_system = backend.uninstall()
    except ServiceBackendError as exc:
        _print_backend_error(exc)
        return 1

    removed_local = False
    if paths.config_file.exists():
        paths.config_file.unlink()
        removed_local = True

    if removed_system or removed_local:
        print("🗑️  后台定时同步服务及本地调度配置已彻底卸载。")
    else:
        print("ℹ️  当前未检测到需要卸载的后台定时同步服务配置。")

    if paths.log_file.exists() or paths.state_file.exists():
        print(f"💡 历史日志保留在：{paths.logs_dir}（如需彻底清理可手动删除）。")
    return 0


def _build_status_payload(paths: ServicePaths, backend: ServiceBackend) -> dict:
    backend_status = backend.status()
    saved = load_service_config(paths)
    last_run = load_last_run_state(paths)

    schedule_dict: dict | None = None
    scope: str | None = None
    if saved:
        raw_schedule = saved.get("schedule")
        if isinstance(raw_schedule, dict):
            try:
                schedule_dict = ScheduleSpec.from_dict(raw_schedule).to_dict()
            except ValueError:
                schedule_dict = raw_schedule
        if saved.get("scope") in SCOPE_LABELS:
            scope = saved["scope"]

    return {
        "platform": backend_status.platform_key,
        "backend": backend_status.backend_name,
        "backendAvailable": backend_status.backend_available,
        "backendError": backend_status.backend_error,
        "backendHint": backend_status.backend_hint,
        "installed": backend_status.installed,
        "enabled": backend_status.enabled,
        "active": backend_status.active,
        "statusLabel": backend_status.status_label(),
        "nextTrigger": backend_status.next_trigger,
        "detail": backend_status.detail,
        "schedule": schedule_dict,
        "scope": scope,
        "scopeLabel": SCOPE_LABELS.get(scope, "未配置") if scope else "未配置",
        "configPaths": backend_status.config_paths,
        "localConfigPath": str(paths.config_file),
        "logPath": str(paths.log_file),
        "statePath": str(paths.state_file),
        "lastRun": last_run,
    }


def _render_status_panel(payload: dict) -> str:
    lines = [
        "==================================================",
        "⏱️  Boss 后台定时同步服务状态",
        "--------------------------------------------------",
        f"🖥️  平台后端: {payload['backend']}",
        f"📡 服务状态: {payload['statusLabel']}",
    ]
    if payload.get("backendError"):
        lines.append(f"⚠️  环境提示: {payload['backendError']}")
    if payload.get("backendHint"):
        lines.append(f"💡 排查建议: {payload['backendHint']}")

    schedule = payload.get("schedule")
    schedule_desc = schedule.get("description") if isinstance(schedule, dict) else None
    lines.append(f"🗓️  调度规则: {schedule_desc or '未配置（默认每天 09:00）'}")
    lines.append(f"📦 同步范围: {payload.get('scopeLabel') or '未配置'}")
    if payload.get("nextTrigger"):
        lines.append(f"⏭️  下次触发: {payload['nextTrigger']}")

    config_paths = payload.get("configPaths") or []
    if len(config_paths) == 1:
        lines.append(f"📝 服务配置: {config_paths[0]}")
    elif config_paths:
        lines.append("📝 服务配置:")
        for item in config_paths:
            lines.append(f"  · {item}")
    lines.append(f"📄 日志路径: {payload['logPath']}")

    last_run = payload.get("lastRun")
    lines.append("--------------------------------------------------")
    if isinstance(last_run, dict):
        run_status = last_run.get("status", "unknown")
        status_icon = "✓ 成功" if run_status == "ok" else "❌ 失败"
        lines.append(f"🕒 最近执行: {status_icon}（退出码 {last_run.get('exitCode', '?')}）")
        lines.append(f"   开始时间: {last_run.get('startedAt', '-')}")
        lines.append(f"   结束时间: {last_run.get('finishedAt', '-')}")
        lines.append(f"   执行耗时: {last_run.get('durationSec', '-')}s")
        summary = (last_run.get("summary") or "").strip()
        if summary:
            lines.append("   输出摘要:")
            for line in summary.splitlines():
                lines.append(f"     {line}")
    else:
        lines.append("🕒 最近执行: 尚无执行记录（可运行 boss service run 立即同步）")
    lines.append("==================================================")
    return "\n".join(lines)


def _handle_status(args: list[str], paths: ServicePaths, backend: ServiceBackend) -> int:
    if _wants_help(args):
        print(SUBCOMMAND_HELP["status"])
        return 0

    as_json = False
    for arg in args:
        if arg == "--json":
            as_json = True
        else:
            print(f"❌ 未知选项：{arg}", file=sys.stderr)
            return 1

    payload = _build_status_payload(paths, backend)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_render_status_panel(payload))
    return 0


def _handle_run(
    args: list[str],
    paths: ServicePaths,
    *,
    trigger: str,
    echo: bool,
) -> int:
    if trigger == "manual" and _wants_help(args):
        print(SUBCOMMAND_HELP["run"])
        return 0

    try:
        _, scope = _parse_schedule_and_scope_args(
            args,
            default_schedule_spec=None,
            default_scope="",
            allow_schedule=False,
        )
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    return run_sync_job(
        paths.repo_root,
        scope=scope or None,
        trigger=trigger,
        echo=echo,
    )


def _handle_logs(args: list[str], paths: ServicePaths) -> int:
    if _wants_help(args):
        print(SUBCOMMAND_HELP["logs"])
        return 0

    try:
        num_lines = _parse_logs_args(args)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    if not paths.log_file.is_file():
        print(f"ℹ️  尚未生成同步日志（文件不存在）：{paths.log_file}")
        print("💡 可运行 boss service run 立即执行一次同步并生成日志。")
        return 0

    content_lines = paths.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    if not content_lines:
        print(f"ℹ️  日志文件当前为空：{paths.log_file}")
        return 0

    for line in content_lines[-num_lines:]:
        print(line)
    return 0


def cmd_service(
    args: list[str],
    *,
    repo_root: Path | None = None,
    backend: ServiceBackend | None = None,
) -> int:
    """boss service 主入口。"""
    if not args or args[0] in ("-h", "--help"):
        print(SERVICE_HELP)
        return 0

    subcommand = args[0]
    rest = args[1:]
    effective_root = (repo_root or ROOT_DIR).resolve()
    paths = ServicePaths(effective_root)

    if subcommand == "run":
        return _handle_run(rest, paths, trigger="manual", echo=True)
    if subcommand == "_run-job":
        return _handle_run(rest, paths, trigger="scheduled", echo=False)
    if subcommand == "logs":
        return _handle_logs(rest, paths)

    if subcommand not in ("start", "stop", "restart", "status", "uninstall"):
        print(f"❌ 未知 service 子命令：{subcommand}\n", file=sys.stderr)
        print(SERVICE_HELP, file=sys.stderr)
        return 1

    if _wants_help(rest) and subcommand in SUBCOMMAND_HELP:
        print(SUBCOMMAND_HELP[subcommand])
        return 0

    try:
        effective_backend = backend or get_backend(effective_root)
    except ServiceBackendError as exc:
        _print_backend_error(exc)
        return 1

    if subcommand == "start":
        return _handle_start(rest, paths, effective_backend, is_restart=False)
    if subcommand == "restart":
        return _handle_start(rest, paths, effective_backend, is_restart=True)
    if subcommand == "stop":
        return _handle_stop(rest, paths, effective_backend)
    if subcommand == "status":
        return _handle_status(rest, paths, effective_backend)
    if subcommand == "uninstall":
        return _handle_uninstall(rest, paths, effective_backend)
    return 1


def main(argv: list[str] | None = None) -> int:
    return cmd_service(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
