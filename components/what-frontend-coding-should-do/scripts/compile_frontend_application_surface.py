#!/usr/bin/env python3
"""Compile the official application-surface-registry from the project manifest.

GAP-POM-001: page-composition and Page Spec historically used the process-task
interface as the only page denominator. V1 MANIFEST declares tens of application
surfaces that are independent of task-step breakdown. This compiler gives those
surfaces an official factsource so the Page Spec coverage gate can check both
denominators:

  Input  : outputs/frontend/00_input/application-surface-manifest.yaml
  Output : outputs/frontend/10_planned/application-surface-registry.yaml

The input manifest is project-specific (design manifest / page inventory). It is
NOT derived from process-task-interface and must NOT auto-invent pages. The
registry is opt-in via file presence: absent input -> absent registry -> Page Spec
coverage gate silent on the application-surface denominator.

Each surface declares:

  id            - stable surface id (e.g. SURFACE.COST_WORKSPACE)
  name          - human-readable name
  kind          - page | non_page | widget | api | external_link
  surface_type  - optional PR-8a interactive type: modal | drawer |
                  in-page-view | swipe-panel | page
  entry_trigger - REQUIRED when surface_type is one of the four non-page
                  interactive types: how the surface opens (e.g.
                  'PAGE.COST 的 action=ADJUST_COST 打开'). A non-page surface
                  without an entry trigger is dangling - fail-closed here
                  (scenario S10; the Conflict Gate consumes the same judgment).
  page_id       - required when kind=page; must map to a Screen Blueprint page
  disposition   - required when kind != page; explains where the surface lives
  owner         - accountable role/person
  source_ref    - design manifest / scope doc that declared this surface
  status        - candidate | evidence | approved | deprecated

The compiler validates shape, normalizes fields, and emits a fail-closed registry
that the Page Spec coverage gate consumes (and that the PR-8a denominator
reconciliation counts as registered interactive surfaces).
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

COMPONENT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = COMPONENT_ROOT / "references" / "schemas"
BLUEPRINT_BASELINE_PATH = "outputs/frontend/00_input/blueprint-baseline.yaml"
MANIFEST_PATH = "outputs/frontend/00_input/application-surface-manifest.yaml"
OUTPUT_PATH = "outputs/frontend/10_planned/application-surface-registry.yaml"

_SURFACE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]*$")
_VALID_KINDS = {"page", "non_page", "widget", "api", "external_link"}
_VALID_STATUSES = {"candidate", "evidence", "approved", "deprecated"}
# PR-8a Surface 一等化: the interactive surface_type vocabulary plus the
# non-page subset that REQUIRES an entry_trigger (a surface without an entry
# trigger is dangling - nothing reconciles against it, scenario S10).
_VALID_SURFACE_TYPES = {"modal", "drawer", "in-page-view", "swipe-panel", "page"}
_INTERACTIVE_SURFACE_TYPES = {"modal", "drawer", "in-page-view", "swipe-panel"}


class ApplicationSurfaceError(ValueError):
    """Raised when the application-surface manifest or registry is invalid."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_yaml(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ApplicationSurfaceError(f"无法解析 {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ApplicationSurfaceError(f"{path} 根节点必须是对象")
    return data


def _baseline_sha(baseline: dict[str, Any]) -> str:
    blueprint = baseline.get("blueprint")
    if isinstance(blueprint, dict):
        sha = blueprint.get("sha256")
        if isinstance(sha, str) and sha:
            return sha
    sha = baseline.get("blueprint_sha256")
    if isinstance(sha, str) and sha:
        return sha
    raise ApplicationSurfaceError(
        "blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256 - application-surface registry 绑定蓝图"
    )


def _validate_surface(surface: Any, index: int) -> list[str]:
    """Return validation errors for a single surface entry."""
    errors: list[str] = []
    label = f"surfaces[{index}]"
    if not isinstance(surface, dict):
        errors.append(f"{label} 必须是对象")
        return errors
    sid = surface.get("id")
    if not isinstance(sid, str) or not sid:
        errors.append(f"{label} 缺少非空 id")
    elif not _SURFACE_ID_RE.match(sid):
        errors.append(f"{label} id 格式不合法: {sid!r}")
    name = surface.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(f"{label} ({sid or '?'}) 缺少非空 name")
    kind = surface.get("kind")
    if kind not in _VALID_KINDS:
        errors.append(
            f"{label} ({sid or '?'}) kind 必须是 {_VALID_KINDS} 之一，当前: {kind!r}"
        )
    status = surface.get("status", "candidate")
    if status not in _VALID_STATUSES:
        errors.append(
            f"{label} ({sid or '?'}) status 必须是 {_VALID_STATUSES} 之一，当前: {status!r}"
        )
    if kind == "page":
        page_id = surface.get("page_id")
        if not isinstance(page_id, str) or not page_id:
            errors.append(
                f"{label} ({sid or '?'}) kind=page 时必须声明 page_id 映射到 Screen Blueprint"
            )
    else:
        disposition = surface.get("disposition")
        if not isinstance(disposition, str) or not disposition.strip():
            errors.append(
                f"{label} ({sid or '?'}) kind={kind} 时必须声明 disposition（非页面处置说明）"
            )
    # PR-8a: surface_type is optional, but when it declares a non-page
    # interactive type the surface MUST carry an entry_trigger - a modal nobody
    # opens is a dangling surface and the denominator reconciliation would count
    # DOM features with no registered entry (fail-closed, scenario S10).
    surface_type = surface.get("surface_type")
    if surface_type is not None and surface_type not in _VALID_SURFACE_TYPES:
        errors.append(
            f"{label} ({sid or '?'}) surface_type 必须是 {sorted(_VALID_SURFACE_TYPES)} 之一，当前: {surface_type!r}"
        )
    if surface_type in _INTERACTIVE_SURFACE_TYPES:
        entry_trigger = surface.get("entry_trigger")
        if not isinstance(entry_trigger, str) or not entry_trigger.strip():
            errors.append(
                f"{label} ({sid or '?'}) surface_type={surface_type} 时必须声明 entry_trigger"
                "（交互面必须有入口，悬空 surface 不得登记）"
            )
    return errors


def _normalize_surface(surface: dict[str, Any]) -> dict[str, Any]:
    """Return a normalized surface row for the registry."""
    normalized: dict[str, Any] = {
        "id": str(surface.get("id", "")).strip(),
        "name": str(surface.get("name", "")).strip(),
        "kind": str(surface.get("kind", "")).strip(),
        "status": str(surface.get("status", "candidate")).strip(),
    }
    owner = surface.get("owner")
    if isinstance(owner, str) and owner.strip():
        normalized["owner"] = owner.strip()
    source_ref = surface.get("source_ref")
    if isinstance(source_ref, str) and source_ref.strip():
        normalized["source_ref"] = source_ref.strip()
    page_id = surface.get("page_id")
    if isinstance(page_id, str) and page_id.strip():
        normalized["page_id"] = page_id.strip()
    surface_type = surface.get("surface_type")
    if isinstance(surface_type, str) and surface_type.strip():
        normalized["surface_type"] = surface_type.strip()
    entry_trigger = surface.get("entry_trigger")
    if isinstance(entry_trigger, str) and entry_trigger.strip():
        normalized["entry_trigger"] = entry_trigger.strip()
    disposition = surface.get("disposition")
    if isinstance(disposition, str) and disposition.strip():
        normalized["disposition"] = disposition.strip()
    notes = surface.get("notes")
    if isinstance(notes, str) and notes.strip():
        normalized["notes"] = notes.strip()
    return normalized


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApplicationSurfaceError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise ApplicationSurfaceError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_application_surface(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the application-surface-registry from the project manifest.

    Returns ``{OUTPUT_PATH: document}`` when a manifest is present and valid.
    Returns ``{}`` when the manifest is absent (opt-in). Raises
    ``ApplicationSurfaceError`` on malformed input.
    """
    root = root.resolve()
    baseline = _load_yaml(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    manifest = _load_yaml(root.joinpath(*Path(MANIFEST_PATH).parts))
    if manifest is None:
        return {}

    raw_surfaces = manifest.get("surfaces")
    if not isinstance(raw_surfaces, list):
        raise ApplicationSurfaceError("application-surface-manifest 缺少 surfaces 数组")

    errors: list[str] = []
    surfaces: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, surface in enumerate(raw_surfaces):
        surface_errors = _validate_surface(surface, index)
        errors.extend(surface_errors)
        if surface_errors:
            continue
        sid = str(surface.get("id", "")).strip()
        if sid in seen:
            errors.append(f"surface id 重复: {sid}")
            continue
        seen.add(sid)
        surfaces.append(_normalize_surface(surface))

    if errors:
        raise ApplicationSurfaceError("application-surface-manifest 校验失败: " + "; ".join(errors))

    document: dict[str, Any] = {
        "schema_version": 1,
        "document_type": "application-surface-registry",
        "blueprint_sha256": _baseline_sha(baseline),
        "surfaces": surfaces,
        "summary": {
            "total": len(surfaces),
            "page_count": sum(1 for s in surfaces if s.get("kind") == "page"),
            "non_page_count": sum(1 for s in surfaces if s.get("kind") != "page"),
        },
    }

    contracts = _load_contracts()
    for error in validate_document("application-surface-registry", document, contracts):
        errors.append(f"application-surface-registry: {error}")
    if errors:
        raise ApplicationSurfaceError("application-surface-registry 校验失败: " + "; ".join(errors))

    return {OUTPUT_PATH: document}


def _atomic_write(target: Path, payload: bytes) -> bool:
    """Stage to a temp file in the same parent, fsync, then os.replace."""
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
        raise ApplicationSurfaceError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the registry (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        documents = compile_application_surface(args.project_root)
        if not documents:
            payload = {
                "ok": True,
                "dry_run": not args.confirm,
                "changes": [],
                "note": "no blueprint baseline or application-surface-manifest present - registry is opt-in",
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        changes: list[dict[str, Any]] = []
        for relative, document in sorted(documents.items()):
            target = _resolve_target(args.project_root, relative)
            payload = _canonical(document)
            if not target.is_file():
                status = "added"
            elif target.read_bytes() == payload:
                status = "unchanged"
            else:
                status = "changed"
            changes.append({"path": relative, "status": status, "sha256": hashlib.sha256(payload).hexdigest()})

        if args.confirm and any(item["status"] != "unchanged" for item in changes):
            for relative, document in sorted(documents.items()):
                target = _resolve_target(args.project_root, relative)
                _atomic_write(target, _canonical(document))

        print(json.dumps(
            {"ok": True, "dry_run": not args.confirm, "changes": changes},
            ensure_ascii=False, indent=2, sort_keys=True,
        ))
        return 0
    except (ApplicationSurfaceError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
