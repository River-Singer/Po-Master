#!/usr/bin/env python3
"""Shared fail-closed policy for project output paths."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Iterable


ACTIVE_OUTPUT_ROOTS = (
    "outputs/FRONTEND-ANATOMY.md",
    "outputs/frontend",
    "outputs/handoffs/frontend-to-bp",
    "outputs/handoffs/frontend-to-backend",
)
FORBIDDEN_OUTPUT_ROOTS = (
    ".trellis/spec",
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
    if owner and owner[-1] == "frontend-anatomy.md":
        return candidate == owner
    return len(candidate) >= len(owner) and candidate[: len(owner)] == owner


def resolve_output_path(
    project_root: Path,
    requested: str | Path,
    *,
    allowed_roots: Iterable[str] = ACTIVE_OUTPUT_ROOTS,
    forbidden_roots: Iterable[str] = FORBIDDEN_OUTPUT_ROOTS,
) -> tuple[Path, str]:
    """Resolve a repository-relative output without allowing ownership or symlink escape."""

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
