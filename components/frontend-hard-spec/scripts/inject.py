#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seed universal frontend specs and curate native Trellis task context.

Self-contained: locates its own bundled assets/ via __file__, so it works regardless
of cwd. Stdlib-only. Safe by default (--dry-run); writes only under
.trellis/spec/frontend/ (atomic tempfile + fsync + os.replace, with snapshot
rollback on failure), the legacy compatibility catalog, and explicitly selected
Trellis task implement/check JSONL files through Trellis' native task.py command.

Writable-spec model: `.trellis/spec/frontend/` is the project's own spec
directory. This script performs the initial injection of the universal protocol
set and afterwards only fills in MISSING protocol files - it never overwrites an
existing one, because the project maintains its spec by editing those numbered
protocol files in place. Pass --refresh-protocols to deliberately overwrite them
with current provider bytes. It writes no provider lock and never removes or
rejects project-added spec files. --verify-installed checks only that the
provider's protocol files are present, reporting in-place project edits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

# Force UTF-8 stdout on Windows so Chinese output is readable (matches other hooks).
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass

# --- locations relative to this script (do NOT hardcode project paths) ---
SKILL_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_DIR / "assets" / "universal"

# --- target layout inside the project ---
FRONTEND_LAYER = "frontend"
FRONTEND_TARGET = Path(".trellis") / "spec" / FRONTEND_LAYER
MANIFEST_PATH = Path(".trellis") / "spec" / "spec-manifest.jsonl"
MANIFEST_FILE_PREFIX = f".trellis/spec/{FRONTEND_LAYER}/"
LOCK_FILENAME = ".provider-lock.json"
PROVIDER_NAME = "frontend-hard-spec"

# Windows reparse-point attribute bit (mirrors backend-hard-spec inject.py).
FILE_ATTRIBUTE_REPARSE_POINT = 0x400

BASELINE_HEADING = "默认注入基线"
TABLE_NUM_RE = re.compile(r"^\d{1,3}$")
TABLE_PRIO_RE = re.compile(r"^P[012]$")
DOCID_RE = re.compile(r"^[A-Za-z][\w-]*:[\w-]+$")
PROTOCOL_FILE_RE = re.compile(r"^(?P<number>\d{2,3})-[a-z0-9-]+-protocol\.md$")
REQUIRED_SECTIONS = [
    "Scope",
    "Non-Scope",
    "Terms",
    "MUST",
    "MUST NOT",
    "SHOULD",
    "Contract",
    "Checklist",
    "Examples",
    "Anti-patterns",
    "Ownership",
    "Change Policy",
]
# The reason carries source plus full byte/sha/provider integrity for byte-exact
# replay. source records how the spec entered the task context:
# default-baseline (baseline protocol) or task-match (explicit --protocol).
REASON_RE = re.compile(
    r"^frontend-hard-spec "
    r"id=(?P<id>[A-Za-z0-9:._-]+) "
    r"semantic_id=(?P<semantic_id>universal:[a-z0-9-]+) "
    r"master_id=(?P<master_id>master:[a-z0-9-]+|none) "
    r"path=(?P<path>\.trellis/spec/frontend/[A-Za-z0-9._/-]+) "
    r"source=(?P<source>default-baseline|task-match) "
    r"bytes=(?P<bytes>\d+) "
    r"sha256=(?P<sha256>[0-9a-f]{64}) "
    r"provider_sha256=(?P<provider_sha256>[0-9a-f]{64})$"
)


class FrontendProviderError(ValueError):
    """Raised on catalog/install/verify/curate failures (mirrors backend ProviderError)."""


def _fail(message: str) -> None:
    raise FrontendProviderError(f"[frontend-hard-spec] {message}")


def eprint(*a):
    print(*a, file=sys.stderr)


def _is_linklike(path: Path) -> bool:
    """True for symlinks and Windows reparse points (mirrors backend inject.py)."""
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(attributes & FILE_ATTRIBUTE_REPARSE_POINT)


