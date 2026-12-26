#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把清单中的第三方技能同步到各 Profile 的 registry/.synced/。

默认 Profile 使用仓库根目录的 sources.json、sources.lock.json 和 registry/。
config.json 中启用的 Profile 使用 profiles/<name>/ 下的同一组路径。
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Callable

from skill_boss_profiles import Profile, load_profiles
from system_context import build_system
from sync_common import (
    copy_skill,
    digest_dir,
    local_sync_status,
    log,
    preserve_entries,
    run,
    target_dir,
)

BIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = BIN_DIR.parent
DEFAULT_JOBS = 8
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


@dataclass
class _GitSourceOutcome:
    source_id: str
    logs: list[str] = field(default_factory=list)
    source_meta: dict | None = None
    installed: dict[str, dict] = field(default_factory=dict)
    needs_update: bool = False
    touched: list[str] = field(default_factory=list)


def _display_width(text: str) -> int:
    width = 0
    for ch in text:
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _truncate_width(text: str, max_width: int) -> str:
    if max_width <= 1 or _display_width(text) <= max_width:
        return text
    out: list[str] = []
    width = 0
    limit = max_width - 1
    for ch in text:
        cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if width + cw > limit:
            break
        out.append(ch)
        width += cw
    return "".join(out) + "…"


class _SyncProgress:
    """并发同步时的实时终端进度条（非 TTY 环境自动降级为纯文本日志）。"""

    def __init__(self, source_ids: list[str], stream=None) -> None:
        self._stream = stream or sys.stdout
        self._is_tty = bool(getattr(self._stream, "isatty", lambda: False)())
        self._total = len(source_ids)
        self._completed = 0
        self._states: dict[str, str] = {sid: "pending" for sid in source_ids}
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._frame = 0
        self._has_line = False
        self._ticker: threading.Thread | None = None

    def start(self) -> None:
        if not self._is_tty or self._total == 0:
            return
        with self._lock:
            self._render_locked()
        self._ticker = threading.Thread(target=self._tick_loop, daemon=True)
        self._ticker.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._ticker is not None:
            self._ticker.join(timeout=0.5)
            self._ticker = None
        if self._is_tty:
            with self._lock:
                self._clear_locked()

    def set_state(self, source_id: str, state: str) -> None:
        with self._lock:
            self._states[source_id] = state
            if self._is_tty:
                self._render_locked()

    def finish_source(self, source_id: str, lines: list[str]) -> None:
        with self._lock:
            self._states[source_id] = "done"
            self._completed += 1
            if self._is_tty:
                self._clear_locked()
            for line in lines:
                self._stream.write(f"{line}\n")
            self._stream.flush()
            if self._is_tty and self._completed < self._total:
                self._render_locked()

    def format_status(self) -> str:
        downloading = [sid for sid, st in self._states.items() if st == "downloading"]
        checking = [sid for sid, st in self._states.items() if st == "checking"]
        parts: list[str] = []
        if downloading:
            parts.append(f"正在下载: {self._preview_names(downloading, 3)}")
        if checking:
            parts.append(f"查询中: {self._preview_names(checking, 3)}")
        if not parts:
            parts.append("准备中…")
        spinner = SPINNER_FRAMES[self._frame % len(SPINNER_FRAMES)]
        return f"{spinner} [{self._completed}/{self._total}] " + " · ".join(parts)

    @staticmethod
    def _preview_names(names: list[str], limit: int) -> str:
        if len(names) <= limit:
            return ", ".join(names)
        return f"{', '.join(names[:limit])} 等 {len(names)} 个"

    def _tick_loop(self) -> None:
        while not self._stop_event.wait(0.1):
            with self._lock:
                if self._completed >= self._total:
                    return
                self._frame = (self._frame + 1) % len(SPINNER_FRAMES)
                self._render_locked()

    def _clear_locked(self) -> None:
        if self._has_line:
            self._stream.write("\r\033[2K")
            self._stream.flush()
            self._has_line = False

    def _render_locked(self) -> None:
        columns = shutil.get_terminal_size((80, 24)).columns
        line = _truncate_width(self.format_status(), max(20, columns - 1))
        self._stream.write(f"\r\033[2K{line}")
        self._stream.flush()
        self._has_line = True


