#!/usr/bin/env python3
"""Validate active and reserved repository-relative output ownership roots."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any


def load_manifest(path: Path | str) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise ValueError("manifest must be JSON-compatible YAML when PyYAML is unavailable") from exc
        value = yaml.safe_load(text)
        if not isinstance(value, dict):
            raise ValueError("manifest root must be a mapping")
        return value


def normalize_root(raw: str) -> str:
    if not raw or "\\" in raw or re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        raise ValueError(f"output root must be repository-relative POSIX syntax: {raw!r}")
    parts = PurePosixPath(raw).parts
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"output root contains an unsafe path segment: {raw!r}")
    return "/".join(parts).rstrip("/")


def roots_overlap(left: str, right: str) -> bool:
    left_parts = tuple(part.casefold() for part in PurePosixPath(left).parts)
    right_parts = tuple(part.casefold() for part in PurePosixPath(right).parts)
    common = min(len(left_parts), len(right_parts))
    return left_parts[:common] == right_parts[:common]


def validate_ownership(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    claims: list[tuple[str, str, str]] = []
    for component in manifest.get("components", []):
        component_id = component.get("component_id", "<missing>")
        ownership = component.get("output_ownership", {})
        active = ownership.get("active_roots", [])
        migration = ownership.get("migration_roots", [])
        reserved = ownership.get("reserved_roots", [])
        if component.get("status") == "placeholder" and active:
            errors.append(f"placeholder {component_id} cannot own active roots")
        if component.get("status") == "placeholder" and migration:
            errors.append(f"placeholder {component_id} cannot own migration roots")
        for mode, roots in (("active", active), ("migration", migration), ("reserved", reserved)):
            for raw in roots:
                try:
                    claims.append((component_id, mode, normalize_root(raw)))
                except ValueError as exc:
                    errors.append(str(exc))

    orchestrator = manifest.get("orchestrator_ownership", {})
    for raw in orchestrator.get("active_roots", []):
        try:
            claims.append(("pomaster", "active", normalize_root(raw)))
        except ValueError as exc:
            errors.append(str(exc))

    for index, left in enumerate(claims):
        for right in claims[index + 1 :]:
            if left[0] == right[0] or not roots_overlap(left[2], right[2]):
                continue
            if left[1] == "reserved" and right[1] == "reserved":
                errors.append(f"reserved output overlap: {left[0]}:{left[2]} <-> {right[0]}:{right[2]}")
            else:
                errors.append(
                    f"output ownership overlap: {left[0]}({left[1]}):{left[2]} <-> "
                    f"{right[0]}({right[1]}):{right[2]}"
                )
    return sorted(set(errors))


def validate_guides_frontmatter(project_root: Path, manifest: dict) -> list[str]:
    """Validate 3-field YAML frontmatter of .trellis/spec/guides/<lane>/*.md living manuals.

    For each markdown file under .trellis/spec/guides/{product,frontend,backend}/*.md,
    parse the frontmatter and verify:
    - Frontmatter block is present (opens with `---\\n`, closes with `\\n---\\n`).
    - Keys: id, owner, authority, status (all present, no extras yet in stage 1).
    - authority in {canonical, derived}.
    - status in {planned, verified, drift, blocked}.
    - owner matches the manifest active_roots owner for the file's project-relative path.
    """
    errors: list[str] = []
    guides_root = project_root / ".trellis" / "spec" / "guides"
    if not guides_root.exists():
        return errors
    # Build a map from active_root path -> component_id.
    root_owner: dict[str, str] = {}
    for component in manifest.get("components", []):
        cid = component.get("component_id", "")
        for root in component.get("output_ownership", {}).get("active_roots", []):
            root_owner[root] = cid
    # Locate the frontmatter helper (either component copy - identical bytes).
    import importlib.util
    # The script may run from the package source tree (pomaster/scripts/) or from
    # a skill mirror (.claude/skills/pomaster/scripts/ / .agents/skills/pomaster/scripts/).
    # Resolve the helper relative to this script first, then fall back to the legacy
    # project_root/pomaster/ layout for direct source-tree runs.
    script_dir = Path(__file__).resolve().parent
    fm_paths = [
        script_dir.parents[0] / "components" / "what-backend-coding-should-do" / "scripts" / "_guide_frontmatter.py",
        script_dir.parents[0] / "components" / "what-frontend-coding-should-do" / "scripts" / "_guide_frontmatter.py",
        # Legacy layout fallback.
        project_root / "pomaster" / "components" / "what-backend-coding-should-do" / "scripts" / "_guide_frontmatter.py",
        project_root / "pomaster" / "components" / "what-frontend-coding-should-do" / "scripts" / "_guide_frontmatter.py",
        project_root / "pomaster" / "components" / "what-bp-should-do" / "original" / "scripts" / "_guide_frontmatter.py",
    ]
    fm_module = None
    for fp in fm_paths:
        if fp.exists():
            spec = importlib.util.spec_from_file_location("_guide_frontmatter", fp)
            if spec is None or spec.loader is None:
                continue
            fm_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fm_module)
            break
    # Scan lane subdirs.
    for lane in ("product", "frontend", "backend"):
        lane_dir = guides_root / lane
        if not lane_dir.exists():
            continue
        for md_path in sorted(lane_dir.glob("*.md")):
            rel = md_path.relative_to(project_root).as_posix()
            expected_owner = root_owner.get(rel)
            try:
                text = md_path.read_text(encoding="utf-8")
            except OSError as exc:
                errors.append(f"{rel}: cannot read: {exc}")
                continue
            if fm_module is None:
                errors.append(f"{rel}: _guide_frontmatter helper not found")
                continue
            try:
                fm = fm_module.parse_frontmatter(text)
            except Exception as exc:
                errors.append(f"{rel}: frontmatter parse error: {exc}")
                continue
            if fm is None:
                errors.append(f"{rel}: missing YAML frontmatter block")
                continue
            for key in ("id", "owner", "authority", "status"):
                if key not in fm:
                    errors.append(f"{rel}: frontmatter missing key {key!r}")
            if fm.get("authority") not in ("canonical", "derived"):
                errors.append(f"{rel}: frontmatter authority {fm.get('authority')!r} not in canonical/derived")
            if fm.get("status") not in ("planned", "verified", "drift", "blocked"):
                errors.append(f"{rel}: frontmatter status {fm.get('status')!r} not in allowed set")
            if expected_owner is None:
                errors.append(f"{rel}: no exact manifest active_roots owner")
            elif fm.get("owner") != expected_owner:
                errors.append(
                    f"{rel}: frontmatter owner {fm.get('owner')!r} does not match manifest active_roots owner {expected_owner!r}"
                )
    return errors


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "manifests" / "components.lock.yaml",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Project root; when provided also validates .trellis/spec/guides/*/*.md frontmatter.",
    )
    args = parser.parse_args()
    try:
        manifest = load_manifest(args.manifest)
        errors = validate_ownership(manifest)
        if args.project_root is not None:
            errors = sorted(set(errors) | set(validate_guides_frontmatter(args.project_root.resolve(), manifest)))
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
