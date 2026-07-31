"""Universal-protocol YAML frontmatter helper (9-field schema).

Every ``assets/universal/NN-*.md`` protocol MUST start with a YAML
frontmatter block that carries the machine-readable TL;DR consumed by the
downstream SessionStart hook installer.  The schema:

```yaml
---
id: master:<slug>-protocol
priority: P0 | P1 | P2
criticality: critical | standard | advisory
injection_mode: always | triggered | reference
stages: [prepare, implement, check, release]
triggers: [keyword, ...]
must:
  - <clause>
must_not:
  - <clause>
scope_hint:
  - <keyword>
---
```

``criticality`` / ``injection_mode`` / ``stages`` / ``triggers`` were added
in structure v11 (v3 snapshot batch 2) and are optional for backward
compatibility with pre-v11 protocols; ``priority`` is retained (TL;DR
historically displays it) and ``criticality`` is the aligned vocabulary.
``stages`` / ``triggers`` use inline flow-list form ``[a, b, c]``; ``must`` /
``must_not`` / ``scope_hint`` use block-sequence form (two-space indent).

Stdlib-only.  Not to be confused with what-frontend-coding-should-do's
``_guide_frontmatter.py``, which is a 3-field living-manual helper.
"""

from __future__ import annotations

from typing import Any

ALLOWED_PRIORITY = ("P0", "P1", "P2")
LIST_FIELDS = ("must", "must_not", "scope_hint")
FLOW_LIST_FIELDS = ("stages", "triggers")
SCALAR_FIELDS = ("criticality", "injection_mode")


def render_protocol_frontmatter(
    *,
    doc_id: str,
    priority: str,
    must: list[str],
    must_not: list[str],
    scope_hint: list[str],
    criticality: str | None = None,
    injection_mode: str | None = None,
    stages: list[str] | None = None,
    triggers: list[str] | None = None,
) -> str:
    """Render the deterministic frontmatter block (opening ``---`` to
    closing ``---`` + trailing newline).

    Key order is fixed: id, priority, criticality?, injection_mode?, stages?,
    triggers?, must, must_not, scope_hint.  The v11 fields (criticality /
    injection_mode / stages / triggers) are optional; when omitted the
    rendered block is the pre-v11 5-field shape.  Block-sequence fields
    (must/must_not/scope_hint) render as ``  - <text>``; flow-list fields
    (stages/triggers) render as ``[a, b, c]`` inline.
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
    if criticality is not None:
        lines.append(f"criticality: {criticality}")
    if injection_mode is not None:
        lines.append(f"injection_mode: {injection_mode}")
    if stages is not None:
        lines.append("stages: [" + ", ".join(stages) + "]")
    if triggers is not None:
        lines.append("triggers: [" + ", ".join(triggers) + "]")
    for name, seq in (("must", must), ("must_not", must_not), ("scope_hint", scope_hint)):
        lines.append(f"{name}:")
        for item in seq:
            lines.append(f"  - {_render_scalar(item.strip())}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def parse_protocol_frontmatter(text: str) -> dict[str, Any] | None:
    """Return the parsed field mapping, or None if the block is missing.

    Supports the shape emitted by ``render_protocol_frontmatter``: scalar
    keys on one line, block-list keys (must/must_not/scope_hint) followed
    by ``  - <value>`` rows, and inline flow-list keys (stages/triggers)
    as ``[a, b, c]``.  The v11 fields (criticality/injection_mode/stages/
    triggers) are optional; pre-v11 5-field blocks still parse.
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
            continue
        current_list_key = None
        # inline flow list: stages: [prepare, implement, check, release]
        if tail.startswith("[") and tail.endswith("]"):
            inner = tail[1:-1].strip()
            items = [item.strip().strip("\"'") for item in inner.split(",")] if inner else []
            if any(not item for item in items):
                return None
            result[key] = items
            continue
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
