#!/usr/bin/env python3
"""Scan migration ledger items for remaining old references.

Reads ``outputs/frontend/10_planned/migration-ledger.yaml`` and counts remaining
references to old implementations in the source tree by category:

- components (imports/usages of the old component name)
- css (old CSS class names or files)
- store (old store/composable imports or pinia ids)
- api (old API client or endpoint paths)
- tests (old test files or describe blocks)
- routes (old route paths or names)
- types (old type/interface imports)

Outputs the zero_reference_categories counts and whether the migration is
closed. By default it is a dry-run; use ``--confirm`` to update the ledger file
with the computed counts and a proof summary.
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
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
LEDGER_PATH = "outputs/frontend/10_planned/migration-ledger.yaml"

_SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".mts", ".css", ".scss", ".less"}

_CATEGORIES = ("components", "css", "store", "api", "tests", "routes", "types")

# File/dir name patterns associated with each category.
_CATEGORY_PATTERNS: dict[str, tuple[str, ...]] = {
    "components": ("components", "shared", "ui", "widgets"),
    "css": (".css", ".scss", ".less", "styles"),
    "store": ("store", "stores", "pinia", "composables"),
    "api": ("api", "services", "clients", "requests"),
    "tests": ("test", "spec", "__tests__", ".test.", ".spec."),
    "routes": ("routes", "router", "pages", "views"),
    "types": ("types", "models", "interfaces"),
}


class MigrationCompletionError(ValueError):
    """Raised when the migration completion scan cannot proceed."""


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MigrationCompletionError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MigrationCompletionError(f"{path} 根节点必须是对象")
    return value


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MigrationCompletionError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise MigrationCompletionError("document-contracts.json 根节点必须是对象")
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


def _extract_old_names(item: dict[str, Any]) -> list[str]:
    """Return a list of old names to search for from a migration item."""
    item_text = item.get("item", "")
    if not isinstance(item_text, str):
        return []
    names: list[str] = []
    # Pattern: "OldName -> NewName" or "old OldName -> new NewName"
    for match in re.finditer(r"(?:\bold\s+)?(\w+)\s*[-=]>\s*(?:\bnew\s+)?(\w+)", item_text, re.IGNORECASE):
        names.append(match.group(1))
    # Fallback: quoted/upper camel words that look like identifiers.
    if not names:
        names = re.findall(r"\b[A-Z][a-zA-Z0-9]+\b", item_text)
    if not names:
        words = [w for w in re.findall(r"\b\w+\b", item_text) if len(w) > 2]
        if words:
            names = [words[0]]
    return [n for n in names if n]


def _categorize_path(relative: str) -> str:
    lower = relative.lower()
    for category, patterns in _CATEGORY_PATTERNS.items():
        if any(pattern.lower() in lower for pattern in patterns):
            return category
    return "components"


def _count_references(root: Path, old_names: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {category: 0 for category in _CATEGORIES}
    if not old_names:
        return counts
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(name) for name in old_names) + r")\b")
    for path in _source_files(root):
        relative = _relative(root, path)
        category = _categorize_path(relative)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        matches = list(pattern.finditer(text))
        if matches:
            counts[category] += len(matches)
    return counts


def scan_migration_completion(root: Path) -> list[dict[str, Any]]:
    """Scan migration ledger and return one result row per item.

    Each row contains the old reference counts per category, the total,
    and whether the zero-reference proof passes.
    """
    root = root.resolve()
    ledger = _load_json(root.joinpath(*Path(LEDGER_PATH).parts))
    if not isinstance(ledger, dict):
        raise MigrationCompletionError("migration-ledger.yaml 不存在或无法解析")
    items = ledger.get("items")
    if not isinstance(items, list):
        raise MigrationCompletionError("migration-ledger 缺少 items 数组")

    results: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        old_names = _extract_old_names(item)
        counts = _count_references(root, old_names)
        total = sum(counts.values())
        legacy_remaining = item.get("legacy_remaining", 0)
        zero_verified = bool(item.get("zero_reference_verified"))
        # If the ledger says zero but we found references, it is inconsistent.
        if zero_verified and total > 0:
            blockers = [f"zero_reference_verified=true 但实际发现 {total} 处旧引用"]
        elif total > 0:
            blockers = [f"剩余 {total} 处旧引用未清零"]
        else:
            blockers = []
        results.append({
            "item": item.get("item", ""),
            "old_names": old_names,
            "zero_reference_categories": counts,
            "legacy_remaining": total,
            "ledger_legacy_remaining": legacy_remaining,
            "zero_reference_verified": zero_verified,
            "closed": total == 0 and zero_verified,
            "blockers": blockers,
        })
    return results


def _update_ledger(root: Path, results: list[dict[str, Any]]) -> dict[str, Any]:
    """Return an updated migration-ledger document with counts and proof."""
    ledger = _load_json(root.joinpath(*Path(LEDGER_PATH).parts))
    if not isinstance(ledger, dict):
        raise MigrationCompletionError("migration-ledger.yaml 不存在或无法解析")
    items = ledger.get("items")
    if not isinstance(items, list):
        raise MigrationCompletionError("migration-ledger 缺少 items 数组")

    updated_items: list[dict[str, Any]] = []
    for item, result in zip(items, results):
        if not isinstance(item, dict):
            updated_items.append(item)
            continue
        updated = dict(item)
        updated["legacy_remaining"] = result["legacy_remaining"]
        updated["zero_reference_categories"] = result["zero_reference_categories"]
        updated["zero_reference_verified"] = result["zero_reference_verified"] and result["legacy_remaining"] == 0
        updated["zero_reference_proof"] = {
            "scan_command": "python pomaster/components/what-frontend-coding-should-do/scripts/scan_migration_completion.py --confirm",
            "scan_result_path": LEDGER_PATH,
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }
        updated_items.append(updated)
    updated_ledger = dict(ledger)
    updated_ledger["items"] = updated_items
    return updated_ledger


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Update migration-ledger.yaml with counts (default: dry-run).")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    try:
        root = args.project_root.resolve()
        results = scan_migration_completion(root)
        all_closed = all(r["closed"] for r in results)
        any_blockers = any(r["blockers"] for r in results)

        if args.confirm:
            updated_ledger = _update_ledger(root, results)
            contracts = _load_contracts()
            errors = list(validate_document("migration-ledger", updated_ledger, contracts))
            if errors:
                raise MigrationCompletionError("更新后的 migration-ledger 校验失败: " + "; ".join(errors))
            try:
                resolved, _ = resolve_output_path(root, LEDGER_PATH)
            except OutputPathError as exc:
                raise MigrationCompletionError(str(exc)) from exc
            payload = _canonical(updated_ledger)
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
            "ok": all_closed and not any_blockers,
            "dry_run": not args.confirm,
            "all_closed": all_closed,
            "results": results,
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if all_closed and not any_blockers else 1
    except (MigrationCompletionError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
