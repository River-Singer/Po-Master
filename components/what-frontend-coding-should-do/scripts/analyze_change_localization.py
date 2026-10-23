#!/usr/bin/env python3
"""Change Localization Chain - locate one change intent along the granularity tower (PR-7b).

Requirement -> Domain -> Capability -> Layer/Module -> **Governed Code Unit** -> Files.
Every hop is a lookup in an ALREADY-REGISTERED registry (a DAG composition view -
PRD chapter 8 explicitly forbids a graph database); the only previously missing
link was Unit->file, which the L5 registry supplies. Unregistered dimensions are
reported as explicit ``n/a`` - never fabricated (anti-fabrication posture of the
existing-truth compiler).

Modes (read-only unless ``--bind``/``--scaffold``):

  (default)               run the chain over --requirement/--task/--pages and
                          print the JSON localization report:
                          ``{ok, requirement, chain[], proposed_units[],
                          files_hint[], dual_permits{governance, code},
                          unlocated[], notes[]}``.  Each chain hop carries
                          ``matched_ids[]`` plus per-hop ``evidence[]`` citing
                          the real registry field that produced the match.
                          Advisory by default: with no code-unit-registry the
                          chain stops at the file projection (component
                          canonical files) and says so instead of pretending
                          unit coverage.
  --check                 fail-closed validation of an existing
                          code-unit-registry.yaml (structure, D9 iron rule,
                          frozen-permit-reference rule, dependency closure).
                          Exit 1 on any error.
  --bind                  merge-preserving write of the derived
                          Code Mutation Permit into THIS task's F6 report
                          (single-key ownership: only the
                          ``code_mutation_permit`` key is touched; everything
                          else is preserved verbatim).  The F6 report stays the
                          only task-scoped artifact - the permit is NEVER an
                          independent file (PRD section 1.4, F7 philosophy).
                          Requires --task and an existing F6 report.
  --scaffold              create a starter outputs/frontend/10_planned/
                          code-unit-registry.yaml (refuses to overwrite).

Code Mutation Permit = third member of the Permit family (PRD section 1.4),
reusing the public field family verbatim: ``{id, type: code_mutation, holder,
reason, bound_to, scope{allowed_units[], denied_paths[]}, granted_by,
expires_when, status}``.  ``expires_when`` defaults to the task closeout: the
write-gate hook consumes the permit ONLY while its status is ACTIVE.

Outputs consulted (each opt-in by file presence, silently skipped):

  outputs/bp/30_publish/bp-blueprint.yaml                     L1 modules/objects
  outputs/frontend/10_planned/entity-registry/domains.yaml    L1 domains dimension
  outputs/frontend/10_planned/screen-blueprints/<page>.yaml   L2 pages denominator
  outputs/frontend/10_planned/component-registry.yaml         L2 capabilities
  outputs/frontend/10_planned/api-requirement-registry.yaml   L2 demand linkage
  outputs/frontend/10_planned/architecture-constraints.yaml   L3 layers (+PR-7a lifecycle)
  outputs/frontend/10_planned/code-unit-registry.yaml         L5 units (THE new link)

Exit codes: 0 = analysis/validation/scaffold/bind completed; 1 = fail-closed
failure (--check errors, unresolvable --bind target, refused scaffold).
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402

# Force UTF-8 stdout/stderr on Windows so Chinese guidance survives piped runs
# (same pattern as evaluate_existing_truth.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

PLANNED_ROOT = "outputs/frontend/10_planned"
CODE_UNIT_REGISTRY_PATH = f"{PLANNED_ROOT}/code-unit-registry.yaml"
COMPONENT_REGISTRY_PATH = f"{PLANNED_ROOT}/component-registry.yaml"
ARCHITECTURE_CONSTRAINTS_PATH = f"{PLANNED_ROOT}/architecture-constraints.yaml"
API_REQUIREMENT_REGISTRY_PATH = f"{PLANNED_ROOT}/api-requirement-registry.yaml"
SCREEN_BLUEPRINTS_DIR = f"{PLANNED_ROOT}/screen-blueprints"
ENTITY_DOMAINS_PATH = f"{PLANNED_ROOT}/entity-registry/domains.yaml"
BP_BLUEPRINT_PATH = "outputs/bp/30_publish/bp-blueprint.yaml"
EXISTING_TRUTH_DIR = f"{PLANNED_ROOT}/existing-truth"

LANES = ("frontend", "backend", "bp", "architect", "designer", "documenter")
CHANGE_POLICIES = ("standard", "controlled", "frozen")
UNIT_STATUSES = ("PROPOSED", "CURRENT", "CHALLENGED", "MIGRATING", "DEPRECATED", "RETIRED")
LAYER_STATUSES = ("NOT_REQUIRED", "PLANNED", "ACTIVE", "DEPRECATED", "RETIRED")

TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNIT_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
# Files hint expansion walks the project tree but never descends into these.
_HINT_IGNORED_PARTS = frozenset({
    ".git", ".agents", ".trellis", "node_modules", "dist", "build",
    "coverage", "__pycache__", ".claude", "outputs",
})
_FILES_HINT_CAP = 400


class LocalizationError(ValueError):
    """Raised when check/scaffold/bind cannot proceed (fail-closed)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _load_document(path: Path) -> Any:
    """Load a JSON/YAML document; JSON first (canonical wire format)."""
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return yaml.safe_load(text)


