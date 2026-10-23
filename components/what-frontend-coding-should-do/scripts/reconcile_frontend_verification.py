#!/usr/bin/env python3
"""校验显式证据并把 v3 前端实现 sidecar 从 DISCOVERED 提升为 VERIFIED。"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import re
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
_POMASTER_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_POMASTER_SCRIPTS) not in sys.path:
    sys.path.append(str(_POMASTER_SCRIPTS))

from legal_advance import validate_retirements  # noqa: E402  root scripts (O6)
from output_path_policy import OutputPathError  # noqa: E402
from scan_frontend_implementation import (  # noqa: E402
    SIDECAR_NAMES,
    VERIFIED_ROOT,
    ScanError,
    atomic_write_set,
    canonical_bytes,
    compute_sidecar_digest,
    derive_snapshot_counts,
    file_sha256,
    load_object,
    load_sidecars,
    stable_id,
)


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
STABLE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
CATEGORY_KEYS = ("code", "api", "test", "runtime")
MODULE_REF_KEYS = (
    "business_ids", "task_ids", "page_ids", "state_ids", "route_ids",
    "code_ids", "api_ids", "test_ids", "runtime_ids",
)


class ReconcileError(ValueError):
    """证据不足、失效或越权。

    ``reason_code`` / ``details`` carry the legal-advance contract code (for
    example ``RETIREMENT_INVALID``) up to root maintain, which otherwise only
    sees the generic orchestration failure.
    """

    def __init__(
        self, message: str, *, reason_code: str | None = None, details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.details = details


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReconcileError(f"{label} 必须是非空字符串")
    return value.strip()


def _require_ids(value: Any, label: str) -> list[str]:
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not STABLE_ID_RE.fullmatch(item.strip()) for item in value)
    ):
        raise ReconcileError(f"{label} 必须是非空稳定 ID 列表")
    result = sorted(set(item.strip() for item in value))
    if len(result) != len(value):
        raise ReconcileError(f"{label} 含重复 ID")
    return result


def _source_indices(sidecars: dict[str, dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    code = sidecars["01_code-anatomy.yaml"]
    collections = {
        "code": [*code.get("coordinates", []), *code.get("routes", [])],
        "api": sidecars["03_api-integration-map.yaml"].get("operations", []),
        "test": sidecars["04_test-acceptance-map.yaml"].get("acceptances", []),
        "runtime": sidecars["02_runtime-build-map.yaml"].get("entries", []),
    }
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for category, values in collections.items():
        if not isinstance(values, list):
            raise ReconcileError(f"{category} sidecar 记录必须是列表")
        index: dict[str, dict[str, Any]] = {}
        for item in values:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise ReconcileError(f"{category} sidecar 含无效记录")
            if item["id"] in index:
                raise ReconcileError(f"{category} sidecar 稳定 ID 重复：{item['id']}")
            index[item["id"]] = item
        result[category] = index
    return result


def _validate_metadata(snapshot: dict[str, Any], evidence: dict[str, Any], sidecars: dict[str, dict[str, Any]]) -> None:
    if evidence.get("schema_version") != 3 or evidence.get("document_type") != "frontend-verification-evidence":
        raise ReconcileError("evidence 必须是 schema_version=3 的 frontend-verification-evidence")
    for key in ("blueprint_sha256", "task_id", "review_range", "repository_revision"):
        if evidence.get(key) != snapshot.get(key):
            raise ReconcileError(f"evidence.{key} 与 discovered snapshot 不一致")
    verified_at = _require_text(evidence.get("verified_at"), "evidence.verified_at")
    try:
        parsed = datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
    except ValueError as exc:
        raise ReconcileError("evidence.verified_at 必须是带时区 ISO-8601") from exc
    for name in SIDECAR_NAMES:
        document = sidecars[name]
        for key in ("blueprint_sha256", "task_id", "review_range", "repository_revision"):
            if document.get(key) != snapshot.get(key):
                raise ReconcileError(f"{name}.{key} 与 snapshot 不一致")
    actual_digest = compute_sidecar_digest({name: sidecars[name] for name in SIDECAR_NAMES})
    if snapshot.get("source_digest") != actual_digest:
        raise ReconcileError("discovered snapshot source_digest 与当前 sidecar 不一致")
    mismatches = snapshot_derivation_mismatches(snapshot, sidecars)
    if mismatches:
        raise ReconcileError(
            "discovered snapshot 派生字段与 sidecar 不一致："
            + ", ".join(f"{field} (expected {expected!r}, actual {actual!r})" for field, expected, actual in mismatches)
        )


def _verify_record(root: Path, source: dict[str, Any], proof: dict[str, Any], category: str, verified_at: str, revision: str) -> dict[str, Any]:
    identity = _require_text(proof.get("id"), f"categories.{category}.id")
    source_path = source.get("file_path")
    proof_path = proof.get("file_path")
    if not isinstance(source_path, str) or source_path != proof_path:
        raise ReconcileError(f"{identity} evidence file_path 与扫描坐标不一致")
    path = root / source_path
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise ReconcileError(f"{identity} 文件路径逃逸项目根") from exc
    if not path.is_file():
        raise ReconcileError(f"{identity} 当前文件不存在：{source_path}")
    expected = proof.get("file_sha256")
    if not isinstance(expected, str) or not SHA256_RE.fullmatch(expected):
        raise ReconcileError(f"{identity} evidence 缺少有效 file_sha256")
    actual = file_sha256(path)
    if actual != expected or source.get("file_sha256") != actual:
        raise ReconcileError(f"{identity} 文件 hash 已漂移：{source_path}")
    references = proof.get("evidence_refs")
    if not isinstance(references, list) or not references or any(not str(item).strip() for item in references):
        raise ReconcileError(f"{identity} evidence_refs 必须是非空列表")
    if category in {"test", "runtime"} and proof.get("result") != "passed":
        raise ReconcileError(f"{identity} {category} evidence 必须明确 result=passed")
    candidate = deepcopy(source)
    candidate["evidence_state"] = "verified"
    candidate["verification_snapshot"] = {
        "verified_at": verified_at,
        "repository_revision": revision,
        "file_sha256": actual,
        "evidence_refs": sorted(str(item).strip() for item in references),
        **({"result": "passed"} if category in {"test", "runtime"} else {}),
    }
    return candidate


def _promote_collections(
    root: Path, sidecars: dict[str, dict[str, Any]], evidence: dict[str, Any]
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, set[str]]]:
    indices = _source_indices(sidecars)
    categories = evidence.get("categories")
    if not isinstance(categories, dict):
        raise ReconcileError("evidence.categories 必须是对象")
    promoted: dict[str, dict[str, dict[str, Any]]] = {key: {} for key in CATEGORY_KEYS}
    verified_ids: dict[str, set[str]] = {key: set() for key in CATEGORY_KEYS}
    verified_at = str(evidence["verified_at"])
    revision = str(evidence["repository_revision"])
    for category in CATEGORY_KEYS:
        proofs = categories.get(category)
        if not isinstance(proofs, list) or not proofs:
            raise ReconcileError(f"evidence.categories.{category} 必须是非空列表")
        seen: set[str] = set()
        for index, proof in enumerate(proofs):
            if not isinstance(proof, dict):
                raise ReconcileError(f"categories.{category}[{index}] 必须是对象")
            identity = _require_text(proof.get("id"), f"categories.{category}[{index}].id")
            if identity in seen:
                raise ReconcileError(f"categories.{category} evidence ID 重复：{identity}")
            seen.add(identity)
            source = indices[category].get(identity)
            if source is None:
                raise ReconcileError(f"{category} evidence 引用未扫描 ID：{identity}")
            promoted[category][identity] = _verify_record(root, source, proof, category, verified_at, revision)
            verified_ids[category].add(identity)
    return promoted, verified_ids


def _replace_records(values: list[dict[str, Any]], replacements: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((deepcopy(replacements.get(item.get("id"), item)) for item in values), key=lambda item: str(item.get("id", "")))


def _add_node(nodes: dict[str, dict[str, Any]], identity: str, kind: str, state: str = "verified") -> None:
    nodes.setdefault(identity, {"id": identity, "kind": kind, "coordinate_state": state, "repository_coordinate": None})
    nodes[identity]["coordinate_state"] = state


def _edge(source: str, relation: str, target: str) -> dict[str, Any]:
    return {
        "id": stable_id("EDGE", source, relation, target),
        "source_id": source,
        "relation": relation,
        "target_id": target,
        "evidence_state": "direct-verified",
    }


def _link_many(edges: dict[str, dict[str, Any]], sources: list[str], relation: str, targets: list[str]) -> None:
    for source in sources:
        for target in targets:
            candidate = _edge(source, relation, target)
            edges[candidate["id"]] = candidate


def _normalize_modules(evidence: dict[str, Any], verified_ids: dict[str, set[str]]) -> list[dict[str, Any]]:
    raw_modules = evidence.get("modules")
    if not isinstance(raw_modules, list) or not raw_modules:
        raise ReconcileError("evidence.modules 必须是非空列表")
    modules: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_modules):
        if not isinstance(raw, dict):
            raise ReconcileError(f"evidence.modules[{index}] 必须是对象")
        identity = _require_text(raw.get("id"), f"evidence.modules[{index}].id")
        if not STABLE_ID_RE.fullmatch(identity):
            raise ReconcileError(f"evidence.modules[{index}].id 必须是稳定 ID")
        if identity in seen:
            raise ReconcileError(f"module ID 重复：{identity}")
        seen.add(identity)
        module = {"id": identity, "evidence_state": "verified"}
        for key in MODULE_REF_KEYS:
            module[key] = _require_ids(raw.get(key), f"modules[{identity}].{key}")
        if not set(module["route_ids"] + module["code_ids"]).issubset(verified_ids["code"]):
            raise ReconcileError(f"{identity} 引用了未 VERIFIED 的 route/code ID")
        if not set(module["api_ids"]).issubset(verified_ids["api"]):
            raise ReconcileError(f"{identity} 引用了未 VERIFIED 的 API ID")
        if not set(module["test_ids"]).issubset(verified_ids["test"]):
            raise ReconcileError(f"{identity} 引用了未 VERIFIED 的 test ID")
        if not set(module["runtime_ids"]).issubset(verified_ids["runtime"]):
            raise ReconcileError(f"{identity} 引用了未 VERIFIED 的 runtime ID")
        modules.append(module)
    return sorted(modules, key=lambda item: item["id"])


def _collect_declared_ids(value: Any) -> set[str]:
    result: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "id" and isinstance(item, str):
                result.add(item)
            else:
                result.update(_collect_declared_ids(item))
    elif isinstance(value, list):
        for item in value:
            result.update(_collect_declared_ids(item))
    return result


def _module_results(
    modules: list[dict[str, Any]], promoted: dict[str, dict[str, dict[str, Any]]]
) -> list[dict[str, Any]]:
    """Project verified records into the evidence shape consumed by lifecycle reconcile."""

    def references(category: str, identities: list[str]) -> list[str]:
        result = {
            str(reference).strip()
            for identity in identities
            for reference in (promoted[category][identity].get("verification_snapshot") or {}).get(
                "evidence_refs", []
            )
            if str(reference).strip()
        }
        if not result:
            raise ReconcileError(
                f"module lifecycle evidence 缺少 {category} 的显式 evidence_refs"
            )
        return sorted(result)

    results: list[dict[str, Any]] = []
    for module in modules:
        results.append({
            "id": module["id"],
            "outcome": "verified",
            "evidence": {
                "code": references(
                    "code", sorted(set(module["route_ids"] + module["code_ids"]))
                ),
                "frontend-contract": references("api", module["api_ids"]),
                "test": references("test", module["test_ids"]),
                "runtime": references("runtime", module["runtime_ids"]),
            },
            "notes": "由同一 verified snapshot 的显式代码、API、测试和运行时证据派生",
        })
    return results


SNAPSHOT_IDENTITY_KEYS = ("blueprint_sha256", "task_id", "review_range", "repository_revision")


def derive_verified_snapshot_fields(sidecars: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``verified_module_ids`` and ``module_results`` re-derived from verified sidecars (P3-6)."""

    modules = [item for item in sidecars["01_code-anatomy.yaml"].get("modules") or [] if isinstance(item, dict)]
    return {
        "verified_module_ids": [item["id"] for item in modules],
        "module_results": _module_results(modules, _source_indices(sidecars)),
    }


