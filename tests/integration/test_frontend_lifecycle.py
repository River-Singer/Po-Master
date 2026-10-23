from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/manage_frontend_lifecycle.py"
SOURCE_MANAGER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/manage_frontend_backend_source.py"
HANDOFF_COMPILER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_backend_handoff.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"))

from manage_frontend_lifecycle import (  # noqa: E402
    LifecycleError,
    _closeout_basis_sha256,
    authorize,
    closeout,
    create_lifecycle,
    mark_code_complete,
    reconcile,
)
from validate_frontend_delivery import validate_document  # noqa: E402
from delivery_truth_contract import (  # noqa: E402
    build_predevelopment_confirmation,
    pretty_bytes as truth_pretty_bytes,
    reconcile_matrix,
    render_predevelopment_confirmation,
)


SHA = "a" * 64
MODULE = "MODULE-ORDER"
REVIEW_RANGE = "base..head"
HARD_SPEC_ID = "universal:security-protocol"


def uiux_spec() -> dict:
    return {
        "schema_version": 3,
        "document_type": "uiux-functional-spec",
        "blueprint_sha256": SHA,
        "page_contracts": [
            {
                "id": "PAGE-ORDER",
                "module_ids": [MODULE],
                **{
                    field: {"status": "confirmed", "value": [field], "evidence": ["BP"]}
                    for field in (
                        "information_architecture",
                        "work_context",
                        "layout_regions",
                        "business_states",
                        "request_states",
                        "edit_states",
                        "mode_states",
                        "permissions",
                        "feedback_recovery",
                        "keyboard_accessibility",
                        "acceptance",
                    )
                },
            }
        ],
    }


def readiness(backend_state: str = "blocked") -> dict:
    return {
        "schema_version": 3,
        "document_type": "frontend-readiness",
        "blueprint_sha256": SHA,
        "modules": [
            {
                "id": MODULE,
                "gates": [
                    {"role": "frontend", "state": "ready"},
                    {"role": "backend-dependency", "state": backend_state},
                ],
            }
        ],
        "exceptions": [],
    }


def lane_receipt(lane: str, decision: str = "changed") -> dict:
    state = "current" if lane == "anatomy" else "proposal-synced"
    output = (
        ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
        if lane == "anatomy"
        else "outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md"
    )
    source_digest = ("c" if lane == "anatomy" else "d") * 64
    receipt = {
        "schema_version": 3,
        "document_type": (
            "frontend-anatomy-sync-receipt"
            if lane == "anatomy"
            else "frontend-backend-sync-receipt"
        ),
        "blueprint_sha256": SHA,
        "task_id": "07-15-order",
        "review_range": REVIEW_RANGE,
        "lane": lane,
        "state": state,
        "decision": decision,
        "affected_stable_ids": [MODULE],
        "changed_outputs": [output] if decision == "changed" else [],
        "validations": [],
        "evidence": [],
        "blockers": [],
        "source_digest": source_digest,
    }
    if lane == "anatomy":
        anatomy_sha = "b" * 64
        revision = "repository-head"
        receipt.update({
            "anatomy_sha256": anatomy_sha,
            "repository_revision": revision,
            "validations": [
                "frontend-anatomy-body-integrity-current",
                "frontend-anatomy-source-digest-current",
                "sidecar-source-digest-current",
                "verified-snapshot-current",
            ],
            "evidence": [
                f"anatomy-sha256:{anatomy_sha}",
                f"repository-revision:{revision}",
                f"source-sha256:{source_digest}",
            ],
        })
    else:
        receipt.update({
            "compiled_hashes": {
                "contract_sha256": "e" * 64,
                "markdown_sha256": "f" * 64,
            },
            "validations": [
                "backend-source-digest-current",
                "frontend-usage-contract-reconciled",
            ],
            "evidence": [f"sha256:{source_digest}"],
        })
    return receipt


