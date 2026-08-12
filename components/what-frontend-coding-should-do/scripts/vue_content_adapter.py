#!/usr/bin/env python3
"""Tree-sitter Vue 3 SFC content adapter for the UI truth gate."""

from __future__ import annotations

import hashlib
import html
import re
from importlib import metadata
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


ADAPTER_ID = "CONTENT-EXTRACTOR-VUE3-TREE-SITTER"
ADAPTER_VERSION = "1.0.0"
TREE_SITTER_VERSION = "0.25.2"
TREE_SITTER_HTML_VERSION = "0.23.2"
TREE_SITTER_TYPESCRIPT_VERSION = "0.23.2"
# Pure `.js`/`.mjs`/`.cjs` modules inside a Vue closure are parsed with the TSX
# grammar. JSX in a `.js` file is mainstream source and the TypeScript grammar
# rejects it outright, so one such file aborted the whole scan here even after
# the React adapter had been moved onto TSX. `.ts` and every SFC `<script>` block
# stay on the TypeScript grammar: `<T>expr` type assertions are legal there, and
# they are the only construct the TSX grammar rejects while the TypeScript one
# accepts — re-probed across 63 JSX, plain-JS and TS-only snippets against the
# pinned tree-sitter-typescript==0.23.2. A test pins that both adapters pick the
# same grammar for the same pure-script suffix.
SCRIPT_TSX_SUFFIXES = {".js", ".mjs", ".cjs"}
SCRIPT_FILE_SUFFIXES = {".ts", *SCRIPT_TSX_SUFFIXES}
_JSX_NODE_TYPES = frozenset({
    "jsx_element", "jsx_self_closing_element", "jsx_fragment", "jsx_opening_element",
})
TEXT_SURFACES = {
    "a": "link", "button": "button", "div": "body", "p": "body", "span": "body",
    "main": "body", "section": "body", "article": "body", "aside": "body", "nav": "body",
    "header": "body", "footer": "body", "li": "body", "dt": "body", "dd": "body",
    "td": "table-cell", "th": "table-heading", "label": "label",
    "h1": "heading", "h2": "heading", "h3": "heading", "h4": "heading",
    "h5": "heading", "h6": "heading", "caption": "table-caption",
    "option": "label", "legend": "heading",
}
HTML_TAGS = {
    "a", "abbr", "address", "area", "article", "aside", "audio", "b", "base", "bdi", "bdo",
    "blockquote", "body", "br", "button", "canvas", "caption", "cite", "code", "col", "colgroup",
    "data", "datalist", "dd", "del", "details", "dfn", "dialog", "div", "dl", "dt", "em",
    "embed", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "head", "header", "hgroup", "hr", "html", "i", "iframe", "img", "input",
    "ins", "kbd", "label", "legend", "li", "link", "main", "map", "mark", "menu", "meta",
    "meter", "nav", "noscript", "object", "ol", "optgroup", "option", "output", "p", "picture",
    "pre", "progress", "q", "rp", "rt", "ruby", "s", "samp", "script", "search", "section",
    "select", "slot", "small", "source", "span", "strong", "style", "sub", "summary", "sup",
    "table", "tbody", "td", "template", "textarea", "tfoot", "th", "thead", "time", "title",
    "tr", "track", "u", "ul", "var", "video", "wbr", "svg", "path", "g", "circle", "ellipse",
    "line", "polygon", "polyline", "rect", "text", "defs", "use", "symbol", "mask", "clipPath",
}
VUE_BUILT_INS = {
    "teleport", "suspense", "keepalive", "keep-alive", "transition",
    "transitiongroup", "transition-group",
}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
}


class VueContentAdapterError(ValueError):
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


def _dependency_modules() -> tuple[Any, Any, Any, Any]:
    expected = {
        "tree-sitter": TREE_SITTER_VERSION,
        "tree-sitter-html": TREE_SITTER_HTML_VERSION,
        "tree-sitter-typescript": TREE_SITTER_TYPESCRIPT_VERSION,
    }
    for distribution, version in expected.items():
        try:
            actual = metadata.version(distribution)
        except metadata.PackageNotFoundError as exc:
            raise VueContentAdapterError(
                "CONTENT-EXTRACTOR-UNAVAILABLE: install exact requirements "
                f"tree-sitter=={TREE_SITTER_VERSION}, tree-sitter-html=={TREE_SITTER_HTML_VERSION}, "
                f"and tree-sitter-typescript=={TREE_SITTER_TYPESCRIPT_VERSION}"
            ) from exc
        if actual != version:
            raise VueContentAdapterError(
                f"CONTENT-EXTRACTOR-VERSION-MISMATCH: {distribution} expected {version}, found {actual}"
            )
    try:
        from tree_sitter import Language, Parser
        import tree_sitter_html
        import tree_sitter_typescript
    except ImportError as exc:
        raise VueContentAdapterError(
            "CONTENT-EXTRACTOR-UNAVAILABLE: install exact requirements "
            f"tree-sitter=={TREE_SITTER_VERSION}, tree-sitter-html=={TREE_SITTER_HTML_VERSION}, "
            f"and tree-sitter-typescript=={TREE_SITTER_TYPESCRIPT_VERSION}"
        ) from exc
    return Language, Parser, tree_sitter_html, tree_sitter_typescript


