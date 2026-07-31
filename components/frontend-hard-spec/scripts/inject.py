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
# v3 snapshot batch 2 (structure v11) adds stage/trigger/criticality/injection_mode
# selection dimensions to the frontend protocol frontmatter (mirroring backend).
# criticality aligns with the backend vocabulary; priority (P0/P1/P2) is retained
# alongside it for TL;DR display. stages/triggers drive _select_protocols filtering.
STAGES = ("prepare", "implement", "check", "release")
INJECTION_MODES = ("always", "triggered", "reference")
CRITICALITIES = ("critical", "standard", "advisory")
CRITICALITY_TO_PRIORITY = {"critical": "P0", "standard": "P1", "advisory": "P2"}
TRIGGER_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CHINESE_RE = re.compile(r"[㐀-鿿]")
# The reason carries stage + source plus full byte/sha/provider integrity for
# byte-exact replay. source records how the spec entered the task context:
# default-baseline (baseline protocol, stage matches), task-match (explicit
# --protocol), trigger:<hits> (triggered protocol whose triggers fired), or
# always/explicit (forward-compat vocabulary aligned with backend REASON_RE).
REASON_RE = re.compile(
    r"^frontend-hard-spec "
    r"id=(?P<id>[A-Za-z0-9:._-]+) "
    r"stage=(?P<stage>prepare|implement|check|release) "
    r"source=(?P<source>default-baseline|task-match|always|explicit|trigger:[a-z0-9,-]+) "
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
    """Return and validate doc-id metadata parsed from the protocol map.

    Column-position tolerant (v11): the header row names the columns, so the
    new criticality/injection_mode/stages/triggers columns can sit anywhere
    (e.g. after 优先级) without breaking number/priority/doc-id/filename/reason
    extraction. Only the five core columns are consumed; extra columns are for
    human readability and ignored here.
    """
    docmap = {}
    numbers = set()
    filenames = set()
    header: dict[str, int] | None = None
    for line in index_text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            # First |-prefixed row is the table header.
            header = {name: idx for idx, name in enumerate(cells)}
            continue
        # Skip the ``|---|:---:|...|`` separator and any row whose core
        # columns cannot be resolved by header index (e.g. the per-task
        # append-injection table, which has a different shape).
        try:
            num = cells[header["编号"]]
            prio = cells[header["优先级"]]
            docid_cell = cells[header["文档 id"]]
            fname_cell = cells[header["固定文件名"]]
            resp = cells[header["核心职责"]]
        except (KeyError, IndexError):
            continue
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


def _validate_chinese_markdown(path: Path, body: str) -> None:
    """Fail closed when a markdown body carries no Chinese (mirrors backend)."""
    if not CHINESE_RE.search(body):
        _fail(f"Markdown 正文必须包含中文: {path}")


@dataclass(frozen=True)
class Protocol:
    """A universal frontend protocol with its v11 selection dimensions."""

    semantic_id: str
    filename: str
    number: str
    priority: str
    criticality: str
    injection_mode: str
    stages: tuple[str, ...]
    triggers: tuple[str, ...]
    path: Path


@dataclass(frozen=True)
class Catalog:
    """Validated provider catalog: protocols by id + baseline + install files."""

    protocols: Mapping[str, Protocol]
    baseline_ids: tuple[str, ...]
    triggers: frozenset[str]
    install_files: tuple[InstallFile, ...]
    provider_sha256: str


def _parse_protocol(path: Path, docmap) -> Protocol:
    """Read, validate, and parse a single universal protocol into a Protocol.

    The semantic id is the ``universal:<slug>-protocol`` doc id from the
    protocol map (the namespace used by the default baseline + reasons); the
    frontmatter ``id`` is validated as ``master:<slug>-protocol`` (the
    bind-spec / TL;DR namespace) and must share the same slug.
    """
    match = PROTOCOL_FILE_RE.match(path.name)
    if not match:
        _fail(f"非法协议文件名: {path.name}")
    number = match.group("number")
    semantic_id = next(
        (did for did, meta in docmap.items() if meta["filename"] == path.name), None
    )
    if semantic_id is None:
        _fail(f"协议文件不在 index 协议地图中: {path.name}")
    _read_canonical(path)
    text = path.read_text(encoding="utf-8")
    block, body = strip_frontmatter(text)
    if block is None:
        _fail(f"协议缺少 YAML frontmatter: {path.name}")
    parsed = parse_protocol_frontmatter(block)
    if parsed is None:
        _fail(f"frontmatter 解析失败: {path.name}")
    for key in (
        "id", "priority", "must", "must_not", "scope_hint",
        "criticality", "injection_mode", "stages", "triggers",
    ):
        if key not in parsed:
            _fail(f"frontmatter 缺少字段 {key}: {path.name}")
    frontmatter_id = str(parsed["id"])
    if not re.match(r"^master:[a-z0-9-]+-protocol$", frontmatter_id):
        _fail(f"frontmatter id 非法: {path.name}: {frontmatter_id}")
    if frontmatter_id.split(":", 1)[1] != semantic_id.split(":", 1)[1]:
        _fail(
            f"frontmatter id 与协议地图 doc id 不一致: {path.name}: "
            f"{frontmatter_id} vs {semantic_id}"
        )
    priority = str(parsed["priority"])
    if priority not in ("P0", "P1", "P2"):
        _fail(f"frontmatter priority 非法: {path.name}: {priority}")
    criticality = str(parsed["criticality"])
    if criticality not in CRITICALITIES:
        _fail(f"非法 criticality: {path.name}: {criticality}")
    injection_mode = str(parsed["injection_mode"])
    if injection_mode not in INJECTION_MODES:
        _fail(f"非法 injection_mode: {path.name}: {injection_mode}")
    stages_raw = parsed["stages"]
    if not isinstance(stages_raw, list) or not stages_raw:
        _fail(f"非法或空 stages: {path.name}: {stages_raw}")
    if len(stages_raw) != len(set(stages_raw)):
        _fail(f"stages 存在重复值: {path.name}: {stages_raw}")
    stages = tuple(str(item) for item in stages_raw)
    if any(stage not in STAGES for stage in stages):
        _fail(f"stages 含非法值: {path.name}: {stages}")
    triggers_raw = parsed["triggers"]
    if not isinstance(triggers_raw, list):
        _fail(f"非法 triggers: {path.name}: {triggers_raw}")
    if len(triggers_raw) != len(set(triggers_raw)):
        _fail(f"triggers 存在重复值: {path.name}: {triggers_raw}")
    triggers = tuple(str(item) for item in triggers_raw)
    if any(not TRIGGER_RE.match(trigger) for trigger in triggers):
        _fail(f"非法 trigger: {path.name}: {triggers}")
    if injection_mode == "triggered" and not triggers:
        _fail(f"triggered 协议至少需要一个 trigger: {path.name}")
    if injection_mode == "always" and triggers:
        _fail(f"always 协议不得依赖 trigger: {path.name}")
    _validate_chinese_markdown(path, body)
    sections = [line[3:].strip() for line in body.splitlines() if line.startswith("## ")]
    if sections != REQUIRED_SECTIONS:
        _fail(f"协议章节不完整或顺序错误: {path.name}: {sections}")
    return Protocol(
        semantic_id=semantic_id,
        filename=path.name,
        number=number,
        priority=priority,
        criticality=criticality,
        injection_mode=injection_mode,
        stages=stages,
        triggers=triggers,
        path=path,
    )


def validate_catalog(assets, index_text: str):
    """Fail closed when index, files, encoding, or protocol structure drift.

    Returns the parsed protocol map (docid -> metadata). Per-protocol field,
    section, and Chinese-body validation is delegated to ``_parse_protocol``
    (the same path ``load_catalog`` uses to build Protocol objects).
    """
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
        if path.name == "index.md":
            _read_canonical(path)
            _validate_chinese_markdown(path, path.read_text(encoding="utf-8"))
            continue
        _parse_protocol(path, docmap)
    parse_universal_index(index_text)
    return docmap


@dataclass(frozen=True)
class InstallFile:
    source: Path
    target_relative: str
    size: int
    sha256: str


def _build_install_files():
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


def load_catalog() -> Catalog:
    """Validate assets and build the full provider catalog (mirrors backend).

    Re-uses ``_parse_protocol`` for per-protocol validation so the public
    ``validate_catalog`` and this path enforce identical rules. Returns a
    Catalog carrying protocols (by semantic id), the ordered baseline ids, the
    declared trigger vocabulary, and the byte-exact install-file set.
    """
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    assets = iter_assets()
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
    protocols: dict[str, Protocol] = {}
    numbers: set[str] = set()
    filenames: set[str] = set()
    for path in assets:
        if path.name == "index.md":
            _read_canonical(path)
            _validate_chinese_markdown(path, path.read_text(encoding="utf-8"))
            continue
        protocol = _parse_protocol(path, docmap)
        if (
            protocol.semantic_id in protocols
            or protocol.number in numbers
            or protocol.filename in filenames
        ):
            _fail(f"协议 ID、编号或文件名重复: {path.name}")
        protocols[protocol.semantic_id] = protocol
        numbers.add(protocol.number)
        filenames.add(protocol.filename)
    baseline_ids = tuple(parse_baseline_ids(index_text))
    parse_universal_index(index_text)
    install_files = _build_install_files()
    triggers = frozenset(
        trigger for protocol in protocols.values() for trigger in protocol.triggers
    )
    return Catalog(
        protocols=protocols,
        baseline_ids=baseline_ids,
        triggers=triggers,
        install_files=install_files,
        provider_sha256=_provider_hash(install_files),
    )


def build_catalog(baseline_rows):
    """Validate assets + build the install-file catalog with provider_sha256.

    Backward-compatible 2-tuple entry point retained for governance_sync /
    tests. The richer Catalog (protocols + baseline_ids + triggers) is
    available via ``load_catalog()``.
    """
    catalog = load_catalog()
    return catalog.install_files, catalog.provider_sha256


def _select_protocols(catalog: Catalog, stage, triggers, explicit_ids):
    """Select ``(semantic_id, source)`` pairs for a task stage.

    Mirrors backend ``_select_protocols`` minus the requires check (frontend
    protocols declare no requires). ``universal:index`` is always first.
    Baseline protocols are included when ``stage`` matches, with
    source=``default-baseline`` (preserving the pre-v11 default reason).
    Triggered protocols whose triggers fire are added with
    source=``trigger:<hits>``. Explicit ``--protocol`` ids are added with
    source=``task-match``. Since all 45 protocols default to
    stages=[prepare,implement,check,release], the default curate
    (stage=implement, no triggers, no explicit) injects the full baseline,
    matching pre-v11 behavior.
    """
    unknown_triggers = sorted(set(triggers) - catalog.triggers)
    if unknown_triggers:
        _fail(f"未知 trigger: {unknown_triggers}")
    unknown_ids = sorted(
        semantic_id
        for semantic_id in explicit_ids
        if semantic_id != "universal:index" and semantic_id not in catalog.protocols
    )
    if unknown_ids:
        _fail(f"未知协议 ID: {unknown_ids}")
    selected: list[tuple[str, str]] = []
    selected_ids: set[str] = set()
    selected.append(("universal:index", "default-baseline"))
    selected_ids.add("universal:index")
    for semantic_id in catalog.baseline_ids[1:]:
        protocol = catalog.protocols[semantic_id]
        if stage in protocol.stages and semantic_id not in selected_ids:
            selected.append((semantic_id, "default-baseline"))
            selected_ids.add(semantic_id)
    trigger_set = set(triggers)
    for protocol in sorted(catalog.protocols.values(), key=lambda item: int(item.number)):
        if protocol.semantic_id in selected_ids:
            continue
        hits = sorted(trigger_set.intersection(protocol.triggers))
        if (
            protocol.injection_mode == "triggered"
            and stage in protocol.stages
            and hits
        ):
            selected.append((protocol.semantic_id, f"trigger:{','.join(hits)}"))
            selected_ids.add(protocol.semantic_id)
    for semantic_id in explicit_ids:
        if semantic_id == "universal:index":
            continue
        protocol = catalog.protocols[semantic_id]
        if stage in protocol.stages and semantic_id not in selected_ids:
            selected.append((semantic_id, "task-match"))
            selected_ids.add(semantic_id)
    return selected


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
    stage: str,
    triggers,
    requested_ids,
    confirm: bool,
    context_mode: str,
    catalog: Catalog,
):
    """Add baseline and task-matched specs via native Trellis ``task.py add-context``.

    Protocols are selected by ``_select_protocols`` (stage + triggers +
    explicit ids). The reason string carries stage + source plus full
    byte/sha/provider integrity so a later ``--validate-context`` can prove
    the curated entry is byte-exact to the provider snapshot that installed it.
    """
    selected = _select_protocols(catalog, stage, triggers, requested_ids)
    # install_files target_relative is the path *inside* FRONTEND_TARGET
    # (e.g. "index.md", "meta/authority-and-priority.md"); curate selects by
    # filename so key the lookup the same way.
    by_target = {item.target_relative: item for item in catalog.install_files}

    task_script = root / ".trellis" / "scripts" / "task.py"
    if not task_script.is_file():
        _fail(f"未找到 Trellis 原生 task.py: {task_script}")
    modes = ["implement", "check"] if context_mode == "both" else [context_mode]
    plan = []
    for did, source_kind in selected:
        filename = "index.md" if did == "universal:index" else catalog.protocols[did].filename
        installed = root / FRONTEND_TARGET / filename
        if not installed.is_file():
            _fail(f"规范尚未安装或缺失: {installed}")
        relative = (FRONTEND_TARGET / filename).as_posix()
        record = by_target.get(filename)
        if record is None:
            _fail(f"curate 命中的 spec 不在 install catalog 中: {filename}")
        reason = _reason(did, stage, source_kind, record, catalog.provider_sha256)
        for mode in modes:
            plan.append({
                "mode": mode,
                "id": did,
                "path": relative,
                "reason": reason,
                "source": source_kind,
                "stage": stage,
                "bytes": record.size,
                "sha256": record.sha256,
            })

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


