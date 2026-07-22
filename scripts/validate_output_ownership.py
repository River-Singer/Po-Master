#!/usr/bin/env python3
"""Validate active and reserved repository-relative output ownership roots."""

from __future__ import annotations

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "manifests" / "components.lock.yaml",
    )
    args = parser.parse_args()
    try:
        errors = validate_ownership(load_manifest(args.manifest))
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
