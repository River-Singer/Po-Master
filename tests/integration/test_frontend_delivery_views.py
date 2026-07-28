from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts/render_frontend_delivery_views.py"
ANATOMY_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/legacy/scripts/compile_frontend_anatomy_v2.py"
SHA = "a" * 64


class FrontendDeliveryViewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        input_dir = self.root / "outputs/frontend/00_input"
        working = self.root / "outputs/frontend/10_working"
        input_dir.mkdir(parents=True)
        working.mkdir(parents=True)
        self.write(input_dir / "blueprint-baseline.yaml", {"schema_version": 2, "document_type": "blueprint-baseline", "blueprint": {"id": "BP-DEMO", "version": "1", "sha256": SHA}, "scope_ids": ["MODULE-DEMO"]})
        documents = {
            "00_working-status.yaml": {"schema_version": 2, "document_type": "working-status", "blueprint_sha256": SHA, "profile_confirmation": {"state": "recommended", "recommended_profile": "light", "selected_profile": "light"}, "compile_authorized": False},
            "01_frontend-domain-projection.yaml": {"projections": [{"id": "DOMAIN-DEMO", "name": "示例领域"}]},
            "02_process-task-interface-model.yaml": {"processes": [], "tasks": [], "pages": [{"id": "PAGE-DEMO", "name": "示例页"}], "states": [], "scenes": []},
            "03_technical-assessment.yaml": {"assessments": []},
            "04_bp-feedback-register.yaml": {"questions": []},
            "05_engineering-decision-log.yaml": {"decisions": []},
            "06_traceability-impact-graph.yaml": {"nodes": [], "edges": []},
            "07_frontend-readiness-audit.yaml": {"modules": [{"id": "MODULE-DEMO", "gates": []}], "exceptions": []},
            "08_uiux-functional-spec.yaml": {"schema_version": 2, "document_type": "uiux-functional-spec", "blueprint_sha256": SHA, "page_contracts": [{"id": "PAGE-DEMO", "information_architecture": {"status": "gap", "value": None, "gap_reason": "待确认"}}], "acceptance_scenarios": [{"id": "ACCEPT-PAGE-DEMO", "page_id": "PAGE-DEMO", "status": "gap", "scenarios": []}], "provider_overlay": {"required": False, "present": False}},
        }
        for name, value in documents.items():
            self.write(working / name, value)

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run([sys.executable, str(SCRIPT), "--project-root", str(self.root), *args], text=True, encoding="utf-8", errors="replace", capture_output=True, check=False, env=env)

    def anatomy_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run([sys.executable, str(ANATOMY_SCRIPT), "--project-root", str(self.root), *args], text=True, encoding="utf-8", errors="replace", capture_output=True, check=False, env=env)

    def test_recommend_does_not_write_and_unconfirmed_render_fails(self) -> None:
        result = self.cli("--recommend")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual("light", json.loads(result.stdout)["recommended_profile"])
        self.assertFalse((self.root / "outputs/frontend/20_delivery").exists())
        blocked = self.cli("--render", "--apply")
        self.assertEqual(1, blocked.returncode)
        self.assertIn("禁止编译", blocked.stdout)

    def test_confirm_then_render_full_seven_generated_views(self) -> None:
        missing_reason = self.cli("--confirm-profile", "full", "--confirmed-by", "USER-1", "--confirmed-at", "2026-07-15T12:00:00+08:00", "--apply")
        self.assertEqual(1, missing_reason.returncode)
        confirmed = self.cli("--confirm-profile", "full", "--confirmed-by", "USER-1", "--confirmed-at", "2026-07-15T12:00:00+08:00", "--override-reason", "需要角色独立审阅", "--apply")
        self.assertEqual(0, confirmed.returncode, confirmed.stdout + confirmed.stderr)
        rendered = self.cli("--render", "--apply")
        self.assertEqual(0, rendered.returncode, rendered.stdout + rendered.stderr)
        files = sorted((self.root / "outputs/frontend/20_delivery").glob("*.md"))
        self.assertEqual(7, len(files))
        first_bytes = {path.name: path.read_bytes() for path in files}
        rerendered = self.cli("--render", "--apply")
        self.assertEqual(0, rerendered.returncode, rerendered.stdout + rerendered.stderr)
        self.assertEqual(first_bytes, {path.name: path.read_bytes() for path in files})
        uiux = (self.root / "outputs/frontend/20_delivery/02_uiux-spec.md").read_text(encoding="utf-8")
        engineering = (self.root / "outputs/frontend/20_delivery/03_frontend-engineering-spec.md").read_text(encoding="utf-8")
        self.assertIn("POMASTER-GENERATED", uiux)
        self.assertIn("gap/proposed", uiux)
        self.assertIn("frontend-hard-spec", engineering)
        self.assertIn("不复制代码规范、目录规范", engineering)

    def test_dry_run_and_direct_edit_protection(self) -> None:
        self.cli("--confirm-profile", "light", "--confirmed-by", "USER-1", "--confirmed-at", "2026-07-15T12:00:00+08:00", "--apply")
        dry = self.cli("--render")
        self.assertEqual(0, dry.returncode)
        self.assertFalse((self.root / "outputs/frontend/20_delivery").exists())
        target = self.root / "outputs/frontend/20_delivery/00_delivery-index.md"
        target.parent.mkdir(parents=True)
        target.write_text("人工内容\n", encoding="utf-8")
        refused = self.cli("--render", "--apply")
        self.assertEqual(1, refused.returncode)
        self.assertIn("拒绝覆盖非生成文件", refused.stdout)
        self.assertEqual("人工内容\n", target.read_text(encoding="utf-8"))

    def test_three_profiles_switch_cleanly_and_compile_anatomy_from_current_physical_views(self) -> None:
        confirmed = self.cli("--confirm-profile", "full", "--confirmed-by", "USER-1", "--confirmed-at", "2026-07-15T12:00:00+08:00", "--override-reason", "完整审计", "--apply")
        self.assertEqual(0, confirmed.returncode, confirmed.stdout + confirmed.stderr)
        self.assertEqual(0, self.cli("--render", "--apply").returncode)
        self.assertEqual(0, self.anatomy_cli("--apply").returncode)
        anatomy = self.root / "outputs/FRONTEND-ANATOMY.md"
        full_digest = next(line for line in anatomy.read_text(encoding="utf-8").splitlines() if "Source-Digest" in line)

        self.assertEqual(0, self.cli("--confirm-profile", "light", "--confirmed-by", "USER-1", "--confirmed-at", "2026-07-15T12:10:00+08:00", "--apply").returncode)
        stale_conflict = self.root / "outputs/frontend/20_delivery/02_uiux-spec.md"
        generated_before = stale_conflict.read_text(encoding="utf-8")
        stale_conflict.write_text("human-owned conflict\n", encoding="utf-8")
        refused = self.cli("--render", "--apply")
        self.assertEqual(1, refused.returncode)
        self.assertIn("profile 冲突文件", refused.stdout)
        self.assertEqual(7, len(list((self.root / "outputs/frontend/20_delivery").glob("*.md"))))
        stale_conflict.write_text(generated_before, encoding="utf-8")
        self.assertEqual(0, self.cli("--render", "--apply").returncode)
        root_files = {path.name for path in (self.root / "outputs/frontend/20_delivery").glob("*.md")}
        self.assertEqual({"00_delivery-index.md", "01_frontend-product-anatomy.md", "03_frontend-engineering-spec.md", "06_technical-feedback-and-readiness.md"}, root_files)
        self.assertEqual(0, self.anatomy_cli("--apply").returncode)
        light_digest = next(line for line in anatomy.read_text(encoding="utf-8").splitlines() if "Source-Digest" in line)
        self.assertNotEqual(full_digest, light_digest)

        self.assertEqual(0, self.cli("--confirm-profile", "multi-module", "--confirmed-by", "USER-1", "--confirmed-at", "2026-07-15T12:20:00+08:00", "--override-reason", "模块化交付", "--apply").returncode)
        self.assertEqual(0, self.cli("--render", "--apply").returncode)
        delivery = self.root / "outputs/frontend/20_delivery"
        self.assertEqual({"00_delivery-index.md"}, {path.name for path in delivery.glob("*.md")})
        self.assertEqual(6, len(list((delivery / "shared").glob("*.md"))))
        self.assertEqual(6, len(list((delivery / "modules/MODULE-DEMO").glob("*.md"))))
        self.assertEqual(0, self.anatomy_cli("--apply").returncode)
        multi_digest = next(line for line in anatomy.read_text(encoding="utf-8").splitlines() if "Source-Digest" in line)
        self.assertNotEqual(light_digest, multi_digest)
        for chapter in range(14):
            self.assertIn(f"## {chapter}.", anatomy.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
