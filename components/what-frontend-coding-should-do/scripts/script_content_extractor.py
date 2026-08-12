#!/usr/bin/env python3
"""Shared script-layer content extraction for the UI truth gate.

Both render adapters used to assume that user-visible copy only appears in
render markup (`<template>` / JSX). That assumption is systematically false for
`columnDefs`-style UI — AG Grid column definitions, table/chart configs, route
tables, menu tables — which is exactly where the densest business terminology
lives. This module is the single implementation the three former blindspots
converge on:

- pure `.ts` / `.js` / `.mjs` / `.cjs` files (whole-file tree),
- a Vue SFC `<script>` / `<script setup>` block (the AST `_parse_sfc` already
  returns and used to discard),
- non-JSX positions inside a `.tsx` / `.jsx` module.

It returns framework-neutral `(slot, value_kind, value)` triples; each adapter
maps them through its own item builder so per-adapter `candidate_reasons` and
stable-ID derivation stay unchanged.

Honest boundaries of the visibility criteria
--------------------------------------------
The criteria are heuristic and hardcoded on purpose (externalising them to seed
YAML is out of scope until they have been through a few real rounds). They are
modelled on the reference ESLint rule that found 234 genuine strings on a real
consumer project — a rule whose author explicitly did **not** claim zero false
positives. So this module does not pretend to precision it lacks: a false
positive shows up as a normal, enumerable content item that a human clears
through the ordinary evidence overlay, exactly like any other item.

Deliberate divergence from that reference rule: it whitelisted `mock` / `copy`
/ `locale` / `messages` / `dictionary` directories. This module does not.
That rule answers "which layer should this string live in"; the truth gate
answers "who is accountable for this wording", and copy in a `locale/`
directory still needs an authority classification. A directory allowlist here
would be a silent gate weakening, not a precision improvement.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, NamedTuple


SCRIPT_SURFACE = "script-config"
SURFACE_NOT_INFERABLE = "SCRIPT-SURFACE-NOT-INFERABLE"

# Field names whose value is user-visible even when the copy is plain ASCII.
# `name` is deliberately absent: `{ name: 'OrdersRoute' }` is a component/route
# identity far more often than it is copy, and CJK copy under `name` (menu
# tables) is already caught by the non-ASCII criterion below.
# Adding a name here also obliges the render side: a test requires every entry to
# be either registered in `content_attribute_surfaces.ATTRIBUTE_SURFACES` or
# listed in its `SURFACE_AMBIGUOUS_ATTRIBUTES`, so the two layers cannot disagree
# about which names carry copy.
UI_FIELD_NAMES = frozenset({
    "headerName", "header", "headerText", "columnTitle",
    "title", "label", "text", "message", "tooltip", "placeholder",
    "caption", "subtitle", "heading", "hint", "helperText", "description",
    "emptyText", "buttonText", "confirmText", "cancelText", "okText",
    "successMessage", "errorMessage", "warningMessage", "summary",
    "alt", "ariaLabel", "aria-label", "aria-description",
})
# Field names whose value is machine identity, never copy.
STRUCTURAL_FIELD_NAMES = frozenset({
    "key", "field", "id", "name_key", "dataIndex", "prop", "propName",
    "path", "to", "href", "src", "url", "endpoint", "route", "routeName",
    "type", "kind", "component", "icon", "class", "className", "style",
    "ref", "testId", "test-id", "data-testid", "locale", "lang", "format",
    "align", "width", "height", "color", "variant", "size",
})
# Preference order for a sibling stable key inside an array of objects. R6: a
# slot must survive array reordering, so an index is only the last resort.
NATURAL_KEY_FIELDS = (
    "field", "prop", "dataIndex", "key", "id", "code", "path", "to", "routeName", "name",
)
_NATURAL_KEY_TOKEN = re.compile(r"[A-Za-z0-9_.:@/-]{1,80}")
# Machine identity shapes that are never copy, checked against the value itself.
# These are fully anchored and ASCII-only, so a string carrying readable
# non-ASCII text can never match one; they cannot silence CJK copy.
_IDENTIFIER_VALUE_FULL = (
    re.compile(r"[A-Z0-9]+(?:_[A-Z0-9]+)+"),        # SCREAMING_SNAKE enum
    re.compile(r"[A-Z0-9_]{4,}"),                    # SAVEFAILED, ORDER_ID
    re.compile(r"[A-Za-z0-9]+(?:[-_.]+[A-Za-z0-9]+)+"),  # kebab/snake/dotted token
    re.compile(r"\d+(?:\.\d+)*"),                    # 1, 1.2.3
    re.compile(r"[0-9a-fA-F]{8,}"),                  # digest
    # ASCII-only by construction, so it cannot silence CJK copy: `[^\s]*` here
    # used to match any non-whitespace, which made `'tip:请稍候'` a
    # "protocol-ish" token and dropped it, contradicting the note above.
    re.compile(r"[a-z]+:[\x21-\x7e]*"),               # protocol-ish
)
# Prefix rules, so unlike the group above these *can* suppress a non-ASCII
# value: `'./模块'` and `'#标签'` are dropped. Accepted knowingly — a leading
# `.`/`/`/`#` means module path, route, anchor or CSS selector far more often
# than it means copy, and the cost is a false negative rather than a false green
# (a missed item, not a wrongly cleared one).
_IDENTIFIER_VALUE_PREFIX = (
    re.compile(r"[./#]"),                            # ./mod, /api/x, #anchor, .css-class
    re.compile(r"[a-z][a-z0-9+.-]*://"),             # https://
)
_STRING_TYPES = frozenset({"string", "template_string"})
# Type-only positions carry no runtime copy.
_TYPE_ONLY_TYPES = frozenset({
    "type_annotation", "type_alias_declaration", "type_arguments", "type_parameters",
    "interface_declaration", "literal_type", "opting_type_annotation", "omitting_type_annotation",
})
_NAMED_SCOPE_TYPES = frozenset({
    "function_declaration", "generator_function_declaration", "class_declaration",
    "method_definition", "abstract_method_signature",
})


class ScriptContentValue(NamedTuple):
    slot: str
    value_kind: str
    value: str


def _text(source: bytes, node: Any) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8")


def _string_body(source: bytes, node: Any) -> str | None:
    raw = _text(source, node)
    if len(raw) < 2 or raw[0] not in {'"', "'", "`"} or raw[-1] != raw[0]:
        return None
    return raw[1:-1]


def _is_readable_non_ascii(value: str) -> bool:
    """CJK and other non-ASCII scripts, but not stray punctuation or emoji."""
    return any(ord(char) > 0x7F and char.isalpha() for char in value)


def _field_owner(source: bytes, node: Any) -> str | None:
    """The field/binding name that directly owns this string, if any."""
    parent = node.parent
    if parent is None:
        return None
    if parent.type == "pair" and parent.child_by_field_name("value") == node:
        key = parent.child_by_field_name("key")
        if key is None:
            return None
        return _string_body(source, key) if key.type in _STRING_TYPES else _text(source, key)
    if parent.type in {"variable_declarator", "public_field_definition"}:
        if parent.child_by_field_name("value") == node:
            name = parent.child_by_field_name("name")
            return _text(source, name) if name is not None else None
    return None


def _is_import_specifier(source: bytes, node: Any) -> bool:
    parent = node.parent
    if parent is None:
        return False
    if parent.type in {"import_statement", "export_statement", "import_require_clause"}:
        return True
    if parent.type == "arguments":
        call = parent.parent
        if call is not None and call.type in {"call_expression", "new_expression"}:
            function = call.child_by_field_name("function")
            if function is None:
                return False
            if function.type == "import":
                return True
            return _text(source, function) in {"require", "require.resolve", "import.meta.resolve"}
    return False


def _is_already_a_jsx_item(node: Any) -> bool:
    """True when the string sits in a position the JSX visitor owns.

    "Owns" is a claim about position, not about coverage. A string that *is* the
    whole attribute value (`title="x"`) or the whole expression container
    (`{'x'}`, `title={'x'}`) belongs to the render adapter's traversal, so this
    module must not emit a second item for it. A string nested deeper inside an
    expression — `columns={[{headerName:'x'}]}` — does not: no registered
    attribute surface covers `columns`, so it is extracted here.

    The React adapter answers every attribute position it owns: a registered name
    (`content_attribute_surfaces.ATTRIBUTE_SURFACES`) becomes an item with a real
    surface, and an unregistered name carrying copy on a custom component becomes
    an `UNREGISTERED-CONTENT-ATTRIBUTE` blocker. Two positions this predicate
    claims are owned are still answered by nobody, both of them knowingly:
    an unregistered copy-bearing attribute on a *native* element, whose attribute
    vocabulary is the closed HTML set and therefore belongs in the registry
    rather than in a runtime blocker; and JSX inside a `.js` module reached from
    a *Vue* closure, where there is no JSX visitor at all — `extract_script_file`
    blocks that whole file as an unresolved render boundary instead.
    """
    parent = node.parent
    if parent is None:
        return False
    if parent.type == "jsx_attribute":
        return True
    return parent.type == "jsx_expression" and len(parent.named_children) == 1


def _array_elements(array: Any) -> list[Any]:
    """Array elements with comments filtered out.

    tree-sitter reports a comment as a *named* child, so one `// 成本列` line
    inside `columnDefs` would otherwise both disqualify the array from
    sibling-key naming and shift every positional index. Since evidence is
    keyed on the stable ID, that would turn adding a comment into
    `orphan` evidence and therefore a hard scan abort — precisely the drift R6
    exists to prevent.
    """
    return [child for child in array.named_children if child.type != "comment"]


def _natural_keys(source: bytes, array: Any) -> tuple[str, list[str]] | None:
    """A per-element sibling key, or None when no field qualifies for the array."""
    elements = _array_elements(array)
    if not elements or any(element.type != "object" for element in elements):
        return None
    for candidate in NATURAL_KEY_FIELDS:
        values: list[str] = []
        for element in elements:
            body = _object_token_field(source, element, candidate)
            if body is None:
                break
            values.append(body)
        if len(values) == len(elements) and len(set(values)) == len(values):
            return candidate, values
    return None


def _object_token_field(source: bytes, element: Any, candidate: str) -> str | None:
    """`element[candidate]` when it is a plain ASCII token string literal.

    A key that is itself copy would make the slot move whenever the copy is
    edited — the very drift R6 forbids — so CJK values never become keys.
    """
    for pair in element.named_children:
        if pair.type != "pair":
            continue
        key = pair.child_by_field_name("key")
        value = pair.child_by_field_name("value")
        if key is None or value is None:
            continue
        name = _string_body(source, key) if key.type in _STRING_TYPES else _text(source, key)
        if name != candidate:
            continue
        if value.type != "string":
            return None
        body = _string_body(source, value)
        if body is None or not _NATURAL_KEY_TOKEN.fullmatch(body) or _is_readable_non_ascii(body):
            return None
        return body
    return None


def _steps(source: bytes, node: Any, root: Any, key_cache: dict[int, Any]) -> list[str]:
    steps: list[str] = []
    current = node
    while current is not None and current != root:
        parent = current.parent
        if parent is None:
            break
        if parent.type == "pair" and parent.child_by_field_name("value") == current:
            key = parent.child_by_field_name("key")
            if key is not None:
                name = _string_body(source, key) if key.type in _STRING_TYPES else _text(source, key)
                if name:
                    steps.append(name)
        elif parent.type == "array":
            if parent.id not in key_cache:
                key_cache[parent.id] = _natural_keys(source, parent)
            keyed = key_cache[parent.id]
            siblings = _array_elements(parent)
            index = siblings.index(current) if current in siblings else 0
            if keyed is None:
                steps.append(f"[{index}]")
            else:
                field, values = keyed
                steps.append(f"[{field}={values[index]}]")
        elif parent.type in {"variable_declarator", "public_field_definition"}:
            name_node = parent.child_by_field_name("name")
            if name_node is not None:
                steps.append(_text(source, name_node))
        elif parent.type in _NAMED_SCOPE_TYPES:
            name_node = parent.child_by_field_name("name")
            if name_node is not None:
                steps.append(_text(source, name_node))
        elif parent.type == "arguments":
            call = parent.parent
            function = call.child_by_field_name("function") if call is not None else None
            if function is not None and function.type in {"identifier", "member_expression"}:
                steps.append(_text(source, function))
        current = parent
    steps.reverse()
    return steps


def _join(steps: list[str]) -> str:
    if not steps:
        return "literal"
    joined = steps[0]
    for step in steps[1:]:
        joined = f"{joined}{step}" if step.startswith("[") else f"{joined}/{step}"
    return joined


def _candidates(source: bytes, root: Any) -> Iterable[Any]:
    if root.type in _TYPE_ONLY_TYPES:
        return
    if root.type in _STRING_TYPES:
        yield root
        return
    for child in root.named_children:
        yield from _candidates(source, child)


def is_user_visible(value: str, field_name: str | None) -> bool:
    """Combined visibility criteria. See the module docstring on precision."""
    if not value.strip():
        return False
    if field_name in STRUCTURAL_FIELD_NAMES:
        return False
    if any(pattern.fullmatch(value) for pattern in _IDENTIFIER_VALUE_FULL):
        return False
    if any(pattern.match(value) for pattern in _IDENTIFIER_VALUE_PREFIX):
        return False
    return _is_readable_non_ascii(value) or field_name in UI_FIELD_NAMES


def extract_script_values(source: bytes, root: Any, slot_prefix: str) -> list[ScriptContentValue]:
    """Every user-visible string literal reachable from `root`, in source order."""
    key_cache: dict[int, Any] = {}
    found: list[tuple[str, str, str]] = []
    for node in _candidates(source, root):
        if _is_import_specifier(source, node) or _is_already_a_jsx_item(node):
            continue
        body = _string_body(source, node)
        if body is None:
            continue
        field_name = _field_owner(source, node)
        if not is_user_visible(body, field_name):
            continue
        slot = _join(_steps(source, node, root, key_cache))
        value_kind = (
            "dynamic-expression"
            if node.type == "template_string" and "${" in body
            else "literal"
        )
        found.append((f"{slot_prefix}/{slot}", value_kind, body))
    return _disambiguate(found)


def _disambiguate(found: list[tuple[str, str, str]]) -> list[ScriptContentValue]:
    """Two strings can share one declaration path (`a: flag ? 'x' : 'y'`).

    Only such collision groups get a source-order ordinal, so the common shapes
    — object fields and keyed array elements — stay order-independent.
    """
    counts: dict[str, int] = {}
    for slot, _, _ in found:
        counts[slot] = counts.get(slot, 0) + 1
    seen: dict[str, int] = {}
    values: list[ScriptContentValue] = []
    for slot, value_kind, value in found:
        if counts[slot] > 1:
            ordinal = seen.get(slot, 0)
            seen[slot] = ordinal + 1
            slot = f"{slot}#{ordinal}"
        values.append(ScriptContentValue(slot, value_kind, value))
    return values
