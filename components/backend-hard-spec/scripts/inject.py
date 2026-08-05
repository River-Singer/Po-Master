#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安装、选择并校验 backend-hard-spec provider。

脚本仅依赖 Python 标准库。默认 dry-run；只有 --confirm 会写入规范目录或
通过 Trellis 原生 task.py add-context 写入任务上下文。

可写 spec 模型：`.trellis/spec/backend/` 是项目自己的 spec 目录。本脚本做通用协议
的初始注入；重跑时**只补齐缺失文件，不覆盖已存在的协议**——项目就是通过就地编辑这些
编号协议文件来维护自己的 spec 的。要用 provider 当前字节覆盖，显式加 `--refresh-protocols`。
不写 provider lock，也不删除或拒绝项目自行新增的 spec 文件。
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
from typing import Iterable, Mapping, Sequence


if sys.platform.startswith("win"):
    try:
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, TypeError, ValueError):
        pass


PROVIDER_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROVIDER_ROOT / "assets"
UNIVERSAL_DIR = ASSETS_DIR / "universal"
STACKS_DIR = ASSETS_DIR / "stacks"
PROFILES_DIR = STACKS_DIR / "profiles"
TARGET_REL = Path(".trellis") / "spec" / "backend"
LOCK_FILENAME = ".provider-lock.json"

STAGES = ("prepare", "implement", "check", "release")
CRITICALITIES = ("critical", "standard", "advisory")
INJECTION_MODES = ("always", "triggered", "reference")
REQUIRED_SECTIONS = (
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
)
BASELINE_IDS = (
    "backend:index",
    "backend:task-workflow-protocol",
    "backend:ai-generated-code-protocol",
    "backend:directory-boundary-protocol",
    "backend:contract-change-protocol",
    "backend:evidence-acceptance-protocol",
)

PROTOCOL_NUMBER_PATTERN = r"(?:0[1-9]|[1-9]\d|[1-9]\d{2})"
PROTOCOL_NUMBER_RE = re.compile(rf"^{PROTOCOL_NUMBER_PATTERN}$")
PROTOCOL_FILE_RE = re.compile(
    rf"^(?P<number>{PROTOCOL_NUMBER_PATTERN})-"
    r"[a-z0-9]+(?:-[a-z0-9]+)*-protocol\.md$"
)
PROTOCOL_ID_RE = re.compile(r"^backend:[a-z0-9]+(?:-[a-z0-9]+)*-protocol$")
OVERLAY_ID_RE = re.compile(r"^backend-stack:[a-z0-9]+(?:-[a-z0-9]+)*$")
TRIGGER_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PROFILE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CHINESE_RE = re.compile(r"[\u3400-\u9fff]")
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
PROTOCOL_METADATA_KEYS = {
    "id",
    "criticality",
    "injection_mode",
    "stages",
    "triggers",
    "requires",
}
INDEX_METADATA_KEYS = {"id", "injection_mode", "stages"}
OVERLAY_METADATA_KEYS = {
    "id",
    "capability",
    "applies_to",
    "requires",
    "conflicts",
    "coexistence",
    "stages",
}
REASON_RE = re.compile(
    r"^backend-hard-spec "
    r"id=(?P<id>[a-z0-9:-]+) "
    r"stage=(?P<stage>prepare|implement|check|release) "
    r"source=(?P<source>[a-z0-9:,-]+) "
    r"bytes=(?P<bytes>\d+) "
    r"sha256=(?P<sha256>[0-9a-f]{64}) "
    r"provider_sha256=(?P<provider_sha256>[0-9a-f]{64})$"
)


class ProviderError(RuntimeError):
    """表示 provider 输入、安装或任务上下文不满足契约。"""


@dataclass(frozen=True)
class Protocol:
    number: str
    semantic_id: str
    filename: str
    criticality: str
    injection_mode: str
    stages: tuple[str, ...]
    triggers: tuple[str, ...]
    requires: tuple[str, ...]
    path: Path


@dataclass(frozen=True)
class Overlay:
    slug: str
    semantic_id: str
    filename: str
    capability: str
    applies_to: tuple[str, ...]
    requires: tuple[str, ...]
    conflicts: tuple[str, ...]
    coexistence: str
    stages: tuple[str, ...]
    path: Path


@dataclass(frozen=True)
class Profile:
    name: str
    includes: tuple[str, ...]
    excludes: tuple[str, ...]
    path: Path


@dataclass(frozen=True)
class InstallFile:
    source: Path
    target_relative: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Catalog:
    protocols: Mapping[str, Protocol]
    overlays: Mapping[str, Overlay]
    profiles: Mapping[str, Profile]
    triggers: frozenset[str]
    install_files: tuple[InstallFile, ...]
    provider_sha256: str


def _fail(message: str) -> None:
    raise ProviderError(f"[backend-hard-spec] {message}")