def load_optional(root: Path, relative: str) -> Any:
    """Load a project-relative factsource; None when absent/unparseable (opt-in)."""
    path = root.joinpath(*PurePosixPath(relative.replace("\\", "/")).parts)
    if not path.is_file():
        return None
    try:
        return _load_document(path)
    except (OSError, yaml.YAMLError, UnicodeError):
        return None


def normalize_text(value: str) -> tuple[str, frozenset[str]]:
    """Lowercase alphanumeric token stream + token set (mirrors S8 matcher)."""
    lowered = value.lower()
    tokens = [match.group(0) for match in _TOKEN_RE.finditer(lowered)]
    return (" ".join(tokens), frozenset(tokens))


def _iter_ids(value: Any) -> list[str]:
    """Token split of an identifier-ish string ('PAGE.ORDER_LIST' -> page order list)."""
    _, tokens = normalize_text(str(value))
    return [token for token in tokens if len(token) >= 4]


def _list_of_dicts(value: Any) -> list[dict[str, Any]]:
    return [row for row in (value or []) if isinstance(row, dict)]


def _evidence(file: str, field: str, value: Any) -> dict[str, Any]:
    return {"file": file, "field": field, "value": value}


def _hop(stage: str, status: str, matched: list[str], evidence: list[dict[str, Any]],
         note: str = "") -> dict[str, Any]:
    row: dict[str, Any] = {
        "stage": stage,
        "status": status,  # located | no_match | not_registered | skipped
        "matched_ids": matched,
        "evidence": evidence,
    }
    if note:
        row["note"] = note
    return row


# ---------------------------------------------------------------------------
# boundary <-> path containment (the ONE semantic the hook mirrors inline)
# ---------------------------------------------------------------------------

def boundary_base(boundary: str) -> str:
    """Normalize a source_paths boundary to its plain directory prefix."""
    base = boundary.strip().replace("\\", "/").rstrip("/")
    if base.endswith("/**"):
        base = base[:-3].rstrip("/")
    return base.lower()


def path_covered(rel_posix: str, boundaries: list[str]) -> bool:
    """True when the relative posix path sits inside ANY boundary declaration."""
    lowered = rel_posix.lower()
    for boundary in boundaries:
        base = boundary_base(boundary)
        if not base:
            continue
        if lowered == base or lowered.startswith(base + "/"):
            return True
    return False


# ---------------------------------------------------------------------------
# registry loading + fail-closed validation (--check)
# ---------------------------------------------------------------------------

D9_BOUNDARY_RE = re.compile(
    r"^[a-zA-Z0-9][a-zA-Z0-9_-]*(?:/[a-zA-Z0-9][a-zA-Z0-9_-]*)*(?:/\*\*)?$"
)