def resolve_ref(
    repo: str,
    ref: str,
    cache: dict[tuple[str, str], tuple[str, str]] | None = None,
    cache_lock: threading.Lock | None = None,
) -> tuple[str, str]:
    """精确解析上游分支、标签或清单中直接固定的 commit。"""
    key = (repo, ref)
    if cache is not None:
        if cache_lock is not None:
            with cache_lock:
                if key in cache:
                    return cache[key]
        elif key in cache:
            return cache[key]

    # 完整的 40 位 commit hash 无需联网查询
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        result = (ref, ref)
    else:
        output = run(["git", "ls-remote", repo, f"refs/heads/{ref}", f"refs/tags/{ref}"])
        refs = {}
        for line in output.splitlines():
            parts = line.split()
            if len(parts) == 2:
                refs[parts[1]] = parts[0]

        result = None
        for candidate in (f"refs/heads/{ref}", f"refs/tags/{ref}"):
            if candidate in refs:
                result = (candidate, refs[candidate])
                break
        if result is None:
            if re.fullmatch(r"[0-9a-f]{7,40}", ref):
                result = (ref, ref)
            else:
                raise RuntimeError(f"{repo} 上找不到 ref：{ref}")

    if cache is not None:
        if cache_lock is not None:
            with cache_lock:
                cache[key] = result
        else:
            cache[key] = result
    return result


def sparse_targets(subdirs: list[str]) -> list[str] | None:
    """把清单里的仓库内路径换算成 sparse-checkout 参数。

    返回 None 表示技能就是整个仓库：sparse-checkout 只能勾选子目录，
    勾选根目录会丢掉全部子目录，所以这种情况必须整仓克隆。
    """
    cleaned = set()
    for subdir in subdirs:
        parts = [part for part in PurePosixPath(subdir).parts if part not in ("", ".")]
        if not parts:
            return None
        cleaned.add("/".join(parts))
    return sorted(cleaned)


def clone_sparse(repo: str, ref: str, subdirs: list[str], dest: Path) -> None:
    """只下载需要的子目录；服务端不支持 blob 过滤时退回普通浅克隆。"""
    targets = sparse_targets(subdirs)
    base = [
        "git",
        "clone",
        "--quiet",
        "--depth",
        "1",
        "--no-tags",
        "--single-branch",
        "--branch",
        ref,
    ]
    if targets is not None:
        base.append("--sparse")

    filters = ["--filter=blob:none", ""] if targets is not None else [""]
    for blob_filter in filters:
        if dest.exists():
            shutil.rmtree(dest)
        extra = [blob_filter] if blob_filter else []
        try:
            run(base + extra + [repo, str(dest)])
            break
        except RuntimeError:
            continue
    else:
        raise RuntimeError(f"无法克隆 {repo}")

    if targets is not None:
        run(["git", "-C", str(dest), "sparse-checkout", "set", *targets])


def load_profile_sync_source(profile: Profile, method: str):
    """从私有 Profile 加载同步插件，公开仓库不携带具体私有实现。"""
    if profile.name == "default":
        raise ValueError("自定义下载方法只能由私有 Profile 提供")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", method):
        raise ValueError(f"无效的自定义下载方法：{method!r}")

    plugin_file = profile.root_dir / "bin" / f"sync_{method}.py"
    if not plugin_file.is_file():
        raise ValueError(f"Profile {profile.name!r} 缺少同步插件：{plugin_file}")
    module_name = f"boss_profile_{profile.name}_{method}"
    spec = importlib.util.spec_from_file_location(module_name, plugin_file)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载同步插件：{plugin_file}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    if not callable(getattr(module, "sync_source", None)):
        raise TypeError(f"同步插件必须提供 sync_source()：{plugin_file}")
    return module.sync_source