def find_project_root(explicit):
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            _fail(f"--project-root 不存在或不是目录: {explicit}")
        if _is_linklike(Path(explicit)):
            _fail(f"--project-root 不能是链接或 reparse point: {explicit}")
        return p
    cur = Path.cwd().resolve()
    for cand in [cur, *cur.parents]:
        if (cand / ".git").exists() or (cand / ".trellis").exists():
            return cand
    return cur


def safety_check_root(path: Path):
    resolved = path.resolve()
    if resolved == resolved.parent:
        _fail("项目根解析到文件系统根目录，拒绝。")
    if _is_linklike(path):
        _fail(f"项目根是符号链接或 reparse point: {path}")


def parse_protocol_map(index_text: str):
    """Return and validate doc-id metadata parsed from the protocol map."""
    docmap = {}
    numbers = set()
    filenames = set()
    for line in index_text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 5:
            continue
        num, prio, docid_cell, fname_cell, resp = cells[:5]
        if not (TABLE_NUM_RE.match(num) and TABLE_PRIO_RE.match(prio)):
            continue
        docid = docid_cell.strip("`").strip()
        fname = fname_cell.strip("`").strip()
        if DOCID_RE.match(docid) and fname.endswith(".md"):
            if docid in docmap:
                _fail(f"index 存在重复文档 ID: {docid}")
            if num in numbers:
                _fail(f"index 存在重复编号: {num}")
            if fname in filenames:
                _fail(f"index 存在重复文件名: {fname}")
            numbers.add(num)
            filenames.add(fname)
            docmap[docid] = {"filename": fname, "reason": resp, "priority": prio, "number": num}
    if not docmap:
        _fail("index 未解析出任何协议地图条目。")
    return docmap


def parse_baseline_ids(index_text: str):
    """Return ordered semantic IDs from the default-baseline code block."""
    passed_heading = False
    in_block = False
    ids = []
    for line in index_text.splitlines():
        if line.strip() == f"## {BASELINE_HEADING}":
            passed_heading = True
            continue
        if not passed_heading:
            continue
        stripped = line.strip()
        if stripped.startswith("```"):
            in_block = not in_block
            continue
        if in_block:
            if DOCID_RE.match(stripped):
                ids.append(stripped)
        elif stripped.startswith("#"):
            break
    if not ids:
        _fail("未能从 index.md 解析默认注入基线，拒绝继续。")
    return ids


def parse_universal_index(index_text: str):
    """Return ordered ``(filename, reason)`` rows for the default baseline."""
    docmap = parse_protocol_map(index_text)
    rows = []
    for did in parse_baseline_ids(index_text):
        if did == "universal:index":
            rows.append(("index.md", "通用前端协议总入口/索引"))
            continue
        if did not in docmap:
            _fail(f"默认基线引用未知文档 ID: {did}")
        meta = docmap[did]
        rows.append((meta["filename"], f"{did} - {meta['reason']}"))
    return rows


def iter_assets():
    if not ASSETS_DIR.is_dir():
        _fail(f"找不到内置资产目录: {ASSETS_DIR}")
    files = sorted(p for p in ASSETS_DIR.iterdir() if p.is_file() and p.suffix == ".md")
    if not files:
        _fail(f"内置资产目录为空: {ASSETS_DIR}")
    return files


def _read_canonical(path: Path) -> bytes:
    """Read a provider asset with encoding/line-ending validation (mirrors backend)."""
    if not path.is_file() or _is_linklike(path):
        _fail(f"provider 文件缺失或为符号链接: {path}")
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        _fail(f"文件必须为 UTF-8 无 BOM: {path}")
    if b"\r" in raw:
        _fail(f"文件必须使用 LF 换行: {path}")
    if not raw.endswith(b"\n"):
        _fail(f"文件必须以换行结束: {path}")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _fail(f"文件不是有效 UTF-8: {path}: {exc}")
    return raw


