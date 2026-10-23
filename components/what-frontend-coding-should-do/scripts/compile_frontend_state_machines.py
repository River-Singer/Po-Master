#!/usr/bin/env python3
"""Compile the state-machine registry for complex frontend flows.

Phase 4 establishes explicit state machines for pages/workflows that have more
than a simple loading/ready/error lifecycle. This compiler derives a scaffold
state-machine-registry.yaml from the process-task-interface transitions[] and
Screen Blueprint states[].

Output:
  outputs/frontend/10_planned/state-machine-registry.yaml

Derive + scaffold policy:
- blueprint_sha256 is stamped from the baseline. Without a baseline the compiler
  returns ``{}`` (state-machine factsources are blueprint-bound).
- Each page whose Screen Blueprint declares 3+ states OR whose process model has
  transitions touching it gets one state machine scaffold.
- States are derived from the union of Screen Blueprint page.states and process
  model states filtered by page_id.
- Transitions are derived from process-task-interface transitions[] where the
  source/target can be mapped to states; trigger/guards/side_effects are left as
  TODO placeholders so the human completes them before P2 authorization.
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
PROCESS_INTERFACE_PATH = "outputs/frontend/10_planned/02_process-task-interface.yaml"
SCREEN_BLUEPRINTS_DIR = "outputs/frontend/10_planned/screen-blueprints"
OUTPUT_PATH = "outputs/frontend/10_planned/state-machine-registry.yaml"


class StateMachineError(ValueError):
    """Raised when state-machine derivation or validation fails."""


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise StateMachineError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise StateMachineError(f"{path} 根节点必须是对象")
    return value


def _load_yaml(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise StateMachineError(f"无法解析 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise StateMachineError(f"{path} 根节点必须是对象")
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
    raise StateMachineError("blueprint-baseline 缺少 blueprint.sha256 / blueprint_sha256")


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


def _derive_state_machines(
    baseline_sha: str,
    process_model: dict[str, Any] | None,
    screen_blueprints: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Derive one state machine per page that has complex state."""
    page_states: dict[str, set[str]] = {}
    if isinstance(process_model, dict):
        for state in process_model.get("states", []) or []:
            if not isinstance(state, dict):
                continue
            page_id = state.get("page_id")
            value = state.get("value") or state.get("id")
            if isinstance(page_id, str) and isinstance(value, str) and value:
                page_states.setdefault(page_id, set()).add(value)

    # Pull states from screen blueprints as well (they are the authoritative page contract).
    for page_id, document in screen_blueprints.items():
        page = document.get("page", {})
        if not isinstance(page, dict):
            continue
        for state in page.get("states", []) or []:
            if isinstance(state, str) and state:
                page_states.setdefault(page_id, set()).add(state)

    transitions_by_page: dict[str, list[dict[str, Any]]] = {}
    if isinstance(process_model, dict):
        for transition in process_model.get("transitions", []) or []:
            if not isinstance(transition, dict):
                continue
            tid = transition.get("id") or transition.get("transition_id")
            from_page = transition.get("from") or transition.get("from_page") or transition.get("source")
            to_page = transition.get("to") or transition.get("to_page") or transition.get("target")
            trigger = transition.get("trigger") or transition.get("action") or transition.get("trigger_action")
            if not isinstance(tid, str) or not tid:
                continue
            # If transition references pages, attach to both (cross-page transitions are possible).
            pages = {p for p in (from_page, to_page) if isinstance(p, str) and p}
            if not pages:
                continue
            row = {
                "id": tid,
                "from": from_page if isinstance(from_page, str) and from_page else "TODO: source state",
                "to": to_page if isinstance(to_page, str) and to_page else "TODO: target state",
                "trigger": trigger if isinstance(trigger, str) and trigger else "TODO: trigger action",
                "guards": ["TODO: declare guard conditions"],
                "side_effects": ["TODO: declare side-effect ids"],
                "failure_target": "TODO: declare failure target state",
                "retry_limit": 0,
                "cleanup_rules": ["TODO: declare cleanup on failure"],
            }
            for page_id in pages:
                transitions_by_page.setdefault(page_id, []).append(row)

    machines: list[dict[str, Any]] = []
    all_pages = set(page_states) | set(transitions_by_page) | set(screen_blueprints)
    for page_id in sorted(all_pages):
        states = sorted(page_states.get(page_id, set()))
        if not states:
            page = screen_blueprints.get(page_id, {}).get("page")
            if isinstance(page, dict):
                states = [str(s) for s in page.get("states", []) if isinstance(s, str) and s]
        if not states:
            states = ["TODO: declare page states"]
        # Complex = 3+ states or any transition referencing this page.
        if len(states) < 3 and page_id not in transitions_by_page:
            continue
        transitions = transitions_by_page.get(page_id, [])
        if not transitions:
            transitions = [
                {
                    "id": f"{page_id}.TRANSITION.1",
                    "from": states[0],
                    "to": states[-1],
                    "trigger": "TODO: declare trigger action",
                    "guards": ["TODO: declare guard conditions"],
                    "side_effects": ["TODO: declare side-effect ids"],
                    "failure_target": "TODO: declare failure target state",
                    "retry_limit": 0,
                    "cleanup_rules": ["TODO: declare cleanup on failure"],
                }
            ]
        machines.append({
            "id": f"SM.{page_id}",
            "scope": {"page_ids": [page_id], "description": "TODO: declare machine scope"},
            "states": [{"id": s, "name": s} for s in states],
            "transitions": transitions,
        })

    return {
        "schema_version": 1,
        "document_type": "state-machine-registry",
        "blueprint_sha256": baseline_sha,
        "machines": sorted(machines, key=lambda m: m["id"]),
    }


def _load_contracts() -> dict[str, Any]:
    path = SCHEMA_ROOT / "document-contracts.json"
    try:
        contracts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StateMachineError(f"无法加载 document-contracts.json: {exc}") from exc
    if not isinstance(contracts, dict):
        raise StateMachineError("document-contracts.json 根节点必须是对象")
    return contracts


def compile_state_machines(root: Path) -> dict[str, dict[str, Any]]:
    """Derive the state-machine-registry document.

    Returns a mapping with a single repo-relative output path, or an empty dict
    when no blueprint baseline is present.
    """
    root = root.resolve()
    baseline = _load_json(root.joinpath(*Path(BLUEPRINT_BASELINE_PATH).parts))
    if baseline is None:
        return {}
    baseline_sha = _baseline_sha(baseline)
    process_model = _load_json(root.joinpath(*Path(PROCESS_INTERFACE_PATH).parts))
    screen_blueprints = _load_screen_blueprints(root)
    document = _derive_state_machines(baseline_sha, process_model, screen_blueprints)
    # Merge-preserving: preserve human-filled guards/side_effects/failure_target/
    # retry_limit and add only new derived machines.
    existing = _load_json(root.joinpath(*Path(OUTPUT_PATH).parts))
    document = merge_preserving(existing, document, {"machines": "id"})
    contracts = _load_contracts()
    errors = list(validate_document(document["document_type"], document, contracts))
    if errors:
        raise StateMachineError("state-machine-registry 校验失败: " + "; ".join(errors))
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
        raise StateMachineError(str(exc)) from exc
    return resolved


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true", help="Write the artifact (default: dry-run).")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        documents = compile_state_machines(root)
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
    except (StateMachineError, OutputPathError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