def _html_parser() -> Any:
    Language, Parser, tree_sitter_html, _ = _dependency_modules()
    return Parser(Language(tree_sitter_html.language()))


def _typescript_parser(grammar: str = "typescript") -> Any:
    Language, Parser, _, tree_sitter_typescript = _dependency_modules()
    capsule = (
        tree_sitter_typescript.language_tsx() if grammar == "tsx"
        else tree_sitter_typescript.language_typescript()
    )
    return Parser(Language(capsule))


def _walk(node: Any) -> Iterable[Any]:
    yield node
    for child in node.named_children:
        yield from _walk(child)


def _text(source: bytes, node: Any) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8")


def _line_col(source: bytes, offset: int) -> tuple[int, int]:
    before = source[:offset]
    line = before.count(b"\n") + 1
    last_newline = before.rfind(b"\n")
    column = len(before if last_newline < 0 else before[last_newline + 1:]) + 1
    return line, column


def _syntax_errors(root: Any) -> list[Any]:
    return [node for node in _walk(root) if node.type == "ERROR" or node.is_missing]


def _parse_typescript(
    source: bytes, path: str, base_line: int = 1, base_column: int = 1,
    grammar: str = "typescript",
) -> Any:
    tree = _typescript_parser(grammar).parse(source)
    if tree.root_node.has_error:
        errors = []
        for node in _syntax_errors(tree.root_node)[:20]:
            line = base_line + node.start_point[0]
            column = node.start_point[1] + (base_column if node.start_point[0] == 0 else 1)
            errors.append(f"{node.type}@{path}:{line}:{column}")
        raise VueContentAdapterError(
            "CONTENT-PARSER-FAILED: " + (", ".join(errors) or f"TypeScript syntax error in {path}")
        )
    return tree


def _opening(element: Any) -> Any | None:
    for child in element.named_children:
        if child.type in {"start_tag", "self_closing_tag"}:
            return child
    return None


def _tag_name(source: bytes, opening: Any) -> str:
    for child in opening.named_children:
        if child.type == "tag_name":
            return _text(source, child)
    return ""


def _validate_element_pairs(source: bytes, root: Any, path: str) -> None:
    for node in _walk(root):
        if node.type != "element":
            continue
        opening = _opening(node)
        if opening is None or opening.type == "self_closing_tag":
            continue
        opening_name = _tag_name(source, opening)
        closing = next((child for child in node.named_children if child.type == "end_tag"), None)
        if closing is None:
            if opening_name.lower() not in VOID_TAGS:
                line, column = _line_col(source, opening.start_byte)
                raise VueContentAdapterError(
                    f"CONTENT-PARSER-FAILED: missing </{opening_name}>@{path}:{line}:{column}"
                )
            continue
        closing_name = _tag_name(source, closing)
        if closing_name != opening_name:
            line, column = _line_col(source, closing.start_byte)
            raise VueContentAdapterError(
                f"CONTENT-PARSER-FAILED: expected </{opening_name}>, found </{closing_name}>@{path}:{line}:{column}"
            )


def _attribute_value(source: bytes, node: Any) -> tuple[str | None, int]:
    named = node.named_children
    if len(named) < 2:
        return None, node.end_byte
    value_node = named[-1]
    raw = _text(source, value_node)
    offset = value_node.start_byte
    if value_node.type == "quoted_attribute_value" and len(raw) >= 2 and raw[0] in {'"', "'"}:
        raw = raw[1:-1]
        offset += 1
    return html.unescape(raw), offset


def _attributes(source: bytes, opening: Any, path: str) -> dict[str, tuple[str | None, Any, int]]:
    result: dict[str, tuple[str | None, Any, int]] = {}
    for child in opening.named_children:
        if child.type != "attribute" or not child.named_children:
            continue
        name = _text(source, child.named_children[0])
        if name in result:
            line, column = _line_col(source, child.start_byte)
            raise VueContentAdapterError(
                f"CONTENT-PARSER-FAILED: duplicate attribute {name!r}@{path}:{line}:{column}"
            )
        value, offset = _attribute_value(source, child)
        result[name] = (value, child, offset)
    return result


