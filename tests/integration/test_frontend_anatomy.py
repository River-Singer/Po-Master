from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
COMPONENT = PACKAGE_ROOT / "components/what-frontend-coding-should-do"
SCRIPTS = COMPONENT / "scripts"


class FrontendAnatomySmokeTests(unittest.TestCase):
    def run_script(self, name: str, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / name), *args],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
        self.assertEqual(expect, result.returncode, result.stdout + result.stderr)
        return result

    def make_project(self, root: Path) -> Path:
        project = root / "enterprise-web"
        source = project / "src"
        source.mkdir(parents=True)
        (project / "package.json").write_text(
            json.dumps({"packageManager": "npm@10", "scripts": {"dev": "vite", "test": "vitest"}, "dependencies": {"react": "19", "vite": "7"}}),
            encoding="utf-8",
        )
        (source / "orders.tsx").write_text(
            "export const OrdersPage = () => null;\nconst route = { path: '/orders' };\napi.get('/api/orders');\n",
            encoding="utf-8",
        )
        (source / "orders.test.ts").write_text("export const ordersSmoke = true;\n", encoding="utf-8")
        return project

    def test_frontend_to_backend_handoff_template_contract(self) -> None:
        template = COMPONENT / "assets/frontend-to-backend"
        expected = {
            "index.yaml",
            "feature/backend-handoff.md",
            "feature/field-mapping.yaml",
            "feature/confirmations.yaml",
            "feature/integration-scenarios.yaml",
        }
        actual = {
            path.relative_to(template).as_posix()
            for path in template.rglob("*")
            if path.is_file()
        }
        self.assertEqual(expected, actual)
        for relative in sorted(expected):
            path = template / relative
            if path.suffix == ".yaml":
                self.assertIsInstance(json.loads(path.read_text(encoding="utf-8")), dict)

    def test_first_generation_incremental_change_idempotence_and_failure_guards(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            candidate = project / "candidate.json"
            self.run_script(
                "scan_frontend_facts.py", "--project-root", str(project), "--output", str(candidate), "--verified-at", "2026-07-14"
            )
            self.run_script("update_anatomy_sources.py", "--project-root", str(project), "--init", "--confirm")
            self.run_script(
                "update_anatomy_sources.py", "--project-root", str(project), "--patch", str(candidate), "--confirm"
            )
            self.run_script("render_frontend_anatomy.py", "--project-root", str(project))
            self.run_script("validate_frontend_anatomy.py", "--project-root", str(project), "--check-generated")
            manual = project / "outputs/FRONTEND-ANATOMY.md"
            original = manual.read_bytes()
            mtime = manual.stat().st_mtime_ns
            self.run_script("render_frontend_anatomy.py", "--project-root", str(project))
            self.assertEqual(mtime, manual.stat().st_mtime_ns)

            route_map = json.loads((project / "outputs/frontend-anatomy/route-map.yaml").read_text(encoding="utf-8"))
            old_route_id = route_map["routes"][0]["id"]
            changed_patch = project / "changed.json"
            changed_patch.write_text(
                json.dumps(
                    {
                        "remove_ids": {"route-map.yaml": [old_route_id]},
                        "files": {
                            "route-map.yaml": {
                                "routes": [
                                    {
                                        "id": "ROUTE-ORDERS-V2",
                                        "status": "current",
                                        "confidence": "inferred",
                                        "sources": ["SRC-REPO-SCAN"],
                                        "last_verified_at": "2026-07-14",
                                        "route": "/orders-v2",
                                        "page": "Orders",
                                        "entry": "src/orders.tsx",
                                        "role_ids": [],
                                        "feature_ids": [],
                                        "code_ids": [],
                                    }
                                ]
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            self.run_script(
                "update_anatomy_sources.py", "--project-root", str(project), "--patch", str(changed_patch), "--confirm"
            )
            self.run_script("render_frontend_anatomy.py", "--project-root", str(project))
            self.assertIn("/orders-v2", manual.read_text(encoding="utf-8"))
            self.assertNotIn("| /orders |", manual.read_text(encoding="utf-8"))

            bad_patch = project / "bad.json"
            bad_patch.write_text(
                json.dumps({"files": {"narratives/product-overview.md": "client_secret=abcdefghijklmnopq"}}),
                encoding="utf-8",
            )
            sidecar_before = (project / "outputs/frontend-anatomy/narratives/product-overview.md").read_bytes()
            manual_before = manual.read_bytes()
            self.run_script(
                "update_anatomy_sources.py", "--project-root", str(project), "--patch", str(bad_patch), "--confirm", expect=1
            )
            self.assertEqual(sidecar_before, (project / "outputs/frontend-anatomy/narratives/product-overview.md").read_bytes())
            self.assertEqual(manual_before, manual.read_bytes())

            manual.write_bytes(manual.read_bytes().replace(b"## 1.", b"## edited 1.", 1))
            self.run_script("validate_frontend_anatomy.py", "--project-root", str(project), "--check-generated", expect=1)
            self.assertNotEqual(original, manual.read_bytes())


if __name__ == "__main__":
    unittest.main()
