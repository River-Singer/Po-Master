#!/usr/bin/env python3
"""Static scanner for the 10 AI forbidden coding behaviors.

The AI forbidden list (doc/.archive/log-20260730.md + log-20260730-3.md):

1. 未查注册表建组件 (create component without registry check)
2. 未经批准装依赖 (install dependency without approval)
3. 页面直接引用底层库 (page directly imports low-level library)
4. 在 Page 写业务规则 (business rules in page files)
5. !important 修样式 (!important style fixes)
6. watchEffect 提交写请求 (watchEffect submits write request)
7. 拦截器递归 (interceptor recursion)
8. 无限重试 (infinite retry)
9. 同时保留新旧实现 (keep old and new implementations simultaneously)
10. 自行改基础架构 (modify base architecture without approval)

This scanner detects at least five of the above. It is designed for the
maintain/audit phase: it reads source files, the component registry, the
dependency registry, and the migration ledger, then emits a JSON violation
list. By default it is dry-run; use ``--confirm`` to write a machine-readable
report to ``outputs/frontend/20_verified/ai-coding-violations.yaml``.
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from scan_shared import is_test_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"

COMPONENT_REGISTRY_PATH = "outputs/frontend/10_planned/component-registry.yaml"
DEPENDENCY_REGISTRY_PATH = "outputs/frontend/10_planned/dependency-registry.yaml"
MIGRATION_LEDGER_PATH = "outputs/frontend/10_planned/migration-ledger.yaml"
AI_CODING_FORBIDDEN_RULES_PATH = "outputs/frontend/10_planned/ai-coding-forbidden-rules.yaml"
OUTPUT_PATH = "outputs/frontend/20_verified/ai-coding-violations.yaml"

_SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".mts"}

# Rule 1 (component-not-in-registry) only inspects UI component files. Utility
# modules (src/shared/lib, vendor adapters like src/shared/grid) and non-component
# suffixes (.ts/.js) are not components, so the canonical component dirs are
# whitelisted below (src/components + src/ui kept as conventional fallbacks).
_COMPONENT_DIRS = ("src/shared/ui/", "src/shared/h5-ui/", "src/components/", "src/ui/")
_COMPONENT_SUFFIXES = {".vue", ".tsx", ".jsx"}
# 测试文件排除口径统一走 scan_shared.is_test_path（文件名 + __tests__ 目录段），
# 见 doc/pomaster-retrospective.md §7.4。

_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s*|import\s*\(?\s*|export\s+[^;]*from\s*)['\"]([^'\"]+)['\"]""",
    re.MULTILINE,
)

_WRITE_METHODS = {"post", "put", "patch", "delete", "save", "submit", "create", "update", "add", "remove"}


