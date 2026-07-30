#!/usr/bin/env python3
"""Shared fail-closed policy for project output paths.

Projects may override the default roots by creating ``.pomaster/output-roots.yaml``
in the project root:

    active_roots:
      - outputs/frontend
      - outputs/handoffs/frontend-to-bp
      - outputs/handoffs/frontend-to-backend
      - outputs/bp
      - .trellis/spec/guides/frontend/FRONTEND-ANATOMY.md
      - .trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md
      - .trellis/spec/guides/product/BP-BLUEPRINT.md
    forbidden_roots:
      - .trellis/spec/frontend
      - .trellis/spec/pomaster
      - .trellis/spec/backend
      - outputs/backend-anatomy
      - outputs/handoffs/backend-to-frontend

When the config file is missing or does not define a key, the module defaults are
used. This lets heterogeneous projects (e.g. MASTer, where BP and frontend outputs
live under the same repository) relax the frontend component boundary without
forking the policy module.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Iterable

import yaml


OUTPUT_ROOTS_CONFIG_PATH = ".pomaster/output-roots.yaml"

ACTIVE_OUTPUT_ROOTS = (
    "outputs/frontend",
    "outputs/handoffs/frontend-to-bp",
    "outputs/handoffs/frontend-to-backend",
    ".trellis/spec/guides/frontend/FRONTEND-ANATOMY.md",
    ".trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md",
)
FORBIDDEN_OUTPUT_ROOTS = (
    ".trellis/spec/frontend",
    ".trellis/spec/backend",
    ".trellis/spec/pomaster",
    ".trellis/spec/guides/product",
    ".trellis/spec/guides/backend",
    ".trellis/spec/guides/pomaster",
    ".trellis/spec/guides/index.md",
    ".trellis/spec/guides/code-reuse-thinking-guide.md",
    ".trellis/spec/guides/cross-layer-thinking-guide.md",
    ".trellis/spec/guides/de-versioning-policy.md",
    ".trellis/spec/guides/GUIDES-GOVERNANCE.md",
    "outputs/bp",
    "outputs/backend-anatomy",
    "outputs/handoffs/backend-to-frontend",
)


class OutputPathError(ValueError):
    """Raised when a requested writer path is outside its declared authority."""


def _parts(value: str) -> tuple[str, ...]:
    return tuple(part.casefold() for part in PurePosixPath(value).parts)


def _within(path: str, root: str) -> bool:
    candidate = _parts(path)
    owner = _parts(root)
    if owner and owner[-1].endswith(".md"):
        return candidate == owner
    return len(candidate) >= len(owner) and candidate[: len(owner)] == owner


def _load_config(project_root: Path) -> dict[str, list[str]]:
    path = project_root / OUTPUT_ROOTS_CONFIG_PATH
    if not path.is_file():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise OutputPathError(f"无法读取输出路径配置 {OUTPUT_ROOTS_CONFIG_PATH}：{exc}") from exc
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise OutputPathError(f"输出路径配置 {OUTPUT_ROOTS_CONFIG_PATH} 必须是对象")
    return {
        key: [str(item) for item in value]
        for key, value in raw.items()
        if key in ("active_roots", "forbidden_roots") and isinstance(value, list)
    }


def project_output_roots(project_root: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the active and forbidden output roots for *project_root*.

    Reads ``.pomaster/output-roots.yaml`` when present; otherwise falls back to the
    module defaults. Explicit roots passed to :func:`resolve_output_path` always win.
    """
    config = _load_config(project_root)
    active = tuple(config.get("active_roots", ACTIVE_OUTPUT_ROOTS))
    forbidden = tuple(config.get("forbidden_roots", FORBIDDEN_OUTPUT_ROOTS))
    return active, forbidden


def resolve_output_path(
    project_root: Path,
    requested: str | Path,
    *,
    allowed_roots: Iterable[str] | None = None,
    forbidden_roots: Iterable[str] | None = None,
) -> tuple[Path, str]:
    """Resolve a repository-relative output without allowing ownership or symlink escape."""

    if allowed_roots is None or forbidden_roots is None:
        default_active, default_forbidden = project_output_roots(project_root)
        allowed_roots = allowed_roots if allowed_roots is not None else default_active
        forbidden_roots = forbidden_roots if forbidden_roots is not None else default_forbidden

    root = project_root.resolve()
    raw = str(requested).replace("\\", "/")
    pure = PurePosixPath(raw)
    if not raw or Path(requested).is_absolute() or pure.is_absolute() or ":" in pure.parts[0]:
        raise OutputPathError("输出路径必须是项目相对路径，禁止 absolute path")
    if any(part in {"", ".", ".."} for part in pure.parts):
        raise OutputPathError(f"输出路径包含不安全片段：{raw}")
    relative = pure.as_posix()
    if any(_within(relative, item) for item in forbidden_roots):
        raise OutputPathError(f"输出路径落入 forbidden root：{relative}")
    if not any(_within(relative, item) for item in allowed_roots):
        raise OutputPathError(f"输出路径不在 active roots：{relative}")

    target = root.joinpath(*pure.parts)
    resolved = target.resolve(strict=False)
    try:
        resolved_relative = resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise OutputPathError(f"输出路径逃逸项目根：{relative}") from exc
    # resolve(strict=False) follows every existing symlink parent, so this also rejects
    # a seemingly relative path whose parent is linked outside the project. Re-check
    # ownership against the resolved in-repository location as well: an allowed path
    # may otherwise be a symlink/junction into another component's forbidden root.
    if any(_within(resolved_relative, item) for item in forbidden_roots):
        raise OutputPathError(
            f"输出路径经 symlink/junction 落入 forbidden root：{relative} -> {resolved_relative}"
        )
    if not any(_within(resolved_relative, item) for item in allowed_roots):
        raise OutputPathError(
            f"输出路径经 symlink/junction 离开 active roots：{relative} -> {resolved_relative}"
        )
    return resolved, relative