class FrontendLifecycleV3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.task_dir = self.root / ".trellis/tasks/07-15-frontend"
        self.task_dir.mkdir(parents=True)
        (self.task_dir / "task.json").write_text(
            json.dumps({"id": "07-15-order"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        spec_relative = ".trellis/spec/frontend/04-security-protocol.md"
        spec_path = self.root / spec_relative
        spec_path.parent.mkdir(parents=True)
        spec_path.write_bytes((
            PACKAGE_ROOT
            / "components/frontend-hard-spec/assets/universal/04-security-protocol.md"
        ).read_bytes())
        entry = {
            "file": spec_relative,
            "reason": f"frontend-hard-spec task match: {HARD_SPEC_ID}",
        }
        body = json.dumps(entry, ensure_ascii=False) + "\n"
        for mode in ("implement", "check"):
            (self.task_dir / f"{mode}.jsonl").write_text(body, encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        planned = self.root / "outputs/frontend/10_planned"
        baseline = self.root / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.write_json(baseline, {
            "schema_version": 2, "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-ORDER", "version": "1", "sha256": SHA},
            "semantic_model": {
                "actions": [{"id": "ACTION-ORDER-READ", "name": "Read order"}],
                "acceptances": [{"id": "ACCEPTANCE-ORDER", "given": "Order exists", "when": "User opens it", "then": "Order is shown"}],
            },
        })
        self.write_json(planned / "02_process-task-interface.yaml", {
            "schema_version": 3, "document_type": "process-task-interface-model", "blueprint_sha256": SHA,
            "tasks": [{"id": "TASK-ORDER", "module_ids": [MODULE], "page_id": "PAGE-ORDER", "action_ids": ["ACTION-ORDER-READ"], "acceptance_ids": ["ACCEPTANCE-ORDER"], "backend_capability_ids": ["CAPABILITY-ORDER-LIFECYCLE"]}],
            "pages": [{"id": "PAGE-ORDER"}],
            "scenes": [{"id": "SCENE-ORDER", "task_id": "TASK-ORDER", "page_id": "PAGE-ORDER", "acceptance_id": "ACCEPTANCE-ORDER", "given": "Order exists", "when": "User opens it", "then": "Order is shown"}],
        })
        persisted_uiux = uiux_spec()
        persisted_uiux.update({"provider_neutral": True, "acceptance_scenarios": [], "provider_overlay": {"required": False, "present": False}})
        persisted_uiux["page_contracts"][0]["action_surfaces"] = [{"action_id": "ACTION-ORDER-READ"}]
        self.write_json(planned / "08_uiux-functional-spec.yaml", persisted_uiux)
        self.write_json(planned / "05_engineering-decisions.yaml", {
            "schema_version": 3, "document_type": "engineering-decision-log", "blueprint_sha256": SHA,
            "decisions": [{"id": "DECISION-ORDER-SHELL", "status": "proposed", "decision_dimension": "visual-shell", "scope_ids": ["PAGE-ORDER"], "decision": "single-column", "reason": "test", "superseded_by": None}],
        })
        self.write_json(planned / "09_implementation-plan.yaml", {
            "schema_version": 3, "document_type": "frontend-implementation-plan", "blueprint_sha256": SHA,
            "slices": [{"id": "SLICE-ORDER", "status": "planned", "page_ids": ["PAGE-ORDER"], "goal": "Read order"}],
        })
        matrix = reconcile_matrix(self.root)
        self.responsibility_id = matrix["rows"][0]["id"]
        matrix["rows"][0]["disposition"] = {
            "kind": "backend-api", "accountable_owner": "Order API owner", "reason": "Authoritative read",
            "review_trigger": "scope-or-contract-change", "backend_capability_ids": ["CAPABILITY-ORDER-LIFECYCLE"],
            "local_rule_refs": [], "target_condition": None, "evidence_refs": ["DECISION-ORDER-RESPONSIBILITY"],
        }
        matrix = reconcile_matrix(self.root, matrix)
        (planned / "10_action-responsibility-matrix.yaml").write_bytes(truth_pretty_bytes(matrix))
        init = subprocess.run(
            [
                sys.executable, str(SOURCE_MANAGER), "--project-root", str(self.root), "--confirm", "init",
                "--contract-id", "CONTRACT-ORDER-LIFECYCLE", "--proposal-version", "1.0.0-proposal",
                "--blueprint-sha256", SHA, "--feature-id", "FEATURE-ORDER-LIFECYCLE",
                "--capability-id", "CAPABILITY-ORDER-LIFECYCLE", "--business-task-id", "TASK-ORDER",
                "--page-scene-id", "SCENE-ORDER", "--acceptance-id", "ACCEPTANCE-ORDER",
                "--operation-id", "OPERATION-ORDER-LIFECYCLE", "--summary", "Order lifecycle",
                "--operation-summary", "Read an order", "--requested-owner", "Order API owner",
                "--method", "GET", "--path", "/orders/{orderId}",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, init.returncode, init.stdout + init.stderr)
        feature_path = self.root / "outputs/handoffs/frontend-to-backend/source/FEATURE-ORDER-LIFECYCLE.yaml"
        feature = json.loads(feature_path.read_text(encoding="utf-8"))
        feature["responsibility_bindings"] = [{
            "id": "BINDING-ORDER-READ", "responsibility_id": self.responsibility_id,
            "action_id": "ACTION-ORDER-READ", "capability_id": "CAPABILITY-ORDER-LIFECYCLE",
            "operation_ids": ["OPERATION-ORDER-LIFECYCLE"],
        }]
        self.write_json(feature_path, feature)
        reconciled = subprocess.run(
            [sys.executable, str(SOURCE_MANAGER), "--project-root", str(self.root), "--confirm", "reconcile"],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, reconciled.returncode, reconciled.stdout + reconciled.stderr)
        compiled = subprocess.run(
            [
                sys.executable, str(HANDOFF_COMPILER), "--project-root", str(self.root),
                "--task-id", "07-15-order", "--review-range", REVIEW_RANGE, "--confirm",
            ],
            text=True, encoding="utf-8", capture_output=True, check=False, env=env,
        )
        self.assertEqual(0, compiled.returncode, compiled.stdout + compiled.stderr)
        confirmation = build_predevelopment_confirmation(self.root)
        (planned / "11_predevelopment-confirmation.yaml").write_bytes(truth_pretty_bytes(confirmation))
        confirmation_md = self.root / "outputs/frontend/30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md"
        confirmation_md.parent.mkdir(parents=True, exist_ok=True)
        confirmation_md.write_bytes(render_predevelopment_confirmation(confirmation))
        self.backend_contract_path = self.root / "outputs/handoffs/frontend-to-backend/contract.yaml"
        self.backend_contract = json.loads(self.backend_contract_path.read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write_json(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def authorize_parallel(self) -> dict:
        status = create_lifecycle(SHA, [MODULE])
        return authorize(
            status,
            readiness(),
            uiux_spec(),
            "USER-OWNER",
            "2026-07-15T10:00:00+08:00",
            [MODULE],
            [],
            "2026-07-17T10:00:00+08:00",
            ["blueprint changes", "backend proposal drifts"],
            "contract-first-parallel",
            self.backend_contract,
            self.root,
            self.task_dir,
            [HARD_SPEC_ID],
            "07-15-order",
        )

    def persist_lanes(self, anatomy: dict, handoff: dict) -> tuple[Path, Path]:
        anatomy_path = self.root / "outputs/frontend/20_verified/lane-receipts/anatomy/07-15-order.yaml"
        handoff_path = self.root / "outputs/handoffs/frontend-to-backend/sync-receipts/07-15-order.yaml"
        for path, document in ((anatomy_path, anatomy), (handoff_path, handoff)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        return anatomy_path, handoff_path

    def assert_authorize_blocked_by(self, gate_id: str, needle: str) -> None:
        """P3-2: authorize runs the unified content gate set; errors carry ``[gate-id]``."""
        with self.assertRaises(LifecycleError) as raised:
            self.authorize_parallel()
        payload = raised.exception.args[0]
        messages = [str(item) for item in payload] if isinstance(payload, list) else [str(payload)]
        self.assertTrue(
            any(message.startswith(f"[{gate_id}] ") and needle in message for message in messages),
            messages,
        )

    def test_authorize_blocks_on_registry_reference_integrity(self) -> None:
        self.write_json(self.root / "outputs/frontend/10_planned/data-model-registry.yaml", {
            "schema_version": 1, "document_type": "data-model-registry",
            "models": [{"id": "MODEL.ORDER.VIEW", "source_model_id": "MODEL.GHOST"}],
        })
        self.assert_authorize_blocked_by("fe.cc.registry_reference_integrity", "MODEL.GHOST")

    def test_authorize_blocks_on_gap_checklist_without_decision(self) -> None:
        self.write_json(self.root / "outputs/frontend/10_planned/frontend-gap-checklist.yaml", {
            "schema_version": 1, "document_type": "frontend-gap-checklist",
            "items": [{"id": "GAP-ORDER-EXPORT", "status": "not_filled"}],
        })
        self.assert_authorize_blocked_by("fe.cc.gap_checklist", "GAP-ORDER-EXPORT")

    def test_authorize_blocks_on_existing_truth_conflict(self) -> None:
        self.write_json(self.root / "outputs/frontend/10_planned/existing-truth/07-15-order.yaml", {
            "document_type": "existing-truth-report", "schema_version": 1,
            "task_id": "07-15-order", "overall_verdict": "CONFLICT", "effective": True,
            "mutation_permit": {"type": "CORRECTION", "status": "ACTIVE",
                                "scope": {"allowed": [], "denied": []}},
        })
        self.assert_authorize_blocked_by("fe.rgp.existing_truth", "CONFLICT")

    def test_authorize_blocks_on_stack_baseline_violation(self) -> None:
        self.write_json(self.root / "outputs/frontend/10_planned/stack-baseline.yaml", {
            "document_type": "stack-baseline", "schema_version": 1,
            "entries": [{
                "capability_id": "DATA.EDITABLE_GRID", "technology": "ag-grid",
                "owner_lane": "architect", "status": "CURRENT",
                "assumptions": ["enterprise-virtualization-available"],
                "revisit_triggers": ["licensing-unacceptable"],
            }],
        })
        source = self.root / "src/features/grid/grid-page.vue"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("import Grid from 'mastergrid'\n", encoding="utf-8")
        self.assert_authorize_blocked_by("fe.rgp.arch_compliance", "")

    def test_authorize_passes_when_opt_in_layers_absent(self) -> None:
        import frontend_gate_registry  # noqa: PLC0415

        self.assertEqual([], frontend_gate_registry.authorize_gate_errors(self.root, task_id="07-15-order"))
        authorized = self.authorize_parallel()
        self.assertEqual("implementation-authorized", authorized["tracks"]["planning"]["state"])

    def test_parallel_mode_allows_frontend_code_completion_before_backend_baseline(self) -> None:
        initial = create_lifecycle(SHA, [MODULE])
        self.assertEqual("undecided", initial["implementation_mode"])
        self.assertEqual("passed", initial["gates"]["P0"]["state"])
        self.assertEqual("absent", initial["tracks"]["anatomy"]["state"])

        authorized = self.authorize_parallel()
        self.assertEqual("implementation-authorized", authorized["tracks"]["planning"]["state"])
        self.assertEqual("in-progress", authorized["tracks"]["implementation"]["state"])
        self.assertEqual("proposal-synced", authorized["tracks"]["backend_contract"]["state"])
        self.assertEqual("absent", authorized["tracks"]["anatomy"]["state"])
        self.assertEqual(
            [HARD_SPEC_ID], authorized["implementation_authorization"]["hard_spec_context"]["semantic_ids"]
        )
        self.assertEqual("07-15-order", authorized["implementation_authorization"]["task_id"])
        self.assertEqual(
            "07-15-order", authorized["implementation_authorization"]["hard_spec_context"]["task_id"]
        )
        self.assertIn(
            f"hard-spec-id:{HARD_SPEC_ID}", authorized["gates"]["P2"]["evidence_refs"]
        )
        attestation = authorized["implementation_authorization"]["backend_proposal_attestation"]
        self.assertEqual(self.backend_contract["source_digest"], attestation["source_digest"])
        self.assertIn(
            f"backend-proposal-contract-sha256:{attestation['contract_sha256']}",
            authorized["gates"]["P2"]["evidence_refs"],
        )

        completed = mark_code_complete(
            authorized,
            "FRONTEND-AGENT",
            "2026-07-15T12:00:00+08:00",
            [MODULE],
            REVIEW_RANGE,
            ["test:order-pass"],
        )
        self.assertEqual("frontend-code-complete", completed["tracks"]["implementation"]["state"])
        self.assertEqual("passed", completed["gates"]["P3"]["state"])
        self.assertEqual(
            [REVIEW_RANGE, "test:order-pass"], completed["gates"]["P3"]["evidence_refs"]
        )
        self.assertEqual("pending", completed["gates"]["P6"]["state"])

    def test_integrated_mode_still_blocks_on_unready_backend_dependency(self) -> None:
        with self.assertRaises(LifecycleError):
            authorize(
                create_lifecycle(SHA, [MODULE]),
                readiness(),
                uiux_spec(),
                "USER-OWNER",
                "2026-07-15T10:00:00+08:00",
                [MODULE],
                [],
                "2026-07-17T10:00:00+08:00",
                ["blueprint changes"],
                "integrated",
                None,
                self.root,
                self.task_dir,
                [HARD_SPEC_ID],
                "07-15-order",
            )

    def test_authorize_without_hard_spec_skips_context_verification(self) -> None:
        authorized = authorize(
            create_lifecycle(SHA, [MODULE]),
            readiness(),
            uiux_spec(),
            "USER-OWNER",
            "2026-07-15T10:00:00+08:00",
            [MODULE],
            [],
            "2026-07-17T10:00:00+08:00",
            ["blueprint changes", "backend proposal drifts"],
            "contract-first-parallel",
            self.backend_contract,
            self.root,
            self.task_dir,
            None,
            "07-15-order",
        )
        context = authorized["implementation_authorization"]["hard_spec_context"]
        self.assertEqual([], context["semantic_ids"])
        self.assertEqual("", context["digest"])
        self.assertEqual({"implement": [], "check": []}, context["mode_semantic_ids"])
        self.assertEqual("07-15-order", context["task_id"])
        refs = authorized["gates"]["P2"]["evidence_refs"]
        self.assertFalse(any(ref.startswith("trellis-context-receipt:") for ref in refs))
        self.assertFalse(any(ref.startswith("hard-spec-id:") for ref in refs))
        contracts = json.loads(
            (
                PACKAGE_ROOT
                / "components/what-frontend-coding-should-do/references/schemas/document-contracts.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual([], validate_document("frontend-lifecycle", authorized, contracts))

    def test_v3_authorize_cannot_bypass_native_trellis_context(self) -> None:
        arguments = (
            create_lifecycle(SHA, [MODULE]),
            readiness(),
            uiux_spec(),
            "USER-OWNER",
            "2026-07-15T10:00:00+08:00",
            [MODULE],
            [],
            "2026-07-17T10:00:00+08:00",
            ["blueprint changes"],
            "contract-first-parallel",
            self.backend_contract,
        )
        with self.assertRaises(LifecycleError):
            authorize(*arguments)
        (self.task_dir / "check.jsonl").unlink()
        with self.assertRaises(LifecycleError):
            authorize(*arguments, self.root, self.task_dir, [HARD_SPEC_ID], "07-15-order")

    def test_authorize_cli_binds_verified_hard_spec_context_to_p2(self) -> None:
        inputs = self.root / "inputs"
        inputs.mkdir()
        documents = {
            "status.json": create_lifecycle(SHA, [MODULE]),
            "readiness.json": readiness(),
            "uiux.json": uiux_spec(),
        }
        for name, document in documents.items():
            (inputs / name).write_text(
                json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        command = [
            sys.executable,
            str(SCRIPT),
            "authorize",
            "--project-root",
            str(self.root),
            "--status",
            str(inputs / "status.json"),
            "--readiness",
            str(inputs / "readiness.json"),
            "--uiux",
            str(inputs / "uiux.json"),
            "--backend-contract",
            str(self.backend_contract_path),
            "--implementation-mode",
            "contract-first-parallel",
            "--actor",
            "USER-OWNER",
            "--authorized-at",
            "2026-07-15T10:00:00+08:00",
            "--module-id",
            MODULE,
            "--expires-at",
            "2026-07-17T10:00:00+08:00",
            "--invalidation-condition",
            "blueprint changes",
            "--trellis-task-dir",
            ".trellis/tasks/07-15-frontend",
            "--hard-spec-id",
            HARD_SPEC_ID,
            "--task-id",
            "07-15-order",
            "--output",
            "outputs/frontend/10_planned/00_lifecycle.yaml",
        ]
        result = subprocess.run(
            command,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        document = json.loads(result.stdout)["document"]
        context = document["implementation_authorization"]["hard_spec_context"]
        self.assertEqual([HARD_SPEC_ID], context["semantic_ids"])
        self.assertEqual("07-15-order", context["task_id"])
        forbidden = {
            "path", "file_path", "symbol", "line", "line_start", "line_end",
            "commit", "blob_hash", "file_sha256", "repository_revision", "verification_snapshot",
        }

        def nested_keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield key
                    yield from nested_keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from nested_keys(child)

        self.assertFalse(forbidden.intersection(nested_keys(document)))
        serialized = json.dumps(document, ensure_ascii=False, sort_keys=True)
        self.assertNotIn(".trellis/spec/frontend/", serialized)
        self.assertNotIn("#sha256=", serialized)
        self.assertFalse(any(".trellis/" in ref for ref in document["gates"]["P2"]["evidence_refs"]))
        contracts = json.loads(
            (
                PACKAGE_ROOT
                / "components/what-frontend-coding-should-do/references/schemas/document-contracts.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual([], validate_document("frontend-lifecycle", document, contracts))
        self.assertIn(
            f"trellis-context-receipt:sha256={context['digest']}",
            document["gates"]["P2"]["evidence_refs"],
        )

        detached = inputs / "detached-backend.json"
        detached.write_bytes(self.backend_contract_path.read_bytes())
        detached_command = list(command)
        detached_command[detached_command.index(str(self.backend_contract_path))] = str(detached)
        rejected = subprocess.run(
            detached_command,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertNotEqual(0, rejected.returncode)
        self.assertIn("canonical persisted", rejected.stdout + rejected.stderr)

    def test_p2_rejects_stale_candidate_openapi_even_when_contract_dictionary_is_unchanged(self) -> None:
        openapi = self.root / "outputs/handoffs/frontend-to-backend/candidate-openapi.yaml"
        openapi.write_bytes(openapi.read_bytes() + b" ")
        with self.assertRaises(LifecycleError) as raised:
            self.authorize_parallel()
        self.assertIn("candidate OpenAPI", str(raised.exception))

    def test_p2_rejects_unregistered_screen_blueprint_template(self) -> None:
        planned = self.root / "outputs/frontend/10_planned"
        self.write_json(planned / "page-template-registry.yaml", {
            "schema_version": 1, "document_type": "page-template-registry", "blueprint_sha256": SHA,
            "templates": [],
        })
        sb_dir = planned / "screen-blueprints"
        sb_dir.mkdir(parents=True, exist_ok=True)
        self.write_json(sb_dir / "PAGE-ORDER.yaml", {
            "schema_version": 1, "document_type": "screen-blueprint", "blueprint_sha256": SHA,
            "page": {
                "id": "PAGE-ORDER", "status": "APPROVED",
                "template": {"id": "PAGE.UNKNOWN"},
                "regions": [{"id": "REGION.PAGE_HEADER", "slots": {}}],
                "states": ["ready"], "actions": [], "api_requirements": [],
            },
        })
        with self.assertRaises(LifecycleError) as raised:
            self.authorize_parallel()
        self.assertIn("page.template.id", str(raised.exception))

    def test_p2_rejects_unconfirmed_design_baseline(self) -> None:
        planned = self.root / "outputs/frontend/10_planned"
        self.write_json(planned / "style-ownership-registry.yaml", {
            "schema_version": 1, "document_type": "style-ownership-registry",
            "blueprint_sha256": SHA, "global_entry": "src/styles/index.css",
            "layers": [{"scope": "global-reset", "owner": "src/styles"}],
            "design_baseline": {"status": "unconfirmed", "baseline_source": "TODO:confirm",
                                "source_ref": "", "confirmed_by": "", "confirmed_at": "", "notes": ""},
        })
        with self.assertRaises(LifecycleError) as raised:
            self.authorize_parallel()
        self.assertIn("设计基线未确认", str(raised.exception))

    def test_p2_accepts_confirmed_design_baseline(self) -> None:
        planned = self.root / "outputs/frontend/10_planned"
        self.write_json(planned / "style-ownership-registry.yaml", {
            "schema_version": 1, "document_type": "style-ownership-registry",
            "blueprint_sha256": SHA, "global_entry": "src/styles/index.css",
            "layers": [{"scope": "global-reset", "owner": "src/styles"}],
            "design_baseline": {"status": "confirmed", "baseline_source": "prototype-derived",
                                "source_ref": "doc/prototype.html", "confirmed_by": "test",
                                "confirmed_at": "2026-08-04T00:00:00+00:00", "notes": ""},
        })
        # Isolate the design-baseline check: the minimal registry above lacks
        # the token/style-entry fields the fe.cc.style_governance gate also checks, and
        # a prototype-derived baseline additionally demands the two prototype
        # extraction artifacts (covered by test_frontend_prototype_extraction).
        with patch("validate_frontend_delivery._cross_check_style_governance", return_value=[]), \
             patch("validate_frontend_delivery._cross_check_prototype_extraction", return_value=[]):
            authorized = self.authorize_parallel()
        self.assertEqual("implementation-authorized", authorized["tracks"]["planning"]["state"])

    def test_confirm_design_cli_marks_confirmed_and_writes_back(self) -> None:
        import manage_frontend_lifecycle as mfl  # noqa: E402
        planned = self.root / "outputs/frontend/10_planned"
        registry_path = planned / "style-ownership-registry.yaml"
        self.write_json(registry_path, {
            "schema_version": 1, "document_type": "style-ownership-registry",
            "blueprint_sha256": SHA, "global_entry": "src/styles/index.css",
            "layers": [{"scope": "global-reset", "owner": "src/styles"}],
        })
        # No design_baseline yet -> P2 rejects on design baseline (style governance
        # also errors on the minimal registry, but design-baseline is in the list).
        with self.assertRaises(LifecycleError):
            self.authorize_parallel()

        result = mfl.confirm_design_baseline(
            self.root, source="prototype-derived", actor="USER-OWNER",
            source_ref="doc/prototype.html",
        )
        self.assertEqual("confirmed", result["design_baseline"]["status"])
        self.assertEqual("prototype-derived", result["design_baseline"]["baseline_source"])

        # Write the payload back, then P2 authorize succeeds (style governance and
        # prototype extraction patched to isolate the design-baseline check).
        registry_path.write_bytes(result["payload"])
        with patch("validate_frontend_delivery._cross_check_style_governance", return_value=[]), \
             patch("validate_frontend_delivery._cross_check_prototype_extraction", return_value=[]):
            authorized = self.authorize_parallel()
        self.assertEqual("implementation-authorized", authorized["tracks"]["planning"]["state"])

    def test_closeout_requires_same_scope_anatomy_and_backend_receipts(self) -> None:
        completed = mark_code_complete(
            self.authorize_parallel(),
            "FRONTEND-AGENT",
            "2026-07-15T12:00:00+08:00",
            [MODULE],
            REVIEW_RANGE,
            ["test:order-pass"],
        )
        evidence = {
            "schema_version": 3,
            "document_type": "frontend-verification-snapshot",
            "blueprint_sha256": SHA,
            "trigger": "first-implementation",
            "review_range": REVIEW_RANGE,
            "module_results": [
                {
                    "id": MODULE,
                    "outcome": "verified",
                    "evidence": {
                        "code": ["src/order/page.tsx#OrderPage"],
                        "frontend-contract": ["src/api/orders.ts#getOrders"],
                        "test": ["test:order-pass"],
                        "runtime": ["runtime:order-smoke"],
                    },
                }
            ],
        }
        reconciled = reconcile(completed, evidence, "REVIEWER", "2026-07-15T13:00:00+08:00")

        anatomy = lane_receipt("anatomy")
        handoff = lane_receipt("backend-handoff")
        anatomy_path, handoff_path = self.persist_lanes(anatomy, handoff)
        with patch("manage_frontend_lifecycle._verify_persisted_anatomy", return_value=[]), patch(
            "manage_frontend_lifecycle._verify_persisted_backend", return_value=[]
        ):
            result = closeout(
                reconciled, "07-15-order", REVIEW_RANGE, anatomy, handoff,
                self.root, anatomy_path, handoff_path,
            )
        self.assertEqual("changed", result["receipt"]["decision"])
        self.assertEqual("frontend-maintenance-receipt", result["domain_receipt"]["document_type"])
        self.assertEqual("changed", result["domain_receipt"]["anatomy_lane"]["decision"])
        self.assertEqual("changed", result["domain_receipt"]["handoff_lane"]["decision"])
        # post_development_output checklist (log-20260730-3 #38) is encoded in the receipt.
        post_dev = result["domain_receipt"]["post_development_output"]
        self.assertEqual(
            {"added_files", "modified_files", "deleted_files", "added_components",
             "added_classes", "dependency_changes", "state_changes", "api_changes",
             "migration_status", "spec_deviations", "test_results"},
            set(post_dev),
        )
        # state_changes is derived from lifecycle tracks.
        state_tracks = {item["track"]: item["state"] for item in post_dev["state_changes"]}
        self.assertEqual("current", state_tracks.get("anatomy"))
        # api_changes is derived from the handoff lane (decision == changed).
        self.assertEqual(1, len(post_dev["api_changes"]))
        self.assertEqual("backend-handoff", post_dev["api_changes"][0]["lane"])
        self.assertEqual("changed", post_dev["api_changes"][0]["decision"])
        # Code-level items are scaffolded empty for the developer to fill.
        self.assertEqual([], post_dev["added_files"])
        self.assertEqual([], post_dev["spec_deviations"])
        self.assertEqual({}, post_dev["test_results"])
        self.assertEqual("current", result["lifecycle"]["tracks"]["anatomy"]["state"])
        self.assertEqual("proposal-synced", result["lifecycle"]["tracks"]["backend_contract"]["state"])
        self.assertEqual("passed", result["lifecycle"]["gates"]["P4"]["state"])
        self.assertEqual("passed", result["lifecycle"]["gates"]["P5"]["state"])
        self.assertEqual("blocked", result["lifecycle"]["gates"]["P6"]["state"])
        self.assertEqual("passed", result["lifecycle"]["gates"]["P7"]["state"])
        expected_basis = _closeout_basis_sha256(
            reconciled,
            "07-15-order",
            REVIEW_RANGE,
            anatomy,
            handoff,
        )
        self.assertEqual(expected_basis, result["receipt"]["closeout_basis_sha256"])
        self.assertEqual(expected_basis, result["domain_receipt"]["closeout_basis_sha256"])
        self.assertIn(
            f"closeout-basis-sha256:{expected_basis}",
            result["lifecycle"]["gates"]["P7"]["evidence_refs"],
        )

        mismatched = lane_receipt("anatomy")
        mismatched["review_range"] = "other..head"
        anatomy_path, handoff_path = self.persist_lanes(mismatched, handoff)
        blocked = closeout(
            reconciled, "07-15-order", REVIEW_RANGE, mismatched, handoff,
            self.root, anatomy_path, handoff_path,
        )
        self.assertEqual("blocked", blocked["receipt"]["decision"])
        self.assertEqual("blocked", blocked["lifecycle"]["gates"]["P7"]["state"])

        persisted_anatomy = lane_receipt("anatomy")
        anatomy_path, handoff_path = self.persist_lanes(persisted_anatomy, handoff)
        supplied_anatomy = json.loads(json.dumps(persisted_anatomy))
        supplied_anatomy["evidence"].append("forged:in-memory-only")
        with patch("manage_frontend_lifecycle._verify_persisted_anatomy", return_value=[]), patch(
            "manage_frontend_lifecycle._verify_persisted_backend", return_value=[]
        ):
            object_mismatch = closeout(
                reconciled, "07-15-order", REVIEW_RANGE, supplied_anatomy, handoff,
                self.root, anatomy_path, handoff_path,
            )
        self.assertEqual("blocked", object_mismatch["receipt"]["decision"])
        self.assertTrue(any(
            "persisted receipt 与传入对象不一致" in blocker
            for blocker in object_mismatch["receipt"]["blockers"]
        ))

        wrong_path = anatomy_path.with_name("wrong.yaml")
        wrong_path.write_bytes(anatomy_path.read_bytes())
        with patch("manage_frontend_lifecycle._verify_persisted_anatomy", return_value=[]), patch(
            "manage_frontend_lifecycle._verify_persisted_backend", return_value=[]
        ):
            path_mismatch = closeout(
                reconciled, "07-15-order", REVIEW_RANGE, persisted_anatomy, handoff,
                self.root, wrong_path, handoff_path,
            )
        self.assertEqual("blocked", path_mismatch["receipt"]["decision"])
        self.assertTrue(any(
            "receipt path 必须精确为" in blocker
            for blocker in path_mismatch["receipt"]["blockers"]
        ))

        with patch("manage_frontend_lifecycle._verify_persisted_anatomy", return_value=[]), patch(
            "manage_frontend_lifecycle._verify_persisted_backend", return_value=[]
        ):
            task_mismatch = closeout(
                reconciled, "OTHER-TASK", REVIEW_RANGE, persisted_anatomy, handoff,
                self.root, anatomy_path, handoff_path,
            )
        self.assertEqual("blocked", task_mismatch["receipt"]["decision"])
        self.assertTrue(any(
            "implementation_authorization.task_id" in blocker
            for blocker in task_mismatch["receipt"]["blockers"]
        ))

    def test_code_complete_requires_explicit_test_evidence(self) -> None:
        authorized = self.authorize_parallel()
        for evidence in ([], [""], ["not-applicable:"]):
            with self.subTest(evidence=evidence), self.assertRaises(LifecycleError):
                mark_code_complete(
                    authorized,
                    "FRONTEND-AGENT",
                    "2026-07-15T12:00:00+08:00",
                    [MODULE],
                    REVIEW_RANGE,
                    evidence,
                )
        completed = mark_code_complete(
            authorized,
            "FRONTEND-AGENT",
            "2026-07-15T12:00:00+08:00",
            [MODULE],
            REVIEW_RANGE,
            ["not-applicable:documentation-only change"],
        )
        self.assertIn(
            "not-applicable:documentation-only change",
            completed["gates"]["P3"]["evidence_refs"],
        )

    def test_forged_lane_receipts_cannot_pass_closeout(self) -> None:
        completed = mark_code_complete(
            self.authorize_parallel(),
            "FRONTEND-AGENT",
            "2026-07-15T12:00:00+08:00",
            [MODULE],
            REVIEW_RANGE,
            ["test:order-pass"],
        )
        evidence = {
            "schema_version": 3,
            "document_type": "frontend-verification-snapshot",
            "blueprint_sha256": SHA,
            "trigger": "first-implementation",
            "review_range": REVIEW_RANGE,
            "module_results": [{
                "id": MODULE,
                "outcome": "verified",
                "evidence": {
                    "code": ["src/order/page.tsx#OrderPage"],
                    "frontend-contract": ["src/api/orders.ts#getOrders"],
                    "test": ["test:order-pass"],
                    "runtime": ["runtime:order-smoke"],
                },
            }],
        }
        reconciled = reconcile(completed, evidence, "REVIEWER", "2026-07-15T13:00:00+08:00")
        mutations = [
            ("schema", "anatomy", "schema_version", 1),
            ("document", "anatomy", "document_type", "fake-receipt"),
            ("blueprint", "anatomy", "blueprint_sha256", "f" * 64),
            ("lane", "anatomy", "lane", "backend-handoff"),
            ("state", "anatomy", "state", None),
            ("source-digest", "anatomy", "source_digest", "not-a-digest"),
            ("artifact-digest", "anatomy", "anatomy_sha256", None),
            ("evidence", "anatomy", "evidence", []),
            ("malformed-evidence", "anatomy", "evidence", [{}]),
            ("validations", "anatomy", "validations", []),
            ("malformed-decision", "anatomy", "decision", {}),
            ("compiled-hashes", "backend-handoff", "compiled_hashes", {}),
            ("backend-state", "backend-handoff", "state", None),
        ]
        for label, target, field, value in mutations:
            with self.subTest(label=label):
                anatomy = lane_receipt("anatomy")
                handoff = lane_receipt("backend-handoff")
                (anatomy if target == "anatomy" else handoff)[field] = value
                anatomy_path, handoff_path = self.persist_lanes(anatomy, handoff)
                with patch("manage_frontend_lifecycle._verify_persisted_anatomy", return_value=[]), patch(
                    "manage_frontend_lifecycle._verify_persisted_backend", return_value=[]
                ):
                    result = closeout(
                        reconciled, "07-15-order", REVIEW_RANGE, anatomy, handoff,
                        self.root, anatomy_path, handoff_path,
                    )
                self.assertEqual("blocked", result["receipt"]["decision"])
                self.assertEqual("blocked", result["lifecycle"]["gates"]["P7"]["state"])

    def test_receipt_metadata_does_not_promote_business_change(self) -> None:
        completed = mark_code_complete(
            self.authorize_parallel(), "FRONTEND-AGENT", "2026-07-15T12:00:00+08:00",
            [MODULE], REVIEW_RANGE, ["test:order-pass"],
        )
        evidence = {
            "schema_version": 3,
            "document_type": "frontend-verification-snapshot",
            "blueprint_sha256": SHA,
            "trigger": "first-implementation",
            "review_range": REVIEW_RANGE,
            "module_results": [{
                "id": MODULE,
                "outcome": "verified",
                "evidence": {
                    "code": ["src/order/page.tsx#OrderPage"],
                    "frontend-contract": ["src/api/orders.ts#getOrders"],
                    "test": ["test:order-pass"],
                    "runtime": ["runtime:order-smoke"],
                },
            }],
        }
        reconciled = reconcile(completed, evidence, "REVIEWER", "2026-07-15T13:00:00+08:00")
        anatomy = lane_receipt("anatomy", "already_current")
        handoff = lane_receipt("backend-handoff", "changed")
        handoff["changed_outputs"] = [
            "outputs/handoffs/frontend-to-backend/sync-receipts/07-15-order.yaml"
        ]
        anatomy_path, handoff_path = self.persist_lanes(anatomy, handoff)
        with patch("manage_frontend_lifecycle._verify_persisted_anatomy", return_value=[]), patch(
            "manage_frontend_lifecycle._verify_persisted_backend", return_value=[]
        ):
            result = closeout(
                reconciled, "07-15-order", REVIEW_RANGE, anatomy, handoff,
                self.root, anatomy_path, handoff_path,
            )
        self.assertEqual("already_current", result["receipt"]["decision"])
        self.assertEqual([], result["receipt"]["changed_outputs"])
        self.assertEqual(handoff["changed_outputs"], result["receipt"]["metadata_outputs"])

    def test_non_closeout_dry_run_reports_would_change(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = "outputs/frontend/10_planned/00_lifecycle.yaml"
            command = [
                sys.executable,
                str(SCRIPT),
                "init",
                "--project-root",
                str(root),
                "--blueprint-sha256",
                SHA,
                "--scope-id",
                MODULE,
                "--output",
                output,
            ]
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            dry = subprocess.run(command, text=True, encoding="utf-8", capture_output=True, env=env, check=False)
            self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
            report = json.loads(dry.stdout)
            self.assertFalse(report["changed"])
            self.assertTrue(report["would_change"])
            self.assertFalse((root / output).exists())

            confirmed = subprocess.run(
                [*command, "--confirm"], text=True, encoding="utf-8", capture_output=True, env=env, check=False
            )
            self.assertEqual(0, confirmed.returncode, confirmed.stdout + confirmed.stderr)
            current = subprocess.run(command, text=True, encoding="utf-8", capture_output=True, env=env, check=False)
            self.assertFalse(json.loads(current.stdout)["would_change"])

    def test_adoption_can_reconcile_existing_code_without_fake_authorization(self) -> None:
        evidence = {
            "schema_version": 3,
            "document_type": "frontend-verification-snapshot",
            "blueprint_sha256": SHA,
            "task_id": "07-15-order",
            "trigger": "adoption",
            "review_range": REVIEW_RANGE,
            "module_results": [
                {
                    "id": MODULE,
                    "outcome": "verified",
                    "evidence": {
                        "code": ["src/order/page.tsx#OrderPage"],
                        "frontend-contract": ["src/api/orders.ts#getOrders"],
                        "test": ["test:order-pass"],
                        "runtime": ["runtime:order-smoke"],
                    },
                }
            ],
        }
        reconciled = reconcile(
            create_lifecycle(SHA, [MODULE]),
            evidence,
            "ADOPTION-REVIEWER",
            "2026-07-15T13:00:00+08:00",
        )
        self.assertEqual("verified", reconciled["tracks"]["implementation"]["state"])
        self.assertEqual("reconciling", reconciled["tracks"]["anatomy"]["state"])


if __name__ == "__main__":
    unittest.main()
