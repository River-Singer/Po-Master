"""确定性编译 backend Brief/Anatomy living manuals。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable, Sequence

from _guide_frontmatter import parse_frontmatter, render_frontmatter
from manage_backend_outputs import REQUIRED_RELATIVE_FILES


OWNER = "what-backend-coding-should-do"
AUTHORITY = "canonical"
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
SOURCE_HEADER_RE = re.compile(r"^<!-- Source-Digest: ([0-9a-f]{64}) -->$", re.M)
BODY_HEADER_RE = re.compile(r"^<!-- Body-SHA256: ([0-9a-f]{64}) -->$", re.M)
STATUS_RE = re.compile(r"^- 状态：([A-Za-z_-]+)\s*$", re.M)
EVIDENCE_PATH_RE = re.compile(
    r"^\s*-\s*(?:evidence[_-]path|证据路径)[：:]\s*`?([^`\s]+)`?\s*$",
    re.I | re.M,
)
TYPED_EVIDENCE_PATH_RE = re.compile(
    r"^\s*-\s*(?:evidence[_-]path|证据路径)"
    r"\[(repository-code|migration-schema|api-contract|tests|runtime-deployment)\]"
    r"[：:]\s*`?([^`\s]+)`?\s*$",
    re.I | re.M,
)
REQUIRED_EVIDENCE_CLASSES = frozenset(
    {
        "repository-code",
        "migration-schema",
        "api-contract",
        "tests",
        "runtime-deployment",
    }
)
PLACEHOLDER_RE = re.compile(r"待填写|TODO(?:_CONFIRM)?|TBD|UNKNOWN|待确认", re.I)
VERIFIED_CLAIM_RE = re.compile(r"已实现|已验证|实现完成|测试已通过|部署已完成")
SCOPE_LABELS = (
    "Trellis task",
    "review range",
    "repository revision",
    "BP baseline",
)
EVENT_TIME_LABEL = "验证时间"
REQUIRED_BRIEF_SOURCE_FILES = frozenset(
    relative
    for relative in REQUIRED_RELATIVE_FILES
    if relative.startswith("outputs/backend/00_input/")
    or relative.startswith("outputs/backend/10_planned/")
)
REQUIRED_ANATOMY_SOURCE_FILES = frozenset(
    relative
    for relative in REQUIRED_RELATIVE_FILES
    if relative.startswith("outputs/backend/20_verified/")
    and "/receipts/" not in relative
)


class GuideContractError(ValueError):
    """Guide 输入、路径或现有目标不满足确定性编译契约。"""


@dataclass(frozen=True)
class GuideSpec:
    kind: str
    guide_id: str
    title: str
    target: str
    source_roots: tuple[str, ...]
    migration_roots: tuple[str, ...]
    generated_marker: str


@dataclass(frozen=True)
class SourceRecord:
    relative_path: str
    raw: bytes
    sha256: str
    role: str


GUIDES = {
    "brief": GuideSpec(
        kind="brief",
        guide_id="guide:backend:brief",
        title="后端实施简报",
        target=".trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md",
        source_roots=(
            "outputs/backend/00_input",
            "outputs/backend/10_planned",
        ),
        migration_roots=(
            "outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md",
        ),
        generated_marker=(
            "<!-- POMASTER-GENERATED: BACKEND-IMPLEMENTATION-BRIEF-V1; "
            "DO NOT EDIT -->"
        ),
    ),
    "anatomy": GuideSpec(
        kind="anatomy",
        guide_id="guide:backend:anatomy",
        title="后端实现解剖",
        target=".trellis/spec/guides/backend/BACKEND-ANATOMY.md",
        source_roots=("outputs/backend/20_verified",),
        migration_roots=(
            "outputs/BACKEND-ANATOMY.md",
            "outputs/backend-anatomy",
        ),
        generated_marker=(
            "<!-- POMASTER-GENERATED: BACKEND-ANATOMY-V1; DO NOT EDIT -->"
        ),
    ),
}


def _is_linklike(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(
        attributes & FILE_ATTRIBUTE_REPARSE_POINT
    )


def resolve_project_root(value: str | os.PathLike[str]) -> Path:
    root = Path(value)
    if not root.exists() or not root.is_dir() or _is_linklike(root):
        raise GuideContractError(f"项目根不存在、不是目录或为链接：{root}")
    return root.resolve(strict=True)


def _relative_parts(value: str) -> tuple[str, ...]:
    if PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute():
        raise GuideContractError(f"拒绝绝对路径：{value}")
    parts = tuple(part for part in re.split(r"[\\/]+", value) if part not in ("", "."))
    if not parts or ".." in parts:
        raise GuideContractError(f"拒绝空路径或父目录逃逸：{value}")
    return parts


def safe_project_path(root: Path, relative: str) -> Path:
    parts = _relative_parts(relative)
    current = root
    for part in parts:
        current = current / part
        if _is_linklike(current):
            raise GuideContractError(f"拒绝 symlink、junction 或 reparse point：{relative}")
    try:
        # Resolve both sides: Windows %TEMP% short names (MAOTYK~1) and aliased
        # roots expand under resolve(), so an unresolved root looks like an escape.
        current.resolve(strict=False).relative_to(root.resolve(strict=False))
    except ValueError as exc:
        raise GuideContractError(f"路径逃逸项目根：{relative}") from exc
    return current


def _migration_preflight(root: Path, spec: GuideSpec) -> None:
    present = [
        relative
        for relative in spec.migration_roots
        if safe_project_path(root, relative).exists()
    ]
    if present:
        raise GuideContractError(
            "检测到 migration-only 旧路径，拒绝新旧双写；请先通过 PoMaster "
            f"migration/rollback 流程归档或移除：{present}"
        )


def _read_markdown_source(path: Path, root: Path, role: str) -> SourceRecord:
    if not path.is_file() or _is_linklike(path):
        raise GuideContractError(f"来源不是可信普通文件：{path}")
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise GuideContractError(f"来源不得包含 UTF-8 BOM：{path}")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GuideContractError(f"Markdown 来源不是有效 UTF-8：{path}") from exc
    relative = path.relative_to(root).as_posix()
    return SourceRecord(relative, raw, hashlib.sha256(raw).hexdigest(), role)


def _read_original_evidence(path: Path, root: Path, role: str) -> SourceRecord:
    if not path.is_file() or _is_linklike(path):
        raise GuideContractError(f"原始证据不是可信普通文件：{path}")
    raw = path.read_bytes()
    if path.suffix.lower() == ".md" and b"POMASTER-GENERATED" in raw:
        raise GuideContractError(f"generated Markdown 不得作为原始证据：{path}")
    relative = path.relative_to(root).as_posix()
    return SourceRecord(relative, raw, hashlib.sha256(raw).hexdigest(), role)


def _iter_markdown(root: Path, relative_root: str) -> Iterable[Path]:
    source_root = safe_project_path(root, relative_root)
    if not source_root.is_dir():
        raise GuideContractError(f"缺少编译来源目录：{relative_root}")
    for path in sorted(source_root.rglob("*")):
        if _is_linklike(path):
            raise GuideContractError(f"来源树含链接或 reparse point：{path}")
        if path.is_file() and path.suffix.lower() == ".md":
            yield path


def _allowed_evidence_path(relative: str) -> bool:
    return not relative.startswith((".git/", ".trellis/", "outputs/"))


def _scope_fields(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for label in SCOPE_LABELS:
        matches = re.findall(
            rf"^- {re.escape(label)}[：:]\s*(.+?)\s*$", text, re.M
        )
        if len(matches) == 1:
            result[label] = matches[0].strip().strip("`")
    return result


def _evidence_bindings(text: str) -> list[tuple[str | None, str]]:
    bindings: list[tuple[str | None, str]] = [
        (match.group(1).lower(), match.group(2))
        for match in TYPED_EVIDENCE_PATH_RE.finditer(text)
    ]
    bindings.extend((None, match.group(1)) for match in EVIDENCE_PATH_RE.finditer(text))
    return bindings


def _receipt_task_from_path(relative_path: str) -> str | None:
    """Return the task encoded by a task-scoped Markdown compatibility view."""

    name = PurePosixPath(relative_path).name
    if name == "receipt-template.md" or not name.endswith(".md"):
        return None
    stem = name[:-3]
    if stem.endswith(".verified"):
        stem = stem[: -len(".verified")]
    return stem or None


def _validate_receipt_scope(records: Sequence[SourceRecord]) -> str:
    """Validate every receipt, but bind Anatomy to the current task view only.

    Historical task receipts are compatibility views and remain independently
    self-consistent.  They must not be compared with the one current snapshot
    or included in the current living-manual source digest.
    """

    snapshot = next(
        (
            record
            for record in records
            if record.relative_path.endswith("/20_verified/00-verification-snapshot.md")
        ),
        None,
    )
    receipts = [record for record in records if record.role == "receipt"]
    if not receipts:
        raise GuideContractError("Anatomy 必须绑定至少一份 verified maintenance receipt")
    if snapshot is None:
        raise GuideContractError("存在 receipts 但缺少 00-verification-snapshot.md")
    expected = _scope_fields(snapshot.raw.decode("utf-8"))
    if len(expected) != len(SCOPE_LABELS) or any(
        PLACEHOLDER_RE.search(value) for value in expected.values()
    ):
        raise GuideContractError("验证快照缺少可核验的 task/review/revision/BP scope")
    active: SourceRecord | None = None
    expected_task = expected["Trellis task"]
    for receipt in receipts:
        text = receipt.raw.decode("utf-8")
        if STATUS_RE.findall(text) != ["verified"] or PLACEHOLDER_RE.search(text):
            raise GuideContractError(
                f"receipt 尚未 verified 或仍含占位：{receipt.relative_path}"
            )
        actual = _scope_fields(text)
        if len(actual) != len(SCOPE_LABELS):
            raise GuideContractError(
                f"receipt 缺少完整 task/review/revision/BP scope：{receipt.relative_path}"
            )
        path_task = _receipt_task_from_path(receipt.relative_path)
        if path_task is not None and actual["Trellis task"] != path_task:
            raise GuideContractError(
                f"receipt 路径 task 与正文范围不一致：{receipt.relative_path}"
            )
        if path_task == expected_task:
            if active is not None:
                raise GuideContractError(
                    "当前验证快照存在多份 active receipt："
                    f"{active.relative_path}、{receipt.relative_path}"
                )
            active = receipt
    if active is None:
        raise GuideContractError(
            f"Anatomy 缺少当前 task 的 active verified receipt：{expected_task}"
        )
    active_scope = _scope_fields(active.raw.decode("utf-8"))
    if active_scope != expected:
        raise GuideContractError(
            f"receipt 与验证快照范围不一致：{active.relative_path}"
        )
    return active.relative_path


def _validate_anatomy_sources(records: Sequence[SourceRecord]) -> None:
    source_records = [
        record for record in records if record.role == "verified-source"
    ]
    actual_paths = {record.relative_path for record in source_records}
    missing = sorted(REQUIRED_ANATOMY_SOURCE_FILES - actual_paths)
    if missing:
        raise GuideContractError(f"Anatomy 缺少完整 verified 来源：{missing}")

    typed_paths: dict[str, set[str]] = {
        evidence_class: set() for evidence_class in REQUIRED_EVIDENCE_CLASSES
    }
    for record in source_records:
        text = record.raw.decode("utf-8")
        if STATUS_RE.findall(text) != ["verified"] or PLACEHOLDER_RE.search(text):
            raise GuideContractError(
                f"verified 来源状态无效或仍含占位：{record.relative_path}"
            )
        bindings = _evidence_bindings(text)
        if not bindings:
            raise GuideContractError(
                f"verified 来源缺少 evidence_path：{record.relative_path}"
            )
        for evidence_class, raw_path in bindings:
            if evidence_class is not None:
                typed_paths[evidence_class].add(raw_path.replace("\\", "/"))

    missing_classes = sorted(
        evidence_class
        for evidence_class, paths in typed_paths.items()
        if not paths
    )
    if missing_classes:
        raise GuideContractError(f"Anatomy 缺少五类原始证据：{missing_classes}")
    distinct_typed_paths = {
        path for paths in typed_paths.values() for path in paths
    }
    if len(distinct_typed_paths) < len(REQUIRED_EVIDENCE_CLASSES):
        raise GuideContractError("五类原始证据必须绑定五个不同文件")


def _current_fact_record(record: SourceRecord) -> SourceRecord:
    """Exclude snapshot event provenance from the long-lived facts view."""

    if not record.relative_path.endswith("/20_verified/00-verification-snapshot.md"):
        return record
    text = record.raw.decode("utf-8")
    for label in SCOPE_LABELS:
        text = re.sub(
            rf"^- {re.escape(label)}[：:]\s*.+?\s*$\n?",
            "",
            text,
            flags=re.M,
        )
    text = re.sub(
        rf"^- {EVENT_TIME_LABEL}[：:]\s*.+?\s*$\n?",
        "",
        text,
        flags=re.M,
    )
    raw = text.encode("utf-8")
    return SourceRecord(
        record.relative_path,
        raw,
        hashlib.sha256(raw).hexdigest(),
        record.role,
    )


def collect_sources(root: Path, spec: GuideSpec) -> tuple[SourceRecord, ...]:
    records: list[SourceRecord] = []
    for relative_root in spec.source_roots:
        for path in _iter_markdown(root, relative_root):
            if (
                spec.kind == "anatomy"
                and path.name == "receipt-template.md"
                and path.parent.name == "receipts"
            ):
                continue
            relative = path.relative_to(root).as_posix()
            if spec.kind == "brief":
                role = (
                    "bp-reference"
                    if relative.startswith("outputs/backend/00_input/")
                    else "planned-source"
                )
            else:
                role = (
                    "receipt"
                    if "/20_verified/receipts/" in relative
                    else "verified-source"
                )
            record = _read_markdown_source(path, root, role)
            if role == "planned-source" and VERIFIED_CLAIM_RE.search(
                record.raw.decode("utf-8")
            ):
                raise GuideContractError(
                    f"planned 来源含已实现/已验证事实声明：{relative}"
                )
            records.append(record)
    if not records:
        raise GuideContractError("没有可编译的权威 Markdown 来源")

    if spec.kind == "anatomy":
        _validate_receipt_scope(records)
        _validate_anatomy_sources(records)
        # The active receipt is an admission gate, not living-manual content.
        # All receipt provenance belongs to immutable maintenance events, and
        # snapshot task/review/revision/BP scope is likewise event provenance.
        records = [
            _current_fact_record(record)
            for record in records
            if record.role != "receipt"
        ]
        evidence_records: list[SourceRecord] = []
        seen_bindings: set[tuple[str, str]] = set()
        for record in records:
            if record.role != "verified-source":
                continue
            for evidence_class, raw_relative in _evidence_bindings(
                record.raw.decode("utf-8")
            ):
                canonical = "/".join(
                    _relative_parts(raw_relative.replace("\\", "/"))
                )
                if not _allowed_evidence_path(canonical):
                    raise GuideContractError(f"证据引用不在允许范围：{canonical}")
                role = (
                    f"evidence-reference:{evidence_class}"
                    if evidence_class
                    else "evidence-reference"
                )
                binding = (canonical, role)
                if binding in seen_bindings:
                    continue
                seen_bindings.add(binding)
                evidence = safe_project_path(root, canonical)
                evidence_records.append(
                    _read_original_evidence(evidence, root, role)
                )
        records.extend(evidence_records)

    by_key: dict[tuple[str, str], SourceRecord] = {}
    for record in records:
        by_key.setdefault((record.relative_path, record.role), record)
    return tuple(by_key[key] for key in sorted(by_key))


def _source_digest(records: Sequence[SourceRecord]) -> str:
    digest = hashlib.sha256()
    for record in records:
        digest.update(record.relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(record.role.encode("utf-8"))
        digest.update(b"\0")
        digest.update(record.sha256.encode("ascii"))
        digest.update(b"\0")
        digest.update(str(len(record.raw)).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _guide_status(spec: GuideSpec, records: Sequence[SourceRecord]) -> str:
    if spec.kind == "brief":
        source_records = [
            record
            for record in records
            if record.role in {"bp-reference", "planned-source"}
        ]
        statuses_valid = all(
            STATUS_RE.findall(record.raw.decode("utf-8"))
            == (["referenced"] if record.role == "bp-reference" else ["planned"])
            for record in source_records
        )
        complete = REQUIRED_BRIEF_SOURCE_FILES.issubset(
            record.relative_path for record in source_records
        )
        without_placeholders = all(
            not PLACEHOLDER_RE.search(record.raw.decode("utf-8"))
            for record in source_records
        )
        return "planned" if complete and statuses_valid and without_placeholders else "blocked"

    return "verified"


def _normalized_markdown(raw: bytes) -> str:
    return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").strip()


def render_candidate(spec: GuideSpec, records: Sequence[SourceRecord]) -> bytes:
    status = _guide_status(spec, records)
    source_digest = _source_digest(records)
    lines = [
        f"# {spec.title}",
        "",
        "> 本文档由 `what-backend-coding-should-do` 从权威机器源确定性编译，禁止手工编辑。",
        "",
        "## 编译状态",
        "",
        f"- 状态：{status}",
        f"- 来源摘要：`{source_digest}`",
        "",
        "## 来源清单",
        "",
        "| 项目相对路径 | 角色 | 字节数 | SHA-256 |",
        "|---|---|---:|---|",
    ]
    for record in records:
        lines.append(
            f"| `{record.relative_path}` | {record.role} | {len(record.raw)} | "
            f"`{record.sha256}` |"
        )
    lines.extend(["", "## 编译内容", ""])
    for record in records:
        if record.role.startswith("evidence-reference"):
            lines.extend(
                [
                    f"### `{record.relative_path}`",
                    "",
                    f"- 证据类型：`{record.role}`",
                    f"- 证据 SHA-256：`{record.sha256}`",
                    f"- 证据字节数：{len(record.raw)}",
                    "",
                ]
            )
            continue
        lines.extend(
            [
                f"### `{record.relative_path}`",
                "",
                _normalized_markdown(record.raw),
                "",
            ]
        )
    body = "\n".join(lines).rstrip() + "\n"
    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    payload = (
        render_frontmatter(
            guide_id=spec.guide_id,
            owner=OWNER,
            authority=AUTHORITY,
            status=status,
        )
        + spec.generated_marker
        + "\n"
        + f"<!-- Source-Digest: {source_digest} -->\n"
        + f"<!-- Body-SHA256: {body_hash} -->\n"
        + body
    )
    return payload.encode("utf-8")


def validate_candidate(
    spec: GuideSpec,
    payload: bytes,
    expected_source_digest: str | None = None,
) -> list[str]:
    issues: list[str] = []
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return ["guide 不是有效 UTF-8"]
    frontmatter = parse_frontmatter(text)
    if frontmatter is None:
        return ["frontmatter 缺失或字段顺序/集合错误"]
    expected = {
        "id": spec.guide_id,
        "owner": OWNER,
        "authority": AUTHORITY,
    }
    for key, value in expected.items():
        if frontmatter.get(key) != value:
            issues.append(f"frontmatter {key} 错误")
    allowed_statuses = (
        {"planned", "blocked", "drift"}
        if spec.kind == "brief"
        else {"verified", "blocked", "drift"}
    )
    if frontmatter.get("status") not in allowed_statuses:
        issues.append("frontmatter status 越界")
    if text.count(spec.generated_marker) != 1:
        issues.append("缺少 POMASTER-GENERATED 标记")
    source_matches = SOURCE_HEADER_RE.findall(text)
    body_matches = BODY_HEADER_RE.findall(text)
    body_match = BODY_HEADER_RE.search(text)
    if len(source_matches) != 1:
        issues.append("缺少 Source-Digest")
    elif (
        expected_source_digest is not None
        and source_matches[0] != expected_source_digest
    ):
        issues.append("Source-Digest 与来源不一致")
    if len(body_matches) != 1:
        issues.append("缺少 Body-SHA256")
    body_start = text.find("\n# ")
    if body_start == -1:
        issues.append("缺少 guide 正文")
    elif body_match is not None:
        actual = hashlib.sha256(text[body_start + 1 :].encode("utf-8")).hexdigest()
        if actual != body_match.group(1):
            issues.append("Body-SHA256 与正文不一致")
    if not text.endswith("\n") or "\r" in text:
        issues.append("guide 必须使用 LF 且以换行结束")
    return issues


def _atomic_write(root: Path, target: Path, payload: bytes) -> bool:
    if target.exists() and (not target.is_file() or _is_linklike(target)):
        raise GuideContractError(f"canonical target 不是可信普通文件：{target}")
    if target.exists() and target.read_bytes() == payload:
        return False
    target_relative = target.relative_to(root).as_posix()
    safe_project_path(root, target_relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    safe_project_path(root, target.parent.relative_to(root).as_posix())
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()
    return True


def compile_guide(
    project_root: str | os.PathLike[str],
    kind: str,
    *,
    confirm: bool = False,
    check: bool = False,
) -> dict[str, object]:
    if confirm and check:
        raise GuideContractError("--confirm 与 --check 不能同时使用")
    root = resolve_project_root(project_root)
    spec = GUIDES[kind]
    _migration_preflight(root, spec)
    records = collect_sources(root, spec)
    payload = render_candidate(spec, records)
    source_digest = _source_digest(records)
    guide_status = _guide_status(spec, records)
    issues = validate_candidate(spec, payload, source_digest)
    if issues:
        raise GuideContractError("候选 guide 自校验失败：" + "；".join(issues))
    target = safe_project_path(root, spec.target)
    current = (
        target.is_file()
        and not _is_linklike(target)
        and target.read_bytes() == payload
    )
    if check:
        return {
            "mode": "check",
            "status": "current" if current else "drift",
            "target": spec.target,
            "source_digest": source_digest,
            "guide_status": guide_status,
            "byte_identical": current,
        }
    changed = _atomic_write(root, target, payload) if confirm else False
    return {
        "mode": "confirm" if confirm else "dry-run",
        "status": "changed" if changed else ("current" if current else "planned"),
        "target": spec.target,
        "source_digest": source_digest,
        "guide_status": guide_status,
        "bytes": len(payload),
        "candidate_sha256": hashlib.sha256(payload).hexdigest(),
    }


def run_cli(kind: str, argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", default=".", help="消费项目根目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--confirm", action="store_true", help="原子写入 canonical guide")
    mode.add_argument("--check", action="store_true", help="只读校验 canonical bytes")
    args = parser.parse_args(argv)
    try:
        result = compile_guide(
            args.project_root, kind, confirm=args.confirm, check=args.check
        )
    except GuideContractError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 1 if args.check and result["status"] != "current" else 0
