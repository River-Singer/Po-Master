"""Universal-protocol YAML frontmatter helper (5-field schema).

Every ``assets/universal/NN-*.md`` protocol MUST start with a YAML
frontmatter block that carries the machine-readable TL;DR consumed by the
downstream SessionStart hook installer.  The schema:

```yaml
---
id: master:<slug>-protocol
priority: P0 | P1 | P2
must:
  - <clause>
must_not:
  - <clause>
scope_hint:
  - <keyword>
---
```

Stdlib-only.  Not to be confused with what-frontend-coding-should-do's
``_guide_frontmatter.py``, which is a 3-field living-manual helper.
"""

from __future__ import annotations

from typing import Any

ALLOWED_PRIORITY = ("P0", "P1", "P2")
LIST_FIELDS = ("must", "must_not", "scope_hint")


def render_protocol_frontmatter(
    *,
    doc_id: str,
    priority: str,
    must: list[str],
    must_not: list[str],
    scope_hint: list[str],
) -> str:
    """Render the deterministic frontmatter block (opening ``---`` to
    closing ``---`` + trailing newline).

    Key order is fixed: id, priority, must, must_not, scope_hint.  Bullets
    render as ``  - <text>`` with two-space indent (YAML block sequence).
    Bullet strings are stripped and quoted only when they need escaping;
    the audit generator emits plain text so quoting is rare in practice.
    """
    if not isinstance(doc_id, str) or ":" not in doc_id:
        raise ValueError(f"doc_id must be 'namespace:slug', got {doc_id!r}")
    if priority not in ALLOWED_PRIORITY:
        raise ValueError(f"priority {priority!r} must be one of {ALLOWED_PRIORITY}")
    for name, seq in (("must", must), ("must_not", must_not), ("scope_hint", scope_hint)):
        if not isinstance(seq, list) or not seq:
            raise ValueError(f"{name} must be a non-empty list")
        for item in seq:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{name} entries must be non-empty strings")

    def _render_scalar(value: str) -> str:
        # Reserved YAML indicators that force quoting when they appear
        # anywhere in the value.  Colon+space and ``#`` also require
        # quoting per the spec.
        needs_quote = any(ch in value for ch in ('"', "'", "\n"))
        if not needs_quote:
            # Also quote if it starts with a YAML flow indicator.
            if value.startswith(("-", "?", ":", ",", "[", "]", "{", "}", "#", "&", "*", "!", "|", ">", "%", "@", "`")):
                needs_quote = True
            if ": " in value or value.endswith(":"):
                needs_quote = True
        if not needs_quote:
            return value
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'

    lines = ["---"]
    lines.append(f"id: {_render_scalar(doc_id)}")
    lines.append(f"priority: {priority}")
    for name, seq in (("must", must), ("must_not", must_not), ("scope_hint", scope_hint)):
        lines.append(f"{name}:")
        for item in seq:
            lines.append(f"  - {_render_scalar(item.strip())}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def parse_protocol_frontmatter(text: str) -> dict[str, Any] | None:
    """Return the parsed 5-field mapping, or None if the block is missing.

    Supports the exact shape emitted by ``render_protocol_frontmatter``:
    scalar keys on one line, list keys followed by ``  - <value>`` rows.
    Quoted scalars use double quotes with ``\\`` escapes; single-quoted or
    folded values are not supported (the generator never emits them).
    """
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end == -1:
        return None
    body = text[4:end]
    result: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in body.split("\n"):
        if not raw_line.strip():
            current_list_key = None
            continue
        if raw_line.startswith("  - "):
            if current_list_key is None:
                return None
            value = _unquote_scalar(raw_line[4:].strip())
            result.setdefault(current_list_key, []).append(value)
            continue
        if raw_line.startswith(" "):
            # Unexpected indentation – not our shape.
            return None
        if ":" not in raw_line:
            return None
        key, _, tail = raw_line.partition(":")
        key = key.strip()
        tail = tail.strip()
        if tail == "":
            current_list_key = key
            result[key] = []
        else:
            current_list_key = None
            result[key] = _unquote_scalar(tail)
    return result


def _unquote_scalar(value: str) -> str:
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return value


def strip_frontmatter(text: str) -> tuple[str | None, str]:
    """Return ``(frontmatter_block, remainder)``.

    When no frontmatter is present, the block is None and the remainder
    equals ``text``.  Otherwise the block includes the opening/closing
    fences and a trailing newline.
    """
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return None, text
    block = text[: end + len("\n---\n")]
    remainder = text[end + len("\n---\n") :]
    return block, remainder
