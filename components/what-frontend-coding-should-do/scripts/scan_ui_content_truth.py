#!/usr/bin/env python3
"""Scan and verify production-reachable framework-supported UI content."""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import hashlib
import json
import os
import re
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from delivery_truth_contract import DeliveryTruthError, atomic_write, digest_value, load_object, pretty_bytes
from frontend_backend_contract import require_id_list, require_records, require_text
from react_content_adapter import (
    ADAPTER_ID as REACT_ADAPTER_ID,
    ADAPTER_VERSION as REACT_ADAPTER_VERSION,
    ReactContentAdapterError,
    adapter_sha256 as react_adapter_sha256,
    extract as extract_react,
    import_specifiers as react_import_specifiers,
)
from script_content_extractor import SURFACE_NOT_INFERABLE
from vue_content_adapter import (
    ADAPTER_ID as VUE_ADAPTER_ID,
    ADAPTER_VERSION as VUE_ADAPTER_VERSION,
    TREE_SITTER_HTML_VERSION,
    TREE_SITTER_TYPESCRIPT_VERSION,
    TREE_SITTER_VERSION,
    VueContentAdapterError,
    adapter_sha256 as vue_adapter_sha256,
    extract as extract_vue,
    extract_script_file as extract_vue_script_file,
    import_details as vue_import_details,
)


OUTPUT_PATH = "outputs/frontend/20_verified/07_ui-content-truth-map.yaml"
SOURCE_EXTENSIONS = (".tsx", ".jsx", ".ts", ".js", ".mjs", ".cjs", ".vue")
RENDER_MARKUP_EXTENSIONS = {".tsx", ".jsx", ".vue"}
# Legal in a React and a Vue closure alike, so these never decide the framework.
PURE_SCRIPT_EXTENSIONS = {".ts", ".js", ".mjs", ".cjs"}
SEMANTIC_CLASSES = {
    "business-fact", "business-action", "business-feedback", "business-guidance",
    "error-recovery", "accessibility-label", "technical-governance", "unknown",
}
CLAIM_KINDS = {
    "none", "local-state", "request-accepted", "business-completed", "aggregate-completed", "ready",
}
AUTHORITY_CLASSES = {
    "bp-baseline", "bp-accepted-delta", "business-content-owner", "backend-baseline",
    "frontend-engineering", "user-input", "unknown",
}
DATA_ORIGINS = {
    "static-copy", "approved-static-config", "service-response", "user-input", "approved-derived",
    "fixture", "synthetic", "research", "demo", "unknown",
}
NON_WAIVABLE_ORIGINS = {"fixture", "synthetic", "research", "demo"}
ALLOWED_EXTERNAL_RENDER_IMPORTS = {
    "react",
    "react-dom",
    "react-dom/client",
    "react/jsx-dev-runtime",
    "react/jsx-runtime",
}
ALLOWED_VUE_EXTERNAL_RENDER_IMPORTS = {"vue", "@vue/runtime-core", "@vue/runtime-dom"}
EVIDENCE_SCHEMA_VERSION = 4
# `3` records no adjudicated wording at all. It stays accepted so an evidence
# file written against the older contract degrades item by item (D1) instead of
# aborting the scan; because no v3 entry can carry `wording_digest`, every one of
# its items blocks as un-adjudicated wording. Nothing about v3 is applied.
LEGACY_EVIDENCE_SCHEMA_VERSIONS = frozenset({3})


def _safe_source(root: Path, relative: str) -> Path:
    if not relative or "\\" in relative or relative.startswith("/") or ":" in relative:
        raise DeliveryTruthError(f"unsafe route/source path: {relative!r}")
    path = root.joinpath(*Path(relative).parts)
    try:
        path.resolve(strict=False).relative_to(root.resolve())
    except ValueError as exc:
        raise DeliveryTruthError(f"route/source path escapes project: {relative}") from exc
    current = root.resolve()
    for part in Path(relative).parts:
        current = current / part
        if current.exists() and (current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction())):
            raise DeliveryTruthError(f"linked route/source path is forbidden: {relative}")
    if not path.is_file():
        raise DeliveryTruthError(f"route/source file is missing: {relative}")
    return path