def validate_registry(document: Any) -> dict[str, Any]:
    """Fail-closed validation of the code-unit-registry document."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(document, dict):
        return {
            "ok": False, "errors": ["registry 根节点必须是对象"], "warnings": [],
            "unit_count": 0,
        }
    if document.get("document_type") != "code-unit-registry":
        errors.append("document_type 必须是 'code-unit-registry'")
    if document.get("schema_version") != 1:
        errors.append("schema_version 必须是 1")

    units = document.get("units")
    if not isinstance(units, list):
        errors.append("units 必须是列表")
        units = []

    known_ids: list[str] = []
    coverage_by_id: dict[str, list[str]] = {}
    for position, unit in enumerate(units):
        where = f"units[{position}]"
        if not isinstance(unit, dict):
            errors.append(f"{where} 必须是对象")
            continue
        unit_id = unit.get("unit_id")
        label = unit_id if isinstance(unit_id, str) and unit_id else where
        if not isinstance(unit_id, str) or not _UNIT_ID_RE.fullmatch(unit_id):
            errors.append(
                f"{label}.unit_id 非法（须匹配 {_UNIT_ID_RE.pattern}，kebab 大写，例 ORDER-FLOW）:"
                f" {unit_id!r}"
            )
        elif unit_id in known_ids:
            errors.append(f"{label}: unit_id 重复注册")
        else:
            known_ids.append(unit_id)
        for field in ("name", "responsibility"):
            if not isinstance(unit.get(field), str) or not unit[field].strip():
                errors.append(f"{label}.{field} 必填（Responsibility 是人类审查的最小说明）")
        if unit.get("owner") not in LANES:
            errors.append(f"{label}.owner 必须是 lane 之一 {list(LANES)}: {unit.get('owner')!r}")
        if unit.get("status") is not None and unit.get("status") not in UNIT_STATUSES:
            errors.append(f"{label}.status 必须是六态之一 {list(UNIT_STATUSES)}: {unit.get('status')!r}")
        policy = unit.get("change_policy")
        if policy is not None and policy not in CHANGE_POLICIES:
            errors.append(f"{label}.change_policy 必须是 {list(CHANGE_POLICIES)}: {policy!r}")
        policy_ref = unit.get("policy_ref")
        if policy == "frozen":
            if not isinstance(policy_ref, str) or not policy_ref.strip():
                errors.append(
                    f"{label}: change_policy=frozen 必须携带 policy_ref（冻结决策锚点，校验器层面查 permit 引用）"
                )
            elif "todo" in str(policy_ref).lower():
                warnings.append(f"{label}: policy_ref 疑似 TODO 占位: {policy_ref!r}")

        # ---- D9 iron rule: boundaries, never a file inventory -----------------
        for field in ("source_paths", "tests_paths"):
            boundaries = unit.get(field)
            if not isinstance(boundaries, list) or not boundaries:
                if field == "source_paths":
                    errors.append(f"{label}.{field} 至少声明一个 Unit 边界（目录或 /** 子树）")
                continue
            normalized: list[str] = []
            for index, boundary in enumerate(boundaries):
                item_where = f"{label}.{field}[{index}]"
                text = boundary if isinstance(boundary, str) else ""
                if not text or not D9_BOUNDARY_RE.fullmatch(text.strip()):
                    errors.append(
                        f"{item_where} 违反 D9 边界声明：必须是项目相对目录边界或终止 /** 的子树 glob，"
                        f"禁止逐文件登记/绝对路径/drive 符: {boundary!r}"
                    )
                    continue
                normalized.append(text.strip())
                if "*" in text.rstrip("*") :
                    errors.append(f"{item_where} 只支持终止 /** 子树 glob，不支持中间通配符: {text!r}")
            seen = {item.lower() for item in normalized}
            duplicates = len(normalized) - len(seen)
            if duplicates:
                errors.append(f"{label}.{field} 存在重复边界声明")
            if field == "source_paths" and normalized:
                coverage_by_id[label] = normalized

    # dependency graph closure + consumer consistency.
    for position, unit in enumerate(units):
        if not isinstance(unit, dict):
            continue
        unit_id = unit.get("unit_id")
        label = unit_id if isinstance(unit_id, str) else f"units[{position}]"
        dependencies = unit.get("dependencies")
        if dependencies is not None and not isinstance(dependencies, dict):
            errors.append(f"{label}.dependencies 必须是对象 {{units[], layers[]}}")
            dependencies = {}
        for dep in (dependencies or {}).get("units", []) or []:
            if not isinstance(dep, str) or not dep:
                errors.append(f"{label}.dependencies.units 含非字符串条目: {dep!r}")
            elif dep not in known_ids:
                errors.append(f"{label}.dependencies.units 引用未注册单元: {dep!r}（先登记或修正引用）")
        consumers = [
            row for row in unit.get("consumers", []) or [] if isinstance(row, str) and row
        ]
        for consumer in consumers:
            if consumer not in known_ids:
                warnings.append(
                    f"{label}.consumers 引用未注册单元 {consumer!r}（可为前向占位；登记后自动消警）"
                )
            else:
                index = known_ids.index(consumer)
                depended = (
                    (units[index].get("dependencies") or {}).get("units", [])
                    if isinstance(units[index], dict) else []
                )
                if unit_id not in depended:
                    warnings.append(
                        f"{label}.consumers 声明 {consumer!r} 消费本单元，但 {consumer}.dependencies.units 未回指（边不一致）"
                    )

    # boundary coverage overlap: two units claiming identical boundaries make
    # the write-gate verdict ambiguous (first-match ordering is never an excuse).
    claimed: dict[str, str] = {}
    for unit_id, boundaries in coverage_by_id.items():
        for boundary in boundaries:
            base = boundary_base(boundary)
            owner = claimed.setdefault(base, unit_id)
            if owner != unit_id:
                errors.append(
                    f"边界覆盖冲突：{unit_id} 与 {owner} 都声明了 {base} —— 写阻断判定将出现顺序歧义"
                )

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "unit_count": len([u for u in units if isinstance(u, dict)]),
    }


# ---------------------------------------------------------------------------
# chain hops
# ---------------------------------------------------------------------------

def _domain_hop(root: Path, req_text: str, req_tokens: frozenset[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    matched: list[str] = []
    evidence: list[dict[str, Any]] = []
    notes: list[str] = []
    registered = False
    lowered = req_text.lower()

    def _rows_hit(relative: str, rows_field: str, rows: list[dict[str, Any]]) -> None:
        nonlocal registered
        registered = True
        for row in rows:
            identifiers = [row.get("id"), row.get("module_id")]
            names = [row.get("name"), row.get("display_name")]
            hit = False
            hit_source: Any = None
            for identifier in identifiers:
                if isinstance(identifier, str) and identifier:
                    for token in _iter_ids(identifier):
                        if token in req_tokens:
                            hit, hit_source = True, identifier
                            break
                if hit:
                    break
            if not hit:
                for name in names:
                    if isinstance(name, str) and name and name.lower() in lowered:
                        hit, hit_source = True, name
                        break
            if hit:
                row_id = next((v for v in identifiers if isinstance(v, str)), "<unnamed>")
                if row_id not in matched:
                    matched.append(row_id)
                    evidence.append(_evidence(relative, f"{rows_field}[].id", row_id))
                    if isinstance(row.get("summary"), str) and row["summary"]:
                        evidence.append(_evidence(relative, f"{rows_field}[].summary", row["summary"]))

    bp = load_optional(root, BP_BLUEPRINT_PATH)
    if isinstance(bp, dict):
        _rows_hit(BP_BLUEPRINT_PATH, "modules", _list_of_dicts(bp.get("modules")))
        _rows_hit(BP_BLUEPRINT_PATH, "objects", _list_of_dicts(bp.get("objects")))
    else:
        notes.append(f"{BP_BLUEPRINT_PATH} 不存在——bp modules/objects 维度 n/a（未注册不编造）")

    domains = load_optional(root, ENTITY_DOMAINS_PATH)
    if isinstance(domains, dict):
        _rows_hit(ENTITY_DOMAINS_PATH, "entities", _list_of_dicts(domains.get("entities")))
    else:
        notes.append(f"{ENTITY_DOMAINS_PATH} 不存在——entity-registry domains 维度 n/a（未注册不编造）")

    status = "located" if matched else ("no_match" if registered else "not_registered")
    return _hop("domain", status, sorted(matched), evidence, "; ".join(notes)), notes


def _capability_hop(
    root: Path, req_text: str, req_tokens: frozenset[str], pages: list[str]
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Capability hop: pages (blueprint denominators) + component capabilities.

    Returns (hop_row, matched_page_ids, matched_capability_ids).
    """
    matched_pages: list[str] = list(pages)
    matched_caps: list[str] = []
    evidence: list[dict[str, Any]] = []
    notes: list[str] = []
    lowered = req_text.lower()

    blueprints_dir = root.joinpath(*PurePosixPath(SCREEN_BLUEPRINTS_DIR).parts)
    discovered_pages: list[str] = []
    if blueprints_dir.is_dir():
        for path in sorted(blueprints_dir.glob("*.yaml")):
            stem = path.stem
            if not pages or stem in pages:
                discovered_pages.append(stem)
    else:
        notes.append(f"{SCREEN_BLUEPRINTS_DIR}/ 不存在——page 分母维度 n/a（未注册不编造）")

    for page_id in discovered_pages:
        slug = page_id.lower().replace("_", "-").replace(".", "-")
        slug_flat = slug.replace("-", "")
        hit = bool(pages)
        if not hit:
            for token in _iter_ids(page_id):
                if token in req_tokens or token.replace("-", "_") in lowered:
                    hit = True
                    break
        if not hit and len(slug_flat) >= 6 and slug_flat in lowered.replace("_", ""):
            hit = True
        if hit:
            evidence.append(_evidence(f"{SCREEN_BLUEPRINTS_DIR}/{page_id}.yaml", "page-id", page_id))
            if page_id not in matched_pages:
                matched_pages.append(page_id)

    caps_doc = load_optional(root, COMPONENT_REGISTRY_PATH)
    cap_registered = False
    if isinstance(caps_doc, dict):
        for row in _list_of_dicts(caps_doc.get("components")):
            cap_registered = True
            capability = row.get("capability_id")
            if not isinstance(capability, str) or not capability:
                continue
            hit = False
            hit_field = "components[].capability_id"
            hit_value: Any = capability
            for token in _iter_ids(capability):
                if token in req_tokens:
                    hit = True
                    break
            name_zh = row.get("name_zh")
            if not hit and isinstance(name_zh, str) and name_zh and name_zh in req_text:
                hit, hit_field, hit_value = True, "components[].name_zh", name_zh
            if hit:
                evidence.append(_evidence(COMPONENT_REGISTRY_PATH, hit_field, hit_value))
                if capability not in matched_caps:
                    matched_caps.append(capability)
    else:
        notes.append(f"{COMPONENT_REGISTRY_PATH} 不存在——component 能力维度 n/a（未注册不编造）")

    if matched_pages:
        api_doc = load_optional(root, API_REQUIREMENT_REGISTRY_PATH)
        if isinstance(api_doc, dict):
            for row in _list_of_dicts(api_doc.get("requirements")):
                source = row.get("source") if isinstance(row.get("source"), dict) else {}
                page_ref = source.get("page")
                requirement_id = row.get("id")
                if isinstance(requirement_id, str) and page_ref in matched_pages:
                    evidence.append(_evidence(API_REQUIREMENT_REGISTRY_PATH, f"requirements[].id={requirement_id}", f"source.page={page_ref}"))
        else:
            notes.append(f"{API_REQUIREMENT_REGISTRY_PATH} 不存在——API 需求回链 n/a（不编造）")

    status = "located" if (matched_caps or matched_pages) else "no_match"
    hop = _hop("capability", status, sorted(matched_pages + matched_caps), evidence, "; ".join(notes))
    return hop, matched_pages, matched_caps