def _reason(semantic_id: str, stage: str, source_kind: str, record: InstallFile, provider_sha256: str) -> str:
    return (
        f"frontend-hard-spec "
        f"id={semantic_id} stage={stage} source={source_kind} "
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
        "stage": str(entry["stage"]),
        "source": str(entry["source"]),
        "bytes": str(entry["bytes"]),
        "sha256": str(entry["sha256"]),
        "provider_sha256": provider_sha256,
    }
    actual_integrity = {key: values[key] for key in expected_integrity}
    if actual_integrity != expected_integrity:
        _fail(
            f"任务 context stage/source/bytes/hash/provider 绑定错误: {entry['path']}: "
            f"expected={expected_integrity}, actual={actual_integrity}"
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
        "--stage",
        choices=STAGES,
        default="implement",
        help="当前任务阶段（默认 implement；仅 --curate-task 使用）",
    )
    ap.add_argument(
        "--trigger",
        action="append",
        default=[],
        help="任务命中的稳定 trigger；可重复（仅 --curate-task 使用）",
    )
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
        if not args.curate_task and (
            args.stage != "implement"
            or args.trigger
            or args.protocol
            or args.context_mode != "both"
        ):
            _fail("stage/trigger/protocol/context-mode 选择只用于 --curate-task")

        root = find_project_root(args.project_root)
        safety_check_root(root)

        baseline_rows = parse_universal_index((ASSETS_DIR / "index.md").read_text(encoding="utf-8"))
        catalog = load_catalog()
        install_files = catalog.install_files
        provider_sha256 = catalog.provider_sha256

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
                args.stage,
                args.trigger,
                args.protocol,
                args.confirm,
                args.context_mode,
                catalog,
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