def _resolve_import(root: Path, importer: Path, specifier: str) -> Path | None:
    if not specifier.startswith("."):
        return None
    base = importer.parent / specifier
    candidates = [base]
    if not base.suffix:
        candidates.extend(base.with_suffix(ext) for ext in SOURCE_EXTENSIONS)
        candidates.extend(base / f"index{ext}" for ext in SOURCE_EXTENSIONS)
    matches: list[Path] = []
    resolved_root = root.resolve()
    for candidate in candidates:
        if not candidate.is_file():
            continue
        lexical = Path(os.path.abspath(candidate))
        try:
            lexical_relative = lexical.relative_to(resolved_root)
        except ValueError as exc:
            raise DeliveryTruthError(f"local import escapes project root: {specifier}") from exc
        safe = _safe_source(root, lexical_relative.as_posix())
        matches.append(Path(os.path.abspath(safe)))
    if len(matches) > 1:
        relative_matches = sorted(candidate.relative_to(resolved_root).as_posix() for candidate in matches)
        raise DeliveryTruthError(
            f"CONTENT-IMPORT-AMBIGUOUS: production import {specifier!r} from "
            f"{importer.relative_to(root).as_posix()} matches {relative_matches}"
        )
    if matches:
        resolved = matches[0].resolve()
        try:
            resolved.relative_to(resolved_root)
        except ValueError as exc:
            raise DeliveryTruthError(f"local import escapes project root: {specifier}") from exc
        return resolved
    raise DeliveryTruthError(f"cannot resolve production import {specifier!r} from {importer.relative_to(root).as_posix()}")


def _route_id(relative: str) -> str:
    token = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16].upper()
    return f"ROUTE-{token}"


def wording_digest(item: dict[str, Any]) -> str:
    """Digest of the wording an adjudication is about, independent of the slot.

    A stable ID answers "which position in the source", and deliberately only
    that: R6 keys a script slot on a sibling field precisely so the slot survives
    array reordering and comment insertion. That makes the ID copy-insensitive,
    so carrying an adjudication forward by ID alone would inherit an
    `authority_class` for wording nobody reviewed — `单件VSI A价` becoming
    `整车VSI A价` keeps the field key, the slot and the ID while changing the
    business meaning by a multiplier.

    This digest is the second, independent dimension: which wording. Both are
    needed, and neither replaces the other.

    It covers all three value fields an adapter derives: a literal item carries
    `normalized_text`, a `dynamic-expression` item carries
    `expression_fingerprint` instead, and `value_kind` says which — so turning a
    slot's copy into an interpolated expression moves the digest as surely as
    rewriting the copy does.
    """
    return digest_value({
        "value_kind": item.get("value_kind"),
        "normalized_text": item.get("normalized_text"),
        "expression_fingerprint": item.get("expression_fingerprint"),
    })