def _layer_hop(
    root: Path, req_text: str, req_tokens: frozenset[str],
    unit_layer_links: list[str],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Layer/Module hop incl. PR-7a lifecycle status surfacing.

    Returns (hop_row, {layer_name: layer_dict}) for downstream unit linking.
    """
    matched: list[str] = []
    evidence: list[dict[str, Any]] = []
    notes: list[str] = []
    layers_by_name: dict[str, dict[str, Any]] = {}
    doc = load_optional(root, ARCHITECTURE_CONSTRAINTS_PATH)
    lowered = req_text.lower()
    if not isinstance(doc, dict):
        notes.append(
            f"{ARCHITECTURE_CONSTRAINTS_PATH} 不存在或不可解析——layer/module 维度 n/a（未注册不编造）"
        )
        return _hop("layer_module", "not_registered", [], evidence, "; ".join(notes)), layers_by_name
    for layer in _list_of_dicts(doc.get("layers")):
        name = layer.get("layer")
        if not isinstance(name, str) or not name:
            continue
        layers_by_name[name] = layer
        status_value = layer.get("status")
        deprecation_note = ""
        if isinstance(status_value, str) and status_value == "DEPRECATED":
            deprecation_note = "（层状态 DEPRECATED——依赖方向按 architecture-constraints.dependency_enforcement 分级执行）"
        hit_via_link = name in unit_layer_links
        hit_via_text = name.lower() in lowered
        slug_tokens = [token for token in _iter_ids(name) if len(token) >= 5]
        hit_via_slug = any(token in req_tokens for token in slug_tokens)
        if hit_via_link or hit_via_text or hit_via_slug:
            if name not in matched:
                matched.append(name)
                evidence.append(_evidence(
                    ARCHITECTURE_CONSTRAINTS_PATH, f"layers[{name}].responsibility",
                    layer.get("responsibility"),
                ))
                evidence.append(_evidence(
                    ARCHITECTURE_CONSTRAINTS_PATH, f"layers[{name}].status",
                    status_value if status_value is not None else "ACTIVE(隐含，PR-7a 字段缺席)",
                ))
                if deprecation_note:
                    notes.append(f"layer {name} {deprecation_note}")
    status_word = "located" if matched else "no_match"
    return _hop("layer_module", status_word, sorted(matched), evidence, "; ".join(notes)), layers_by_name


def _unit_match_reasons(
    unit: dict[str, Any], *, req_text: str, req_tokens: frozenset[str],
    matched_caps: list[str], matched_layers: list[str],
) -> list[dict[str, str]]:
    reasons: list[dict[str, str]] = []
    unit_id = str(unit.get("unit_id"))
    contracts = [str(item) for item in unit.get("public_contract", []) or []]
    linked_caps = sorted(set(matched_caps) & {c.strip() for c in contracts})
    if linked_caps:
        reasons.append({"via": "public_contract", "detail": ",".join(linked_caps)})
    layers = [str(item) for item in (unit.get("dependencies") or {}).get("layers", []) or []]
    linked_layers = sorted(set(matched_layers) & set(layers))
    if linked_layers:
        reasons.append({"via": "dependencies.layers", "detail": ",".join(linked_layers)})
    id_tokens = [token for token in _iter_ids(unit_id) if len(token) >= 5]
    if id_tokens and all(token in req_tokens for token in id_tokens):
        reasons.append({"via": "requirement-text", "detail": unit_id})
    for field in ("name", "responsibility"):
        text = unit.get(field)
        if isinstance(text, str) and len(text.strip()) >= 2 and text in req_text:
            reasons.append({"via": f"requirement-text:{field}", "detail": text[:48]})
    return reasons


def _unit_hop(
    root: Path, registry: Any, req_text: str, req_tokens: frozenset[str],
    matched_caps: list[str], matched_layers: list[str],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Unit hop: primaries by link/text + dependencies propagation (depth 1)."""
    notes: list[str] = []
    if not isinstance(registry, dict) or not isinstance(registry.get("units"), list):
        notes.append(
            f"{CODE_UNIT_REGISTRY_PATH} 不存在——L5 Governed Code Unit 维度 n/a，"
            "chain 只能落到 file 投影（advisory 默认；先 --scaffold 并登记 Unit）。"
        )
        return _hop("unit", "not_registered", [], [], "; ".join(notes)), [], notes

    units = _list_of_dicts(registry.get("units"))
    primaries: list[tuple[dict[str, Any], list[dict[str, str]]]] = []
    for unit in units:
        reasons = _unit_match_reasons(
            unit, req_text=req_text, req_tokens=req_tokens,
            matched_caps=matched_caps, matched_layers=matched_layers,
        )
        if reasons:
            primaries.append((unit, reasons))

    ordered_unit_ids = sorted({str(u.get("unit_id")) for u, _ in primaries})
    propagation: list[tuple[dict[str, Any], str]] = []
    primary_ids = {str(u.get("unit_id")) for u, _ in primaries}
    for unit, _reasons in primaries:
        unit_id = str(unit.get("unit_id"))
        for dep in (unit.get("dependencies") or {}).get("units", []) or []:
            if dep in primary_ids or any(dep == str(p.get("unit_id")) for p, _r in propagation):
                continue
            target = next((u for u in units if u.get("unit_id") == dep), None)
            if target is not None:
                propagation.append((target, unit_id))

    matched: list[str] = list(ordered_unit_ids) + [str(u.get("unit_id")) for u, _src in propagation]
    evidence: list[dict[str, Any]] = []
    for unit, reasons in primaries:
        uid = str(unit.get("unit_id"))
        evidence.append(_evidence(CODE_UNIT_REGISTRY_PATH, f"units[unit_id={uid}].match_reasons", reasons))
    for target, origin in propagation:
        evidence.append(_evidence(
            CODE_UNIT_REGISTRY_PATH,
            f"units[unit_id={origin}].dependencies.units",
            f"传播提示: {target.get('unit_id')} 依赖命中（origin={origin}）",
        ))
    for index, unit in enumerate(units):
        boundaries = ", ".join(str(item) for item in unit.get("source_paths", [])[:3])
        uid = unit.get("unit_id")
        if uid in matched:
            evidence.append(_evidence(CODE_UNIT_REGISTRY_PATH, f"units[{index}].source_paths", boundaries))

    policy_rows = sorted(
        f"{u.get('unit_id')}({u.get('change_policy')})"
        for u in units if u.get("change_policy") == "frozen"
    )
    if policy_rows:
        notes.append("frozen 单元: " + ", ".join(policy_rows) + "——修改须持 ACTIVE Code Mutation Permit 且列入 allowed_units")
    status_word = "located" if matched else "no_match"
    proposals = [
        {"unit_id": str(unit.get("unit_id")), "role": "direct", "match_reasons": reasons}
        for unit, reasons in primaries
    ] + [
        {"unit_id": str(target.get("unit_id")), "role": "dependencies-propagation", "dependency_of": origin}
        for target, origin in propagation
    ]
    proposals.sort(key=lambda row: (row["role"] != "direct", row["unit_id"]))
    return _hop("unit", status_word, sorted(set(matched)), evidence, "; ".join(notes)), proposals, notes


def expand_boundaries(project_root: Path, boundaries: list[str], limit: int = _FILES_HINT_CAP) -> list[str]:
    """Expand boundary declarations into concrete relative-file hints (L6 projection)."""
    hints: set[str] = set()
    bases = [boundary_base(item) for item in boundaries if boundary_base(item)]
    if not bases:
        return []
    root = project_root.resolve()
    for current, dirnames, filenames in os.walk(root):
        rel_dir = Path(current).relative_to(root).as_posix().lower()
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in _HINT_IGNORED_PARTS or rel_dir != "."
        ]
        for filename in sorted(filenames):
            rel = filename if rel_dir == "." else f"{rel_dir}/{filename}".lower()
            if any(rel == base or rel.startswith(base + "/") for base in bases):
                hints.add(rel)
                if len(hints) >= limit:
                    return sorted(hints)
    return sorted(hints)