def snapshot_derivation_mismatches(
    snapshot: dict[str, Any], sidecars: dict[str, dict[str, Any]]
) -> list[tuple[str, Any, Any]]:
    """``(field, expected, actual)`` for every snapshot field that is not what its sidecars derive.

    ``counts`` always; ``verified_module_ids`` / ``module_results`` for a
    verified snapshot; identity keys against every sidecar that carries them.
    The snapshot is not covered by ``source_digest``, so its derived values are
    recomputed here instead of being trusted (PM-OUT-05).
    """

    mismatches: list[tuple[str, Any, Any]] = []
    counts = snapshot.get("counts") if isinstance(snapshot.get("counts"), dict) else {}
    for key, expected in derive_snapshot_counts(sidecars).items():
        if counts.get(key) != expected:
            mismatches.append((f"counts.{key}", expected, counts.get(key)))
    if snapshot.get("evidence_state") == "verified":
        try:
            derived = derive_verified_snapshot_fields(sidecars)
        except (ReconcileError, KeyError, TypeError) as exc:
            mismatches.append(("module_results", "derivable from verified sidecars", str(exc)))
        else:
            for key in ("verified_module_ids", "module_results"):
                if snapshot.get(key) != derived[key]:
                    mismatches.append((key, derived[key], snapshot.get(key)))
    for name in SIDECAR_NAMES:
        document = sidecars.get(name) or {}
        for key in SNAPSHOT_IDENTITY_KEYS:
            if key in document and document.get(key) != snapshot.get(key):
                mismatches.append((f"{key}@{name}", document.get(key), snapshot.get(key)))
    return mismatches


