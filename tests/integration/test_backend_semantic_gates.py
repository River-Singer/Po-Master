from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
BACKEND_SCRIPT_ROOT = (
    PACKAGE_ROOT / "components" / "what-backend-coding-should-do" / "scripts"
)
COMPILER_SCRIPT_PATH = BACKEND_SCRIPT_ROOT / "compile_backend_verified_artifacts.py"
GATE_SCRIPT_PATH = BACKEND_SCRIPT_ROOT / "evaluate_backend_gates.py"

sys.dont_write_bytecode = True
sys.path.insert(0, str(BACKEND_SCRIPT_ROOT))

import compile_backend_verified_artifacts as compiler  # noqa: E402
import evaluate_backend_gates as gate_eval  # noqa: E402
import manage_backend_lifecycle as lifecycle  # noqa: E402
import manage_backend_outputs as backend_outputs  # noqa: E402


class BackendSemanticGatesTests(unittest.TestCase):
    def make_project(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        project = Path(temporary.name) / "project"
        project.mkdir()
        return temporary, project

    def run_compiler_cli(
        self, project: Path, *, confirm: bool = False
    ) -> subprocess.CompletedProcess[str]:
        cmd = [
            sys.executable,
            os.fspath(COMPILER_SCRIPT_PATH),
            "--project-root",
            os.fspath(project),
        ]
        if confirm:
            cmd.append("--confirm")
        return subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def run_gate_cli(self, project: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, os.fspath(GATE_SCRIPT_PATH), "--project-root", os.fspath(project)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def fake_governance_runner(self, *_args: object, **_kwargs: object) -> dict[str, object]:
        return {
            "ok": True,
            "blocked": False,
            "changed": False,
            "dry_run": True,
            "provider": "backend-hard-spec",
            "provider_tree_sha256": "a" * 64,
            "changed_protocol_files": [],
        }

    def _fill_b0_b2(self, project: Path) -> None:
        backend_outputs.initialize_outputs(project, confirm=True)

        bp_path = project / "outputs/backend/00_input/bp-baseline-reference.md"
        bp_text = bp_path.read_text(encoding="utf-8")
        bp_path.write_text(
            bp_text.replace("SHA-256：待填写", f"SHA-256：{'c' * 64}").replace(
                "baseline ID/版本：待填写", "baseline ID/版本：bp-1"
            ),
            encoding="utf-8",
            newline="\n",
        )

        planned_root = project / "outputs/backend/10_planned"
        for path in sorted(planned_root.rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            if "- 状态：planned" not in text:
                continue
            path.write_text(
                text.rstrip() + "\n\n本文件已完成计划内容。\n",
                encoding="utf-8",
                newline="\n",
            )

        lifecycle_path = project / "outputs/backend/10_planned/00-lifecycle.md"
        lifecycle_text = lifecycle_path.read_text(encoding="utf-8")
        lifecycle_path.write_text(
            lifecycle_text.replace(
                "| B2 实施授权 | 待填写 | 用户授权且 hard-spec 已注入 | 待填写 |",
                "| B2 实施授权 | 已授权 | 用户授权且 hard-spec 已注入 | 任务已授权 |",
            ).replace("Trellis task：待填写", "Trellis task：task-1"),
            encoding="utf-8",
            newline="\n",
        )

    def _write_verified(
        self, project: Path, name: str, body: str, status: str = "verified"
    ) -> None:
        path = project / f"outputs/backend/20_verified/{name}"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = f"# {name}\n\n- 状态：{status}\n{body}\n\n本文件内容已完成核验。\n"
        path.write_text(text, encoding="utf-8", newline="\n")

    def _evidence_file(self, project: Path, relative: str) -> Path:
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("evidence", encoding="utf-8", newline="\n")
        return path

    def test_b3_b7_blocked_after_init(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        report = gate_eval.evaluate_backend_gates(project)

        self.assertIn("B3", report["blocked_gates"])
        self.assertIn("B4", report["blocked_gates"])
        self.assertIn("B5", report["blocked_gates"])
        self.assertIn("B6", report["blocked_gates"])
        self.assertIn("B7", report["blocked_gates"])
        self.assertIn("B0", report["passed_gates"])
        self.assertIn("B1", report["passed_gates"])
        self.assertIn("B2", report["passed_gates"])

    def test_b3_blocked_without_repository_code_evidence(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        self._write_verified(
            project,
            "02-code-anatomy.md",
            "- verification snapshot：snap\n",
            status="verified",
        )
        self._write_verified(
            project,
            "01-architecture-implementation-map.md",
            "- verification snapshot：snap\n\n| 计划决策 ID | 真实模块 | 构建产物 | 部署单元 | 运行证据 | 结论 | Drift ID |\n|---|---|---|---|---|---|---|\n| ARCH-1 | mod | artifact | unit | run | matched | D1 |\n",
            status="verified",
        )

        report = gate_eval.evaluate_backend_gates(project)

        b3 = next(g for g in report["gates"] if g["id"] == "B3")
        self.assertEqual("blocked", b3["state"])
        self.assertTrue(
            any("evidence_path[repository-code]" in b for b in b3["blockers"]),
            b3["blockers"],
        )
        self.assertIn("B4", report["blocked_gates"])

    def test_b4_blocked_without_api_contract_reference(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        self._write_verified(
            project,
            "03-api-implementation-map.md",
            "- verification snapshot：snap\n- evidence_path[api-contract]: src/api.yaml\n",
            status="verified",
        )
        self._evidence_file(project, "src/api.yaml")

        report = gate_eval.evaluate_backend_gates(project)

        b4 = next(g for g in report["gates"] if g["id"] == "B4")
        self.assertEqual("blocked", b4["state"])
        self.assertTrue(
            any("06-api-contract-plan.md" in b for b in b4["blockers"]),
            b4["blockers"],
        )

    def test_b5_blocked_without_migration_schema_evidence(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        self._write_verified(
            project,
            "04-database-implementation-map.md",
            "- verification snapshot：snap\n- planned schema 引用：`outputs/backend/10_planned/07-database-schema-plan.md`\n",
            status="verified",
        )

        report = gate_eval.evaluate_backend_gates(project)

        b5 = next(g for g in report["gates"] if g["id"] == "B5")
        self.assertEqual("blocked", b5["state"])
        self.assertTrue(
            any("evidence_path[migration-schema]" in b for b in b5["blockers"]),
            b5["blockers"],
        )

    def test_b6_blocked_without_tests_evidence(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        self._write_verified(
            project,
            "05-runtime-deployment-map.md",
            "- verification snapshot：snap\n- evidence_path[runtime-deployment]: src/deploy.yaml\n",
            status="verified",
        )
        self._write_verified(
            project,
            "06-test-evidence.md",
            "- verification snapshot：snap\n",
            status="verified",
        )
        self._evidence_file(project, "src/deploy.yaml")

        report = gate_eval.evaluate_backend_gates(project)

        b6 = next(g for g in report["gates"] if g["id"] == "B6")
        self.assertEqual("blocked", b6["state"])
        self.assertTrue(
            any("evidence_path[tests]" in b for b in b6["blockers"]),
            b6["blockers"],
        )

    def _code_file(self, project: Path, relative: str, text: str) -> None:
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    API_TABLE = (
        "\n| Method | Path | Controller/symbol | 权限 | Request/Response | 错误码 | 幂等/分页 | 兼容 | OpenAPI 坐标/hash | 测试证据 |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        "| GET | /api/orders/{id} | `src/api/order_controller.py#get_order` | order:read | OrderDTO | ORDER_404 | 否 | 兼容 | contracts/openapi.yaml | tests/test_orders.py |\n"
    )
    DB_TABLE = (
        "\n## Migration 与数据修复\n\n"
        "| Migration 路径/hash | 应用结果 | Rollback/Roll-forward | 数据修复 | 测试/运行证据 | 结论 |\n"
        "|---|---|---|---|---|---|\n"
        "| `db/migrations/V001__orders.sql` | applied | roll-forward | 无 | it | matched |\n"
    )
    TEST_TABLE = (
        "\n| 测试层 | 命令/报告项目相对路径 | 环境/数据 | 时间 | 结果 | 覆盖的计划/验收 ID |\n"
        "|---|---|---|---|---|---|\n"
        "| API/契约 | `tests/test_orders.py::test_get_order` | ci | 2026-08-01 | passed | API-1 |\n"
    )

    def _real_coordinates(self, project: Path) -> None:
        self._code_file(
            project, "src/api/order_controller.py",
            "@router.get('/api/orders/{id}')\ndef get_order(id):\n    return {}\n",
        )
        self._code_file(project, "db/migrations/V001__orders.sql", "CREATE TABLE orders (id bigint);\n")
        self._code_file(project, "tests/test_orders.py", "def test_get_order():\n    assert True\n")

    def _make_b3_b6_ready(self, project: Path) -> None:
        self._real_coordinates(project)
        self._evidence_file(project, "src/code.py")
        self._evidence_file(project, "src/migration.sql")
        self._evidence_file(project, "src/api.yaml")
        self._evidence_file(project, "src/tests.py")
        self._evidence_file(project, "src/deploy.yaml")

        self._write_verified(
            project,
            "00-verification-snapshot.md",
            "- Trellis task：task-1\n"
            "- review range：base..head\n"
            "- repository revision：rev-1\n"
            "- BP baseline：bp-1\n"
            "- 验证时间：2026-08-01\n"
            "- evidence_path[repository-code]: src/code.py\n"
            "- evidence_path[migration-schema]: src/migration.sql\n"
            "- evidence_path[api-contract]: src/api.yaml\n"
            "- evidence_path[tests]: src/tests.py\n"
            "- evidence_path[runtime-deployment]: src/deploy.yaml\n",
            status="verified",
        )
        self._write_verified(
            project,
            "02-code-anatomy.md",
            "- verification snapshot：snap\n- evidence_path[repository-code]: src/code.py\n",
            status="verified",
        )
        self._write_verified(
            project,
            "01-architecture-implementation-map.md",
            "- verification snapshot：snap\n"
            "- evidence_path: src/code.py\n"
            "\n| 计划决策 ID | 真实模块 | 构建产物 | 部署单元 | 运行证据 | 结论 | Drift ID |\n"
            "|---|---|---|---|---|---|---|\n| ARCH-1 | mod | artifact | unit | run | matched | D1 |\n",
            status="verified",
        )
        self._write_verified(
            project,
            "03-api-implementation-map.md",
            "- verification snapshot：snap\n- planned API 契约引用：`outputs/backend/10_planned/06-api-contract-plan.md`\n- evidence_path[api-contract]: src/api.yaml\n"
            + self.API_TABLE,
            status="verified",
        )
        self._write_verified(
            project,
            "04-database-implementation-map.md",
            "- verification snapshot：snap\n- planned schema 引用：`outputs/backend/10_planned/07-database-schema-plan.md`\n- evidence_path[migration-schema]: src/migration.sql\n"
            + self.DB_TABLE,
            status="verified",
        )
        self._write_verified(
            project,
            "05-runtime-deployment-map.md",
            "- verification snapshot：snap\n- evidence_path[runtime-deployment]: src/deploy.yaml\n",
            status="verified",
        )
        self._write_verified(
            project,
            "06-test-evidence.md",
            "- verification snapshot：snap\n- evidence_path[tests]: src/tests.py\n" + self.TEST_TABLE,
            status="verified",
        )
        self._write_verified(
            project,
            "07-drift-register.md",
            "- verification snapshot：snap\n"
            "- evidence_path: src/code.py\n"
            "\n| Drift ID | 计划引用 | 实际证据 | 风险级别 | 影响 | 处置 | Owner | 截止/复审 | 状态 |\n"
            "|---|---|---|---|---|---|---|---|---|\n| D1 | plan | evidence | 低 | none | accepted | owner | 2026-12-31 | closed |\n",
            status="verified",
        )

    def test_b3_b6_pass_but_b7_blocked_by_anatomy_not_current(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._make_b3_b6_ready(project)

        report = gate_eval.evaluate_backend_gates(project)

        for gate_id in ("B3", "B4", "B5", "B6"):
            gate = next(g for g in report["gates"] if g["id"] == gate_id)
            self.assertEqual("passed", gate["state"], gate["blockers"])
        b7 = next(g for g in report["gates"] if g["id"] == "B7")
        self.assertEqual("blocked", b7["state"])
        self.assertTrue(
            any("Anatomy" in b for b in b7["blockers"]),
            b7["blockers"],
        )

    def test_b7_passes_when_anatomy_is_current(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._make_b3_b6_ready(project)

        receipt_dir = project / "outputs/backend/20_verified/receipts"
        receipt_dir.mkdir(parents=True, exist_ok=True)
        receipt = receipt_dir / "task-1.verified.md"
        receipt.write_text(
            "# 后端维护验证收据\n\n"
            "- 状态：verified\n"
            "- Trellis task：task-1\n"
            "- review range：base..head\n"
            "- repository revision：rev-1\n"
            "- BP baseline：bp-1\n"
            "- verified source digest：`" + "0" * 64 + "`\n"
            "- 结论：当前任务范围的后端实现证据已通过生命周期核对。\n",
            encoding="utf-8",
            newline="\n",
        )

        from backend_guide_contract import compile_guide

        compile_guide(project, "anatomy", confirm=True)

        report = gate_eval.evaluate_backend_gates(project)

        b7 = next(g for g in report["gates"] if g["id"] == "B7")
        self.assertEqual("passed", b7["state"], b7["blockers"])
        self.assertTrue(report["ok"], report["semantic_blockers"])

    # --- P3-8 (PM-BE-06): minimal content scan of the verified maps ---------

    def _ready_project(self) -> Path:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._make_b3_b6_ready(project)
        return project

    def _gate(self, project: Path, gate_id: str) -> dict:
        report = gate_eval.evaluate_backend_gates(project)
        return next(g for g in report["gates"] if g["id"] == gate_id)

    def _replace_in(self, project: Path, name: str, old: str, new: str) -> None:
        path = project / f"outputs/backend/20_verified/{name}"
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    def test_real_coordinates_pass_b3_to_b6(self) -> None:
        project = self._ready_project()
        for gate_id in ("B3", "B4", "B5", "B6"):
            gate = self._gate(project, gate_id)
            self.assertEqual("passed", gate["state"], gate["blockers"])

    def test_b3_rejects_template_literal(self) -> None:
        project = self._ready_project()
        self._replace_in(project, "01-architecture-implementation-map.md", "| matched | D1 |", "| matched/drifted | D1 |")
        b3 = self._gate(project, "B3")
        self.assertEqual("blocked", b3["state"])
        self.assertTrue(any("matched/drifted" in b and "模板" in b for b in b3["blockers"]), b3["blockers"])

    def test_b4_blocks_missing_route_file(self) -> None:
        project = self._ready_project()
        (project / "src/api/order_controller.py").unlink()
        b4 = self._gate(project, "B4")
        self.assertEqual("blocked", b4["state"])
        self.assertTrue(any("src/api/order_controller.py" in b and "不存在" in b for b in b4["blockers"]), b4["blockers"])

    def test_b4_blocks_route_literal_absent(self) -> None:
        project = self._ready_project()
        self._code_file(project, "src/api/order_controller.py", "def get_order(id):\n    return {}\n")
        b4 = self._gate(project, "B4")
        self.assertEqual("blocked", b4["state"])
        self.assertTrue(any("orders" in b and "路由" in b for b in b4["blockers"]), b4["blockers"])

    def test_b4_blocks_planned_operation_without_map_row(self) -> None:
        project = self._ready_project()
        plan = project / "outputs/backend/10_planned/06-api-contract-plan.md"
        text = plan.read_text(encoding="utf-8")
        text = text.replace(
            "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
            "| GET | /api/orders/{orderId} | order:read | id | OrderDTO | ORDER_404 | 否 | 否 | 兼容 | contracts/openapi.yaml |\n"
            "| POST | /api/orders | order:write | body | OrderDTO | ORDER_409 | 是 | 否 | 兼容 | contracts/openapi.yaml |",
        )
        plan.write_text(text, encoding="utf-8", newline="\n")
        b4 = self._gate(project, "B4")
        self.assertEqual("blocked", b4["state"])
        missing = [b for b in b4["blockers"] if "06-api-contract-plan" in b and "POST /api/orders" in b]
        self.assertTrue(missing, b4["blockers"])
        # GET /api/orders/{orderId} matches the map's GET /api/orders/{id}: parameter names do not matter.
        self.assertFalse(any("GET /api/orders" in b for b in b4["blockers"]), b4["blockers"])

    def test_b5_blocks_missing_migration(self) -> None:
        project = self._ready_project()
        (project / "db/migrations/V001__orders.sql").unlink()
        b5 = self._gate(project, "B5")
        self.assertEqual("blocked", b5["state"])
        self.assertTrue(any("db/migrations/V001__orders.sql" in b for b in b5["blockers"]), b5["blockers"])

    def test_b6_blocks_absent_test_case(self) -> None:
        project = self._ready_project()
        self._code_file(project, "tests/test_orders.py", "def test_something_else():\n    assert True\n")
        b6 = self._gate(project, "B6")
        self.assertEqual("blocked", b6["state"])
        self.assertTrue(any("test_get_order" in b for b in b6["blockers"]), b6["blockers"])

    def test_b6_blocks_missing_test_file(self) -> None:
        project = self._ready_project()
        (project / "tests/test_orders.py").unlink()
        b6 = self._gate(project, "B6")
        self.assertEqual("blocked", b6["state"])
        self.assertTrue(any("tests/test_orders.py" in b and "不存在" in b for b in b6["blockers"]), b6["blockers"])

    def test_coordinate_outside_project_is_blocked(self) -> None:
        project = self._ready_project()
        self._replace_in(
            project, "03-api-implementation-map.md",
            "`src/api/order_controller.py#get_order`", "`../outside/order_controller.py#get_order`",
        )
        b4 = self._gate(project, "B4")
        self.assertEqual("blocked", b4["state"])
        self.assertTrue(any("越界" in b for b in b4["blockers"]), b4["blockers"])

    def test_backend_rejudge_gates_registered(self) -> None:
        registry = gate_eval.BACKEND_REJUDGE_GATES
        self.assertIsNotNone(registry)
        self.assertEqual(
            ["be.b3.conclusions", "be.b4.api-coordinates", "be.b5.migrations", "be.b6.test-evidence"],
            sorted(registry.ids("be.")),
        )

    def test_compiler_does_not_take_plan_version_as_repository_revision(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        lifecycle_path = project / "outputs/backend/10_planned/00-lifecycle.md"
        text = lifecycle_path.read_text(encoding="utf-8")
        self.assertIn("计划版本：待填写", text)
        lifecycle_path.write_text(text.replace("计划版本：待填写", "计划版本：plan-v3"), encoding="utf-8", newline="\n")
        snapshot = compiler._generate_snapshot(project)
        self.assertIn("- repository revision：待填写", snapshot)
        self.assertNotIn("plan-v3", snapshot)

    # --- P3-9 (PM-BE-04, coarse mode): B0 follows the BP publish chain ----

    OLD_BP = "1" * 64
    NEW_BP = "2" * 64

    def _publish_bp(self, project: Path, *, chain: tuple[str, ...] = (OLD_BP, NEW_BP)) -> None:
        root = project / "outputs/bp/30_publish"
        (root / "maintenance-events").mkdir(parents=True, exist_ok=True)
        (root / "bp-blueprint.yaml").write_text(json.dumps({
            "blueprint": {"id": "BP-ORDER", "version": str(len(chain)), "sha256": chain[-1]},
            "semantic_model": {
                "actions": [{"id": "ACTION-ORDER-READ", "name": "Read order"}],
                "acceptances": [{"id": "ACCEPTANCE-ORDER-SHOWN", "then": "Order is shown"}],
            },
        }), encoding="utf-8")
        previous = None
        for index, sha in enumerate(chain, start=1):
            event_id = f"bp-event-{index}"
            (root / "maintenance-events" / f"{event_id}.yaml").write_text(json.dumps({
                "event_id": event_id, "previous_event_id": previous,
                "after": {"guide_source_sha256": sha},
            }), encoding="utf-8")
            previous = event_id
        (root / "bp-maintenance-receipt.yaml").write_text(
            json.dumps({"latest_event_id": previous}), encoding="utf-8"
        )

    def _declare_bp(self, project: Path, sha: str, consumed: str | None = None) -> None:
        path = project / "outputs/backend/00_input/bp-baseline-reference.md"
        text = path.read_text(encoding="utf-8")
        text = lifecycle.re.sub(r"SHA-256：[0-9a-f]{64}", f"SHA-256：{sha}", text)
        if consumed is not None:
            text = text.replace("- 消费 BP ID：待填写", f"- 消费 BP ID：{consumed}")
        path.write_text(text, encoding="utf-8", newline="\n")

    def _plan_mentions(self, project: Path, text: str) -> None:
        path = project / "outputs/backend/10_planned/06-api-contract-plan.md"
        path.write_text(path.read_text(encoding="utf-8") + f"\n{text}\n", encoding="utf-8", newline="\n")

    def _b0(self, project: Path) -> dict:
        report = gate_eval.evaluate_backend_gates(project)
        return next(g for g in report["gates"] if g["id"] == "B0")

    def test_b0_without_bp_files_keeps_hex_rule(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        b0 = self._b0(project)
        self.assertEqual("passed", b0["state"], b0["blockers"])
        self.assertEqual("UNVERIFIABLE", b0["bp_binding"]["verdict"])

    def test_b0_passes_when_declared_sha_is_current(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._publish_bp(project)
        self._declare_bp(project, self.NEW_BP)
        b0 = self._b0(project)
        self.assertEqual("passed", b0["state"], b0["blockers"])
        self.assertEqual("CURRENT", b0["bp_binding"]["verdict"])

    def test_b0_blocks_with_affected_ids(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._publish_bp(project)
        self._declare_bp(project, self.OLD_BP)
        self._plan_mentions(project, "GET /orders/{id} 实现 ACTION-ORDER-READ。")
        b0 = self._b0(project)
        self.assertEqual("blocked", b0["state"])
        binding = b0["bp_binding"]
        self.assertEqual("AFFECTED", binding["verdict"])
        self.assertEqual(["ACTION-ORDER-READ"], binding["affected_ids"])
        self.assertEqual(self.NEW_BP, binding["current_sha"])
        self.assertTrue(any("ACTION-ORDER-READ" in b and self.NEW_BP in b for b in b0["blockers"]), b0["blockers"])

    def test_declared_consumed_ids_count_as_consumed(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._publish_bp(project)
        self._declare_bp(project, self.OLD_BP, consumed="ACCEPTANCE-ORDER-SHOWN")
        b0 = self._b0(project)
        self.assertEqual("blocked", b0["state"])
        self.assertEqual(["ACCEPTANCE-ORDER-SHOWN"], b0["bp_binding"]["affected_ids"])

    def test_b0_passes_provenance_advance_on_unrelated_bp_change(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._publish_bp(project)
        self._declare_bp(project, self.OLD_BP)
        b0 = self._b0(project)
        self.assertEqual("passed", b0["state"], b0["blockers"])
        self.assertEqual("UNAFFECTED", b0["bp_binding"]["verdict"])
        self.assertTrue(any("provenance-advance" in item for item in b0["advisories"]), b0["advisories"])

    def test_b0_undecidable_when_sha_not_in_chain(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self._publish_bp(project)
        self._declare_bp(project, "3" * 64)
        b0 = self._b0(project)
        self.assertEqual("blocked", b0["state"])
        self.assertEqual("UNDECIDABLE", b0["bp_binding"]["verdict"])
        self.assertTrue(any("事件链" in b for b in b0["blockers"]), b0["blockers"])

    def test_compiler_dry_run_does_not_write(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        result = self.run_compiler_cli(project)

        self.assertEqual(0, result.returncode, result.stderr)
        parsed = json.loads(result.stdout)
        self.assertTrue(parsed["dry_run"])
        self.assertEqual(8, len(parsed["plan"]))
        for entry in parsed["plan"]:
            self.assertIn(entry["action"], ("create", "refresh"))
        self.assertFalse((project / "outputs/backend/20_verified").exists())

    def test_compiler_confirm_generates_expected_cross_references(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        arch_path = project / "outputs/backend/10_planned/01-architecture-decision.md"
        arch_text = arch_path.read_text(encoding="utf-8")
        arch_path.write_text(
            arch_text.replace("决策 ID：ARCH-待填写", "决策 ID：ARCH-001"),
            encoding="utf-8",
            newline="\n",
        )
        api_path = project / "outputs/backend/10_planned/06-api-contract-plan.md"
        api_text = api_path.read_text(encoding="utf-8")
        api_path.write_text(
            api_text.replace(
                "| 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |",
                "| GET | /users | public | id | list | 400 | yes | no | openapi.yaml | snap |",
            ),
            encoding="utf-8",
            newline="\n",
        )

        result = self.run_compiler_cli(project, confirm=True)

        self.assertEqual(0, result.returncode, result.stderr)
        parsed = json.loads(result.stdout)
        self.assertFalse(parsed["dry_run"])
        self.assertEqual(8, len(parsed["written"]))

        arch_map = project / "outputs/backend/20_verified/01-architecture-implementation-map.md"
        self.assertIn("ARCH-001", arch_map.read_text(encoding="utf-8"))
        api_map = project / "outputs/backend/20_verified/03-api-implementation-map.md"
        api_map_text = api_map.read_text(encoding="utf-8")
        self.assertIn("GET", api_map_text)
        self.assertIn("/users", api_map_text)
        self.assertIn("06-api-contract-plan.md", api_map_text)

        for name in compiler.VERIFIED_FILES:
            text = (project / f"outputs/backend/20_verified/{name}").read_text(encoding="utf-8")
            self.assertIn("- 状态：unverified", text)

    def test_compiler_does_not_overwrite_existing_substantive_content(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        existing = project / "outputs/backend/20_verified/03-api-implementation-map.md"
        existing.parent.mkdir(parents=True, exist_ok=True)
        existing.write_text(
            "# API 实现核对\n\n- 状态：verified\n- verification snapshot：snap\n\n已有内容。\n",
            encoding="utf-8",
            newline="\n",
        )

        result = self.run_compiler_cli(project, confirm=True)

        self.assertEqual(0, result.returncode, result.stderr)
        parsed = json.loads(result.stdout)
        self.assertIn("03-api-implementation-map.md", parsed["skipped"])
        self.assertIn("已有内容。", existing.read_text(encoding="utf-8"))

    def test_compiler_confirm_does_not_make_gates_pass(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)
        self.run_compiler_cli(project, confirm=True)

        report = gate_eval.evaluate_backend_gates(project)

        self.assertFalse(report["ok"])
        self.assertIn("B3", report["blocked_gates"])
        self.assertIn("B4", report["blocked_gates"])
        self.assertIn("B5", report["blocked_gates"])
        self.assertIn("B6", report["blocked_gates"])
        self.assertIn("B7", report["blocked_gates"])

    def test_closeout_blocked_by_b3_b7(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self._fill_b0_b2(project)

        with self.assertRaisesRegex(lifecycle.BackendLifecycleError, "B3-B7"):
            lifecycle.execute_backend_command(
                project,
                "closeout",
                "task-1",
                "base..head",
                governance_runner=self.fake_governance_runner,
            )


if __name__ == "__main__":
    unittest.main()