def discover(
    root: Path, route_entries: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, str]], str]:
    if not route_entries or len(route_entries) != len(set(route_entries)):
        raise DeliveryTruthError("--route-entry must be a non-empty unique list")
    queue = [_safe_source(root, value) for value in sorted(route_entries)]
    entry_routes = {path.resolve(): _route_id(path.relative_to(root).as_posix()) for path in queue}
    visited: dict[Path, set[str]] = {}
    closed_vue_components: dict[Path, set[str]] = {}
    blockers: list[dict[str, str]] = []
    source_sets: list[dict[str, Any]] = []
    while queue:
        path = queue.pop(0).resolve()
        inherited_routes = {
            route_id for parent, routes in visited.items()
            if parent == path for route_id in routes
        }
        route_ids = set(inherited_routes)
        if path in entry_routes:
            route_ids.add(entry_routes[path])
        previous = visited.setdefault(path, set())
        new_routes = route_ids - previous
        previous.update(route_ids)
        source = path.read_bytes()
        relative = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        if suffix == ".vue":
            static_imports, unresolved_imports, vue_bindings = vue_import_details(source, path.suffix, relative)
        elif suffix in {".tsx", ".jsx", ".ts", ".js", ".mjs", ".cjs"}:
            static_imports, unresolved_imports = react_import_specifiers(source, path.suffix)
            vue_bindings = {}
        else:
            raise DeliveryTruthError(
                f"CONTENT-EXTRACTOR-UNSUPPORTED: no import parser for {relative} ({suffix or '<no suffix>'})"
            )
        for expression in unresolved_imports:
            blockers.append({
                "code": "UNRESOLVED-RENDER-BOUNDARY", "object": path.relative_to(root).as_posix(),
                "message": f"dynamic import cannot be closed: {expression}",
            })
        for specifier in static_imports:
            imported = _resolve_import(root, path, specifier)
            if imported is None:
                if suffix in {".tsx", ".jsx"} and specifier not in ALLOWED_EXTERNAL_RENDER_IMPORTS:
                    blockers.append({
                        "code": "EXTERNAL-RENDER-DEPENDENCY", "object": path.relative_to(root).as_posix(),
                        "message": f"external render import {specifier!r} needs a registered content adapter or explicit closure",
                    })
                elif suffix == ".vue" and specifier not in ALLOWED_VUE_EXTERNAL_RENDER_IMPORTS:
                    blockers.append({
                        "code": "EXTERNAL-RENDER-DEPENDENCY", "object": relative,
                        "message": f"external Vue render import {specifier!r} needs a registered content adapter or explicit closure",
                    })
                continue
            if suffix == ".vue" and imported.suffix.lower() == ".vue":
                closed_vue_components.setdefault(path, set()).update(vue_bindings.get(specifier, []))
            imported_routes = visited.setdefault(imported, set())
            before = set(imported_routes)
            imported_routes.update(previous)
            if imported not in queue and imported_routes != before:
                queue.append(imported)
        lower_parts = {part.lower() for part in Path(relative).parts}
        source_kind = "production"
        if lower_parts.intersection({"fixture", "fixtures", "mock", "mocks", "demo", "research", "storybook", "stories"}):
            source_kind = "non-production-data"
            blockers.append({
                "code": "PRODUCTION-FIXTURE-REACHABLE", "object": relative,
                "message": "fixture/synthetic/demo/research source is reachable from a production route",
            })
        source_sets.append({"path": relative, "kind": source_kind, "route_ids": sorted(previous)})
    render_sources = {
        "react": sorted(path.relative_to(root).as_posix() for path in visited if path.suffix.lower() in {".tsx", ".jsx"}),
        "vue": sorted(path.relative_to(root).as_posix() for path in visited if path.suffix.lower() == ".vue"),
    }
    if render_sources["react"] and render_sources["vue"]:
        raise DeliveryTruthError(
            "CONTENT-EXTRACTOR-MIXED-STACK: one truth map cannot represent both render adapters; "
            f"react={render_sources['react']}; vue={render_sources['vue']}"
        )
    framework = "vue" if render_sources["vue"] else "react"
    items: list[dict[str, Any]] = []
    content_sources: set[str] = set()
    for path, route_ids in sorted(visited.items(), key=lambda pair: pair[0].as_posix()):
        suffix = path.suffix.lower()
        if suffix not in RENDER_MARKUP_EXTENSIONS and suffix not in PURE_SCRIPT_EXTENSIONS:
            continue
        relative = path.relative_to(root).as_posix()
        source = path.read_bytes()
        file_sha = hashlib.sha256(source).hexdigest()
        if suffix == ".vue":
            file_items, file_blockers = extract_vue(
                relative, source, file_sha, sorted(route_ids), path.suffix,
                closed_vue_components.get(path, set()),
            )
        elif suffix in PURE_SCRIPT_EXTENSIONS and framework == "vue":
            file_items, file_blockers = extract_vue_script_file(
                relative, source, file_sha, sorted(route_ids), path.suffix,
            )
        else:
            file_items, file_blockers = extract_react(relative, source, file_sha, sorted(route_ids), path.suffix)
        items.extend(file_items)
        blockers.extend(file_blockers)
        if file_items:
            content_sources.add(relative)
    for item in items:
        # Published so a reviewer can copy the exact value into the evidence
        # overlay. The gate never trusts this copy: `apply_evidence` recomputes
        # the digest from the item it just extracted.
        item["wording_digest"] = wording_digest(item)
    item_ids = [item["id"] for item in items]
    if len(item_ids) != len(set(item_ids)):
        raise DeliveryTruthError("content adapter produced duplicate stable IDs")
    scanned = sorted(path.relative_to(root).as_posix() for path in visited)
    coverage = {
        "production_route_ids": sorted(entry_routes.values()),
        "production_route_entries": sorted(route_entries),
        "scanned_file_count": len(visited),
        "content_count": len(items),
        # R8: this defect reached a consumer because the blindspot was
        # unobservable while `scanned_file_count` looked complete. A large gap
        # between files scanned and files that actually produced items is itself
        # the blindspot signal, so it is exposed rather than left derivable.
        "content_source_file_count": len(content_sources),
        "content_extraction_ratio": round(len(content_sources) / len(visited), 4) if visited else 0.0,
        # Plain file paths, so NOT named `*_source_sets`: every other
        # `*_source_sets` key in this coverage block holds source-set objects
        # keyed by `path`, and a consumer reading this one as the same shape
        # would break.
        "content_silent_files": [item for item in scanned if item not in content_sources],
        "source_sets": sorted(source_sets, key=lambda item: item["path"]),
        "unresolved_render_boundaries": sorted({item["object"] for item in blockers if item["code"] == "UNRESOLVED-RENDER-BOUNDARY"}),
        "excluded_source_sets": [],
    }
    if not items:
        blockers.append({
            "code": "CONTENT-DENOMINATOR-EMPTY", "object": ",".join(route_entries),
            "message": "production route closure contains no supported user-visible content sinks",
        })
    return sorted(items, key=lambda item: item["id"]), coverage, blockers, framework