def _parse_sfc(source: bytes, path: str) -> tuple[Any, Any, list[tuple[Any, Any, str]]]:
    try:
        source.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VueContentAdapterError(f"CONTENT-PARSER-FAILED: {path} is not UTF-8") from exc
    tree = _html_parser().parse(source)
    if tree.root_node.has_error:
        errors = []
        for node in _syntax_errors(tree.root_node)[:20]:
            errors.append(f"{node.type}@{path}:{node.start_point[0] + 1}:{node.start_point[1] + 1}")
        raise VueContentAdapterError(
            "CONTENT-PARSER-FAILED: " + (", ".join(errors) or f"malformed SFC {path}")
        )
    _validate_element_pairs(source, tree.root_node, path)
    templates: list[Any] = []
    scripts: list[tuple[Any, Any, str]] = []
    script_kinds: set[str] = set()
    for node in tree.root_node.named_children:
        if node.type == "comment":
            continue
        if node.type == "text" and not _text(source, node).strip():
            continue
        if node.type == "style_element":
            continue
        opening = _opening(node)
        tag = _tag_name(source, opening).lower() if opening is not None else ""
        if node.type == "element" and tag == "template":
            attributes = _attributes(source, opening, path)
            if "src" in attributes:
                raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: template src is unsupported in {path}")
            unknown = sorted(set(attributes) - {"lang"})
            if unknown:
                raise VueContentAdapterError(
                    f"CONTENT-SFC-UNSUPPORTED: unsupported template attributes {unknown} in {path}"
                )
            language = attributes.get("lang", (None, None, 0))[0]
            if language not in {None, "html"}:
                raise VueContentAdapterError(
                    f"CONTENT-SFC-UNSUPPORTED: template language {language!r} is unsupported in {path}"
                )
            if opening.type == "self_closing_tag":
                raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: template must not be self-closing in {path}")
            templates.append(node)
            continue
        if node.type == "script_element" and tag == "script":
            attributes = _attributes(source, opening, path)
            unknown = sorted(set(attributes) - {"setup", "lang", "src"})
            if unknown:
                raise VueContentAdapterError(
                    f"CONTENT-SFC-UNSUPPORTED: unsupported script attributes {unknown} in {path}"
                )
            if "src" in attributes:
                raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: script src is unsupported in {path}")
            if "setup" in attributes and attributes["setup"][0] is not None:
                raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: setup must be boolean in {path}")
            language = attributes.get("lang", (None, None, 0))[0]
            if language is not None and language.lower() not in {"js", "javascript", "ts", "typescript"}:
                raise VueContentAdapterError(
                    f"CONTENT-SFC-UNSUPPORTED: script language {language!r} is unsupported in {path}"
                )
            kind = "setup" if "setup" in attributes else "ordinary"
            if kind in script_kinds:
                raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: duplicate {kind} script in {path}")
            script_kinds.add(kind)
            raw = next((child for child in node.named_children if child.type == "raw_text"), None)
            scripts.append((node, raw, kind))
            continue
        raise VueContentAdapterError(
            f"CONTENT-SFC-UNSUPPORTED: unsupported top-level block {tag or node.type!r} in {path}"
        )
    if len(templates) != 1:
        raise VueContentAdapterError(
            f"CONTENT-SFC-UNSUPPORTED: expected exactly one template in {path}, found {len(templates)}"
        )
    for _, raw, _kind in scripts:
        if raw is None:
            continue
        line, column = _line_col(source, raw.start_byte)
        _parse_typescript(source[raw.start_byte:raw.end_byte], path, line, column)
    return tree, templates[0], scripts


def _ts_string_value(source: bytes, node: Any | None) -> str | None:
    if node is None or node.type not in {"string", "template_string"}:
        return None
    raw = _text(source, node)
    if len(raw) < 2 or raw[0] not in {'"', "'", "`"} or raw[-1] != raw[0]:
        return None
    if raw[0] == "`" and "${" in raw:
        return None
    return raw[1:-1]


def _runtime_import_names(source: bytes, statement: Any) -> set[str]:
    clause = next((child for child in statement.named_children if child.type == "import_clause"), None)
    if clause is None:
        return set()
    prefix = source[statement.start_byte:clause.start_byte].decode("utf-8")
    if re.match(r"\s*import\s+type\b", prefix):
        return set()
    names: set[str] = set()
    for child in clause.named_children:
        if child.type == "identifier":
            names.add(_text(source, child))
        elif child.type == "named_imports":
            for specifier in child.named_children:
                if specifier.type != "import_specifier":
                    continue
                raw_specifier = _text(source, specifier).lstrip()
                if raw_specifier.startswith("type "):
                    continue
                identifiers = [item for item in specifier.named_children if item.type == "identifier"]
                if identifiers:
                    names.add(_text(source, identifiers[-1]))
    return names


