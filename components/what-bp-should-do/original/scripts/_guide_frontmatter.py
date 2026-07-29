"""Living-manual YAML frontmatter helper (stage 1: 3 fields).

Used by compile_frontend_anatomy.py, compile_frontend_preimplementation.py,
and bp_contract.py to write the identical 3-field frontmatter block at the
top of `.trellis/spec/guides/<lane>/*.md` living manuals.

阶段 1 只落 3 字段:owner / authority / status。id 用于自识别与 manifest 交叉校验。
未来阶段可扩展 source / consumers / body_sha256 / last_compiled,不在本阶段。
"""

from __future__ import annotations

ALLOWED_AUTHORITY = ("canonical", "derived")
ALLOWED_STATUS = ("planned", "verified", "drift", "blocked")


def render_frontmatter(
    *,
    guide_id: str,
    owner: str,
    authority: str,
    status: str,
) -> str:
    """Return the YAML frontmatter block (opening `---` line to closing `---` line + trailing newline).

    Compilers concatenate this before the existing POMASTER-GENERATED / Source-Digest / Body-SHA256 headers
    and manual body. Byte-identical output is required for `--check` idempotency.
    """
    if authority not in ALLOWED_AUTHORITY:
        raise ValueError(f"authority {authority!r} must be one of {ALLOWED_AUTHORITY}")
    if status not in ALLOWED_STATUS:
        raise ValueError(f"status {status!r} must be one of {ALLOWED_STATUS}")
    # Deterministic key order: id, owner, authority, status.
    return (
        "---\n"
        f"id: {guide_id}\n"
        f"owner: {owner}\n"
        f"authority: {authority}\n"
        f"status: {status}\n"
        "---\n"
    )


def parse_frontmatter(text: str) -> dict[str, str] | None:
    """Return the parsed 4-field mapping (id/owner/authority/status), or None if no frontmatter block.

    Used by validators. Only supports the exact stage-1 shape emitted by render_frontmatter.
    """
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end == -1:
        return None
    body = text[4:end]
    result: dict[str, str] = {}
    for line in body.split("\n"):
        if not line.strip():
            continue
        key, _, value = line.partition(":")
        result[key.strip()] = value.strip()
    return result