def _extractor_profile(framework: str) -> dict[str, str]:
    if framework == "vue":
        return {
            "id": VUE_ADAPTER_ID,
            "version": VUE_ADAPTER_VERSION,
            "adapter_sha256": vue_adapter_sha256(),
            "framework": "vue3-sfc",
            "parser": "tree-sitter-html+tree-sitter-typescript",
            "parser_version": (
                f"tree-sitter-html=={TREE_SITTER_HTML_VERSION};"
                f"tree-sitter-typescript=={TREE_SITTER_TYPESCRIPT_VERSION}"
            ),
            "runtime_version": f"tree-sitter=={TREE_SITTER_VERSION}",
            "coverage_policy": "ast-production-import-closure-fail-closed",
        }
    return {
        "id": REACT_ADAPTER_ID,
        "version": REACT_ADAPTER_VERSION,
        "adapter_sha256": react_adapter_sha256(),
        "framework": "react-jsx-tsx",
        "parser": "tree-sitter-typescript",
        "parser_version": "0.23.2",
        "runtime_version": "tree-sitter==0.25.2",
        "coverage_policy": "ast-production-import-closure-fail-closed",
    }


def _normalize_completion(value: Any, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DeliveryTruthError(f"{location} must be an object")
    result = deepcopy(value)
    for key in ("action_id", "effect_owner", "basis", "success_predicate"):
        require_text(result, key, location)
    if result["effect_owner"] not in {"frontend-local", "backend-api", "external-system"}:
        raise DeliveryTruthError(f"{location}.effect_owner is invalid")
    if result["basis"] not in {
        "local-state-transition", "authoritative-response", "authoritative-job-terminal", "approved-local-computation",
    }:
        raise DeliveryTruthError(f"{location}.basis is invalid")
    for key in ("contract_refs", "test_ids", "runtime_refs"):
        result[key] = require_id_list(result.get(key, []), f"{location}.{key}", allow_empty=True)
    if result["effect_owner"] != "frontend-local" and not result["contract_refs"]:
        raise DeliveryTruthError(f"{location} requires authoritative contract_refs")
    if not result["test_ids"]:
        raise DeliveryTruthError(f"{location} requires test_ids")
    return result


CANDIDATE_REASON_MESSAGES = {
    SURFACE_NOT_INFERABLE: (
        "surface is not inferable from script; a human must classify this "
        "script-config content item"
    ),
}


def _unreviewed_blockers(item: dict[str, Any], code: str, message: str) -> list[dict[str, str]]:
    """One blocker for the item plus one per open candidate reason.

    Shared by every "this item is not adjudicated" state so they stay a single
    definition instead of two shapes that merely look alike.
    """
    blockers = [{"code": code, "object": item["id"], "message": message}]
    for reason in item.get("candidate_reasons", []):
        blockers.append({
            "code": reason, "object": item["id"],
            "message": CANDIDATE_REASON_MESSAGES.get(reason, "candidate requires explicit evidence review"),
        })
    return blockers


def _missing_evidence_blockers(item: dict[str, Any]) -> list[dict[str, str]]:
    """Blockers for a content item nobody has adjudicated yet.

    Un-reviewed debt is enumerable and actionable, so it never aborts the scan;
    it only fails the document (`evidence_state=failed`, `coverage_state=blocked`).
    """
    return _unreviewed_blockers(
        item,
        "CONTENT-EVIDENCE-MISSING",
        "production content item has no semantic/source evidence",
    )


def _stale_wording_blockers(item: dict[str, Any], recorded: Any) -> list[dict[str, str]]:
    """Blockers for an item whose *wording* nobody has adjudicated.

    Same shape and the same fail-closed consequence as
    `_missing_evidence_blockers()`: the overlay is not applied, the item stays
    `discovered`, and the debt is enumerable per item rather than a hard abort.

    Two codes, because the two causes need different actions: `UNRECORDED` means
    the overlay never recorded a readable digest of the wording it reviewed (an
    evidence file written against `schema_version: 3`, or a v4 entry that omitted
    or mistyped the field), while `STALE` means a digest was recorded and the copy
    was rewritten after it.
    """
    if not (isinstance(recorded, str) and re.fullmatch(r"[0-9a-f]{64}", recorded)):
        return _unreviewed_blockers(
            item,
            "CONTENT-EVIDENCE-WORDING-UNRECORDED",
            "content evidence records no adjudicated wording; copy this item's "
            f"`wording_digest` into the evidence entry at schema_version "
            f"{EVIDENCE_SCHEMA_VERSION}",
        )
    return _unreviewed_blockers(
        item,
        "CONTENT-EVIDENCE-WORDING-STALE",
        "content evidence was adjudicated against different wording at this "
        "stable slot; re-review the current copy and record its `wording_digest`",
    )


def apply_evidence(
    document: dict[str, Any], evidence: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    result = deepcopy(document)
    blockers = list(result.get("blockers", []))
    items = {item["id"]: item for item in result["items"]}
    if evidence is None:
        for item in items.values():
            blockers.extend(_missing_evidence_blockers(item))
        return result, blockers
    if (
        evidence.get("schema_version") not in {EVIDENCE_SCHEMA_VERSION, *LEGACY_EVIDENCE_SCHEMA_VERSIONS}
        or evidence.get("document_type") != "frontend-content-truth-evidence"
    ):
        raise DeliveryTruthError("content evidence has the wrong schema/document_type")
    for key in ("task_id", "review_range", "repository_revision"):
        if evidence.get(key) != result.get(key):
            raise DeliveryTruthError(f"content evidence {key} differs from the scan scope")
    # An evidence file whose `items` list is empty is the same state as no
    # evidence file at all: nothing has been adjudicated. `items` missing
    # entirely is still a malformed document and still aborts, because
    # `require_records` rejects a non-list.
    evidence_items = require_records(evidence.get("items"), "content_evidence.items", allow_empty=True)
    evidence_by_id = {item["id"]: item for item in evidence_items}
    orphan = sorted(set(evidence_by_id) - set(items))
    if orphan:
        # Evidence for an item the scan cannot see is an integrity error, not debt.
        raise DeliveryTruthError(f"content evidence set mismatch: orphan={orphan}")
    for item_id, item in items.items():
        overlay = evidence_by_id.get(item_id)
        if overlay is None:
            blockers.extend(_missing_evidence_blockers(item))
            continue
        semantic = overlay.get("semantic_class")
        claim = overlay.get("claim_kind")
        authority = overlay.get("authority_class")
        origin = overlay.get("data_origin")
        if semantic not in SEMANTIC_CLASSES or claim not in CLAIM_KINDS:
            raise DeliveryTruthError(f"{item_id} has invalid semantic_class/claim_kind")
        if authority not in AUTHORITY_CLASSES or origin not in DATA_ORIGINS:
            raise DeliveryTruthError(f"{item_id} has invalid authority_class/data_origin")
        # Checked after the enum validation so a malformed overlay still aborts
        # exactly where it did before, and before anything is applied so
        # re-worded copy re-enters `discovered` instead of inheriting a class.
        recorded_wording = overlay.get("wording_digest")
        if recorded_wording != wording_digest(item):
            blockers.extend(_stale_wording_blockers(item, recorded_wording))
            continue
        item.update({
            "page_ids": require_id_list(overlay.get("page_ids", []), f"{item_id}.page_ids", allow_empty=True),
            "action_ids": require_id_list(overlay.get("action_ids", []), f"{item_id}.action_ids", allow_empty=True),
            "acceptance_ids": require_id_list(overlay.get("acceptance_ids", []), f"{item_id}.acceptance_ids", allow_empty=True),
            "semantic_class": semantic,
            "claim_kind": claim,
            "authority_class": authority,
            "data_origin": origin,
            "origin_refs": require_id_list(overlay.get("origin_refs", []), f"{item_id}.origin_refs"),
            "evidence_refs": require_id_list(overlay.get("evidence_refs", []), f"{item_id}.evidence_refs"),
            "isolation_evidence": require_id_list(overlay.get("isolation_evidence", []), f"{item_id}.isolation_evidence", allow_empty=True),
            "completion_evidence": None,
            "evidence_state": "verified",
        })
        reasons = set(item.get("candidate_reasons", []))
        if semantic == "unknown" or authority == "unknown" or origin == "unknown":
            blockers.append({"code": "CONTENT-TRUTH-UNKNOWN", "object": item_id, "message": "semantic/source classification remains unknown"})
        if semantic == "technical-governance":
            blockers.append({"code": "TECHNICAL-GOVERNANCE-IN-PRODUCTION", "object": item_id, "message": "technical governance content cannot enter a production business route"})
        if origin in NON_WAIVABLE_ORIGINS:
            blockers.append({"code": "NON-PRODUCTION-DATA-IN-BUSINESS-CONTENT", "object": item_id, "message": f"data_origin={origin} is forbidden in production business content"})
        if "DYNAMIC-BUSINESS-FACT-CANDIDATE" in reasons and origin == "static-copy" and authority not in {"bp-baseline", "bp-accepted-delta", "business-content-owner"}:
            blockers.append({"code": "DYNAMIC-BUSINESS-FACT-WITHOUT-AUTHORITY", "object": item_id, "message": "dynamic-looking business fact is an unapproved literal"})
        completion = overlay.get("completion_evidence")
        if "COMPLETION-EVIDENCE-REQUIRED" in reasons and claim == "none":
            blockers.append({"code": "COMPLETION-EVIDENCE-REQUIRED", "object": item_id, "message": "completion wording is not classified as a verifiable claim"})
        if claim != "none":
            item["completion_evidence"] = _normalize_completion(completion, f"{item_id}.completion_evidence")
            if claim in {"business-completed", "aggregate-completed", "ready"} and item["completion_evidence"]["basis"] == "local-state-transition":
                blockers.append({"code": "LOCAL-STATE-CANNOT-PROVE-BUSINESS-COMPLETION", "object": item_id, "message": "local component state cannot prove an authoritative business outcome"})
    return result, blockers


def build_document(
    args: argparse.Namespace,
    *,
    evidence_document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root = args.project_root.resolve()
    items, coverage, blockers, framework = discover(root, args.route_entry)
    blueprint_sha256 = None
    baseline_path = root / "outputs/frontend/00_input/blueprint-baseline.yaml"
    if baseline_path.is_file():
        baseline = load_object(baseline_path)
        blueprint = baseline.get("blueprint") if isinstance(baseline.get("blueprint"), dict) else {}
        candidate = baseline.get("blueprint_sha256") or blueprint.get("sha256")
        if isinstance(candidate, str) and re.fullmatch(r"[0-9a-f]{64}", candidate):
            blueprint_sha256 = candidate
    document = {
        "schema_version": 3,
        "document_type": "ui-content-truth-map",
        "blueprint_sha256": blueprint_sha256,
        "task_id": args.task_id,
        "review_range": args.review_range,
        "repository_revision": args.repository_revision,
        "extractor_profile": _extractor_profile(framework),
        "coverage": coverage,
        "items": items,
        "blockers": blockers,
        "evidence_state": "discovered",
    }
    evidence = evidence_document if evidence_document is not None else (load_object(args.evidence) if args.evidence else None)
    document, blockers = apply_evidence(document, evidence)
    unique_blockers = {
        (item.get("code", ""), item.get("object", ""), item.get("message", "")): item
        for item in blockers
    }
    document["blockers"] = [unique_blockers[key] for key in sorted(unique_blockers)]
    document["coverage"]["coverage_state"] = "blocked" if document["blockers"] else "complete"
    document["evidence_state"] = "failed" if document["blockers"] else "verified"
    document["source_digest"] = digest_value({key: value for key, value in document.items() if key != "source_digest"})
    return document


def _evidence_projection(value: dict[str, Any]) -> dict[str, Any]:
    """The adjudication already recorded in a persisted truth map, as an overlay.

    Both callers (`validate_persisted` here, and the `--frontend-content-evidence`
    fallback in root maintenance) reuse a previous adjudication for items the
    current scan still finds. The reuse is keyed on the stable ID, which is
    copy-insensitive by design, so the projection must also carry the wording
    that adjudication was made against or a rewrite at a stable slot would be
    carried forward silently.

    `wording_digest` is recomputed from the persisted item rather than copied out
    of it, so a map written before that field existed still projects the wording
    it was adjudicated against instead of degrading to "unrecorded".
    """
    keys = (
        "id", "page_ids", "action_ids", "acceptance_ids", "semantic_class", "claim_kind",
        "authority_class", "data_origin", "origin_refs", "evidence_refs", "isolation_evidence",
        "completion_evidence",
    )
    return {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "document_type": "frontend-content-truth-evidence",
        "task_id": value["task_id"],
        "review_range": value["review_range"],
        "repository_revision": value["repository_revision"],
        "items": [
            {
                **{key: deepcopy(item.get(key)) for key in keys if key in item},
                "wording_digest": wording_digest(item),
            }
            for item in value.get("items", [])
        ],
    }


def validate_persisted(root: Path, path: Path) -> dict[str, Any]:
    value = load_object(path)
    if value.get("document_type") != "ui-content-truth-map" or value.get("schema_version") != 3:
        raise DeliveryTruthError("persisted UI content truth map has the wrong contract")
    if value.get("source_digest") != digest_value({key: item for key, item in value.items() if key != "source_digest"}):
        raise DeliveryTruthError("persisted UI content truth map source_digest is stale")
    if value.get("coverage", {}).get("coverage_state") != "complete" or value.get("blockers"):
        raise DeliveryTruthError("persisted UI content truth map is not complete")
    if path.read_bytes() != pretty_bytes(value):
        raise DeliveryTruthError("persisted UI content truth map bytes are not canonical")
    coverage = value.get("coverage") if isinstance(value.get("coverage"), dict) else {}
    route_entries = coverage.get("production_route_entries")
    if not isinstance(route_entries, list) or not route_entries:
        raise DeliveryTruthError("persisted UI content truth map has no production route entries")
    args = argparse.Namespace(
        project_root=root,
        task_id=value.get("task_id"),
        review_range=value.get("review_range"),
        repository_revision=value.get("repository_revision"),
        route_entry=route_entries,
        evidence=None,
    )
    try:
        rebuilt = build_document(args, evidence_document=_evidence_projection(value))
    except DeliveryTruthError as exc:
        message = str(exc)
        if "content evidence set mismatch" in message:
            raise DeliveryTruthError("persisted UI content truth map is stale against current production sources") from exc
        raise
    if rebuilt != value or pretty_bytes(rebuilt) != path.read_bytes():
        raise DeliveryTruthError("persisted UI content truth map is stale against current production sources")
    return value


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--confirm", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan")
    scan.add_argument("--task-id", required=True)
    scan.add_argument("--review-range", required=True)
    scan.add_argument("--repository-revision", required=True)
    scan.add_argument("--route-entry", action="append", required=True)
    scan.add_argument("--evidence", type=Path)
    sub.add_parser("audit")
    args = parser.parse_args(argv)
    target = args.project_root.resolve() / OUTPUT_PATH
    try:
        if args.command == "audit":
            document = validate_persisted(args.project_root.resolve(), target)
        else:
            document = build_document(args)
        payload = pretty_bytes(document)
        changed = not target.is_file() or target.read_bytes() != payload
        complete = document.get("coverage", {}).get("coverage_state") == "complete" and not document.get("blockers")
        if args.command == "scan" and args.confirm and complete and changed:
            atomic_write(target, payload)
        report = {
            "ok": complete,
            "dry_run": args.command == "audit" or not args.confirm,
            "decision": "blocked" if not complete else ("changed" if changed else "already_current"),
            "coverage_state": document.get("coverage", {}).get("coverage_state"),
            "output": OUTPUT_PATH,
            "changed_outputs": [OUTPUT_PATH] if changed and complete else [],
            "blockers": document.get("blockers", []),
            "document": document,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if complete else 1
    except (
        DeliveryTruthError, ReactContentAdapterError, VueContentAdapterError,
        OSError, UnicodeError, ValueError,
    ) as exc:
        errors = exc.args[0] if exc.args and isinstance(exc.args[0], list) else [str(exc)]
        print(json.dumps({
            "ok": False, "dry_run": not args.confirm, "decision": "blocked", "changed_outputs": [],
            "blockers": [{"code": "UI-CONTENT-TRUTH-FAILED", "message": item} for item in errors],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
