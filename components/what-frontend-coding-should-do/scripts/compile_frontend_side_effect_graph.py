#!/usr/bin/env python3
"""Compile the side-effect graph for frontend actions.

Phase 4 records action -> request -> state change -> next action edges so the
gate can detect infinite loops, unbounded retries and orphaned state changes.
This compiler derives edges from the api-requirement-registry, navigation
transition registry and state-ownership-matrix.

Output:
  outputs/frontend/10_planned/side-effect-graph.yaml

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}``.
- One edge per API requirement of type command/async_task/file/realtime that has
  a source.action. Source = action id; target = the success state declared in
  frontend_states or the next page/state from navigation transitions.
- max_retries and cleanup_on_error are left as TODO placeholders.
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
NAV_TRANSITION_PATH = "outputs/frontend/10_planned/navigation-transition-registry.yaml"
STATE_OWNERSHIP_PATH = "outputs/frontend/10_planned/state-ownership-matrix.yaml"
OUTPUT_PATH = "outputs/frontend/10_planned/side-effect-graph.yaml"

SIDE_EFFECT_TYPES = {"command", "async_task", "file", "realtime"}


class SideEffectGraphError(ValueError):
    """Raised when side-effect graph derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SideEffectGraphError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise SideEffectGraphError(f"{path} 根节点必须是对象")
    return value


def _load_yaml(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise SideEffectGraphError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise SideEffectGraphError(f"{path} 根节点必须是对象")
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
    raise SideEffectGraphError("blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256")


def _derive_edges(
    baseline_sha: str,
    api_requirements: dict[str, Any] | None,
    nav_transitions: dict[str, Any] | None,
    state_ownership: dict[str, Any] | None,
) -> dict[str, Any]:
    edges: list[dict[str, Any]] = []
    counter = 0

    # Build a map of page -> target page from navigation transitions for next-action resolution.
    nav_targets: dict[str, str] = {}
    if isinstance(nav_transitions, dict):
        for transition in nav_transitions.get("transitions", []) or []:
            if not isinstance(transition, dict):
                continue
            from_page = transition.get("from")
            to_page = transition.get("to")
            if isinstance(from_page, str) and isinstance(to_page, str):
                nav_targets[from_page] = to_page

    # Collect known state ids for state-change hints.
    state_ids: set[str] = set()
    if isinstance(state_ownership, dict):
        for state in state_ownership.get("states", []) or []:
            if isinstance(state, dict) and isinstance(state.get("state_id"), str):
                state_ids.add(state["state_id"])

    if isinstance(api_requirements, dict):
        for requirement in api_requirements.get("requirements", []) or []:
            if not isinstance(requirement, dict):
                continue
            req_type = requirement.get("type")
            if req_type not in SIDE_EFFECT_TYPES:
                continue
            req_id = requirement.get("id")
            if not isinstance(req_id, str) or not req_id:
                continue
            source = requirement.get("source", {})
            if not isinstance(source, dict):
                continue
            action_id = source.get("action")
            page_id = source.get("page")
            if not isinstance(action_id, str) or not action_id:
                continue
            counter += 1
            frontend_states = requirement.get("frontend_states")
            state_changes: list[str] = []
            if isinstance(frontend_states, dict):
                for key, value in frontend_states.items():
                    if isinstance(value, str):
                        state_changes.append(value)
            target = nav_targets.get(page_id) if isinstance(page_id, str) else None
            edge: dict[str, Any] = {
                "id": f"SE.{counter:04d}.{req_id}",
                "source": action_id,
                "target": target if isinstance(target, str) and target else "TODO: declare target state/action",
                "trigger": action_id,
                "request_id": req_id,
                "state_changes": state_changes if state_changes else ["TODO: declare affected state ids"],
                "max_retries": 0,
                "cleanup_on_error": ["TODO: declare cleanup actions"],
                "description": f"Side effect of {action_id} invoking {req_id}",
            }
            edges.append(edge)

    return {
        "schema_version": 1,
        "document_type": "side-effect-graph",
        "blueprint_sha256": baseline_sha,
        "edges": sorted(edges, key=lambda item: item["id"]),
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SideEffectGraphError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise SideEffectGraphError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_side_effect_graph(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the side-effect-graph document."""
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    api_requirements = _load_yaml(root / API_REQUIREMENT_PATH)
    nav_transitions = _load_yaml(root / NAV_TRANSITION_PATH)
    state_ownership = _load_yaml(root / STATE_OWNERSHIP_PATH)
    document = _derive_edges(baseline_sha, api_requirements, nav_transitions, state_ownership)
    # Merge-preserving: preserve human-filled target/state_changes/max_retries/
    # cleanup_on_error and add only new derived edges.
    existing = _load_json(root / OUTPUT_PATH)
    document = merge_preserving(existing, document, {"edges": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise SideEffectGraphError("side-effect-graph 校验失败: " + "; ".join(errors))
    return {OUTPUT_PATH: document}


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
        raise SideEffectGraphError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifact (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        documents = compile_side_effect_graph(root)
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
    except (SideEffectGraphError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
