"""Integration tests for design-decisions baseline registry (复盘 §二.8, 批次4).

覆盖：
- manage_frontend_lifecycle.confirm_design_decision（append-only 台账 + 同 topic
  SUPERSEDED 语义 + dry-run 默认）
- manage_frontend_lifecycle._design_decision_conflict_errors（同 topic 双 ACTIVE
  阻断 P2）
- validate_frontend_delivery._cross_check_design_decisions（决策条目结构/枚举/
  唯一事实源 + 架构层 TODO 检查）
- DESIGN_DECISION_SOURCES 两处口径一致性（测试锁定，防运行时零耦合后的漂移）
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts"
LIFECYCLE_SCRIPT = SCRIPTS / "manage_frontend_lifecycle.py"
VALIDATOR_SCRIPT = SCRIPTS / "validate_frontend_delivery.py"
DECISIONS_PATH = "outputs/frontend/10_planned/design-decisions.yaml"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfirmDesignDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lifecycle = _load_module("lifecycle_dd", LIFECYCLE_SCRIPT)

    def _confirm(self, **kwargs):
        return self.lifecycle.confirm_design_decision(
            self.root,
            topic=kwargs.get("topic", "typography"),
            value=kwargs.get("value", "雅黑+Inter"),
            source=kwargs.get("source", "manual"),
            actor=kwargs.get("actor", "owner"),
            source_ref=kwargs.get("source_ref", ""),
            decided_at=kwargs.get("decided_at", "2026-09-02T00:00:00+00:00"),
            notes=kwargs.get("notes", ""),
        )

    def test_appends_active_decision_to_new_file(self) -> None:
        result = self._confirm()
        self.assertFalse((self.root / DECISIONS_PATH).is_file())  # dry-run 默认不写盘
        (self.root / DECISIONS_PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / DECISIONS_PATH).write_bytes(result["payload"])
        document = yaml.safe_load((self.root / DECISIONS_PATH).read_text(encoding="utf-8"))
        self.assertEqual("design-decisions", document["document_type"])
        self.assertEqual(1, len(document["decisions"]))
        entry = document["decisions"][0]
        self.assertEqual("DECISION.TYPOGRAPHY.1", entry["id"])
        self.assertEqual("ACTIVE", entry["status"])
        self.assertEqual("owner", entry["decided_by"])

    def test_same_topic_prior_active_becomes_superseded(self) -> None:
        first = self._confirm(value="旧值")
        (self.root / DECISIONS_PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / DECISIONS_PATH).write_bytes(first["payload"])
        second = self._confirm(value="新值", source="design-system")
        document = yaml.safe_load(second["payload"].decode("utf-8"))
        self.assertEqual("DECISION.TYPOGRAPHY.1", document["decisions"][0]["id"])
        self.assertEqual("SUPERSEDED", document["decisions"][0]["status"])
        self.assertEqual("DECISION.TYPOGRAPHY.2", document["decisions"][0]["superseded_by"])
        self.assertEqual("ACTIVE", document["decisions"][1]["status"])
        self.assertEqual("新值", document["decisions"][1]["value"])

    def test_different_topics_keep_both_active(self) -> None:
        first = self._confirm(topic="typography")
        (self.root / DECISIONS_PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / DECISIONS_PATH).write_bytes(first["payload"])
        second = self._confirm(topic="sidebar_color", value="#FFFFFF 浅色主导")
        document = yaml.safe_load(second["payload"].decode("utf-8"))
        statuses = [d["status"] for d in document["decisions"]]
        self.assertEqual(["ACTIVE", "ACTIVE"], statuses)

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaises(self.lifecycle.LifecycleError):
            self._confirm(topic="TODO: decide later")
        with self.assertRaises(self.lifecycle.LifecycleError):
            self._confirm(value="TODO")
        with self.assertRaises(self.lifecycle.LifecycleError):
            self._confirm(source="made-up")
        with self.assertRaises(self.lifecycle.LifecycleError):
            self._confirm(actor="")

    def test_conflict_gate_blocks_double_active(self) -> None:
        document = {
            "schema_version": 1,
            "document_type": "design-decisions",
            "decisions": [
                {"id": "DECISION.TYPOGRAPHY.1", "topic": "typography", "value": "A", "source": "manual", "decided_by": "x", "decided_at": "2026-09-01T00:00:00+00:00", "status": "ACTIVE"},
                {"id": "DECISION.TYPOGRAPHY.2", "topic": "typography", "value": "B", "source": "manual", "decided_by": "y", "decided_at": "2026-09-02T00:00:00+00:00", "status": "ACTIVE"},
            ],
        }
        (self.root / DECISIONS_PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / DECISIONS_PATH).write_text(yaml.dump(document, allow_unicode=True), encoding="utf-8")
        errors = self.lifecycle._design_decision_conflict_errors(self.root)
        self.assertEqual(1, len(errors), errors)
        self.assertIn("typography", errors[0])

    def test_conflict_gate_silent_when_file_absent(self) -> None:
        self.assertEqual([], self.lifecycle._design_decision_conflict_errors(self.root))


class CrossCheckDesignDecisionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.validator = _load_module("vf_dd", VALIDATOR_SCRIPT)

    def _check(self, documents: dict) -> list[str]:
        return self.validator._cross_check_design_decisions(documents)

    def test_silent_when_both_triggers_absent(self) -> None:
        self.assertEqual([], self._check({"a.yaml": {"document_type": "frontend-lifecycle"}}))

    def test_invalid_source_missing_fields_and_double_active(self) -> None:
        document = {
            "document_type": "design-decisions",
            "decisions": [
                {"id": "DECISION.T.1", "topic": "typography", "value": "A", "source": "made-up", "decided_by": "x", "decided_at": "2026-09-01T00:00:00+00:00"},
                {"id": "DECISION.T.2", "topic": "typography", "value": "B", "source": "manual"},
                {"id": "DECISION.T.1", "topic": "sidebar_color", "value": "C", "source": "manual", "decided_by": "z", "decided_at": "2026-09-02T00:00:00+00:00", "status": "ACTIVE"},
                {"id": "DECISION.T.3", "topic": "typography", "value": "TODO: fill", "source": "manual", "decided_by": "w", "decided_at": "2026-09-03T00:00:00+00:00", "status": "SUPERSEDED"},
            ],
        }
        errors = self._check({"d.yaml": document})
        joined = "\n".join(errors)
        self.assertIn("source 'made-up' 非法", joined)
        self.assertIn("缺少 decided_at", joined)
        self.assertIn("缺少 decided_by", joined)
        self.assertIn("value 未填或为 TODO", joined)
        self.assertIn("决策 id 'DECISION.T.1' 重复", joined)
        self.assertIn("2 个 ACTIVE", joined)

    def test_valid_active_decision_passes(self) -> None:
        document = {
            "document_type": "design-decisions",
            "decisions": [
                {"id": "DECISION.TYPOGRAPHY.1", "topic": "typography", "value": "雅黑+Inter", "source": "manual", "decided_by": "owner", "decided_at": "2026-09-02T00:00:00+00:00", "status": "ACTIVE"},
            ],
        }
        self.assertEqual([], self._check({"d.yaml": document}))

    def test_architecture_todo_layer_is_rejected(self) -> None:
        document = {
            "document_type": "architecture-constraints",
            "layers": [
                {"layer": "shared/ui", "responsibility": "UI kit", "public_api": []},
                {"layer": "TODO", "responsibility": "x", "public_api": []},
                {"layer": "TODO: styles", "responsibility": "y", "public_api": []},
            ],
        }
        errors = self._check({"a.yaml": document})
        self.assertEqual(2, len(errors), errors)
        self.assertIn("未裁定", errors[0])

    def test_architecture_defined_layers_pass(self) -> None:
        document = {
            "document_type": "architecture-constraints",
            "layers": [
                {"layer": "shared/ui", "responsibility": "UI kit", "public_api": []},
                {"layer": "styles", "responsibility": "global styles", "public_api": []},
            ],
        }
        self.assertEqual([], self._check({"a.yaml": document}))


class SourceVocabularyConsistencyTests(unittest.TestCase):
    """validator 与 lifecycle 的来源枚举零运行时耦合，由本测试锁一致性。"""

    def test_design_decision_sources_match_lifecycle(self) -> None:
        validator = _load_module("vf_dd_cons", VALIDATOR_SCRIPT)
        lifecycle = _load_module("lifecycle_dd_cons", LIFECYCLE_SCRIPT)
        self.assertEqual(
            tuple(lifecycle.DESIGN_BASELINE_SOURCES),
            tuple(validator.DESIGN_DECISION_SOURCES),
        )


class ConfirmDecisionCliSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)

    def _run(self, *extra: str) -> dict:
        result = subprocess.run(
            [sys.executable, str(LIFECYCLE_SCRIPT), "confirm-decision",
             "--project-root", str(self.root), *extra],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_cli_dry_run_then_confirm(self) -> None:
        report = self._run(
            "--topic", "typography", "--value", "雅黑+Inter",
            "--source", "manual", "--actor", "owner",
            "--decided-at", "2026-09-02T00:00:00+00:00",
        )
        self.assertTrue(report["would_change"])
        self.assertFalse(report["changed"])
        self.assertFalse((self.root / DECISIONS_PATH).is_file())

        report = self._run(
            "--topic", "typography", "--value", "雅黑+Inter",
            "--source", "manual", "--actor", "owner",
            "--decided-at", "2026-09-02T00:00:00+00:00", "--confirm",
        )
        self.assertTrue(report["changed"])
        document = yaml.safe_load((self.root / DECISIONS_PATH).read_text(encoding="utf-8"))
        self.assertEqual(1, len(document["decisions"]))


if __name__ == "__main__":
    unittest.main()