def _script_imports(
    source: bytes, path: str, raw: Any,
) -> tuple[set[str], set[str], dict[str, set[str]]]:
    script = source[raw.start_byte:raw.end_byte]
    line, column = _line_col(source, raw.start_byte)
    tree = _parse_typescript(script, path, line, column)
    static: set[str] = set()
    unresolved: set[str] = set()
    bindings: dict[str, set[str]] = {}
    for node in _walk(tree.root_node):
        if node.type == "import_statement":
            value = _ts_string_value(script, node.child_by_field_name("source"))
            if value:
                static.add(value)
                if value.startswith("."):
                    bindings.setdefault(value, set()).update(_runtime_import_names(script, node))
        elif node.type == "call_expression":
            function = node.child_by_field_name("function")
            function_text = _text(script, function) if function is not None else ""
            if function is not None and function.type == "import":
                arguments = node.child_by_field_name("arguments")
                named = arguments.named_children if arguments is not None else []
                value = _ts_string_value(script, named[0]) if len(named) == 1 else None
                if value:
                    static.add(value)
                else:
                    unresolved.add(_text(script, arguments)[:120] if arguments is not None else "<missing>")
            elif function_text in {"import.meta.glob", "import.meta.globEager"}:
                unresolved.add(_text(script, node)[:120])
    return static, unresolved, bindings


def import_details(
    source: bytes, suffix: str = ".vue", path: str = "<vue-sfc>",
) -> tuple[list[str], list[str], dict[str, list[str]]]:
    if suffix.lower() != ".vue":
        raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: Vue adapter cannot parse {suffix}")
    _, _, scripts = _parse_sfc(source, path)
    static: set[str] = set()
    unresolved: set[str] = set()
    bindings: dict[str, set[str]] = {}
    for _, raw, _kind in scripts:
        if raw is None:
            continue
        found, open_boundaries, found_bindings = _script_imports(source, path, raw)
        static.update(found)
        unresolved.update(open_boundaries)
        for specifier, names in found_bindings.items():
            bindings.setdefault(specifier, set()).update(names)
    return (
        sorted(static),
        sorted(unresolved),
        {specifier: sorted(names) for specifier, names in sorted(bindings.items())},
    )


def import_specifiers(source: bytes, suffix: str = ".vue", path: str = "<vue-sfc>") -> tuple[list[str], list[str]]:
    static, unresolved, _ = import_details(source, suffix, path)
    return static, unresolved


def _candidate_reasons(value: str) -> list[str]:
    lowered = value.lower()
    reasons: list[str] = []
    if any(token in lowered for token in (
        "已保存", "保存成功", "已生成", "已发布", "已完成", "已就绪", "全部完成",
        "completed", "successfully saved", "ready",
    )):
        reasons.append("COMPLETION-EVIDENCE-REQUIRED")
    if any(token in lowered for token in (
        "schema", "mock", "todo", "待确认", "字段数量", "列数", "技术实现", "治理",
    )):
        reasons.append("TECHNICAL-GOVERNANCE-CANDIDATE")
    if re.search(r"(?:\b\d{4}[-/]\d{1,2}|\b\d+(?:\.\d+)?\s*(?:条|个|项|列|版本)|工厂|年度|推荐)", value):
        reasons.append("DYNAMIC-BUSINESS-FACT-CANDIDATE")
    return reasons


def _content_id(path: str, symbol: str, surface: str, slot: str) -> str:
    raw = f"{path}|{symbol}|{surface}|{slot}".encode("utf-8")
    return "CONTENT-" + hashlib.sha256(raw).hexdigest()[:20].upper()


def _item(
    *, path: str, file_sha256: str, surface: str, slot: str,
    value_kind: str, value: str, route_ids: list[str],
    extra_reasons: tuple[str, ...] = (),
) -> dict[str, Any]:
    normalized = " ".join(value.split()) if value_kind == "literal" else None
    expression = hashlib.sha256(value.encode("utf-8")).hexdigest() if value_kind != "literal" else None
    return {
        "id": _content_id(path, "<default>", surface, slot),
        "page_ids": [], "route_ids": route_ids, "action_ids": [], "acceptance_ids": [],
        "surface": surface, "value_kind": value_kind, "normalized_text": normalized,
        "expression_fingerprint": expression,
        "coordinate": {
            "file_path": path, "symbol": "<default>", "ast_slot": slot,
            "file_sha256": file_sha256,
        },
        "exposure": "production-business", "semantic_class": "unknown", "claim_kind": "none",
        "authority_class": "unknown", "data_origin": "unknown", "origin_refs": [],
        "completion_evidence": None, "isolation_evidence": [], "evidence_state": "discovered",
        "evidence_refs": [], "candidate_reasons": [*_candidate_reasons(value), *extra_reasons],
    }