def load_lock(lock_file: Path) -> dict:
    if lock_file.is_file():
        try:
            return json.loads(lock_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log(f"⚠ {lock_file} 内容损坏，将重建。")
    return {}


def _sync_git_source(
    source_id: str,
    spec: dict,
    entries: list[dict],
    lock_sources: dict,
    lock_installed: dict,
    registry_dir: Path,
    workdir: Path,
    check: bool,
    ref_cache: dict[tuple[str, str], tuple[str, str]] | None,
    ref_lock: threading.Lock | None,
    on_state: Callable[[str, str], None] | None = None,
) -> _GitSourceOutcome:
    """在工作线程中同步单个 Git 上游源，通过回调汇报实时阶段。"""
    outcome = _GitSourceOutcome(source_id=source_id)
    repo, ref, skills_dir = spec["repo"], spec["ref"], spec["skillsDir"]

    if on_state is not None:
        on_state(source_id, "checking")

    try:
        resolved_ref, commit = resolve_ref(repo, ref, cache=ref_cache, cache_lock=ref_lock)
    except RuntimeError as exc:
        outcome.logs.append(f"⚠ {source_id}: 无法查询上游（{exc}）。保留上次记录。")
        if source_id in lock_sources:
            outcome.source_meta = lock_sources[source_id]
        preserve_entries(entries, source_id, lock_installed, outcome.installed)
        outcome.needs_update = True
        return outcome

    outcome.source_meta = {
        "repo": repo,
        "ref": ref,
        "resolvedRef": resolved_ref,
        "commit": commit,
    }
    previous_commit = lock_sources.get(source_id, {}).get("commit")
    commit_changed = previous_commit != commit
    local_status = local_sync_status(entries, source_id, lock_installed, registry_dir)

    if not commit_changed and local_status is None:
        outcome.logs.append(f"✓ {source_id}: 已是最新 ({commit[:8]})")
        preserve_entries(entries, source_id, lock_installed, outcome.installed)
        return outcome

    reasons = []
    if previous_commit and commit_changed:
        reasons.append(f"需要更新（上游版本 {previous_commit[:8]} → {commit[:8]}）")
    elif not previous_commit and local_status is None:
        reasons.append(f"需要重新同步（尚无上游版本记录，当前版本 {commit[:8]}）")
    if local_status is not None:
        reasons.append(local_status)
    outcome.needs_update = True

    if check:
        outcome.logs.append(f"⚠ {source_id}: {'；'.join(reasons)}")
        preserve_entries(entries, source_id, lock_installed, outcome.installed)
        return outcome

    if on_state is not None:
        on_state(source_id, "downloading")

    outcome.logs.append(f"↓ {source_id}: {'；'.join(reasons)}")
    checkout = workdir / source_id
    has_suite = any(entry.get("skill") == "*" for entry in entries)
    if has_suite:
        subdirs = [skills_dir]
    else:
        subdirs = sorted({f"{skills_dir}/{entry['skill']}" for entry in entries})
    clone_sparse(repo, ref, subdirs, checkout)

    for entry in entries:
        if entry.get("skill") == "*":
            suite_root = checkout / skills_dir
            found_skills = (
                sorted(p for p in suite_root.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
                if suite_root.is_dir()
                else []
            )
            if not found_skills:
                outcome.logs.append(f"  ✗ {source_id}: 套件目录 ({skills_dir}) 下未找到任何有效技能")
                continue
            for skill_dir in found_skills:
                target_rel = f"{entry['to']}/{skill_dir.name}"
                target = target_dir(registry_dir, target_rel)
                copy_skill(skill_dir, target)
                outcome.installed[target_rel] = {
                    "from": source_id,
                    "skill": skill_dir.name,
                    "suite": entry["to"],
                    "digest": digest_dir(target),
                }
                outcome.touched.append(target_rel)
                outcome.logs.append(f"  + {target_rel}")
        else:
            source_dir = checkout / skills_dir / entry["skill"]
            if not (source_dir / "SKILL.md").is_file():
                outcome.logs.append(f"  ✗ {entry['skill']}: 上游没有 SKILL.md，已跳过")
                continue
            target = target_dir(registry_dir, entry["to"])
            copy_skill(source_dir, target)
            outcome.installed[entry["to"]] = {
                "from": source_id,
                "skill": entry["skill"],
                "digest": digest_dir(target),
            }
            outcome.touched.append(entry["to"])
            outcome.logs.append(f"  + {entry['to']}")

    return outcome


def sync_profile(
    profile: Profile,
    check: bool = False,
    jobs: int = DEFAULT_JOBS,
    ref_cache: dict[tuple[str, str], tuple[str, str]] | None = None,
    ref_lock: threading.Lock | None = None,
) -> bool:
    """同步一个 Profile，返回是否存在上游更新或本地差异。"""
    if not profile.manifest_file.is_file():
        raise FileNotFoundError(f"Profile {profile.name!r} 缺少清单：{profile.manifest_file}")

    log(f"\n📦 Profile: {profile.name}")
    manifest = json.loads(profile.manifest_file.read_text(encoding="utf-8"))
    sources: dict = manifest["sources"]
    install: list[dict] = manifest["install"]

    lock = load_lock(profile.lock_file)
    lock_sources: dict = lock.get("sources", {})
    lock_installed: dict = lock.get("installed", {})
    registry_dir = profile.synced_dir

    grouped: dict[str, list[dict]] = {}
    for entry in install:
        grouped.setdefault(entry["from"], []).append(entry)

    new_sources: dict = {}
    new_installed: dict = {}
    needs_update = False
    touched: list[str] = []

    workdir = Path(tempfile.mkdtemp(prefix=f"skills-sync-{profile.name}-"))
    try:
        git_items: list[tuple[str, dict, list[dict]]] = []
        custom_items: list[tuple[str, dict, list[dict]]] = []
        for source_id, entries in grouped.items():
            spec = sources[source_id]
            if spec.get("method", "git") == "git":
                git_items.append((source_id, spec, entries))
            else:
                custom_items.append((source_id, spec, entries))

        git_outcomes: dict[str, _GitSourceOutcome] = {}
        if git_items:
            progress = _SyncProgress([source_id for source_id, _, _ in git_items])
            progress.start()
            try:
                max_workers = max(1, min(jobs, len(git_items)))
                if max_workers == 1:
                    for source_id, spec, entries in git_items:
                        outcome = _sync_git_source(
                            source_id,
                            spec,
                            entries,
                            lock_sources,
                            lock_installed,
                            registry_dir,
                            workdir,
                            check,
                            ref_cache,
                            ref_lock,
                            on_state=progress.set_state,
                        )
                        git_outcomes[source_id] = outcome
                        progress.finish_source(source_id, outcome.logs)
                else:
                    with ThreadPoolExecutor(max_workers=max_workers) as pool:
                        future_to_source = {
                            pool.submit(
                                _sync_git_source,
                                source_id,
                                spec,
                                entries,
                                lock_sources,
                                lock_installed,
                                registry_dir,
                                workdir,
                                check,
                                ref_cache,
                                ref_lock,
                                progress.set_state,
                            ): source_id
                            for source_id, spec, entries in git_items
                        }
                        for future in as_completed(future_to_source):
                            source_id = future_to_source[future]
                            outcome = future.result()
                            git_outcomes[source_id] = outcome
                            progress.finish_source(source_id, outcome.logs)
            finally:
                progress.stop()

        # 按清单原顺序合并结果，保证 touched 与锁文件完全确定
        custom_index = 0
        for source_id, entries in grouped.items():
            spec = sources[source_id]
            method = spec.get("method", "git")
            if method != "git":
                sync_custom_source = load_profile_sync_source(profile, method)
                result = sync_custom_source(
                    REPO_ROOT,
                    source_id,
                    spec,
                    entries,
                    lock_installed,
                    registry_dir,
                    workdir / f"custom-{custom_index}",
                    check,
                )
                custom_index += 1
                new_sources[source_id] = result.source
                new_installed.update(result.installed)
                needs_update = result.needs_update or needs_update
                touched.extend(result.touched)
                continue

            outcome = git_outcomes[source_id]
            if outcome.source_meta is not None:
                new_sources[source_id] = outcome.source_meta
            new_installed.update(outcome.installed)
            needs_update = outcome.needs_update or needs_update
            touched.extend(outcome.touched)

        wanted = set(new_installed.keys())
        for stale_path in [path for path in lock_installed if path not in wanted]:
            stale_dir = target_dir(registry_dir, stale_path)
            if check:
                log(f"⚠ 已从清单移除：{stale_path}")
                needs_update = True
                continue
            if stale_dir.exists():
                shutil.rmtree(stale_dir)
                log(f"  - {stale_path}（已从清单移除）")
            touched.append(stale_path)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    if check:
        return needs_update

    profile.lock_file.parent.mkdir(parents=True, exist_ok=True)
    profile.lock_file.write_text(
        json.dumps(
            {
                "generatedBy": "boss (bin/sync_skills.py)",
                "sources": new_sources,
                "installed": new_installed,
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    if touched:
        log(f"\n本次变更 {len(touched)} 项：")
        for path in touched:
            log(f"  · {path}")
    else:
        log("\n没有变化。")
    return needs_update


def rebuild_system_context() -> None:
    """同步后顺带重新合成系统上下文；只合成不链接，失败不影响同步结果。"""
    try:
        for message in build_system(REPO_ROOT, link=False):
            log(message)
    except (OSError, ValueError) as exc:
        log(f"⚠ 系统上下文合成失败：{exc}")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="boss sync-skills",
        description="同步默认 Profile 及 config.json 中启用的私有 Profile",
    )
    parser.add_argument("--check", action="store_true", help="只检查更新，不写任何文件")
    parser.add_argument(
        "--only-private",
        action="store_true",
        help="只同步 config.json 中启用的私有 Profile，跳过默认 Profile",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=DEFAULT_JOBS,
        help=f"Git 上游源的最大并发数（默认 {DEFAULT_JOBS}）",
    )
    args = parser.parse_args()

    try:
        profiles = load_profiles(REPO_ROOT)
        if args.only_private:
            profiles = [profile for profile in profiles if profile.name != "default"]
            if not profiles:
                log("ℹ️  当前未启用任何私有 Profile，无需同步。")
                return 0
        needs_update = False
        ref_cache: dict[tuple[str, str], tuple[str, str]] = {}
        ref_lock = threading.Lock()
        for profile in profiles:
            needs_update = (
                sync_profile(
                    profile,
                    check=args.check,
                    jobs=max(1, args.jobs),
                    ref_cache=ref_cache,
                    ref_lock=ref_lock,
                )
                or needs_update
            )
    except (FileNotFoundError, KeyError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        log(f"❌ 同步失败：{exc}")
        return 1

    if not args.check:
        rebuild_system_context()

    if args.check:
        if needs_update:
            log("\n有技能需要下载、更新或重新同步。运行 boss sync-skills 进行同步。")
            return 1
        log("\n全部已是最新。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