# ---------------------------------------------------------------------------
# dual permits
# ---------------------------------------------------------------------------

def build_code_mutation_permit(
    task_id: str, holder: str, proposals: list[dict[str, Any]], registry: Any,
) -> dict[str, Any] | None:
    """Third Permit-family member - 公共字段族逐字实例化（§1.4），不加新公共字段。"""
    if not task_id:
        return None
    frozen_no_ref: list[str] = []
    if isinstance(registry, dict):
        for unit in _list_of_dicts(registry.get("units")):
            if unit.get("change_policy") == "frozen" and not str(unit.get("policy_ref") or "").strip():
                frozen_no_ref.append(str(unit.get("unit_id")))
    allowed_units = [row["unit_id"] for row in proposals if row.get("role") == "direct"]
    propagation_units = [row["unit_id"] for row in proposals if row.get("role") == "dependencies-propagation"]
    allowed_units += [uid for uid in propagation_units if uid not in allowed_units]
    granted = set(allowed_units)
    all_unit_ids = sorted({
        str(unit.get("unit_id"))
        for unit in _list_of_dicts((registry or {}).get("units", []))
        if isinstance(unit.get("unit_id"), str)
    })
    denied_paths = [
        f"{uid} (frozen 无 policy_ref——默认拒绝写入)" for uid in sorted(set(frozen_no_ref))
    ]
    denied_paths += [
        f"{uid} (未列入本次授权 scope.allowed_units——写阻断会拒绝该 Unit 边界内的改动)"
        for uid in all_unit_ids
        if uid not in granted
    ]
    summary_units = ", ".join(allowed_units) if allowed_units else "<无直接命中>"
    return {
        "id": f"CMP-{task_id}",
        "type": "code_mutation",
        "holder": holder,
        "reason": (
            "Change Localization Chain 授权的代码修改边界（Governed Code Unit 粒度）；"
            f"本次定位 primary units=[{summary_units}]"
        ),
        "bound_to": task_id,
        "scope": {"allowed_units": sorted(allowed_units), "denied_paths": sorted(denied_paths)},
        "granted_by": "change-localization:auto",
        "expires_when": f"task-closeout:{task_id}",
        "status": "ACTIVE",
    }


