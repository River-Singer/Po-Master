"""Shared real-P2 authorization builder for hook/gate tests (P1-5, PM-GATE-01).

Hooks and maintain now share one P2 verdict
(``delivery_truth_contract.p2_authorization_verdict``).  A lifecycle that only
says ``gates.P2.state == "passed"`` is no longer authorization, so tests that
need "P2 authorized" as a precondition build a real, current authorization:
minimal BP baseline and planned sources, a reconciled responsibility matrix,
the canonical predevelopment confirmation (+ Markdown), a canonical P2 receipt
from the real builder, and a lifecycle whose ``implementation_authorization``
binds that receipt by path and sha256.

The confirmation reads 10_planned governance factsources, so the grant must be
materialized *after* a test has written its factsources; ``DeferredP2`` lets a
fixture record the intent early and materialize it right before evaluation.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from copy import deepcopy
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
if str(FRONTEND_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(FRONTEND_SCRIPTS))

from delivery_truth_contract import (  # noqa: E402
    AUTHORIZATION_ROOT,
    CONFIRMATION_MARKDOWN_PATH,
    CONFIRMATION_PATH,
    LIFECYCLE_PATH,
    MATRIX_PATH,
    build_p2_authorization_receipt,
    build_predevelopment_confirmation,
    pretty_bytes,
    reconcile_matrix,
    render_predevelopment_confirmation,
)


SHA = "a" * 64
MODULE = "MODULE-ORDER"
DEFAULT_TASK_ID = "07-15-order"
FAR_FUTURE = "2099-01-01T00:00:00+00:00"
PLANNED = "outputs/frontend/10_planned"


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_if_missing(path: Path, value: dict) -> None:
    if not path.is_file():
        _write_json(path, value)


def _page_contract() -> dict:
    fields = (
        "information_architecture", "work_context", "layout_regions", "business_states",
        "request_states", "edit_states", "mode_states", "permissions", "feedback_recovery",
        "keyboard_accessibility", "acceptance",
    )
    contract = {"id": "PAGE-ORDER", "module_ids": [MODULE]}
    contract.update({field: {"status": "confirmed", "value": [field], "evidence": ["BP"]} for field in fields})
    contract["action_surfaces"] = [{"action_id": "ACTION-ORDER-READ"}]
    return contract


_STABLE_ID = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+")
_SEMANTIC_MODEL = {
    "actions": [{"id": "ACTION-ORDER-READ", "name": "Read order"}],
    "acceptances": [{
        "id": "ACCEPTANCE-ORDER", "given": "Order exists", "when": "User opens it",
        "then": "Order is shown",
    }],
}
_TASK = {
    "id": "TASK-ORDER", "module_ids": [MODULE], "page_id": "PAGE-ORDER",
    "action_ids": ["ACTION-ORDER-READ"], "acceptance_ids": ["ACCEPTANCE-ORDER"],
    "backend_capability_ids": [],
}
_SCENE = {
    "id": "SCENE-ORDER", "task_id": "TASK-ORDER", "page_id": "PAGE-ORDER",
    "acceptance_id": "ACCEPTANCE-ORDER", "given": "Order exists", "when": "User opens it",
    "then": "Order is shown",
}


def _project_blueprint_sha(root: Path, *, supplement_baseline: bool) -> str:
    """Use the project's own baseline when present (never replace it).

    ``supplement_baseline`` is for planning-stage fixtures that predate the BP
    semantic model and the task denominator: it adds one action/acceptance to
    the baseline and one task/scene/page to an empty process model (keeping
    states, transitions and every stable-ID page) so the project can hold a
    real P2 authorization.
    """
    path = root / "outputs/frontend/00_input/blueprint-baseline.yaml"
    if not path.is_file():
        return SHA
    baseline = json.loads(path.read_text(encoding="utf-8"))
    if supplement_baseline:
        model = baseline.get("semantic_model")
        if not isinstance(model, dict) or not model.get("actions"):
            baseline["semantic_model"] = deepcopy(_SEMANTIC_MODEL)
            _write_json(path, baseline)
        process_path = root / PLANNED / "02_process-task-interface.yaml"
        if process_path.is_file():
            process = json.loads(process_path.read_text(encoding="utf-8"))
            if not process.get("tasks"):
                process["tasks"] = [deepcopy(_TASK)]
                process["scenes"] = list(process.get("scenes") or []) + [deepcopy(_SCENE)]
                # P2 contracts require stable page IDs; planning-stage ids such
                # as "PAGE.X" are dropped from pages[] (states keep their page_id).
                pages = [
                    page for page in process.get("pages") or []
                    if isinstance(page, dict) and _STABLE_ID.fullmatch(str(page.get("id", "")))
                ]
                if not any(page.get("id") == "PAGE-ORDER" for page in pages):
                    pages.append({"id": "PAGE-ORDER"})
                process["pages"] = pages
                _write_json(process_path, process)
    return str(baseline["blueprint"]["sha256"])


def write_planned_sources(root: Path, *, supplement_baseline: bool = False) -> str:
    """Write the minimal BP baseline and planned sources the confirmation compiles from.

    Existing project files are never overwritten; missing ones are created
    against the project's own blueprint sha, which is returned.
    """
    root = Path(root)
    sha = _project_blueprint_sha(root, supplement_baseline=supplement_baseline)
    _write_if_missing(root / "outputs/frontend/00_input/blueprint-baseline.yaml", {
        "schema_version": 2, "document_type": "blueprint-baseline",
        "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": SHA},
        "semantic_model": {
            "actions": [{"id": "ACTION-ORDER-READ", "name": "Read order"}],
            "acceptances": [{
                "id": "ACCEPTANCE-ORDER", "given": "Order exists", "when": "User opens it",
                "then": "Order is shown",
            }],
        },
    })
    planned = root / PLANNED
    _write_if_missing(planned / "02_process-task-interface.yaml", {
        "schema_version": 3, "document_type": "process-task-interface-model", "blueprint_sha256": sha,
        "tasks": [{
            "id": "TASK-ORDER", "module_ids": [MODULE], "page_id": "PAGE-ORDER",
            "action_ids": ["ACTION-ORDER-READ"], "acceptance_ids": ["ACCEPTANCE-ORDER"],
            "backend_capability_ids": [],
        }],
        "pages": [{"id": "PAGE-ORDER"}],
        "scenes": [{
            "id": "SCENE-ORDER", "task_id": "TASK-ORDER", "page_id": "PAGE-ORDER",
            "acceptance_id": "ACCEPTANCE-ORDER", "given": "Order exists", "when": "User opens it",
            "then": "Order is shown",
        }],
    })
    _write_if_missing(planned / "08_uiux-functional-spec.yaml", {
        "schema_version": 3, "document_type": "uiux-functional-spec", "blueprint_sha256": sha,
        "page_contracts": [_page_contract()], "provider_neutral": True, "acceptance_scenarios": [],
        "provider_overlay": {"required": False, "present": False},
    })
    _write_if_missing(planned / "05_engineering-decisions.yaml", {
        "schema_version": 3, "document_type": "engineering-decision-log", "blueprint_sha256": sha,
        "decisions": [],
    })
    _write_if_missing(planned / "09_implementation-plan.yaml", {
        "schema_version": 3, "document_type": "frontend-implementation-plan", "blueprint_sha256": sha,
        "slices": [{"id": "SLICE-ORDER", "status": "planned", "page_ids": ["PAGE-ORDER"], "goal": "Read order"}],
    })
    return sha


def grant_current_p2(
    root: Path,
    *,
    task_id: str = DEFAULT_TASK_ID,
    expires_at: str = FAR_FUTURE,
    authorized_at: str = "2026-07-15T10:00:00+08:00",
    actor: str = "USER-OWNER",
    extra_lifecycle: dict | None = None,
    supplement_baseline: bool = False,
) -> dict:
    """Materialize a real, current P2 authorization over the project's present state."""
    root = Path(root).resolve()
    sha = write_planned_sources(root, supplement_baseline=supplement_baseline)
    matrix = reconcile_matrix(root)
    for row in matrix["rows"]:
        row["disposition"] = {
            "kind": "frontend-local", "accountable_owner": "Frontend owner", "reason": "Local read model",
            "review_trigger": "scope-change", "backend_capability_ids": [],
            "local_rule_refs": ["RULE-ORDER-LOCAL"], "target_condition": None,
            "evidence_refs": ["DECISION-ORDER-RESPONSIBILITY"],
        }
    matrix = reconcile_matrix(root, matrix)
    (root / MATRIX_PATH).write_bytes(pretty_bytes(matrix))
    confirmation = build_predevelopment_confirmation(root)
    (root / CONFIRMATION_PATH).write_bytes(pretty_bytes(confirmation))
    markdown = root / CONFIRMATION_MARKDOWN_PATH
    markdown.parent.mkdir(parents=True, exist_ok=True)
    markdown.write_bytes(render_predevelopment_confirmation(confirmation))
    hard_spec_context = {
        "task_id": task_id, "semantic_ids": [], "digest": "",
        "mode_semantic_ids": {"implement": [], "check": []},
    }
    receipt = build_p2_authorization_receipt(
        root, task_id=task_id, actor=actor, authorized_at=authorized_at, expires_at=expires_at,
        hard_spec_context=hard_spec_context, backend_attestation=None,
    )
    receipt_ref = f"{AUTHORIZATION_ROOT}/{task_id}.p2.yaml"
    receipt_bytes = pretty_bytes(receipt)
    receipt_path = root / receipt_ref
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_bytes(receipt_bytes)
    lifecycle_path = root / LIFECYCLE_PATH
    lifecycle: dict = {}
    if lifecycle_path.is_file():
        try:
            existing = json.loads(lifecycle_path.read_text(encoding="utf-8"))
            lifecycle = existing if isinstance(existing, dict) else {}
        except (OSError, json.JSONDecodeError):
            lifecycle = {}
    lifecycle.update({
        "schema_version": 3,
        "document_type": "frontend-lifecycle",
        "blueprint_sha256": sha,
    })
    lifecycle.setdefault("gates", {})["P2"] = {
        "state": "passed", "evidence_refs": [f"p2-authorization-receipt:sha256={hashlib.sha256(receipt_bytes).hexdigest()}"],
        "blockers": [],
    }
    lifecycle["implementation_authorization"] = {
        "state": "authorized",
        "task_id": task_id,
        "actor": actor,
        "authorized_at": authorized_at,
        "expires_at": expires_at,
        "scope_module_ids": [MODULE],
        "p2_receipt": {"receipt_ref": receipt_ref, "sha256": hashlib.sha256(receipt_bytes).hexdigest()},
    }
    if extra_lifecycle:
        lifecycle.update(extra_lifecycle)
    _write_json(lifecycle_path, lifecycle)
    return {"receipt_ref": receipt_ref, "receipt": receipt, "lifecycle": lifecycle}


class DeferredP2:
    """Record "P2 authorized" early; materialize it over the final project state.

    ``request()`` marks the intent; ``materialize()`` (idempotent per request)
    writes the real authorization.  Fixtures call ``materialize()`` immediately
    before evaluating a gate so later factsource writes are covered.
    """

    def __init__(self, root: Path, **kwargs) -> None:
        self.root = Path(root)
        self.kwargs = kwargs
        self.pending = False

    def request(self) -> None:
        self.pending = True

    def materialize(self) -> None:
        if self.pending:
            grant_current_p2(self.root, **self.kwargs)
            self.pending = False