class AiCodingScannerError(ValueError):
    """Raised when the AI-coding violation scan cannot proceed."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise AiCodingScannerError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise AiCodingScannerError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AiCodingScannerError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise AiCodingScannerError("document-contracts.json 根节点必须是对象")
    return contracts


def _source_files(root: Path) -> list[Path]:
    src = root / "src"
    if not src.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in _SOURCE_SUFFIXES:
            continue
        if "node_modules" in path.parts or "__pycache__" in path.parts:
            continue
        files.append(path)
    return files


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _registered_component_ids(root: Path) -> set[str]:
    registry = _load_json(root.joinpath(*Path(COMPONENT_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return set()
    ids: set[str] = set()
    for component in registry.get("components", []) or []:
        if not isinstance(component, dict):
            continue
        if isinstance(component.get("capability_id"), str):
            ids.add(component["capability_id"])
        if isinstance(component.get("id"), str):
            ids.add(component["id"])
        # 组件实现名（对应 src 文件 stem / 导出符号）。capability_id 是语义 id
        # （如 CONTROL.BUTTON），不是文件名；gate 检查的是实现名（如 MasterButton）。
        canonical = component.get("canonical_implementation")
        if isinstance(canonical, dict) and isinstance(canonical.get("component"), str):
            ids.add(canonical["component"])
        for impl in component.get("implementations", []) or []:
            if isinstance(impl, dict) and isinstance(impl.get("component"), str):
                ids.add(impl["component"])
    return ids


def _approved_dependencies(root: Path) -> set[str]:
    registry = _load_json(root.joinpath(*Path(DEPENDENCY_REGISTRY_PATH).parts))
    if not isinstance(registry, dict):
        return set()
    approved: set[str] = set()
    for dep in registry.get("dependencies", []) or []:
        if not isinstance(dep, dict):
            continue
        name = dep.get("name") or dep.get("package")
        if not isinstance(name, str):
            continue
        status = dep.get("status")
        category = dep.get("category")
        if status == "approved" or category == "approved":
            approved.add(name)
    return approved


def _active_rule_ids(root: Path) -> set[str] | None:
    """Read ai-coding-forbidden-rules.yaml active rule_ids (字典化).

    Returns the set of rule_ids with status=="active", or None when the registry
    is absent (backward compatible: None means "scan all hardcoded rules").
    """
    registry = _load_json(root.joinpath(*Path(AI_CODING_FORBIDDEN_RULES_PATH).parts))
    if not isinstance(registry, dict):
        return None
    active: set[str] = set()
    for rule in registry.get("rules", []) or []:
        if not isinstance(rule, dict):
            continue
        rule_id = rule.get("rule_id")
        if rule.get("status") == "active" and isinstance(rule_id, str) and rule_id:
            active.add(rule_id)
    return active


def _migration_old_items(root: Path) -> list[dict[str, Any]]:
    ledger = _load_json(root.joinpath(*Path(MIGRATION_LEDGER_PATH).parts))
    if not isinstance(ledger, dict):
        return []
    items: list[dict[str, Any]] = []
    for item in ledger.get("items", []) or []:
        if isinstance(item, dict) and item.get("legacy_remaining", 0) > 0:
            items.append(item)
    return items


def _line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _excerpt(text: str, offset: int) -> str:
    line = text.count("\n", 0, offset)
    lines = text.splitlines()
    if line < len(lines):
        return lines[line].strip()
    return ""


# Rule 1: component created without registry entry.
def _scan_unregistered_components(root: Path, violations: list[dict[str, Any]]) -> None:
    registered = _registered_component_ids(root)
    for path in _source_files(root):
        relative = _relative(root, path)
        # Only check UI component files (pages are allowed to be local). Utility
        # modules under src/shared/lib and vendor adapters (src/shared/grid,
        # src/shared/element-plus) are not components and are excluded by the
        # directory whitelist + component-suffix + test-file filters below.
        if not relative.startswith(_COMPONENT_DIRS):
            continue
        if path.suffix.lower() not in _COMPONENT_SUFFIXES:
            continue
        if is_test_path(relative):
            continue
        stem = path.stem
        if stem in registered:
            continue
        # Extract exported component name as a heuristic.
        text = path.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"(?:export\s+default\s+function\s+|export\s+function\s+|export\s+const\s+)(\w+)", text)
        exported_name = match.group(1) if match else stem
        if exported_name in registered:
            continue
        violations.append({
            "file": relative,
            "line": 1,
            "rule": "component-not-in-registry",
            "severity": "blocker",
            "excerpt": exported_name,
            "reason": f"组件文件 {exported_name} 未在 component-registry 登记；禁止未查注册表自造组件。",
        })


# Rule 2: dependency not approved.
def _scan_unapproved_dependencies(root: Path, violations: list[dict[str, Any]]) -> None:
    approved = _approved_dependencies(root)
    package_json = root / "package.json"
    if not package_json.is_file():
        return
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return
    if not isinstance(data, dict):
        return
    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            deps.update(section)
    for name, _version in deps.items():
        if name not in approved:
            violations.append({
                "file": "package.json",
                "line": 1,
                "rule": "dependency-not-approved",
                "severity": "blocker",
                "excerpt": name,
                "reason": f"依赖 {name} 未在 dependency-registry 中批准；禁止未经批准安装依赖。",
            })


# Rule 3: direct low-level vendor import in page/feature (covered by unauthorized vendor scanner).
def _scan_direct_vendor_in_pages(root: Path, violations: list[dict[str, Any]]) -> None:
    try:
        import scan_unauthorized_vendor_usage as vendor_scanner  # noqa: E402
        for item in vendor_scanner.scan_unauthorized_vendor_usage(root):
            violations.append({
                "file": item["file"],
                "line": item["line"],
                "rule": "direct-vendor-import-in-page",
                "severity": "blocker",
                "excerpt": item["specifier"],
                "reason": item["reason"],
            })
    except Exception as exc:  # noqa: BLE001
        violations.append({
            "file": "scan_unauthorized_vendor_usage",
            "line": 0,
            "rule": "direct-vendor-import-in-page",
            "severity": "warning",
            "excerpt": "",
            "reason": f"无法复用 vendor usage scanner: {exc}",
        })


# Rule 4: business rules in page files.
def _scan_business_rules_in_pages(root: Path, violations: list[dict[str, Any]]) -> None:
    page_roots = ("src/pages/", "src/views/", "src/features/")
    # 低歧义业务词保留子串匹配；order/reject/approve 单词歧义过大（列序
    # column order、审批动作按钮 approve 均为常见非业务用法），单独出现不
    # 作为业务规则证据，只认复合业务标识（orderStatus/rejectAction/...），
    # 词边界匹配（doc/pomaster-retrospective.md §7.3 + 裁定 D3）。
    business_terms = {"payment", "invoice", "refund", "approval"}
    business_compound_re = re.compile(
        r"(?<![a-z_])(?:"
        r"order[._]?(?:status|amount|type|no|item)"
        r"|reject[._]?(?:action|reason|button|dialog)"
        r"|approve[._]?(?:action|status|button|workflow)"
        r"|approval[._]?(?:status|flow)"
        r")(?![a-z_])"
    )
    for path in _source_files(root):
        relative = _relative(root, path)
        if not any(relative.startswith(prefix) for prefix in page_roots):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        # Detect switch/if-else with business terms.
        for match in re.finditer(r"\b(if|else\s+if|switch)\s*\(", text, re.IGNORECASE):
            block_start = match.end()
            paren = 1
            index = block_start
            while index < len(text) and paren > 0:
                if text[index] == "(":
                    paren += 1
                elif text[index] == ")":
                    paren -= 1
                index += 1
            condition = text[block_start:index - 1].lower()
            if any(term in condition for term in business_terms) or business_compound_re.search(condition):
                violations.append({
                    "file": relative,
                    "line": _line_at(text, match.start()),
                    "rule": "business-rule-in-page",
                    "severity": "warning",
                    "excerpt": _excerpt(text, match.start()),
                    "reason": "Page 文件包含业务规则判断（如 order/payment/approval 分支），应将业务规则下沉到 domain/service/hook，禁止在 Page 写业务规则。",
                })


# Rule 5: !important in CSS.
def _scan_important_in_css(root: Path, violations: list[dict[str, Any]]) -> None:
    try:
        import scan_css_violations as css_scanner  # noqa: E402
        for item in css_scanner.scan_css_violations(root):
            if item["rule"] == "no-important":
                violations.append({
                    "file": item["file"],
                    "line": item["line"],
                    "rule": "important-style-fix",
                    "severity": "blocker",
                    "excerpt": item["excerpt"],
                    "reason": item["reason"],
                })
    except Exception as exc:  # noqa: BLE001
        violations.append({
            "file": "scan_css_violations",
            "line": 0,
            "rule": "important-style-fix",
            "severity": "warning",
            "excerpt": "",
            "reason": f"无法复用 CSS scanner: {exc}",
        })


# Rule 6: watchEffect submitting write requests.
def _scan_watch_effect_writes(root: Path, violations: list[dict[str, Any]]) -> None:
    watch_re = re.compile(r"\bwatchEffect\s*\(", re.IGNORECASE)
    write_call_re = re.compile(r"\.(?:" + "|".join(_WRITE_METHODS) + r")\s*\(", re.IGNORECASE)
    for path in _source_files(root):
        relative = _relative(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in watch_re.finditer(text):
            # Naive block extraction: find matching ) for the watchEffect call.
            start = match.end()
            paren = 1
            index = start
            while index < len(text) and paren > 0:
                if text[index] == "(":
                    paren += 1
                elif text[index] == ")":
                    paren -= 1
                index += 1
            block = text[start:index]
            if write_call_re.search(block):
                violations.append({
                    "file": relative,
                    "line": _line_at(text, match.start()),
                    "rule": "watch-effect-write-request",
                    "severity": "blocker",
                    "excerpt": _excerpt(text, match.start()),
                    "reason": "watchEffect 内提交写请求（POST/PUT/PATCH/DELETE）；副作用必须显式由用户事件触发，禁止在 watchEffect 中自动提交写请求。",
                })


# Rule 7: interceptor recursion.
def _scan_interceptor_recursion(root: Path, violations: list[dict[str, Any]]) -> None:
    interceptor_re = re.compile(r"interceptors\.(?:request|response)\.(?:use|eject)", re.IGNORECASE)
    recursive_re = re.compile(r"\b(?:axios|httpClient|client)\s*\.\s*interceptors", re.IGNORECASE)
    for path in _source_files(root):
        relative = _relative(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in interceptor_re.finditer(text):
            line_start = text.rfind("\n", 0, match.start()) + 1
            line_end = text.find("\n", match.end())
            line = text[line_start:line_end]
            if recursive_re.search(line) and match.group(0).lower().startswith("interceptors"):
                violations.append({
                    "file": relative,
                    "line": _line_at(text, match.start()),
                    "rule": "interceptor-recursion",
                    "severity": "blocker",
                    "excerpt": line.strip(),
                    "reason": "拦截器内引用自身或再次注册拦截器，可能导致递归调用；禁止拦截器递归。",
                })


# Rule 8: infinite retry (retry without max or max > 10).
def _scan_infinite_retry(root: Path, violations: list[dict[str, Any]]) -> None:
    retry_re = re.compile(r"retry\s*:\s*(\d+|true)\b", re.IGNORECASE)
    max_retry_re = re.compile(r"max(?:Retry|Retries|Attempts?)\s*:\s*(\d+)\b", re.IGNORECASE)
    for path in _source_files(root):
        relative = _relative(root, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in retry_re.finditer(text):
            value = match.group(1).lower()
            if value == "true":
                violations.append({
                    "file": relative,
                    "line": _line_at(text, match.start()),
                    "rule": "infinite-retry",
                    "severity": "blocker",
                    "excerpt": _excerpt(text, match.start()),
                    "reason": "检测到无限重试配置（retry: true）；必须设置有限 maxRetries。",
                })
        for match in max_retry_re.finditer(text):
            max_value = int(match.group(1))
            if max_value > 10:
                violations.append({
                    "file": relative,
                    "line": _line_at(text, match.start()),
                    "rule": "infinite-retry",
                    "severity": "warning",
                    "excerpt": _excerpt(text, match.start()),
                    "reason": f"maxRetry={max_value} 过大，疑似无限重试；请限制为合理次数。",
                })


# Rule 9: keep old and new implementations simultaneously.
def _scan_old_new_implementations(root: Path, violations: list[dict[str, Any]]) -> None:
    for item in _migration_old_items(root):
        item_name = item.get("item", "")
        if not isinstance(item_name, str) or not item_name:
            continue
        # Extract old component/class names from the migration item description.
        old_names = re.findall(r"(?:old|legacy)\s+(?:\w+\s+)?(\w+)", item_name, re.IGNORECASE)
        if not old_names:
            old_names = [item_name]
        for old_name in old_names:
            for path in _source_files(root):
                relative = _relative(root, path)
                text = path.read_text(encoding="utf-8", errors="replace")
                # Simple reference detection (import or usage).
                pattern = re.compile(r"\b" + re.escape(old_name) + r"\b")
                for match in pattern.finditer(text):
                    violations.append({
                        "file": relative,
                        "line": _line_at(text, match.start()),
                        "rule": "old-new-implementation-coexist",
                        "severity": "blocker",
                        "excerpt": _excerpt(text, match.start()),
                        "reason": f"迁移项 '{item_name}' 的旧实现 {old_name} 仍有引用；迁移必须清零旧引用，禁止同时保留新旧实现。",
                    })
                    break


# Rule 10: modify base architecture without approval.
def _scan_base_architecture_changes(root: Path, violations: list[dict[str, Any]]) -> None:
    base_dirs = ("src/shared/", "src/core/", "src/styles/")
    for path in _source_files(root):
        relative = _relative(root, path)
        if not any(relative.startswith(prefix) for prefix in base_dirs):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        # Heuristic: direct low-level API client creation or global state mutation.
        if re.search(r"\bcreate[A-Z]\w*Client\b|\bnew\s+Axios\b", text):
            violations.append({
                "file": relative,
                "line": 1,
                "rule": "base-architecture-modified",
                "severity": "warning",
                "excerpt": "",
                "reason": f"基础架构文件 {relative} 疑似创建新的底层客户端/全局状态；修改基础架构必须经过审批并登记架构约束。",
            })


SCANNERS: tuple[tuple[str, Any], ...] = (
    ("component-not-in-registry", _scan_unregistered_components),
    ("dependency-not-approved", _scan_unapproved_dependencies),
    ("direct-vendor-import-in-page", _scan_direct_vendor_in_pages),
    ("business-rule-in-page", _scan_business_rules_in_pages),
    ("important-style-fix", _scan_important_in_css),
    ("watch-effect-write-request", _scan_watch_effect_writes),
    ("interceptor-recursion", _scan_interceptor_recursion),
    ("infinite-retry", _scan_infinite_retry),
    ("old-new-implementation-coexist", _scan_old_new_implementations),
    ("base-architecture-modified", _scan_base_architecture_changes),
)


def scan_ai_coding_violations(root: Path) -> list[dict[str, Any]]:
    """Scan source for AI forbidden behaviors and return a sorted violation list.

    字典化：读 ai-coding-forbidden-rules.yaml 的 active rule_id，只扫描 active
    规则（deprecated/removed 被跳过）。registry 缺失时扫描全部（向后兼容）。
    """
    root = root.resolve()
    violations: list[dict[str, Any]] = []
    active_rule_ids = _active_rule_ids(root)
    for rule_id, scanner in SCANNERS:
        if active_rule_ids is not None and rule_id not in active_rule_ids:
            continue
        try:
            scanner(root, violations)
        except Exception as exc:  # noqa: BLE001
            violations.append({
                "file": "scanner",
                "line": 0,
                "rule": rule_id,
                "severity": "warning",
                "excerpt": "",
                "reason": f"扫描规则 {rule_id} 执行失败: {exc}",
            })
    return sorted(violations, key=lambda item: (item["file"], item["line"], item["rule"]))


def _build_report(violations: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "document_type": "ai-coding-violations",
        "rules_checked": [rule_id for rule_id, _ in SCANNERS],
        "violation_count": len(violations),
        "violations": violations,
    }


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the report to outputs/frontend/20_verified/ai-coding-violations.yaml (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        violations = scan_ai_coding_violations(root)
        report = _build_report(violations)
        if args.confirm:
            try:
                resolved, _ = resolve_output_path(root, OUTPUT_PATH)
            except OutputPathError as exc:
                raise AiCodingScannerError(str(exc)) from exc
            payload = _canonical(report)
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
            "ok": not violations,
            "dry_run": not args.confirm,
            "rules_checked": report["rules_checked"],
            "violation_count": len(violations),
            "violations": violations,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if not violations else 1
    except (AiCodingScannerError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