def _is_linklike(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(
        attributes & FILE_ATTRIBUTE_REPARSE_POINT
    )


def _read_canonical(path: Path) -> tuple[bytes, str]:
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
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _fail(f"文件不是有效 UTF-8: {path}: {exc}")
    return raw, text


def _parse_scalar(value: str, *, path: Path, key: str) -> str | list[str]:
    value = value.strip()
    if value.startswith("["):
        if not value.endswith("]"):
            _fail(f"元数据列表缺少右括号: {path}: {key}")
        inner = value[1:-1].strip()
        if not inner:
            return []
        result = [item.strip().strip("\"'") for item in inner.split(",")]
        if any(not item for item in result):
            _fail(f"元数据列表含空值: {path}: {key}")
        return result
    return value.strip("\"'")


def _parse_frontmatter(path: Path) -> tuple[dict[str, str | list[str]], str]:
    _, text = _read_canonical(path)
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        _fail(f"缺少 YAML frontmatter: {path}")
    try:
        end = lines.index("---", 1)
    except ValueError:
        _fail(f"frontmatter 未闭合: {path}")
    metadata: dict[str, str | list[str]] = {}
    for line_number, line in enumerate(lines[1:end], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            _fail(f"不支持的 frontmatter 语法: {path}:{line_number}")
        key, value = line.split(":", 1)
        key = key.strip()
        if not key or key in metadata:
            _fail(f"frontmatter key 为空或重复: {path}:{line_number}")
        metadata[key] = _parse_scalar(value, path=path, key=key)
    body = "\n".join(lines[end + 1 :]) + "\n"
    return metadata, body


def _string(metadata: Mapping[str, str | list[str]], key: str, path: Path) -> str:
    value = metadata.get(key)
    if not isinstance(value, str) or not value:
        _fail(f"元数据 {key} 必须是非空字符串: {path}")
    return value


def _list(metadata: Mapping[str, str | list[str]], key: str, path: Path) -> tuple[str, ...]:
    value = metadata.get(key)
    if not isinstance(value, list):
        _fail(f"元数据 {key} 必须使用行内列表: {path}")
    if len(value) != len(set(value)):
        _fail(f"元数据 {key} 存在重复值: {path}")
    return tuple(value)


def _validate_chinese_markdown(path: Path, body: str) -> None:
    if not CHINESE_RE.search(body):
        _fail(f"Markdown 正文必须包含中文: {path}")


def _require_metadata_keys(
    metadata: Mapping[str, str | list[str]],
    expected: set[str],
    path: Path,
) -> None:
    actual = set(metadata)
    if actual != expected:
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        _fail(
            f"frontmatter 字段集合不正确: {path}: "
            f"missing={missing}, unexpected={unexpected}"
        )


def _parse_protocol(path: Path) -> Protocol:
    match = PROTOCOL_FILE_RE.fullmatch(path.name)
    if not match:
        _fail(f"非法协议文件名: {path.name}")
    metadata, body = _parse_frontmatter(path)
    _require_metadata_keys(metadata, PROTOCOL_METADATA_KEYS, path)
    _validate_chinese_markdown(path, body)
    semantic_id = _string(metadata, "id", path)
    criticality = _string(metadata, "criticality", path)
    injection_mode = _string(metadata, "injection_mode", path)
    stages = _list(metadata, "stages", path)
    triggers = _list(metadata, "triggers", path)
    requires = _list(metadata, "requires", path)
    if not PROTOCOL_ID_RE.fullmatch(semantic_id):
        _fail(f"非法协议语义 ID: {semantic_id}")
    expected_id = f"backend:{path.stem[len(match.group('number')) + 1:]}"
    if semantic_id != expected_id:
        _fail(f"协议 ID 与 canonical filename 不一致: {path.name}: {semantic_id}")
    if criticality not in CRITICALITIES:
        _fail(f"非法 criticality: {path.name}: {criticality}")
    if injection_mode not in INJECTION_MODES:
        _fail(f"非法 injection_mode: {path.name}: {injection_mode}")
    if not stages or any(stage not in STAGES for stage in stages):
        _fail(f"非法或空 stages: {path.name}: {stages}")
    if any(not TRIGGER_RE.fullmatch(trigger) for trigger in triggers):
        _fail(f"非法 trigger: {path.name}: {triggers}")
    if injection_mode == "triggered" and not triggers:
        _fail(f"triggered 协议至少需要一个 trigger: {path.name}")
    if injection_mode == "always" and triggers:
        _fail(f"always 协议不得依赖 trigger: {path.name}")
    if any(not PROTOCOL_ID_RE.fullmatch(item) for item in requires):
        _fail(f"协议 requires 含非法 ID: {path.name}: {requires}")
    sections = tuple(line[3:].strip() for line in body.splitlines() if line.startswith("## "))
    if sections != REQUIRED_SECTIONS:
        _fail(f"协议章节缺失或顺序错误: {path.name}: {sections}")
    return Protocol(
        number=match.group("number"),
        semantic_id=semantic_id,
        filename=path.name,
        criticality=criticality,
        injection_mode=injection_mode,
        stages=stages,
        triggers=triggers,
        requires=requires,
        path=path,
    )


def _parse_index_rows(index_text: str) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for line in index_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 8 or not PROTOCOL_NUMBER_RE.fullmatch(cells[0]):
            continue
        number, semantic_id, filename, criticality, injection, stages, triggers = cells[:7]
        semantic_id = semantic_id.strip("`")
        filename = filename.strip("`")
        if number in rows:
            _fail(f"index 存在重复编号: {number}")
        rows[number] = {
            "id": semantic_id,
            "filename": filename,
            "criticality": criticality,
            "injection_mode": injection,
            "stages": stages,
            "triggers": triggers,
        }
    return rows


def _parse_baseline(index_text: str) -> tuple[str, ...]:
    heading_seen = False
    in_block = False
    result: list[str] = []
    for line in index_text.splitlines():
        stripped = line.strip()
        if stripped == "## 默认注入基线":
            heading_seen = True
            continue
        if not heading_seen:
            continue
        if stripped.startswith("```"):
            in_block = not in_block
            continue
        if in_block and (stripped == "backend:index" or PROTOCOL_ID_RE.fullmatch(stripped)):
            result.append(stripped)
        elif not in_block and stripped.startswith("## "):
            break
    if tuple(result) != BASELINE_IDS:
        _fail(f"默认注入基线必须严格为 {list(BASELINE_IDS)}，实际为 {result}")
    return tuple(result)


def _validate_universal_index(protocols: Mapping[str, Protocol]) -> None:
    index_path = UNIVERSAL_DIR / "index.md"
    metadata, body = _parse_frontmatter(index_path)
    _require_metadata_keys(metadata, INDEX_METADATA_KEYS, index_path)
    _validate_chinese_markdown(index_path, body)
    if _string(metadata, "id", index_path) != "backend:index":
        _fail("index.md 的 id 必须是 backend:index")
    if _string(metadata, "injection_mode", index_path) != "always":
        _fail("index.md 的 injection_mode 必须是 always")
    if _list(metadata, "stages", index_path) != STAGES:
        _fail("index.md 必须适用于 prepare/implement/check/release")
    rows = _parse_index_rows(body)
    by_number = {protocol.number: protocol for protocol in protocols.values()}
    if set(rows) != set(by_number):
        _fail(
            "index 与运行时协议编号集合不一致: "
            f"index={sorted(rows, key=int)}, files={sorted(by_number, key=int)}"
        )
    for number in sorted(by_number, key=int):
        protocol = by_number[number]
        row = rows[number]
        expected = {
            "id": protocol.semantic_id,
            "filename": protocol.filename,
            "criticality": protocol.criticality,
            "injection_mode": protocol.injection_mode,
            "stages": ",".join(protocol.stages),
            "triggers": ",".join(protocol.triggers) if protocol.triggers else "-",
        }
        if row != expected:
            _fail(f"index 与协议元数据不一致: {number}: expected={expected}, actual={row}")
    _parse_baseline(body)
    always_ids = {
        item.semantic_id
        for item in protocols.values()
        if item.injection_mode == "always"
    }
    if always_ids != set(BASELINE_IDS[1:]):
        _fail(f"always 协议必须严格为 5 个基线协议，实际为 {sorted(always_ids)}")


def _parse_overlay(path: Path) -> Overlay:
    metadata, body = _parse_frontmatter(path)
    _require_metadata_keys(metadata, OVERLAY_METADATA_KEYS, path)
    _validate_chinese_markdown(path, body)
    slug = path.parent.name
    semantic_id = _string(metadata, "id", path)
    capability = _string(metadata, "capability", path)
    applies_to = _list(metadata, "applies_to", path)
    requires = _list(metadata, "requires", path)
    conflicts = _list(metadata, "conflicts", path)
    coexistence = _string(metadata, "coexistence", path)
    stages = _list(metadata, "stages", path)
    if semantic_id != f"backend-stack:{slug}" or not OVERLAY_ID_RE.fullmatch(semantic_id):
        _fail(f"Overlay ID 与目录不一致: {path}: {semantic_id}")
    if path.name != f"{slug}-overlay.md" and not path.name.endswith("-overlay.md"):
        _fail(f"Overlay canonical filename 非法: {path.name}")
    if not TRIGGER_RE.fullmatch(capability):
        _fail(f"Overlay capability 非法: {path}: {capability}")
    if not applies_to or any(not TRIGGER_RE.fullmatch(item) for item in applies_to):
        _fail(f"Overlay applies_to 非法: {path}: {applies_to}")
    if any(not OVERLAY_ID_RE.fullmatch(item) for item in (*requires, *conflicts)):
        _fail(f"Overlay requires/conflicts 含非法 ID: {path}")
    if semantic_id in requires or semantic_id in conflicts or set(requires) & set(conflicts):
        _fail(f"Overlay 依赖或冲突自相矛盾: {path}")
    if not TRIGGER_RE.fullmatch(coexistence):
        _fail(f"Overlay coexistence 非法: {path}: {coexistence}")
    if not stages or any(stage not in STAGES for stage in stages):
        _fail(f"Overlay stages 非法: {path}: {stages}")
    index_path = path.parent / "index.md"
    _, index_text = _read_canonical(index_path)
    _validate_chinese_markdown(index_path, index_text)
    if semantic_id not in index_text or path.name not in index_text:
        _fail(f"Overlay index 未引用 ID 或 canonical filename: {index_path}")
    return Overlay(
        slug=slug,
        semantic_id=semantic_id,
        filename=path.name,
        capability=capability,
        applies_to=applies_to,
        requires=requires,
        conflicts=conflicts,
        coexistence=coexistence,
        stages=stages,
        path=path,
    )


def _parse_profile(path: Path) -> Profile:
    _, text = _read_canonical(path)
    scalar_values: dict[str, str] = {}
    list_values: dict[str, list[str]] = {}
    active_list: str | None = None
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line.startswith("  - "):
            if active_list is None:
                _fail(f"Profile 列表项没有所属 key: {path}:{line_number}")
            item = stripped[2:].strip()
            if not PROFILE_RE.fullmatch(item):
                _fail(f"Profile 含非法 Overlay slug: {path}:{line_number}: {item}")
            list_values[active_list].append(item)
            continue
        if ":" not in line or line.startswith(" "):
            _fail(f"不支持的 Profile YAML: {path}:{line_number}")
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if key not in {"profile", "includes", "excludes"}:
            _fail(f"Profile 含未知 key: {path}:{line_number}: {key}")
        if key in scalar_values or key in list_values:
            _fail(f"Profile key 重复: {path}:{line_number}: {key}")
        if value == "[]":
            list_values[key] = []
            active_list = key
        elif value:
            scalar_values[key] = value.strip("\"'")
            active_list = None
        else:
            list_values[key] = []
            active_list = key
    name = scalar_values.get("profile", "")
    includes = tuple(list_values.get("includes", []))
    excludes = tuple(list_values.get("excludes", []))
    keys = set(scalar_values) | set(list_values)
    if keys != {"profile", "includes", "excludes"}:
        _fail(
            f"Profile 必须完整声明 profile/includes/excludes: {path}: "
            f"actual={sorted(keys)}"
        )
    if name != path.stem or not PROFILE_RE.fullmatch(name):
        _fail(f"Profile 名称必须与文件名一致: {path}: {name}")
    if not includes:
        _fail(f"Profile includes 不得为空: {path}")
    if len(includes) != len(set(includes)) or len(excludes) != len(set(excludes)):
        _fail(f"Profile includes/excludes 存在重复值: {path}")
    if set(includes) & set(excludes):
        _fail(f"Profile includes/excludes 重叠: {path}")
    return Profile(name=name, includes=includes, excludes=excludes, path=path)


def _target_relative(source: Path) -> str:
    relative = source.relative_to(ASSETS_DIR)
    if relative.parts[0] == "universal":
        return Path(*relative.parts[1:]).as_posix()
    return relative.as_posix()


def _build_install_files() -> tuple[InstallFile, ...]:
    if not ASSETS_DIR.is_dir():
        _fail(f"内置资产目录不存在: {ASSETS_DIR}")
    records: list[InstallFile] = []
    targets: set[str] = set()
    runtime_roots = (UNIVERSAL_DIR, STACKS_DIR)
    for runtime_root in runtime_roots:
        if not runtime_root.is_dir() or _is_linklike(runtime_root):
            _fail(f"运行时资产目录不存在或不可信: {runtime_root}")
    runtime_sources = sorted(
        path
        for runtime_root in runtime_roots
        for path in runtime_root.rglob("*")
        if path.is_file()
    )
    for source in runtime_sources:
        relative_source = source.relative_to(ASSETS_DIR)
        invalid_parts = [
            part
            for part in relative_source.parts
            if not part.isascii() or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", part)
        ]
        if invalid_parts:
            _fail(f"资产目录和文件名必须使用英文小写名称: {relative_source}")
        raw, text = _read_canonical(source)
        if source.suffix == ".md":
            _validate_chinese_markdown(source, text)
        target_relative = _target_relative(source)
        if target_relative in targets:
            _fail(f"多个 provider 文件映射到同一安装路径: {target_relative}")
        targets.add(target_relative)
        records.append(
            InstallFile(
                source=source,
                target_relative=target_relative,
                size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
        )
    return tuple(records)


def _provider_hash(records: Sequence[InstallFile]) -> str:
    digest = hashlib.sha256()
    for record in sorted(records, key=lambda item: item.target_relative):
        raw = record.source.read_bytes()
        digest.update(record.target_relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.hexdigest()


def _resolve_overlays(
    overlays: Mapping[str, Overlay],
    selected_slugs: Iterable[str],
    excluded_slugs: Iterable[str] = (),
) -> tuple[str, ...]:
    selected = set(selected_slugs)
    excluded = set(excluded_slugs)
    unknown = sorted((selected | excluded) - set(overlays))
    if unknown:
        _fail(f"未知 Overlay: {unknown}")
    selected -= excluded
    selected_ids = {overlays[slug].semantic_id for slug in selected}
    id_to_slug = {item.semantic_id: slug for slug, item in overlays.items()}
    for slug in sorted(selected):
        overlay = overlays[slug]
        missing = [item for item in overlay.requires if item not in selected_ids]
        if missing:
            _fail(f"Overlay {slug} 缺少依赖: {missing}")
        conflicts = [item for item in overlay.conflicts if item in selected_ids]
        reverse_conflicts = [
            item.semantic_id
            for other_slug, item in overlays.items()
            if other_slug in selected and overlay.semantic_id in item.conflicts
        ]
        if conflicts or reverse_conflicts:
            _fail(f"Overlay {slug} 存在冲突: {sorted(set(conflicts + reverse_conflicts))}")

    result: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(slug: str) -> None:
        if slug in visited:
            return
        if slug in visiting:
            _fail(f"Overlay 依赖形成循环: {slug}")
        visiting.add(slug)
        for required_id in sorted(overlays[slug].requires):
            required_slug = id_to_slug[required_id]
            if required_slug in selected:
                visit(required_slug)
        visiting.remove(slug)
        visited.add(slug)
        result.append(slug)

    for slug in sorted(selected):
        visit(slug)
    return tuple(result)


def load_catalog() -> Catalog:
    protocol_paths = sorted(
        path
        for path in UNIVERSAL_DIR.glob("*-protocol.md")
        if PROTOCOL_FILE_RE.fullmatch(path.name)
    )
    if not protocol_paths:
        _fail("universal 至少需要一个编号协议")
    protocols_by_id: dict[str, Protocol] = {}
    numbers: set[str] = set()
    filenames: set[str] = set()
    for path in protocol_paths:
        protocol = _parse_protocol(path)
        if (
            protocol.semantic_id in protocols_by_id
            or protocol.number in numbers
            or protocol.filename in filenames
        ):
            _fail(f"协议 ID、编号或文件名重复: {path.name}")
        protocols_by_id[protocol.semantic_id] = protocol
        numbers.add(protocol.number)
        filenames.add(protocol.filename)
    for protocol in protocols_by_id.values():
        missing = [item for item in protocol.requires if item not in protocols_by_id]
        if missing:
            _fail(f"协议 {protocol.semantic_id} 引用了未知依赖: {missing}")
        for dependency_id in protocol.requires:
            dependency = protocols_by_id[dependency_id]
            uncovered_stages = sorted(set(protocol.stages) - set(dependency.stages))
            if uncovered_stages:
                _fail(
                    f"协议 {protocol.semantic_id} 的依赖 {dependency_id} "
                    f"未覆盖 stages: {uncovered_stages}"
                )
    visiting_protocols: set[str] = set()
    visited_protocols: set[str] = set()

    def visit_protocol(semantic_id: str) -> None:
        if semantic_id in visited_protocols:
            return
        if semantic_id in visiting_protocols:
            _fail(f"协议依赖形成循环: {semantic_id}")
        visiting_protocols.add(semantic_id)
        for dependency_id in protocols_by_id[semantic_id].requires:
            visit_protocol(dependency_id)
        visiting_protocols.remove(semantic_id)
        visited_protocols.add(semantic_id)

    for semantic_id in sorted(protocols_by_id):
        visit_protocol(semantic_id)
    _validate_universal_index(protocols_by_id)

    overlay_paths = sorted(
        path
        for path in STACKS_DIR.glob("*/*-overlay.md")
        if path.parent.name != "profiles"
    )
    overlays: dict[str, Overlay] = {}
    overlay_ids: set[str] = set()
    for path in overlay_paths:
        overlay = _parse_overlay(path)
        if overlay.slug in overlays or overlay.semantic_id in overlay_ids:
            _fail(f"Overlay slug 或 ID 重复: {path}")
        overlays[overlay.slug] = overlay
        overlay_ids.add(overlay.semantic_id)
    if not overlays:
        _fail("stacks 至少需要一个可组合 Overlay")
    for overlay in overlays.values():
        unknown_refs = [
            item for item in (*overlay.requires, *overlay.conflicts) if item not in overlay_ids
        ]
        if unknown_refs:
            _fail(f"Overlay {overlay.slug} 引用未知 ID: {unknown_refs}")

    profiles: dict[str, Profile] = {}
    for path in sorted(PROFILES_DIR.glob("*.yaml")):
        profile = _parse_profile(path)
        if profile.name in profiles:
            _fail(f"Profile 名称重复: {profile.name}")
        profiles[profile.name] = profile
    if "java-enterprise-default" not in profiles:
        _fail("缺少可选 Profile: java-enterprise-default")
    for profile in profiles.values():
        _resolve_overlays(overlays, profile.includes, profile.excludes)

    install_files = _build_install_files()
    triggers = frozenset(
        trigger for protocol in protocols_by_id.values() for trigger in protocol.triggers
    )
    return Catalog(
        protocols=protocols_by_id,
        overlays=overlays,
        profiles=profiles,
        triggers=triggers,
        install_files=install_files,
        provider_sha256=_provider_hash(install_files),
    )


def find_project_root(explicit: str | None) -> Path:
    if explicit:
        requested_root = Path(explicit)
        if not requested_root.is_dir():
            _fail(f"--project-root 不存在或不是目录: {explicit}")
        if _is_linklike(requested_root):
            _fail(f"--project-root 不能是链接或 reparse point: {explicit}")
        root = requested_root.resolve()
        return root
    current = Path.cwd().resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".trellis").is_dir() or (candidate / ".git").exists():
            return candidate
    return current


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _check_safe_root(root: Path) -> None:
    resolved = root.resolve()
    if resolved == resolved.parent:
        _fail("项目根不能是文件系统根目录")
    if _is_linklike(root):
        _fail(f"项目根不能是符号链接或 reparse point: {root}")


def _check_target_tree(root: Path) -> Path:
    target = (root / TARGET_REL).resolve()
    if not _is_relative_to(target, root.resolve()):
        _fail(f"安装目标逃逸项目根: {target}")
    cursor = root.resolve()
    for part in TARGET_REL.parts:
        cursor = cursor / part
        if _is_linklike(cursor):
            _fail(f"安装路径不能经过符号链接或 reparse point: {cursor}")
    return target


def _atomic_write(path: Path, raw: bytes) -> None:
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


def _project_installed_paths(target: Path, catalog: Catalog) -> list[str]:
    """List files under *target* that the provider catalog does not own.

    Writable-spec model: `.trellis/spec/backend/` is the project's own spec
    directory, so these are legitimate project-added files. They are reported for
    visibility and always preserved - never a reason to refuse an install.
    """
    if not target.exists():
        return []
    if not target.is_dir() or _is_linklike(target):
        _fail(f"安装目标必须是可信目录: {target}")
    expected = {item.target_relative for item in catalog.install_files}
    expected.add(LOCK_FILENAME)
    project_paths: list[str] = []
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
                project_paths.append(relative)
    return sorted(project_paths)


def install_provider(
    root: Path,
    catalog: Catalog,
    confirm: bool,
    refresh_protocols: bool = False,
) -> dict[str, object]:
    """Seed the universal protocol/overlay set into the project's spec directory.

    Non-destructive by default: a file that already exists is LEFT ALONE even
    when its bytes differ from the provider's, because the project maintains its
    spec by editing those numbered protocol files in place. Pass
    ``refresh_protocols=True`` to overwrite them with current provider bytes.
    """
    target = _check_target_tree(root)
    project_files = _project_installed_paths(target, catalog)
    changes: list[dict[str, str]] = []
    write_set: set[str] = set()
    for record in catalog.install_files:
        destination = target / Path(record.target_relative)
        if destination.is_file() and not _is_linklike(destination):
            if destination.read_bytes() == record.source.read_bytes():
                action = "unchanged"
            elif refresh_protocols:
                action = "refresh"
                write_set.add(record.target_relative)
            else:
                action = "kept-project-edit"
        elif destination.exists():
            _fail(f"安装目标不是普通文件: {destination}")
        else:
            action = "create"
            write_set.add(record.target_relative)
        changes.append({"path": record.target_relative, "action": action})
    plan: dict[str, object] = {
        "mode": "install",
        "dry_run": not confirm,
        "target": TARGET_REL.as_posix(),
        "provider_sha256": catalog.provider_sha256,
        "files": changes,
        "project_files": project_files,
        "refresh_protocols": refresh_protocols,
    }
    if not confirm:
        return plan
    target.mkdir(parents=True, exist_ok=True)
    destinations = [
        target / Path(record.target_relative)
        for record in catalog.install_files
        if record.target_relative in write_set
    ]
    lock_path = target / LOCK_FILENAME
    snapshots: dict[Path, bytes | None] = {}
    for destination in destinations:
        if destination.exists():
            if not destination.is_file() or _is_linklike(destination):
                _fail(f"安装目标不是可信普通文件: {destination}")
            snapshots[destination] = destination.read_bytes()
        else:
            snapshots[destination] = None
    try:
        for record in catalog.install_files:
            if record.target_relative not in write_set:
                continue
            _atomic_write(target / Path(record.target_relative), record.source.read_bytes())
        # Writable-spec model: no provider lock is written; drop a stale one.
        if lock_path.is_file() and not _is_linklike(lock_path):
            lock_path.unlink()
        verify_installed(root, catalog)
    except (OSError, ProviderError) as exc:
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
            except (OSError, ProviderError) as restore_exc:
                restore_errors.append(f"{destination}: {restore_exc}")
        if restore_errors:
            _fail(
                f"安装失败且回滚不完整: cause={exc}; "
                f"restore_errors={restore_errors}"
            )
        if isinstance(exc, ProviderError):
            raise
        _fail(f"安装写入失败，已回滚: {exc}")
    plan["installed"] = True
    return plan


def verify_installed(root: Path, catalog: Catalog) -> dict[str, object]:
    """Report how the installed spec directory relates to the provider catalog.

    Writable-spec model: the project maintains its spec by editing the numbered
    protocol files in place, so a file whose bytes differ from the provider's is
    an EXPECTED project edit, reported as ``project_edited_files``. Only a
    genuinely missing file fails - re-run install to seed it.
    """
    target = _check_target_tree(root)
    project_files = _project_installed_paths(target, catalog)
    pristine_files = 0
    project_edited: list[str] = []
    missing: list[str] = []
    for record in catalog.install_files:
        installed = target / Path(record.target_relative)
        if not installed.is_file() or _is_linklike(installed):
            missing.append(record.target_relative)
            continue
        raw = installed.read_bytes()
        if len(raw) != record.size or hashlib.sha256(raw).hexdigest() != record.sha256:
            project_edited.append(record.target_relative)
        else:
            pristine_files += 1
    if missing:
        _fail(f"provider 文件缺失（重跑安装可补齐）: {missing}")
    return {
        "mode": "verify-installed",
        "provider_sha256": catalog.provider_sha256,
        "verified_files": pristine_files + len(project_edited),
        "pristine_files": pristine_files,
        "project_edited_files": sorted(project_edited),
        "project_files": project_files,
        "status": "ok",
    }


def _resolve_profile_and_overlays(
    catalog: Catalog,
    profile_name: str | None,
    requested: Sequence[str],
    excluded: Sequence[str],
) -> tuple[str, ...]:
    selected: list[str] = []
    profile_excludes: list[str] = []
    if profile_name:
        profile = catalog.profiles.get(profile_name)
        if profile is None:
            _fail(f"未知 Profile: {profile_name}")
        selected.extend(profile.includes)
        profile_excludes.extend(profile.excludes)
    selected.extend(requested)
    return _resolve_overlays(catalog.overlays, selected, [*profile_excludes, *excluded])


def _select_protocols(
    catalog: Catalog,
    stage: str,
    triggers: Sequence[str],
    explicit_ids: Sequence[str],
) -> list[tuple[str, str]]:
    unknown_triggers = sorted(set(triggers) - catalog.triggers)
    if unknown_triggers:
        _fail(f"未知 trigger: {unknown_triggers}")
    unknown_ids = sorted(
        semantic_id
        for semantic_id in explicit_ids
        if semantic_id != "backend:index" and semantic_id not in catalog.protocols
    )
    if unknown_ids:
        _fail(f"未知协议 ID: {unknown_ids}")
    selected: list[tuple[str, str]] = [("backend:index", "always")]
    selected_ids = {"backend:index"}
    for semantic_id in BASELINE_IDS[1:]:
        protocol = catalog.protocols[semantic_id]
        if stage in protocol.stages and semantic_id not in selected_ids:
            selected.append((semantic_id, "always"))
            selected_ids.add(semantic_id)
    trigger_set = set(triggers)
    protocols_in_number_order = sorted(
        catalog.protocols.values(), key=lambda item: int(item.number)
    )
    for protocol in protocols_in_number_order:
        hits = sorted(trigger_set.intersection(protocol.triggers))
        if (
            protocol.injection_mode == "triggered"
            and stage in protocol.stages
            and trigger_set.intersection(protocol.triggers)
            and protocol.semantic_id not in selected_ids
        ):
            selected.append((protocol.semantic_id, f"trigger:{','.join(hits)}"))
            selected_ids.add(protocol.semantic_id)
    for semantic_id in explicit_ids:
        if semantic_id == "backend:index":
            continue
        protocol = catalog.protocols[semantic_id]
        if stage in protocol.stages and semantic_id not in selected_ids:
            selected.append((semantic_id, "explicit"))
            selected_ids.add(semantic_id)
    for semantic_id, _ in selected:
        if semantic_id == "backend:index":
            continue
        missing = [
            dependency
            for dependency in catalog.protocols[semantic_id].requires
            if dependency not in selected_ids
        ]
        if missing:
            _fail(f"协议 {semantic_id} 缺少依赖: {missing}")
    return selected


def _installed_record(catalog: Catalog, target_relative: str) -> InstallFile:
    for record in catalog.install_files:
        if record.target_relative == target_relative:
            return record
    _fail(f"provider 安装映射缺失: {target_relative}")
    raise AssertionError("unreachable")


def _resolve_task_dir(root: Path, requested: str) -> Path:
    tasks_root_path = root / ".trellis" / "tasks"
    for candidate in (root / ".trellis", tasks_root_path):
        if _is_linklike(candidate):
            _fail(f"Trellis task 路径不能经过链接或 reparse point: {candidate}")
    tasks_root = tasks_root_path.resolve()
    if not tasks_root.is_dir():
        _fail(f"Trellis tasks 目录不存在: {tasks_root}")
    candidate = Path(requested)
    if candidate.is_absolute():
        if _is_linklike(candidate):
            _fail(f"任务目录不能是链接或 reparse point: {candidate}")
        resolved = candidate.resolve()
    elif "/" in requested.replace("\\", "/"):
        requested_path = root / candidate
        if _is_linklike(requested_path):
            _fail(f"任务目录不能是链接或 reparse point: {requested_path}")
        resolved = requested_path.resolve()
    else:
        direct = tasks_root / requested
        matches: list[Path] = []
        if direct.is_dir():
            if _is_linklike(direct):
                _fail(f"任务目录不能是链接或 reparse point: {direct}")
            matches.append(direct)
        for task_dir in tasks_root.iterdir():
            if not task_dir.is_dir() or task_dir == direct:
                continue
            if _is_linklike(task_dir):
                _fail(f"Trellis tasks 中禁止链接或 reparse point: {task_dir}")
            task_json = task_dir / "task.json"
            if not task_json.is_file():
                continue
            try:
                data = json.loads(task_json.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if requested in {data.get("id"), data.get("name")}:
                matches.append(task_dir)
        if len(matches) != 1:
            _fail(f"无法唯一解析 Trellis task: {requested}: {[item.name for item in matches]}")
        resolved = matches[0].resolve()
    if (
        not _is_relative_to(resolved, tasks_root)
        or not resolved.is_dir()
        or _is_linklike(resolved)
    ):
        _fail(f"任务目录必须位于 .trellis/tasks 且存在: {resolved}")
    task_json = resolved / "task.json"
    if not task_json.is_file() or _is_linklike(task_json):
        _fail(f"任务缺少可信 task.json: {task_json}")
    try:
        task_data = json.loads(task_json.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        _fail(f"task.json 无效: {task_json}: {exc}")
    if not isinstance(task_data.get("id"), str) or not task_data["id"]:
        _fail(f"task.json 缺少有效 id: {task_json}")
    return resolved


def _context_entries(
    catalog: Catalog,
    stage: str,
    protocol_selection: Sequence[tuple[str, str]],
    overlay_slugs: Sequence[str],
) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for semantic_id, source in protocol_selection:
        if semantic_id == "backend:index":
            target_relative = "index.md"
        else:
            target_relative = catalog.protocols[semantic_id].filename
        record = _installed_record(catalog, target_relative)
        entries.append(
            {
                "id": semantic_id,
                "path": (TARGET_REL / Path(target_relative)).as_posix(),
                "source": source,
                "stage": stage,
                "bytes": record.size,
                "sha256": record.sha256,
            }
        )
    for slug in overlay_slugs:
        overlay = catalog.overlays[slug]
        if stage not in overlay.stages:
            continue
        target_relative = _target_relative(overlay.path)
        record = _installed_record(catalog, target_relative)
        entries.append(
            {
                "id": overlay.semantic_id,
                "path": (TARGET_REL / Path(target_relative)).as_posix(),
                "source": f"overlay:{slug}",
                "stage": stage,
                "bytes": record.size,
                "sha256": record.sha256,
            }
        )
    return entries


def _reason(entry: Mapping[str, object], provider_sha256: str) -> str:
    return (
        "backend-hard-spec "
        f"id={entry['id']} stage={entry['stage']} source={entry['source']} "
        f"bytes={entry['bytes']} sha256={entry['sha256']} provider_sha256={provider_sha256}"
    )


def _run(command: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        cwd=cwd,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _read_context_rows(jsonl_path: Path) -> list[dict[str, object]]:
    if not jsonl_path.is_file() or _is_linklike(jsonl_path):
        _fail(f"任务 context 缺失或为链接/reparse point: {jsonl_path}")
    rows: list[dict[str, object]] = []
    for line_number, line in enumerate(
        jsonl_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError as exc:
            _fail(f"任务 context JSONL 无效: {jsonl_path}:{line_number}: {exc}")
        if not isinstance(data, dict):
            _fail(f"任务 context 行必须是 JSON object: {jsonl_path}:{line_number}")
        rows.append(data)
    return rows


def _validate_context_row(
    row: Mapping[str, object],
    entry: Mapping[str, object],
    catalog: Catalog,
) -> None:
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
        "provider_sha256": catalog.provider_sha256,
    }
    actual_integrity = {key: values[key] for key in expected_integrity}
    if actual_integrity != expected_integrity:
        _fail(
            f"任务 context bytes/hash/provider 绑定错误: {entry['path']}: "
            f"expected={expected_integrity}, actual={actual_integrity}"
        )
    semantic_id = str(entry["id"])
    stage = values["stage"]
    source = values["source"]
    if semantic_id == "backend:index":
        allowed_stages = STAGES
        valid_source = source == "always"
    elif semantic_id.startswith("backend-stack:"):
        slug = semantic_id.split(":", 1)[1]
        overlay = catalog.overlays[slug]
        allowed_stages = overlay.stages
        valid_source = source == f"overlay:{slug}"
    else:
        protocol = catalog.protocols[semantic_id]
        allowed_stages = protocol.stages
        if source == "explicit":
            valid_source = True
        elif source == "always":
            valid_source = protocol.injection_mode == "always"
        elif source.startswith("trigger:"):
            hits = source.removeprefix("trigger:").split(",")
            valid_source = (
                protocol.injection_mode == "triggered"
                and bool(hits)
                and len(hits) == len(set(hits))
                and all(hit in protocol.triggers for hit in hits)
            )
        else:
            valid_source = False
    if stage not in allowed_stages or not valid_source:
        _fail(
            f"任务 context stage/source 与 catalog 不一致: {entry['path']}: "
            f"stage={stage}, source={source}"
        )


def _verify_context(
    task_dir: Path,
    entries: Sequence[Mapping[str, object]],
    modes: Sequence[str],
    catalog: Catalog,
    *,
    require_all: bool,
) -> None:
    for mode in modes:
        jsonl_path = task_dir / f"{mode}.jsonl"
        rows = _read_context_rows(jsonl_path)
        for entry in entries:
            matches = [
                row
                for row in rows
                if row.get("file") == entry["path"]
            ]
            if len(matches) > 1:
                _fail(
                    f"{mode}.jsonl 存在重复 canonical path: "
                    f"{entry['id']} -> {entry['path']}"
                )
            if not matches and require_all:
                _fail(
                    f"{mode}.jsonl 缺少 canonical path/semantic ID 绑定: "
                    f"{entry['id']} -> {entry['path']}"
                )
            if matches:
                _validate_context_row(matches[0], entry, catalog)


def curate_task(
    root: Path,
    catalog: Catalog,
    task_request: str,
    stage: str,
    triggers: Sequence[str],
    explicit_ids: Sequence[str],
    profile_name: str | None,
    requested_overlays: Sequence[str],
    excluded_overlays: Sequence[str],
    context_mode: str,
    confirm: bool,
) -> dict[str, object]:
    verify_installed(root, catalog)
    task_dir = _resolve_task_dir(root, task_request)
    task_script = root / ".trellis" / "scripts" / "task.py"
    if not task_script.is_file() or _is_linklike(task_script):
        _fail(f"未找到可信 Trellis 原生 task.py: {task_script}")
    protocols = _select_protocols(catalog, stage, triggers, explicit_ids)
    overlays = _resolve_profile_and_overlays(
        catalog, profile_name, requested_overlays, excluded_overlays
    )
    entries = _context_entries(catalog, stage, protocols, overlays)
    modes = ("implement", "check") if context_mode == "both" else (context_mode,)
    plan: dict[str, object] = {
        "mode": "curate-task",
        "dry_run": not confirm,
        "task": task_dir.relative_to(root).as_posix(),
        "stage": stage,
        "triggers": list(triggers),
        "profile": profile_name,
        "resolved_overlays": list(overlays),
        "context_modes": list(modes),
        "provider_sha256": catalog.provider_sha256,
        "entries": entries,
    }
    if not confirm:
        return plan
    _verify_context(
        task_dir,
        entries,
        modes,
        catalog,
        require_all=False,
    )
    context_snapshots = {
        mode: (task_dir / f"{mode}.jsonl").read_bytes()
        for mode in modes
    }
    task_argument = task_dir.relative_to(root).as_posix()
    try:
        for entry in entries:
            reason = _reason(entry, catalog.provider_sha256)
            for mode in modes:
                result = _run(
                    [
                        sys.executable,
                        str(task_script),
                        "add-context",
                        task_argument,
                        mode,
                        str(entry["path"]),
                        reason,
                    ],
                    root,
                )
                if result.returncode != 0:
                    _fail(
                        f"Trellis add-context 失败 ({entry['id']}/{mode}): "
                        f"{(result.stderr or result.stdout).strip()}"
                    )
        validation = _run(
            [sys.executable, str(task_script), "validate", task_argument],
            root,
        )
        if validation.returncode != 0:
            _fail(
                "Trellis context 校验失败: "
                f"{(validation.stderr or validation.stdout).strip()}"
            )
        _verify_context(
            task_dir,
            entries,
            modes,
            catalog,
            require_all=True,
        )
    except ProviderError:
        for mode, snapshot in context_snapshots.items():
            _atomic_write(task_dir / f"{mode}.jsonl", snapshot)
        raise
    plan["curated"] = True
    return plan


def _catalog_summary(catalog: Catalog) -> dict[str, object]:
    return {
        "mode": "validate-catalog",
        "status": "ok",
        "protocols": len(catalog.protocols),
        "always_protocols": sorted(
            item.semantic_id
            for item in catalog.protocols.values()
            if item.injection_mode == "always"
        ),
        "overlays": sorted(catalog.overlays),
        "profiles": sorted(catalog.profiles),
        "triggers": sorted(catalog.triggers),
        "install_files": len(catalog.install_files),
        "provider_sha256": catalog.provider_sha256,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="backend-hard-spec")
    parser.add_argument("--project-root", help="消费项目根目录；默认从当前目录向上探测")
    parser.add_argument("--dry-run", action="store_true", help="只预演；这是默认行为")
    parser.add_argument("--confirm", action="store_true", help="确认执行写入")
    parser.add_argument("--validate-catalog", action="store_true", help="只校验 provider catalog")
    parser.add_argument("--verify-installed", action="store_true", help="校验 provider 文件是否齐全（项目就地编辑只做报告）")
    parser.add_argument(
        "--refresh-protocols",
        action="store_true",
        help="用 provider 当前字节覆盖已存在的协议文件（会丢弃项目就地维护，默认不覆盖）",
    )
    parser.add_argument("--curate-task", help="为指定 Trellis task 编排上下文")
    parser.add_argument("--stage", choices=STAGES, default="implement", help="当前任务阶段")
    parser.add_argument("--trigger", action="append", default=[], help="任务命中的稳定 trigger；可重复")
    parser.add_argument("--protocol", action="append", default=[], help="显式展开的协议语义 ID；可重复")
    parser.add_argument("--overlay", action="append", default=[], help="显式选择的 Overlay slug；可重复")
    parser.add_argument(
        "--exclude-overlay", action="append", default=[], help="从 Profile 或显式集合排除 Overlay"
    )
    parser.add_argument("--profile", help="可选 Stack Profile 名称")
    parser.add_argument(
        "--context-mode",
        choices=("implement", "check", "both"),
        default="both",
        help="写入 implement、check 或两者；默认 both",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.confirm and args.dry_run:
            _fail("--confirm 与 --dry-run 不能同时使用")
        mode_count = sum(
            bool(value)
            for value in (
                args.validate_catalog,
                args.verify_installed,
                args.curate_task,
            )
        )
        if mode_count > 1:
            _fail("--validate-catalog、--verify-installed 与 --curate-task 不能组合")
        if args.confirm and (args.validate_catalog or args.verify_installed):
            _fail("--validate-catalog 与 --verify-installed 是只读模式，不接受 --confirm")
        if args.refresh_protocols and (
            args.validate_catalog or args.verify_installed or args.curate_task
        ):
            _fail("--refresh-protocols 只用于安装模式")
        if not args.curate_task and (
            args.stage != "implement"
            or args.trigger
            or args.protocol
            or args.overlay
            or args.exclude_overlay
            or args.profile
            or args.context_mode != "both"
        ):
            _fail("stage/trigger/protocol/profile/overlay/context-mode 选择只用于 --curate-task")
        catalog = load_catalog()
        if args.validate_catalog:
            result = _catalog_summary(catalog)
        else:
            root = find_project_root(args.project_root)
            _check_safe_root(root)
            if args.verify_installed:
                result = verify_installed(root, catalog)
            elif args.curate_task:
                result = curate_task(
                    root=root,
                    catalog=catalog,
                    task_request=args.curate_task,
                    stage=args.stage,
                    triggers=args.trigger,
                    explicit_ids=args.protocol,
                    profile_name=args.profile,
                    requested_overlays=args.overlay,
                    excluded_overlays=args.exclude_overlay,
                    context_mode=args.context_mode,
                    confirm=args.confirm,
                )
            else:
                result = install_provider(root, catalog, args.confirm, args.refresh_protocols)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except ProviderError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
