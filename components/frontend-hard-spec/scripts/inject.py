#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install universal frontend specs and curate native Trellis task context.

Self-contained: locates its own bundled assets/ via __file__, so it works regardless
of cwd. Stdlib-only. Safe by default (--dry-run); writes only under
.trellis/spec/frontend/ (atomic tempfile + fsync + os.replace, with snapshot
rollback on failure), the legacy compatibility catalog, the provider lock, and
explicitly selected Trellis task implement/check JSONL files through Trellis'
native task.py command.

Provider lock: install --confirm writes .provider-lock.json (schema_version:1,
provider_sha256, files[] with size+sha256). --verify-installed is read-only
byte-exact verification.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _protocol_frontmatter import parse_protocol_frontmatter, strip_frontmatter  # noqa: E402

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
# frontend has no selection dimensions (no stage/trigger/overlay/profile); the
# reason records how the spec entered the task context (default-baseline vs
# task-match) plus full byte/sha/provider integrity for byte-exact replay.
REASON_RE = re.compile(
    r"^frontend-hard-spec "
    r"id=(?P<id>[A-Za-z0-9:._-]+) "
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


def iter_meta_assets():
    """Return the meta/*.md elaboration files (Not part of the protocol map)."""
    meta_dir = ASSETS_DIR / "meta"
    if not meta_dir.is_dir():
        return []
    return sorted(p for p in meta_dir.iterdir() if p.is_file() and p.suffix == ".md")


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
        block, body = strip_frontmatter(text)
        if block is None:
            _fail(f"协议缺少 YAML frontmatter: {path.name}")
        parsed = parse_protocol_frontmatter(block)
        if parsed is None:
            _fail(f"frontmatter 解析失败: {path.name}")
        for key in ("id", "priority", "must", "must_not", "scope_hint"):
            if key not in parsed:
                _fail(f"frontmatter 缺少字段 {key}: {path.name}")
        if not re.match(r"^master:[a-z0-9-]+-protocol$", str(parsed["id"])):
            _fail(f"frontmatter id 非法: {path.name}: {parsed['id']}")
        if str(parsed["priority"]) not in ("P0", "P1", "P2"):
            _fail(f"frontmatter priority 非法: {path.name}")
        sections = [line[3:].strip() for line in body.splitlines() if line.startswith("## ")]
        if sections != REQUIRED_SECTIONS:
            _fail(f"协议章节不完整或顺序错误: {path.name}: {sections}")
    parse_universal_index(index_text)
    return docmap


@dataclass(frozen=True)
class InstallFile:
    source: Path
    target_relative: str
    size: int
    sha256: str


def _build_install_files(baseline_rows):
    """Build the ordered install-file set: protocols (flat) + meta (meta/)."""
    records: list[InstallFile] = []
    targets: set[str] = set()

    def _add(source: Path, target_relative: str) -> None:
        if target_relative in targets:
            _fail(f"多个 provider 文件映射到同一安装路径: {target_relative}")
        targets.add(target_relative)
        raw = _read_canonical(source)
        records.append(
            InstallFile(
                source=source,
                target_relative=target_relative,
                size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
        )

    for asset in iter_assets():
        _add(asset, asset.name)
    for meta in iter_meta_assets():
        _add(meta, f"meta/{meta.name}")
    return tuple(records)


def _provider_hash(records) -> str:
    """Stable digest of the ordered install-file set (mirrors backend)."""
    digest = hashlib.sha256()
    for record in sorted(records, key=lambda item: item.target_relative):
        raw = record.source.read_bytes()
        digest.update(record.target_relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.hexdigest()


def build_catalog(baseline_rows):
    """Validate assets + build the install-file catalog with provider_sha256."""
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    assets = iter_assets()
    validate_catalog(assets, index_text)
    install_files = _build_install_files(baseline_rows)
    return install_files, _provider_hash(install_files)


def _atomic_write(path: Path, raw: bytes) -> None:
    """tempfile + fsync + os.replace; refuse symlinks/reparse points (mirrors backend)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if _is_linklike(path):
        _fail(f"拒绝覆盖符号链接或 reparse point: {path}")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _lock_payload(install_files, provider_sha256: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "provider": PROVIDER_NAME,
        "provider_sha256": provider_sha256,
        "files": [
            {"path": item.target_relative, "bytes": item.size, "sha256": item.sha256}
            for item in install_files
        ],
    }


def _check_target_tree(root: Path) -> Path:
    """Resolve and validate the install target stays inside a non-linked project root."""
    target = (root / FRONTEND_TARGET).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        _fail(f"安装目标逃逸项目根: {target}")
    cursor = root.resolve()
    for part in FRONTEND_TARGET.parts:
        cursor = cursor / part
        if _is_linklike(cursor):
            _fail(f"安装路径不能经过符号链接或 reparse point: {cursor}")
    return target


def _unexpected_installed_paths(target: Path, install_files) -> list[str]:
    """List installed files not managed by the catalog (and fail on linked entries)."""
    if not target.exists():
        return []
    if not target.is_dir() or _is_linklike(target):
        _fail(f"安装目标必须是可信目录: {target}")
    expected = {item.target_relative for item in install_files}
    expected.add(LOCK_FILENAME)
    unexpected: list[str] = []
    for current, directory_names, file_names in os.walk(target, followlinks=False):
        current_path = Path(current)
        for name in list(directory_names):
            child = current_path / name
            if _is_linklike(child):
                _fail(f"安装目录中禁止链接或 reparse point: {child}")
        for name in file_names:
            child = current_path / name
            if _is_linklike(child):
                _fail(f"安装目录中禁止链接或 reparse point: {child}")
            relative = child.relative_to(target).as_posix()
            if relative not in expected:
                unexpected.append(relative)
    return sorted(unexpected)


def install_provider(root: Path, install_files, provider_sha256: str, confirm: bool):
    target = _check_target_tree(root)
    unexpected = _unexpected_installed_paths(target, install_files)
    changes: list[dict[str, str]] = []
    for record in install_files:
        destination = target / record.target_relative
        if destination.is_file() and not _is_linklike(destination):
            action = (
                "unchanged"
                if destination.read_bytes() == record.source.read_bytes()
                else "update"
            )
        elif destination.exists():
            _fail(f"安装目标不是普通文件: {destination}")
        else:
            action = "create"
        changes.append({"path": record.target_relative, "action": action})
    plan: dict[str, object] = {
        "mode": "install",
        "dry_run": not confirm,
        "target": FRONTEND_TARGET.as_posix(),
        "provider_sha256": provider_sha256,
        "files": changes,
        "unexpected_files": unexpected,
    }
    if not confirm:
        return plan
    if unexpected:
        _fail(f"安装目标含未受 provider catalog 管理的文件，拒绝覆盖或混装: {unexpected}")
    target.mkdir(parents=True, exist_ok=True)
    destinations = [target / record.target_relative for record in install_files]
    lock_path = target / LOCK_FILENAME
    destinations.append(lock_path)
    snapshots: dict[Path, bytes | None] = {}
    for destination in destinations:
        if destination.exists():
            if not destination.is_file() or _is_linklike(destination):
                _fail(f"安装目标不是可信普通文件: {destination}")
            snapshots[destination] = destination.read_bytes()
        else:
            snapshots[destination] = None
    try:
        for record in install_files:
            _atomic_write(target / record.target_relative, record.source.read_bytes())
        lock_raw = (
            json.dumps(_lock_payload(install_files, provider_sha256), ensure_ascii=False, indent=2, sort_keys=True)
            + "\n"
        ).encode("utf-8")
        _atomic_write(lock_path, lock_raw)
        verify_installed(root, install_files, provider_sha256)
    except (OSError, FrontendProviderError) as exc:
        restore_errors: list[str] = []
        for destination, original in snapshots.items():
            try:
                if original is None:
                    if destination.exists():
                        if not destination.is_file() or _is_linklike(destination):
                            raise OSError(f"回滚目标不再是可信普通文件: {destination}")
                        destination.unlink()
                else:
                    _atomic_write(destination, original)
            except (OSError, FrontendProviderError) as restore_exc:
                restore_errors.append(f"{destination}: {restore_exc}")
        if restore_errors:
            _fail(f"安装失败且回滚不完整: cause={exc}; restore_errors={restore_errors}")
        if isinstance(exc, FrontendProviderError):
            raise
        _fail(f"安装写入失败，已回滚: {exc}")
    plan["installed"] = True
    return plan


def verify_installed(root: Path, install_files, provider_sha256: str) -> dict[str, object]:
    target = _check_target_tree(root)
    unexpected = _unexpected_installed_paths(target, install_files)
    if unexpected:
        _fail(f"安装目录含 catalog 外文件: {unexpected}")
    lock_path = target / LOCK_FILENAME
    if not lock_path.is_file() or _is_linklike(lock_path):
        _fail(f"缺少可信 provider lock: {lock_path}")
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        _fail(f"provider lock 无效: {lock_path}: {exc}")
    expected_lock = _lock_payload(install_files, provider_sha256)
    if lock != expected_lock:
        _fail("provider lock 与当前 provider bytes/hash 不一致")
    verified_files = 0
    for record in install_files:
        installed = target / record.target_relative
        if not installed.is_file() or _is_linklike(installed):
            _fail(f"已安装文件缺失或为符号链接: {installed}")
        raw = installed.read_bytes()
        actual_sha256 = hashlib.sha256(raw).hexdigest()
        if len(raw) != record.size or actual_sha256 != record.sha256:
            _fail(
                f"已安装文件 bytes/hash 不一致: {record.target_relative}: "
                f"expected={record.size}/{record.sha256}, actual={len(raw)}/{actual_sha256}"
            )
        if raw != record.source.read_bytes():
            _fail(f"已安装文件不是 provider 的 byte-exact 副本: {record.target_relative}")
        verified_files += 1
    return {
        "mode": "verify-installed",
        "provider_sha256": provider_sha256,
        "verified_files": verified_files,
        "status": "ok",
    }


def curate_task_context(
    root: Path,
    task_dir: str,
    requested_ids,
    confirm: bool,
    context_mode: str,
    install_files,
    provider_sha256: str,
):
    """Add baseline and task-matched specs via native Trellis ``task.py add-context``.

    The reason string carries full byte/sha/provider integrity so a later
    ``--validate-context`` can prove the curated entry is byte-exact to the
    provider snapshot that installed it.
    """
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    docmap = parse_protocol_map(index_text)
    baseline_ids = parse_baseline_ids(index_text)
    # install_files target_relative is the path *inside* FRONTEND_TARGET
    # (e.g. "index.md", "meta/authority-and-priority.md"); curate selects by
    # filename so key the lookup the same way.
    by_target = {item.target_relative: item for item in install_files}
    selected_ids = []
    for did in [*baseline_ids, *requested_ids]:
        if did != "universal:index" and did not in docmap:
            _fail(f"未知协议 ID: {did}")
        if did not in selected_ids:
            selected_ids.append(did)

    task_script = root / ".trellis" / "scripts" / "task.py"
    if not task_script.is_file():
        _fail(f"未找到 Trellis 原生 task.py: {task_script}")
    modes = ["implement", "check"] if context_mode == "both" else [context_mode]
    plan = []
    for did in selected_ids:
        filename = "index.md" if did == "universal:index" else docmap[did]["filename"]
        installed = root / FRONTEND_TARGET / filename
        if not installed.is_file():
            _fail(f"规范尚未安装或缺失: {installed}")
        relative = (FRONTEND_TARGET / filename).as_posix()
        source_kind = "default-baseline" if did in baseline_ids else "task-match"
        record = by_target.get(filename)
        if record is None:
            _fail(f"curate 命中的 spec 不在 install catalog 中: {filename}")
        reason = _reason(did, source_kind, record, provider_sha256)
        for mode in modes:
            plan.append({"mode": mode, "id": did, "path": relative, "reason": reason})

    print(json.dumps({"task_dir": task_dir, "dry_run": not confirm, "entries": plan}, ensure_ascii=False, indent=2))
    if not confirm:
        eprint("[frontend-hard-spec] DRY-RUN：未修改 Trellis task context。")
        return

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
        completed = subprocess.run(command, cwd=root, text=True, capture_output=True, encoding="utf-8")
        if completed.returncode != 0:
            _fail(f"Trellis add-context 失败: {completed.stderr or completed.stdout}")
    validated = subprocess.run(
        [sys.executable, str(task_script), "validate", task_dir],
        cwd=root,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if validated.returncode != 0:
        _fail(f"Trellis context 校验失败: {validated.stderr or validated.stdout}")
    eprint(validated.stdout.rstrip())


def _reason(semantic_id: str, source_kind: str, record: InstallFile, provider_sha256: str) -> str:
    return (
        f"frontend-hard-spec "
        f"id={semantic_id} source={source_kind} "
        f"bytes={record.size} sha256={record.sha256} "
        f"provider_sha256={provider_sha256}"
    )


def _read_context_rows(jsonl_path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if not jsonl_path.is_file():
        return rows
    for line_number, line in enumerate(jsonl_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            _fail(f"任务 context 行必须是 JSON object: {jsonl_path}:{line_number}: {exc}")
        if not isinstance(data, dict):
            _fail(f"任务 context 行必须是 JSON object: {jsonl_path}:{line_number}")
        rows.append(data)
    return rows


def _validate_context_row(row: Mapping[str, object], entry, provider_sha256: str) -> None:
    reason = row.get("reason")
    if not isinstance(reason, str):
        _fail(f"任务 context reason 缺失: {entry['path']}")
    match = REASON_RE.fullmatch(reason)
    if not match:
        _fail(f"任务 context reason 格式或完整性字段错误: {entry['path']}")
    values = match.groupdict()
    expected_integrity = {
        "id": str(entry["id"]),
        "bytes": str(entry["bytes"]),
        "sha256": str(entry["sha256"]),
        "provider_sha256": provider_sha256,
    }
    actual_integrity = {key: values[key] for key in expected_integrity}
    if actual_integrity != expected_integrity:
        _fail(
            f"任务 context bytes/hash/provider 绑定错误: {entry['path']}: "
            f"expected={expected_integrity}, actual={actual_integrity}"
        )
    if values["source"] != entry["source"]:
        _fail(
            f"任务 context source 与 curate 不一致: {entry['path']}: "
            f"expected={entry['source']}, actual={values['source']}"
        )


def _verify_context(task_dir: Path, entries, modes, provider_sha256: str) -> None:
    for mode in modes:
        jsonl_path = task_dir / f"{mode}.jsonl"
        rows = _read_context_rows(jsonl_path)
        for entry in entries:
            matches = [row for row in rows if row.get("file") == entry["path"]]
            if len(matches) > 1:
                _fail(f"{mode}.jsonl 存在重复 canonical path: {entry['id']} -> {entry['path']}")
            if not matches:
                _fail(f"{mode}.jsonl 缺少 canonical path/semantic ID 绑定: {entry['id']} -> {entry['path']}")
            _validate_context_row(matches[0], entry, provider_sha256)


def plan_manifest(manifest_path: Path, baseline_rows):
    """Plan additions to the legacy/custom-hook compatibility catalog."""
    existing_files = set()
    lines = []
    if manifest_path.exists():
        for raw in manifest_path.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s:
                continue
            lines.append(s)
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            f = obj.get("file") or obj.get("path")
            if isinstance(f, str):
                existing_files.add(f.replace("\\", "/"))
    to_add = []
    for fname, reason in baseline_rows:
        fpath = MANIFEST_FILE_PREFIX + fname
        if fpath in existing_files:
            continue
        existing_files.add(fpath)
        to_add.append((fpath, reason))
    return lines, to_add


def main():
    ap = argparse.ArgumentParser(prog="frontend-hard-spec")
    ap.add_argument("--project-root", default=None, help="项目根绝对路径（默认自动探测）")
    ap.add_argument("--dry-run", action="store_true", help="默认行为：只预演不写入")
    ap.add_argument("--confirm", action="store_true", help="实际写入")
    ap.add_argument("--validate-catalog", action="store_true", help="只校验 provider catalog")
    ap.add_argument("--verify-installed", action="store_true", help="只读校验已安装 provider bytes/hash")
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

    try:
        if args.confirm and args.dry_run:
            _fail("--confirm 与 --dry-run 不能同时使用")
        mode_count = sum(bool(v) for v in (args.validate_catalog, args.verify_installed, args.curate_task))
        if mode_count > 1:
            _fail("--validate-catalog、--verify-installed 与 --curate-task 不能组合")
        if args.confirm and (args.validate_catalog or args.verify_installed):
            _fail("--validate-catalog 与 --verify-installed 是只读模式，不接受 --confirm")
        if not args.curate_task and (args.protocol or args.context_mode != "both"):
            _fail("--protocol/--context-mode 选择只用于 --curate-task")

        root = find_project_root(args.project_root)
        safety_check_root(root)

        baseline_rows = parse_universal_index((ASSETS_DIR / "index.md").read_text(encoding="utf-8"))
        install_files, provider_sha256 = build_catalog(baseline_rows)

        if args.validate_catalog:
            print(json.dumps({
                "mode": "validate-catalog",
                "provider": PROVIDER_NAME,
                "install_files": len(install_files),
                "provider_sha256": provider_sha256,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.verify_installed:
            result = verify_installed(root, install_files, provider_sha256)
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.curate_task:
            curate_task_context(
                root,
                args.curate_task,
                args.protocol,
                args.confirm,
                args.context_mode,
                install_files,
                provider_sha256,
            )
            return 0

        # default: install (or dry-run plan)
        fe_target = root / FRONTEND_TARGET
        manifest = root / MANIFEST_PATH
        existing_lines, to_add = plan_manifest(manifest, baseline_rows)

        plan = install_provider(root, install_files, provider_sha256, args.confirm)
        plan["target"] = FRONTEND_TARGET.as_posix()
        eprint(f"[frontend-hard-spec] 项目根: {root}")
        eprint(f"[frontend-hard-spec] 内置 universal 文件: {len(iter_assets())} 个")
        meta_assets = iter_meta_assets()
        eprint(f"[frontend-hard-spec] 内置 meta 文件: {len(meta_assets)} 个 -> {[m.name for m in meta_assets]}")
        eprint(f"[frontend-hard-spec] 目标目录: {fe_target}")
        eprint(f"[frontend-hard-spec] provider_sha256: {provider_sha256}")
        eprint(f"[frontend-hard-spec] 解析的默认基线 ({len(baseline_rows)}): {[f for f, _ in baseline_rows]}")
        eprint(f"[frontend-hard-spec] legacy/custom-hook compatibility catalog: {manifest}")
        eprint(f"[frontend-hard-spec]   既有行 {len(existing_lines)}；待追加兼容基线行 {len(to_add)}")
        for f, r in to_add:
            eprint(f"    + {f}  ({r})" if r else f"    + {f}")
        print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))

        if not args.confirm:
            eprint("[frontend-hard-spec] DRY-RUN：未写入。确认后加 --confirm 执行。")
            return 0

        # legacy compatibility catalog (not part of provider lock; advisory only)
        new_lines = list(existing_lines)
        for f, r in to_add:
            obj = {"file": f}
            if r:
                obj["reason"] = r
            new_lines.append(json.dumps(obj, ensure_ascii=False))
        manifest.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(manifest, ("\n".join(new_lines) + "\n").encode("utf-8"))
        eprint(f"[frontend-hard-spec] 兼容 catalog 已更新：追加 {len(to_add)} 行，总计 {len(new_lines)} 行。")
        return 0
    except FrontendProviderError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
