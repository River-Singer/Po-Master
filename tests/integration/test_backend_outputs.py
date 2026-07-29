from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = (
    REPOSITORY_ROOT
    / "components"
    / "what-backend-coding-should-do"
    / "scripts"
    / "manage_backend_outputs.py"
)
TEMPLATE_ROOT = SCRIPT_PATH.parents[1] / "templates" / "outputs"

SPEC = importlib.util.spec_from_file_location("manage_backend_outputs", SCRIPT_PATH)
assert SPEC and SPEC.loader
BACKEND_OUTPUTS = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = BACKEND_OUTPUTS
SPEC.loader.exec_module(BACKEND_OUTPUTS)


class BackendOutputTests(unittest.TestCase):
    def make_project(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        project = Path(temporary.name) / "project"
        project.mkdir()
        return temporary, project

    def run_cli(self, project: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                os.fspath(SCRIPT_PATH),
                "--project-root",
                os.fspath(project),
                *arguments,
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_template_manifest_contains_all_prd_documents(self) -> None:
        manifest = BACKEND_OUTPUTS._template_manifest()
        self.assertEqual(set(BACKEND_OUTPUTS.REQUIRED_RELATIVE_FILES), set(manifest))
        self.assertEqual(28, len(manifest))

        planned = {
            path
            for path in manifest
            if path.startswith("outputs/backend/10_planned/")
        }
        verified = {
            path
            for path in manifest
            if path.startswith("outputs/backend/20_verified/")
            and "/receipts/" not in path
        }
        self.assertEqual(14, len(planned))
        self.assertEqual(8, len(verified))
        self.assertIn(
            "outputs/backend/10_planned/01-architecture-decision.md", manifest
        )
        self.assertIn(
            "outputs/backend/10_planned/02-technology-baseline.md", manifest
        )
        self.assertIn(
            "outputs/backend/10_planned/03-system-deployment-topology.md", manifest
        )
        for relative in manifest:
            text = manifest[relative].read_text(encoding="utf-8")
            if relative.startswith("outputs/backend/20_verified/"):
                self.assertIn("- 状态：unverified", text)
        self.assertNotIn(
            "outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md", manifest
        )
        self.assertNotIn("outputs/BACKEND-ANATOMY.md", manifest)
        self.assertNotIn(
            "outputs/handoffs/backend-to-frontend/BACKEND-TO-FRONTEND.md", manifest
        )

    def test_every_template_has_english_name_chinese_body_and_placeholder(self) -> None:
        for relative, path in BACKEND_OUTPUTS._template_manifest().items():
            with self.subTest(relative=relative):
                for part in relative.split("/"):
                    self.assertRegex(part, BACKEND_OUTPUTS.ASCII_NAME_RE)
                text = path.read_text(encoding="utf-8")
                self.assertRegex(text, BACKEND_OUTPUTS.CJK_RE)
                self.assertIn("待填写", text)

    def test_prd_required_template_fields_and_authority_boundaries_are_present(self) -> None:
        manifest = BACKEND_OUTPUTS._template_manifest()
        required_terms = {
            "outputs/backend/10_planned/01-architecture-decision.md": (
                "候选架构",
                "选择结果",
                "放弃方案",
                "领域边界",
                "部署单元",
                "数据所有权",
                "微服务准入",
                "已知风险",
                "ADR",
                "复审",
            ),
            "outputs/backend/10_planned/02-technology-baseline.md": (
                "Java",
                "Spring Boot",
                "Spring MVC/WebFlux",
                "MyBatis/JPA",
                "数据库",
                "缓存",
                "批处理",
                "消息系统",
                "构建工具",
                "迁移工具",
                "JAR/WAR",
                "embedded/external",
                "selected Profile",
                "Resolved Overlay",
                "兼容矩阵",
                "例外",
            ),
            "outputs/backend/10_planned/03-system-deployment-topology.md": (
                "入口链路",
                "多实例策略",
                "网络与信任边界",
                "状态依赖",
                "批处理",
                "扩缩容",
                "高可用",
                "健康检查",
                "Secret",
                "日志、指标与链路",
            ),
            "outputs/backend/10_planned/06-api-contract-plan.md": (
                "Method",
                "Path",
                "权限",
                "Request 字段",
                "Response 字段",
                "错误码",
                "幂等",
                "分页",
                "兼容策略",
                "OpenAPI",
            ),
            "outputs/backend/10_planned/07-database-schema-plan.md": (
                "Table",
                "Column",
                "Type",
                "Nullability",
                "Default",
                "Constraint",
                "Index",
                "Migration",
                "Rollback",
                "数据修复",
                "数据所有权",
            ),
            "outputs/backend/10_planned/08-transaction-concurrency-plan.md": (
                "事务边界",
                "隔离级别",
                "锁策略",
                "唯一约束",
                "重试",
                "补偿",
                "外部调用",
            ),
            "outputs/backend/10_planned/09-cache-integration-plan.md": (
                "Key",
                "Value schema/version",
                "TTL",
                "更新与失效",
                "并发策略",
                "容量",
                "故障降级",
            ),
            "outputs/backend/20_verified/01-architecture-implementation-map.md": (
                "计划决策 ID",
                "真实模块",
                "构建产物",
                "部署单元",
                "运行证据",
                "Drift ID",
            ),
        }
        for relative, terms in required_terms.items():
            text = manifest[relative].read_text(encoding="utf-8")
            for term in terms:
                with self.subTest(relative=relative, term=term):
                    self.assertIn(term, text)

        skill = (
            SCRIPT_PATH.parents[1] / "SKILL.md"
        ).read_text(encoding="utf-8")
        for term in (
            "Backend Lifecycle and Contract Receiver",
            "`.trellis/spec/backend/**`",
            "## Receiver-only mode",
            "## Backend lifecycle mode",
            "Run `prepare`",
            "Run `maintain`",
            "Run `closeout`",
            "Initializer excludes both",
        ):
            with self.subTest(skill_term=term):
                self.assertIn(term, skill)

    def test_init_is_dry_run_by_default(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        result = self.run_cli(project, "init")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("[dry-run]", result.stdout)
        self.assertFalse((project / "outputs").exists())

    def test_confirm_initializes_and_validate_passes(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        initialize = self.run_cli(project, "init", "--confirm")
        validate = self.run_cli(project, "validate")

        self.assertEqual(0, initialize.returncode, initialize.stderr)
        self.assertEqual(0, validate.returncode, validate.stderr)
        self.assertIn("[valid]", validate.stdout)
        for relative in BACKEND_OUTPUTS.REQUIRED_RELATIVE_FILES:
            self.assertTrue((project / relative).is_file(), relative)

    def test_confirm_is_idempotent(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        first = self.run_cli(project, "init", "--confirm")
        second = self.run_cli(project, "init", "--confirm")

        self.assertEqual(0, first.returncode, first.stderr)
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertIn("create=0", second.stdout)
        self.assertIn(
            f"current={len(BACKEND_OUTPUTS.REQUIRED_RELATIVE_FILES)}", second.stdout
        )

    def test_init_refuses_to_overwrite_existing_content(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        target = project / "outputs/backend/10_planned/01-architecture-decision.md"
        target.parent.mkdir(parents=True)
        original = "# 用户已有内容\n"
        target.write_text(original, encoding="utf-8")

        result = self.run_cli(project, "init", "--confirm")

        self.assertEqual(2, result.returncode)
        self.assertIn("conflict", result.stdout)
        self.assertEqual(original, target.read_text(encoding="utf-8"))
        self.assertFalse(
            (project / "outputs/backend/10_planned/02-technology-baseline.md").exists()
        )

    def test_validate_detects_missing_required_document(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.assertEqual(0, self.run_cli(project, "init", "--confirm").returncode)
        missing = project / "outputs/backend/10_planned/06-api-contract-plan.md"
        missing.unlink()

        result = self.run_cli(project, "validate")

        self.assertEqual(1, result.returncode)
        self.assertIn("缺少必需文档", result.stderr)
        self.assertIn("06-api-contract-plan.md", result.stderr)

    def test_validate_enforces_chinese_body_and_status_boundary(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.assertEqual(0, self.run_cli(project, "init", "--confirm").returncode)
        planned = project / "outputs/backend/10_planned/05-domain-state-plan.md"
        planned.write_text(
            "# Domain plan\n\n- 状态：verified\n\n功能已实现，测试已通过。\n",
            encoding="utf-8",
        )
        english_only = project / "outputs/backend/10_planned/04-technical-assessment.md"
        english_only.write_text(
            "# Technical assessment\n\n- 状态：planned\n\nEnglish only.\n",
            encoding="utf-8",
        )

        result = self.run_cli(project, "validate")

        self.assertEqual(1, result.returncode)
        self.assertIn("缺少中文正文", result.stderr)
        self.assertIn("状态边界错误", result.stderr)
        self.assertIn("planned 文档不得声明 verified", result.stderr)
        self.assertIn("planned 文档含已实现/已验证事实声明", result.stderr)

    def test_validate_rejects_unsubstantiated_verified_claims(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.assertEqual(0, self.run_cli(project, "init", "--confirm").returncode)
        verified = project / "outputs/backend/20_verified/03-api-implementation-map.md"
        verified.write_text(
            verified.read_text(encoding="utf-8").replace(
                "- 状态：unverified",
                "- 状态：verified",
                1,
            ),
            encoding="utf-8",
            newline="\n",
        )
        result = self.run_cli(project, "validate")

        self.assertEqual(1, result.returncode)
        self.assertIn("verified 文档仍含待填写占位", result.stderr)

    def test_validate_rejects_non_english_filename(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.assertEqual(0, self.run_cli(project, "init", "--confirm").returncode)
        extra = project / "outputs/backend/10_planned/中文计划.md"
        extra.write_text("# 中文计划\n\n- 状态：planned\n", encoding="utf-8")

        result = self.run_cli(project, "validate")

        self.assertEqual(1, result.returncode)
        self.assertIn("文件名必须为英文 ASCII", result.stderr)
        self.assertIn("中文计划.md", result.stderr)

    def test_safe_output_path_rejects_absolute_parent_and_foreign_roots(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)

        invalid_paths = (
            os.fspath(project / "outputs/backend/README.md"),
            "outputs/backend/../outside.md",
            "outside/backend.md",
            "outputs/handoffs/frontend-to-backend/forbidden.md",
        )
        for relative in invalid_paths:
            with self.subTest(relative=relative):
                with self.assertRaises(BACKEND_OUTPUTS.OutputPolicyError):
                    BACKEND_OUTPUTS.safe_output_path(project, relative)

    def test_validate_rejects_machine_absolute_and_parent_coordinates(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.assertEqual(0, self.run_cli(project, "init", "--confirm").returncode)
        planned = project / "outputs/backend/10_planned/04-technical-assessment.md"
        planned.write_text(
            planned.read_text(encoding="utf-8")
            + "\n- 代码坐标：C:\\\\work\\\\service\\\\Handler.java\n"
            + "- 报告坐标：../outside/report.xml\n",
            encoding="utf-8",
            newline="\n",
        )

        result = self.run_cli(project, "validate")

        self.assertEqual(1, result.returncode)
        self.assertIn("机器绝对路径", result.stderr)
        self.assertIn("父目录逃逸坐标", result.stderr)

    def test_validate_ignores_other_components_and_rejects_owned_non_markdown(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        self.assertEqual(0, self.run_cli(project, "init", "--confirm").returncode)
        unmanaged = project / "outputs/frontend/foreign.md"
        unmanaged.parent.mkdir(parents=True)
        unmanaged.write_text("# 越权文档\n", encoding="utf-8", newline="\n")
        binary = project / "outputs/backend/10_planned/archive.zip"
        binary.write_bytes(b"not-a-managed-markdown")

        result = self.run_cli(project, "validate")

        self.assertEqual(1, result.returncode)
        self.assertNotIn("outputs/frontend/foreign.md", result.stderr)
        self.assertIn("受管输出只允许 Markdown", result.stderr)

    def test_init_preserves_backend_to_frontend_receiver_artifacts(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        receiver = project / "outputs/handoffs/backend-to-frontend/BACKEND-TO-FRONTEND.md"
        receiver.parent.mkdir(parents=True)
        original = "# Receiver 编译产物\n\n不得覆盖。\n"
        receiver.write_text(original, encoding="utf-8", newline="\n")

        result = self.run_cli(project, "init", "--confirm")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(original, receiver.read_text(encoding="utf-8"))

    def test_init_rejects_output_symlink_escape(self) -> None:
        temporary, project = self.make_project()
        self.addCleanup(temporary.cleanup)
        external = Path(temporary.name) / "external"
        external.mkdir()
        try:
            (project / "outputs").symlink_to(external, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"当前平台不允许创建测试 symlink：{exc}")

        result = self.run_cli(project, "init", "--confirm")

        self.assertEqual(2, result.returncode)
        self.assertIn("链接或 junction", result.stderr)
        self.assertEqual([], list(external.iterdir()))


if __name__ == "__main__":
    unittest.main()
