#!/usr/bin/env python3
"""Compile the data-model registry and field-semantic registry.

Phase 4 establishes data model layering: API DTO -> Domain Model -> View /
Form / Grid Row / Command / Export. This compiler derives scaffolds from the
api-requirement-registry (request/response fields) and Screen Blueprint field
bindings. The field-semantic registry captures business semantics for each
field.

Outputs:
  outputs/frontend/10_planned/data-model-registry.yaml
  outputs/frontend/10_planned/field-semantic-registry.yaml

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}``.
- For each API requirement, a DTO model and a View model are scaffolded;
  Command models are added for command/async_task/file requirements.
- Field ids are synthesized from requirement id + field name so they are stable.
- Field semantic entries are scaffolded with TODO placeholders for business
  meaning, precision, permission, etc.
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
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402
from validate_frontend_delivery import validate_document  # noqa: E402
from merge_preserving import merge_preserving  # noqa: E402

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
API_REQUIREMENT_PATH = "outputs/frontend/10_planned/api-requirement-registry.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
DATA_MODEL_OUTPUT = "outputs/frontend/10_planned/data-model-registry.yaml"
FIELD_SEMANTIC_OUTPUT = "outputs/frontend/10_planned/field-semantic-registry.yaml"

ID_RE = re.compile(r"[^A-Z0-9_]+", re.IGNORECASE)


class DataModelError(ValueError):
    """Raised when data-model derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DataModelError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise DataModelError(f"{path} 根节点必须是对象")
    return value


