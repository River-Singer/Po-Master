#!/usr/bin/env python3
"""Scan frontend security across 12 concern dimensions (PR2 security).

Covers the 12 security test categories from `04-security-protocol.md`:

- xss-output-encoding
- csrf-protection
- csp-security-headers
- authentication-token-lifecycle
- authorization-frontend-backend-boundary
- input-validation-output-sanitization
- sensitive-data-masking
- dependency-supply-chain
- transport-security
- third-party-execution
- client-storage-security
- error-information-disclosure

Each dimension exposes 1-4 placeholder scanner categories that default to
``NOT_RUN``. The scanner is runnable today, returns placeholders with structured
metrics and a note explaining what tool to wire in. The security gate in
``validate_frontend_delivery._cross_check_security`` reads this file and
fail-closes only on ``status=BLOCKED``; ``NOT_RUN`` does not block (mid-stage spec
injection, post-scan measurement).

Output: ``outputs/frontend/20_verified/security-scan-results.yaml``. Dry-run by
default; ``--confirm`` writes the results atomically and validates them against
``document-contracts.json``.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
RESULTS_PATH = "outputs/frontend/20_verified/security-scan-results.yaml"

# Severity ordering for overall_status. NOT_RUN is the baseline; BLOCKED wins.
_SEVERITY = {"NOT_RUN": 0, "PASS": 1, "WARNING": 2, "BLOCKED": 3}


class SecurityScanError(ValueError):
    """Raised when the security scan cannot proceed."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise SecurityScanError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return None
    if not isinstance(value, dict):
        raise SecurityScanError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SecurityScanError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise SecurityScanError("document-contracts.json 根节点必须是对象")
    return contracts


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise SecurityScanError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - 安全扫描结果绑定蓝图"
    )


def _placeholder_category(category_id: str, note: str) -> dict[str, Any]:
    return {"id": category_id, "status": "NOT_RUN", "metrics": {}, "note": note}


# Notes reference the category list defined in PR2 research/pr2-security-catalog.md.
_SECURITY_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("SEC-01-xss-dangerous-sink", "检测 v-html/innerHTML/dangerouslySetInnerHTML/eval/事件处理器等危险 sink；建议接入 eslint-plugin-security / Semgrep"),
    ("SEC-01-xss-trusted-types-missing", "检测缺少 Trusted Types policy 的危险 sink 调用；建议接入自定义 ESLint / tsec"),
    ("SEC-01-xss-sanitizer-usage", "检测富文本渲染是否使用白名单 sanitizer；建议接入 DOMPurify 配置审计"),
    ("SEC-02-csrf-state-changing-without-token", "扫描状态变更请求缺少 CSRF token；建议接入自定义 ESLint / Burp Suite"),
    ("SEC-02-csrf-samesite-misconfiguration", "扫描 Cookie 未正确设置 SameSite/Secure；建议接入 DevTools / cookiescan"),
    ("SEC-02-csrf-token-in-url", "扫描 URL 中携带 CSRF/token 参数；建议接入 Semgrep / 自定义规则"),
    ("SEC-03-csp-missing-or-unsafe", "检测 CSP 缺失或包含 unsafe-inline/eval；建议接入 Google CSP Evaluator / Observatory"),
    ("SEC-03-security-headers-missing", "检测核心安全响应头缺失；建议接入 Mozilla Observatory / securityheaders"),
    ("SEC-03-permissions-policy-too-permissive", "检测 Permissions-Policy 未限制高风险能力；建议接入自定义 header scan"),
    ("SEC-04-token-in-localstorage", "检测 token/sessionId 存入 localStorage/sessionStorage；建议接入自定义 ESLint / gitleaks"),
    ("SEC-04-token-in-url", "检测 URL 中传递 token/secret；建议接入 Semgrep / 自定义规则"),
    ("SEC-04-hardcoded-secret", "检测源码中硬编码凭据；建议接入 gitleaks / trufflehog"),
    ("SEC-04-unsafe-logout", "检测登出未清理内存/Worker/订阅；建议接入 E2E 审计"),
    ("SEC-05-ui-only-authorization", "检测仅前端隐藏按钮/menu 的硬编码权限；建议接入 Semgrep / 自定义规则"),
    ("SEC-05-sensitive-field-no-masking", "检测敏感字段未脱敏；建议接入数据流审计 / E2E"),
    ("SEC-05-unauthorized-url-accessible", "E2E 验证无权限用户访问受保护 URL；建议接入 Playwright/Cypress"),
    ("SEC-06-open-redirect", "检测未校验的跳转目标；建议接入 Semgrep / eslint-plugin-security"),
    ("SEC-06-unvalidated-input-to-sink", "检测输入直接进入 eval/innerHTML/URL/style；建议接入 Semgrep / ESLint"),
    ("SEC-06-file-upload-type-missing", "检测文件上传缺少类型校验；建议接入代码审查 / 自定义规则"),
    ("SEC-06-sensitive-param-in-url", "检测 URL 中携带敏感参数；建议接入自定义规则"),
    ("SEC-07-sensitive-value-in-console", "检测 console/debug 输出敏感值；建议接入自定义 ESLint"),
    ("SEC-07-sensitive-value-in-url", "检测 URL 中暴露 PII；建议接入自定义规则 / E2E"),
    ("SEC-07-sensitive-value-in-log", "检测日志/监控 payload 中未脱敏；建议接入 Sentry sanitizeKeys 审计"),
    ("SEC-07-missing-mask-on-pii", "检测 PII 字段组件缺少 mask；建议接入组件库审计 / E2E"),
    ("SEC-08-vulnerable-dependency", "SCA 扫描高严重 CVE；建议接入 npm audit / Snyk / Dependabot"),
    ("SEC-08-missing-sri", "检测外部 script/link 缺少 integrity；建议接入自定义 HTML 解析"),
    ("SEC-08-untrusted-registry", "检测未授权 registry 配置；建议接入 .npmrc/package.json 审计"),
    ("SEC-08-deprecated-dependency", "检测 deprecated/未维护依赖；建议接入 npm outdated / depcheck"),
    ("SEC-09-mixed-content", "检测 HTTPS 页面加载 HTTP 资源；建议接入 Playwright/CSP 报告"),
    ("SEC-09-hsts-missing", "检测 HSTS 缺失或 max-age 不足；建议接入 Mozilla Observatory / SSL Labs"),
    ("SEC-09-insecure-websocket", "检测 HTTPS 页面使用 ws://；建议接入 Playwright / 自定义规则"),
    ("SEC-09-certificate-validation-disabled", "检测代码禁用 TLS 校验；建议接入 Semgrep / ESLint"),
    ("SEC-10-unsanitized-postmessage", "检测 postMessage 未校验 origin/data；建议接入 Semgrep / ESLint"),
    ("SEC-10-iframe-sandbox-missing", "检测 iframe 缺少/过宽 sandbox；建议接入 HTML 解析 / Semgrep"),
    ("SEC-10-third-party-script-no-sri", "检测第三方 script 缺少 SRI；建议接入 HTML 解析"),
    ("SEC-10-clickjacking-vulnerable", "检测缺少 X-Frame-Options/frame-ancestors；建议接入 header scan / Observatory"),
    ("SEC-11-credential-in-storage", "检测凭据持久化到脚本可读存储；建议接入自定义 ESLint"),
    ("SEC-11-storage-no-schema-validation", "检测读取存储后未校验；建议接入自定义规则"),
    ("SEC-11-storage-missing-cleanup", "检测注销/切换未清理存储；建议接入 E2E 审计"),
    ("SEC-11-storage-as-authority", "检测用存储值证明身份/权限；建议接入 Semgrep / 自定义规则"),
    ("SEC-12-stack-trace-in-ui", "检测 UI 展示堆栈/原始错误；建议接入自定义规则 / E2E"),
    ("SEC-12-sensitive-in-error-payload", "检测错误上报 payload 未脱敏；建议接入 Sentry 配置审计"),
    ("SEC-12-verbose-error-differentiation", "检测错误提示泄露权限/存在性；建议接入 E2E 断言"),
    ("SEC-12-error-boundary-leak", "检测 Error Boundary 展示原始异常；建议接入自定义规则 / E2E"),
)


