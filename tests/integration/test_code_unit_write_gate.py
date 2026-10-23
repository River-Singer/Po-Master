"""Integration tests for the PR-7b Code Mutation Permit write-gate.

Scenario coverage (PRD chapter 8 / chapter 0), all through the REAL generated
frontend-write-gate.py subprocess (the hook text comes from
install_spec_enforcement.WRITE_GATE_HOOK_INJECTION, never a hand copy):

- backward compatibility (PRD 12.3): with NO code-unit-registry.yaml the hook
  output for a source write is byte-identical to the pre-PR-7b hook (the gate
  is inserted before the allowlist but returns None on every missing
  precondition, so the byte stream is unchanged). The allow bytes are pinned.
- unregistered source stays ungated: a registry exists but the target path is
  covered by NO unit boundary -> allow (File-level truth is an L6 projection,
  not a Governed Code Unit).
- frozen default-deny: a frozen unit covering the target with NO ACTIVE permit
  (or an ACTIVE permit that does not list it) -> bilingual deny naming the
  unit. Frozen units never fail open.
- permit scope containment: an ACTIVE Code Mutation Permit arms ordinary
  units; a covered unit outside scope.allowed_units -> deny; inside -> allow.
- advisory-until-armed: a covered STANDARD unit with NO permit at all falls
  through to allow (binding a permit is what arms ordinary units).
- fail posture (P3-10, owner ruling O9): an adopted but unparseable registry
  denies writes to outputs/** and protected source roots (fail-closed); a
  stale or missing active task still fails OPEN (allow).
- DEPRECATED-layer tiered enforcement is opt-in: only when
  architecture-constraints.dependency_enforcement == "by_layer_status" does an
  edit that imports from a DEPRECATED layer get blocked (import / export-from /
  require / dynamic-import specifiers only -- a layer name inside a comment is
  allowed); with the switch absent the same write is allowed.
- Bash (P3-10): the hook parses a Bash command's write targets and judges each
  like an Edit/Write target; a Bash write into outputs/** needs P2.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
INSTALLER = PACKAGE_ROOT / "scripts/install_spec_enforcement.py"

# The hook's allow output is identical pre/post PR-7b (the gate returns None
# without a registry, so control reaches the same _allow() call). Pinned to
# catch any regression in the fail-open byte stream (PRD 12.3).
PINNED_ALLOW_BYTES = (
    b'{"hookSpecificOutput": {"hookEventName": "PreToolUse", '
    b'"permissionDecision": "allow"}}\n'
)

ORDER_UNIT = {
    "unit_id": "ORDER-FLOW",
    "name": "order flow domain store",
    "responsibility": "order list fetching and export orchestration",
    "owner": "frontend",
    "public_contract": ["CONTROL.ORDER_EXPORT"],
    "dependencies": {"units": [], "layers": ["features/order"]},
    "consumers": [],
    "source_paths": ["src/features/order/**"],
    "tests_paths": ["tests/order"],
    "change_policy": "standard",
    "status": "CURRENT",
}

LEGACY_UNIT = {
    "unit_id": "LEGACY-CORE",
    "name": "legacy core slice",
    "responsibility": "legacy order core kept for reference",
    "owner": "frontend",
    "public_contract": [],
    "dependencies": {"units": [], "layers": []},
    "consumers": [],
    "source_paths": ["src/features/legacy/**"],
    "tests_paths": [],
    "change_policy": "frozen",
    "policy_ref": "ACR-2026-001",
    "status": "CURRENT",
}


def _load_installer():
    spec = importlib.util.spec_from_file_location(
        "pomaster_install_spec_enforcement", INSTALLER
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _CodeUnitProject:
    """A consumer project with the generated write-gate hook installed and the
    planner gate PASSING, so only the code-unit gate can deny a source write."""

    TASK_DIR_NAME = "fe-task"

    def __init__(self, stale: bool = False, no_task: bool = False) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        installer = _load_installer()
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        self.hook = hooks / "frontend-write-gate.py"
        self.hook.write_text(installer.WRITE_GATE_HOOK_INJECTION, encoding="utf-8")
        (self.root / ".git").mkdir()
        common = self.root / ".trellis" / "scripts" / "common"
        common.mkdir(parents=True)
        (common / "__init__.py").write_text("", encoding="utf-8")
        task_dir = self.root / ".trellis" / "tasks" / self.TASK_DIR_NAME
        task_dir.mkdir(parents=True)
        if no_task:
            task_path, stale_flag = None, False
        else:
            task_path, stale_flag = self.TASK_DIR_NAME, stale
        (common / "active_task.py").write_text(
            "class _R:\n"
            "    def __init__(self, task_path, stale):\n"
            "        self.task_path = task_path; self.stale = stale\n"
            "def resolve_active_task(root, input_data, platform=None):\n"
            f"    return _R({task_path!r}, {stale_flag!r})\n",
            encoding="utf-8",
        )
        self.task_dir = task_dir
        self.planned = self.root / "outputs" / "frontend" / "10_planned"
        self.planned.mkdir(parents=True)
        self._write_passing_planner_gate()

    def cleanup(self) -> None:
        self.tmp.cleanup()

    # -- fixtures -------------------------------------------------------------

    def _write_passing_planner_gate(self) -> None:
        (self.task_dir / "task.json").write_text(
            json.dumps({
                "spec_binding": {"protocols": ["master:x-protocol"]},
                "frontend_planner": {"gate_status": "passed", "stage": "P2"},
            }),
            encoding="utf-8",
        )
        (self.planned / "00_lifecycle.yaml").write_text(
            json.dumps({"gates": {"P2": {"state": "passed"}}}), encoding="utf-8"
        )
        for name, body in (
            ("component-selection-register.yaml", {"component_selections": []}),
            ("architecture-constraints.yaml", {"layers": []}),
            ("state-ownership-matrix.yaml", {"states": []}),
            ("vendor-adapter-registry.yaml", {"libraries": []}),
            ("api-error-mapping.yaml",
             {"mappings": [{"error_code": "GENERIC_500", "ui_state": "error"}]}),
            ("mock-contract.yaml",
             {"scenarios": [{"endpoint": "/api/example", "scenario_id": "success",
                             "contract_version": "v1", "status": "active"}]}),
            ("formatter-registry.yaml",
             {"formatters": [{"category": "money", "policy_id": "money-formatter"}]}),
            ("component-registry.yaml",
             {"components": [{"capability_id": "CONTROL.BUTTON", "name_zh": "按钮",
                              "category": "control"}]}),
            ("pattern-registry.yaml",
             {"patterns": [{"id": "PATTERN.FILTER_BAR", "name_zh": "筛选栏",
                            "composes": ["CONTROL.BUTTON"]}]}),
            ("style-ownership-registry.yaml",
             {"global_entry": "src/styles/index.css",
              "layers": [{"scope": "global-reset", "owner": "src/styles"}],
              "design_baseline": {"status": "confirmed", "baseline_source": "manual",
                                  "source_ref": "", "confirmed_by": "test",
                                  "confirmed_at": "2026-08-04T00:00:00+00:00",
                                  "notes": ""}}),
            ("application-shell-registry.yaml",
             {"shell_name": "master-shell",
              "slots": [{"id": "SHELL.MAIN_CONTENT", "layout": "full",
                         "owner": "AppLayout"}]}),
            ("page-template-registry.yaml",
             {"templates": [{"id": "PAGE.DETAIL", "name_zh": "详情页",
                             "regions": ["REGION.PAGE_HEADER"]}]}),
            ("page-anatomy-registry.yaml",
             {"slots": [{"id": "PAGE_SLOT.TITLE", "name_zh": "标题"}]}),
            ("action-placement-registry.yaml",
             {"actions": [{"id": "ACTION.BACK",
                           "default_slot": "PAGE_SLOT.BACK_NAVIGATION"}]}),
            ("navigation-transition-registry.yaml", {"transitions": []}),
            ("api-requirement-registry.yaml",
             {"requirements": [{"id": "API_REQ.EXAMPLE.GET", "type": "query",
                                "status": "PROPOSED",
                                "source": {"page": "PAGE.EXAMPLE"}}]}),
        ):
            (self.planned / name).write_text(json.dumps(body), encoding="utf-8")

    def write_registry(self, units, raw: str | None = None) -> None:
        path = self.planned / "code-unit-registry.yaml"
        if raw is not None:
            path.write_text(raw, encoding="utf-8")
            return
        path.write_text(
            json.dumps({"document_type": "code-unit-registry", "schema_version": 1,
                        "units": units}, ensure_ascii=False),
            encoding="utf-8",
        )

    def write_architecture(self, extra) -> None:
        document = {
            "document_type": "architecture-constraints", "schema_version": 1,
            "architecture_name": "FSD",
            "layers": [
                {"layer": "features/order", "responsibility": "order slices",
                 "public_api": "@/features/order", "status": "ACTIVE"},
                {"layer": "features/legacy", "responsibility": "legacy slices",
                 "public_api": "@/features/legacy", "status": "DEPRECATED"},
            ],
        }
        document.update(extra)
        (self.planned / "architecture-constraints.yaml").write_text(
            json.dumps(document, ensure_ascii=False), encoding="utf-8"
        )

    def write_code_permit(self, allowed_units, status: str = "ACTIVE") -> None:
        report_dir = self.planned / "existing-truth"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / f"{self.TASK_DIR_NAME}.yaml").write_text(
            json.dumps({
                "document_type": "existing-truth-report", "schema_version": 1,
                "task_id": self.TASK_DIR_NAME, "effective": True,
                "overall_verdict": "GAP",
                "mutation_permit": {"type": "LIMITED",
                                    "scope": {"allowed": [], "denied": []}},
                "code_mutation_permit": {
                    "id": f"CMP-{self.TASK_DIR_NAME}", "type": "code_mutation",
                    "holder": "frontend", "reason": "scoped by chain",
                    "bound_to": self.TASK_DIR_NAME,
                    "scope": {"allowed_units": allowed_units, "denied_paths": []},
                    "granted_by": "change-localization:auto",
                    "expires_when": f"task-closeout:{self.TASK_DIR_NAME}",
                    "status": status,
                },
            }, ensure_ascii=False),
            encoding="utf-8",
        )

    # -- hook driver ----------------------------------------------------------

    def run_hook(self, file_path: Path | None, new_string: str | None = None,
                 command: str | None = None) -> bytes:
        if command is not None:
            tool_name, tool_input = "Bash", {"command": command}
        else:
            tool_name, tool_input = "Edit", {"file_path": str(file_path)}
        if new_string is not None:
            tool_input["new_string"] = new_string
        payload = json.dumps({
            "tool_name": tool_name, "tool_input": tool_input, "cwd": str(self.root),
        })
        completed = subprocess.run(
            [sys.executable, str(self.hook)],
            input=payload.encode("utf-8"), capture_output=True, timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(
                f"hook exited {completed.returncode}: {completed.stderr.decode('utf-8', 'replace')}"
            )
        return completed.stdout


def _decision(out: bytes) -> str:
    return json.loads(out.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"]


def _reason(out: bytes) -> str:
    return json.loads(out.decode("utf-8"))["hookSpecificOutput"].get(
        "permissionDecisionReason", ""
    )


def _normalize(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


class CodeUnitGateBackwardCompatTests(unittest.TestCase):
    """PRD 12.3: no registry -> hook bytes identical to the pre-PR-7b hook."""

    def setUp(self) -> None:
        self.project = _CodeUnitProject()
        self.addCleanup(self.project.cleanup)
        self.target = self.project.root / "src" / "features" / "order" / "export.ts"

    def test_no_registry_source_write_allow_bytes_unchanged(self) -> None:
        out = self.project.run_hook(self.target)
        self.assertEqual("allow", _decision(out))
        self.assertEqual(_normalize(PINNED_ALLOW_BYTES), _normalize(out), out)

    def test_registry_without_covering_unit_still_allows(self) -> None:
        # Registry exists but no unit boundary covers the target: unregistered
        # source stays ungated (File-level truth is an L6 projection).
        self.project.write_registry([
            dict(LEGACY_UNIT),  # covers src/features/legacy/** only
        ])
        out = self.project.run_hook(self.target)
        self.assertEqual("allow", _decision(out))
        self.assertEqual(_normalize(PINNED_ALLOW_BYTES), _normalize(out), out)


class CodeUnitGateFrozenTests(unittest.TestCase):
    """Frozen Governed Code Units default-deny; only an in-scope ACTIVE permit
    lifts the denial."""

    def setUp(self) -> None:
        self.project = _CodeUnitProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_registry([
            dict(ORDER_UNIT, change_policy="frozen", policy_ref="ACR-2026-001"),
        ])
        self.target = self.project.root / "src" / "features" / "order" / "export.ts"

    def test_frozen_unit_without_permit_denied(self) -> None:
        out = self.project.run_hook(self.target)
        self.assertEqual("deny", _decision(out))
        reason = _reason(out)
        self.assertIn("ORDER-FLOW", reason)
        self.assertIn("冻结", reason)
        self.assertIn("Frozen", reason)

    def test_frozen_unit_with_permit_not_listing_it_denied(self) -> None:
        self.project.write_code_permit(allowed_units=["SOME-OTHER-UNIT"])
        out = self.project.run_hook(self.target)
        self.assertEqual("deny", _decision(out))
        self.assertIn("冻结", _reason(out))

    def test_frozen_unit_with_active_permit_in_scope_allowed(self) -> None:
        self.project.write_code_permit(allowed_units=["ORDER-FLOW"])
        out = self.project.run_hook(self.target)
        self.assertEqual("allow", _decision(out))


class CodeUnitGateScopeTests(unittest.TestCase):
    """An ACTIVE Code Mutation Permit arms ordinary units and constrains the
    write to its scope.allowed_units."""

    def setUp(self) -> None:
        self.project = _CodeUnitProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_registry([dict(ORDER_UNIT)])  # standard policy
        self.target = self.project.root / "src" / "features" / "order" / "export.ts"

    def test_standard_unit_no_permit_falls_through_to_allow(self) -> None:
        # Advisory-until-armed: no permit bound -> ordinary units are NOT gated.
        out = self.project.run_hook(self.target)
        self.assertEqual("allow", _decision(out))

    def test_active_permit_outside_scope_denied(self) -> None:
        self.project.write_code_permit(allowed_units=["AUTH-SESSION"])
        out = self.project.run_hook(self.target)
        self.assertEqual("deny", _decision(out))
        reason = _reason(out)
        self.assertIn("ORDER-FLOW", reason)
        self.assertIn("allowed_units", reason)
        self.assertIn("analyze_change_localization", reason)

    def test_active_permit_in_scope_allowed(self) -> None:
        self.project.write_code_permit(allowed_units=["ORDER-FLOW"])
        out = self.project.run_hook(self.target)
        self.assertEqual("allow", _decision(out))

    def test_non_active_permit_does_not_arm_scope(self) -> None:
        # A non-ACTIVE permit is inert for ordinary units (advisory posture).
        self.project.write_code_permit(allowed_units=["AUTH-SESSION"], status="EXPIRED")
        out = self.project.run_hook(self.target)
        self.assertEqual("allow", _decision(out))


class CodeUnitGateFailOpenTests(unittest.TestCase):
    """Every missing precondition fails OPEN so the hook never wedges dev."""

    def setUp(self) -> None:
        self.target_rel = Path("src") / "features" / "order" / "export.ts"

    def test_unparseable_registry_fails_closed_on_protected_source(self) -> None:
        """P3-10 / owner ruling O9 (ratchet exception): a judge that cannot read an adopted
        governance input refuses targets under outputs/** or a protected source root
        (src/) and stays fail-open elsewhere."""
        project = _CodeUnitProject()
        self.addCleanup(project.cleanup)
        project.write_registry([], raw="{not: [valid yaml")
        out = project.run_hook(project.root / self.target_rel)
        self.assertEqual("deny", _decision(out))
        self.assertIn("fail-closed", _reason(out))
        elsewhere = project.run_hook(project.root / "tools" / "script.ts")
        self.assertEqual("allow", _decision(elsewhere))

    def test_stale_active_task_fails_open(self) -> None:
        project = _CodeUnitProject(stale=True)
        self.addCleanup(project.cleanup)
        project.write_registry([dict(ORDER_UNIT, change_policy="frozen",
                                     policy_ref="ACR-2026-001")])
        out = project.run_hook(project.root / self.target_rel)
        self.assertEqual("allow", _decision(out))

    def test_no_active_task_fails_open(self) -> None:
        project = _CodeUnitProject(no_task=True)
        self.addCleanup(project.cleanup)
        project.write_registry([dict(ORDER_UNIT, change_policy="frozen",
                                     policy_ref="ACR-2026-001")])
        out = project.run_hook(project.root / self.target_rel)
        self.assertEqual("allow", _decision(out))


class CodeUnitGateDeprecatedLayerTests(unittest.TestCase):
    """DEPRECATED-layer new-reference blocking is strictly opt-in via
    architecture-constraints.dependency_enforcement == "by_layer_status"."""

    def setUp(self) -> None:
        self.project = _CodeUnitProject()
        self.addCleanup(self.project.cleanup)
        self.project.write_registry([dict(ORDER_UNIT)])
        self.project.write_code_permit(allowed_units=["ORDER-FLOW"])
        self.target = self.project.root / "src" / "features" / "order" / "export.ts"
        self.deprecated_ref = "import { x } from '@/features/legacy'"

    def test_deprecated_reference_allowed_without_opt_in(self) -> None:
        self.project.write_architecture({})  # no dependency_enforcement switch
        out = self.project.run_hook(self.target, new_string=self.deprecated_ref)
        self.assertEqual("allow", _decision(out))

    def test_deprecated_reference_denied_when_opted_in(self) -> None:
        self.project.write_architecture({"dependency_enforcement": "by_layer_status"})
        out = self.project.run_hook(self.target, new_string=self.deprecated_ref)
        self.assertEqual("deny", _decision(out))
        reason = _reason(out)
        self.assertIn("features/legacy", reason)
        self.assertIn("DEPRECATED", reason)

    def test_deprecated_name_in_comment_allowed(self) -> None:
        """P3-10 (PM-GATE-06): a layer name in a comment is not a reference (false positive fixed)."""
        self.project.write_architecture({"dependency_enforcement": "by_layer_status"})
        out = self.project.run_hook(
            self.target, new_string="// features/legacy is being retired\nexport const a = 1",
        )
        self.assertEqual("allow", _decision(out))

    def test_deprecated_relative_import_denied(self) -> None:
        """P3-10 (PM-GATE-06): a relative import into the layer directory is a reference (miss fixed)."""
        self.project.write_architecture({"dependency_enforcement": "by_layer_status"})
        out = self.project.run_hook(self.target, new_string="import { x } from '../legacy/api'")
        self.assertEqual("deny", _decision(out))
        self.assertIn("features/legacy", _reason(out))

    def test_unrelated_edit_allowed_when_opted_in(self) -> None:
        self.project.write_architecture({"dependency_enforcement": "by_layer_status"})
        out = self.project.run_hook(self.target, new_string="export const a = 1")
        self.assertEqual("allow", _decision(out))



class BashWriteGateTests(unittest.TestCase):
    """P3-10 (PM-GATE-05): Bash writes are judged like Edit/Write targets."""

    def setUp(self) -> None:
        self.project = _CodeUnitProject()
        self.addCleanup(self.project.cleanup)

    def _noop_report(self) -> None:
        report_dir = self.project.planned / "existing-truth"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / f"{self.project.TASK_DIR_NAME}.yaml").write_text(json.dumps({
            "document_type": "existing-truth-report", "schema_version": 1,
            "task_id": self.project.TASK_DIR_NAME, "effective": True, "overall_verdict": "SATISFIED",
            "mutation_permit": {"type": "NONE", "status": "ACTIVE", "scope": {"allowed": [], "denied": []}},
        }), encoding="utf-8")

    def test_bash_redirect_into_outputs_denied(self) -> None:
        self._noop_report()
        out = self.project.run_hook(None, command="echo '{}' > outputs/frontend/10_planned/new-registry.yaml")
        self.assertEqual("deny", _decision(out))
        self.assertIn("NO-OP", _reason(out))
        for command in (
            "cat draft.yaml | tee -a outputs/frontend/10_planned/x.yaml",
            "sed -i 's/a/b/' outputs/frontend/10_planned/x.yaml",
            "cp draft.yaml outputs/frontend/10_planned/x.yaml",
            "Set-Content -Path outputs/frontend/10_planned/x.yaml -Value x",
        ):
            with self.subTest(command=command):
                self.assertEqual("deny", _decision(self.project.run_hook(None, command=command)))

    def test_bash_without_write_targets_allowed(self) -> None:
        self._noop_report()
        for command in ("ls outputs/frontend", "cat outputs/frontend/10_planned/x.yaml", "echo hi > /dev/null"):
            with self.subTest(command=command):
                self.assertEqual("allow", _decision(self.project.run_hook(None, command=command)))

    def test_bash_write_into_frozen_unit_denied(self) -> None:
        self.project.write_registry([dict(LEGACY_UNIT)])
        out = self.project.run_hook(None, command="echo 'export {}' > src/features/legacy/core.ts")
        self.assertEqual("deny", _decision(out))
        self.assertIn("LEGACY-CORE", _reason(out))


if __name__ == "__main__":
    unittest.main()