def _load_yaml(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise DataModelError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise DataModelError(f"{path} 根节点必须是对象")
    return value


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise DataModelError("blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256")


def _stable_id(*parts: str) -> str:
    cleaned: list[str] = []
    for part in parts:
        if not part:
            continue
        # Preserve dot-separated segments (e.g. API_REQ.A.GET) while sanitizing each.
        segments = [ID_RE.sub("_", seg).strip("_").upper() for seg in str(part).split(".")]
        cleaned.extend(seg for seg in segments if seg)
    return ".".join(cleaned)


def _load_screen_blueprints(root: Path) -> dict[str, dict[str, Any]]:
    blueprints: dict[str, dict[str, Any]] = {}
    sb_dir = root / SCREEN_BLUEPRINTS_DIR
    if not sb_dir.is_dir():
        return blueprints
    for path in sorted(sb_dir.rglob("*.yaml")):
        document = _load_yaml(path)
        if document is None:
            continue
        page = document.get("page")
        if not isinstance(page, dict):
            continue
        page_id = page.get("id")
        if isinstance(page_id, str) and page_id:
            blueprints[page_id] = document
    return blueprints


def _collect_fields(requirement: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract declared request/response field names from an API requirement."""
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for section in ("request_need", "response_need"):
        block = requirement.get(section)
        if not isinstance(block, dict):
            continue
        for field in block.get("fields", []) or []:
            if isinstance(field, str) and field and field not in seen:
                seen.add(field)
                fields.append({"name": field, "section": section})
        for identifier in block.get("identifiers", []) or []:
            if isinstance(identifier, str) and identifier and identifier not in seen:
                seen.add(identifier)
                fields.append({"name": identifier, "section": section, "kind": "identifier"})
    return fields


# PR3 item 11 C: name-based heuristics for monetary/datetime fields. These are
# guesses from the field name only (the api-requirement-registry fields[] are
# plain strings with no type metadata) - they pre-fill what can be safely
# inferred (precision=2 for money) and leave a TODO marker for what the human
# must confirm (currency code, timezone). They do NOT block readiness: the
# page-spec readiness check only inspects business_meaning + type.
_MONEY_KEYWORDS = ("price", "amount", "cost", "fee")
_DATETIME_KEYWORDS = ("date", "time")


def _derive_nullable(field: dict[str, Any], req_type: str | None) -> bool:
    """Heuristic nullable for a scaffolded field-semantic entry (PR3 item 11 C).

    Layer-based heuristic: an identifier (kind="identifier") is the primary key
    -> nullable=False; a write/command-layer field (command/async_task/file
    requirement) is submit-required -> nullable=False; everything else (query/
    realtime read fields, i.e. api_dto/view layer) is nullable=True (the backend
    may legitimately return null). identifier takes priority over the layer rule.
    """
    if field.get("kind") == "identifier":
        return False
    if req_type in {"command", "async_task", "file"}:
        return False
    return True


def _derive_field_heuristics(name: str) -> dict[str, Any]:
    """Heuristically derive unit/precision/currency/timezone from a field name.

    Returns a sparse dict (only the keys that could be guessed) so the scaffolded
    field-semantic entry stays clean. Marked heuristic: the values are name-based
    guesses that do NOT block readiness (readiness only checks business_meaning +
    type). The human confirms the currency code / timezone.
    """
    lower = (name or "").lower()
    extras: dict[str, Any] = {}
    if any(k in lower for k in _MONEY_KEYWORDS):
        extras["precision"] = 2
        extras["currency"] = "TODO: confirm currency code (heuristic: monetary field)"
    if any(k in lower for k in _DATETIME_KEYWORDS):
        extras["timezone"] = "TODO: confirm timezone (heuristic: datetime field)"
    return extras


def _derive_data_model(
    baseline_sha: str,
    api_requirements: dict[str, Any] | None,
    screen_blueprints: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (data-model-registry, field-semantic-registry) documents."""
    models: list[dict[str, Any]] = []
    fields: list[dict[str, Any]] = []
    field_ids: set[str] = set()

    if isinstance(api_requirements, dict):
        for requirement in api_requirements.get("requirements", []) or []:
            if not isinstance(requirement, dict):
                continue
            req_id = requirement.get("id")
            req_type = requirement.get("type")
            source = requirement.get("source", {})
            page_id = source.get("page") if isinstance(source, dict) else None
            if not isinstance(req_id, str) or not req_id:
                continue
            if req_type not in {"query", "command", "async_task", "file", "realtime"}:
                continue

            req_fields = _collect_fields(requirement)
            field_refs = []
            for f in req_fields:
                field_id = _stable_id(req_id, f["name"])
                if field_id not in field_ids:
                    field_ids.add(field_id)
                    # PR3 item 11 C: nullable fixed (identifier -> False, write
                    # layer -> False, read layer -> True) + unit/precision/
                    # currency/timezone name heuristics. The 5 rich columns
                    # (formatter/filter_type/default_width/default_visible/
                    # export_name) are left unset (source has no info) - the
                    # schema marks them optional.
                    field_entry: dict[str, Any] = {
                        "id": field_id,
                        "business_meaning": f"TODO: declare business meaning of {f['name']}",
                        "type": "TODO: declare logical type",
                        "nullable": _derive_nullable(f, req_type),
                        "sensitivity": "public",
                    }
                    field_entry.update(_derive_field_heuristics(f["name"]))
                    fields.append(field_entry)
                field_refs.append({"field_id": field_id, "source_field_id": f["name"]})

            # DTO model (raw backend shape)
            models.append({
                "id": _stable_id(req_id, "DTO"),
                "layer": "api_dto",
                "source_requirement_id": req_id,
                "page_id": page_id if isinstance(page_id, str) else "TODO: declare page",
                "fields": field_refs,
                "mapping_rules": [
                    {"source": ref["source_field_id"], "target": ref["field_id"], "field_id": ref["field_id"]}
                    for ref in field_refs
                ],
                "immutability": "immutable",
                "transform_function": "TODO: declare DTO->domain transform function",
                "description": f"Raw backend payload for {req_id}",
            })

            # Domain model (normalized)
            models.append({
                "id": _stable_id(req_id, "DOMAIN"),
                "layer": "domain",
                "source_requirement_id": req_id,
                "source_model_id": _stable_id(req_id, "DTO"),
                "page_id": page_id if isinstance(page_id, str) else "TODO: declare page",
                "fields": [{"field_id": ref["field_id"]} for ref in field_refs],
                "mapping_to": ["TODO: declare view/form/grid/command/export model ids"],
                "mapping_rules": [
                    {"source": ref["field_id"], "target": ref["field_id"], "field_id": ref["field_id"]}
                    for ref in field_refs
                ],
                "immutability": "copy_on_write",
                "transform_function": "TODO: declare domain->view/form transform function",
                "description": f"Domain model for {req_id}",
            })

            # View model for read requirements
            if req_type == "query":
                models.append({
                    "id": _stable_id(req_id, "VIEW"),
                    "layer": "view",
                    "source_requirement_id": req_id,
                    "source_model_id": _stable_id(req_id, "DOMAIN"),
                    "page_id": page_id if isinstance(page_id, str) else "TODO: declare page",
                    "fields": [{"field_id": ref["field_id"]} for ref in field_refs],
                    "mapping_rules": [
                        {"source": ref["field_id"], "target": ref["field_id"], "field_id": ref["field_id"]}
                        for ref in field_refs
                    ],
                    "immutability": "immutable",
                    "transform_function": "TODO: declare view render transform function",
                    "description": f"View model for {req_id}",
                })

            # Form / Command models for write requirements
            if req_type in {"command", "async_task", "file"}:
                models.append({
                    "id": _stable_id(req_id, "FORM"),
                    "layer": "form",
                    "source_requirement_id": req_id,
                    "source_model_id": _stable_id(req_id, "DOMAIN"),
                    "page_id": page_id if isinstance(page_id, str) else "TODO: declare page",
                    "fields": [{"field_id": ref["field_id"]} for ref in field_refs],
                    "mapping_rules": [
                        {"source": ref["field_id"], "target": ref["field_id"], "field_id": ref["field_id"]}
                        for ref in field_refs
                    ],
                    "immutability": "mutable",
                    "transform_function": "TODO: declare form->command transform function",
                    "description": f"Editable form model for {req_id} (must NOT be api_dto directly)",
                })
                models.append({
                    "id": _stable_id(req_id, "COMMAND"),
                    "layer": "command",
                    "source_requirement_id": req_id,
                    "source_model_id": _stable_id(req_id, "FORM"),
                    "page_id": page_id if isinstance(page_id, str) else "TODO: declare page",
                    "fields": [{"field_id": ref["field_id"]} for ref in field_refs],
                    "mapping_rules": [
                        {"source": ref["field_id"], "target": ref["field_id"], "field_id": ref["field_id"]}
                        for ref in field_refs
                    ],
                    "immutability": "immutable",
                    "transform_function": "TODO: declare command payload transform function",
                    "description": f"Command payload for {req_id}",
                })

    # Add placeholders for Screen Blueprint pages that declare api_requirements but have no derived model.
    for page_id, document in screen_blueprints.items():
        page = document.get("page", {})
        if not isinstance(page, dict):
            continue
        for req_ref in page.get("api_requirements", []) or []:
            if not isinstance(req_ref, str):
                continue
            model_id = _stable_id(req_ref, "DTO")
            if not any(m["id"] == model_id for m in models):
                models.append({
                    "id": model_id,
                    "layer": "api_dto",
                    "source_requirement_id": req_ref,
                    "page_id": page_id,
                    "fields": [],
                    "mapping_rules": [],
                    "immutability": "immutable",
                    "description": f"Placeholder DTO for {req_ref}",
                })

    data_model = {
        "schema_version": 1,
        "document_type": "data-model-registry",
        "blueprint_sha256": baseline_sha,
        "models": sorted(models, key=lambda m: m["id"]),
    }
    field_registry = {
        "schema_version": 1,
        "document_type": "field-semantic-registry",
        "blueprint_sha256": baseline_sha,
        "fields": sorted(fields, key=lambda f: f["id"]),
    }
    return data_model, field_registry


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataModelError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise DataModelError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_data_model(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the data-model and field-semantic registry documents."""
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    api_requirements = _load_yaml(root / API_REQUIREMENT_PATH)
    screen_blueprints = _load_screen_blueprints(root)
    data_model, field_registry = _derive_data_model(baseline_sha, api_requirements, screen_blueprints)
    # Merge-preserving: preserve human-filled business_meaning / type / mapping_to /
    # transform_function and add only new derived models/fields.
    existing_model = _load_json(root / DATA_MODEL_OUTPUT)
    data_model = merge_preserving(existing_model, data_model, {"models": "id"})
    existing_field = _load_json(root / FIELD_SEMANTIC_OUTPUT)
    field_registry = merge_preserving(existing_field, field_registry, {"fields": "id"})
    contracts = _load_contracts()
    errors: list[str] = []
    for relative, document in ((DATA_MODEL_OUTPUT, data_model), (FIELD_SEMANTIC_OUTPUT, field_registry)):
        for error in validate_document(document["document_type"], document, contracts):
            errors.append(f"{relative}: {error}")
    if errors:
        raise DataModelError("data-model 校验失败: " + "; ".join(errors))
    return {DATA_MODEL_OUTPUT: data_model, FIELD_SEMANTIC_OUTPUT: field_registry}


def _atomic_write(target: Path, payload: bytes) -> bool:
    if target.is_file() and target.read_bytes() == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".stage", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def _resolve_target(root: Path, relative: str) -> Path:
    try:
        resolved, _ = resolve_output_path(root, relative)
    except OutputPathError as exc:
        raise DataModelError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifacts (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        documents = compile_data_model(root)
        if not documents:
            print(json.dumps(
                {"ok": True, "dry_run": not args.confirm, "changes": [], "note": "no blueprint baseline present"},
                ensure_ascii=False, indent=2, sort_keys=True,
            ))
            return 0
        changes: list[dict[str, Any]] = []
        for relative, document in sorted(documents.items()):
            target = _resolve_target(root, relative)
            payload = _canonical(document)
            status = "unchanged" if target.is_file() and target.read_bytes() == payload else "added" if not target.is_file() else "changed"
            changes.append({"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()})
        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            for relative, document in sorted(documents.items()):
                target = _resolve_target(root, relative)
                _atomic_write(target, _canonical(document))
        print(json.dumps(
            {"ok": True, "dry_run": not args.confirm, "changes": changes},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (DataModelError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
