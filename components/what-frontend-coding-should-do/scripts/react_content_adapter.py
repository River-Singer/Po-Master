#!/usr/bin/env python3
"""Tree-sitter React JSX/TSX content adapter for the UI truth gate."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Iterable

import content_attribute_surfaces
import script_content_extractor
from content_attribute_surfaces import (
    UNREGISTERED_ATTRIBUTE_CODE,
    surface_for,
    unregistered_copy_attribute,
)
from script_content_extractor import (
    SCRIPT_SURFACE,
    SURFACE_NOT_INFERABLE,
    extract_script_values,
)


ADAPTER_ID = "CONTENT-EXTRACTOR-REACT-TREE-SITTER"
ADAPTER_VERSION = "1.0.0"
TREE_SITTER_VERSION = "0.25.2"
TREE_SITTER_TYPESCRIPT_VERSION = "0.23.2"
# The TSX grammar, not the TypeScript one. The TypeScript grammar rejects JSX
# outright, so one legacy `.js` component used to abort the whole scan with
# `CONTENT-PARSER-FAILED`. TSX in turn rejects `<T>expr` type assertions, which is
# why `.ts` stays on the TypeScript grammar — but that syntax is TypeScript-only
# and cannot appear in a valid `.js`/`.mjs`/`.cjs` file. It was the only
# divergence found when the two grammars of the pinned
# tree-sitter-typescript==0.23.2 were probed against 63 JSX, plain-JS and TS-only
# snippets (comparisons, shifts, generic calls and the generic-call/comparison
# ambiguity, regex, private class fields, CJS/ESM, dynamic import, JSDoc casts,
# template tags, decorators, enums, namespaces, conditional and mapped types).
TSX_GRAMMAR_EXTENSIONS = {".tsx", ".jsx", ".js", ".mjs", ".cjs"}
TEXT_SURFACES = {
    "a": "link",
    "button": "button",
    "div": "body",
    "p": "body",
    "span": "body",
    "main": "body",
    "section": "body",
    "article": "body",
    "aside": "body",
    "nav": "body",
    "header": "body",
    "footer": "body",
    "li": "body",
    "dt": "body",
    "dd": "body",
    "td": "table-cell",
    "th": "table-heading",
    "label": "label",
    "h1": "heading", "h2": "heading", "h3": "heading",
    "h4": "heading", "h5": "heading", "h6": "heading",
    "caption": "table-caption",
    "option": "label",
    "legend": "heading",
}


class ReactContentAdapterError(ValueError):
    pass


_EXTRACTION_MODULES = (content_attribute_surfaces, script_content_extractor)


def adapter_sha256() -> str:
    """Digest of everything that decides what this adapter extracts.

    The shared content-recognition paths live in their own modules, so hashing
    this file alone would let extraction behaviour change without the recorded
    `extractor_profile.adapter_sha256` moving. `_EXTRACTION_MODULES` is checked
    against this adapter's transitive local import closure by a test, so a module
    added later cannot silently stay outside the digest.
    """
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for module in _EXTRACTION_MODULES:
        digest.update(Path(module.__file__).read_bytes())
    return digest.hexdigest()


def _parser(suffix: str):
    try:
        from tree_sitter import Language, Parser
        import tree_sitter_typescript
    except ImportError as exc:
        raise ReactContentAdapterError(
            "CONTENT-EXTRACTOR-UNAVAILABLE: install exact requirements "
            f"tree-sitter=={TREE_SITTER_VERSION} and "
            f"tree-sitter-typescript=={TREE_SITTER_TYPESCRIPT_VERSION}"
        ) from exc
    capsule = (
        tree_sitter_typescript.language_tsx()
        if suffix.lower() in TSX_GRAMMAR_EXTENSIONS
        else tree_sitter_typescript.language_typescript()
    )
    return Parser(Language(capsule))


def parse(source: bytes, suffix: str):
    tree = _parser(suffix).parse(source)
    if tree.root_node.has_error:
        errors = [
            f"{node.type}@{node.start_point[0] + 1}:{node.start_point[1] + 1}"
            for node in _walk(tree.root_node)
            if node.type == "ERROR" or node.is_missing
        ]
        raise ReactContentAdapterError(
            "CONTENT-PARSER-FAILED: " + (", ".join(errors[:20]) or "syntax tree contains errors")
        )
    return tree


def _walk(node: Any) -> Iterable[Any]:
    yield node
    for child in node.named_children:
        yield from _walk(child)


def _text(source: bytes, node: Any) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8")


def _string_value(source: bytes, node: Any) -> str | None:
    if node.type == "string":
        raw = _text(source, node)
        return raw[1:-1] if len(raw) >= 2 and raw[0] in {'"', "'", "`"} and raw[-1] == raw[0] else None
    if node.type == "jsx_expression":
        named = node.named_children
        if len(named) == 1 and named[0].type == "string":
            return _string_value(source, named[0])
    return None


def import_specifiers(source: bytes, suffix: str) -> tuple[list[str], list[str]]:
    tree = parse(source, suffix)
    static: set[str] = set()
    unresolved: set[str] = set()
    for node in _walk(tree.root_node):
        if node.type == "import_statement":
            source_node = node.child_by_field_name("source")
            value = _string_value(source, source_node) if source_node is not None else None
            if value:
                static.add(value)
        elif node.type == "call_expression":
            function = node.child_by_field_name("function")
            if function is None or function.type != "import":
                continue
            arguments = node.child_by_field_name("arguments")
            named = arguments.named_children if arguments is not None else []
            value = _string_value(source, named[0]) if len(named) == 1 else None
            if value:
                static.add(value)
            else:
                unresolved.add(_text(source, arguments)[:120] if arguments is not None else "<missing>")
    return sorted(static), sorted(unresolved)


def exported_symbol(source: bytes, tree: Any) -> str:
    for node in _walk(tree.root_node):
        if node.type not in {"function_declaration", "class_declaration", "lexical_declaration"}:
            continue
        parent = node.parent
        if parent is None or parent.type != "export_statement":
            continue
        name = node.child_by_field_name("name")
        if name is not None:
            return _text(source, name)
        for candidate in _walk(node):
            if candidate.type == "variable_declarator":
                name = candidate.child_by_field_name("name")
                if name is not None:
                    return _text(source, name)
    return "<module>"


def _candidate_reasons(value: str) -> list[str]:
    lowered = value.lower()
    reasons: list[str] = []
    if any(token in value for token in ("已保存", "保存成功", "已生成", "已发布", "已完成", "已就绪", "已查询", "全部完成")):
        reasons.append("COMPLETION-EVIDENCE-REQUIRED")
    if any(token in lowered for token in ("schema", "mock", "todo", "待确认", "字段数量", "列数", "技术实现", "治理")):
        reasons.append("TECHNICAL-GOVERNANCE-CANDIDATE")
    if re.search(r"(?:\b\d{4}[-/]\d{1,2}|\b\d+(?:\.\d+)?\s*(?:条|个|项|列|版本)|工厂|年度|推荐)", value):
        reasons.append("DYNAMIC-BUSINESS-FACT-CANDIDATE")
    return reasons


def _content_id(path: str, symbol: str, surface: str, slot: str) -> str:
    raw = f"{path}|{symbol}|{surface}|{slot}".encode("utf-8")
    return "CONTENT-" + hashlib.sha256(raw).hexdigest()[:20].upper()


def _item(
    *, path: str, symbol: str, file_sha256: str, surface: str, slot: str,
    value_kind: str, value: str, route_ids: list[str],
    extra_reasons: tuple[str, ...] = (),
) -> dict[str, Any]:
    normalized = " ".join(value.split()) if value_kind == "literal" else None
    expression = hashlib.sha256(value.encode("utf-8")).hexdigest() if value_kind != "literal" else None
    return {
        "id": _content_id(path, symbol, surface, slot),
        "page_ids": [], "route_ids": route_ids, "action_ids": [], "acceptance_ids": [],
        "surface": surface,
        "value_kind": value_kind,
        "normalized_text": normalized,
        "expression_fingerprint": expression,
        "coordinate": {
            "file_path": path,
            "symbol": symbol,
            "ast_slot": slot,
            "file_sha256": file_sha256,
        },
        "exposure": "production-business",
        "semantic_class": "unknown",
        "claim_kind": "none",
        "authority_class": "unknown",
        "data_origin": "unknown",
        "origin_refs": [],
        "completion_evidence": None,
        "isolation_evidence": [],
        "evidence_state": "discovered",
        "evidence_refs": [],
        "candidate_reasons": [*_candidate_reasons(value), *extra_reasons],
    }


def _script_items(
    *, path: str, file_sha256: str, route_ids: list[str], source: bytes, root: Any,
) -> list[dict[str, Any]]:
    """Copy that lives outside JSX — `const columnDefs = [{headerName: '…'}]`.

    R7: script has no DOM context, so every item gets the single honest
    `script-config` surface plus a candidate reason recording that the surface
    is a human decision.

    The symbol is pinned to `<module>` rather than `exported_symbol()` on
    purpose: that helper returns the *first* export's name, so adding an export
    above the config would move every script item's stable ID, orphan the old
    IDs and hard-abort the scan — the same class of drift R6 forbids for array
    indices.
    """
    return [
        _item(
            path=path, symbol="<module>", file_sha256=file_sha256, surface=SCRIPT_SURFACE,
            slot=value.slot, value_kind=value.value_kind, value=value.value,
            route_ids=route_ids, extra_reasons=(SURFACE_NOT_INFERABLE,),
        )
        for value in extract_script_values(source, root, "script")
    ]


def _slot(node: Any, root: Any) -> str:
    parts: list[str] = []
    current = node
    while current is not None and current != root:
        parent = current.parent
        if parent is None:
            break
        siblings = [child for child in parent.named_children if child.type == current.type]
        index = siblings.index(current) if current in siblings else 0
        parts.append(f"{current.type}[{index}]")
        current = parent
    return "/".join(reversed(parts))


def _opening(element: Any) -> Any:
    if element.type == "jsx_element":
        return element.child_by_field_name("open_tag")
    return element if element.type == "jsx_self_closing_element" else None


def _tag_name(source: bytes, opening: Any) -> str:
    name = opening.child_by_field_name("name")
    return _text(source, name) if name is not None else ""


def _attributes(source: bytes, opening: Any) -> tuple[dict[str, tuple[str, str]], bool]:
    result: dict[str, tuple[str, str]] = {}
    spread = False
    for child in opening.named_children:
        if child.type == "jsx_expression" and _text(source, child).lstrip().startswith("{..."):
            spread = True
            continue
        if child.type != "jsx_attribute":
            continue
        named = child.named_children
        if not named:
            continue
        name = _text(source, named[0])
        if len(named) == 1:
            result[name] = ("boolean", "true")
            continue
        value_node = named[-1]
        literal = _string_value(source, value_node)
        if literal is not None:
            result[name] = ("literal", literal)
        else:
            raw = _text(source, value_node)
            if value_node.type == "jsx_expression" and raw.startswith("{") and raw.endswith("}"):
                raw = raw[1:-1].strip()
            result[name] = ("dynamic-expression", raw)
    return result, spread


def _surface_for(source: bytes, opening: Any, inherited: str | None) -> str | None:
    tag_name = _tag_name(source, opening).lower()
    attributes, _ = _attributes(source, opening)
    surface = TEXT_SURFACES.get(tag_name, inherited)
    role = attributes.get("role")
    aria_live = attributes.get("aria-live")
    if role and role[0] == "literal" and role[1] in {"status", "alert"}:
        surface = "live-region"
    elif role and role[0] == "literal" and role[1] in {"dialog", "alertdialog"}:
        surface = "dialog"
    elif aria_live and aria_live[0] == "literal" and aria_live[1] != "off":
        surface = "live-region"
    return surface


def extract(path: str, source: bytes, file_sha256: str, route_ids: list[str], suffix: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    tree = parse(source, suffix)
    symbol = exported_symbol(source, tree)
    items: list[dict[str, Any]] = []
    blockers: list[dict[str, str]] = []

    def visit(node: Any, inherited_surface: str | None = None) -> None:
        if node.type not in {"jsx_element", "jsx_self_closing_element"}:
            for child in node.named_children:
                visit(child, inherited_surface)
            return
        opening = _opening(node)
        if opening is None:
            return
        tag_name = _tag_name(source, opening)
        attributes, spread = _attributes(source, opening)
        node_slot = _slot(node, tree.root_node)
        if spread:
            blockers.append({
                "code": "UNRESOLVED-RENDER-BOUNDARY", "object": f"{path}:{node_slot}",
                "message": f"{tag_name} uses spread props; no complete content sink projection is possible",
            })
        custom = bool(tag_name and tag_name[0].isupper())
        child_nodes = [
            child for child in node.named_children
            if child != opening and child.type != "jsx_closing_element"
        ] if node.type == "jsx_element" else []
        for attribute, (kind, value) in attributes.items():
            surface = surface_for(attribute)
            if surface is None:
                # Layer 2: a custom component's prop set is open-ended, so an
                # unregistered name carrying copy must block rather than
                # disappear. `<Empty description="暂无数据" />` used to produce
                # neither an item nor a blocker.
                if custom and kind == "literal" and unregistered_copy_attribute(attribute, value):
                    blockers.append({
                        "code": UNREGISTERED_ATTRIBUTE_CODE, "object": f"{path}:{node_slot}",
                        "message": (
                            f"custom component {tag_name} carries user-visible copy in "
                            f"unregistered attribute {attribute!r}; register its content surface "
                            "or adjudicate the attribute"
                        ),
                    })
                continue
            if kind == "boolean":
                continue
            items.append(_item(
                path=path, symbol=symbol, file_sha256=file_sha256, surface=surface,
                slot=f"{node_slot}/attribute[{attribute}]", value_kind=kind, value=value,
                route_ids=route_ids,
            ))
        if custom and (spread or any(surface_for(attribute) is not None for attribute in attributes)):
            blockers.append({
                "code": "COMPONENT-CONTENT-ADAPTER-REQUIRED", "object": f"{path}:{node_slot}",
                "message": f"custom component {tag_name} exposes content props without a registered adapter",
            })
        if custom and child_nodes:
            blockers.append({
                "code": "COMPONENT-CONTENT-ADAPTER-REQUIRED", "object": f"{path}:{node_slot}",
                "message": f"custom component {tag_name} renders children through an unverified component boundary",
            })
        content_surface = _surface_for(source, opening, inherited_surface)
        if custom and child_nodes:
            content_surface = "component-child"
        if node.type == "jsx_element":
            for child in child_nodes:
                if child.type == "jsx_text" and content_surface:
                    value = " ".join(_text(source, child).split())
                    if value:
                        items.append(_item(
                            path=path, symbol=symbol, file_sha256=file_sha256,
                            surface=content_surface, slot=_slot(child, tree.root_node),
                            value_kind="literal", value=value, route_ids=route_ids,
                        ))
                elif child.type == "jsx_expression" and content_surface:
                    raw = _text(source, child)
                    literal = _string_value(source, child)
                    if literal is not None:
                        items.append(_item(
                            path=path, symbol=symbol, file_sha256=file_sha256,
                            surface=content_surface, slot=_slot(child, tree.root_node),
                            value_kind="literal", value=literal, route_ids=route_ids,
                        ))
                    else:
                        expression = raw[1:-1].strip() if raw.startswith("{") and raw.endswith("}") else raw
                        if expression and not expression.startswith("/*"):
                            items.append(_item(
                                path=path, symbol=symbol, file_sha256=file_sha256,
                                surface=content_surface, slot=_slot(child, tree.root_node),
                                value_kind="dynamic-expression", value=expression, route_ids=route_ids,
                            ))
                else:
                    visit(child, content_surface)

    visit(tree.root_node)
    items.extend(_script_items(
        path=path, file_sha256=file_sha256, route_ids=route_ids,
        source=source, root=tree.root_node,
    ))
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if item["id"] in by_id and by_id[item["id"]] != item:
            raise ReactContentAdapterError(f"content ID collision: {item['id']}")
        by_id[item["id"]] = item
    return sorted(by_id.values(), key=lambda item: item["id"]), blockers