def _read_f6_report(root: Path, task_id: str) -> tuple[dict[str, Any] | None, str]:
    rel = f"{EXISTING_TRUTH_DIR}/{task_id}.yaml"
    doc = load_optional(root, rel)
    return (doc if isinstance(doc, dict) else None), rel


# ---------------------------------------------------------------------------
# write-back paths (--scaffold / --bind)
# ---------------------------------------------------------------------------

def _atomic_write(root: Path, relative: str, payload: bytes, refuse_existing: bool) -> None:
    resolved, resolved_rel = resolve_output_path(root, relative)
    if refuse_existing and resolved.exists():
        raise LocalizationError(f"{resolved_rel} 已存在（拒绝覆盖；opt-in 文件只能显式建立一次）")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".stage", dir=resolved.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, resolved)
    finally:
        Path(temporary).unlink(missing_ok=True)


_SCAFFOLD_NOTES = (
    "Governed Code Unit 登记表（F10 / 七级塔 L5，PRD 第 8 章，决策 D9）。"
    "只登记 Unit 边界，不逐文件登记：source_paths 是目录或终止 /** 的子树边界声明，"
    "不是文件清单。逐行填写 units[] 后可用 "
    "analyze_change_localization.py --check 校验；--requirement/--task 触发 Change "
    "Localization Chain，--bind 将 Code Mutation Permit 写入本任务的 F6 报告。"
    "删除本文件即整体回到 opt-in 关闭态（升级与回滚对称）。"
)


