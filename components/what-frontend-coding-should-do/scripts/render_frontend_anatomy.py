#!/usr/bin/env python3
"""Deterministically render sidecars into outputs/FRONTEND-ANATOMY.md."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

from validate_frontend_anatomy import (
    BODY_MARKER,
    compute_source_digest,
    load_anatomy,
    validate_generated_bytes,
    validate_source_tree,
)


STATUS_LABELS = {
    "current": "Current",
    "intended": "Intended",
    "gap": "Gap",
    "conflict": "Conflict",
    "deprecated": "Deprecated",
}


def _text(value: Any, default: str = "Not recorded") -> str:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _cell(value: Any) -> str:
    return _text(value).replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")


def _sorted(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((item for item in items if isinstance(item, dict)), key=lambda x: str(x.get("id", "")))


def _list(items: Any, empty: str = "No confirmed entries.") -> list[str]:
    if not isinstance(items, list) or not items:
        return [f"- {empty}"]
    result = []
    for item in items:
        if isinstance(item, dict):
            label = item.get("title") or item.get("name") or item.get("id") or _text(item)
            detail = item.get("description") or item.get("purpose") or item.get("value")
            suffix = f" — {_text(detail)}" if detail else ""
            result.append(f"- {_text(label)}{suffix}")
        else:
            result.append(f"- {_text(item)}")
    return result


def _table(headers: list[str], rows: list[list[Any]], empty: str = "No confirmed entries.") -> list[str]:
    if not rows:
        return [empty]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows)
    return lines


def _badge(entity: dict[str, Any]) -> str:
    status = STATUS_LABELS.get(str(entity.get("status")), _text(entity.get("status"), "Unknown"))
    confidence = _text(entity.get("confidence"), "unverified")
    verified = _text(entity.get("last_verified_at"), "not verified")
    sources = ", ".join(str(value) for value in entity.get("sources", [])) or "none"
    owner = f"; owner: {_text(entity.get('owner'))}" if entity.get("owner") else ""
    return f"**{status}** · {confidence} · sources: {sources} · verified: {verified}{owner}"


def _document(data: dict[str, Any], source_digest: str) -> bytes:
    index = data.get("index.yaml", {})
    product_doc = data.get("product.yaml", {})
    product_meta = product_doc.get("meta", {})
    product = product_doc.get("product", {})
    snapshot = product_doc.get("snapshot", {})
    roles_doc = data.get("roles.yaml", {})
    journeys_doc = data.get("journeys.yaml", {})
    runtime = data.get("runtime.yaml", {})
    route_doc = data.get("route-map.yaml", {})
    code_doc = data.get("code-map.yaml", {})
    api_doc = data.get("api-map.yaml", {})
    test_doc = data.get("test-map.yaml", {})
    verification = data.get("latest-verification.yaml", {})
    source_doc = data.get("sources.yaml", {})
    document = index.get("document", {})

    features: list[dict[str, Any]] = []
    for rel, value in data.items():
        if not rel.startswith("features/") or rel == "features/index.yaml" or not rel.endswith(".yaml"):
            continue
        if isinstance(value, dict) and isinstance(value.get("features"), list):
            features.extend(item for item in value["features"] if isinstance(item, dict))
        elif isinstance(value, dict):
            features.append(value)
    features = _sorted(features)
    roles = _sorted(roles_doc.get("roles", []))
    journeys = _sorted(journeys_doc.get("journeys", []))
    routes = _sorted(route_doc.get("routes", []))
    codes = _sorted(code_doc.get("entries", []))
    apis = _sorted(api_doc.get("operations", []))
    tests = _sorted(test_doc.get("tests", []))
    sources = _sorted(source_doc.get("sources", []))

    lines: list[str] = []
    title = _text(document.get("title"), "Frontend Anatomy")
    product_name = _text(document.get("product_name") or product.get("name"), "Unconfirmed product")
    lines.extend([f"# {product_name}: {title}", ""])

    lines.extend(["## 0. Document snapshot and trust boundary", "", _badge(product_meta), ""])
    lines.extend(
        _table(
            ["Item", "Value"],
            [
                ["Applies to", document.get("applies_to") or snapshot.get("applies_to")],
                ["Last fact verification", verification.get("last_verified_at")],
                ["Verification status", verification.get("status")],
                ["Coverage", snapshot.get("coverage")],
                ["Not covered", snapshot.get("not_covered")],
            ],
        )
    )
    lines.extend(["", "State legend: Current implementation · Intended behavior · Gap · Conflict · Deprecated.", ""])
    lines.extend(["### Highest current risks", "", *_list(snapshot.get("highest_risks"), "No risks have been recorded."), ""])

    lines.extend(["## 1. Product overview", ""])
    narrative_ref = index.get("narratives", {}).get("product_overview", "narratives/product-overview.md")
    narrative = data.get(narrative_ref, "Product narrative is not recorded.").strip()
    lines.extend([narrative, "", f"**Goal:** {_text(product.get('goal'))}", ""])
    lines.extend(["### Scope", "", *_list(product.get("scope")), "", "### Out of scope", "", *_list(product.get("out_of_scope")), ""])
    lines.extend(
        [
            "### Roles",
            "",
            *_table(
                ["ID", "Role", "Purpose", "State and evidence"],
                [[r.get("id"), r.get("name"), r.get("purpose"), _badge(r)] for r in roles],
            ),
            "",
            "### Key journeys",
            "",
            *_table(
                ["ID", "Journey", "Trigger", "Observable outcome", "State and evidence"],
                [[j.get("id"), j.get("title"), j.get("trigger"), j.get("outcome"), _badge(j)] for j in journeys],
            ),
            "",
        ]
    )

    lines.extend(["## 2. Five-minute navigation and local startup", "", _badge(runtime.get("meta", {})), ""])
    lines.extend(["### Current technology", "", *_list(runtime.get("technology")), ""])
    lines.extend(
        _table(
            ["Purpose", "Command", "Working directory", "Evidence"],
            [[c.get("purpose"), c.get("command"), c.get("cwd", "."), c.get("source")] for c in runtime.get("commands", []) if isinstance(c, dict)],
        )
    )
    lines.extend(["", "### Environment variables (names only)", ""])
    lines.extend(
        _table(
            ["Name", "Purpose", "Required", "Safe acquisition channel"],
            [[e.get("name"), e.get("purpose"), e.get("required"), e.get("acquisition")] for e in runtime.get("environment_variables", []) if isinstance(e, dict)],
        )
    )
    lines.extend(["", "### Local URLs and authentication", "", *_list(runtime.get("local_urls")), "", *_list(runtime.get("authentication")), ""])
    lines.extend(["### Startup diagnostics", "", *_list(runtime.get("startup_diagnostics")), ""])

    lines.extend(["## 3. Application shell, navigation, and routes", ""])
    lines.extend(
        _table(
            ["ID", "Route", "Page", "Entry", "Roles", "Feature", "State and evidence"],
            [
                [r.get("id"), r.get("route"), r.get("page"), r.get("entry"), r.get("role_ids"), r.get("feature_ids"), _badge(r)]
                for r in routes
            ],
        )
    )
    lines.append("")

    lines.extend(["## 4. Roles, permissions, and visibility", ""])
    lines.extend(
        _table(
            ["Role", "Visible features/routes", "Operations", "No-access behavior", "Boundary"],
            [
                [r.get("name"), r.get("feature_ids") or r.get("route_ids"), r.get("operations"), r.get("no_access_behavior"), r.get("authorization_boundary")]
                for r in roles
            ],
        )
    )
    lines.append("")

    lines.extend(["## 5. Feature catalog and anatomy", ""])
    if not features:
        lines.extend(["No feature anatomy has been confirmed. This is an explicit handoff gap.", ""])
    for feature in features:
        feature_id = _text(feature.get("id"))
        title_value = _text(feature.get("title"), feature_id)
        lines.extend([f"### {feature_id}: {title_value}", "", _badge(feature), ""])
        narrative_text = data.get(f"narratives/features/{feature_id}.md")
        if isinstance(narrative_text, str) and narrative_text.strip():
            lines.extend([narrative_text.strip(), ""])
        lines.extend(
            _table(
                ["Facet", "Current record"],
                [
                    ["Purpose", feature.get("purpose")],
                    ["Success result", feature.get("success_result")],
                    ["Entry and roles", {"route_ids": feature.get("route_ids", []), "role_ids": feature.get("role_ids", [])}],
                    ["User steps", feature.get("steps")],
                    ["Page regions", feature.get("regions")],
                    ["Fields and semantics", feature.get("fields")],
                    ["States", feature.get("states")],
                    ["URL behavior", feature.get("url_state")],
                    ["Permissions", feature.get("permissions")],
                    ["Data flow", feature.get("data_flow")],
                    ["Code/API/tests", {"code": feature.get("code_ids", []), "api": feature.get("api_ids", []), "tests": feature.get("test_ids", [])}],
                    ["Current implementation", feature.get("current_implementation")],
                    ["Intended behavior", feature.get("intended_behavior")],
                    ["Gaps/conflicts", feature.get("gaps")],
                    ["Known issues", feature.get("known_issues")],
                    ["Change impact", feature.get("impact")],
                ],
            )
        )
        lines.append("")

    lines.extend(["## 6. Shared frontend capabilities", ""])
    lines.extend(
        _table(
            ["ID/name", "Current behavior", "Used by", "State/evidence"],
            [
                [c.get("id") or c.get("name"), c.get("description") or c.get("current_behavior"), c.get("feature_ids"), _badge(c) if c.get("id") else "Recorded product fact"]
                for c in product_doc.get("shared_capabilities", [])
                if isinstance(c, dict)
            ],
        )
    )
    lines.append("")

    lines.extend(["## 7. Data, state, and event flows", ""])
    lines.extend(
        _table(
            ["ID/name", "Trigger", "Flow", "Affected features"],
            [
                [f.get("id") or f.get("name"), f.get("trigger"), f.get("flow") or f.get("description"), f.get("feature_ids")]
                for f in product_doc.get("data_flows", [])
                if isinstance(f, dict)
            ],
        )
    )
    lines.append("")

    lines.extend(["## 8. APIs and external dependencies", ""])
    lines.extend(
        _table(
            ["ID", "Operation/contract", "Transport", "Features", "Authority/version", "State/evidence"],
            [
                [a.get("id"), a.get("operation_id") or a.get("contract_id"), a.get("method") or a.get("transport"), a.get("feature_ids"), {"owner": a.get("owner"), "version": a.get("version"), "authority": a.get("authority")}, _badge(a)]
                for a in apis
            ],
        )
    )
    lines.extend(["", "### External dependencies", "", *_list(api_doc.get("external_dependencies")), ""])

    lines.extend(["## 9. Codebase map", ""])
    lines.extend(
        _table(
            ["ID", "Product concept", "Path", "Export/symbol", "Features", "State/evidence"],
            [[c.get("id"), c.get("concept") or c.get("kind"), c.get("path"), c.get("export") or c.get("symbol"), c.get("feature_ids"), _badge(c)] for c in codes],
        )
    )
    lines.append("")

    lines.extend(["## 10. Tests, quality, and observability entry points", ""])
    lines.extend(
        _table(
            ["ID", "Kind", "Path/case", "Features", "State/evidence"],
            [[t.get("id"), t.get("kind"), t.get("path") or t.get("case"), t.get("feature_ids"), _badge(t)] for t in tests],
        )
    )
    lines.extend(["", "### Test commands", "", *_list(test_doc.get("commands")), "", "### CI and observability", "", *_list(test_doc.get("ci")), "", *_list(test_doc.get("observability")), ""])

    lines.extend(["## 11. Build, release, and runtime diagnostics", ""])
    lines.extend(["### Build and release facts", "", *_list(runtime.get("build_release")), "", "### Runtime diagnostics", "", *_list(runtime.get("runtime_diagnostics")), ""])

    lines.extend(["## 12. Change impact and maintenance state", "", "### Current changes", ""])
    lines.extend([*_list(product_doc.get("changes")), "", "### Known issues", "", *_list(product_doc.get("known_issues")), ""])
    flagged = [f for f in features if f.get("status") in {"gap", "conflict", "deprecated"}]
    lines.extend(
        _table(
            ["Feature", "State", "Owner", "Impact/next step"],
            [[f.get("id"), f.get("status"), f.get("owner"), f.get("impact") or f.get("gaps")] for f in flagged],
        )
    )
    lines.append("")

    lines.extend(["## 13. Appendix and traceability", "", "### Feature-coordinate index", ""])
    lines.extend(
        _table(
            ["Feature", "Routes", "Code", "APIs", "Tests", "Sources"],
            [[f.get("id"), f.get("route_ids"), f.get("code_ids"), f.get("api_ids"), f.get("test_ids"), f.get("sources")] for f in features],
        )
    )
    lines.extend(["", "### Sources", ""])
    lines.extend(
        _table(
            ["ID", "Type", "Reference", "Authority", "Version/hash", "Last verified"],
            [[s.get("id"), s.get("type"), s.get("ref"), s.get("authority"), s.get("version") or s.get("sha256"), s.get("last_verified_at")] for s in sources],
        )
    )
    lines.extend(["", f"Sidecar source digest: `{source_digest}`", ""])

    body = "\n".join(lines).rstrip() + "\n"
    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    header = (
        "<!-- GENERATED BY PoMaster what-frontend-coding-should-do; DO NOT EDIT -->\n"
        "<!-- Editable source: outputs/frontend-anatomy/** -->\n"
        f"<!-- Source-Digest: {source_digest} -->\n"
        f"<!-- Body-SHA256: {body_hash} -->\n"
        f"{BODY_MARKER}"
    )
    return (header + body).encode("utf-8")


def render(project_root: Path, source_root: Path, output_path: Path) -> dict[str, Any]:
    issues = validate_source_tree(source_root, project_root)
    if issues:
        raise ValueError("source validation failed:\n- " + "\n- ".join(issues))
    source_digest = compute_source_digest(source_root)
    data = load_anatomy(source_root)
    candidate = _document(data, source_digest)
    candidate_issues = validate_generated_bytes(candidate, source_digest)
    if candidate_issues:
        raise ValueError("candidate validation failed:\n- " + "\n- ".join(candidate_issues))

    if output_path.exists():
        current = output_path.read_bytes()
        current_integrity = validate_generated_bytes(current)
        if current_integrity:
            raise ValueError("existing generated manual failed integrity protection:\n- " + "\n- ".join(current_integrity))
        if current == candidate:
            return {"changed": False, "output": str(output_path), "source_digest": source_digest}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".FRONTEND-ANATOMY.", suffix=".tmp", dir=output_path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(candidate)
            handle.flush()
            os.fsync(handle.fileno())
        staged_issues = validate_generated_bytes(temporary.read_bytes(), source_digest)
        if staged_issues:
            raise ValueError("staged manual validation failed:\n- " + "\n- ".join(staged_issues))
        os.replace(temporary, output_path)
        temporary = None
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return {"changed": True, "output": str(output_path), "source_digest": source_digest}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    project_root = args.project_root.resolve()
    source_root = (args.source_root or project_root / "outputs" / "frontend-anatomy").resolve()
    output_path = (args.output or project_root / "outputs" / "FRONTEND-ANATOMY.md").resolve()
    try:
        result = render(project_root, source_root, output_path)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