def validate_catalog(assets, index_text: str):
    """Fail closed when index, files, encoding, or protocol structure drift."""
    docmap = parse_protocol_map(index_text)
    actual = {path.name for path in assets if path.name != "index.md"}
    expected = {meta["filename"] for meta in docmap.values()}
    invalid_names = sorted(name for name in actual if not PROTOCOL_FILE_RE.match(name))
    if invalid_names:
        _fail(f"非法协议文件名: {invalid_names}")
    if actual != expected:
        missing = sorted(expected - actual)
        orphaned = sorted(actual - expected)
        _fail(f"index 与协议文件不一致；缺失={missing}，孤儿={orphaned}")
    for path in assets:
        _read_canonical(path)
        if path.name == "index.md":
            continue
        text = path.read_text(encoding="utf-8")
        sections = [line[3:].strip() for line in text.splitlines() if line.startswith("## ")]
        if sections != REQUIRED_SECTIONS:
            _fail(f"协议章节不完整或顺序错误: {path.name}: {sections}")
    parse_universal_index(index_text)
    build_identity_map(docmap)
    return docmap


@dataclass(frozen=True)
class InstallFile:
    """A single file to install, with its deterministic target relative path."""

    source: Path
    target_relative: str
    size: int
    sha256: str


@dataclass(frozen=True)
class SpecIdentity:
    """One-to-one bridge between provider, runtime, and installed path IDs."""

    universal_id: str
    master_id: str
    path: str


def build_identity_map(docmap: Mapping[str, Mapping[str, str]]) -> tuple[SpecIdentity, ...]:
    """Build and validate ``universal_id <-> master_id <-> path`` identities."""
    identities: list[SpecIdentity] = []
    universal_ids: set[str] = set()
    master_ids: set[str] = set()
    paths: set[str] = set()
    for universal_id, metadata in docmap.items():
        if not universal_id.startswith("universal:"):
            _fail(f"frontend protocol ID 必须使用 universal: 前缀: {universal_id}")
        filename = str(metadata["filename"])
        match = PROTOCOL_FILE_RE.fullmatch(filename)
        if not match:
            _fail(f"协议文件名无法建立 identity mapping: {filename}")
        stem = Path(filename).stem
        semantic = stem.split("-", 1)[1] if "-" in stem else stem
        expected_universal = f"universal:{semantic}"
        if universal_id != expected_universal:
            _fail(
                "universal ID 与文件语义不一致: "
                f"id={universal_id}, expected={expected_universal}, file={filename}"
            )
        master_id = f"master:{semantic}"
        path = (FRONTEND_TARGET / filename).as_posix()
        if universal_id in universal_ids or master_id in master_ids or path in paths:
            _fail(
                "frontend identity mapping 非一一对应: "
                f"universal_id={universal_id}, master_id={master_id}, path={path}"
            )
        universal_ids.add(universal_id)
        master_ids.add(master_id)
        paths.add(path)
        identities.append(SpecIdentity(universal_id, master_id, path))
    return tuple(identities)