def scaffold_registry(root: Path) -> dict[str, Any]:
    document = {
        "document_type": "code-unit-registry",
        "schema_version": 1,
        "generated_at": _now_iso(),
        "units": [],
        "notes": _SCAFFOLD_NOTES,
    }
    payload = (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write(root, CODE_UNIT_REGISTRY_PATH, payload, refuse_existing=True)
    return {"ok": True, "written": CODE_UNIT_REGISTRY_PATH, "units": 0}


def bind_code_permit(root: Path, task_id: str, permit: dict[str, Any]) -> dict[str, Any]:
    """Merge-preserving single-key write of the code permit into the F6 report."""
    if not TASK_ID_RE.fullmatch(task_id or ""):
        raise LocalizationError(f"task id 非法: {task_id!r}")
    report_rel = f"{EXISTING_TRUTH_DIR}/{task_id}.yaml"
    report, _ = _read_f6_report(root, task_id)
    if report is None:
        raise LocalizationError(
            f"F6 报告不存在: {report_rel}——先运行 evaluate_existing_truth.py --task {task_id} --evaluate "
            "再 --bind（Permit 投影内嵌于既有任务报告，绝不另立平行事实源）"
        )
    prior = report.get("code_mutation_permit")
    changed = prior != permit
    if changed:
        report["code_mutation_permit"] = permit
        payload = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        _atomic_write(root, report_rel, payload, refuse_existing=False)
    return {"ok": True, "bound_to": report_rel, "changed": changed, "permit_id": permit["id"]}


# ---------------------------------------------------------------------------
# chain driver
# ---------------------------------------------------------------------------

def run_localization(
    root: Path, requirement_text: str, task_id: str | None, pages: list[str],
    lane: str | None,
) -> dict[str, Any]:
    root = root.resolve()
    norm_text, norm_tokens = normalize_text(requirement_text or "")
    registry = load_optional(root, CODE_UNIT_REGISTRY_PATH)

    chain: list[dict[str, Any]] = []
    chain.append(_hop(
        "requirement", "located" if requirement_text else "skipped",
        [f"len={len(requirement_text)}"] if requirement_text else [],
        [_evidence("--requirement/--task/--pages", "normalized_length", len(norm_text))] if requirement_text else [],
        "" if requirement_text else "空需求：仅 --pages 定位时其余跳可继续",
    ))

    unlocated: list[dict[str, Any]] = []
    domain_hop, _domain_notes = _domain_hop(root, requirement_text, norm_tokens)
    chain.append(domain_hop)
    if domain_hop["status"] != "located":
        unlocated.append({"stage": "domain", "reason": domain_hop.get("note") or "无域名命中"})

    capability_hop, matched_pages, matched_caps = _capability_hop(
        root, requirement_text, norm_tokens, pages
    )
    chain.append(capability_hop)
    if capability_hop["status"] != "located":
        unlocated.append({"stage": "capability", "reason": "无页面/能力命中（且未提供 --pages）"})

    layer_hop, layers_by_name = _layer_hop(root, requirement_text, norm_tokens, [])
    chain.append(layer_hop)
    if layer_hop["status"] == "not_registered":
        unlocated.append({"stage": "layer_module", "reason": layer_hop.get("note")})

    unit_hop, proposals, unit_notes = _unit_hop(
        root, registry, requirement_text, norm_tokens, matched_caps, sorted(layers_by_name)
    )
    chain.append(unit_hop)
    if unit_hop["status"] == "located":
        # Re-run the layer hop WITH unit links so dependencies.layers findings
        # surface (two-pass: unit->layer is legal reverse evidence in a DAG view).
        unit_layer_links: list[str] = []
        for unit in _list_of_dicts((registry or {}).get("units", [])):
            if str(unit.get("unit_id")) in unit_hop["matched_ids"]:
                unit_layer_links.extend(
                    str(item) for item in (unit.get("dependencies") or {}).get("layers", []) or []
                )
        refreshed, layers_by_name = _layer_hop(root, requirement_text, norm_tokens, unit_layer_links)
        chain[-2] = refreshed

    direct_boundaries: list[str] = []
    test_boundaries: list[str] = []
    proposed_ids = [row["unit_id"] for row in proposals]
    for unit in _list_of_dicts((registry or {}).get("units", [])):
        if str(unit.get("unit_id")) in proposed_ids:
            direct_boundaries.extend(str(item) for item in unit.get("source_paths", []) or [])
            test_boundaries.extend(str(item) for item in unit.get("tests_paths", []) or [])

    files_hint = expand_boundaries(root, direct_boundaries + test_boundaries)
    files_evidence: list[dict[str, Any]] = []
    if direct_boundaries or test_boundaries:
        files_evidence.append(_evidence(
            CODE_UNIT_REGISTRY_PATH, "units[].source_paths/tests_paths",
            sorted(set(direct_boundaries + test_boundaries)),
        ))
    elif matched_caps:
        caps_doc = load_optional(root, COMPONENT_REGISTRY_PATH)
        for row in _list_of_dicts((caps_doc or {}).get("components")):
            implementation = row.get("canonical_implementation")
            capability = row.get("capability_id")
            file_ref = implementation.get("file") if isinstance(implementation, dict) else None
            if capability in matched_caps and isinstance(file_ref, str) and file_ref:
                hint = f"L6 组件投影（无 Unit 归属，advisory）: {file_ref}"
                if hint not in files_hint:
                    files_hint.append(hint)
                files_evidence.append(_evidence(COMPONENT_REGISTRY_PATH, f"components[].canonical_implementation.file ({capability})", file_ref))

    chain.append(_hop("files", "projected" if files_hint else "no_match", [f"count={len(files_hint)}"], files_evidence))
    if not files_hint:
        unlocated.append({"stage": "files", "reason": "无任何文件投影（Unit 与组件均未命中）"})

    governance_permit = None
    governance_note = ""
    if task_id:
        report, report_rel = _read_f6_report(root, task_id)
        if report is not None and isinstance(report.get("mutation_permit"), dict):
            governance_permit = report["mutation_permit"]
            governance_note = f"governance permit 读自 {report_rel}"
        else:
            governance_note = (
                f"无 F6 报告（{report_rel} 不存在）——governance 侧 permit n/a；"
                f"先 evaluate_existing_truth.py --task {task_id} --evaluate"
            )
        unlocated_note = {"stage": "governance_permit", "reason": governance_note} if governance_permit is None else None
        if unlocated_note:
            unlocated.append(unlocated_note)

    code_permit = build_code_mutation_permit(task_id or "", lane or "unspecified", proposals, registry)

    notes: list[str] = []
    if registry is None:
        notes.append("advisory 默认：code-unit-registry 缺席，Unit 侧零约束、chain 在 file 投影即止（绝不为凑齐而编造）")
    if not direct_boundaries and matched_caps:
        notes.append("无 Unit 边界命中：文件投影退化为组件 canonical file（L2→L6 直投，仅供人参考不可作授权依据）")
    notes.extend(unit_notes)
    if code_permit is None:
        notes.append("Code Mutation Permit 未生成（缺 --task）：代码侧许可为 n/a")

    return {
        "ok": True,
        "mode": "analyze",
        "requirement": {"text": requirement_text, "tokens": len(norm_tokens)},
        "task_id": task_id,
        "chain": chain,
        "proposed_units": proposals,
        "files_hint": files_hint,
        "dual_permits": {"governance": governance_permit, "code": code_permit},
        "unlocated": unlocated,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--task", default=None, help="task id（Code Mutation Permit bound_to / F6 报告查找键）")
    parser.add_argument("--requirement", default=None, help="变更意图文本，或项目内文件路径")
    parser.add_argument("--pages", default=None, help="逗号分隔 page-id 显式定位（可选）")
    parser.add_argument("--lane", choices=list(LANES), default=None, help="Permit holder lane")
    parser.add_argument("--check", action="store_true", help="fail-closed 校验既有 code-unit-registry.yaml")
    parser.add_argument("--scaffold", action="store_true", help="生成 starter 注册表（拒绝覆盖）")
    parser.add_argument("--bind", action="store_true", help="把派生的 Code Mutation Permit 合并写入 F6 报告（单键所有者，merge-preserving）")
    args = parser.parse_args(argv)

    try:
        root = args.project_root.resolve()
        if args.scaffold:
            result = scaffold_registry(root)
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.check:
            registry = load_optional(root, CODE_UNIT_REGISTRY_PATH)
            if registry is None:
                print(json.dumps(
                    {"ok": False, "errors": [f"{CODE_UNIT_REGISTRY_PATH} 不存在（opt-in 未开启；--check 仅作用于已存在的注册表）"],
                     "warnings": []},
                    ensure_ascii=False, indent=2, sort_keys=True,
                ), file=sys.stderr)
                return 1
            result = validate_registry(registry)
            result["registry"] = CODE_UNIT_REGISTRY_PATH
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if result["ok"] else 1

        pages = [item.strip() for item in (args.pages or "").split(",") if item.strip()]
        requirement_value = args.requirement
        if requirement_value and not requirement_value.strip():
            requirement_value = None
        requirement_text = ""
        if requirement_value:
            candidate = Path(requirement_value)
            if not candidate.is_absolute():
                candidate = root / candidate
            if candidate.is_file():
                requirement_text = candidate.read_text(encoding="utf-8")
            else:
                requirement_text = requirement_value
        result = run_localization(root, requirement_text, args.task, pages, args.lane)
        if args.bind:
            permit = result["dual_permits"]["code"]
            if not permit:
                raise LocalizationError(
                    "--bind 需要 --task 且 Chain 产出了 Code Mutation Permit（当前无 task/无注册表时不可绑定）"
                )
            bind_result = bind_code_permit(root, str(args.task), permit)
            result["bind"] = bind_result
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (LocalizationError, OutputPathError, OSError, ValueError, yaml.YAMLError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
