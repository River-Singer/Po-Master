#!/usr/bin/env python3
"""Compile PoMaster Index of Indexes + Task Context Manifest.

Reads authoritative sources:

* ``pomaster/manifests/components.lock.yaml``
* ``pomaster/components/what-frontend-coding-should-do/references/schemas/document-contracts.json``
* ``pomaster/components/what-frontend-coding-should-do/references/schemas/contract-index.json``
* ``outputs/frontend/00_input/*.yaml``
* ``outputs/frontend/10_planned/*.yaml``
* ``outputs/frontend/20_verified/*.yaml``
* ``outputs/handoffs/frontend-to-backend/*.yaml``
* ``.trellis/tasks/*/task.json``

Generates 10 orchestrator-owned outputs under ``outputs/``:

1. ``outputs/INDEX.md`` — root index of indexes
2. ``outputs/INDEX-LIFECYCLE.md`` — by lifecycle stage
3. ``outputs/INDEX-ROLE.md`` — by role
4. ``outputs/INDEX-ARTIFACT.md`` — artifact dependency graph
5. ``outputs/INDEX-GATE.md`` — gate evidence checklist
6. ``outputs/INDEX-TRACEABILITY.md`` — requirement-to-test chain
7. ``outputs/INDEX-TASK-CONTEXT.md`` — current task context (human view)
8. ``outputs/INDEX-CURRENT-STATE.md`` — current state dashboard
9. ``outputs/INDEX-EXCEPTION.md`` — blockers / exceptions register
10. ``outputs/TASK-CONTEXT-MANIFEST.yaml`` — machine-readable task slice

The compiler is fail-closed: missing or malformed authoritative sources, an
ambiguous task identity, or an open registry mapping aborts before any output
is written.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SCHEMA_ROOT = (
    PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "references" / "schemas"
)

OUTPUT_PATHS: dict[str, str] = {
    "root_index": "outputs/INDEX.md",
    "lifecycle": "outputs/INDEX-LIFECYCLE.md",
    "role": "outputs/INDEX-ROLE.md",
    "artifact": "outputs/INDEX-ARTIFACT.md",
    "gate": "outputs/INDEX-GATE.md",
    "traceability": "outputs/INDEX-TRACEABILITY.md",
    "task_context": "outputs/INDEX-TASK-CONTEXT.md",
    "current_state": "outputs/INDEX-CURRENT-STATE.md",
    "exception": "outputs/INDEX-EXCEPTION.md",
    "task_manifest": "outputs/TASK-CONTEXT-MANIFEST.yaml",
}

ALLOWED_INDEX_ROOTS = tuple(OUTPUT_PATHS.values())

COMPONENTS_LOCK_PATH = "pomaster/manifests/components.lock.yaml"
DOCUMENT_CONTRACTS_PATH = (
    "pomaster/components/what-frontend-coding-should-do/references/schemas/document-contracts.json"
)
CONTRACT_INDEX_PATH = (
    "pomaster/components/what-frontend-coding-should-do/references/schemas/contract-index.json"
)
OUTPUT_CATALOG_PATH = "outputs/what-skill-will-output/README.md"
SOP_NODE_MAP_PATH = "pomaster/references/sop-node-map.md"
SKILL_INDEX_PATH = "pomaster/references/skill-index.md"

FRONTEND_INPUT_DIR = "outputs/frontend/00_input"
FRONTEND_PLANNED_DIR = "outputs/frontend/10_planned"
FRONTEND_VERIFIED_DIR = "outputs/frontend/20_verified"
FRONTEND_HANDOFF_DIR = "outputs/handoffs/frontend-to-backend"
BACKEND_HANDOFF_DIR = "outputs/handoffs/backend-to-frontend"
BACKEND_PLANNED_DIR = "outputs/backend/10_planned"
SKILL_INVOCATION_DIR = "outputs/skill-invocations"
TRELLIS_TASKS_DIR = ".trellis/tasks"

TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class IndexError(ValueError):
    """Raised when index compilation cannot proceed safely."""


def canonical(value: Any) -> bytes:
    """Canonical JSON-formatted YAML bytes used across PoMaster outputs."""
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _load_yaml_or_json(path: Path) -> Any | None:
    """Load a JSON or YAML file; return ``None`` if missing.

    Raises :class:`IndexError` on unreadable or unparseable files.
    """
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise IndexError(f"无法读取 {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise IndexError(f"无法解析 {path}: {exc}") from exc


def _load_text(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _format_timestamp() -> str:
    """ISO-ish UTC timestamp. Overridable via POMASTER_INDEX_TIME for tests."""
    import datetime

    override = os.environ.get("POMASTER_INDEX_TIME")
    if override:
        return override
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _source_digest(catalog: SourceCatalog) -> dict[str, Any]:
    """GAP-POM-002: deterministic digest of the inputs that drive index generation.

    The digest intentionally excludes wall-clock time and task identity so that
    repeated runs against the same facts can reuse ``generated_at`` and produce
    byte-identical outputs.
    """
    return {
        "components_lock_sha256": sha256_bytes(
            canonical(catalog.components_lock) if catalog.components_lock else b""
        ),
        "document_contracts_sha256": sha256_bytes(
            canonical(catalog.document_contracts) if catalog.document_contracts else b""
        ),
        "contract_index_sha256": sha256_bytes(
            canonical(catalog.contract_index) if catalog.contract_index else b""
        ),
        "discovered_artifact_count": len(catalog.artifacts),
        "discovered_task_count": len(catalog.tasks),
    }


def _resolve_generated_at(project_root: Path, catalog: SourceCatalog) -> str | None:
    """Reuse the persisted timestamp when authoritative sources have not changed."""
    path = project_root / OUTPUT_PATHS["task_manifest"]
    existing = _load_yaml_or_json(path)
    if not isinstance(existing, dict):
        return None
    current_digest = _source_digest(catalog)
    if existing.get("source_digest") != current_digest:
        return None
    generated_at = existing.get("generated_at")
    if isinstance(generated_at, str) and generated_at:
        return generated_at
    return None


def _index_link(project_relative_path: str) -> str:
    """Return a Markdown target relative to an index stored in ``outputs/``."""

    return posixpath.relpath(project_relative_path, start="outputs")


@dataclass
class Artifact:
    """One discovered artifact on disk."""

    relative_path: str
    document_type: str
    sha256: str
    parsed: dict[str, Any] | None = None
    error: str | None = None


@dataclass
class SourceCatalog:
    """All authoritative sources discovered for the current project."""

    project_root: Path
    components_lock: dict[str, Any] = field(default_factory=dict)
    document_contracts: dict[str, Any] = field(default_factory=dict)
    contract_index: dict[str, Any] = field(default_factory=dict)
    output_catalog_text: str | None = None
    sop_node_map_text: str | None = None
    skill_index_text: str | None = None
    artifacts: list[Artifact] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    missing_sources: list[str] = field(default_factory=list)
    source_errors: list[str] = field(default_factory=list)
    registry_rows: list[dict[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._load_lock()
        self._load_schemas()
        self._load_text_sources()
        self._scan_artifacts()
        self._scan_tasks()

    def _load_lock(self) -> None:
        path = self.project_root / COMPONENTS_LOCK_PATH
        try:
            value = _load_yaml_or_json(path)
        except IndexError as exc:
            self.source_errors.append(str(exc))
            return
        if isinstance(value, dict):
            self.components_lock = value
        else:
            self.missing_sources.append(COMPONENTS_LOCK_PATH)

    def _load_schemas(self) -> None:
        dc_path = self.project_root / DOCUMENT_CONTRACTS_PATH
        try:
            value = _load_yaml_or_json(dc_path)
        except IndexError as exc:
            self.source_errors.append(str(exc))
            value = None
        if isinstance(value, dict):
            self.document_contracts = value
        else:
            self.missing_sources.append(DOCUMENT_CONTRACTS_PATH)

        ci_path = self.project_root / CONTRACT_INDEX_PATH
        try:
            value = _load_yaml_or_json(ci_path)
        except IndexError as exc:
            self.source_errors.append(str(exc))
            value = None
        if isinstance(value, dict):
            self.contract_index = value
            rows = value.get("machine_source_paths")
            if isinstance(rows, list):
                self.registry_rows = [
                    {"path": row["path"], "document_type": row["document_type"]}
                    for row in rows
                    if isinstance(row, dict)
                    and isinstance(row.get("path"), str)
                    and isinstance(row.get("document_type"), str)
                ]
        else:
            self.missing_sources.append(CONTRACT_INDEX_PATH)
        self._validate_registry_closure()

    def _load_text_sources(self) -> None:
        self.output_catalog_text = _load_text(self.project_root / OUTPUT_CATALOG_PATH)
        self.sop_node_map_text = _load_text(self.project_root / SOP_NODE_MAP_PATH)
        self.skill_index_text = _load_text(self.project_root / SKILL_INDEX_PATH)

    def _scan_artifacts(self) -> None:
        paths: set[Path] = set()
        for relative_root in self._registry_scan_roots():
            root_path = self.project_root / relative_root
            if root_path.is_file():
                paths.add(root_path)
            elif root_path.is_dir():
                paths.update(path for path in root_path.rglob("*") if path.is_file())
        generated = set(OUTPUT_PATHS.values())
        for path in sorted(paths, key=lambda p: p.as_posix()):
                rel = path.relative_to(self.project_root).as_posix()
                if rel in generated:
                    continue
                try:
                    sha = _sha256_file(path)
                except OSError as exc:
                    self.source_errors.append(f"无法哈希 {rel}: {exc}")
                    continue
                parsed = None
                error = None
                if rel.endswith((".yaml", ".yml", ".json")):
                    try:
                        parsed = _load_yaml_or_json(path)
                    except IndexError as exc:
                        error = str(exc)
                        self.source_errors.append(error)
                    if not isinstance(parsed, dict):
                        parsed = None
                registered_type = self._registered_type_for_path(rel)
                document_type = registered_type or "unknown"
                if isinstance(parsed, dict):
                    parsed_type = parsed.get("document_type")
                    if isinstance(parsed_type, str):
                        if registered_type and registered_type != parsed_type:
                            self.source_errors.append(
                                f"registry document_type mismatch for {rel}: {registered_type} != {parsed_type}"
                            )
                        document_type = parsed_type
                self.artifacts.append(
                    Artifact(
                        relative_path=rel,
                        document_type=str(document_type),
                        sha256=sha,
                        parsed=parsed,
                        error=error,
                    )
                )

    def _scan_tasks(self) -> None:
        tasks_root = self.project_root / TRELLIS_TASKS_DIR
        if not tasks_root.is_dir():
            return
        for task_dir in sorted(tasks_root.iterdir()):
            if not task_dir.is_dir():
                continue
            task_json = task_dir / "task.json"
            try:
                value = _load_yaml_or_json(task_json)
            except IndexError as exc:
                self.source_errors.append(str(exc))
                continue
            if isinstance(value, dict):
                value["_task_dir"] = task_dir.relative_to(self.project_root).as_posix()
                self.tasks.append(value)

    def _validate_registry_closure(self) -> None:
        types = self.document_contracts.get("document_types")
        if not isinstance(types, dict) or not self.contract_index:
            return
        paths = [row["path"] for row in self.registry_rows]
        duplicate_paths = sorted({path for path in paths if paths.count(path) > 1})
        indexed_types = {row["document_type"] for row in self.registry_rows}
        unknown = sorted(indexed_types - set(types))
        missing = sorted(set(types) - indexed_types)
        defaults = self.contract_index.get("registry_defaults")
        required_defaults = {"owner_component", "producer", "validator"}
        if duplicate_paths:
            self.source_errors.append("contract-index duplicate paths: " + ", ".join(duplicate_paths))
        if unknown:
            self.source_errors.append("contract-index unknown document types: " + ", ".join(unknown))
        if missing:
            self.source_errors.append("document-contracts types missing from contract-index: " + ", ".join(missing))
        if not isinstance(defaults, dict) or not required_defaults.issubset(defaults):
            self.source_errors.append(
                "contract-index registry_defaults must name owner_component, producer and validator"
            )

    def _registry_scan_roots(self) -> list[str]:
        roots: set[str] = set()
        for key in ("machine_source_paths", "compiled_paths", "directory_paths"):
            rows = self.contract_index.get(key, [])
            if not isinstance(rows, list):
                continue
            for row in rows:
                pattern = row.get("path") if isinstance(row, dict) else row
                if not isinstance(pattern, str):
                    continue
                prefix = pattern.split("<", 1)[0].rstrip("/")
                if prefix:
                    roots.add(prefix if "." not in Path(prefix).name else str(PurePosixPath(prefix).parent))
        ownership_groups = [self.components_lock.get("orchestrator_ownership", {})]
        ownership_groups.extend(
            component.get("output_ownership", {})
            for component in self.components_lock.get("components", [])
            if isinstance(component, dict)
        )
        for ownership in ownership_groups:
            if not isinstance(ownership, dict):
                continue
            for root in ownership.get("active_roots", []):
                if not isinstance(root, str) or "<" in root:
                    continue
                normalized = root.rstrip("/")
                if normalized.startswith(("outputs/archive", "outputs/audit", "outputs/.pomaster")):
                    continue
                if normalized.startswith("outputs/") or normalized.startswith(".trellis/spec/guides/"):
                    roots.add(normalized)
        return sorted(roots)

    def _registered_type_for_path(self, relative: str) -> str | None:
        matches: list[tuple[int, str]] = []
        for row in self.registry_rows:
            pattern = re.escape(row["path"])
            pattern = re.sub(r"<[^>]+>", r"[^/]+", pattern)
            if re.fullmatch(pattern, relative):
                matches.append((row["path"].count("<"), row["document_type"]))
        if not matches:
            return None
        specificity = min(count for count, _document_type in matches)
        selected = sorted({document_type for count, document_type in matches if count == specificity})
        if len(selected) > 1:
            self.source_errors.append(f"multiple registry document types match {relative}: {selected}")
        return selected[0]

    def artifacts_by_document_type(self, document_type: str) -> list[Artifact]:
        return [a for a in self.artifacts if a.document_type == document_type]

    def artifact_by_document_type(self, document_type: str) -> Artifact | None:
        for a in self.artifacts:
            if a.document_type == document_type:
                return a
        return None

    def artifact_by_path_pattern(self, pattern: str) -> Artifact | None:
        for artifact in self.artifacts:
            if pattern in artifact.relative_path:
                return artifact
        return None

    def document_contract(self, document_type: str) -> dict[str, Any] | None:
        types = self.document_contracts.get("document_types")
        if isinstance(types, dict):
            return types.get(document_type)
        return None


@dataclass
class IndexContext:
    """Mutable context passed to each index builder."""

    catalog: SourceCatalog
    task_id: str
    task: dict[str, Any]
    generation_sha256: str
    generated_at: str


class _MarkdownBuilder:
    """Base class for markdown index builders."""

    def __init__(self, ctx: IndexContext):
        self.ctx = ctx
        self.lines: list[str] = []

    def add(self, line: str = "") -> None:
        self.lines.append(line)

    def add_table(self, headers: list[str], rows: list[list[str]]) -> None:
        self.add(" | ".join(headers))
        self.add(" | ".join(["---"] * len(headers)))
        for row in rows:
            self.add(" | ".join(row))
        self.add()

    def render(self) -> str:
        return "\n".join(self.lines) + "\n"


class RootIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# PoMaster 输出索引 / PoMaster Output Index")
        self.add()
        self.add(
            "> 根索引（Index of Indexes）。本文件由 PoMaster orchestrator 拥有，"
            "是人类和 Agent 进入 PoMaster 全部输出的导航总线。"
        )
        self.add("> Phase 7 已实现：以下 8 个二级索引与 TASK-CONTEXT-MANIFEST.yaml 由 "
            "`pomaster/scripts/compile_indexes.py` 自动编译生成。")
        self.add()
        self.add("## 权威源")
        self.add()
        self.add("| 源 | 路径 | 状态 |")
        self.add("| --- | --- | --- |")
        self.add(f"| 包结构与所有权 | `{COMPONENTS_LOCK_PATH}` | {_source_status(self.ctx.catalog.components_lock)} |")
        self.add(f"| 前端文档合同 | `{DOCUMENT_CONTRACTS_PATH}` | {_source_status(self.ctx.catalog.document_contracts)} |")
        self.add(f"| 前端机器源路径 | `{CONTRACT_INDEX_PATH}` | {_source_status(self.ctx.catalog.contract_index)} |")
        self.add(f"| SOP 节点图 | `{SOP_NODE_MAP_PATH}` | {_text_status(self.ctx.catalog.sop_node_map_text)} |")
        self.add(f"| Skill 索引 | `{SKILL_INDEX_PATH}` | {_text_status(self.ctx.catalog.skill_index_text)} |")
        self.add()
        self.add("## 二级索引")
        self.add()
        for key, title in [
            ("lifecycle", "生命周期索引"),
            ("role", "角色索引"),
            ("artifact", "工件依赖索引"),
            ("gate", "门禁证据索引"),
            ("traceability", "追踪性索引"),
            ("task_context", "任务上下文索引"),
            ("current_state", "当前状态仪表盘"),
            ("exception", "阻断与例外索引"),
        ]:
            path = OUTPUT_PATHS[key]
            self.add(f"- [{title}]({Path(path).name}) — `{path}`")
        self.add()
        self.add(f"- [任务上下文清单]({Path(OUTPUT_PATHS['task_manifest']).name}) — "
            f"`{OUTPUT_PATHS['task_manifest']}`")
        self.add()
        self.add("## 生成信息")
        self.add()
        self.add(f"- task_id: `{self.ctx.task_id}`")
        self.add(f"- generated_at: `{self.ctx.generated_at}`")
        self.add(f"- generation_sha256: `{self.ctx.generation_sha256}`")
        self.add(f"- discovered_artifacts: {len(self.ctx.catalog.artifacts)}")
        self.add(f"- discovered_tasks: {len(self.ctx.catalog.tasks)}")
        if self.ctx.catalog.missing_sources:
            self.add(f"- missing_sources: {', '.join(self.ctx.catalog.missing_sources)}")
        if self.ctx.catalog.source_errors:
            self.add(f"- source_errors: {len(self.ctx.catalog.source_errors)}")
        self.add()
        return self.render()


class LifecycleIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-LIFECYCLE: 按生命周期阶段组织的工件索引")
        self.add()
        self.add("> 本索引按 Prepare / Implement / Maintain 三个阶段聚合 PoMaster 输出，"
            "显示每个阶段的输入、输出、Owner、当前状态与下一步命令。")
        self.add()

        contract_index = self.ctx.catalog.contract_index
        artifact_classes = contract_index.get("artifact_classes") if isinstance(contract_index, dict) else {}

        planned_paths = artifact_classes.get("planned", [FRONTEND_PLANNED_DIR]) if isinstance(artifact_classes, dict) else [FRONTEND_PLANNED_DIR]
        parallel_paths = artifact_classes.get("parallel-handoff", [FRONTEND_HANDOFF_DIR]) if isinstance(artifact_classes, dict) else [FRONTEND_HANDOFF_DIR]
        verified_paths = artifact_classes.get("verified", [FRONTEND_VERIFIED_DIR]) if isinstance(artifact_classes, dict) else [FRONTEND_VERIFIED_DIR]

        self.add("## Prepare（事前）")
        self.add()
        self._stage_table(
            [FRONTEND_INPUT_DIR] + planned_paths,
            {
                "输入证据": ["blueprint-baseline", "blueprint-decision-delta"],
                "业务蓝图": ["frontend-domain-projection", "process-task-interface-model"],
                "技术推导": ["technical-assessment", "bp-feedback-register", "engineering-decision-log"],
                "页面构图": ["uiux-functional-spec", "screen-blueprint", "component-selection-register"],
                "状态与 API 需求": ["state-ownership-matrix", "api-requirement-registry", "request-classification"],
                "组件与样式": ["component-registry", "pattern-registry", "style-ownership-registry"],
                "开发授权": ["frontend-predevelopment-confirmation", "frontend-p2-authorization-receipt"],
            },
        )

        self.add("## Implement（事中）")
        self.add()
        self._stage_table(
            parallel_paths + [FRONTEND_VERIFIED_DIR],
            {
                "前后端契约": ["frontend-backend-handoff-index", "frontend-backend-feature-source", "frontend-backend-contract"],
                "代码实现": ["frontend-implementation-plan"],
                "测试证据": ["test-acceptance-map", "traceability-impact-graph"],
                "变更记录": ["drift-register", "bp-feedback-register"],
            },
        )

        self.add("## Maintain（事后）")
        self.add()
        self._stage_table(
            verified_paths,
            {
                "代码扫描": ["code-anatomy", "runtime-build-map", "api-integration-map"],
                "真实 API": ["api-integration-map"],
                "漂移登记": ["drift-register"],
                "Anatomy": ["frontend-anatomy-sync-receipt"],
                "收尾回执": ["frontend-maintenance-receipt"],
            },
        )

        self.add("## 阶段状态摘要")
        self.add()
        lifecycle = self._load_lifecycle()
        if lifecycle:
            tracks = lifecycle.get("tracks", {})
            gates = lifecycle.get("gates", {})
            rows = []
            for name, label in [("planning", "Prepare"), ("implementation", "Implement"), ("backend_contract", "Contract"), ("anatomy", "Maintain")]:
                state = tracks.get(name, {}).get("state", "missing")
                rows.append([label, state])
            for n in range(8):
                key = f"P{n}"
                state = gates.get(key, {}).get("state", "missing")
                rows.append([key, state])
            self.add_table(["轨道 / Gate", "状态"], rows)
        else:
            self.add("_未找到 `frontend-lifecycle` artifact；请运行 `pomaster.py prepare`。_")
            self.add()
        return self.render()

    def _stage_table(self, roots: list[str], groups: dict[str, list[str]]) -> None:
        rows: list[list[str]] = []
        for group_name, document_types in groups.items():
            entries: list[str] = []
            for dt in document_types:
                artifacts = self.ctx.catalog.artifacts_by_document_type(dt)
                if artifacts:
                    entries.extend(f"[{a.document_type}]({_index_link(a.relative_path)})" for a in artifacts[:3])
                else:
                    contract = self.ctx.catalog.document_contract(dt)
                    if contract:
                        entries.append(f"`{dt}` (未生成)")
            rows.append([group_name, ", ".join(entries) if entries else "—"])
        self.add_table(["子阶段", "工件"], rows)

    def _load_lifecycle(self) -> dict[str, Any] | None:
        for a in self.ctx.catalog.artifacts:
            if a.document_type == "frontend-lifecycle":
                return a.parsed
        return None


class RoleIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-ROLE: 按角色视角组织的工件索引")
        self.add()
        self.add("> 同一批底层事实按不同角色裁剪：必读、可改、只引、需确认、需回写。")
        self.add()

        roles = [
            ("BP / Product Owner", {
                "must_read": ["blueprint-baseline", "frontend-domain-projection", "bp-feedback-register"],
                "can_write": ["blueprint-baseline", "blueprint-decision-delta", "bp-feedback-register"],
                "confirm": ["frontend-predevelopment-confirmation", "frontend-backend-contract"],
            }),
            ("Frontend", {
                "must_read": ["frontend-implementation-plan", "screen-blueprint", "component-selection-register", "api-requirement-registry"],
                "can_write": ["frontend-implementation-plan", "screen-blueprint", "component-registry", "api-requirement-registry"],
                "reference": ["blueprint-baseline", "frontend-domain-projection"],
                "handoff_to_backend": ["frontend-backend-feature-source", "frontend-backend-contract"],
                "writeback_after_dev": ["code-anatomy", "frontend-maintenance-receipt"],
            }),
            ("Backend / API Owner", {
                "must_read": ["frontend-backend-contract", "frontend-backend-feature-source", "api-requirement-registry"],
                "can_write": ["outputs/handoffs/backend-to-frontend/response.yaml"],
                "reference": ["blueprint-baseline", "frontend-implementation-plan"],
            }),
            ("Tester", {
                "must_read": ["test-acceptance-map", "frontend-predevelopment-confirmation", "critical-scenario-registry"],
                "can_write": ["test-acceptance-map", "traceability-impact-graph"],
                "reference": ["screen-blueprint", "api-requirement-registry"],
            }),
            ("Architect", {
                "must_read": ["architecture-constraints", "technical-assessment", "component-selection-register"],
                "can_write": ["architecture-constraints", "technical-assessment"],
                "reference": ["frontend-implementation-plan", "nonfunctional-requirement-registry"],
            }),
            ("Project Manager", {
                "must_read": ["frontend-lifecycle", "frontend-current-state", "frontend-readiness-audit"],
                "reference": ["traceability-plan", "decision-closure-register"],
            }),
        ]

        for role_name, buckets in roles:
            self.add(f"## {role_name}")
            self.add()
            rows = []
            for bucket_name, document_types in buckets.items():
                label = {
                    "must_read": "必须读取",
                    "can_write": "可以修改",
                    "reference": "只能引用",
                    "confirm": "需要确认",
                    "handoff_to_backend": "交给后端",
                    "writeback_after_dev": "开发后回写",
                }.get(bucket_name, bucket_name)
                entries = []
                for dt in document_types:
                    if dt.startswith("outputs/"):
                        entries.append(f"`{dt}` (待生成)")
                        continue
                    artifacts = self.ctx.catalog.artifacts_by_document_type(dt)
                    if artifacts:
                        entries.extend(f"[{a.document_type}]({_index_link(a.relative_path)})" for a in artifacts[:2])
                    else:
                        entries.append(f"`{dt}` (未生成)")
                rows.append([label, ", ".join(entries)])
            self.add_table(["关系", "工件"], rows)
        self.add("## Role invocation freshness")
        self.add()
        invocations = _role_invocations(self.ctx)
        if invocations:
            self.add_table(
                ["skill", "task", "result", "freshness", "manifest"],
                [[item["skill_id"], item["task_id"], item["result"], item["freshness"], item["path"]] for item in invocations],
            )
        else:
            self.add("_未发现带 `invocation.json` 的 role invocation；legacy 目录不能证明 freshness。_")
        self.add()
        return self.render()


class ArtifactIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-ARTIFACT: 工件依赖注册表")
        self.add()
        self.add("> 每个工件的 authority、owner、生命周期阶段、上游输入、下游输出、门禁检查、失效条件。")
        self.add()

        contract_index = self.ctx.catalog.contract_index
        machine_sources = contract_index.get("machine_source_paths", []) if isinstance(contract_index, dict) else []
        compiled_paths = contract_index.get("compiled_paths", []) if isinstance(contract_index, dict) else []
        ownership = contract_index.get("ownership", {}) if isinstance(contract_index, dict) else {}

        # Build a document_type -> source paths map
        source_map: dict[str, list[str]] = {}
        for item in machine_sources:
            if isinstance(item, dict):
                dt = item.get("document_type")
                path = item.get("path")
                if isinstance(dt, str) and isinstance(path, str):
                    source_map.setdefault(dt, []).append(path)

        # Derived artifact entries for all known document types
        all_document_types = set()
        if isinstance(self.ctx.catalog.document_contracts.get("document_types"), dict):
            all_document_types.update(self.ctx.catalog.document_contracts["document_types"].keys())
        all_document_types.update(a.document_type for a in self.ctx.catalog.artifacts if a.document_type != "unknown")

        self.add(f"发现 {len(all_document_types)} 个文档类型 / 工件。")
        self.add()

        rows = []
        for dt in sorted(all_document_types):
            contract = self.ctx.catalog.document_contract(dt)
            artifacts = self.ctx.catalog.artifacts_by_document_type(dt)
            paths = source_map.get(dt, [])
            owner = ownership.get("authority_rules", {}).get(dt, "—") if isinstance(ownership, dict) else "—"
            lifecycle_stage = _infer_lifecycle_stage(dt, paths)
            required = "是" if contract and contract.get("required_paths") else "—"
            status = "已生成" if artifacts else "缺失"
            rows.append([
                f"`{dt}`",
                lifecycle_stage,
                owner,
                required,
                status,
                ", ".join(paths[:2]) or "—",
                ", ".join(_downstream_artifacts(dt)) or "—",
                ", ".join(_gates_for_artifact(dt)) or "—",
            ])
        self.add_table(
            ["文档类型", "生命周期", "Owner", "必填", "状态", "上游输入", "下游输出", "门禁"],
            rows,
        )

        self.add("## 编译产物（Compiled Paths）")
        self.add()
        if compiled_paths:
            for cp in compiled_paths:
                self.add(f"- `{cp}`")
        else:
            self.add("_未从 contract-index.json 读取到 compiled_paths。_")
        self.add()
        return self.render()


class GateIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-GATE: 门禁证据索引")
        self.add()
        self.add("> 按 P0–P7 / B0–B7 门禁列出所需证据、语义检查与当前状态。")
        self.add()

        gates = [
            ("P0", "business-baseline", ["blueprint-baseline"], ["BP 基线有效", "Decision Delta 已接受"]),
            ("P1", "plan-ready", ["frontend-lifecycle", "technical-assessment", "traceability-plan"], ["计划文件存在", "无未闭合决策"]),
            ("P2", "implementation-authorized", ["frontend-predevelopment-confirmation", "frontend-p2-authorization-receipt", "frontend-action-responsibility-matrix"], ["所有动作已处置", "组件缺口不阻断", "API 需求覆盖当前切片"]),
            ("P3", "frontend-code-complete", ["frontend-implementation-plan", "code-anatomy"], ["代码完成", "测试证据存在"]),
            ("P4", "backend-contract-verified", ["frontend-backend-contract", "frontend-backend-sync-receipt"], ["后端已确认或拒绝", "契约测试存在"]),
            ("P5", "anatomy-verified", ["frontend-anatomy-sync-receipt", "code-anatomy"], ["Anatomy 当前", "代码与计划一致"]),
            ("P6", "release-ready", ["frontend-current-state", "release-and-rollback-plan"], ["P6 Gate 通过"]),
            ("P7", "documentation-closeout", ["frontend-maintenance-receipt", "drift-register"], ["所有文档已收口", "漂移已处理"]),
        ]

        for gate_id, name, required_types, semantic_checks in gates:
            self.add(f"## {gate_id}: {name}")
            self.add()
            self.add("### 必需工件")
            self.add()
            for dt in required_types:
                artifacts = self.ctx.catalog.artifacts_by_document_type(dt)
                if artifacts:
                    for a in artifacts:
                        self.add(f"- [{a.document_type}]({_index_link(a.relative_path)}) `{a.sha256[:16]}`")
                else:
                    self.add(f"- `{dt}` ⚠️ 缺失")
            self.add()
            self.add("### 语义检查")
            self.add()
            for check in semantic_checks:
                self.add(f"- [ ] {check}")
            self.add()

        self.add("## 后端门禁 B0–B7（占位）")
        self.add()
        self.add("后端 Lane 当前成熟度为 SCAFFOLDED；索引保留 B0–B7 占位，待后端能力深化后填充证据。")
        self.add()
        for n in range(8):
            self.add(f"- B{n}: 待后端计划/证据就位")
        self.add()
        return self.render()


class TraceabilityIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-TRACEABILITY: 需求到测试追踪链")
        self.add()
        self.add("> Requirement → Task → Screen → Scene → Action → Component → State → API → Test。")
        self.add()

        baseline = self.ctx.catalog.artifact_by_path_pattern("blueprint-baseline.yaml")
        projection = self.ctx.catalog.artifact_by_document_type("frontend-domain-projection")
        process = self.ctx.catalog.artifact_by_document_type("process-task-interface-model")
        screens = self.ctx.catalog.artifacts_by_document_type("screen-blueprint")
        api_registry = self.ctx.catalog.artifact_by_document_type("api-requirement-registry")
        test_map = self.ctx.catalog.artifact_by_document_type("test-acceptance-map")

        rows = []
        if baseline and baseline.parsed:
            bp_id = baseline.parsed.get("blueprint", {}).get("id", "unknown")
            bp_sha = baseline.parsed.get("blueprint", {}).get("sha256", "unknown")
            rows.append(["Requirement", bp_id, f"[{baseline.relative_path}]({_index_link(baseline.relative_path)}) `{bp_sha[:16]}`"])
        else:
            rows.append(["Requirement", "MISSING", "未找到 blueprint-baseline"])

        if process and process.parsed:
            tasks = process.parsed.get("tasks", []) or []
            pages = process.parsed.get("pages", []) or []
            scenes = process.parsed.get("scenes", []) or []
            rows.append(["Task", f"{len(tasks)} tasks", f"[{process.relative_path}]({_index_link(process.relative_path)})"])
            rows.append(["Screen", f"{len(pages)} pages", f"[{process.relative_path}]({_index_link(process.relative_path)})"])
            rows.append(["Scene", f"{len(scenes)} scenes", f"[{process.relative_path}]({_index_link(process.relative_path)})"])
        else:
            rows.append(["Task/Screen/Scene", "MISSING", "未找到 process-task-interface-model"])

        rows.append(["Screen Blueprint", f"{len(screens)} blueprint(s)", ", ".join(f"[{s.relative_path}]({_index_link(s.relative_path)})" for s in screens[:3]) or "—"])

        if api_registry and api_registry.parsed:
            reqs = api_registry.parsed.get("requirements", []) or []
            req_ids = [r.get("id") for r in reqs if isinstance(r, dict) and r.get("id")]
            id_summary = ", ".join(f"`{rid}`" for rid in req_ids[:3]) or "—"
            rows.append(["API Requirement", f"{len(reqs)} requirement(s): {id_summary}", f"[{api_registry.relative_path}]({_index_link(api_registry.relative_path)})"])
        else:
            rows.append(["API Requirement", "MISSING", "未找到 api-requirement-registry"])

        if test_map and test_map.parsed:
            acceptances = test_map.parsed.get("acceptances", []) or []
            rows.append(["Test", f"{len(acceptances)} acceptance(s)", f"[{test_map.relative_path}]({_index_link(test_map.relative_path)})"])
        else:
            rows.append(["Test", "MISSING", "未找到 test-acceptance-map"])

        self.add_table(["层级", "数量 / ID", "来源"], rows)
        return self.render()


class TaskContextIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-TASK-CONTEXT: 当前任务上下文索引")
        self.add()
        self.add(f"> 针对当前 Trellis Task `{self.ctx.task_id}` 的最小充分上下文。")
        self.add()

        current_task = self.ctx.task

        if current_task:
            self.add("## 当前任务")
            self.add()
            self.add(f"- task_id: `{current_task.get('task_id', '—')}`")
            self.add(f"- title: {current_task.get('title', '—')}")
            self.add(f"- status: `{current_task.get('status', '—')}`")
            self.add(f"- directory: `{current_task.get('_task_dir', '—')}`")
            self.add()
        else:
            self.add("_未在 `.trellis/tasks` 下找到匹配任务；显示所有已发现任务。_")
            self.add()
            for t in self.ctx.catalog.tasks[:10]:
                self.add(f"- `{t.get('task_id') or t.get('title')}` — {t.get('status', 'unknown')}")
        self.add()

        profile = _artifact_profile(self.ctx)
        self.add("## Task-scoped artifact profile")
        self.add()
        self.add(f"- status: `{profile['status']}`")
        self.add(f"- required: {', '.join(profile['required']) or '—'}")
        self.add(f"- conditional: {', '.join(item['document_type'] for item in profile['conditional']) or '—'}")
        self.add(f"- not_applicable: {', '.join(item['document_type'] for item in profile['not_applicable']) or '—'}")
        self.add(f"- missing_required: {', '.join(profile['missing_required']) or '—'}")
        self.add()

        self.add("## 当前任务应读取的文档")
        self.add()
        priority_types = [
            "blueprint-baseline",
            "frontend-implementation-plan",
            "screen-blueprint",
            "component-selection-register",
            "state-ownership-matrix",
            "api-requirement-registry",
            "frontend-predevelopment-confirmation",
            "frontend-p2-authorization-receipt",
        ]
        for dt in priority_types:
            artifacts = self.ctx.catalog.artifacts_by_document_type(dt)
            if artifacts:
                for a in artifacts[:2]:
                    self.add(f"- [{a.relative_path}]({_index_link(a.relative_path)}) `{a.sha256[:16]}`")
            else:
                self.add(f"- `{dt}` ⚠️ 缺失")
        self.add()

        self.add("## 适用 Hard Spec")
        self.add()
        for path in sorted(self._hard_spec_paths()):
            self.add(f"- `{path}`")
        self.add()

        self.add("## 禁止动作")
        self.add()
        self.add("- 修改 `outputs/frontend/00_input/blueprint-baseline.yaml`")
        self.add("- 修改 `outputs/handoffs/frontend-to-backend/**` 以外的后端契约文件")
        self.add("- 在 `ACCEPTED` 之前变更 `api-requirement-registry` 中的需求语义")
        self.add()
        return self.render()

    def _hard_spec_paths(self) -> list[str]:
        project_root = self.ctx.catalog.project_root
        paths: list[Path] = []
        frontend = project_root / ".trellis" / "spec" / "frontend"
        backend = project_root / ".trellis" / "spec" / "backend"
        if frontend.is_dir():
            paths.extend(frontend.glob("*.md"))
        if backend.is_dir():
            paths.extend(backend.rglob("*.md"))
        return sorted(path.relative_to(project_root).as_posix() for path in paths)


class CurrentStateIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-CURRENT-STATE: 统一当前状态仪表盘")
        self.add()
        self.add("> 聚合前后端生命周期、阻断项计数与最近动作。")
        self.add()

        current_state = self.ctx.catalog.artifact_by_document_type("frontend-current-state")
        if current_state and current_state.parsed:
            parsed = current_state.parsed
            self.add(f"- delivery_state: `{parsed.get('delivery_state', 'unknown')}`")
            self.add(f"- missing_count: {parsed.get('missing_count', '—')}")
            self.add(f"- summary: {parsed.get('summary', '—')}")
            self.add()
            conditions = parsed.get("conditions", [])
            if conditions:
                rows = []
                for cond in conditions:
                    rows.append([
                        cond.get("id", "—"),
                        cond.get("state", "—"),
                        cond.get("reason_code", "—"),
                        cond.get("message", "—"),
                    ])
                self.add_table(["条件", "状态", "原因码", "消息"], rows)
        else:
            self.add("_未找到 `frontend-current-state` artifact；请运行 `pomaster.py status`。_")
            self.add()

        lifecycle = self.ctx.catalog.artifact_by_document_type("frontend-lifecycle")
        if lifecycle and lifecycle.parsed:
            tracks = lifecycle.parsed.get("tracks", {})
            self.add("## 生命周期轨道")
            self.add()
            rows = [[name, data.get("state", "—")] for name, data in tracks.items() if isinstance(data, dict)]
            self.add_table(["轨道", "状态"], rows)
        self.add()
        return self.render()


class ExceptionIndexBuilder(_MarkdownBuilder):
    def build(self) -> str:
        self.add("# INDEX-EXCEPTION: 阻断项与例外登记")
        self.add()
        self.add("> 聚合所有 open / blocked 的异常、偏离、待处理决策。")
        self.add()

        total = 0

        # readiness audit exceptions
        readiness = self.ctx.catalog.artifact_by_document_type("frontend-readiness-audit")
        if readiness and readiness.parsed:
            exceptions = readiness.parsed.get("exceptions", [])
            if exceptions:
                self.add(f"## 开发准备度异常 ({len(exceptions)})")
                self.add()
                for exc in exceptions:
                    self.add(f"- `{exc.get('dimension', '—')}`: {exc.get('message', '—')} ({exc.get('severity', '—')})")
                self.add()
                total += len(exceptions)

        # drift register
        drift = self.ctx.catalog.artifact_by_document_type("drift-register")
        if drift and drift.parsed:
            items = [i for i in (drift.parsed.get("items", []) or []) if isinstance(i, dict) and i.get("state") in ("open", "accepted")]
            if items:
                self.add(f"## 漂移登记 ({len(items)})")
                self.add()
                for item in items:
                    self.add(f"- `{item.get('id', '—')}`: {item.get('description', '—')} [{item.get('state', '—')}]")
                self.add()
                total += len(items)

        # bp feedback
        feedback = self.ctx.catalog.artifact_by_document_type("bp-feedback-register")
        if feedback and feedback.parsed:
            questions = [q for q in (feedback.parsed.get("questions", []) or []) if isinstance(q, dict) and q.get("status") in ("open", "awaiting-response", "conflict")]
            if questions:
                self.add(f"## BP 反馈待处理 ({len(questions)})")
                self.add()
                for q in questions:
                    self.add(f"- `{q.get('id', '—')}`: {q.get('text', '—')} [{q.get('status', '—')}]")
                self.add()
                total += len(questions)

        if total == 0:
            self.add("_当前未发现 open / blocked 异常。_")
            self.add()

        self.add(f"**总计异常/阻断项: {total}**")
        self.add()
        return self.render()


class TaskContextManifestBuilder:
    def build(self, ctx: IndexContext) -> dict[str, Any]:
        project_root = ctx.catalog.project_root
        task_id = ctx.task_id

        current_task = ctx.task

        read_only: list[str] = []
        read_write: list[str] = []
        depends_on: list[str] = []
        forbidden: list[str] = []

        # Priority read-only sources
        for dt in [
            "blueprint-baseline",
            "frontend-domain-projection",
            "process-task-interface-model",
            "technical-assessment",
            "engineering-decision-log",
            "bp-feedback-register",
            "uiux-functional-spec",
            "frontend-implementation-plan",
            "frontend-action-responsibility-matrix",
            "frontend-predevelopment-confirmation",
            "frontend-p2-authorization-receipt",
        ]:
            for a in ctx.catalog.artifacts_by_document_type(dt):
                if a.relative_path not in read_only:
                    read_only.append(a.relative_path)

        # Current task slice (screen blueprints + api requirements + implementation plan)
        for a in ctx.catalog.artifacts_by_document_type("screen-blueprint"):
            read_write.append(a.relative_path)
        for a in ctx.catalog.artifacts_by_document_type("api-requirement-registry"):
            read_write.append(a.relative_path)
        for a in ctx.catalog.artifacts_by_document_type("frontend-implementation-plan"):
            read_write.append(a.relative_path)

        # Dependencies from handoff / backend response
        for a in ctx.catalog.artifacts_by_document_type("frontend-backend-contract"):
            depends_on.append(a.relative_path)
        response_path = (project_root / BACKEND_HANDOFF_DIR / "response.yaml").relative_to(project_root).as_posix()
        if (project_root / response_path).is_file():
            depends_on.append(response_path)

        # Forbidden paths
        forbidden.extend([
            "outputs/frontend/00_input/blueprint-baseline.yaml",
            "outputs/handoffs/backend-to-frontend/response.yaml",
        ])

        # Hard specs
        hard_specs = []
        for lane in ("frontend", "backend"):
            spec_root = project_root / ".trellis" / "spec" / lane
            if spec_root.is_dir():
                hard_specs.extend(
                    path.relative_to(project_root).as_posix()
                    for path in spec_root.rglob("*.md")
                )
        hard_specs = sorted(set(hard_specs))

        return {
            "schema_version": 1,
            "document_type": "task-context-manifest",
            "task_id": task_id,
            "generated_at": ctx.generated_at,
            "generation_sha256": ctx.generation_sha256,
            "task": {
                "task_id": current_task.get("id") or current_task.get("name") or task_id,
                "title": current_task.get("title"),
                "status": current_task.get("status"),
                "task_dir": current_task.get("_task_dir"),
            },
            "context": {
                "read_only": sorted(set(read_only)),
                "read_write": sorted(set(read_write)),
                "depends_on": sorted(set(depends_on)),
                "forbidden": sorted(set(forbidden)),
                "hard_specs": hard_specs,
            },
            "artifact_profile": _artifact_profile(ctx),
            "role_invocations": _role_invocations(ctx),
            "source_digest": _source_digest(ctx.catalog),
        }


def _artifact_profile(ctx: IndexContext) -> dict[str, Any]:
    """Normalize the optional task-scoped required/conditional/N-A artifact slice."""

    known = set(ctx.catalog.document_contracts.get("document_types", {}))
    raw = ctx.task.get("artifact_profile")
    if raw is None:
        return {
            "status": "needs_curation",
            "required": [],
            "conditional": [],
            "not_applicable": [],
            "missing_required": [],
            "unclassified_count": len(known),
        }
    if not isinstance(raw, dict):
        raise IndexError("task artifact_profile must be an object")
    required = raw.get("required", [])
    conditional = raw.get("conditional", [])
    not_applicable = raw.get("not_applicable", [])
    if not isinstance(required, list) or not all(isinstance(item, str) for item in required):
        raise IndexError("task artifact_profile.required must be a list of document types")
    if not isinstance(conditional, list) or not all(
        isinstance(item, dict) and isinstance(item.get("document_type"), str) and isinstance(item.get("when"), str)
        for item in conditional
    ):
        raise IndexError("task artifact_profile.conditional rows require document_type and when")
    if not isinstance(not_applicable, list) or not all(
        isinstance(item, dict)
        and isinstance(item.get("document_type"), str)
        and isinstance(item.get("reason"), str)
        and bool(item.get("reason").strip())
        and isinstance(item.get("evidence_refs"), list)
        and bool(item.get("evidence_refs"))
        for item in not_applicable
    ):
        raise IndexError("task artifact_profile.not_applicable rows require document_type, reason and evidence_refs")
    classified = set(required)
    classified.update(item["document_type"] for item in conditional)
    classified.update(item["document_type"] for item in not_applicable)
    unknown = sorted(classified - known)
    if unknown:
        raise IndexError("task artifact_profile references unknown document types: " + ", ".join(unknown))
    if len(classified) != len(required) + len(conditional) + len(not_applicable):
        raise IndexError("task artifact_profile document types must be mutually exclusive")
    present = {artifact.document_type for artifact in ctx.catalog.artifacts}
    missing_required = sorted(set(required) - present)
    return {
        "status": "complete" if not missing_required else "incomplete",
        "required": sorted(required),
        "conditional": sorted(conditional, key=lambda item: item["document_type"]),
        "not_applicable": sorted(not_applicable, key=lambda item: item["document_type"]),
        "missing_required": missing_required,
        "unclassified_count": len(known - classified),
    }


def _role_invocations(ctx: IndexContext) -> list[dict[str, str]]:
    required = {
        "skill_id", "owner_component", "task_id", "review_range", "repository_revision",
        "generated_at", "authority", "result", "source_digest", "artifact_sha256", "supersedes",
    }
    rows: list[dict[str, str]] = []
    for artifact in ctx.catalog.artifacts:
        if not artifact.relative_path.startswith(SKILL_INVOCATION_DIR + "/") or not artifact.relative_path.endswith("/invocation.json"):
            continue
        value = artifact.parsed or {}
        freshness = "invalid"
        if (
            required.issubset(value)
            and value.get("schema_version") == 1
            and value.get("document_type") == "role-skill-invocation"
            and value.get("authority") == "snapshot"
            and value.get("result") in {"passed", "blocked", "needs_review", "not_applicable"}
            and re.fullmatch(r"[0-9a-f]{64}", str(value.get("source_digest")))
        ):
            freshness = "historical"
            task_meta = ctx.task.get("meta") if isinstance(ctx.task.get("meta"), dict) else {}
            task_review_range = ctx.task.get("review_range") or task_meta.get("review_range")
            task_revision = (
                ctx.task.get("repository_revision")
                or ctx.task.get("commit")
                or task_meta.get("repository_revision")
            )
            if value.get("task_id") == ctx.task_id:
                freshness = "unbound" if not task_review_range or not task_revision else "current"
                if task_review_range and value.get("review_range") != task_review_range:
                    freshness = "stale"
                if task_revision and value.get("repository_revision") != task_revision:
                    freshness = "stale"
            hashes = value.get("artifact_sha256")
            # P6-1 (PM-OUT-02): a skill whose report files have other names
            # (QA gate: result-check.md / final-report.html) declares them in
            # artifact_roles; both role files must be hashed.  Without the field
            # the legacy names report.md / summary.html are required.
            roles = value.get("artifact_roles")
            if roles is None:
                role_files = {"report.md", "summary.html"}
            elif (
                isinstance(roles, dict)
                and {"report", "summary"}.issubset(roles)
                and all(isinstance(roles[key], str) and roles[key] for key in ("report", "summary"))
            ):
                role_files = {roles["report"], roles["summary"]}
            else:
                role_files = None
            if (
                not isinstance(hashes, dict)
                or role_files is None
                or not role_files.issubset(hashes)
                or not isinstance(value.get("supersedes"), list)
            ):
                freshness = "invalid"
            else:
                base = ctx.catalog.project_root / PurePosixPath(artifact.relative_path).parent
                for relative, expected in hashes.items():
                    path = base / str(relative)
                    if (
                        not path.is_file()
                        or not re.fullmatch(r"[0-9a-f]{64}", str(expected))
                        or _sha256_file(path) != expected
                    ):
                        freshness = "stale"
                        break
        rows.append({
            "path": artifact.relative_path,
            "skill_id": str(value.get("skill_id", "unknown")),
            "task_id": str(value.get("task_id", "unknown")),
            "result": str(value.get("result", "unknown")),
            "freshness": freshness,
        })
    return sorted(rows, key=lambda item: item["path"])


def _source_status(value: dict[str, Any] | None) -> str:
    return "✅ 已加载" if value else "❌ 缺失"


def _text_status(value: str | None) -> str:
    return "✅ 已加载" if value else "⚠️ 缺失"


def _infer_lifecycle_stage(document_type: str, paths: list[str]) -> str:
    for p in paths:
        if "00_input" in p:
            return "input"
        if "10_planned" in p:
            return "prepare"
        if "20_verified" in p:
            return "maintain"
        if "handoffs" in p:
            return "implement"
    return "unknown"


def _downstream_artifacts(document_type: str) -> list[str]:
    """Best-effort downstream mapping based on document type."""
    mapping: dict[str, list[str]] = {
        "blueprint-baseline": ["frontend-domain-projection", "process-task-interface-model", "frontend-lifecycle"],
        "process-task-interface-model": ["screen-blueprint", "uiux-functional-spec", "traceability-plan"],
        "screen-blueprint": ["api-requirement-registry", "frontend-implementation-plan", "frontend-predevelopment-confirmation"],
        "api-requirement-registry": ["frontend-backend-contract", "frontend-backend-feature-source"],
        "frontend-predevelopment-confirmation": ["frontend-p2-authorization-receipt"],
        "frontend-implementation-plan": ["code-anatomy", "frontend-maintenance-receipt"],
    }
    return mapping.get(document_type, [])


def _gates_for_artifact(document_type: str) -> list[str]:
    mapping: dict[str, list[str]] = {
        "blueprint-baseline": ["P0"],
        "frontend-lifecycle": ["P1"],
        "technical-assessment": ["P1"],
        "frontend-predevelopment-confirmation": ["P2"],
        "frontend-p2-authorization-receipt": ["P2"],
        "frontend-implementation-plan": ["P3"],
        "frontend-backend-contract": ["P4"],
        "frontend-anatomy-sync-receipt": ["P5"],
        "frontend-current-state": ["P6"],
        "frontend-maintenance-receipt": ["P7"],
    }
    return mapping.get(document_type, [])


class IndexCompiler:
    """Orchestrate loading sources, building indexes, and writing outputs."""

    def __init__(self, project_root: Path, task_id: str | None = None):
        self.project_root = project_root.resolve()
        self.catalog = SourceCatalog(self.project_root)
        if not isinstance(task_id, str) or not task_id.strip() or task_id == "current-task":
            raise IndexError("--task-id must explicitly identify one Trellis task")
        if not TASK_ID_RE.fullmatch(task_id):
            raise IndexError(f"invalid task identifier: {task_id!r}")
        self.task_id = task_id
        self.task = self._resolve_task(task_id)

    def _resolve_task(self, task_id: str) -> dict[str, Any]:
        matches: list[dict[str, Any]] = []
        for task in self.catalog.tasks:
            aliases = {
                str(task.get(key))
                for key in ("id", "name", "title", "task_id")
                if task.get(key) not in (None, "")
            }
            task_dir = task.get("_task_dir")
            if isinstance(task_dir, str):
                aliases.add(PurePosixPath(task_dir).name)
            if task_id in aliases:
                matches.append(task)
        if not matches:
            raise IndexError(f"explicit task {task_id!r} was not found under {TRELLIS_TASKS_DIR}")
        if len(matches) != 1:
            dirs = sorted(str(task.get("_task_dir")) for task in matches)
            raise IndexError(f"explicit task {task_id!r} is ambiguous: {dirs}")
        return matches[0]

    def _preflight(self) -> None:
        if self.catalog.missing_sources or self.catalog.source_errors:
            details = [f"missing: {path}" for path in self.catalog.missing_sources]
            details.extend(self.catalog.source_errors)
            raise IndexError("index authority preflight failed: " + "; ".join(details))

    @staticmethod
    def generation_sha256(manifest: dict[str, Any]) -> str:
        basis = dict(manifest)
        basis["generation_sha256"] = ""
        return sha256_bytes(canonical(basis))

    def compile_all(self, generated_at: str | None = None) -> dict[str, bytes]:
        self._preflight()
        # GAP-POM-002: when facts are unchanged, reuse the persisted timestamp so
        # repeated dry-runs/confirmations produce byte-identical outputs.
        generated_at = generated_at or _resolve_generated_at(self.project_root, self.catalog) or _format_timestamp()
        ctx = IndexContext(
            catalog=self.catalog,
            task_id=self.task_id,
            task=self.task,
            generation_sha256="0" * 64,
            generated_at=generated_at,
        )

        builders = {
            "root_index": RootIndexBuilder(ctx),
            "lifecycle": LifecycleIndexBuilder(ctx),
            "role": RoleIndexBuilder(ctx),
            "artifact": ArtifactIndexBuilder(ctx),
            "gate": GateIndexBuilder(ctx),
            "traceability": TraceabilityIndexBuilder(ctx),
            "task_context": TaskContextIndexBuilder(ctx),
            "current_state": CurrentStateIndexBuilder(ctx),
            "exception": ExceptionIndexBuilder(ctx),
        }
        payloads: dict[str, bytes] = {}
        for key, builder in builders.items():
            payloads[OUTPUT_PATHS[key]] = builder.build().encode("utf-8")

        manifest = TaskContextManifestBuilder().build(ctx)
        manifest["generation_contract"] = {
            "algorithm": "sha256(canonical-manifest-with-empty-generation_sha256)",
            "member_algorithm": "sha256(file-bytes)",
            "normalized_members": {OUTPUT_PATHS["root_index"]: {"generation_sha256": "0" * 64}},
        }
        manifest["generation_members"] = {
            path: sha256_bytes(payload)
            for path, payload in sorted(payloads.items())
        }
        manifest["generation_sha256"] = ""
        ctx.generation_sha256 = self.generation_sha256(manifest)
        manifest["generation_sha256"] = ctx.generation_sha256
        payloads[OUTPUT_PATHS["task_manifest"]] = canonical(manifest)

        payloads[OUTPUT_PATHS["root_index"]] = RootIndexBuilder(ctx).build().encode("utf-8")

        return payloads

    def write(self, payloads: dict[str, bytes]) -> dict[str, Path]:
        written: dict[str, Path] = {}
        for relative, payload in payloads.items():
            path = self.project_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.read_bytes() == payload:
                continue
            path.write_bytes(payload)
            written[relative] = path
        return written


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task-id", required=True, help="Exact Trellis task id/name/directory (no implicit fallback)")
    parser.add_argument("--dry-run", action="store_true", help="Print JSON summary without writing files")
    parser.add_argument("--stdout", choices=list(OUTPUT_PATHS.keys()), help="Emit one generated file to stdout")
    args = parser.parse_args(argv)

    try:
        compiler = IndexCompiler(args.project_root.resolve(), task_id=args.task_id)
        payloads = compiler.compile_all()

        if args.stdout:
            sys.stdout.buffer.write(payloads[OUTPUT_PATHS[args.stdout]])
            return 0

        if args.dry_run:
            print(json.dumps({
                "ok": True,
                "dry_run": True,
                "task_id": compiler.task_id,
                "outputs": [
                    {"path": path, "sha256": sha256_bytes(payload)}
                    for path, payload in sorted(payloads.items())
                ],
                "missing_sources": compiler.catalog.missing_sources,
                "source_errors": compiler.catalog.source_errors,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        written = compiler.write(payloads)
        print(json.dumps({
            "ok": True,
            "dry_run": False,
            "task_id": compiler.task_id,
            "written": sorted(str(p) for p in written.values()),
            "missing_sources": compiler.catalog.missing_sources,
            "source_errors": compiler.catalog.source_errors,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (IndexError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({
            "ok": False,
            "error": str(exc),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