def _provider_hash(install_files: Sequence[InstallFile]) -> str:
    lines = []
    for entry in sorted(install_files, key=lambda e: e.target_relative):
        lines.append(f"{entry.target_relative}:{entry.sha256}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _atomic_write(path: Path, raw: bytes) -> None:
    """Atomic write via tempfile + fsync + os.replace (mirrors backend)."""
    path = path.resolve()
    if path.exists() and _is_linklike(path):
        _fail(f"写入目标是符号链接或 reparse point: {path}")
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _collect_install_files(assets: Iterable[Path]) -> tuple[InstallFile, ...]:
    install_files: list[InstallFile] = []
    for path in assets:
        raw = _read_canonical(path)
        install_files.append(
            InstallFile(
                source=path,
                target_relative=path.name,
                size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
        )
    return tuple(install_files)


def install_provider(
    root: Path,
    install_files: Sequence[InstallFile],
    provider_sha256: str,
    confirm: bool,
    refresh_protocols: bool = False,
):
    """Seed the universal protocol set into the project's spec directory.

    Non-destructive by default: a protocol file that already exists is LEFT
    ALONE, even when its bytes differ from the provider's. The project maintains
    its spec by editing these numbered protocol files in place, so overwriting
    them would silently destroy project rules.

    Pass ``refresh_protocols=True`` to deliberately overwrite existing protocol
    files with the current provider bytes (discarding project edits to them).
    """
    target = root / FRONTEND_TARGET
    lock_path = target / LOCK_FILENAME
    manifest = root / MANIFEST_PATH

    created: list[str] = []
    kept: list[str] = []
    refreshed: list[str] = []
    for record in install_files:
        destination = target / record.target_relative
        if destination.is_file() and not _is_linklike(destination):
            if destination.read_bytes() == record.source.read_bytes():
                kept.append(record.target_relative)
            elif refresh_protocols:
                refreshed.append(record.target_relative)
            else:
                kept.append(record.target_relative)
        else:
            created.append(record.target_relative)

    if not confirm:
        return {
            "dry_run": True,
            "target": str(target),
            "files": [record.target_relative for record in install_files],
            "created": created,
            "kept": kept,
            "refreshed": refreshed,
            "refresh_protocols": refresh_protocols,
            "provider_sha256": provider_sha256,
        }

    if target.exists() and _is_linklike(target):
        _fail(f"安装目标目录是符号链接或 reparse point: {target}")
    target.mkdir(parents=True, exist_ok=True)
    write_set = set(created) | set(refreshed)
    for record in install_files:
        if record.target_relative not in write_set:
            continue
        destination = target / record.target_relative
        if destination.exists() and _is_linklike(destination):
            _fail(f"安装目标是符号链接或 reparse point: {destination}")
        _atomic_write(destination, record.source.read_bytes())

    # Writable-spec model: no provider lock is written. `.trellis/spec/frontend/`
    # is the project's own spec directory - this script only seeds missing
    # protocol files and leaves every existing/project-added file untouched.
    if lock_path.is_file() and not _is_linklike(lock_path):
        lock_path.unlink()
    verify_installed(root, install_files, provider_sha256)

    # Update legacy/custom-hook compatibility catalog.
    existing_lines: list[str] = []
    existing_files: set[str] = set()
    if manifest.exists():
        for raw in manifest.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s:
                continue
            existing_lines.append(s)
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            f = obj.get("file") or obj.get("path")
            if isinstance(f, str):
                existing_files.add(f.replace("\\", "/"))

    new_lines = list(existing_lines)
    for record in install_files:
        fpath = MANIFEST_FILE_PREFIX + record.target_relative
        if fpath in existing_files:
            continue
        existing_files.add(fpath)
        new_lines.append(json.dumps({"file": fpath}, ensure_ascii=False))
    manifest.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(manifest, ("\n".join(new_lines) + "\n").encode("utf-8"))

    return {
        "dry_run": False,
        "target": str(target),
        "files": [record.target_relative for record in install_files],
        "created": created,
        "kept": kept,
        "refreshed": refreshed,
        "refresh_protocols": refresh_protocols,
        "provider_sha256": provider_sha256,
    }


def verify_installed(root: Path, install_files: Sequence[InstallFile], provider_sha256: str) -> dict[str, object]:
    """Report how the installed spec directory relates to the provider catalog.

    Writable-spec model: the project owns `.trellis/spec/frontend/`, maintains its
    spec by editing the numbered protocol files in place, and may add its own
    files. So a protocol whose bytes differ from the provider's is an EXPECTED
    project edit, reported as ``project_edited_files`` rather than an error.
    A genuinely missing protocol file is still a failure - re-run install to
    seed it.
    """
    target = root / FRONTEND_TARGET
    expected = {record.target_relative: record.sha256 for record in install_files}
    missing = []
    project_edited: list[str] = []
    pristine = 0
    for target_relative, expected_sha in expected.items():
        installed = target / target_relative
        if not installed.is_file() or _is_linklike(installed):
            missing.append(target_relative)
            continue
        if hashlib.sha256(installed.read_bytes()).hexdigest() != expected_sha:
            project_edited.append(target_relative)
        else:
            pristine += 1
    if missing:
        _fail(f"provider 协议文件缺失（重跑安装可补齐）: {missing}")
    project_files = sorted(
        p.name
        for p in target.iterdir()
        if p.is_file() and p.name not in expected and p.name != LOCK_FILENAME
    )
    return {
        "ok": True,
        "status": "ok",
        "provider_sha256": provider_sha256,
        "files": len(install_files),
        "verified_files": len(install_files),
        "pristine_files": pristine,
        "project_edited_files": sorted(project_edited),
        "project_files": project_files,
    }


def _reason(
    entry: InstallFile,
    provider_sha256: str,
    source: str,
    semantic_id: str,
    master_id: str | None,
) -> str:
    relative = (FRONTEND_TARGET / entry.target_relative).as_posix()
    return (
        f"frontend-hard-spec "
        f"id={entry.target_relative} "
        f"semantic_id={semantic_id} "
        f"master_id={master_id or 'none'} "
        f"path={relative} "
        f"source={source} "
        f"bytes={entry.size} "
        f"sha256={entry.sha256} "
        f"provider_sha256={provider_sha256}"
    )


def _validate_context_row(row: Mapping[str, object], entry: InstallFile, provider_sha256: str) -> None:
    reason = str(row.get("reason", ""))
    match = REASON_RE.fullmatch(reason)
    if not match:
        _fail(f"curated reason 格式不匹配 REASON_RE: {reason!r}")
    if match.group("id") != entry.target_relative:
        _fail(f"curated reason id 不匹配: {match.group('id')} vs {entry.target_relative}")
    if entry.target_relative == "index.md":
        expected_semantic = "universal:index"
        expected_master = "none"
    else:
        stem = Path(entry.target_relative).stem
        semantic = stem.split("-", 1)[1] if "-" in stem else stem
        expected_semantic = f"universal:{semantic}"
        expected_master = f"master:{semantic}"
    if match.group("semantic_id") != expected_semantic:
        _fail(f"curated reason semantic_id 不匹配: {entry.target_relative}")
    if match.group("master_id") != expected_master:
        _fail(f"curated reason master_id 不匹配: {entry.target_relative}")
    expected_path = (FRONTEND_TARGET / entry.target_relative).as_posix()
    if match.group("path") != expected_path:
        _fail(f"curated reason path 不匹配: {match.group('path')} vs {expected_path}")
    if match.group("sha256") != entry.sha256:
        _fail(f"curated reason sha256 不匹配: {entry.target_relative}")
    if match.group("provider_sha256") != provider_sha256:
        _fail(f"curated reason provider_sha256 不匹配: {entry.target_relative}")


def _verify_context(root: Path, task_dir: Path, entries: Sequence[InstallFile], modes: Sequence[str], provider_sha256: str) -> None:
    # task_dir is the repository-relative path (e.g. .trellis/tasks/07-15-context-test).
    task_path = root / task_dir
    for mode in modes:
        jsonl_path = task_path / f"{mode}.jsonl"
        if not jsonl_path.is_file():
            _fail(f"任务 {mode}.jsonl 不存在: {jsonl_path}")
        rows = []
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
        matches = {str(row.get("file")): row for row in rows}
        for entry in entries:
            installed_path = FRONTEND_TARGET / entry.target_relative
            relative = installed_path.as_posix()
            if relative not in matches:
                _fail(f"{mode}.jsonl 缺少条目: {relative}")
            _validate_context_row(matches[relative], entry, provider_sha256)


def _verify_binding(task_path: Path, identities: Sequence[SpecIdentity]) -> None:
    task_json = task_path / "task.json"
    try:
        data = json.loads(task_json.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        _fail(f"无法验证 task.json spec binding: {exc}")
    binding = data.get("spec_binding") if isinstance(data, dict) else None
    if not isinstance(binding, dict):
        _fail("task.json 缺少 spec_binding")
    protocols = binding.get("protocols")
    if not isinstance(protocols, list):
        _fail("task.json.spec_binding.protocols 不是列表")
    rows = binding.get("frontend_identities")
    if not isinstance(rows, list):
        _fail("task.json.spec_binding.frontend_identities 不是列表")
    by_master: dict[str, Mapping[str, object]] = {}
    seen_universal: set[str] = set()
    seen_paths: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            _fail("frontend_identities 含非对象条目")
        master_id = str(row.get("master_id", ""))
        universal_id = str(row.get("universal_id", ""))
        path = str(row.get("path", ""))
        if (
            not master_id
            or master_id in by_master
            or not universal_id
            or universal_id in seen_universal
            or not path
            or path in seen_paths
        ):
            _fail("frontend_identities 不是 universal/master/path 一一映射")
        by_master[master_id] = row
        seen_universal.add(universal_id)
        seen_paths.add(path)
    for identity in identities:
        if identity.master_id not in protocols:
            _fail(f"spec_binding.protocols 缺少条目: {identity.master_id}")
        row = by_master.get(identity.master_id)
        expected = {
            "universal_id": identity.universal_id,
            "master_id": identity.master_id,
            "path": identity.path,
        }
        if row is None or any(row.get(key) != value for key, value in expected.items()):
            _fail(f"frontend identity binding 不匹配: {expected}")


def _task_path(root: Path, task_dir: str) -> Path:
    candidate = Path(task_dir)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    tasks_root = (root / ".trellis" / "tasks").resolve()
    if resolved == tasks_root or tasks_root not in resolved.parents:
        _fail(f"task dir 必须位于 .trellis/tasks 下: {task_dir}")
    return resolved


def _restore_snapshot(snapshot: Mapping[Path, bytes | None]) -> None:
    for path, raw in snapshot.items():
        if raw is None:
            if path.exists():
                path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, raw)


def _legacy_reason_migrations(
    task_path: Path, plan: list[dict], *, apply: bool
) -> list[dict]:
    """Detect (and optionally apply) legacy-reason migrations for files in ``plan``.

    DEF-POM-003: Trellis ``add-context`` de-duplicates by file without
    replacing the existing reason, so a legacy human-readable reason blocks
    ``REASON_RE`` validation with no migration path -- the task cannot be
    legally bound. This replaces such reasons with the canonical plan reason,
    inside the curate transaction (snapshot rollback applies on failure).

    Only files present in ``plan`` (i.e. being curated) are touched; reasons
    for any other file (user-defined or unrelated) are never overwritten.
    Returns the list of ``{mode, file}`` migrations detected or applied.
    """
    new_reason_by_path = {entry["path"]: entry["reason"] for entry in plan}
    modes = sorted({entry["mode"] for entry in plan})
    migrations: list[dict] = []
    for mode in modes:
        jsonl_path = task_path / f"{mode}.jsonl"
        if not jsonl_path.is_file():
            continue
        original_lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        rebuilt: list[str] = []
        changed = False
        for line in original_lines:
            stripped = line.strip()
            if not stripped:
                rebuilt.append(line)
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError:
                rebuilt.append(line)
                continue
            file_path = str(row.get("file", ""))
            if file_path in new_reason_by_path and not REASON_RE.fullmatch(
                str(row.get("reason", ""))
            ):
                migrations.append({"mode": mode, "file": file_path})
                if apply:
                    row["reason"] = new_reason_by_path[file_path]
                    rebuilt.append(
                        json.dumps(row, ensure_ascii=False, sort_keys=True)
                    )
                    changed = True
                else:
                    rebuilt.append(line)
            else:
                rebuilt.append(line)
        if apply and changed:
            raw = "\n".join(rebuilt).rstrip("\n") + "\n"
            _atomic_write(jsonl_path, raw.encode("utf-8"))
    return migrations


def curate_task_context(
    root: Path,
    task_dir: str,
    requested_ids: Sequence[str],
    confirm: bool,
    context_mode: str,
):
    """Add baseline and task-matched specs via native Trellis ``task.py add-context``."""
    assets = iter_assets()
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    docmap = validate_catalog(assets, index_text)
    identity_by_universal = {
        identity.universal_id: identity for identity in build_identity_map(docmap)
    }
    baseline_ids = parse_baseline_ids(index_text)

    selected_entries: list[InstallFile] = []
    install_files = _collect_install_files(assets)
    index_entry = next((e for e in install_files if e.target_relative == "index.md"), None)
    if index_entry is None:
        _fail("index.md 不在安装文件列表中")

    # Provider hash is always the full catalog hash, not the selected subset.
    provider_sha256 = _provider_hash(install_files)

    # Baseline always includes index.md first.
    selected_entries.append(index_entry)
    selected_ids = ["universal:index"]

    def _entry_for_id(did: str) -> InstallFile:
        if did == "universal:index":
            return index_entry
        if did not in docmap:
            _fail(f"未知协议 ID: {did}")
        filename = docmap[did]["filename"]
        entry = next((e for e in install_files if e.target_relative == filename), None)
        if entry is None:
            _fail(f"协议文件未找到: {filename}")
        return entry

    for did in baseline_ids:
        if did == "universal:index":
            continue
        entry = _entry_for_id(did)
        if entry.target_relative not in {e.target_relative for e in selected_entries}:
            selected_entries.append(entry)
            selected_ids.append(did)

    for did in requested_ids:
        if did == "universal:index":
            continue
        entry = _entry_for_id(did)
        if entry.target_relative not in {e.target_relative for e in selected_entries}:
            selected_entries.append(entry)
            selected_ids.append(did)

    task_script = root / ".trellis" / "scripts" / "task.py"
    if not task_script.is_file():
        _fail(f"未找到 Trellis 原生 task.py: {task_script}")

    modes = ["implement", "check"] if context_mode == "both" else [context_mode]

    plan = []
    for did, entry in zip(selected_ids, selected_entries):
        source = "default-baseline" if did in baseline_ids else "task-match"
        identity = identity_by_universal.get(did)
        reason = _reason(
            entry,
            provider_sha256,
            source,
            did,
            identity.master_id if identity else None,
        )
        installed = root / FRONTEND_TARGET / entry.target_relative
        if not installed.is_file():
            _fail(f"规范尚未安装或缺失: {installed}")
        relative = (FRONTEND_TARGET / entry.target_relative).as_posix()
        for mode in modes:
            plan.append({
                "mode": mode,
                "universal_id": did,
                "master_id": identity.master_id if identity else None,
                "path": relative,
                "reason": reason,
            })

    selected_identities = [
        identity_by_universal[did]
        for did in selected_ids
        if did in identity_by_universal
    ]

    task_path = _task_path(root, task_dir)
    legacy_migrations = _legacy_reason_migrations(task_path, plan, apply=False)
    print(json.dumps({
        "task_dir": task_dir,
        "dry_run": not confirm,
        "entries": plan,
        "legacy_migrations": legacy_migrations,
        "spec_bindings": [
            {
                "universal_id": identity.universal_id,
                "master_id": identity.master_id,
                "path": identity.path,
            }
            for identity in selected_identities
        ],
    }, ensure_ascii=False, indent=2))
    if not confirm:
        eprint("[frontend-hard-spec] DRY-RUN：未修改 Trellis task context。")
        return
    transaction_files = [task_path / "task.json", *[task_path / f"{mode}.jsonl" for mode in modes]]
    snapshot = {
        path: path.read_bytes() if path.is_file() else None
        for path in transaction_files
    }
    try:
        for entry in plan:
            command = [
                sys.executable,
                str(task_script),
                "add-context",
                task_dir,
                entry["mode"],
                entry["path"],
                entry["reason"],
            ]
            completed = subprocess.run(
                command, cwd=root, text=True, capture_output=True, encoding="utf-8"
            )
            if completed.returncode != 0:
                _fail(f"Trellis add-context 失败: {completed.stderr or completed.stdout}")

        # DEF-POM-003: add-context de-duplicates by file without replacing the
        # reason, so legacy human-readable reasons must be migrated to the
        # canonical REASON_RE format before validation or the task cannot be
        # legally bound. Runs inside the snapshot-protected transaction.
        _legacy_reason_migrations(task_path, plan, apply=True)

        if selected_identities:
            bound = subprocess.run(
                [
                    sys.executable,
                    str(task_script),
                    "bind-spec",
                    task_dir,
                    *[identity.master_id for identity in selected_identities],
                ],
                cwd=root,
                text=True,
                capture_output=True,
                encoding="utf-8",
            )
            if bound.returncode != 0:
                _fail(
                    "Trellis bind-spec 失败；请先运行 install_spec_enforcement --confirm: "
                    f"{bound.stderr or bound.stdout}"
                )

        _verify_context(root, task_path.relative_to(root), selected_entries, modes, provider_sha256)
        _verify_binding(task_path, selected_identities)

        validated = subprocess.run(
            [sys.executable, str(task_script), "validate", task_dir],
            cwd=root,
            text=True,
            capture_output=True,
            encoding="utf-8",
        )
        if validated.returncode != 0:
            _fail(f"Trellis context 校验失败: {validated.stderr or validated.stdout}")
    except Exception:
        _restore_snapshot(snapshot)
        raise
    print(validated.stdout.rstrip())


def build_catalog() -> tuple[tuple[InstallFile, ...], str]:
    assets = iter_assets()
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    validate_catalog(assets, index_text)
    install_files = _collect_install_files(assets)
    provider_sha256 = _provider_hash(install_files)
    return install_files, provider_sha256


def main() -> int:
    ap = argparse.ArgumentParser(prog="frontend-hard-spec")
    ap.add_argument("--project-root", default=None, help="项目根绝对路径（默认自动探测）")
    ap.add_argument("--dry-run", action="store_true", help="默认行为：只预演不写入")
    ap.add_argument("--confirm", action="store_true", help="实际写入")
    ap.add_argument("--verify-installed", action="store_true", help="只读校验 provider 协议文件是否齐全（项目就地编辑与自有文件只做报告）")
    ap.add_argument(
        "--refresh-protocols",
        action="store_true",
        help="用 provider 当前字节覆盖已存在的协议文件（会丢弃项目对这些文件的就地维护，默认不覆盖）",
    )
    ap.add_argument("--curate-task", help="不安装；为指定 Trellis task 编排 implement/check 上下文")
    ap.add_argument(
        "--protocol",
        action="append",
        default=[],
        help="任务命中的额外 semantic ID；可重复，默认基线始终自动加入",
    )
    ap.add_argument(
        "--context-mode",
        choices=("implement", "check", "both"),
        default="both",
        help="编排到 implement、check 或两者（默认 both）",
    )
    args = ap.parse_args()

    if args.verify_installed and (args.confirm or args.dry_run or args.curate_task):
        ap.error("--verify-installed 与 --confirm/--dry-run/--curate-task 互斥")
    if args.dry_run and args.confirm:
        ap.error("--dry-run 与 --confirm 互斥")
    if args.curate_task and args.dry_run:
        ap.error("--curate-task 与 --dry-run 互斥")
    if args.refresh_protocols and (args.verify_installed or args.curate_task):
        ap.error("--refresh-protocols 只用于安装模式")

    root = find_project_root(args.project_root)
    safety_check_root(root)

    try:
        if args.curate_task:
            curate_task_context(root, args.curate_task, args.protocol, args.confirm, args.context_mode)
            return 0

        install_files, provider_sha256 = build_catalog()

        if args.verify_installed:
            result = verify_installed(root, install_files, provider_sha256)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        plan = install_provider(
            root, install_files, provider_sha256, args.confirm, args.refresh_protocols
        )
        plan["provider_sha256"] = provider_sha256
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        if not args.confirm:
            eprint("[frontend-hard-spec] DRY-RUN：未写入。确认后加 --confirm 执行。")
        return 0
    except FrontendProviderError as exc:
        eprint(str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