def _missing_records(sidecars: dict[str, dict[str, Any]]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Current records whose evidence_state is ``missing``, with their category."""
    result: dict[str, tuple[str, dict[str, Any]]] = {}
    for category, index in _source_indices(sidecars).items():
        for identity, item in index.items():
            if item.get("evidence_state") == "missing":
                result[identity] = (category, item)
    return result


def _validated_retirements(
    sidecars: dict[str, dict[str, Any]], evidence: dict[str, Any], root: Path | None = None,
) -> list[dict[str, Any]]:
    """Validate ``evidence.retirements`` against the legal-advance retirement ledger.

    ``missing_retired`` retires a current missing record; ``opt_in_retired``
    (P3-3) retires an adopted opt-in governance layer whose artifact is gone.
    """
    entries = evidence.get("retirements")
    if entries is None:
        return []
    missing = _missing_records(sidecars)
    errors = validate_retirements(
        entries, lane="frontend", actor=None,
        candidates={identity: record for identity, (_category, record) in missing.items()},
    )
    if not errors:
        from frontend_gate_registry import opt_in_visibility  # noqa: PLC0415

        layers = {layer for layer, _probe in opt_in_visibility()}
        for index, entry in enumerate(entries):
            if entry.get("kind") == "opt_in_retired":
                anchor = entry["last_anchor"]
                if anchor.get("layer") not in layers:
                    errors.append(f"retirements[{index}].last_anchor.layer is not an opt-in layer")
                elif root is not None and (root / str(anchor.get("path"))).exists():
                    errors.append(f"retirements[{index}] retires {anchor.get('layer')} but its artifact still exists")
                continue
            if entry.get("kind") != "missing_retired":
                errors.append(f"retirements[{index}].kind must be missing_retired or opt_in_retired in reconcile")
                continue
            category = missing[entry["id"]][0]
            if entry["last_anchor"].get("category") != category:
                errors.append(f"retirements[{index}].last_anchor.category must be {category}")
    if errors:
        raise ReconcileError(
            "retirements 无效 / invalid retirements: " + "; ".join(errors),
            reason_code="RETIREMENT_INVALID",
            details={"errors": errors[:50]},
        )
    return [deepcopy(entry) for entry in entries]


def reconcile(
    root: Path,
    evidence: dict[str, Any],
    *,
    sidecars: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Reconcile explicit evidence with persisted or caller-supplied scan outputs."""

    sidecars = sidecars or load_sidecars(root)
    snapshot = sidecars["00_verification-snapshot.yaml"]
    _validate_metadata(snapshot, evidence, sidecars)
    retirements = _validated_retirements(sidecars, evidence, root)
    retired_ids = {entry["id"] for entry in retirements if entry.get("kind") == "missing_retired"}
    promoted, verified_ids = _promote_collections(root, sidecars, evidence)
    overlap = sorted(retired_ids & {identity for values in verified_ids.values() for identity in values})
    if overlap:
        raise ReconcileError("同一记录不能既被验证又被退役：" + ", ".join(overlap))
    modules = _normalize_modules(evidence, verified_ids)
    baseline = load_object(root / "outputs/frontend/00_input/blueprint-baseline.yaml")
    baseline_ids = _collect_declared_ids(baseline.get("semantic_model")) | {
        str(item) for item in baseline.get("scope_ids", []) if isinstance(item, str)
    }
    if (baseline.get("blueprint") or {}).get("sha256") != evidence.get("blueprint_sha256"):
        raise ReconcileError("当前 blueprint-baseline 与 verification evidence 不一致")
    for module in modules:
        unknown = sorted(set(module["business_ids"]) - baseline_ids)
        if unknown:
            raise ReconcileError(f"{module['id']} 引用了 BP 未声明的 business ID：{', '.join(unknown)}")

    def _active(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Retired records leave the active collections (contract §3.5).
        return [item for item in values if item.get("id") not in retired_ids]

    code = deepcopy(sidecars["01_code-anatomy.yaml"])
    code["coordinates"] = _active(_replace_records(code.get("coordinates", []), promoted["code"]))
    code["routes"] = _active(_replace_records(code.get("routes", []), promoted["code"]))
    code["modules"] = modules
    runtime = deepcopy(sidecars["02_runtime-build-map.yaml"])
    runtime["entries"] = _active(_replace_records(runtime.get("entries", []), promoted["runtime"]))
    api = deepcopy(sidecars["03_api-integration-map.yaml"])
    api["operations"] = _active(_replace_records(api.get("operations", []), promoted["api"]))
    tests = deepcopy(sidecars["04_test-acceptance-map.yaml"])
    tests["acceptances"] = _active(_replace_records(tests.get("acceptances", []), promoted["test"]))

    graph = deepcopy(sidecars["05_traceability-impact-graph.yaml"])
    nodes = {
        item["id"]: deepcopy(item)
        for item in graph.get("nodes", [])
        if isinstance(item, dict) and item.get("id") and item["id"] not in retired_ids
    }
    record_by_id = {
        item["id"]: item
        for values in promoted.values()
        for item in values.values()
    }
    for identity, record in record_by_id.items():
        node = nodes.setdefault(identity, {"id": identity, "kind": record.get("kind", "implementation")})
        node.update({
            "coordinate_state": "verified",
            "repository_coordinate": {"file_path": record.get("file_path"), "symbol": record.get("symbol")},
            "file_sha256": record.get("file_sha256"),
            "verification_snapshot": deepcopy(record.get("verification_snapshot")),
        })
    edges = {
        item["id"]: deepcopy(item)
        for item in graph.get("edges", [])
        if isinstance(item, dict) and item.get("id")
        and item.get("source_id") not in retired_ids and item.get("target_id") not in retired_ids
    }
    for module in modules:
        for identity in module["business_ids"]:
            _add_node(nodes, identity, "business")
        for identity in module["task_ids"]:
            _add_node(nodes, identity, "task")
        for identity in module["page_ids"]:
            _add_node(nodes, identity, "page")
        for identity in module["state_ids"]:
            _add_node(nodes, identity, "state")
        _link_many(edges, module["business_ids"], "fulfilled_by", module["task_ids"])
        _link_many(edges, module["task_ids"], "presented_as", module["page_ids"])
        _link_many(edges, module["page_ids"], "has_state", module["state_ids"])
        _link_many(edges, module["state_ids"], "entered_by", module["route_ids"])
        _link_many(edges, module["route_ids"], "renders", module["code_ids"])
        _link_many(edges, module["code_ids"], "invokes", module["api_ids"])
        _link_many(edges, module["api_ids"], "verified_by", module["test_ids"])
        _link_many(edges, module["test_ids"], "observed_in", module["runtime_ids"])
    graph["nodes"] = sorted(nodes.values(), key=lambda item: str(item.get("id", "")))
    graph["edges"] = sorted(edges.values(), key=lambda item: str(item.get("id", "")))

    drift = deepcopy(sidecars["06_drift-register.yaml"])
    raw_drift = evidence.get("drift_items", [])
    if not isinstance(raw_drift, list):
        raise ReconcileError("evidence.drift_items 必须是列表")
    normalized_drift: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(raw_drift):
        if not isinstance(item, dict):
            raise ReconcileError(f"drift_items[{index}] 必须是对象")
        candidate = deepcopy(item)
        candidate["id"] = _require_text(candidate.get("id"), f"drift_items[{index}].id")
        if candidate["id"] in normalized_drift:
            raise ReconcileError(f"drift_items[{index}].id 重复：{candidate['id']}")
        if candidate.get("state") not in {"open", "accepted", "resolved", "stale"}:
            raise ReconcileError(f"drift_items[{index}].state 无效")
        if not isinstance(candidate.get("blocking", False), bool):
            raise ReconcileError(f"drift_items[{index}].blocking 必须是布尔值")
        normalized_drift[candidate["id"]] = candidate

    existing_drift = {
        str(item["id"]): deepcopy(item)
        for item in drift.get("items", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]
    }
    for entry in retirements:
        drift_id = stable_id("DRIFT", entry["id"], "missing")
        if drift_id in existing_drift:
            existing_drift[drift_id].update({
                "state": "resolved",
                "resolution_ref": f"retirement:{entry['id']}",
            })
    omitted_blocking = sorted(
        identity
        for identity, item in existing_drift.items()
        if item.get("blocking") is True
        and item.get("state") == "open"
        and identity not in normalized_drift
    )
    if omitted_blocking:
        raise ReconcileError(
            "禁止通过省略 evidence.drift_items 清除既有 blocking drift："
            + ", ".join(omitted_blocking)
        )
    existing_drift.update(normalized_drift)
    drift["items"] = sorted(existing_drift.values(), key=lambda item: str(item["id"]))
    if retirements:
        ledger = {
            str(item.get("id")): item
            for item in drift.get("retirements", [])
            if isinstance(item, dict)
        }
        for entry in retirements:
            ledger[entry["id"]] = {**entry, "retired_at": evidence["verified_at"]}
        drift["retirements"] = sorted(ledger.values(), key=lambda item: str(item.get("id")))

    for document in (code, runtime, api, tests, graph, drift):
        document["repository_revision"] = evidence["repository_revision"]
        document["verified_at"] = evidence["verified_at"]
    documents = {
        "01_code-anatomy.yaml": code,
        "02_runtime-build-map.yaml": runtime,
        "03_api-integration-map.yaml": api,
        "04_test-acceptance-map.yaml": tests,
        "05_traceability-impact-graph.yaml": graph,
        "06_drift-register.yaml": drift,
    }
    digest = compute_sidecar_digest(documents)
    verified_snapshot = deepcopy(snapshot)
    # Counts are derived from the sidecars actually written (retired records left them).
    verified_snapshot["counts"] = derive_snapshot_counts(documents)
    verified_snapshot.update({
        "source_digest": digest,
        "evidence_state": "verified",
        "verified_at": evidence["verified_at"],
        "evidence_digest": hashlib.sha256(canonical_bytes(evidence)).hexdigest(),
        "verified_module_ids": [item["id"] for item in modules],
        "module_results": _module_results(modules, promoted),
        "trigger": {
            "first-development": "first-implementation",
            "first-implementation": "first-implementation",
            "maintenance": "change",
            "change": "change",
            "adoption": "adoption",
        }.get(str(snapshot.get("trigger")), "change"),
    })
    return {"00_verification-snapshot.yaml": verified_snapshot, **documents}


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        documents = reconcile(root, load_object(args.evidence.resolve()))
        decision, changed_outputs = atomic_write_set(root, documents, args.confirm)
        print(json.dumps({
            "ok": True,
            "decision": decision,
            "dry_run": not args.confirm,
            "source_digest": documents["00_verification-snapshot.yaml"]["source_digest"],
            "changed_outputs": changed_outputs,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ReconcileError, ScanError, OutputPathError, OSError, json.JSONDecodeError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
