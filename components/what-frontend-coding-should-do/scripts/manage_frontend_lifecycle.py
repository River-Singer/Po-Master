#!/usr/bin/env python3
"""Manage v3 frontend planning, implementation, maintenance, and closeout tracks.

Schema-v2 inputs remain supported for one migration cycle. New consumers use four
orthogonal tracks instead of deriving every state from one phase.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manage_blueprint_feedback import validate_readiness_exceptions  # noqa: E402
from compile_uiux_functional_spec import validate_ready_page_contracts  # noqa: E402
from compile_frontend_preimplementation import (  # noqa: E402
    PreparationError,
    verify_trellis_hard_spec_context,
)
from compile_frontend_anatomy import (  # noqa: E402
    AnatomyV3Error,
    BODY_MARKER as ANATOMY_BODY_MARKER,
    BODY_PREFIX as ANATOMY_BODY_PREFIX,
    FRONTMATTER as ANATOMY_FRONTMATTER,
    GENERATED_MARKER as ANATOMY_GENERATED_MARKER,
    SOURCE_PREFIX as ANATOMY_SOURCE_PREFIX,
    _body as build_anatomy_body,
    _receipt_is_current as anatomy_receipt_is_current,
    compute_source_digest as compute_anatomy_source_digest,
    load_documents as load_anatomy_documents,
    validate_bytes as validate_anatomy_bytes,
)
from compile_frontend_backend_handoff import (  # noqa: E402
    DEFAULT_CONTRACT as BACKEND_CONTRACT_PATH,
    DEFAULT_MARKDOWN as BACKEND_MARKDOWN_PATH,
    DEFAULT_OPENAPI as BACKEND_OPENAPI_PATH,
    DEFAULT_SOURCE as BACKEND_SOURCE_PATH,
    HandoffError,
    canonical_bytes as backend_canonical_bytes,
    compile_contract as compile_backend_contract,
    compile_candidate_openapi as compile_backend_openapi,
    current_outputs_are_trusted as backend_outputs_are_trusted,
    current_responsibility_binding,
    digest_bytes as backend_digest_bytes,
    lifecycle_handoff_state,
    load_source_bundle as load_backend_source_bundle,
    load_object as load_backend_object,
    pretty_bytes as backend_pretty_bytes,
    receipt_document as build_backend_receipt,
    render_markdown as render_backend_markdown,
)
from delivery_truth_contract import (  # noqa: E402
    AUTHORIZATION_ROOT,
    DeliveryTruthError,
    build_p2_authorization_receipt,
    pretty_bytes as truth_pretty_bytes,
    verify_current_p2_authorization,
)
from frontend_backend_contract import (  # noqa: E402
    ContractModelError,
    validate_compiled_contract as validate_backend_proposal_contract,
)
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402


IMPLEMENTATION_MODES = {"integrated", "contract-first-parallel"}
TRACK_STATES = {
    "planning": {"intake", "assessing", "needs-bp", "plan-ready", "implementation-authorized"},
    "implementation": {"not-started", "in-progress", "frontend-code-complete", "verified", "failed"},
    "backend_contract": {
        "not-applicable",
        "proposal-drafting",
        "proposal-synced",
        "confirmed",
        "baseline",
        "controlled-change",
        "integration-verified",
        "drifted",
    },
    "anatomy": {"absent", "current", "stale", "reconciling", "blocked"},
}
RECEIPT_DECISIONS = {"changed", "already_current", "no_relevant_impact", "blocked"}
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ANATOMY_LANE_STATES = {"current", "blocked"}
BACKEND_LANE_STATES = {
    "not-applicable",
    "proposal-synced",
    "confirmed",
    "baseline",
    "controlled-change",
    "integration-verified",
    "drifted",
}
ANATOMY_VALIDATIONS = {
    "frontend-anatomy-body-integrity-current",
    "frontend-anatomy-source-digest-current",
    "sidecar-source-digest-current",
    "verified-snapshot-current",
}
BACKEND_VALIDATIONS = {
    "backend-source-digest-current",
    "frontend-usage-contract-reconciled",
}


class LifecycleError(ValueError):
    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else sorted(set(errors))
        super().__init__("; ".join(self.errors))


def _blocker_text(value: Any) -> str:
    if isinstance(value, dict):
        code = str(value.get("code") or "BLOCKER")
        message = str(value.get("message") or json.dumps(value, ensure_ascii=False, sort_keys=True))
        return f"{code}: {message}"
    return str(value)


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise LifecycleError(f"文档根节点必须是对象: {path}")
    return value


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _planned_hard_spec_attestation(receipt: dict[str, Any]) -> dict[str, Any]:
    """Project a verified Trellis receipt into a coordinate-free planned attestation."""

    modes: dict[str, list[str]] = {}
    for mode in ("implement", "check"):
        rows = receipt.get("modes", {}).get(mode, [])
        modes[mode] = sorted(
            {
                str(row.get("semantic_id"))
                for row in rows
                if isinstance(row, dict) and isinstance(row.get("semantic_id"), str)
            }
        )
    return {
        "schema_version": 1,
        "document_type": "trellis-hard-spec-context-attestation",
        "task_id": receipt["task_id"],
        "semantic_ids": list(receipt["semantic_ids"]),
        "mode_semantic_ids": modes,
        "digest": receipt["digest"],
    }


def _parse_time(value: str, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed
    except (AttributeError, ValueError) as exc:
        raise LifecycleError(f"{label} 必须是带时区 ISO-8601") from exc


def _atomic_write(path: Path, payload: bytes) -> bool:
    if path.is_file() and path.read_bytes() == payload:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def _restore_backups(backups: dict[Path, Path]) -> list[str]:
    """Restore every backup, keeping on disk the ones that could not be restored.

    A backup that fails to move back is the only remaining copy of the prior
    bytes, so it is dropped from *backups* to take it out of the caller's
    cleanup set.  Returns one description per stranded original.
    """

    stranded: list[str] = []
    for target, backup in list(backups.items()):
        if not backup.exists():
            continue
        try:
            os.replace(backup, target)
        except OSError as restore_error:
            backups.pop(target, None)
            stranded.append(f"{target.absolute()} <- {backup.absolute()} ({restore_error})")
    return stranded


def _stranded_message(stranded: list[str]) -> str:
    return (
        "回滚失败：原件未能移回，但字节完好保存在下列备份路径，请手工移回后再重试"
        "（the prior bytes survive at the listed backup paths; restore it manually "
        "before retrying, and do not delete them）: " + "; ".join(stranded)
    )


def _atomic_write_many(payloads: dict[Path, bytes]) -> list[Path]:
    changed = {path: payload for path, payload in payloads.items() if not path.is_file() or path.read_bytes() != payload}
    if not changed:
        return []
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    replaced: list[Path] = []
    try:
        for target, payload in changed.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            staged[target] = Path(temporary)
        for target in changed:
            if target.exists():
                descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".backup", dir=target.parent)
                os.close(descriptor)
                backup = Path(temporary)
                backup.unlink()
                os.replace(target, backup)
                backups[target] = backup
            os.replace(staged[target], target)
            replaced.append(target)
        for backup in backups.values():
            backup.unlink(missing_ok=True)
        return sorted(changed, key=lambda value: value.as_posix())
    except BaseException as exc:
        for target in reversed(replaced):
            target.unlink(missing_ok=True)
        stranded = _restore_backups(backups)
        if stranded:
            raise LifecycleError(_stranded_message(stranded)) from exc
        raise
    finally:
        for path in staged.values():
            path.unlink(missing_ok=True)
        for path in backups.values():
            path.unlink(missing_ok=True)


def _is_v3(value: dict[str, Any]) -> bool:
    return value.get("schema_version") == 3 and value.get("document_type") == "frontend-lifecycle"


def _tracks(status: dict[str, Any]) -> dict[str, dict[str, Any]]:
    tracks = status.get("tracks")
    if not isinstance(tracks, dict):
        raise LifecycleError("frontend-lifecycle 缺少 tracks")
    errors: list[str] = []
    normalized: dict[str, dict[str, Any]] = {}
    for name, states in TRACK_STATES.items():
        track = tracks.get(name)
        if name == "backend_contract" and track is None:
            track = tracks.get("backend-contract")
        if not isinstance(track, dict) or track.get("state") not in states:
            errors.append(f"tracks.{name}.state 无效")
        else:
            normalized[name] = track
    if errors:
        raise LifecycleError(errors)
    return normalized


def create_lifecycle(blueprint_sha256: str, scope_ids: list[str]) -> dict[str, Any]:
    if len(blueprint_sha256) != 64 or any(ch not in "0123456789abcdef" for ch in blueprint_sha256.lower()):
        raise LifecycleError("blueprint_sha256 必须是 64 位 SHA-256")
    if not scope_ids or len(scope_ids) != len(set(scope_ids)) or any(not item.strip() for item in scope_ids):
        raise LifecycleError("scope_ids 必须是非空无重复列表")
    return {
        "schema_version": 3,
        "document_type": "frontend-lifecycle",
        "blueprint_sha256": blueprint_sha256.lower(),
        "scope_ids": sorted(scope_ids),
        "implementation_mode": "undecided",
        "tracks": {
            "planning": {"state": "intake"},
            "implementation": {"state": "not-started"},
            "backend_contract": {"state": "not-applicable"},
            "anatomy": {"state": "absent", "source_digest": None, "review_range": None},
        },
        "gates": {
            "P0": {"state": "passed", "evidence_refs": [f"sha256:{blueprint_sha256.lower()}"], "blockers": []},
            **{
                gate: {"state": "pending", "evidence_refs": [], "blockers": []}
                for gate in ("P1", "P2", "P3", "P4", "P5", "P6", "P7")
            },
        },
        "implementation_authorization": {"state": "not-authorized"},
        "verification_reconciliation": {"state": "pending", "modules": []},
    }


def _current_backend_proposal_attestation(
    root: Path,
    supplied: dict[str, Any],
    expected_task_id: str,
    blueprint_sha256: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        contract_path, contract_relative = resolve_output_path(
            root, BACKEND_CONTRACT_PATH, allowed_roots=(BACKEND_CONTRACT_PATH,)
        )
        if contract_relative != BACKEND_CONTRACT_PATH or not contract_path.is_file():
            raise LifecycleError("P2 requires the persisted canonical frontend backend proposal")
        persisted = load_backend_object(contract_path)
        if supplied != persisted:
            raise LifecycleError("P2 backend proposal input differs from the persisted canonical contract")
        normalized = validate_backend_proposal_contract(persisted)
        if normalized != persisted:
            raise LifecycleError("P2 backend proposal is not the current normalized contract")
        if persisted.get("blueprint_sha256") != blueprint_sha256:
            raise LifecycleError("P2 backend proposal blueprint_sha256 does not match lifecycle")
        context = persisted.get("compiled_context")
        if not isinstance(context, dict):
            raise LifecycleError("P2 backend proposal is missing compiled_context")
        producer_task_id = context.get("task_id")
        review_range = context.get("review_range")
        if producer_task_id != expected_task_id:
            raise LifecycleError("P2 backend proposal producer task does not match the current Trellis task")
        if not isinstance(review_range, str) or not review_range.strip():
            raise LifecycleError("P2 backend proposal compiled_context.review_range is invalid")
        receipt_relative = f"{BACKEND_SOURCE_PATH.rsplit('/source', 1)[0]}/sync-receipts/{producer_task_id}.yaml"
        receipt_path, actual_receipt_relative = resolve_output_path(
            root,
            receipt_relative,
            allowed_roots=("outputs/handoffs/frontend-to-backend/sync-receipts",),
        )
        if actual_receipt_relative != receipt_relative or not receipt_path.is_file():
            raise LifecycleError("P2 backend proposal producer receipt is missing")
        receipt = load_backend_object(receipt_path)
        verification_errors = _verify_persisted_backend(
            root,
            receipt_path,
            receipt,
            producer_task_id,
            review_range,
            blueprint_sha256,
        )
        if verification_errors:
            raise LifecycleError([f"P2 backend proposal: {item}" for item in verification_errors])
        contract_sha256 = backend_digest_bytes(contract_path.read_bytes())
        receipt_sha256 = backend_digest_bytes(receipt_path.read_bytes())
        return persisted, {
            "schema_version": 1,
            "document_type": "frontend-backend-proposal-attestation",
            "task_id": producer_task_id,
            "review_range": review_range,
            "source_digest": persisted["source_digest"],
            "contract_sha256": contract_sha256,
            "producer_receipt_sha256": receipt_sha256,
            "proposal_binding": persisted["proposal_binding"],
            "candidate_openapi_sha256": persisted["candidate_openapi"]["sha256"],
        }
    except (ContractModelError, HandoffError, OutputPathError, OSError, UnicodeError, KeyError) as exc:
        if isinstance(exc, LifecycleError):
            raise
        raise LifecycleError(f"P2 current backend proposal verification failed: {exc}") from exc


def _gate_role(gate: dict[str, Any]) -> str:
    return str(gate.get("role") or gate.get("gate") or "")


def _require_current_p2_for_status(project_root: Path, status: dict[str, Any]) -> None:
    if status.get("schema_version") != 3:
        return
    authorization = status.get("implementation_authorization")
    if not isinstance(authorization, dict) or authorization.get("state") != "authorized":
        raise LifecycleError("v3 implementation continuation requires an authorized P2 receipt")
    task_id = authorization.get("task_id")
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        raise LifecycleError("v3 implementation authorization has no valid task_id")
    try:
        receipt = verify_current_p2_authorization(project_root.resolve(), task_id)
    except DeliveryTruthError as exc:
        raise LifecycleError(f"P2 authorization is no longer current: {exc}") from exc
    binding = authorization.get("p2_receipt")
    expected_sha = hashlib.sha256(truth_pretty_bytes(receipt)).hexdigest()
    if not isinstance(binding, dict) or binding.get("sha256") != expected_sha:
        raise LifecycleError("lifecycle P2 receipt binding differs from the current exact receipt")


# High-risk capability prefixes that require POC_REQUIRED -> POC_PASSED -> APPROVED
# before production use (mirrors component-selection-register.schema.json's planner
# gate auto-detection, doc/log-20260730-2.md Q2 section 9).
_HIGH_RISK_PREFIXES = (
    "DATA.EDITABLE_GRID",
    "CHART.",
    "CONTROL.RICH_TEXT_EDITOR",
    "CONTROL.CODE_EDITOR",
    "CONTROL.FILE_UPLOAD",
    "DATA.PDF_VIEWER",
    "CONTROL.DATE_PICKER",
    "CONTROL.DATE_RANGE_PICKER",
    "DATA.TREE",
)


def _component_approval_errors(project_root: Path) -> list[str]:
    """禁止自造组件 + high-risk POC gate for P2 implementation authorization.

    Returns blocking errors when the project's Screen Blueprints demand a
    component that is either (a) not registered at all (禁止自造组件 - AI must not
    invent one), (b) a high-risk capability not yet APPROVED in the
    component-selection-register, or (c) covered by a COMPONENT-GAP record with
    status=blocked. Returns an empty list when no Screen Blueprints exist or
    every referenced component is registered and (for high-risk) APPROVED.
    """
    errors: list[str] = []
    try:
        from compile_frontend_component_gaps import (  # noqa: E402
            collect_component_demand,
            find_unregistered_component_refs,
        )
        from compile_frontend_governance_factsources import (  # noqa: E402
            load_high_risk_capability_ids,
        )
    except ImportError as exc:
        # The governance scripts are package assets and must be importable; if
        # they are not, fail-closed rather than silently skipping the gate.
        return [f"组件治理脚本不可用，无法校验组件批准状态: {exc}"]
    root = project_root.resolve()
    errors.extend(find_unregistered_component_refs(root))
    high_risk_ids = load_high_risk_capability_ids()

    def _is_high_risk(capability_id: str) -> bool:
        return capability_id in high_risk_ids or any(
            capability_id.startswith(prefix) for prefix in _HIGH_RISK_PREFIXES
        )

    selection_path = root / "outputs" / "frontend" / "10_planned" / "component-selection-register.yaml"
    statuses: dict[str, str] = {}
    blocked_gaps: list[str] = []
    if selection_path.is_file():
        try:
            selection = json.loads(selection_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            selection = {}
        if isinstance(selection, dict):
            for entry in selection.get("component_selections", []) or []:
                if isinstance(entry, dict) and isinstance(entry.get("capability_id"), str):
                    statuses[entry["capability_id"]] = str(entry.get("status", ""))
            for gap in selection.get("component_gaps", []) or []:
                if isinstance(gap, dict) and gap.get("status") == "blocked":
                    blocked_gaps.append(str(gap.get("requested_semantic", "?")))
    for demand in collect_component_demand(root):
        capability_id = demand["component_ref"]
        if capability_id.startswith("PATTERN."):
            continue
        if _is_high_risk(capability_id) and statuses.get(capability_id) != "APPROVED":
            current = statuses.get(capability_id) or "未登记选择"
            errors.append(
                f"高风险组件 {capability_id} 未 APPROVED (当前: {current})，禁止实施 "
                f"(page {demand['page_id']} region {demand['region_id']}; 需走 POC_REQUIRED->POC_PASSED->APPROVED)"
            )
    if blocked_gaps:
        errors.append("存在 blocked 状态的 COMPONENT-GAP: " + ", ".join(sorted(set(blocked_gaps))))

    # PR5: component spec-source dual-path check (vendor_ref needs vendor_api_ref;
    # self_built_spec needs self_built_spec_url). Runs only when component-registry
    # exists; silent otherwise (same opt-in rule as the other P2 gates).
    comp_registry_path = root / "outputs" / "frontend" / "10_planned" / "component-registry.yaml"
    if comp_registry_path.is_file():
        try:
            comp_registry = json.loads(comp_registry_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            comp_registry = {}
        if isinstance(comp_registry, dict):
            for component in comp_registry.get("components", []) or []:
                if not isinstance(component, dict):
                    continue
                cap = component.get("capability_id", "?")
                spec_source = component.get("spec_source")
                if spec_source == "vendor_ref":
                    refs = component.get("vendor_api_ref")
                    if not isinstance(refs, list) or not refs:
                        errors.append(
                            f"component-registry: {cap} spec_source=vendor_ref 但缺少 vendor_api_ref"
                        )
                elif spec_source == "self_built_spec":
                    url = component.get("self_built_spec_url")
                    if not isinstance(url, str) or not url.strip():
                        errors.append(
                            f"component-registry: {cap} spec_source=self_built_spec 但缺少 self_built_spec_url"
                        )
    return errors


def _style_governance_errors(project_root: Path) -> list[str]:
    """前端基础层治理 gate for P2 implementation authorization (Phase 2).

    Fail-closed on missing global style entry, wrong @import order, missing token
    source-of-truth, or CSS violations (!important / hardcoded px/hex / page-local
    global class). Only runs when the project's style-ownership-registry exists;
    otherwise it is silent so projects without a blueprint baseline are not
    blocked here.
    """
    root = project_root.resolve()
    registry_path = root / "outputs" / "frontend" / "10_planned" / "style-ownership-registry.yaml"
    if not registry_path.is_file():
        return []

    errors: list[str] = []
    try:
        import compile_frontend_style_entry as style_entry_module  # noqa: E402
        import compile_frontend_tokens as tokens_module  # noqa: E402
        import scan_css_violations as css_scanner  # noqa: E402
    except ImportError as exc:
        return [f"样式治理脚本不可用，无法校验样式治理: {exc}"]

    try:
        entry_report = style_entry_module.compile_style_entry(root)
        errors.extend(entry_report.get("errors", []))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"全局样式入口校验失败: {exc}")

    try:
        token_report = tokens_module.check_token_derivation(root)
        errors.extend(token_report.get("errors", []))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"Token 事实源校验失败: {exc}")

    try:
        violations = css_scanner.scan_css_violations(root)
        for violation in violations:
            errors.append(
                f"{violation['file']}:{violation['line']} {violation['rule']} - {violation['reason']}"
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"CSS 违规扫描失败: {exc}")

    return errors


def _design_baseline_errors(project_root: Path) -> list[str]:
    """设计基线确认 gate for P2 implementation authorization.

    Fail-closed when the style-ownership-registry exists but its design_baseline
    is not confirmed. The project must explicitly confirm the design/style
    baseline (token values + visual source) before implementation is authorized;
    the source is the project's choice, the gate only checks confirmation
    happened. Silent when the registry itself is absent (other gates own that).
    """
    root = project_root.resolve()
    registry_path = root / "outputs" / "frontend" / "10_planned" / "style-ownership-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        import yaml  # type: ignore
        registry = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [f"style-ownership-registry 不可解析，无法校验设计基线: {exc}"]
    if not isinstance(registry, dict):
        return ["style-ownership-registry 根节点非对象，无法校验设计基线"]
    db = registry.get("design_baseline")
    if not isinstance(db, dict):
        return [
            "设计基线未确认：style-ownership-registry.yaml 缺 design_baseline 段。"
            "运行 manage_frontend_lifecycle.py confirm-design --source <enum> [--source-ref <ref>] 完成确认。"
        ]
    status = str(db.get("status", "")).lower()
    if status != "confirmed":
        return [
            f"设计基线未确认：design_baseline.status='{status or '未设置'}'，需为 'confirmed'。"
            "样式/设计基线未走确认流程就授权实现是禁止的。"
        ]
    source = db.get("baseline_source", "")
    if not (isinstance(source, str) and source.strip() and not source.startswith("TODO:")):
        return [
            f"设计基线 baseline_source 未设或为 TODO：{source}。"
            "确认时必须声明样式来源（skill-derived/framework-default/prototype-derived/"
            "copied-css/design-system/manual 之一）。"
        ]
    return _design_decision_conflict_errors(root)


def _design_decision_conflict_errors(root: Path) -> list[str]:
    """design-decisions.yaml 存在时，同一 topic 不得有多个 ACTIVE 决策。

    台账是唯一事实源裁定记录（doc/pomaster-retrospective.md §二.8）；
    同 topic 双 ACTIVE = 基线多头未解决，P2 授权前必须收敛。
    """
    decisions_path = root / "outputs" / "frontend" / "10_planned" / "design-decisions.yaml"
    if not decisions_path.is_file():
        return []
    try:
        import yaml  # type: ignore
        document = yaml.safe_load(decisions_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [f"design-decisions.yaml 不可解析: {exc}"]
    if not isinstance(document, dict):
        return ["design-decisions.yaml 根节点非对象"]
    active_by_topic: dict[str, list[str]] = {}
    for decision in document.get("decisions", []) or []:
        if not isinstance(decision, dict):
            continue
        topic = decision.get("topic")
        decision_id = decision.get("id", "?")
        if not isinstance(topic, str) or not topic.strip():
            continue
        if str(decision.get("status", "ACTIVE")).upper() == "ACTIVE":
            active_by_topic.setdefault(topic, []).append(str(decision_id))
    errors: list[str] = []
    for topic, ids in active_by_topic.items():
        if len(ids) > 1:
            errors.append(
                f"design-decisions: topic {topic!r} 存在 {len(ids)} 个 ACTIVE 决策 "
                f"({', '.join(ids)})——同一基线只能有一个唯一事实源，先收敛再授权实现"
            )
    return errors


DESIGN_BASELINE_SOURCES = (
    "skill-derived",
    "framework-default",
    "prototype-derived",
    "copied-css",
    "design-system",
    "manual",
)


def confirm_design_baseline(
    project_root: Path,
    source: str,
    actor: str,
    source_ref: str = "",
    confirmed_at: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Mark design_baseline confirmed in the project's style-ownership-registry.

    The source is the project's choice (any of DESIGN_BASELINE_SOURCES); this only
    records the confirmation act. Returns the new payload bytes + design_baseline.
    """
    root = project_root.resolve()
    registry_path = root / "outputs" / "frontend" / "10_planned" / "style-ownership-registry.yaml"
    if not registry_path.is_file():
        raise LifecycleError(
            "outputs/frontend/10_planned/style-ownership-registry.yaml 不存在；"
            "先运行 compile_frontend_governance_factsources 生成样式所有权矩阵。"
        )
    import yaml  # type: ignore
    registry = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    if not isinstance(registry, dict):
        raise LifecycleError("style-ownership-registry 根节点非对象")
    if source not in DESIGN_BASELINE_SOURCES:
        raise LifecycleError(
            f"baseline_source 非法: {source}; 可选: {', '.join(DESIGN_BASELINE_SOURCES)}"
        )
    if not actor.strip():
        raise LifecycleError("actor 必须非空")
    if not confirmed_at:
        from datetime import timezone
        confirmed_at = datetime.now(timezone.utc).isoformat()
    registry["design_baseline"] = {
        "status": "confirmed",
        "baseline_source": source,
        "source_ref": source_ref or "",
        "confirmed_by": actor,
        "confirmed_at": confirmed_at,
        "notes": notes or "",
    }
    payload = (
        json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    return {
        "registry_path": str(registry_path),
        "payload": payload,
        "design_baseline": registry["design_baseline"],
    }


def confirm_design_decision(
    project_root: Path,
    topic: str,
    value: str,
    source: str,
    actor: str,
    source_ref: str = "",
    decided_at: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Append one baseline ruling to the project's design-decisions.yaml.

    Append-only 台账（复盘 §二.8）：同 topic 的既有 ACTIVE 决策置为 SUPERSEDED
    （记录 superseded_by），新决策以 ACTIVE 追加——历史不被覆盖，唯一事实源
    始终可追溯。文件不存在时创建最小 scaffold。
    """
    root = project_root.resolve()
    if not topic.strip() or topic.strip().upper().startswith("TODO"):
        raise LifecycleError(f"topic 非法: {topic!r}；必须是明确的裁定主题（如 typography / sidebar_color）")
    if not value.strip() or value.strip().upper().startswith("TODO"):
        raise LifecycleError(f"value 非法: {value!r}；必须写明裁定的唯一事实源内容")
    if source not in DESIGN_BASELINE_SOURCES:
        raise LifecycleError(
            f"source 非法: {source}; 可选: {', '.join(DESIGN_BASELINE_SOURCES)}"
        )
    if not actor.strip():
        raise LifecycleError("actor 必须非空")
    if not decided_at:
        from datetime import timezone
        decided_at = datetime.now(timezone.utc).isoformat()
    import yaml  # type: ignore
    decisions_path = root / "outputs" / "frontend" / "10_planned" / "design-decisions.yaml"
    document: dict[str, Any] = {"schema_version": 1, "document_type": "design-decisions", "decisions": []}
    if decisions_path.is_file():
        existing = yaml.safe_load(decisions_path.read_text(encoding="utf-8"))
        if isinstance(existing, dict):
            document = existing
            if not isinstance(document.get("decisions"), list):
                document["decisions"] = []
    decisions: list[dict[str, Any]] = document["decisions"]
    serial = len([d for d in decisions if isinstance(d, dict)]) + 1
    topic_slug = re.sub(r"[^A-Za-z0-9]+", "_", topic.strip()).strip("_").upper() or "TOPIC"
    decision_id = f"DECISION.{topic_slug}.{serial}"
    superseded: list[str] = []
    for decision in decisions:
        if (
            isinstance(decision, dict)
            and isinstance(decision.get("topic"), str)
            and decision["topic"].strip() == topic.strip()
            and str(decision.get("status", "ACTIVE")).upper() == "ACTIVE"
        ):
            decision["status"] = "SUPERSEDED"
            decision["superseded_by"] = decision_id
            superseded.append(str(decision.get("id", "?")))
    entry: dict[str, Any] = {
        "id": decision_id,
        "topic": topic.strip(),
        "value": value.strip(),
        "source": source,
        "decided_by": actor,
        "decided_at": decided_at,
        "status": "ACTIVE",
    }
    if source_ref:
        entry["source_ref"] = source_ref
    if notes:
        entry["notes"] = notes
    decisions.append(entry)
    document["updated_at"] = decided_at
    payload = (
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")
    return {
        "decisions_path": str(decisions_path),
        "payload": payload,
        "decision": entry,
        "superseded": superseded,
    }


def _page_composition_governance_errors(project_root: Path) -> list[str]:
    """六层页面组合治理 gate for P2 implementation authorization (Phase 3).

    Fail-closed on inconsistent references between Screen Blueprints and the page
    composition registries (template, anatomy, action placement, navigation). Only
    runs when at least one screen-blueprint exists and the page-template-registry
    is present; otherwise it is silent.
    """
    root = project_root.resolve()
    template_path = root / "outputs" / "frontend" / "10_planned" / "page-template-registry.yaml"
    screen_dir = root / "outputs" / "frontend" / "10_planned" / "screen-blueprints"
    if not template_path.is_file() or not screen_dir.is_dir():
        return []

    try:
        import yaml
        import validate_frontend_delivery as validator
    except ImportError as exc:
        return [f"页面组合治理脚本不可用，无法校验页面组合治理: {exc}"]

    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(template_path.parent.glob("*.yaml")):
        if not path.is_file():
            continue
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError, UnicodeDecodeError):
            continue
        if not isinstance(document, dict):
            continue
        documents[path.relative_to(root).as_posix()] = document
    if screen_dir.is_dir():
        for path in sorted(screen_dir.rglob("*.yaml")):
            if not path.is_file():
                continue
            try:
                document = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError, UnicodeDecodeError):
                continue
            if not isinstance(document, dict):
                continue
            documents[path.relative_to(root).as_posix()] = document

    return validator._cross_check_page_composition(root, documents)


def _state_data_model_governance_errors(project_root: Path) -> list[str]:
    """状态分类与数据模型治理 gate for P2 implementation authorization (Phase 4).

    Fail-closed on missing state owner, duplicated owner, complex pages without a
    state machine, or form models sourced directly from api_dto. Only runs when
    the project's state-ownership-matrix is present; otherwise it is silent.
    """
    root = project_root.resolve()
    state_path = root / "outputs" / "frontend" / "10_planned" / "state-ownership-matrix.yaml"
    if not state_path.is_file():
        return []

    try:
        import yaml
        import validate_frontend_delivery as validator
    except ImportError as exc:
        return [f"状态/数据模型治理脚本不可用，无法校验状态/数据模型治理: {exc}"]

    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(state_path.parent.glob("*.yaml")):
        if not path.is_file():
            continue
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError, UnicodeDecodeError):
            continue
        if not isinstance(document, dict):
            continue
        documents[path.relative_to(root).as_posix()] = document

    return validator._cross_check_state_data_model_governance(root, documents)


def _api_http_client_governance_errors(project_root: Path) -> list[str]:
    """API 契约、HTTP Client 与错误映射治理 gate for P2 implementation authorization (Phase 5).

    Fail-closed on missing request classification, missing HTTP client policy,
    auth/app client separation violations, 401/403 not split, missing single-flight
    refresh, or expected backend error codes lacking an error-to-ui-state mapping.
    Only runs when the project's api-requirement-registry is present; otherwise it
    is silent.
    """
    root = project_root.resolve()
    api_req_path = root / "outputs" / "frontend" / "10_planned" / "api-requirement-registry.yaml"
    if not api_req_path.is_file():
        return []

    try:
        import yaml
        import validate_frontend_delivery as validator
    except ImportError as exc:
        return [f"API/HTTP 治理脚本不可用，无法校验 API/HTTP 治理: {exc}"]

    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(api_req_path.parent.glob("*.yaml")):
        if not path.is_file():
            continue
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError, UnicodeDecodeError):
            continue
        if not isinstance(document, dict):
            continue
        documents[path.relative_to(root).as_posix()] = document

    errors = validator._cross_check_api_http_client_governance(root, documents)
    errors.extend(validator._cross_check_api_migration_path(documents))
    return errors


def _readiness_governance_errors(project_root: Path) -> list[str]:
    """10 维准备度治理 gate for P2 implementation authorization (Phase 6).

    Fail-closed when a ``predevelopment-consistency-report.yaml`` exists and any
    dimension is not ``APPROVED``. Silent when the report is absent, so the gate
    does not block early-phase fixtures that have not yet generated it.
    """
    root = project_root.resolve()
    report_path = root / "outputs" / "frontend" / "10_planned" / "predevelopment-consistency-report.yaml"
    if not report_path.is_file():
        return []

    try:
        import yaml
        import validate_frontend_delivery as validator  # noqa: E402
    except ImportError as exc:
        return [f"准备度治理脚本不可用，无法校验 10 维准备度: {exc}"]

    documents: dict[str, dict[str, Any]] = {}
    if report_path.parent.is_dir():
        for path in sorted(report_path.parent.glob("*.yaml")):
            if not path.is_file():
                continue
            try:
                document = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError, UnicodeDecodeError):
                continue
            if not isinstance(document, dict):
                continue
            documents[path.relative_to(root).as_posix()] = document

    return validator._cross_check_readiness_dimensions(documents)


def _ai_coding_governance_errors(project_root: Path) -> list[str]:
    """AI 禁止行为治理 gate for P2 implementation authorization (Phase 6).

    Runs the static AI-coding violation scanner against the source tree and
    blocks on any discovered violation.
    """
    try:
        import validate_frontend_delivery as validator  # noqa: E402
    except ImportError as exc:
        return [f"AI 禁止行为治理脚本不可用，无法校验 AI 禁止行为: {exc}"]
    return validator._cross_check_ai_coding_violations(project_root)


def _migration_completion_governance_errors(project_root: Path) -> list[str]:
    """迁移闭环零引用治理 gate for P2 implementation authorization (Phase 6).

    Fail-closed when ``migration-ledger.yaml`` exists and any migration item is not
    closed or still reports legacy references. Silent when the ledger is absent.
    """
    try:
        import validate_frontend_delivery as validator  # noqa: E402
    except ImportError as exc:
        return [f"迁移闭环治理脚本不可用，无法校验迁移闭环: {exc}"]
    return validator._cross_check_migration_completion(project_root)


def _prototype_extraction_governance_errors(project_root: Path) -> list[str]:
    """原型双层提取治理 gate for P2 implementation authorization（UX 五层模型）.

    Conditional on the confirmed design baseline: fail-closed only when
    ``design_baseline.baseline_source == "prototype-derived"``. When a prototype is
    the design source, both extraction outputs must be complete before
    implementation is authorized - the scope+structure+skeleton record
    (``prototype-ux-content-spec.yaml``) with every prototype-omitted aspect
    explicitly closed, and the surface record (``prototype-visual-spec.yaml``) with
    an explicit ``style_adoption`` decision. Silent for every other baseline
    source, which has no prototype to extract from.
    """
    try:
        import validate_frontend_delivery as validator  # noqa: E402
    except ImportError as exc:
        return [f"原型提取治理脚本不可用，无法校验原型双层提取: {exc}"]
    return validator._cross_check_prototype_extraction(project_root)


def _interaction_contract_governance_errors(project_root: Path) -> list[str]:
    """交互契约治理 gate for P2 implementation authorization（UX 五层 gap B）.

    Opt-in via file presence: silent when interaction-contract-registry.yaml is
    absent, fail-closed when present. When adopted, every Screen Blueprint
    action must have a declared interaction trigger, and every interaction must
    be APPROVED with a real trigger type and resolvable action/API references.
    """
    registry_path = project_root / "outputs" / "frontend" / "10_planned" / "interaction-contract-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        import validate_frontend_delivery as validator  # noqa: E402
    except ImportError as exc:
        return [f"交互契约治理脚本不可用，无法校验交互治理: {exc}"]
    return validator._cross_check_interaction_contracts(project_root)


def _page_spec_governance_errors(project_root: Path) -> list[str]:
    """页面级 tech spec 覆盖 gate for P2 implementation authorization.

    Opt-in via file presence: silent when page-readiness-registry.yaml is
    absent, fail-closed when present. A COVERAGE gate (every Screen Blueprint
    page has a READY/CONDITIONAL entry) - does NOT re-implement the 11
    per-concern collectors; the readiness booleans are derived by
    compile_frontend_page_spec.py.
    """
    registry_path = project_root / "outputs" / "frontend" / "10_planned" / "page-readiness-registry.yaml"
    if not registry_path.is_file():
        return []
    try:
        import validate_frontend_delivery as validator  # noqa: E402
    except ImportError as exc:
        return [f"页面 spec 治理脚本不可用，无法校验页面级就绪: {exc}"]
    return validator._cross_check_page_spec(project_root)


def _authorize_v3(
    status: dict[str, Any],
    readiness: dict[str, Any],
    uiux: dict[str, Any],
    actor: str,
    authorized_at: str,
    module_ids: list[str],
    exclusions: list[str],
    expires_at: str,
    invalidation_conditions: list[str],
    implementation_mode: str,
    backend_contract: dict[str, Any] | None,
    project_root: Path | None,
    trellis_task_dir: Path | None,
    hard_spec_ids: list[str],
    task_id: str | None,
) -> dict[str, Any]:
    errors: list[str] = []
    backend_attestation: dict[str, Any] | None = None
    tracks = _tracks(status)
    now = _parse_time(authorized_at, "authorized_at")
    expiry = _parse_time(expires_at, "expires_at")
    if expiry <= now:
        errors.append("expires_at 必须晚于 authorized_at")
    if implementation_mode not in IMPLEMENTATION_MODES:
        errors.append("implementation_mode 必须是 integrated/contract-first-parallel")
    if not actor.strip():
        errors.append("actor 必须非空")
    if not module_ids or len(module_ids) != len(set(module_ids)):
        errors.append("module_ids 必须是非空无重复列表")
    if not invalidation_conditions or any(not value.strip() for value in invalidation_conditions):
        errors.append("invalidation_conditions 必须非空")
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        errors.append("v3 implementation authorization 必须绑定格式有效的 task_id")
    if backend_contract is not None and project_root is not None and isinstance(task_id, str):
        try:
            backend_contract, backend_attestation = _current_backend_proposal_attestation(
                project_root.resolve(), backend_contract, task_id, str(status.get("blueprint_sha256", ""))
            )
        except LifecycleError as exc:
            if exc.args and isinstance(exc.args[0], list):
                errors.extend(str(item) for item in exc.args[0])
            else:
                errors.append(str(exc))
    if readiness.get("schema_version") not in {2, 3} or readiness.get("document_type") not in {
        "frontend-readiness-audit",
        "frontend-readiness",
    }:
        errors.append("readiness 文档无效")
    if status.get("blueprint_sha256") != readiness.get("blueprint_sha256"):
        errors.append("status/readiness blueprint_sha256 不一致")
    if uiux.get("blueprint_sha256") != readiness.get("blueprint_sha256"):
        errors.append("uiux/readiness blueprint_sha256 不一致")
    errors.extend(validate_ready_page_contracts(uiux, module_ids))
    readiness_for_exception_validation = deepcopy(readiness)
    if readiness_for_exception_validation.get("schema_version") == 3:
        readiness_for_exception_validation["schema_version"] = 2
        readiness_for_exception_validation["document_type"] = "frontend-readiness-audit"
    errors.extend(validate_readiness_exceptions(readiness_for_exception_validation, now))
    modules = {item.get("id"): item for item in readiness.get("modules", []) if isinstance(item, dict)}
    unknown = sorted(set(module_ids) - set(modules))
    if unknown:
        errors.append("授权引用未知 module: " + ", ".join(unknown))
    exception_map = {item.get("id"): item for item in readiness.get("exceptions", []) if isinstance(item, dict)}
    authorized_modules: list[dict[str, Any]] = []
    for module_id in module_ids:
        gates = modules.get(module_id, {}).get("gates")
        if not isinstance(gates, list) or not gates:
            errors.append(f"{module_id} 缺少 readiness gates")
            continue
        exception_ids: list[str] = []
        for gate in gates:
            if not isinstance(gate, dict):
                errors.append(f"{module_id} readiness gate 无效")
                continue
            role = _gate_role(gate)
            state = gate.get("state")
            if state == "ready":
                continue
            if state == "conditional-ready":
                ref = gate.get("exception_id")
                exception = exception_map.get(ref)
                if not exception or exception.get("status") != "approved":
                    errors.append(f"{module_id} conditional gate 缺少有效 exception")
                else:
                    exception_ids.append(ref)
                continue
            if role == "backend-dependency" and implementation_mode == "contract-first-parallel":
                backend_state = tracks["backend_contract"]["state"]
                if backend_state != "not-applicable" and backend_attestation is None:
                    errors.append(f"{module_id} contract-first-parallel 缺少 producer-verified current backend proposal")
                continue
            errors.append(f"{module_id} 包含未就绪 gate，禁止实施")
        authorized_modules.append({"id": module_id, "exception_ids": sorted(set(exception_ids))})
    # 禁止自造组件 gate (Phase 1): Screen Blueprints must not reference unregistered
    # components, high-risk referenced components must be APPROVED, and no gap may be
    # blocked. Fail-closed before the hard-spec context receipt is built.
    if project_root is not None:
        errors.extend(_component_approval_errors(project_root))
    # 前端基础层治理 gate (Phase 2): global style entry, token source-of-truth, CSS
    # violations. Fail-closed before implementation authorization.
    if project_root is not None:
        errors.extend(_style_governance_errors(project_root))
    # 设计基线确认 gate: style-ownership-registry 的 design_baseline 必须已显式确认。
    # Fail-closed before implementation authorization (样式未确认就开工是禁止的)。
    if project_root is not None:
        errors.extend(_design_baseline_errors(project_root))
    # 原型双层提取治理 gate（UX 五层模型）: when the design baseline is prototype-derived,
    # both the scope+structure+skeleton extraction and the surface extraction must be
    # complete, with every prototype-omitted aspect explicitly closed and
    # style_adoption explicitly decided. Silent for non-prototype baselines.
    if project_root is not None:
        errors.extend(_prototype_extraction_governance_errors(project_root))
    # 交互契约治理 gate（UX 五层 gap B）: opt-in via file presence. When the
    # project has adopted interaction-contract-registry, every Screen Blueprint
    # action must declare its interaction trigger, and each interaction must be
    # APPROVED with resolvable action/API refs. Silent when not adopted.
    if project_root is not None:
        errors.extend(_interaction_contract_governance_errors(project_root))
    # 页面级 tech spec 覆盖 gate（PAGE_SPEC_READY）: opt-in via 文件存在。当项目
    # 启用 page-readiness-registry 时，每个 Screen Blueprint 页面必须有 READY/
    # CONDITIONAL 条目。这是覆盖 gate（不重实现 11 个 per-concern collector）。
    if project_root is not None:
        errors.extend(_page_spec_governance_errors(project_root))
    # 六层页面组合治理 gate (Phase 3): template/anatomy/action/navigation registry
    # consistency. Fail-closed before implementation authorization.
    if project_root is not None:
        errors.extend(_page_composition_governance_errors(project_root))
    # 状态分类与数据模型治理 gate (Phase 4): state ownership, state machines for
    # complex flows, data model layering. Fail-closed before implementation authorization.
    if project_root is not None:
        errors.extend(_state_data_model_governance_errors(project_root))
    # API 契约、HTTP Client 与错误映射治理 gate (Phase 5): request classification,
    # auth/app client separation, 401/403 split, single-flight refresh, error mapping.
    # Fail-closed before implementation authorization.
    if project_root is not None:
        errors.extend(_api_http_client_governance_errors(project_root))
    # 10 维准备度治理 gate (Phase 6): every readiness dimension must be APPROVED when
    # an authoritative predevelopment-consistency-report exists. Silent otherwise.
    if project_root is not None:
        errors.extend(_readiness_governance_errors(project_root))
    # AI 禁止行为治理 gate (Phase 6): block on any discovered AI forbidden coding violation.
    if project_root is not None:
        errors.extend(_ai_coding_governance_errors(project_root))
    # 迁移闭环零引用治理 gate (Phase 6): block when migration-ledger items are not closed.
    if project_root is not None:
        errors.extend(_migration_completion_governance_errors(project_root))
    context_receipt: dict[str, Any] | None = None
    if not errors:
        if project_root is None:
            errors.append("v3 implementation authorization 必须提供 project_root")
        elif hard_spec_ids:
            try:
                context_receipt = verify_trellis_hard_spec_context(
                    project_root, trellis_task_dir, hard_spec_ids, expected_task_id=task_id
                )
            except PreparationError as exc:
                errors.append(f"frontend-hard-spec Trellis context 校验失败: {exc}")
    if errors:
        raise LifecycleError(errors)
    if context_receipt is not None:
        normalized_hard_spec_ids = list(context_receipt["semantic_ids"])
        context_evidence_sha256 = str(context_receipt["digest"])
        context_attestation = _planned_hard_spec_attestation(context_receipt)
    else:
        # hard-spec 注入是初始化职责（install_spec_enforcement），授权时无 hard-spec-id 则跳过校验。
        normalized_hard_spec_ids: list[str] = []
        context_evidence_sha256 = ""
        context_attestation = {
            "schema_version": 1,
            "document_type": "trellis-hard-spec-context-attestation",
            "task_id": task_id,
            "semantic_ids": [],
            "mode_semantic_ids": {"implement": [], "check": []},
            "digest": "",
        }
    assert project_root is not None and task_id is not None
    assert project_root is not None and task_id is not None
    try:
        p2_receipt = build_p2_authorization_receipt(
            project_root,
            task_id=task_id,
            actor=actor,
            authorized_at=authorized_at,
            expires_at=expires_at,
            hard_spec_context=context_attestation,
            backend_attestation=backend_attestation,
        )
    except DeliveryTruthError as exc:
        raise LifecycleError(f"P2 fine-grained authorization migration/currentness failed: {exc}") from exc
    p2_receipt_path = f"{AUTHORIZATION_ROOT}/{task_id}.p2.yaml"
    p2_receipt_sha256 = hashlib.sha256(truth_pretty_bytes(p2_receipt)).hexdigest()
    updated = deepcopy(status)
    updated_tracks = updated["tracks"]
    if "backend_contract" not in updated_tracks and "backend-contract" in updated_tracks:
        updated_tracks["backend_contract"] = updated_tracks.pop("backend-contract")
    updated["implementation_mode"] = implementation_mode
    updated_tracks["planning"] = {"state": "implementation-authorized"}
    updated_tracks["implementation"] = {"state": "in-progress"}
    if backend_attestation is not None:
        updated_tracks["backend_contract"] = {
            "state": "proposal-synced",
            "source_digest": backend_attestation["source_digest"],
            "contract_sha256": backend_attestation["contract_sha256"],
            "producer_receipt_sha256": backend_attestation["producer_receipt_sha256"],
        }
    if updated_tracks["anatomy"].get("state") == "current":
        updated_tracks["anatomy"]["planned_change_pending"] = True
    updated["implementation_authorization"] = {
        "state": "authorized",
        "task_id": task_id,
        "mode": implementation_mode,
        "actor": actor,
        "authorized_at": authorized_at,
        "scope_module_ids": sorted(module_ids),
        "exclusions": sorted(set(exclusions)),
        "expires_at": expires_at,
        "invalidation_conditions": sorted(set(invalidation_conditions)),
        "readiness_sha256": _digest(readiness),
        "uiux_sha256": _digest(uiux),
        "backend_contract_sha256": (
            backend_attestation["contract_sha256"] if backend_attestation is not None else None
        ),
        "backend_proposal_attestation": backend_attestation,
        "hard_spec_context": context_attestation,
        "p2_receipt": {
            "receipt_ref": p2_receipt_path,
            "sha256": p2_receipt_sha256,
        },
        "modules": sorted(authorized_modules, key=lambda value: value["id"]),
    }
    updated["verification_reconciliation"] = {"state": "pending", "modules": []}
    updated.setdefault("gates", {})["P1"] = {
        "state": "passed", "evidence_refs": [_digest(readiness), _digest(uiux)], "blockers": []
    }
    evidence_refs = [
        f"authorization-sha256:{_digest(updated['implementation_authorization'])}",
        f"p2-authorization-receipt:sha256={p2_receipt_sha256}",
        *(
            [
                f"backend-proposal-contract-sha256:{backend_attestation['contract_sha256']}",
                f"backend-proposal-receipt-sha256:{backend_attestation['producer_receipt_sha256']}",
            ]
            if backend_attestation is not None else []
        ),
    ]
    if normalized_hard_spec_ids:
        evidence_refs.append(f"trellis-context-receipt:sha256={context_evidence_sha256}")
        evidence_refs.extend(f"hard-spec-id:{value}" for value in normalized_hard_spec_ids)
    updated["gates"]["P2"] = {
        "state": "passed",
        "evidence_refs": evidence_refs,
        "blockers": [],
    }
    return updated


def _authorize_v2(
    status: dict[str, Any], readiness: dict[str, Any], uiux: dict[str, Any], actor: str, authorized_at: str,
    module_ids: list[str], exclusions: list[str], expires_at: str, invalidation_conditions: list[str],
) -> dict[str, Any]:
    errors: list[str] = []
    now = _parse_time(authorized_at, "authorized_at")
    expiry = _parse_time(expires_at, "expires_at")
    if expiry <= now:
        errors.append("expires_at 必须晚于 authorized_at")
    if not actor.strip():
        errors.append("actor 必须非空")
    if not module_ids or len(module_ids) != len(set(module_ids)):
        errors.append("module_ids 必须是非空无重复列表")
    if not invalidation_conditions or any(not value.strip() for value in invalidation_conditions):
        errors.append("invalidation_conditions 必须非空")
    if status.get("document_type") != "working-status" or status.get("schema_version") != 2:
        errors.append("status 必须是 schema_version=2 的 working-status")
    if readiness.get("document_type") != "frontend-readiness-audit" or readiness.get("schema_version") != 2:
        errors.append("readiness 文档无效")
    if status.get("blueprint_sha256") != readiness.get("blueprint_sha256"):
        errors.append("status/readiness blueprint_sha256 不一致")
    if uiux.get("blueprint_sha256") != readiness.get("blueprint_sha256"):
        errors.append("uiux/readiness blueprint_sha256 不一致")
    errors.extend(validate_ready_page_contracts(uiux, module_ids))
    errors.extend(validate_readiness_exceptions(readiness, now))
    modules = {item.get("id"): item for item in readiness.get("modules", []) if isinstance(item, dict)}
    unknown = sorted(set(module_ids) - set(modules))
    if unknown:
        errors.append("授权引用未知 module: " + ", ".join(unknown))
    exception_map = {item.get("id"): item for item in readiness.get("exceptions", []) if isinstance(item, dict)}
    authorized_modules: list[dict[str, Any]] = []
    for module_id in module_ids:
        gates = modules.get(module_id, {}).get("gates")
        if not isinstance(gates, list) or not gates:
            errors.append(f"{module_id} 缺少 readiness gates")
            continue
        exception_ids: list[str] = []
        for gate in gates:
            state = gate.get("state") if isinstance(gate, dict) else None
            if state == "ready":
                continue
            if state == "conditional-ready":
                ref = gate.get("exception_id")
                exception = exception_map.get(ref)
                if not exception or exception.get("status") != "approved":
                    errors.append(f"{module_id} conditional gate 缺少有效 exception")
                else:
                    exception_ids.append(ref)
                continue
            errors.append(f"{module_id} 包含未就绪 gate，禁止实施")
        authorized_modules.append({"id": module_id, "exception_ids": sorted(exception_ids)})
    if errors:
        raise LifecycleError(errors)
    updated = deepcopy(status)
    updated["phase"] = "trellis-implementation"
    updated["implementation_authorization"] = {
        "state": "authorized",
        "actor": actor,
        "authorized_at": authorized_at,
        "scope_module_ids": sorted(module_ids),
        "exclusions": sorted(set(exclusions)),
        "expires_at": expires_at,
        "invalidation_conditions": sorted(set(invalidation_conditions)),
        "readiness_sha256": _digest(readiness),
        "uiux_sha256": _digest(uiux),
        "modules": sorted(authorized_modules, key=lambda value: value["id"]),
    }
    updated["verification_reconciliation"] = {
        "state": "pending", "reconciled_at": None, "evidence_sha256": None, "modules": []
    }
    return updated


def authorize(
    status: dict[str, Any], readiness: dict[str, Any], uiux: dict[str, Any], actor: str, authorized_at: str,
    module_ids: list[str], exclusions: list[str], expires_at: str, invalidation_conditions: list[str],
    implementation_mode: str = "integrated", backend_contract: dict[str, Any] | None = None,
    project_root: Path | None = None, trellis_task_dir: Path | None = None,
    hard_spec_ids: list[str] | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    if _is_v3(status):
        return _authorize_v3(
            status, readiness, uiux, actor, authorized_at, module_ids, exclusions, expires_at,
            invalidation_conditions, implementation_mode, backend_contract,
            project_root, trellis_task_dir, hard_spec_ids or [], task_id,
        )
    return _authorize_v2(
        status, readiness, uiux, actor, authorized_at, module_ids, exclusions, expires_at,
        invalidation_conditions,
    )


def _normalize_test_evidence(test_evidence: list[str]) -> list[str]:
    if not test_evidence:
        raise LifecycleError("test_evidence 必须至少提供一项")
    normalized: list[str] = []
    for index, raw in enumerate(test_evidence):
        value = str(raw).strip()
        if not value:
            raise LifecycleError(f"test_evidence[{index}] 必须非空")
        if value.startswith("not-applicable:") and not value.removeprefix("not-applicable:").strip():
            raise LifecycleError(f"test_evidence[{index}] 的 not-applicable 必须说明原因")
        normalized.append(value)
    return sorted(set(normalized))


def mark_code_complete(
    status: dict[str, Any], actor: str, completed_at: str, module_ids: list[str], review_range: str,
    test_evidence: list[str],
) -> dict[str, Any]:
    if not _is_v3(status):
        raise LifecycleError("mark-code-complete 只接受 frontend-lifecycle v3")
    tracks = _tracks(status)
    _parse_time(completed_at, "completed_at")
    auth = status.get("implementation_authorization", {})
    authorized = set(auth.get("scope_module_ids", [])) if auth.get("state") == "authorized" else set()
    if not actor.strip() or not review_range.strip():
        raise LifecycleError("actor/review_range 必须非空")
    if not module_ids or not set(module_ids).issubset(authorized):
        raise LifecycleError("module_ids 必须是已授权范围的非空子集")
    if tracks["implementation"]["state"] != "in-progress":
        raise LifecycleError("implementation track 必须处于 in-progress")
    normalized_test_evidence = _normalize_test_evidence(test_evidence)
    updated = deepcopy(status)
    updated["tracks"]["implementation"] = {
        "state": "frontend-code-complete",
        "actor": actor,
        "completed_at": completed_at,
        "module_ids": sorted(module_ids),
        "review_range": review_range,
        "test_evidence": normalized_test_evidence,
    }
    updated["tracks"]["anatomy"] = {
        **updated["tracks"]["anatomy"],
        "state": "stale" if updated["tracks"]["anatomy"].get("state") == "current" else "absent",
        "pending_review_range": review_range,
    }
    updated.setdefault("gates", {})["P3"] = {
        "state": "passed",
        "evidence_refs": [review_range, *normalized_test_evidence],
        "blockers": [],
    }
    return updated


def _normalize_evidence_results(
    evidence: dict[str, Any], allowed: set[str], require_all: bool
) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    results = evidence.get("module_results")
    if not isinstance(results, list):
        return [], ["evidence.module_results 必须是列表"]
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for index, result in enumerate(results):
        if not isinstance(result, dict):
            errors.append(f"module_results[{index}] 必须是对象")
            continue
        module_id = result.get("id")
        if not isinstance(module_id, str) or not module_id or module_id in seen:
            errors.append(f"module_results[{index}].id 无效或重复")
            continue
        if allowed and module_id not in allowed:
            errors.append(f"module_results[{index}].id 未授权")
            continue
        seen.add(module_id)
        evidence_map = result.get("evidence") if isinstance(result.get("evidence"), dict) else {}
        categories: dict[str, list[str]] = {}
        for category in ("code", "test", "runtime"):
            values = evidence_map.get(category)
            if not isinstance(values, list) or not values or any(not str(value).strip() for value in values):
                errors.append(f"{module_id} 缺少实际 {category} evidence")
            else:
                categories[category] = [str(value) for value in values]
        contract_values = evidence_map.get("frontend-contract", evidence_map.get("api"))
        if not isinstance(contract_values, list) or not contract_values:
            errors.append(f"{module_id} 缺少 frontend-contract/api evidence")
        else:
            categories["frontend-contract"] = [str(value) for value in contract_values]
        backend_values = evidence_map.get("backend-integration")
        if isinstance(backend_values, list) and backend_values:
            categories["backend-integration"] = [str(value) for value in backend_values]
        outcome = result.get("outcome")
        if outcome not in {"verified", "failed"}:
            errors.append(f"{module_id}.outcome 必须是 verified/failed")
        normalized.append({"id": module_id, "outcome": outcome, "evidence": categories, "notes": result.get("notes", "")})
    if require_all:
        missing = sorted(allowed - seen)
        if missing:
            errors.append("未回填授权 module: " + ", ".join(missing))
    return normalized, errors


MAINTENANCE_MODES = (None, "evidence-advance")


def _reconcile_v3(
    status: dict[str, Any],
    evidence: dict[str, Any],
    actor: str,
    reconciled_at: str,
    *,
    allow_maintenance_task_rollover: bool = False,
    maintenance_mode: str | None = None,
) -> dict[str, Any]:
    if maintenance_mode not in MAINTENANCE_MODES:
        raise LifecycleError([f"maintenance_mode 无效：{maintenance_mode!r}"])
    # P2-4: an evidence-advance re-verifies already verified scope in a later
    # maintenance task.  It may roll the task over, accept the verified state,
    # and outlive the original authorization window, but the evidence modules
    # must still stay inside the authorized scope (checked below).
    if maintenance_mode == "evidence-advance":
        allow_maintenance_task_rollover = True
    errors: list[str] = []
    tracks = _tracks(status)
    _parse_time(reconciled_at, "reconciled_at")
    trigger = {
        "first-development": "first-implementation",
        "maintenance": "change",
    }.get(evidence.get("trigger", "change"), evidence.get("trigger", "change"))
    if trigger not in {"first-implementation", "change", "adoption"}:
        errors.append("evidence.trigger 无效")
    auth = status.get("implementation_authorization", {})
    authorized = set(auth.get("scope_module_ids", [])) if auth.get("state") == "authorized" else set()
    adoption = trigger == "adoption"
    evidence_task_id = evidence.get("task_id")
    if adoption:
        if not isinstance(evidence_task_id, str) or not TASK_ID_RE.fullmatch(evidence_task_id):
            errors.append("adoption evidence 必须独立绑定格式有效的 task_id")
    else:
        authorized_task_id = auth.get("task_id")
        if not isinstance(authorized_task_id, str) or not TASK_ID_RE.fullmatch(authorized_task_id):
            errors.append("implementation_authorization.task_id 缺失或无效")
        elif (
            evidence_task_id is not None
            and evidence_task_id != authorized_task_id
            and not (allow_maintenance_task_rollover and trigger == "change")
        ):
            errors.append("evidence.task_id 与 implementation_authorization.task_id 不一致")
    evidence_scope = set(status.get("scope_ids", [])) if adoption else authorized
    if not adoption:
        if not authorized:
            errors.append("缺少有效 implementation_authorization")
        elif (
            not allow_maintenance_task_rollover
            and _parse_time(auth.get("expires_at", ""), "implementation_authorization.expires_at")
            <= _parse_time(reconciled_at, "reconciled_at")
        ):
            errors.append("implementation authorization 已过期")
        allowed_implementation_states = {"frontend-code-complete", "in-progress"}
        if allow_maintenance_task_rollover:
            allowed_implementation_states.add("verified")
        if tracks["implementation"]["state"] not in allowed_implementation_states:
            errors.append("implementation 尚未进入 code-complete")
    if evidence.get("schema_version") not in {1, 3} or evidence.get("document_type") not in {
        "frontend-verification-evidence",
        "frontend-verification-bundle",
        "frontend-verification-snapshot",
    }:
        errors.append("evidence 文档类型无效")
    if evidence.get("blueprint_sha256") != status.get("blueprint_sha256"):
        errors.append("evidence blueprint_sha256 不匹配")
    normalized, result_errors = _normalize_evidence_results(evidence, evidence_scope, not adoption)
    errors.extend(result_errors)
    if adoption and not normalized:
        errors.append("adoption 必须至少验证一个 module")
    if not actor.strip():
        errors.append("actor 必须非空")
    review_range = evidence.get("review_range")
    if not isinstance(review_range, str) or not review_range.strip():
        errors.append("evidence.review_range 必须非空")
    if errors:
        raise LifecycleError(errors)
    all_verified = all(item["outcome"] == "verified" for item in normalized)
    updated = deepcopy(status)
    updated["tracks"]["implementation"] = {
        "state": "verified" if all_verified else "failed",
        "trigger": trigger,
        "review_range": review_range,
        "module_ids": sorted(item["id"] for item in normalized),
    }
    updated["tracks"]["anatomy"] = {
        **updated["tracks"]["anatomy"],
        "state": "reconciling" if all_verified else "blocked",
        "pending_review_range": review_range,
    }
    updated["verification_reconciliation"] = {
        "state": "verified" if all_verified else "failed",
        "task_id": (
            evidence_task_id
            if adoption or allow_maintenance_task_rollover
            else auth.get("task_id")
        ),
        "implementation_origin_task_id": auth.get("task_id"),
        "actor": actor,
        "reconciled_at": reconciled_at,
        "review_range": review_range,
        "evidence_sha256": _digest(evidence),
        "modules": sorted(normalized, key=lambda value: value["id"]),
    }
    if not all_verified:
        updated.setdefault("gates", {})["P5"] = {
            "state": "blocked", "evidence_refs": [_digest(evidence)], "blockers": ["verification failed"]
        }
    if not all_verified and isinstance(updated.get("implementation_authorization"), dict):
        updated["implementation_authorization"]["state"] = "invalidated"
        updated["implementation_authorization"]["invalidated_by"] = "verification-failed"
    return updated


def _reconcile_v2(status: dict[str, Any], evidence: dict[str, Any], actor: str, reconciled_at: str) -> dict[str, Any]:
    _parse_time(reconciled_at, "reconciled_at")
    errors: list[str] = []
    auth = status.get("implementation_authorization")
    if not isinstance(auth, dict) or auth.get("state") != "authorized":
        errors.append("缺少有效 implementation_authorization")
        authorized: set[str] = set()
    else:
        authorized = set(auth.get("scope_module_ids", []))
        if _parse_time(auth["expires_at"], "implementation_authorization.expires_at") <= _parse_time(reconciled_at, "reconciled_at"):
            errors.append("implementation authorization 已过期")
    if evidence.get("schema_version") != 1 or evidence.get("document_type") != "frontend-verification-evidence":
        errors.append("evidence 必须是 schema_version=1 的 frontend-verification-evidence")
    if evidence.get("blueprint_sha256") != status.get("blueprint_sha256"):
        errors.append("evidence blueprint_sha256 不匹配")
    normalized, result_errors = _normalize_evidence_results(evidence, authorized, True)
    errors.extend(result_errors)
    if not actor.strip():
        errors.append("actor 必须非空")
    if errors:
        raise LifecycleError(errors)
    all_verified = all(item["outcome"] == "verified" for item in normalized)
    updated = deepcopy(status)
    updated["phase"] = "pomaster-maintain" if all_verified else "verification-reconciliation"
    updated["verification_reconciliation"] = {
        "state": "verified" if all_verified else "failed",
        "actor": actor,
        "reconciled_at": reconciled_at,
        "evidence_sha256": _digest(evidence),
        "modules": sorted(normalized, key=lambda value: value["id"]),
    }
    if not all_verified:
        updated["implementation_authorization"]["state"] = "invalidated"
        updated["implementation_authorization"]["invalidated_by"] = "verification-failed"
    return updated


def reconcile(
    status: dict[str, Any],
    evidence: dict[str, Any],
    actor: str,
    reconciled_at: str,
    *,
    allow_maintenance_task_rollover: bool = False,
    maintenance_mode: str | None = None,
) -> dict[str, Any]:
    return (
        _reconcile_v3(
            status,
            evidence,
            actor,
            reconciled_at,
            allow_maintenance_task_rollover=allow_maintenance_task_rollover,
            maintenance_mode=maintenance_mode,
        )
        if _is_v3(status)
        else _reconcile_v2(status, evidence, actor, reconciled_at)
    )


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in "0123456789abcdef" for ch in value.lower())


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _is_metadata_output(path: str) -> bool:
    normalized = "/" + path.replace("\\", "/").strip("/")
    return any(part in normalized for part in ("/sync-receipts/", "/lane-receipts/", "/receipts/"))


def _load_persisted_lane(
    project_root: Path | None,
    requested: Path | None,
    expected_relative: str,
    allowed_root: str,
    supplied: dict[str, Any] | None,
    name: str,
) -> tuple[dict[str, Any] | None, Path | None, list[str]]:
    errors: list[str] = []
    if project_root is None:
        return None, None, [f"{name} 缺少 project_root"]
    if requested is None:
        return None, None, [f"{name} 缺少 persisted receipt path"]
    try:
        root = project_root.resolve(strict=True)
        requested_for_policy = requested
        if requested.is_absolute():
            try:
                requested_for_policy = requested.resolve(strict=False).relative_to(root)
            except ValueError as exc:
                raise OutputPathError(f"{name} persisted receipt 必须位于 project_root") from exc
        target, relative = resolve_output_path(
            root, requested_for_policy, allowed_roots=(allowed_root,)
        )
        if relative != expected_relative:
            errors.append(f"{name} receipt path 必须精确为 {expected_relative}")
        if not target.is_file():
            errors.append(f"{name} persisted receipt 不存在")
            return None, target, errors
        persisted = _load(target)
        if supplied is None:
            errors.append(f"{name} 缺少传入 receipt 对象")
        elif persisted != supplied:
            errors.append(f"{name} persisted receipt 与传入对象不一致")
        return persisted, target, errors
    except (LifecycleError, OutputPathError, OSError, json.JSONDecodeError) as exc:
        return None, None, [f"{name} persisted receipt 无法加载: {exc}"]


def _verify_persisted_anatomy(
    root: Path, receipt_path: Path, receipt: dict[str, Any], task_id: str,
    review_range: str, blueprint_sha256: str,
) -> list[str]:
    errors: list[str] = []
    try:
        documents, source_paths = load_anatomy_documents(root)
        snapshot = documents["snapshot"]
        for field, expected in (
            ("task_id", task_id),
            ("review_range", review_range),
            ("blueprint_sha256", blueprint_sha256),
        ):
            if snapshot.get(field) != expected:
                errors.append(f"Anatomy snapshot.{field} 不匹配")
        revision = snapshot.get("repository_revision")
        if not isinstance(revision, str) or not revision.strip():
            errors.append("Anatomy snapshot.repository_revision 缺失")
        source_digest = compute_anatomy_source_digest(root, source_paths)
        body = build_anatomy_body(documents)
        body_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        candidate = (
            f"{ANATOMY_FRONTMATTER}{ANATOMY_GENERATED_MARKER}\n{ANATOMY_SOURCE_PREFIX}{source_digest} -->\n"
            f"{ANATOMY_BODY_PREFIX}{body_digest} -->\n{ANATOMY_BODY_MARKER}{body}"
        ).encode("utf-8")
        anatomy_path, anatomy_relative = resolve_output_path(
            root, ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
            allowed_roots=(".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",),
        )
        if anatomy_relative != ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md" or not anatomy_path.is_file():
            errors.append("正式 FRONTEND-ANATOMY.md 不存在")
            return errors
        actual = anatomy_path.read_bytes()
        issues = validate_anatomy_bytes(actual, source_digest)
        if issues:
            errors.extend(f"Anatomy artifact: {issue}" for issue in issues)
        if actual != candidate:
            errors.append("正式 FRONTEND-ANATOMY.md 与当前确定性来源不一致")
        anatomy_sha256 = hashlib.sha256(actual).hexdigest()
        expected_outputs = {
            ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
            f"outputs/frontend/20_verified/lane-receipts/anatomy/{task_id}.yaml",
        }
        if any(path not in expected_outputs for path in _list(receipt.get("changed_outputs"))):
            errors.append("Anatomy receipt.changed_outputs 包含非 producer 路径")
        if not anatomy_receipt_is_current(
            receipt_path, documents, source_digest, anatomy_sha256
        ):
            errors.append("Anatomy persisted receipt 与当前 artifact/source/snapshot 不一致")
    except (AnatomyV3Error, OutputPathError, OSError, UnicodeError, KeyError) as exc:
        errors.append(f"Anatomy persisted verification 失败: {exc}")
    return errors


def _verify_persisted_backend(
    root: Path, receipt_path: Path, receipt: dict[str, Any], task_id: str,
    review_range: str, blueprint_sha256: str,
) -> list[str]:
    errors: list[str] = []
    receipt_relative = f"outputs/handoffs/frontend-to-backend/sync-receipts/{task_id}.yaml"
    try:
        contract_path, contract_relative = resolve_output_path(
            root, BACKEND_CONTRACT_PATH, allowed_roots=("outputs/handoffs/frontend-to-backend",)
        )
        markdown_path, markdown_relative = resolve_output_path(
            root, BACKEND_MARKDOWN_PATH, allowed_roots=("outputs/handoffs/frontend-to-backend",)
        )
        openapi_path, openapi_relative = resolve_output_path(
            root, BACKEND_OPENAPI_PATH, allowed_roots=("outputs/handoffs/frontend-to-backend",)
        )
        source_root, source_relative = resolve_output_path(
            root, BACKEND_SOURCE_PATH, allowed_roots=("outputs/handoffs/frontend-to-backend/source",)
        )
        if source_relative != BACKEND_SOURCE_PATH:
            return ["Backend source root 路径不可信"]
        if source_root.exists():
            index, features, blockers = load_backend_source_bundle(source_root)
            responsibility_binding, responsibility_blockers = current_responsibility_binding(
                root, features
            )
            if responsibility_blockers:
                errors.extend(
                    f"Backend responsibility coverage: {item['message']}"
                    for item in responsibility_blockers
                )
            if index.get("blueprint_sha256") != blueprint_sha256:
                errors.append("Backend source blueprint_sha256 不匹配")
            if receipt.get("decision") == "no_relevant_impact":
                if blockers:
                    errors.append("Backend source 存在 blockers，不能使用 no_relevant_impact")
                current_contract: dict[str, Any] | None = None
                if features:
                    if not contract_path.is_file():
                        errors.append("Backend source 含 feature 但 contract 缺失")
                    else:
                        current_contract = load_backend_object(contract_path)
                        if current_contract.get("source_digest") != index.get("source_digest"):
                            errors.append("Backend no-impact contract source_digest 已过期")
                        if current_contract.get("responsibility_binding") != responsibility_binding:
                            errors.append("Backend no-impact responsibility binding 已过期")
                if not backend_outputs_are_trusted(
                    contract_path, markdown_path, receipt_path.parent,
                    openapi_path if features else None,
                ):
                    errors.append("Backend no-impact contract/Markdown 缺少受信 sync receipt")
                expected = build_backend_receipt(
                    blueprint_sha256=blueprint_sha256,
                    task_id=task_id,
                    review_range=review_range,
                    decision="no_relevant_impact",
                    source_digest=index["source_digest"],
                    changed_outputs=[receipt_relative],
                    blockers=[],
                    contract_sha256=(
                        backend_digest_bytes(contract_path.read_bytes())
                        if contract_path.is_file() else None
                    ),
                    markdown_sha256=(
                        backend_digest_bytes(markdown_path.read_bytes())
                        if markdown_path.is_file() else None
                    ),
                    candidate_openapi_sha256=(
                        backend_digest_bytes(openapi_path.read_bytes())
                        if openapi_path.is_file() else None
                    ),
                    lifecycle_state=lifecycle_handoff_state(current_contract, []),
                    affected_stable_ids=[str(item["feature_id"]) for item in features],
                    responsibility_binding=responsibility_binding,
                )
            else:
                combined_blockers = sorted(
                    [*blockers, *responsibility_blockers],
                    key=lambda item: (
                        item.get("feature_id", ""), item.get("code", ""), item.get("message", "")
                    ),
                )
                contract = compile_backend_contract(
                    index, features, task_id, review_range, combined_blockers,
                    responsibility_binding,
                )
                contract_payload = backend_pretty_bytes(contract)
                openapi_payload = backend_pretty_bytes(compile_backend_openapi(index, features))
                markdown_payload = render_backend_markdown(contract)
                if not contract_path.is_file() or contract_path.read_bytes() != contract_payload:
                    errors.append("Backend contract 缺失或与当前 source/task/review 不一致")
                if not markdown_path.is_file() or markdown_path.read_bytes() != markdown_payload:
                    errors.append("Backend Markdown 缺失或与当前 contract 不一致")
                if not openapi_path.is_file() or openapi_path.read_bytes() != openapi_payload:
                    errors.append("Backend candidate OpenAPI 缺失或与当前 source 不一致")
                canonical_decision = "blocked" if combined_blockers else "changed"
                expected = build_backend_receipt(
                    blueprint_sha256=blueprint_sha256,
                    task_id=task_id,
                    review_range=review_range,
                    decision=canonical_decision,
                    source_digest=index["source_digest"],
                    changed_outputs=[contract_relative, openapi_relative, markdown_relative, receipt_relative],
                    blockers=combined_blockers,
                    contract_sha256=backend_digest_bytes(contract_payload),
                    markdown_sha256=backend_digest_bytes(markdown_payload),
                    candidate_openapi_sha256=backend_digest_bytes(openapi_payload),
                    lifecycle_state=lifecycle_handoff_state(contract, combined_blockers),
                    affected_stable_ids=list(contract.get("feature_ids", [])),
                    responsibility_binding=responsibility_binding,
                )
        else:
            responsibility_binding, responsibility_blockers = current_responsibility_binding(root, [])
            if responsibility_blockers:
                errors.extend(
                    f"Backend responsibility coverage: {item['message']}"
                    for item in responsibility_blockers
                )
            empty_digest = backend_digest_bytes(backend_canonical_bytes([]))
            if contract_path.exists() or markdown_path.exists() or openapi_path.exists():
                errors.append("Backend source 缺失但 contract/OpenAPI/Markdown 仍存在")
            if receipt.get("decision") != "no_relevant_impact":
                errors.append("无 Backend source 时必须使用 no_relevant_impact receipt")
            expected = build_backend_receipt(
                blueprint_sha256=blueprint_sha256,
                task_id=task_id,
                review_range=review_range,
                decision="no_relevant_impact",
                source_digest=empty_digest,
                changed_outputs=[receipt_relative],
                blockers=[],
                contract_sha256=None,
                markdown_sha256=None,
                candidate_openapi_sha256=None,
                lifecycle_state="not-applicable",
                affected_stable_ids=[],
                responsibility_binding=responsibility_binding,
            )
        allowed_outputs = {contract_relative, openapi_relative, markdown_relative, receipt_relative}
        if any(path not in allowed_outputs for path in _list(receipt.get("changed_outputs"))):
            errors.append("Backend receipt.changed_outputs 包含非 producer 路径")
        if receipt_path.read_bytes() != backend_pretty_bytes(expected):
            errors.append("Backend persisted receipt 与当前 artifact/source/task/review 不一致")
    except (DeliveryTruthError, HandoffError, OutputPathError, OSError, UnicodeError, KeyError, TypeError) as exc:
        errors.append(f"Backend persisted verification 失败: {exc}")
    return errors


def _validate_lane(
    lane: dict[str, Any], name: str, task_id: str, review_range: str, blueprint_sha256: str,
) -> list[str]:
    errors: list[str] = []
    expected = {
        "anatomy": ("frontend-anatomy-sync-receipt", "anatomy", ANATOMY_LANE_STATES),
        "backend-handoff": ("frontend-backend-sync-receipt", "backend-handoff", BACKEND_LANE_STATES),
    }[name]
    document_type, lane_name, states = expected
    if lane.get("schema_version") != 3:
        errors.append(f"{name} schema_version 必须为 3")
    if lane.get("document_type") != document_type:
        errors.append(f"{name} document_type 无效")
    if lane.get("blueprint_sha256") != blueprint_sha256:
        errors.append(f"{name} blueprint_sha256 不匹配")
    if lane.get("task_id") != task_id:
        errors.append(f"{name} task_id 不匹配")
    if lane.get("review_range") != review_range:
        errors.append(f"{name} review_range 不匹配")
    if lane.get("lane") != lane_name:
        errors.append(f"{name} lane 无效")
    lane_state = lane.get("state")
    if not isinstance(lane_state, str) or lane_state not in states:
        errors.append(f"{name} state 无效或缺失")
    lane_decision = lane.get("decision")
    if not isinstance(lane_decision, str) or lane_decision not in RECEIPT_DECISIONS:
        errors.append(f"{name} decision 无效")
    for field in ("changed_outputs", "validations", "evidence", "blockers", "affected_stable_ids"):
        value = lane.get(field)
        if field == "blockers":
            if not isinstance(value, list):
                errors.append(f"{name}.{field} 必须是列表")
        elif not _string_list(value):
            errors.append(f"{name}.{field} 必须是非空字符串列表或空列表")
    if lane.get("decision") == "blocked" and not lane.get("blockers"):
        errors.append(f"{name} blocked 必须列出 blockers")
    if lane.get("decision") != "blocked" and lane.get("blockers"):
        errors.append(f"{name} 非 blocked receipt 不得包含 blockers")

    source_digest = lane.get("source_digest")
    if not _is_sha256(source_digest):
        errors.append(f"{name}.source_digest 必须是 SHA-256")
    validations = {value for value in _list(lane.get("validations")) if isinstance(value, str)}
    evidence = {value for value in _list(lane.get("evidence")) if isinstance(value, str)}
    if name == "anatomy":
        anatomy_sha = lane.get("anatomy_sha256")
        if not _is_sha256(anatomy_sha):
            errors.append("anatomy.anatomy_sha256 必须是 SHA-256")
        if not ANATOMY_VALIDATIONS.issubset(validations):
            errors.append("anatomy validations 不完整")
        if _is_sha256(source_digest) and f"source-sha256:{source_digest}" not in evidence:
            errors.append("anatomy evidence 缺少 source digest")
        if _is_sha256(anatomy_sha) and f"anatomy-sha256:{anatomy_sha}" not in evidence:
            errors.append("anatomy evidence 缺少 Anatomy digest")
        repository_revision = lane.get("repository_revision")
        if not isinstance(repository_revision, str) or not repository_revision.strip():
            errors.append("anatomy.repository_revision 必须非空")
        elif f"repository-revision:{repository_revision}" not in evidence:
            errors.append("anatomy evidence 缺少 repository revision")
    else:
        if not BACKEND_VALIDATIONS.issubset(validations):
            errors.append("backend-handoff validations 不完整")
        if _is_sha256(source_digest) and f"sha256:{source_digest}" not in evidence:
            errors.append("backend-handoff evidence 缺少 source digest")
        compiled = lane.get("compiled_hashes")
        if not isinstance(compiled, dict):
            errors.append("backend-handoff.compiled_hashes 必须是对象")
        else:
            hashes = (compiled.get("contract_sha256"), compiled.get("markdown_sha256"))
            if lane.get("state") == "not-applicable":
                if any(value is not None and not _is_sha256(value) for value in hashes):
                    errors.append("backend-handoff compiled_hashes 无效")
            elif any(not _is_sha256(value) for value in hashes):
                errors.append("backend-handoff 同步状态必须绑定 contract/markdown SHA-256")
    return errors


def _closeout_basis_sha256(
    status: dict[str, Any], task_id: str, review_range: str,
    anatomy_lane: dict[str, Any] | None, handoff_lane: dict[str, Any] | None,
) -> str:
    """Digest only completed closeout inputs; never include the component/domain receipt itself."""
    return _digest({
        "schema_version": 1,
        "blueprint_sha256": status.get("blueprint_sha256"),
        "task_id": task_id,
        "review_range": review_range,
        "P3": status.get("gates", {}).get("P3"),
        "verification_reconciliation_sha256": _digest(status.get("verification_reconciliation", {})),
        "anatomy_lane_sha256": _digest(anatomy_lane) if anatomy_lane is not None else None,
        "backend_handoff_lane_sha256": _digest(handoff_lane) if handoff_lane is not None else None,
    })


# Effective-code coverage summary discovery order (project-relative).
# Reuses istanbul/c8/pytest-cov's own statements count; never re-implements AST.
_COVERAGE_SUMMARY_CANDIDATES: tuple[str, ...] = (
    "coverage/coverage-summary.json",
)


def _detect_coverage_tool(document: dict[str, Any]) -> str:
    """Best-effort classification of a coverage summary payload.

    istanbul and c8 emit the same `total.statements.total` schema; we cannot
    distinguish them from bytes alone without extra metadata, so we return
    ``istanbul`` (c8 vendors istanbul's summary shape). pytest-cov's JSON export
    exposes `totals.num_statements`; jacoco is XML/CSV. Callers may override.
    """
    total = document.get("total")
    if isinstance(total, dict) and isinstance(total.get("statements"), dict):
        return "istanbul"
    totals = document.get("totals")
    if isinstance(totals, dict) and isinstance(totals.get("num_statements"), int):
        return "pytest-cov"
    return "none"


def _extract_statements_total(document: dict[str, Any]) -> int | None:
    total = document.get("total")
    if isinstance(total, dict):
        statements = total.get("statements")
        if isinstance(statements, dict):
            value = statements.get("total")
            if isinstance(value, int) and value >= 0:
                return value
    totals = document.get("totals")
    if isinstance(totals, dict):
        value = totals.get("num_statements")
        if isinstance(value, int) and value >= 0:
            return value
    return None


def compute_effective_code(project_root: Path | None) -> dict[str, Any]:
    """Return an ``effective_code`` receipt block.

    Reads the coverage tool's own summary output when available. Never
    re-implements AST counting. When no coverage summary is available (typical
    pre-runtime maintenance passes), returns the ``no-runtime-data`` sentinel.
    Declaration-class file exclusion is handled by the coverage tool itself via
    ``coverage-policy.md §3``; this helper trusts the tool's totals.
    """
    if project_root is None:
        return {"statements": "no-runtime-data", "source": None, "tool": "none"}
    try:
        root = project_root.resolve()
    except OSError:
        return {"statements": "no-runtime-data", "source": None, "tool": "none"}
    for candidate in _COVERAGE_SUMMARY_CANDIDATES:
        summary_path = root / candidate
        if not summary_path.is_file():
            continue
        try:
            document = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(document, dict):
            continue
        statements = _extract_statements_total(document)
        if statements is None:
            continue
        return {
            "statements": statements,
            "source": candidate,
            "tool": _detect_coverage_tool(document),
        }
    return {"statements": "no-runtime-data", "source": None, "tool": "none"}


def _maintenance_receipt_v3(
    status: dict[str, Any], task_id: str, review_range: str,
    anatomy_lane: dict[str, Any] | None, handoff_lane: dict[str, Any] | None,
    project_root: Path | None, anatomy_receipt_path: Path | None,
    handoff_receipt_path: Path | None,
) -> dict[str, Any]:
    tracks = _tracks(status)
    errors: list[str] = []
    if not TASK_ID_RE.fullmatch(task_id):
        errors.append("task_id 格式无效")
    auth = status.get("implementation_authorization", {})
    implementation_trigger = status.get("tracks", {}).get("implementation", {}).get("trigger")
    reconciliation = status.get("verification_reconciliation", {})
    if implementation_trigger == "adoption":
        if reconciliation.get("task_id") != task_id:
            errors.append("adoption closeout task_id 必须匹配 verification_reconciliation.task_id")
    elif auth.get("task_id") != task_id:
        errors.append("closeout task_id 必须匹配 implementation_authorization.task_id")
    anatomy_expected = f"outputs/frontend/20_verified/lane-receipts/anatomy/{task_id}.yaml"
    handoff_expected = f"outputs/handoffs/frontend-to-backend/sync-receipts/{task_id}.yaml"
    persisted_anatomy, persisted_anatomy_path, persisted_errors = _load_persisted_lane(
        project_root,
        anatomy_receipt_path,
        anatomy_expected,
        "outputs/frontend/20_verified/lane-receipts/anatomy",
        anatomy_lane,
        "Anatomy",
    )
    errors.extend(persisted_errors)
    persisted_handoff, persisted_handoff_path, persisted_errors = _load_persisted_lane(
        project_root,
        handoff_receipt_path,
        handoff_expected,
        "outputs/handoffs/frontend-to-backend/sync-receipts",
        handoff_lane,
        "Backend handoff",
    )
    errors.extend(persisted_errors)
    effective_anatomy = persisted_anatomy if persisted_anatomy is not None else anatomy_lane
    effective_handoff = persisted_handoff if persisted_handoff is not None else handoff_lane
    if project_root is not None:
        try:
            resolved_root = project_root.resolve(strict=True)
            if persisted_anatomy is not None and persisted_anatomy_path is not None:
                errors.extend(_verify_persisted_anatomy(
                    resolved_root, persisted_anatomy_path, persisted_anatomy,
                    task_id, review_range, str(status.get("blueprint_sha256", "")),
                ))
            if persisted_handoff is not None and persisted_handoff_path is not None:
                errors.extend(_verify_persisted_backend(
                    resolved_root, persisted_handoff_path, persisted_handoff,
                    task_id, review_range, str(status.get("blueprint_sha256", "")),
                ))
        except OSError as exc:
            errors.append(f"project_root 无法解析: {exc}")
    if reconciliation.get("state") != "verified":
        errors.append("verification_reconciliation 尚未 verified")
    if reconciliation.get("review_range") != review_range:
        errors.append("verification_reconciliation review_range 不匹配")
    p3 = status.get("gates", {}).get("P3", {})
    p3_refs = _list(p3.get("evidence_refs")) if isinstance(p3, dict) else []
    if not isinstance(p3, dict) or p3.get("state") != "passed":
        errors.append("P3 尚未 passed")
    if review_range not in p3_refs:
        errors.append("P3 evidence_refs 缺少 review_range")
    p3_test_refs = [str(value) for value in p3_refs if value != review_range]
    try:
        _normalize_test_evidence(p3_test_refs)
    except LifecycleError:
        errors.append("P3 evidence_refs 缺少有效测试证据")
    if effective_anatomy is None:
        errors.append("缺少 Anatomy lane receipt")
    else:
        errors.extend(_validate_lane(
            effective_anatomy, "anatomy", task_id, review_range, str(status.get("blueprint_sha256", ""))
        ))
    if effective_handoff is None:
        errors.append("缺少 Backend handoff lane receipt")
    else:
        errors.extend(_validate_lane(
            effective_handoff, "backend-handoff", task_id, review_range, str(status.get("blueprint_sha256", ""))
        ))
    lane_blockers = [
        _blocker_text(blocker)
        for lane in (effective_anatomy, effective_handoff)
        if lane
        for blocker in _list(lane.get("blockers"))
    ]
    if effective_anatomy and effective_anatomy.get("decision") != "blocked" and effective_anatomy.get("state") != "current":
        errors.append("Anatomy lane 未达到 current")
    if effective_handoff and effective_handoff.get("decision") != "blocked":
        handoff_state = effective_handoff.get("state")
        if not isinstance(handoff_state, str) or handoff_state not in {
            "proposal-synced", "confirmed", "baseline", "controlled-change", "integration-verified", "not-applicable"
        }:
            errors.append("Backend handoff lane 未同步")
    blocked = bool(errors or lane_blockers)
    lanes = [lane for lane in (effective_anatomy, effective_handoff) if lane]
    all_changed_outputs = sorted({
        str(path) for lane in lanes for path in _list(lane.get("changed_outputs")) if isinstance(path, str)
    })
    metadata_outputs = [path for path in all_changed_outputs if _is_metadata_output(path)]
    changed_outputs = [path for path in all_changed_outputs if not _is_metadata_output(path)]
    decisions = {
        value for lane in lanes for value in [lane.get("decision")] if isinstance(value, str)
    }
    if blocked:
        decision = "blocked"
    elif changed_outputs:
        decision = "changed"
    elif decisions == {"no_relevant_impact"}:
        decision = "no_relevant_impact"
    else:
        decision = "already_current"
    modules = reconciliation.get("modules", [])
    evidence = sorted({
        str(ref)
        for lane in lanes
        for ref in _list(lane.get("evidence"))
    } | {
        str(ref)
        for item in modules
        for values in item.get("evidence", {}).values()
        for ref in values
    })
    validations = sorted({
        "verification-reconciliation-complete",
        "anatomy-lane-reviewed",
        "backend-handoff-lane-reviewed",
        *[str(value) for lane in lanes for value in _list(lane.get("validations"))],
    })
    affected = sorted({
        str(item.get("id")) for item in modules if item.get("id")
    } | {
        str(value) for lane in lanes for value in _list(lane.get("affected_stable_ids"))
    })
    closeout_basis_sha256 = _closeout_basis_sha256(
        status, task_id, review_range, effective_anatomy, effective_handoff
    )
    blockers = sorted(set([*errors, *lane_blockers]))
    if decision == "blocked":
        blocker_objects = "、".join(blockers) if blockers else "前端维护门禁"
        reason = (
            f"本轮未完成。缺失 {max(1, len(blockers))} 项：{blocker_objects}；"
            "影响：P4/P5/P7 与整体交付状态不得提升；下一步：补齐阻塞证据后按同一 task/review 重新 closeout。"
        )
    else:
        reason = "前端实现证据、后端交接与 Anatomy 已完成同范围维护审查"
    effective_code = compute_effective_code(project_root)
    return {
        "schema_version": 1,
        "task_id": task_id,
        "review_range": review_range,
        "component_id": "what-frontend-coding-should-do",
        "load_state": "loaded",
        "decision": decision,
        "reviewed_paths": [
            "outputs/frontend/20_verified",
            "outputs/handoffs/frontend-to-backend",
            ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
        ],
        "affected_stable_ids": affected,
        "changed_outputs": changed_outputs if decision == "changed" else [],
        "metadata_outputs": metadata_outputs,
        "validations": validations,
        "evidence": evidence,
        "reason": reason,
        "blockers": blockers,
        "effective_code": effective_code,
        "lane_receipts": {
            "anatomy_sha256": _digest(effective_anatomy) if effective_anatomy else None,
            "backend_handoff_sha256": _digest(effective_handoff) if effective_handoff else None,
        },
        "closeout_basis_sha256": closeout_basis_sha256,
        "track_snapshot": {name: deepcopy(track) for name, track in tracks.items()},
    }


def _maintenance_receipt_v2(status: dict[str, Any], task_id: str, review_range: str) -> dict[str, Any]:
    reconciliation = status.get("verification_reconciliation", {})
    if reconciliation.get("state") not in {"verified", "failed"}:
        raise LifecycleError("verification_reconciliation 尚未完成，禁止生成 maintenance receipt")
    modules = reconciliation.get("modules", [])
    failed = [item["id"] for item in modules if item.get("outcome") == "failed"]
    evidence = sorted({ref for item in modules for values in item.get("evidence", {}).values() for ref in values})
    return {
        "schema_version": 1,
        "task_id": task_id,
        "review_range": review_range,
        "component_id": "what-frontend-coding-should-do",
        "load_state": "loaded",
        "decision": "blocked" if failed else "changed",
        "reviewed_paths": ["outputs/frontend", "outputs/handoffs/frontend-to-bp", "outputs/handoffs/frontend-to-backend"],
        "affected_stable_ids": sorted(item["id"] for item in modules),
        "changed_outputs": [] if failed else ["outputs/frontend/10_working/00_working-status.yaml"],
        "validations": ["implementation-authorization-valid", "verification-reconciliation-complete"],
        "evidence": evidence,
        "reason": "frontend implementation verification reconciled",
        "blockers": [f"verification failed: {module_id}" for module_id in failed],
    }


def maintenance_receipt(
    status: dict[str, Any], task_id: str, review_range: str,
    anatomy_lane: dict[str, Any] | None = None, handoff_lane: dict[str, Any] | None = None,
    project_root: Path | None = None, anatomy_receipt_path: Path | None = None,
    handoff_receipt_path: Path | None = None,
) -> dict[str, Any]:
    if _is_v3(status):
        return _maintenance_receipt_v3(
            status, task_id, review_range, anatomy_lane, handoff_lane,
            project_root, anatomy_receipt_path, handoff_receipt_path,
        )
    return _maintenance_receipt_v2(status, task_id, review_range)


def closeout(
    status: dict[str, Any], task_id: str, review_range: str,
    anatomy_lane: dict[str, Any] | None, handoff_lane: dict[str, Any] | None,
    project_root: Path | None = None, anatomy_receipt_path: Path | None = None,
    handoff_receipt_path: Path | None = None,
) -> dict[str, Any]:
    """Apply same-scope maintenance lane results to a v3 lifecycle.

    P7 is the documentation/maintenance closeout gate. P6 remains independent:
    contract-first frontend work may close while integration/release stays blocked.
    """
    if not _is_v3(status):
        raise LifecycleError("closeout 只接受 frontend-lifecycle v3")
    receipt = _maintenance_receipt_v3(
        status, task_id, review_range, anatomy_lane, handoff_lane,
        project_root, anatomy_receipt_path, handoff_receipt_path,
    )
    updated = deepcopy(status)
    gates = updated.setdefault("gates", {})
    if receipt["decision"] == "blocked":
        for gate_name in ("P4", "P5"):
            gates[gate_name] = {
                "state": "blocked",
                "evidence_refs": [f"closeout-basis-sha256:{receipt['closeout_basis_sha256']}"],
                "blockers": list(receipt["blockers"]),
            }
        gates["P7"] = {
            "state": "blocked",
            "evidence_refs": [f"closeout-basis-sha256:{receipt['closeout_basis_sha256']}"],
            "blockers": list(receipt["blockers"]),
        }
        receipt["track_snapshot"] = deepcopy(updated["tracks"])
        receipt["gate_snapshot"] = deepcopy(gates)
        domain_receipt = _domain_maintenance_receipt(status, receipt, anatomy_lane, handoff_lane)
        return {
            "lifecycle": updated,
            "domain_receipt": domain_receipt,
            "component_receipt": receipt,
            "receipt": receipt,
        }

    assert anatomy_lane is not None and handoff_lane is not None
    anatomy_digest = _digest(anatomy_lane)
    handoff_digest = _digest(handoff_lane)
    updated["tracks"]["anatomy"] = {
        "state": "current",
        "review_range": review_range,
        "receipt_sha256": anatomy_digest,
    }
    backend_state = handoff_lane.get("state")
    updated["tracks"]["backend_contract"] = {
        "state": backend_state,
        "review_range": review_range,
        "receipt_sha256": handoff_digest,
    }
    gates["P4"] = {"state": "passed", "evidence_refs": [handoff_digest], "blockers": []}
    gates["P5"] = {"state": "passed", "evidence_refs": [anatomy_digest], "blockers": []}
    integration_ready = backend_state in {"integration-verified", "not-applicable"}
    gates["P6"] = {
        "state": "passed" if integration_ready else "blocked",
        "evidence_refs": [handoff_digest],
        "blockers": [] if integration_ready else ["后端 baseline/联调证据尚未完备，禁止集成发布"],
    }
    closeout_basis_sha256 = receipt["closeout_basis_sha256"]
    gates["P7"] = {
        "state": "passed",
        "evidence_refs": [
            f"closeout-basis-sha256:{closeout_basis_sha256}",
            f"anatomy-lane-receipt-sha256:{anatomy_digest}",
            f"backend-handoff-lane-receipt-sha256:{handoff_digest}",
        ],
        "blockers": [],
    }
    receipt["track_snapshot"] = deepcopy(updated["tracks"])
    receipt["gate_snapshot"] = deepcopy(gates)
    domain_receipt = _domain_maintenance_receipt(updated, receipt, anatomy_lane, handoff_lane)
    return {
        "lifecycle": updated,
        "domain_receipt": domain_receipt,
        "component_receipt": receipt,
        "receipt": receipt,
    }


def _derive_post_development_output(
    status: dict[str, Any], component_receipt: dict[str, Any],
    handoff_lane: dict[str, Any] | None,
) -> dict[str, Any]:
    """Encode the 11-item post-development output checklist (log-20260730-3 #38).

    The maintenance receipt structurally carries the "AI 开发后必须输出" checklist
    so the closeout record is not missing the post-dev summary. Governance-derivable
    items are pre-filled; code-level items are scaffolded as empty lists/dicts for
    the developer to fill.

    Derived items:
    - ``state_changes``: lifecycle track states at closeout (from ``status.tracks``).
    - ``api_changes``: backend handoff lane signal (contract changed this round?).

    Scaffolded items (governance receipt cannot see source code): added_files,
    modified_files, deleted_files, added_components, added_classes,
    dependency_changes, migration_status, spec_deviations, test_results.
    """
    tracks = status.get("tracks") if isinstance(status.get("tracks"), dict) else {}
    state_changes = sorted(
        [{"track": name, "state": track.get("state")}
         for name, track in tracks.items() if isinstance(track, dict)],
        key=lambda item: item["track"],
    )
    handoff_decision = (handoff_lane or {}).get("decision")
    if handoff_decision in {"changed", "controlled-change"}:
        api_changes = [{
            "lane": "backend-handoff",
            "decision": handoff_decision,
            "changed_outputs": [
                path for path in component_receipt.get("changed_outputs", [])
                if isinstance(path, str)
                and path.startswith("outputs/handoffs/frontend-to-backend/")
            ],
        }]
    else:
        api_changes = []
    return {
        "added_files": [],
        "modified_files": [],
        "deleted_files": [],
        "added_components": [],
        "added_classes": [],
        "dependency_changes": [],
        "state_changes": state_changes,
        "api_changes": api_changes,
        "migration_status": {},
        "spec_deviations": [],
        "test_results": {},
    }


def _domain_maintenance_receipt(
    status: dict[str, Any], component_receipt: dict[str, Any],
    anatomy_lane: dict[str, Any] | None, handoff_lane: dict[str, Any] | None,
) -> dict[str, Any]:
    lane_pair = {"anatomy": anatomy_lane, "backend_handoff": handoff_lane}
    return {
        "schema_version": 3,
        "document_type": "frontend-maintenance-receipt",
        "blueprint_sha256": status["blueprint_sha256"],
        "task_id": component_receipt["task_id"],
        "review_range": component_receipt["review_range"],
        "decision": component_receipt["decision"],
        "closeout_basis_sha256": component_receipt["closeout_basis_sha256"],
        "source_digest": _digest({
            "verification_reconciliation": status.get("verification_reconciliation"),
            "lanes": lane_pair,
        }),
        "reviewed_paths": list(component_receipt["reviewed_paths"]),
        "affected_ids": list(component_receipt["affected_stable_ids"]),
        "changed_outputs": list(component_receipt["changed_outputs"]),
        "metadata_outputs": list(component_receipt.get("metadata_outputs", [])),
        "effective_code": deepcopy(
            component_receipt.get(
                "effective_code",
                {"statements": "no-runtime-data", "source": None, "tool": "none"},
            )
        ),
        "anatomy_lane": {
            "decision": (anatomy_lane or {}).get("decision", "blocked"),
            "receipt_sha256": _digest(anatomy_lane) if anatomy_lane else None,
        },
        "handoff_lane": {
            "decision": (handoff_lane or {}).get("decision", "blocked"),
            "receipt_sha256": _digest(handoff_lane) if handoff_lane else None,
        },
        "blockers": list(component_receipt["blockers"]),
        "post_development_output": _derive_post_development_output(
            status, component_receipt, handoff_lane,
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--blueprint-sha256", required=True)
    init.add_argument("--scope-id", action="append", required=True)
    auth = sub.add_parser("authorize")
    auth.add_argument("--status", type=Path, required=True)
    auth.add_argument("--readiness", type=Path, required=True)
    auth.add_argument("--uiux", type=Path, required=True)
    auth.add_argument("--backend-contract", type=Path)
    auth.add_argument("--implementation-mode", choices=sorted(IMPLEMENTATION_MODES), default="integrated")
    auth.add_argument("--trellis-task-dir", type=Path)
    auth.add_argument("--hard-spec-id", action="append", default=[], help="仅初始化 spec 时必填，授权时可选")
    auth.add_argument("--task-id")
    auth.add_argument("--actor", required=True)
    auth.add_argument("--authorized-at", required=True)
    auth.add_argument("--module-id", action="append", required=True)
    auth.add_argument("--exclusion", action="append", default=[])
    auth.add_argument("--expires-at", required=True)
    auth.add_argument("--invalidation-condition", action="append", required=True)
    complete = sub.add_parser("mark-code-complete")
    complete.add_argument("--status", type=Path, required=True)
    complete.add_argument("--actor", required=True)
    complete.add_argument("--completed-at", required=True)
    complete.add_argument("--module-id", action="append", required=True)
    complete.add_argument("--review-range", required=True)
    complete.add_argument(
        "--test-evidence",
        action="append",
        required=True,
        help="测试证据引用；确实不适用时使用 not-applicable:<reason>",
    )
    rec = sub.add_parser("reconcile")
    rec.add_argument("--status", type=Path, required=True)
    rec.add_argument("--evidence", type=Path, required=True)
    rec.add_argument("--actor", required=True)
    rec.add_argument("--reconciled-at", required=True)
    receipt = sub.add_parser("receipt")
    receipt.add_argument("--status", type=Path, required=True)
    receipt.add_argument("--task-id", required=True)
    receipt.add_argument("--review-range", required=True)
    receipt.add_argument("--anatomy-result", type=Path)
    receipt.add_argument("--handoff-result", type=Path)
    finish = sub.add_parser("closeout")
    finish.add_argument("--status", type=Path, required=True)
    finish.add_argument("--task-id", required=True)
    finish.add_argument("--review-range", required=True)
    finish.add_argument("--anatomy-result", type=Path, required=True)
    finish.add_argument("--handoff-result", type=Path, required=True)
    for command in (init, auth, complete, rec, receipt, finish):
        command.add_argument("--project-root", type=Path, default=Path.cwd())
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--confirm", action="store_true")
    cdb = sub.add_parser(
        "confirm-design",
        help="确认设计/样式基线：把 style-ownership-registry.yaml 的 design_baseline 置为 confirmed",
    )
    cdb.add_argument(
        "--source",
        required=True,
        choices=DESIGN_BASELINE_SOURCES,
        help="样式来源（任一即可，门禁不校验值对不对）",
    )
    cdb.add_argument("--source-ref", default="", help="来源引用（原型路径/设计系统 URL/框架名等，可选）")
    cdb.add_argument("--actor", required=True, help="确认人")
    cdb.add_argument("--confirmed-at", default="", help="确认时间（ISO-8601，缺省取当前 UTC）")
    cdb.add_argument("--notes", default="", help="备注")
    cdb.add_argument("--project-root", type=Path, default=Path.cwd())
    cdb.add_argument("--confirm", action="store_true", help="实际写回 registry；缺省只预演")
    cdec = sub.add_parser(
        "confirm-decision",
        help="追加一条基线裁定到 design-decisions.yaml（append-only，同 topic 旧 ACTIVE 转 SUPERSEDED）",
    )
    cdec.add_argument("--topic", required=True, help="裁定主题（typography / sidebar_color / architecture_layers / ...）")
    cdec.add_argument("--value", required=True, help="裁定的唯一事实源内容")
    cdec.add_argument("--source", required=True, choices=DESIGN_BASELINE_SOURCES, help="裁定来源")
    cdec.add_argument("--source-ref", default="", help="来源引用（registry 路径/设计系统 URL 等，可选）")
    cdec.add_argument("--actor", required=True, help="裁定人")
    cdec.add_argument("--decided-at", default="", help="裁定时间（ISO-8601，缺省取当前 UTC）")
    cdec.add_argument("--notes", default="", help="备注")
    cdec.add_argument("--project-root", type=Path, default=Path.cwd())
    cdec.add_argument("--confirm", action="store_true", help="实际写回台账；缺省只预演")
    args = parser.parse_args(argv)
    try:
        if args.command == "confirm-decision":
            cdec_result = confirm_design_decision(
                args.project_root.resolve(),
                topic=args.topic,
                value=args.value,
                source=args.source,
                actor=args.actor,
                source_ref=args.source_ref,
                decided_at=args.decided_at,
                notes=args.notes,
            )
            decisions_path = Path(cdec_result["decisions_path"])
            payload = cdec_result["payload"]
            would_change = (
                not decisions_path.is_file() or decisions_path.read_bytes() != payload
            )
            changed_paths: list[Path] = []
            if args.confirm and would_change:
                decisions_path.parent.mkdir(parents=True, exist_ok=True)
                decisions_path.write_bytes(payload)
                changed_paths.append(decisions_path)
            print(json.dumps({
                "ok": True,
                "confirmed": args.confirm,
                "would_change": would_change,
                "changed": bool(changed_paths),
                "changed_outputs": sorted(
                    path.relative_to(args.project_root.resolve()).as_posix()
                    for path in changed_paths
                ),
                "decision": cdec_result["decision"],
                "superseded": cdec_result["superseded"],
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "confirm-design":
            cdb_result = confirm_design_baseline(
                args.project_root.resolve(),
                source=args.source,
                actor=args.actor,
                source_ref=args.source_ref,
                confirmed_at=args.confirmed_at,
                notes=args.notes,
            )
            registry_path = Path(cdb_result["registry_path"])
            payload = cdb_result["payload"]
            would_change = (
                not registry_path.is_file() or registry_path.read_bytes() != payload
            )
            changed_paths: list[Path] = []
            if args.confirm and would_change:
                registry_path.parent.mkdir(parents=True, exist_ok=True)
                registry_path.write_bytes(payload)
                changed_paths.append(registry_path)
            print(json.dumps({
                "ok": True,
                "confirmed": args.confirm,
                "would_change": would_change,
                "changed": bool(changed_paths),
                "changed_outputs": sorted(
                    path.relative_to(args.project_root.resolve()).as_posix()
                    for path in changed_paths
                ),
                "design_baseline": cdb_result["design_baseline"],
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "init":
            result = create_lifecycle(args.blueprint_sha256, args.scope_id)
        elif args.command == "authorize":
            backend_contract_document = None
            if args.backend_contract:
                expected_backend_contract = (
                    args.project_root.resolve() / BACKEND_CONTRACT_PATH
                ).resolve()
                if args.backend_contract.resolve() != expected_backend_contract:
                    raise LifecycleError(
                        "P2 --backend-contract must use the canonical persisted frontend proposal path"
                    )
                backend_contract_document = _load(args.backend_contract)
            result = authorize(
                _load(args.status), _load(args.readiness), _load(args.uiux), args.actor,
                args.authorized_at, args.module_id, args.exclusion, args.expires_at,
                args.invalidation_condition, args.implementation_mode,
                backend_contract_document,
                args.project_root.resolve(), args.trellis_task_dir, args.hard_spec_id, args.task_id,
            )
        elif args.command == "mark-code-complete":
            status_document = _load(args.status)
            _require_current_p2_for_status(args.project_root, status_document)
            result = mark_code_complete(
                status_document, args.actor, args.completed_at, args.module_id, args.review_range,
                args.test_evidence,
            )
        elif args.command == "reconcile":
            status_document = _load(args.status)
            _require_current_p2_for_status(args.project_root, status_document)
            result = reconcile(status_document, _load(args.evidence), args.actor, args.reconciled_at)
        elif args.command == "receipt":
            result = maintenance_receipt(
                _load(args.status), args.task_id, args.review_range,
                _load(args.anatomy_result) if args.anatomy_result else None,
                _load(args.handoff_result) if args.handoff_result else None,
                args.project_root.resolve(), args.anatomy_result, args.handoff_result,
            )
        else:
            status_document = _load(args.status)
            _require_current_p2_for_status(args.project_root, status_document)
            result = closeout(
                status_document, args.task_id, args.review_range,
                _load(args.anatomy_result), _load(args.handoff_result),
                args.project_root.resolve(), args.anatomy_result, args.handoff_result,
            )
        if args.command == "authorize" and result.get("schema_version") == 3:
            project_root = args.project_root.resolve()
            target, target_rel = resolve_output_path(
                project_root, args.output, allowed_roots=("outputs/frontend",)
            )
            if target_rel != "outputs/frontend/10_planned/00_lifecycle.yaml":
                raise OutputPathError(
                    "v3 authorize --output must be outputs/frontend/10_planned/00_lifecycle.yaml"
                )
            authorization = result["implementation_authorization"]
            p2_receipt = build_p2_authorization_receipt(
                project_root,
                task_id=args.task_id,
                actor=args.actor,
                authorized_at=args.authorized_at,
                expires_at=args.expires_at,
                hard_spec_context=authorization["hard_spec_context"],
                backend_attestation=authorization.get("backend_proposal_attestation"),
            )
            receipt_relative = f"{AUTHORIZATION_ROOT}/{args.task_id}.p2.yaml"
            receipt_target, resolved_receipt = resolve_output_path(
                project_root, receipt_relative, allowed_roots=(AUTHORIZATION_ROOT,)
            )
            payloads = {
                target: _canonical(result),
                receipt_target: truth_pretty_bytes(p2_receipt),
            }
            changed_paths = _atomic_write_many(payloads) if args.confirm else [
                path for path, payload in payloads.items()
                if not path.is_file() or path.read_bytes() != payload
            ]
            print(json.dumps({
                "ok": True,
                "confirmed": args.confirm,
                "changed": bool(changed_paths) if args.confirm else False,
                "would_change": bool(changed_paths),
                "changed_outputs": sorted(path.relative_to(project_root).as_posix() for path in changed_paths),
                "output": target_rel,
                "p2_receipt_output": resolved_receipt,
                "p2_receipt": p2_receipt,
                "document": result,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "closeout":
            lifecycle_target = args.status.resolve()
            project_root = args.project_root.resolve()
            try:
                lifecycle_rel = lifecycle_target.relative_to(project_root).as_posix()
            except ValueError as exc:
                raise OutputPathError("closeout status 必须位于 consumer project") from exc
            if lifecycle_rel != "outputs/frontend/10_planned/00_lifecycle.yaml":
                raise OutputPathError("closeout 只允许更新 outputs/frontend/10_planned/00_lifecycle.yaml")
            target, target_rel = resolve_output_path(
                args.project_root,
                args.output,
                allowed_roots=("outputs/frontend/20_verified/receipts",),
            )
            payloads = {
                lifecycle_target: _canonical(result["lifecycle"]),
                target: _canonical(result["domain_receipt"]),
            }
            changed_paths = _atomic_write_many(payloads) if args.confirm else [
                path for path, payload in payloads.items() if not path.is_file() or path.read_bytes() != payload
            ]
            print(json.dumps({
                "ok": True,
                "confirmed": args.confirm,
                "changed": bool(changed_paths),
                "changed_outputs": sorted(path.relative_to(project_root).as_posix() for path in changed_paths),
                "lifecycle_output": lifecycle_rel,
                "domain_receipt_output": target_rel,
                "domain_receipt": result["domain_receipt"],
                "component_receipt": result["component_receipt"],
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        payload = _canonical(result)
        target, target_rel = resolve_output_path(args.project_root, args.output, allowed_roots=("outputs/frontend",))
        would_change = not target.is_file() or target.read_bytes() != payload
        changed = _atomic_write(target, payload) if args.confirm else False
        print(json.dumps({
            "ok": True,
            "confirmed": args.confirm,
            "changed": changed,
            "would_change": would_change,
            "output": target_rel,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "document": result,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (LifecycleError, OutputPathError, OSError, json.JSONDecodeError, KeyError) as exc:
        errors = exc.errors if isinstance(exc, LifecycleError) else [str(exc)]
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