def _overall_status(categories: list[dict[str, Any]]) -> str:
    worst = "NOT_RUN"
    for category in categories:
        status = category.get("status", "NOT_RUN")
        if _SEVERITY.get(status, 0) > _SEVERITY.get(worst, 0):
            worst = status
    return worst


def scan_frontend_security(root: Path) -> dict[str, Any]:
    """Run the 43-category security scan and return the structured results dict.

    Reads the blueprint baseline for ``blueprint_sha256``. All 43 categories return
    ``NOT_RUN`` placeholders. Does NOT write to disk; use ``--confirm`` via
    :func:`main`.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BASELINE_PATH).parts))
    if not isinstance(baseline, dict):
        raise SecurityScanError(
            "blueprint-baseline.yaml 不存在或无法解析 - 安全扫描结果绑定蓝图，需先 prepare"
        )
    baseline_sha = _baseline_sha(baseline)
    categories = [_placeholder_category(cat_id, note) for cat_id, note in _SECURITY_CATEGORIES]
    return {
        "schema_version": 1,
        "document_type": "security-scan-results",
        "blueprint_sha256": baseline_sha,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": _overall_status(categories),
        "categories": categories,
        "tooling": {
            "xss": "none (placeholder; hook for ESLint/Semgrep/DOMPurify audit)",
            "csrf": "none (placeholder; hook for ESLint/Burp Suite/cookie audit)",
            "csp": "none (placeholder; hook for CSP Evaluator/Observatory/header scan)",
            "authentication": "none (placeholder; hook for secret scanner/token lifecycle audit)",
            "authorization": "none (placeholder; hook for Semgrep/E2E role tests)",
            "input_validation": "none (placeholder; hook for Semgrep/input schema fuzzer)",
            "sensitive_data": "none (placeholder; hook for static log/URL scan + E2E masking audit)",
            "supply_chain": "none (placeholder; hook for npm audit/Snyk/SBOM scanner)",
            "transport": "none (placeholder; hook for SSL Labs/Observatory/mixed-content scan)",
            "third_party": "none (placeholder; hook for HTML/Semgrep/postMessage audit)",
            "client_storage": "none (placeholder; hook for ESLint/storage cleanup E2E)",
            "error_disclosure": "none (placeholder; hook for Sentry config/E2E error UI audit)",
        },
    }


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write security-scan-results.yaml (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        results = scan_frontend_security(root)
        overall = results["overall_status"]

        if args.confirm:
            contracts = _load_contracts()
            errors = list(validate_document("security-scan-results", results, contracts))
            if errors:
                raise SecurityScanError("security-scan-results 校验失败: " + "; ".join(errors))
            try:
                resolved, _ = resolve_output_path(root, RESULTS_PATH)
            except OutputPathError as exc:
                raise SecurityScanError(str(exc)) from exc
            payload = _canonical(results)
            resolved.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".stage", dir=resolved.parent)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, resolved)
            finally:
                Path(temporary).unlink(missing_ok=True)

        print(json.dumps({
            "ok": overall != "BLOCKED",
            "dry_run": not args.confirm,
            "overall_status": overall,
            "results": results,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if overall != "BLOCKED" else 1
    except (SecurityScanError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