def _script_items(
    *, path: str, file_sha256: str, route_ids: list[str],
    script: bytes, root: Any, slot_prefix: str,
) -> list[dict[str, Any]]:
    """Copy that lives in script config, not in the template.

    R7: script has no DOM context, so every item gets the single honest
    `script-config` surface plus a candidate reason recording that the surface
    is a human decision. Guessing a surface from field names would pollute the
    downstream a11y judgements that read `surface`.
    """
    return [
        _item(
            path=path, file_sha256=file_sha256, surface=SCRIPT_SURFACE, slot=value.slot,
            value_kind=value.value_kind, value=value.value, route_ids=route_ids,
            extra_reasons=(SURFACE_NOT_INFERABLE,),
        )
        for value in extract_script_values(script, root, slot_prefix)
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


def _validate_expression(expression: str, source: bytes, offset: int, path: str, mode: str = "expression") -> None:
    line, column = _line_col(source, offset)
    value = html.unescape(expression).strip()
    if not value:
        raise VueContentAdapterError(f"CONTENT-PARSER-FAILED: empty Vue {mode}@{path}:{line}:{column}")
    if mode == "handler":
        synthetic = f"function __vue_handler(){{{value}}}".encode("utf-8")
    elif mode == "binding":
        synthetic = f"const {value} = __vue_slot".encode("utf-8")
    else:
        synthetic = f"({value})".encode("utf-8")
    _parse_typescript(synthetic, path, line, column)


def _split_v_for(value: str) -> tuple[str, str] | None:
    quote: str | None = None
    escaped = False
    depth = 0
    index = 0
    while index < len(value):
        char = value[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {'"', "'", "`"}:
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}" and depth:
            depth -= 1
        elif depth == 0:
            match = re.match(r"\s+(?:in|of)\s+", value[index:])
            if match:
                return value[:index].strip(), value[index + match.end():].strip()
        index += 1
    return None


def _validate_directive(
    name: str, value: str | None, value_offset: int, source: bytes, path: str,
) -> tuple[str, str | None, list[dict[str, str]]]:
    blockers: list[dict[str, str]] = []
    lower = name.lower()
    if lower.startswith((".", "^")) and len(lower) > 1:
        argument = lower[1:].split(".", 1)[0]
        if value is None:
            raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: {name} requires a value in {path}")
        _validate_expression(value, source, value_offset, path)
        return "bind", argument, blockers
    if lower.startswith(":") or lower.startswith("v-bind:"):
        argument = lower[1:] if lower.startswith(":") else lower[len("v-bind:"):]
        argument = argument.split(".", 1)[0]
        if argument.startswith("["):
            blockers.append({"code": "UNSUPPORTED-VUE-DIRECTIVE", "object": path,
                             "message": f"dynamic directive argument {name!r} is unsupported"})
        if value is None:
            raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: {name} requires a value in {path}")
        _validate_expression(value, source, value_offset, path)
        return "bind", argument, blockers
    if lower == "v-bind":
        if value is None:
            raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: object v-bind requires a value in {path}")
        _validate_expression(value, source, value_offset, path)
        blockers.append({"code": "UNRESOLVED-RENDER-BOUNDARY", "object": path,
                         "message": "object-form v-bind can introduce unenumerated content props"})
        return "bind-object", None, blockers
    if lower.startswith("@") or lower.startswith("v-on:"):
        if value is None:
            raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: {name} requires a handler in {path}")
        _validate_expression(value, source, value_offset, path, "handler")
        return "on", None, blockers
    if lower.startswith("#") or lower.startswith("v-slot:") or lower == "v-slot":
        if value:
            binding = value.strip()
            if binding.startswith("(") and binding.endswith(")"):
                binding = binding[1:-1].strip()
            _validate_expression(binding, source, value_offset, path, "binding")
        blockers.append({"code": "COMPONENT-CONTENT-ADAPTER-REQUIRED", "object": path,
                         "message": "scoped/named slot content crosses an unverified component boundary"})
        return "slot", None, blockers
    if lower == "v-for":
        if value is None:
            raise VueContentAdapterError(f"CONTENT-PARSER-FAILED: v-for requires a value in {path}")
        parts = _split_v_for(value)
        if parts is None:
            raise VueContentAdapterError(f"CONTENT-PARSER-FAILED: invalid v-for expression in {path}")
        lhs, rhs = parts
        if lhs.startswith("(") and lhs.endswith(")"):
            lhs = lhs[1:-1].strip()
        line, column = _line_col(source, value_offset)
        _parse_typescript(f"const [{lhs}] = []".encode("utf-8"), path, line, column)
        _validate_expression(rhs, source, value_offset + max(value.find(rhs), 0), path)
        return "control", None, blockers
    if lower in {"v-if", "v-else-if", "v-show", "v-model", "v-memo", "v-text", "v-html"}:
        if value is None:
            raise VueContentAdapterError(f"CONTENT-PARSER-FAILED: {name} requires a value in {path}")
        _validate_expression(value, source, value_offset, path)
        if lower == "v-html":
            blockers.append({"code": "UNRESOLVED-RENDER-BOUNDARY", "object": path,
                             "message": "v-html content cannot be closed by the SFC AST adapter"})
        return lower[2:], None, blockers
    if lower in {"v-else", "v-once", "v-cloak"}:
        if value is not None:
            raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: {name} must be boolean in {path}")
        return "control", None, blockers
    if lower == "v-pre" or lower.startswith("v-"):
        blockers.append({"code": "UNSUPPORTED-VUE-DIRECTIVE", "object": path,
                         "message": f"Vue directive {name!r} is not covered by this adapter"})
        return "unsupported", None, blockers
    return "attribute", None, blockers


def _interpolation_segments(raw: str, path: str) -> list[tuple[str, str, int]]:
    segments: list[tuple[str, str, int]] = []
    cursor = 0
    literal_start = 0
    while True:
        opening = raw.find("{{", cursor)
        if opening < 0:
            if literal_start < len(raw):
                segments.append(("literal", raw[literal_start:], literal_start))
            break
        if opening > literal_start:
            segments.append(("literal", raw[literal_start:opening], literal_start))
        index = opening + 2
        expression_start = index
        quote: str | None = None
        escaped = False
        line_comment = False
        block_comment = False
        stack: list[str] = []
        while index < len(raw):
            char = raw[index]
            following = raw[index + 1] if index + 1 < len(raw) else ""
            if line_comment:
                if char in "\r\n":
                    line_comment = False
                index += 1
                continue
            if block_comment:
                if char == "*" and following == "/":
                    block_comment = False
                    index += 2
                else:
                    index += 1
                continue
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
                index += 1
                continue
            if char == "/" and following == "/":
                line_comment = True
                index += 2
                continue
            if char == "/" and following == "*":
                block_comment = True
                index += 2
                continue
            if char in {'"', "'", "`"}:
                quote = char
                index += 1
                continue
            if char in "([{":
                stack.append(char)
                index += 1
                continue
            if char in ")]}" and stack:
                stack.pop()
                index += 1
                continue
            if char == "}" and following == "}" and not stack:
                segments.append(("dynamic-expression", raw[expression_start:index], expression_start))
                cursor = index + 2
                literal_start = cursor
                break
            index += 1
        else:
            raise VueContentAdapterError(f"CONTENT-PARSER-FAILED: unterminated interpolation in {path}")
    return segments


def _is_custom_component(tag: str) -> bool:
    lower = tag.lower()
    return lower not in HTML_TAGS and lower not in VUE_BUILT_INS and lower not in {"component", "slot"}


def _component_key(value: str) -> str:
    return value.replace("-", "").casefold()


def extract(
    path: str, source: bytes, file_sha256: str, route_ids: list[str], suffix: str = ".vue",
    closed_component_names: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    if suffix.lower() != ".vue":
        raise VueContentAdapterError(f"CONTENT-SFC-UNSUPPORTED: Vue adapter cannot extract {suffix}")
    tree, template, scripts = _parse_sfc(source, path)
    items: list[dict[str, Any]] = []
    blockers: list[dict[str, str]] = []
    closed_component_keys = {_component_key(name) for name in (closed_component_names or set())}

    def add_text_run(nodes: list[Any], surface: str, root: Any) -> None:
        raw = source[nodes[0].start_byte:nodes[-1].end_byte].decode("utf-8")
        base_slot = _slot(nodes[0], root)
        for index, (kind, value, start) in enumerate(_interpolation_segments(raw, path)):
            value = html.unescape(value)
            if kind == "literal" and not " ".join(value.split()):
                continue
            if kind != "literal":
                offset = nodes[0].start_byte + len(raw[:start].encode("utf-8"))
                _validate_expression(value, source, offset, path)
            items.append(_item(
                path=path, file_sha256=file_sha256, surface=surface,
                slot=f"{base_slot}/{kind}[{index}]", value_kind=kind,
                value=value.strip() if kind != "literal" else value, route_ids=route_ids,
            ))

    def visit(node: Any, inherited_surface: str | None = None) -> None:
        if node.type in {"script_element", "style_element"}:
            line, column = _line_col(source, node.start_byte)
            raise VueContentAdapterError(
                f"CONTENT-SFC-UNSUPPORTED: {node.type} inside template@{path}:{line}:{column}"
            )
        if node.type != "element":
            for child in node.named_children:
                visit(child, inherited_surface)
            return
        opening = _opening(node)
        if opening is None:
            return
        tag = _tag_name(source, opening)
        lower_tag = tag.lower()
        attributes = _attributes(source, opening, path)
        node_slot = _slot(node, tree.root_node)
        object_ref = f"{path}:{node_slot}"
        role = attributes.get("role", (None, None, 0))[0]
        aria_live = attributes.get("aria-live", (None, None, 0))[0]
        surface = TEXT_SURFACES.get(lower_tag, inherited_surface)
        if role in {"status", "alert"}:
            surface = "live-region"
        elif role in {"dialog", "alertdialog"}:
            surface = "dialog"
        elif aria_live not in {None, "off"}:
            surface = "live-region"
        if lower_tag == "template":
            surface = inherited_surface
        custom = _is_custom_component(tag)
        content_children = [
            child for child in node.named_children
            if child != opening and child.type != "end_tag"
            and not (child.type == "text" and not _text(source, child).strip())
            and child.type != "comment"
        ]
        directive_kinds: set[str] = set()
        content_prop = False
        render_target_boundary = False
        for name, (value, _, value_offset) in attributes.items():
            kind, argument, directive_blockers = _validate_directive(name, value, value_offset, source, object_ref)
            blockers.extend(directive_blockers)
            directive_kinds.add(kind)
            attribute_name = argument if kind == "bind" else name.lower()
            # `:[key]="x"` binds a name computed at runtime, so no static surface
            # can be claimed for it. It already raises UNSUPPORTED-VUE-DIRECTIVE;
            # without this guard the registry's name normalisation would strip the
            # brackets and read `:[title]` as the `title` surface.
            dynamic_argument = kind == "bind" and (argument or "").startswith("[")
            attribute_surface = (
                None if dynamic_argument or not attribute_name else surface_for(attribute_name)
            )
            if (kind == "bind" and argument == "is") or (
                kind == "attribute" and name.lower() == "is" and value is not None
            ):
                render_target_boundary = True
            if kind == "attribute" and attribute_surface is not None and value is not None:
                items.append(_item(
                    path=path, file_sha256=file_sha256, surface=attribute_surface,
                    slot=f"{node_slot}/attribute[{name}]", value_kind="literal", value=value,
                    route_ids=route_ids,
                ))
                content_prop = True
            elif kind == "bind" and attribute_surface is not None and value is not None:
                items.append(_item(
                    path=path, file_sha256=file_sha256, surface=attribute_surface,
                    slot=f"{node_slot}/attribute[{name}]", value_kind="dynamic-expression",
                    value=html.unescape(value).strip(), route_ids=route_ids,
                ))
                content_prop = True
            elif kind in {"text", "html"} and value is not None:
                items.append(_item(
                    path=path, file_sha256=file_sha256, surface=surface or "body",
                    slot=f"{node_slot}/directive[{name}]", value_kind="dynamic-expression",
                    value=html.unescape(value).strip(), route_ids=route_ids,
                ))
            elif custom and kind in {"attribute", "bind", "bind-object", "unsupported"}:
                if name.lower() not in {"class", "style", "id", "key", "ref"}:
                    content_prop = True
                # Layer 2, same backstop as the React path: name the attribute
                # that carries the copy instead of only reporting that this
                # component crosses an unverified boundary.
                if kind == "attribute" and value is not None and unregistered_copy_attribute(name, value):
                    blockers.append({
                        "code": UNREGISTERED_ATTRIBUTE_CODE, "object": object_ref,
                        "message": (
                            f"custom component {tag} carries user-visible copy in "
                            f"unregistered attribute {name!r}; register its content surface "
                            "or adjudicate the attribute"
                        ),
                    })
        if lower_tag == "component":
            blockers.append({"code": "UNRESOLVED-RENDER-BOUNDARY", "object": object_ref,
                             "message": "dynamic <component> render target cannot be closed"})
        elif render_target_boundary:
            blockers.append({"code": "UNRESOLVED-RENDER-BOUNDARY", "object": object_ref,
                             "message": f"{tag} uses an is render target that cannot be closed"})
        if lower_tag == "slot":
            blockers.append({"code": "UNRESOLVED-RENDER-BOUNDARY", "object": object_ref,
                             "message": "slot outlet content cannot be closed from this SFC"})
        if custom and (content_prop or content_children or "slot" in directive_kinds):
            blockers.append({"code": "COMPONENT-CONTENT-ADAPTER-REQUIRED", "object": object_ref,
                             "message": f"custom component {tag} crosses an unverified content boundary"})
        elif custom and _component_key(tag) not in closed_component_keys:
            blockers.append({"code": "COMPONENT-CONTENT-ADAPTER-REQUIRED", "object": object_ref,
                             "message": f"custom component {tag} has no closed local Vue SFC import"})
        child_surface = "component-child" if custom and content_children else (surface or "body")
        children = [child for child in node.named_children if child != opening and child.type != "end_tag"]
        index = 0
        while index < len(children):
            child = children[index]
            if child.type in {"text", "entity"}:
                run = [child]
                index += 1
                while index < len(children) and children[index].type in {"text", "entity"}:
                    run.append(children[index])
                    index += 1
                add_text_run(run, child_surface, tree.root_node)
                continue
            if child.type != "comment":
                visit(child, child_surface)
            index += 1

    for child in template.named_children:
        if child != _opening(template) and child.type != "end_tag":
            visit(child, "body")
    # Script blocks need their own traversal: the template visitor raises
    # CONTENT-SFC-UNSUPPORTED on `script_element` as a deliberate guard against
    # script nested *inside* a template, so feeding these nodes back into it
    # would self-trip that assertion.
    for _, raw, kind in scripts:
        if raw is None:
            continue
        script = source[raw.start_byte:raw.end_byte]
        line, column = _line_col(source, raw.start_byte)
        script_tree = _parse_typescript(script, path, line, column)
        items.extend(_script_items(
            path=path, file_sha256=file_sha256, route_ids=route_ids,
            script=script, root=script_tree.root_node, slot_prefix=f"script[{kind}]",
        ))
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if item["id"] in by_id and by_id[item["id"]] != item:
            raise VueContentAdapterError(f"content ID collision: {item['id']}")
        by_id[item["id"]] = item
    return sorted(by_id.values(), key=lambda item: item["id"]), blockers


def extract_script_file(
    path: str, source: bytes, file_sha256: str, route_ids: list[str], suffix: str = ".ts",
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Content items from a pure `.ts`/`.js` module inside a Vue closure.

    These files used to enter `coverage.scanned_file_count` and contribute zero
    items, which decoupled the coverage number from mapping completeness — the
    hardest form of this defect to notice. A pure script module is legal in both
    stacks, so it never participates in the mixed-stack framework decision.

    `.js`/`.mjs`/`.cjs` are parsed with the TSX grammar (see
    `SCRIPT_TSX_SUFFIXES`), which stops such a file from aborting the scan. The
    Vue adapter has no JSX visitor, so any JSX markup that then parses is
    reported as an unresolved render boundary: the copy in its markup is outside
    this adapter's reach, and turning the previous hard abort into a silent pass
    would trade one failure mode for a worse one.
    """
    suffix_lower = suffix.lower()
    if suffix_lower not in SCRIPT_FILE_SUFFIXES:
        raise VueContentAdapterError(
            f"CONTENT-SFC-UNSUPPORTED: Vue adapter cannot extract script {suffix}"
        )
    tree = _parse_typescript(
        source, path,
        grammar="tsx" if suffix_lower in SCRIPT_TSX_SUFFIXES else "typescript",
    )
    items = _script_items(
        path=path, file_sha256=file_sha256, route_ids=route_ids,
        script=source, root=tree.root_node, slot_prefix="script",
    )
    blockers: list[dict[str, str]] = []
    if any(node.type in _JSX_NODE_TYPES for node in _walk(tree.root_node)):
        blockers.append({
            "code": "UNRESOLVED-RENDER-BOUNDARY", "object": path,
            "message": (
                "JSX render markup in a Vue closure has no render adapter here; "
                "copy inside its markup is outside the content map"
            ),
        })
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if item["id"] in by_id and by_id[item["id"]] != item:
            raise VueContentAdapterError(f"content ID collision: {item['id']}")
        by_id[item["id"]] = item
    return sorted(by_id.values(), key=lambda item: item["id"]), blockers
