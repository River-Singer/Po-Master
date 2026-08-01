"""Integration tests for Phase 5 API/HTTP client governance compilers and gate.

Covers request-classification, http-client-policy, error-to-ui-state,
user-message-catalog, and the fail-closed cross-check gate.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
RC_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_request_classification.py"
HC_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_http_client_policy.py"
EU_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_error_to_ui_state.py"
UM_SCRIPT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/compile_frontend_user_message_catalog.py"
VALIDATOR = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/validate_frontend_delivery.py"
MANAGER = PACKAGE_ROOT / "components/what-frontend-coding-should-do/scripts/manage_frontend_lifecycle.py"
SCHEMA_ROOT = PACKAGE_ROOT / "components/what-frontend-coding-should-do/references/schemas"

BASELINE_SHA = "a" * 64


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(script: Path, *args, env_root: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run(
        [sys.executable, str(script), "--project-root", str(env_root), *args],
        capture_output=True, text=True, env=env,
    )


class _Fixture:
    def __init__(self, tmp: Path):
        self.root = tmp
        self.baseline = tmp / "outputs/frontend/00_input/blueprint-baseline.yaml"
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.write_baseline()
        (tmp / "outputs/frontend/10_planned").mkdir(parents=True, exist_ok=True)

    def write_baseline(self, sha: str = BASELINE_SHA) -> None:
        self.baseline.write_text(json.dumps({
            "schema_version": 2, "document_type": "blueprint-baseline",
            "blueprint": {"id": "BP-1", "version": "1.0.0", "sha256": sha,
                          "approval_state": "approved", "effective_state": "effective"},
        }), encoding="utf-8")

    def planned_path(self, name: str) -> Path:
        return self.root / "outputs/frontend/10_planned" / name

    def write_json(self, name: str, value: dict) -> None:
        self.planned_path(name).write_text(json.dumps(value), encoding="utf-8")


class RequestClassificationCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("rc_test", RC_SCRIPT)

    def test_compile_returns_default_eight_classes(self) -> None:
        docs = self.module.compile_request_classification(self.fixture.root)
        self.assertIn("outputs/frontend/10_planned/request-classification.yaml", docs)
        classes = {c["id"] for c in docs["outputs/frontend/10_planned/request-classification.yaml"]["classes"]}
        self.assertEqual(classes, {
            "QUERY", "COMMAND", "AUTH", "SESSION_REFRESH",
            "FILE_UPLOAD", "FILE_DOWNLOAD", "ASYNC_JOB", "STREAM",
        })

    def test_session_refresh_has_single_flight(self) -> None:
        docs = self.module.compile_request_classification(self.fixture.root)
        classes = {c["id"]: c for c in docs["outputs/frontend/10_planned/request-classification.yaml"]["classes"]}
        self.assertTrue(classes["SESSION_REFRESH"].get("single_flight"))

    def test_no_baseline_returns_empty(self) -> None:
        self.fixture.baseline.unlink()
        docs = self.module.compile_request_classification(self.fixture.root)
        self.assertEqual(docs, {})

    def test_byte_identical_rerun(self) -> None:
        d1 = self.module.compile_request_classification(self.fixture.root)
        d2 = self.module.compile_request_classification(self.fixture.root)
        self.assertEqual(d1, d2)

    def test_cli_dry_run_writes_nothing(self) -> None:
        result = _run_cli(RC_SCRIPT, env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.fixture.planned_path("request-classification.yaml").exists())
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(len(payload["changes"]), 1)


class HttpClientPolicyCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("hc_test", HC_SCRIPT)

    def test_compile_returns_auth_and_app_clients(self) -> None:
        docs = self.module.compile_http_client_policy(self.fixture.root)
        self.assertIn("outputs/frontend/10_planned/http-client-policy.yaml", docs)
        clients = {c["id"]: c for c in docs["outputs/frontend/10_planned/http-client-policy.yaml"]["clients"]}
        self.assertIn("authClient", clients)
        self.assertIn("appClient", clients)

    def test_auth_client_excluded_from_business_recovery(self) -> None:
        docs = self.module.compile_http_client_policy(self.fixture.root)
        clients = {c["id"]: c for c in docs["outputs/frontend/10_planned/http-client-policy.yaml"]["clients"]}
        self.assertTrue(clients["authClient"]["recovery"]["excluded_from_business_recovery"])

    def test_app_client_401_403_policies_differ(self) -> None:
        docs = self.module.compile_http_client_policy(self.fixture.root)
        clients = {c["id"]: c for c in docs["outputs/frontend/10_planned/http-client-policy.yaml"]["clients"]}
        recovery = clients["appClient"]["recovery"]
        self.assertNotEqual(recovery["401_policy"], recovery["403_policy"])
        self.assertTrue(recovery["single_flight_refresh"])

    def test_no_baseline_returns_empty(self) -> None:
        self.fixture.baseline.unlink()
        docs = self.module.compile_http_client_policy(self.fixture.root)
        self.assertEqual(docs, {})

    def test_cli_dry_run_writes_nothing(self) -> None:
        result = _run_cli(HC_SCRIPT, env_root=self.fixture.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.fixture.planned_path("http-client-policy.yaml").exists())
        payload = json.loads(result.stdout)
        self.assertEqual(len(payload["changes"]), 1)


class ErrorToUiStateCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("eu_test", EU_SCRIPT)

    def _write_requirements(self, expected_errors=None) -> None:
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{
                "id": "API_REQ.BUC.CREATE", "type": "command", "classification": "COMMAND",
                "status": "PROPOSED",
                "source": {"page": "PAGE.BUC"},
                "expected_errors": expected_errors or [],
            }],
        })

    def test_derives_mappings_from_expected_errors(self) -> None:
        self._write_requirements(["VALIDATION_FAILED", "PERMISSION_DENIED"])
        docs = self.module.compile_error_to_ui_state(self.fixture.root)
        self.assertIn("outputs/frontend/10_planned/error-to-ui-state.yaml", docs)
        mappings = docs["outputs/frontend/10_planned/error-to-ui-state.yaml"]["mappings"]
        codes = {m["backend_code"] for m in mappings}
        self.assertEqual(codes, {"PERMISSION_DENIED", "VALIDATION_FAILED"})

    def test_user_message_refs_generated(self) -> None:
        self._write_requirements(["VALIDATION_FAILED"])
        docs = self.module.compile_error_to_ui_state(self.fixture.root)
        mapping = docs["outputs/frontend/10_planned/error-to-ui-state.yaml"]["mappings"][0]
        self.assertEqual(mapping["user_message_ref"], "MSG.VALIDATION_FAILED")

    def test_merges_existing_api_error_mapping_ui_state(self) -> None:
        self._write_requirements(["VALIDATION_FAILED"])
        self.fixture.write_json("api-error-mapping.yaml", {
            "schema_version": 1, "document_type": "api-error-mapping",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "error_code": "VALIDATION_FAILED", "ui_state": "validation-error",
                "http_status": 422,
            }],
        })
        docs = self.module.compile_error_to_ui_state(self.fixture.root)
        mapping = docs["outputs/frontend/10_planned/error-to-ui-state.yaml"]["mappings"][0]
        self.assertEqual(mapping["http_status"], 422)

    def test_no_baseline_returns_empty(self) -> None:
        self.fixture.baseline.unlink()
        docs = self.module.compile_error_to_ui_state(self.fixture.root)
        self.assertEqual(docs, {})

    def test_byte_identical_rerun(self) -> None:
        self._write_requirements(["VALIDATION_FAILED"])
        d1 = self.module.compile_error_to_ui_state(self.fixture.root)
        d2 = self.module.compile_error_to_ui_state(self.fixture.root)
        self.assertEqual(d1, d2)


class UserMessageCatalogCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.module = _load_module("um_test", UM_SCRIPT)

    def test_derives_messages_from_error_to_ui_state(self) -> None:
        self.fixture.write_json("error-to-ui-state.yaml", {
            "schema_version": 1, "document_type": "error-to-ui-state",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "id": "ERR.VALIDATION_FAILED", "backend_code": "VALIDATION_FAILED",
                "frontend_error_type": "validation-error", "ui_state": "validation-error",
                "user_message_ref": "MSG.VALIDATION_FAILED",
            }],
        })
        docs = self.module.compile_user_message_catalog(self.fixture.root)
        self.assertIn("outputs/frontend/10_planned/user-message-catalog.yaml", docs)
        messages = {m["id"]: m for m in docs["outputs/frontend/10_planned/user-message-catalog.yaml"]["messages"]}
        self.assertIn("MSG.VALIDATION_FAILED", messages)
        self.assertEqual(messages["MSG.VALIDATION_FAILED"]["context"], "form")

    def test_uses_api_error_mapping_copy_override(self) -> None:
        self.fixture.write_json("error-to-ui-state.yaml", {
            "schema_version": 1, "document_type": "error-to-ui-state",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "id": "ERR.VALIDATION_FAILED", "backend_code": "VALIDATION_FAILED",
                "frontend_error_type": "validation-error", "ui_state": "validation-error",
                "user_message_ref": "MSG.VALIDATION_FAILED",
            }],
        })
        self.fixture.write_json("api-error-mapping.yaml", {
            "schema_version": 1, "document_type": "api-error-mapping",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "error_code": "VALIDATION_FAILED", "ui_state": "validation-error",
                "user_message_zh": "自定义校验失败文案",
            }],
        })
        docs = self.module.compile_user_message_catalog(self.fixture.root)
        messages = {m["id"]: m for m in docs["outputs/frontend/10_planned/user-message-catalog.yaml"]["messages"]}
        self.assertEqual(messages["MSG.VALIDATION_FAILED"]["text_zh"], "自定义校验失败文案")

    def test_no_baseline_returns_empty(self) -> None:
        self.fixture.baseline.unlink()
        docs = self.module.compile_user_message_catalog(self.fixture.root)
        self.assertEqual(docs, {})


class ApiHttpClientGovernanceGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = _Fixture(Path(self.tmp.name))
        self.validator = _load_module("validator_test", VALIDATOR)

    def _write_valid_phase5(self) -> None:
        self.fixture.write_json("request-classification.yaml", {
            "schema_version": 1, "document_type": "request-classification",
            "blueprint_sha256": BASELINE_SHA,
            "classes": [{"id": c, "retryable": True, "idempotent": True, "max_retries": 0,
                         "automatic": False, "cancelable": False,
                         "requires_idempotency_key": False, "auth_recovery": True}
                        for c in ("QUERY", "COMMAND")],
        })
        self.fixture.write_json("http-client-policy.yaml", {
            "schema_version": 1, "document_type": "http-client-policy",
            "blueprint_sha256": BASELINE_SHA,
            "clients": [
                {
                    "id": "authClient", "purpose": "auth",
                    "endpoints": ["POST /auth/login", "POST /auth/refresh", "GET  /auth/me"],
                    "recovery": {"excluded_from_business_recovery": True},
                },
                {
                    "id": "appClient", "purpose": "app",
                    "recovery": {
                        "401_policy": "refresh_session_once_then_replay_once",
                        "403_policy": "reject_no_refresh",
                        "single_flight_refresh": True,
                        "max_replay_per_request": 1,
                    },
                },
            ],
        })
        self.fixture.write_json("error-to-ui-state.yaml", {
            "schema_version": 1, "document_type": "error-to-ui-state",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "id": "ERR.VALIDATION_FAILED", "backend_code": "VALIDATION_FAILED",
                "frontend_error_type": "validation-error", "ui_state": "validation-error",
                "user_message_ref": "MSG.VALIDATION_FAILED",
            }],
        })
        self.fixture.write_json("user-message-catalog.yaml", {
            "schema_version": 1, "document_type": "user-message-catalog",
            "blueprint_sha256": BASELINE_SHA,
            "messages": [{
                "id": "MSG.VALIDATION_FAILED", "text_zh": "校验失败", "context": "form",
                "risk_level": "medium", "allows_ai_rewrite": True,
            }],
        })

    def _documents(self) -> dict[str, dict]:
        docs: dict[str, dict] = {}
        for path in sorted(self.fixture.root.glob("outputs/frontend/10_planned/*.yaml")):
            docs[path.relative_to(self.fixture.root).as_posix()] = json.loads(path.read_text(encoding="utf-8"))
        return docs

    def test_gate_silent_without_api_requirements(self) -> None:
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertEqual(errors, [])

    def test_gate_blocks_when_classification_missing(self) -> None:
        self.fixture.write_json("request-classification.yaml", {
            "schema_version": 1, "document_type": "request-classification",
            "blueprint_sha256": BASELINE_SHA,
            "classes": [{"id": "COMMAND", "retryable": True, "idempotent": True, "max_retries": 0,
                         "automatic": False, "cancelable": False,
                         "requires_idempotency_key": False, "auth_recovery": True}],
        })
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.BUC.CREATE", "type": "command", "status": "PROPOSED",
                              "source": {"page": "PAGE.BUC"}}],
        })
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertTrue(any("缺少 classification" in e for e in errors))

    def test_gate_blocks_when_http_client_policy_missing(self) -> None:
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.BUC.CREATE", "type": "command", "classification": "COMMAND",
                              "status": "PROPOSED", "source": {"page": "PAGE.BUC"}}],
        })
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertTrue(any("缺少 http-client-policy" in e for e in errors))

    def test_gate_blocks_when_401_403_policies_identical(self) -> None:
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.BUC.CREATE", "type": "command", "classification": "COMMAND",
                              "status": "PROPOSED", "source": {"page": "PAGE.BUC"}}],
        })
        self.fixture.write_json("http-client-policy.yaml", {
            "schema_version": 1, "document_type": "http-client-policy",
            "blueprint_sha256": BASELINE_SHA,
            "clients": [
                {"id": "authClient", "purpose": "auth",
                 "endpoints": ["POST /auth/login", "POST /auth/refresh", "GET  /auth/me"],
                 "recovery": {"excluded_from_business_recovery": True}},
                {"id": "appClient", "purpose": "app",
                 "recovery": {
                     "401_policy": "same", "403_policy": "same", "single_flight_refresh": True,
                     "max_replay_per_request": 1,
                 }},
            ],
        })
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertTrue(any("401_policy 与 403_policy 必须不同" in e for e in errors))

    def test_gate_blocks_when_expected_error_missing_mapping(self) -> None:
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.BUC.CREATE", "type": "command", "classification": "COMMAND",
                              "status": "PROPOSED", "source": {"page": "PAGE.BUC"},
                              "expected_errors": ["MISSING_CODE"]}],
        })
        self._write_valid_phase5()
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertTrue(any("MISSING_CODE" in e for e in errors))

    def test_gate_blocks_when_user_message_ref_missing(self) -> None:
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.BUC.CREATE", "type": "command", "classification": "COMMAND",
                              "status": "PROPOSED", "source": {"page": "PAGE.BUC"},
                              "expected_errors": ["VALIDATION_FAILED"]}],
        })
        self.fixture.write_json("request-classification.yaml", {
            "schema_version": 1, "document_type": "request-classification",
            "blueprint_sha256": BASELINE_SHA,
            "classes": [{"id": "COMMAND", "retryable": True, "idempotent": True, "max_retries": 0,
                         "automatic": False, "cancelable": False,
                         "requires_idempotency_key": False, "auth_recovery": True}],
        })
        self.fixture.write_json("http-client-policy.yaml", {
            "schema_version": 1, "document_type": "http-client-policy",
            "blueprint_sha256": BASELINE_SHA,
            "clients": [
                {"id": "authClient", "purpose": "auth",
                 "endpoints": ["POST /auth/login", "POST /auth/refresh", "GET  /auth/me"],
                 "recovery": {"excluded_from_business_recovery": True}},
                {"id": "appClient", "purpose": "app",
                 "recovery": {
                     "401_policy": "refresh_session_once_then_replay_once",
                     "403_policy": "reject_no_refresh", "single_flight_refresh": True,
                     "max_replay_per_request": 1,
                 }},
            ],
        })
        self.fixture.write_json("error-to-ui-state.yaml", {
            "schema_version": 1, "document_type": "error-to-ui-state",
            "blueprint_sha256": BASELINE_SHA,
            "mappings": [{
                "id": "ERR.VALIDATION_FAILED", "backend_code": "VALIDATION_FAILED",
                "frontend_error_type": "validation-error", "ui_state": "validation-error",
                "user_message_ref": "MSG.VALIDATION_FAILED",
            }],
        })
        # user-message-catalog exists but omits the referenced message
        self.fixture.write_json("user-message-catalog.yaml", {
            "schema_version": 1, "document_type": "user-message-catalog",
            "blueprint_sha256": BASELINE_SHA,
            "messages": [{"id": "MSG.OTHER", "text_zh": "其他", "context": "toast",
                          "risk_level": "low", "allows_ai_rewrite": True}],
        })
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertTrue(any("MSG.VALIDATION_FAILED" in e for e in errors))

    def test_gate_passes_with_valid_phase5_artifacts(self) -> None:
        self.fixture.write_json("api-requirement-registry.yaml", {
            "schema_version": 1, "document_type": "api-requirement-registry",
            "blueprint_sha256": BASELINE_SHA,
            "requirements": [{"id": "API_REQ.BUC.CREATE", "type": "command", "classification": "COMMAND",
                              "status": "PROPOSED", "source": {"page": "PAGE.BUC"},
                              "expected_errors": ["VALIDATION_FAILED"]}],
        })
        self._write_valid_phase5()
        errors = self.validator._cross_check_api_http_client_governance(self.fixture.root, self._documents())
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
