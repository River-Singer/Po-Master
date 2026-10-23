#!/usr/bin/env python3
"""Reconcile prototype DOM feature counts against governance registrations.

PR-8a of 08-23-governance-kernel-evolution (PRD chapter 4, scenarios S10/S11):
AI reading an HTML prototype reliably extracts the menu tree, but silently
drops what the menu tree does not model - dialogs / drawers / swipe panels /
in-page views, form fields, and table column designs. Those omissions were
undetectable because nothing formed a denominator to reconcile against.

This script is the deterministic half of the fix (Surface 一等化 in the two
schemas is the registration half):

  DOM feature counts (regex, per page-scoped HTML file)
      vs  governance registrations (surfaces / form fields / grid models)

Three feature groups, page-scoped (never mixed across pages):

  surface     <dialog> + role="dialog" + class words
              modal|drawer|carousel|swiper|slider-panel|swipe-panel
              (word-boundary match inside the class attribute value) - the
              union is the DOM signature of the three DOM-detectable surface
              types below
      vs  prototype-ux-content-spec pages[].surfaces[] of a SIGNATURE type
        + application-surface-registry surfaces of a signature type attributed
          to the page via page_id

  form_field  <input> + <select> + <textarea>
      vs  form-governance forms[].fields[] for the page (matched by
          forms[].page_id or the FORM.<id> id convention; DEPRECATED /
          SUPERSEDED forms do not count as registrations)

  table       <table>
      vs  data-model-registry models with layer=grid_row and page_id == page
          (one grid_row model per table; the columns are its fields)

Type <-> DOM-signature mapping (explicit, symmetric - PR-8a DEF-A):

  modal       <dialog>, role="dialog", class word modal
  drawer      class word drawer
  swipe-panel class words swiper / slider-panel / swipe-panel / carousel
              (schema spelling swipe-panel plus the library-vocabulary aliases)

  NOT part of the counting reconciliation - no DOM signature exists, so
  counting them would only produce reverse false blockers:
  in-page-view  a page-internal view is a semantic judgment, not a markup
                feature; its guard is the missed_aspects ``hidden_surfaces``
                checklist dimension this PR also delivers
  page          the page denominator is owned by the Screen Blueprint /
                application-surface coverage gate

Registrations of a non-signature type therefore add to neither numerator nor
denominator; registering them stays fully legal (schema + dangling check).

MISMATCH IS A BLOCKER (PRD chapter 4: "不等即 blocker"). Deliberately NO HTML
parsing framework is used (decision D1 / PRD 14.4): counting is regex-level,
case-insensitive, and deterministic - the same HTML yields the same counts on
every run.

Noise guards:
- HTML comments (``<!-- ... -->``) are stripped before counting, so a
  commented-out ``<dialog>`` or ``<input>`` never counts.
- Repeated declarations count by occurrence.
- Known-inevitable noise (hidden template blocks, global search boxes) is
  handled by EXPLICIT per-page ``denominator_exceptions`` entries in the
  prototype-ux-content-spec (feature_type + count + reason). Exceptions are
  validated fail-closed: a malformed entry, or a per-page exception total that
  exceeds the DOM feature count, is itself a blocker. Whole-class exemption
  does not exist - there is no wildcard feature_type.

Page scoping (how a ux-content page maps to HTML files):
- The ux-content spec's ``prototype_ref`` resolves to local HTML: a single
  .html/.htm file, or a directory (all *.html / *.htm under it, recursively).
- Per page: ``prototype_frame_ref`` wins when it points at an .html/.htm file
  (resolved against the project root, the prototype directory, or the single
  ref file's parent); otherwise, when the ref set is exactly one file, that
  file is the page scope; otherwise the page is UNSCOPED (reported as a note,
  not a blocker - deterministic attribution is impossible without a frame ref).
- Pages with ``html_present: false`` (spec-derived pages) are skipped.

Applicability (opt-in by evidence, backward compatible - PRD 12.3): the script
is silent (``applicable: False``, exit 0) when the ux-content spec is absent,
``prototype_ref`` is a TODO/URL, or no local HTML files resolve from it. A
consumer project without prototype HTML sees zero behaviour change.

Output contract (scanner style, ok/violation_count/violations analogue):

  {"ok": bool, "applicable": bool, "blocker_count": int,
   "blockers": [{"feature_type", "dom_count", "registered_count",
                 "page", "detail"}], ...per-page summary}

``compile_frontend_prototype_extraction.py --check`` invokes this module at the
end of its own check whenever HTML is present, so a consumer project can run
the whole prototype gate through one entry point; the script stays
independently runnable.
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
import re
import sys
from pathlib import Path
from typing import Any

import yaml

# Force UTF-8 stdout/stderr on Windows so Chinese finding text survives piped
# runs (same pattern as scan_unauthorized_vendor_usage.py).
if sys.platform.startswith("win"):
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass

UX_CONTENT_PATH = "outputs/frontend/10_planned/prototype-ux-content-spec.yaml"
FORM_GOVERNANCE_PATH = "outputs/frontend/10_planned/form-governance.yaml"
DATA_MODEL_PATH = "outputs/frontend/10_planned/data-model-registry.yaml"
SURFACE_REGISTRY_PATH = "outputs/frontend/10_planned/application-surface-registry.yaml"

FEATURE_TYPES = ("surface", "form_field", "table")
# DEF-A: explicit type <-> DOM-signature mapping. Only registrations of a
# signature type join the counting reconciliation (numerator); the union of
# their DOM signatures forms the surface feature counter (denominator).
# in-page-view (semantic, no DOM signature - guarded by the hidden_surfaces
# checklist dimension) and page (guarded by the coverage gate) are deliberately
# NOT here: counting them could only produce reverse false blockers.
SURFACE_SIGNATURE_TYPES = frozenset({"modal", "drawer", "swipe-panel"})
_RETIRED_FORM_STATUSES = frozenset({"DEPRECATED", "SUPERSEDED"})
_GRID_LAYER = "grid_row"
_HTML_SUFFIXES = (".html", ".htm")

# --- DOM feature patterns (case-insensitive; lookahead stops <input> from ----
# --- matching <inputs>, etc.; tag must be followed by whitespace, / or >) ----
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_DIALOG_TAG_RE = re.compile(r"<dialog(?=[\s/>])", re.IGNORECASE)
_ROLE_DIALOG_RE = re.compile(r"""role\s*=\s*["']dialog["']""", re.IGNORECASE)
# Class words betraying a swipe-panel: schema spelling swipe-panel, the
# historical slider-panel spelling, swiper/carousel library conventions.
_CLASS_ATTR_RE = re.compile(r"""class\s*=\s*(["'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
_CLASS_SURFACE_WORD_RE = re.compile(
    r"\b(?:modal|drawer|carousel|swiper|swipe-panel|slider-panel)\b", re.IGNORECASE
)
_FORM_FIELD_TAG_RES = (
    re.compile(r"<input(?=[\s/>])", re.IGNORECASE),
    re.compile(r"<select(?=[\s/>])", re.IGNORECASE),
    re.compile(r"<textarea(?=[\s/>])", re.IGNORECASE),
)
_TABLE_TAG_RE = re.compile(r"<table(?=[\s/>])", re.IGNORECASE)


class DenominatorReconcileError(ValueError):
    """Raised when reconciliation inputs are structurally unusable."""


def _load_planned_document(path: Path) -> dict[str, Any] | None:
    """Load a JSON-formatted YAML planned artifact (None when absent)."""
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    value: Any = None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        try:
            value = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise DenominatorReconcileError(f"无法解析 {path}: {exc}") from exc
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise DenominatorReconcileError(f"{path} 根节点必须是对象")
    return value


def strip_html_comments(html: str) -> str:
    """Remove ``<!-- ... -->`` blocks so commented-out tags never count."""
    return _COMMENT_RE.sub("", html)


def count_dom_features(html: str) -> dict[str, int]:
    """Deterministically count the three DOM feature groups in one HTML text.

    Pure regex (no parsing framework, PRD D1/14.4). Callers are expected to
    pass comment-stripped text (see :func:`strip_html_comments`).
    """
    surface_count = len(_DIALOG_TAG_RE.findall(html))
    surface_count += len(_ROLE_DIALOG_RE.findall(html))
    for match in _CLASS_ATTR_RE.finditer(html):
        surface_count += len(_CLASS_SURFACE_WORD_RE.findall(match.group(2)))
    form_field_count = sum(len(pattern.findall(html)) for pattern in _FORM_FIELD_TAG_RES)
    table_count = len(_TABLE_TAG_RE.findall(html))
    return {"surface": surface_count, "form_field": form_field_count, "table": table_count}


def resolve_prototype_html(root: Path, prototype_ref: Any) -> list[Path]:
    """Resolve prototype_ref to local HTML files ([] = nothing to reconcile).

    Supported shapes (per the prototype-ux-content-spec schema): a repository
    path to one .html/.htm file, or an export directory (searched recursively).
    URLs (design-tool links) and TODO placeholders are remote/unconfirmed
    evidence - deterministic counting is impossible, so reconciliation is not
    applicable rather than fail-closed on a guess.
    """
    if not isinstance(prototype_ref, str):
        return []
    ref = prototype_ref.strip()
    if not ref or ref.upper().startswith("TODO") or ref.lower().startswith(("http://", "https://")):
        return []
    if ref.startswith("/") or ".." in Path(ref.replace("\\", "/")).parts:
        return []
    candidate = root.joinpath(*Path(ref.replace("\\", "/")).parts)
    if candidate.is_file():
        return [candidate] if candidate.suffix.lower() in _HTML_SUFFIXES else []
    if candidate.is_dir():
        files = sorted(
            path for path in candidate.rglob("*") if path.is_file() and path.suffix.lower() in _HTML_SUFFIXES
        )
        return files
    return []


def _page_html_scope(root: Path, page: dict[str, Any], html_files: list[Path]) -> Path | None:
    """Map one ux-content page to its denominator HTML file (None = unscoped)."""
    if page.get("html_present") is False:
        return None
    frame_ref = page.get("prototype_frame_ref")
    if isinstance(frame_ref, str) and frame_ref.strip().lower().endswith(_HTML_SUFFIXES):
        ref = frame_ref.strip()
        if not ref.startswith("/") and ".." not in Path(ref.replace("\\", "/")).parts:
            parts = Path(ref.replace("\\", "/")).parts
            candidates = [root.joinpath(*parts)]
            for base in html_files:
                candidates.append(base.parent.joinpath(*parts))
            for candidate in candidates:
                if candidate.is_file():
                    return candidate
    if len(html_files) == 1:
        return html_files[0]
    return None


def _registered_surfaces(page: dict[str, Any], registry_surfaces: list[dict[str, Any]]) -> int:
    """DOM-signature surface registrations attributable to this page.

    DEF-A: only registrations of a signature type (modal/drawer/swipe-panel)
    count. A legally-registered ``in-page-view`` (semantic, no DOM signature)
    or ``page`` sub-view adds to neither numerator nor denominator, so it can
    never produce a reverse false blocker.
    """
    declared = page.get("surfaces")
    count = sum(
        1
        for item in (declared or [])
        if isinstance(item, dict) and item.get("surface_type") in SURFACE_SIGNATURE_TYPES
    )
    page_id = page.get("page_id")
    if isinstance(page_id, str) and page_id:
        count += sum(
            1
            for surface in registry_surfaces
            if isinstance(surface, dict)
            and surface.get("surface_type") in SURFACE_SIGNATURE_TYPES
            and surface.get("page_id") == page_id
            and surface.get("status") != "deprecated"
        )
    return count


def _registered_form_fields(page_id: str, forms: list[dict[str, Any]]) -> int:
    """Registered form-field count for the page (active forms only)."""
    derived_form_id = page_id.replace("PAGE.", "FORM.", 1) if page_id.startswith("PAGE.") else None
    total = 0
    for form in forms:
        if not isinstance(form, dict):
            continue
        if form.get("status") in _RETIRED_FORM_STATUSES:
            continue
        if form.get("page_id") == page_id or (derived_form_id and form.get("id") == derived_form_id):
            fields = form.get("fields")
            if isinstance(fields, list):
                total += sum(1 for field in fields if isinstance(field, dict))
    return total


def _registered_tables(page_id: str, models: list[dict[str, Any]]) -> int:
    """Registered grid-layer table count for the page (one grid_row model per table)."""
    return sum(
        1
        for model in models
        if isinstance(model, dict)
        and model.get("layer") == _GRID_LAYER
        and model.get("page_id") == page_id
    )


def _exception_totals(page: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    """Validate denominator_exceptions and total them per feature_type.

    Returns (totals, malformed_entries). Validation is fail-closed: every entry
    must be a dict with a known feature_type, an integer count >= 1, and a
    non-empty reason. There is no wildcard / whole-class exemption.
    """
    totals: dict[str, int] = {feature: 0 for feature in FEATURE_TYPES}
    malformed: list[str] = []
    exceptions = page.get("denominator_exceptions")
    if exceptions is None:
        return totals, malformed
    if not isinstance(exceptions, list):
        malformed.append("denominator_exceptions 必须是数组")
        return totals, malformed
    for index, entry in enumerate(exceptions):
        if not isinstance(entry, dict):
            malformed.append(f"denominator_exceptions[{index}] 必须是对象")
            continue
        feature_type = entry.get("feature_type")
        count = entry.get("count")
        reason = entry.get("reason")
        if feature_type not in FEATURE_TYPES:
            malformed.append(
                f"denominator_exceptions[{index}] feature_type={feature_type!r} 非法"
                f"（仅允许 {', '.join(FEATURE_TYPES)}；没有整类豁免）"
            )
            continue
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            malformed.append(f"denominator_exceptions[{index}] count 必须是 >= 1 的整数")
            continue
        if not isinstance(reason, str) or not reason.strip():
            malformed.append(f"denominator_exceptions[{index}] 缺少 reason（豁免必须说明理由）")
            continue
        totals[feature_type] += count
    return totals, malformed


def reconcile_prototype_denominators(root: Path) -> dict[str, Any]:
    """Run the S10/S11 denominator reconciliation. Returns the report dict.

    ``ok`` is True when applicable and no blockers; ``applicable`` False means
    there is no local prototype HTML to count (silent, PRD 12.3).
    """
    root = root.resolve()
    report: dict[str, Any] = {
        "ok": True,
        "applicable": False,
        "blocker_count": 0,
        "blockers": [],
    }
    ux_document = _load_planned_document(root.joinpath(*Path(UX_CONTENT_PATH).parts))
    if ux_document is None:
        report["note"] = "prototype-ux-content-spec 不存在 - 无提取记录可对账"
        return report
    html_files = resolve_prototype_html(root, ux_document.get("prototype_ref"))
    if not html_files:
        report["note"] = (
            "prototype_ref 未解析到本地 HTML（TODO/URL/文件不存在）- 分母对账不适用，行为与现状一致"
        )
        return report

    report["applicable"] = True
    report["html_files"] = [path.relative_to(root).as_posix() for path in html_files]

    feature_cache: dict[Path, dict[str, int]] = {}
    for path in html_files:
        try:
            text = strip_html_comments(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            report["blockers"].append({
                "feature_type": "io",
                "dom_count": 0,
                "registered_count": 0,
                "page": "",
                "detail": f"无法读取 {path.relative_to(root).as_posix()}: {exc}",
            })
            continue
        feature_cache[path] = count_dom_features(text)

    forms_document = _load_planned_document(root.joinpath(*Path(FORM_GOVERNANCE_PATH).parts))
    forms = forms_document.get("forms") if isinstance(forms_document, dict) else None
    forms = [item for item in forms if isinstance(item, dict)] if isinstance(forms, list) else []
    models_document = _load_planned_document(root.joinpath(*Path(DATA_MODEL_PATH).parts))
    models = models_document.get("models") if isinstance(models_document, dict) else None
    models = [item for item in models if isinstance(item, dict)] if isinstance(models, list) else []
    registry_document = _load_planned_document(root.joinpath(*Path(SURFACE_REGISTRY_PATH).parts))
    registry_surfaces = (
        registry_document.get("surfaces") if isinstance(registry_document, dict) else None
    )
    registry_surfaces = (
        [item for item in registry_surfaces if isinstance(item, dict)]
        if isinstance(registry_surfaces, list)
        else []
    )

    pages = ux_document.get("pages")
    if not isinstance(pages, list):
        pages = []
    blockers: list[dict[str, Any]] = report["blockers"]
    page_summary: dict[str, Any] = {}
    unscoped: list[str] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_id = page.get("page_id")
        if not isinstance(page_id, str) or not page_id:
            continue
        # OBS-3: the STRUCTURAL validation of denominator_exceptions runs for
        # every page - before the scope check - so a malformed exemption can
        # never hide inside an unscoped or html_present:false page. Only the
        # DOM-count comparison (over-exemption) needs a scope and stays below.
        exception_totals, malformed = _exception_totals(page)
        for message in malformed:
            blockers.append({
                "feature_type": "exception",
                "dom_count": 0,
                "registered_count": 0,
                "page": page_id,
                "detail": f"非法豁免: {message}",
            })
        scope = _page_html_scope(root, page, html_files)
        if scope is None or scope not in feature_cache:
            unscoped.append(page_id)
            page_summary[page_id] = {"html": None, "note": "页面无法定位到 HTML 分母（跳过对账）"}
            continue
        dom = feature_cache[scope]
        registered = {
            "surface": _registered_surfaces(page, registry_surfaces),
            "form_field": _registered_form_fields(page_id, forms),
            "table": _registered_tables(page_id, models),
        }
        page_summary[page_id] = {
            "html": scope.relative_to(root).as_posix(),
            "dom": dict(dom),
            "exempted": dict(exception_totals),
            "registered": registered,
        }
        for feature_type in FEATURE_TYPES:
            raw_dom = dom[feature_type]
            exempted = exception_totals[feature_type]
            if exempted > raw_dom:
                blockers.append({
                    "feature_type": "exception",
                    "dom_count": raw_dom,
                    "registered_count": registered[feature_type],
                    "page": page_id,
                    "detail": (
                        f"{feature_type} 豁免数 {exempted} 超过 DOM 特征数 {raw_dom} - 禁止超量豁免"
                    ),
                })
                continue
            effective = raw_dom - exempted
            registered_count = registered[feature_type]
            detail_base = (
                f"{feature_type} 特征计数 {effective}"
                + (f"（原始 {raw_dom} - 豁免 {exempted}）" if exempted else "")
                + f" != 登记数 {registered_count}"
            )
            if effective > registered_count:
                # One blocker per UNREGISTERED feature (PRD 13.2 提取完整性
                # metric: 首轮暴露的 blocker 数 = 遗漏特征数, 补齐后归零).
                deficit = effective - registered_count
                for ordinal in range(1, deficit + 1):
                    blockers.append({
                        "feature_type": feature_type,
                        "dom_count": effective,
                        "registered_count": registered_count,
                        "page": page_id,
                        "detail": f"{detail_base} - 缺 {deficit} 项未登记（第 {ordinal}/{deficit} 项）",
                    })
            elif registered_count > effective:
                # Over-registration is one blocker: registrations outnumber the
                # prototype's own features (stale or misattributed entries).
                blockers.append({
                    "feature_type": feature_type,
                    "dom_count": effective,
                    "registered_count": registered_count,
                    "page": page_id,
                    "detail": f"{detail_base} - 登记数超出原型特征（疑似过期或错页登记）",
                })

    if unscoped:
        report["unscoped_pages"] = unscoped
    report["pages"] = page_summary
    report["blocker_count"] = len(blockers)
    report["ok"] = not blockers
    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run the denominator reconciliation (default mode; kept for CLI symmetry with the compiler).",
    )
    args = parser.parse_args(argv)

    try:
        report = reconcile_prototype_denominators(args.project_root)
    except (DenominatorReconcileError, OSError, ValueError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2, sort_keys=True),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
