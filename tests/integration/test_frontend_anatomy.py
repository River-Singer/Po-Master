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
CHINESE_CHAPTERS = (
    "## 0. 文档快照与可信边界",
    "## 1. 产品概览",
    "## 2. 五分钟导航与本地启动",
    "## 3. 应用外壳、导航与路由",
    "## 4. 角色、权限与可见性",
    "## 5. 功能目录与解剖",
    "## 6. 前端共享能力",
    "## 7. 数据、状态与事件流",
    "## 8. 接口与外部依赖",
    "## 9. 代码库地图",
    "## 10. 测试、质量与可观测性入口",
    "## 11. 构建、发布与运行时诊断",
    "## 12. 变更影响与维护状态",
    "## 13. 附录与可追溯性",
)
OLD_ENGLISH_FIXED_TEXT = (
    "Document snapshot and trust boundary",
    "Product overview",
    "Five-minute navigation and local startup",
    "Application shell, navigation, and routes",
    "Roles, permissions, and visibility",
    "Feature catalog and anatomy",
    "Shared frontend capabilities",
    "Data, state, and event flows",
    "APIs and external dependencies",
    "Codebase map",
    "Tests, quality, and observability entry points",
    "Build, release, and runtime diagnostics",
    "Change impact and maintenance state",
    "Appendix and traceability",
    "No confirmed entries.",
    "No feature anatomy has been confirmed.",
    "State legend:",
    "Highest current risks",
    "Editable source:",
    "DO NOT EDIT",
)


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
            "README.md",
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
        handoff = (template / "feature/backend-handoff.md").read_text(encoding="utf-8")
        self.assertIn("# 前端到后端交接", handoff)
        self.assertIn("迁移兼容", handoff)
        self.assertEqual(
            "legacy-migration-only",
            json.loads((template / "index.yaml").read_text(encoding="utf-8"))["lifecycle"],
        )
        self.assertIn("## 权威边界与阻塞项", handoff)
        self.assertNotIn("# Frontend-to-backend handoff", handoff)
        self.assertNotIn("## Business context", handoff)

        anatomy_template = COMPONENT / "legacy/assets/v1-anatomy"
        index = json.loads((anatomy_template / "index.yaml").read_text(encoding="utf-8"))
        product = json.loads((anatomy_template / "product.yaml").read_text(encoding="utf-8"))
        narrative = (anatomy_template / "narratives/product-overview.md").read_text(encoding="utf-8")
        self.assertEqual("前端产品解剖手册", index["document"]["title"])
        self.assertEqual("待确认产品", product["product"]["name"])
        self.assertEqual("gap", product["meta"]["status"])
        self.assertEqual("unverified", product["meta"]["confidence"])
        self.assertIn("产品说明尚未确认", narrative)
        self.assertNotIn("The product narrative has not yet been confirmed", narrative)

    def test_first_generation_incremental_change_idempotence_and_failure_guards(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            candidate_relative = "outputs/frontend/10_working/v1-scan-candidate.json"
            candidate = project / candidate_relative
            self.run_script(
                "scan_frontend_facts.py", "--project-root", str(project), "--output", candidate_relative, "--verified-at", "2026-07-14"
            )
            self.run_script("update_anatomy_sources.py", "--project-root", str(project), "--init", "--confirm")
            self.run_script(
                "update_anatomy_sources.py", "--project-root", str(project), "--patch", str(candidate), "--confirm"
            )
            display_patch = project / "display-labels.json"
            display_patch.write_text(
                json.dumps(
                    {
                        "files": {
                            "latest-verification.yaml": {"status": "source-reviewed-with-gaps"},
                            "sources.yaml": {
                                "sources": [
                                    {
                                        "id": "SRC-APPROVED-INPUT",
                                        "type": "product-requirements",
                                        "ref": "doc/prd.md",
                                        "authority": "approved-input",
                                        "version": None,
                                        "sha256": None,
                                        "last_verified_at": None,
                                    }
                                ]
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            self.run_script(
                "update_anatomy_sources.py",
                "--project-root",
                str(project),
                "--patch",
                str(display_patch),
                "--confirm",
            )
            self.run_script("render_frontend_anatomy.py", "--project-root", str(project))
            self.run_script("validate_frontend_anatomy.py", "--project-root", str(project), "--check-generated")
            manual = project / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
            self.assertFalse((project / "outputs/FRONTEND-ANATOMY.md").exists())
            rendered = manual.read_text(encoding="utf-8")
            for chapter in CHINESE_CHAPTERS:
                self.assertIn(chapter, rendered)
            for old_text in OLD_ENGLISH_FIXED_TEXT:
                self.assertNotIn(old_text, rendered)
            self.assertIn("<!-- 由 PoMaster what-frontend-coding-should-do 生成；请勿编辑 -->", rendered)
            self.assertIn("<!-- Source-Digest:", rendered)
            self.assertIn("<!-- Body-SHA256:", rendered)
            self.assertIn("<!-- BODY -->", rendered)
            self.assertIn("| 项目 | 内容 |", rendered)
            self.assertIn("| 标识 | 路由 | 页面 | 入口 | 角色 | 功能 | 状态与证据 |", rendered)
            self.assertIn("**缺口** · 未验证 · 来源：SRC-INITIAL · 验证时间：未验证；负责人：TODO_CONFIRM", rendered)
            self.assertIn("尚无已确认的功能解剖；这是一个明确的交接缺口。", rendered)
            self.assertIn("| 验证状态 | 已审查来源但仍有缺口 |", rendered)
            self.assertIn("| SRC-APPROVED-INPUT | 产品需求 | doc/prd.md | 已批准输入 |", rendered)
            self.assertIn("| SRC-INITIAL | 初始化 | outputs/frontend-anatomy | 推断 |", rendered)
            self.assertIn("| SRC-REPO-SCAN | 仓库扫描 | . | 已观察 |", rendered)
            self.assertIn("权威方：已观察调用点", rendered)
            for raw_label in (
                "source-reviewed-with-gaps",
                "approved-input",
                "observed",
                "observed-callsite",
                "inferred",
                "repository-scan",
                "initialization",
            ):
                self.assertNotIn(raw_label, rendered)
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

    def test_legacy_generated_header_is_migrated_but_not_accepted_as_current(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = self.make_project(Path(temporary))
            self.run_script("update_anatomy_sources.py", "--project-root", str(project), "--init", "--confirm")
            unknown_status_patch = project / "unknown-status.json"
            unknown_status_patch.write_text(
                json.dumps({"files": {"latest-verification.yaml": {"status": "future-review-state"}}}),
                encoding="utf-8",
            )
            self.run_script(
                "update_anatomy_sources.py",
                "--project-root",
                str(project),
                "--patch",
                str(unknown_status_patch),
                "--confirm",
            )
            self.run_script("render_frontend_anatomy.py", "--project-root", str(project))
            manual = project / ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md"
            self.assertFalse((project / "outputs/FRONTEND-ANATOMY.md").exists())
            before_migration = manual.read_text(encoding="utf-8")
            self.assertIn("| 验证状态 | 未识别的验证状态 |", before_migration)
            self.assertNotIn("future-review-state", before_migration)
            current_header = "<!-- 由 PoMaster what-frontend-coding-should-do 生成；请勿编辑 -->"
            legacy_header = "<!-- GENERATED BY PoMaster what-frontend-coding-should-do; DO NOT EDIT -->"
            manual.write_text(
                manual.read_text(encoding="utf-8").replace(current_header, legacy_header, 1),
                encoding="utf-8",
                newline="\n",
            )

            self.run_script("validate_frontend_anatomy.py", "--project-root", str(project), "--check-generated", expect=1)
            self.run_script("render_frontend_anatomy.py", "--project-root", str(project))
            migrated = manual.read_text(encoding="utf-8")
            self.assertIn(current_header, migrated)
            self.assertNotIn(legacy_header, migrated)
            self.run_script("validate_frontend_anatomy.py", "--project-root", str(project), "--check-generated")


if __name__ == "__main__":
    unittest.main()
