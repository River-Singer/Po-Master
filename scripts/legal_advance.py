"""Legal-advance contract: shared, pure judgement helpers for maintenance lanes.

PoMaster's maintenance chains used hash equality as a stand-in for "the
content still conforms".  That blocks every legitimate change (new verified
facts, a retired coordinate, an official recompile) as hard as tampering.
This module is the single implementation of the contract that replaces it:

* three-way change classification -- ``TAMPER`` / ``LEGAL_CHANGE`` /
  ``UNDECIDABLE`` (fail closed, always with recovery commands);
* the ``ADVANCE`` event section that records *why* facts legitimately moved
  (evidence, actor/reason, content re-judgement) inside the immutable event;
* path-based semantic fingerprints with explicit profiles and versions, so
  provenance (revision, timestamps, task ids) never masquerades as content;
* the retirement ledger that turns "this record is gone" into an explicit,
  attributable decision instead of a permanent drift.

Everything here is a pure function of its arguments: no file I/O, no clock,
no dataclasses (stdlib only, Python 3.11+).  Lanes (frontend / backend / BP)
and the VNext port call into it; ``pomaster_transaction`` only delegates.
The normative description lives in ``.trellis/spec/pomaster/legal-advance-contract.md``.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any, Iterable, Mapping

ADVANCE_SCHEMA = "pomaster-advance/v1"
CHANGE_CLASSES = ("TAMPER", "LEGAL_CHANGE", "UNDECIDABLE")
ADVANCE_BASES = ("explicit-evidence", "deterministic-recompute")
BOUNDARY_KINDS = ("exact", "provenance-rewrite", "recompute-equal", "renderer-upgrade")
LANES = ("frontend", "backend", "bp")
FINGERPRINT_LAYERS = ("authority", "facts", "artifact")
DEFAULT_FINGERPRINT_VERSIONS: dict[str, int] = {layer: 1 for layer in FINGERPRINT_LAYERS}

RETIREMENT_KINDS = (
    "missing_retired",
    "provider_not_applicable",
    "delta_absorbed",
    "opt_in_retired",
    "receipt_superseded",
)
LANE_RETIREMENT_KINDS: dict[str, frozenset[str]] = {
    "frontend": frozenset({"missing_retired", "opt_in_retired"}),
    "backend": frozenset({"receipt_superseded", "provider_not_applicable"}),
    "bp": frozenset({"delta_absorbed"}),
}
RETIREMENT_ANCHOR_KEYS: dict[str, tuple[str, ...]] = {
    "missing_retired": ("category", "file_path", "symbol", "last_verified_file_sha256"),
    "receipt_superseded": ("path", "sha256"),
    "provider_not_applicable": ("path", "provider_sha256"),
    "delta_absorbed": ("delta_id", "delta_sha256", "base_blueprint_sha256"),
    "opt_in_retired": ("layer", "path"),
}

# reason_code -> stable error family (the five MAINTAIN_* codes in pomaster_transaction).
REASON_CODES: dict[str, str] = {
    "BOUNDARY_UNEXPLAINED": "MAINTAIN_EVIDENCE_DRIFT",
    "TAMPER_SUSPECTED": "MAINTAIN_EVIDENCE_DRIFT",
    "ADVANCE_EVIDENCE_REQUIRED": "MAINTAIN_EVIDENCE_DRIFT",
    "ADVANCE_INVALID": "MAINTAIN_EVIDENCE_DRIFT",
    "ADVANCE_REJUDGE_FAILED": "MAINTAIN_EVIDENCE_DRIFT",
    "RETIREMENT_INVALID": "MAINTAIN_EVIDENCE_DRIFT",
    "TAKEOVER_CANNOT_ADVANCE": "MAINTAIN_EVIDENCE_DRIFT",
    "BP_APPROVAL_RECEIPT_REQUIRED": "MAINTAIN_EVIDENCE_DRIFT",
    "ORPHAN_EVENTS": "MAINTAIN_TAKEOVER_REQUIRED",
    "FINGERPRINT_DOWNGRADE": "MAINTAIN_EVENT_COLLISION",
}

STABLE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
EVIDENCE_REF_RE = re.compile(r"^(?:[^#\s][^#]*#sha256=[0-9a-f]{64}|(?:test|runtime|command|browser):\S.*)$")
PLACEHOLDER_RE = re.compile(r"^\s*$|\b(?:TODO|TBD|FIXME|XXX)\b|待填写|待补充|<[^<>]*>", re.IGNORECASE)
# Values that CLI layers substitute when the operator did not state an actor.
DEFAULT_ACTOR_PREFIXES = ("trellis-task:",)
DEFAULT_ACTOR_VALUES = frozenset({
    "pomaster",
    "what-frontend-coding-should-do",
    "what-backend-coding-should-do",
    "what-bp-should-do",
    "codex",
    "agent",
    "unknown",
})

# Semantic fingerprint profiles: profile -> version -> paths stripped before digesting.
# Path syntax: "." separates dict keys, "*" matches one key, "**" any depth (also
# zero), "[]" a list element ("claims[].x" == every element's key "x").
PROFILES: dict[str, dict[int, tuple[str, ...]]] = {
    "frontend-artifact": {
        1: ("**.task_id", "**.review_range", "**.repository_revision", "**.verified_at"),
    },
    "frontend-facts": {
        1: (),
        2: (
            "**.repository_revision",
            "**.verified_at",
            "**.task_id",
            "**.review_range",
            "**.maintained_at",
            "**.reconciled_at",
        ),
    },
    "bp-blueprint": {
        1: (),
        2: (
            "blueprint.sha256",
            "blueprint.artifact_state",
            "blueprint.approval_state",
            "blueprint.effective_state",
            "blueprint.issued_at",
            "provenance.working_sources",
        ),
    },
    "frontend-p2-confirmation": {
        1: (),
        2: (
            "source_bindings.implementation_plan",
            "source_bindings.*.sha256",
            "readiness_dimensions",
            "progress",
            "generated_at",
        ),
    },
    "backend-authority": {
        1: (),
        2: ("provider_tree_sha256", "**.generated_at"),
    },
}

# Fixed minimal re-judgement gate sets (selection rules_version "fixed-minimal-v0").
# Phase 3 replaces the selection with path/id driven content gates.
REJUDGE_GATES: dict[str, tuple[str, ...]] = {
    "frontend": (
        "fe.reconcile.explicit-evidence",
        "fe.retirements.valid",
        "fe.content-truth.verified",
        "fe.facts.snapshot-digest",
    ),
    "backend": ("be.gates.b0-b7",),
    "bp": ("bp.compile.validate", "bp.approval-receipt.current"),
}
FIXED_MINIMAL_RULES = "fixed-minimal-v0"
REJUDGE_VERDICTS = ("PASS", "DENY", "UNDECIDABLE")


# --------------------------------------------------------------------------- digests

def canonical_bytes(value: Any) -> bytes:
    """Byte-identical to ``delivery_truth_contract.canonical_bytes``."""

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def digest_value(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


# --------------------------------------------------------------------------- path stripping

def _tokenize(pattern: str) -> tuple[str, ...]:
    if not isinstance(pattern, str) or not pattern or pattern.endswith("[]"):
        raise ValueError(f"invalid strip pattern (must name a dict key): {pattern!r}")
    tokens: list[str] = []
    for segment in pattern.split("."):
        if not segment:
            raise ValueError(f"invalid strip pattern (empty segment): {pattern!r}")
        key = segment
        lists = 0
        while key.endswith("[]"):
            key = key[:-2]
            lists += 1
        if not key:
            raise ValueError(f"invalid strip pattern (empty key before []): {pattern!r}")
        tokens.append(key)
        tokens.extend("[]" for _ in range(lists))
    return tuple(tokens)


def _matches(pattern: tuple[str, ...], path: tuple[str, ...]) -> bool:
    memo: dict[tuple[int, int], bool] = {}

    def step(i: int, j: int) -> bool:
        key = (i, j)
        if key in memo:
            return memo[key]
        if i == len(pattern):
            result = j == len(path)
        elif pattern[i] == "**":
            result = step(i + 1, j) or (j < len(path) and step(i, j + 1))
        elif j == len(path):
            result = False
        elif pattern[i] == "*":
            result = path[j] != "[]" and step(i + 1, j + 1)
        else:
            result = pattern[i] == path[j] and step(i + 1, j + 1)
        memo[key] = result
        return result

    return step(0, 0)


def strip_paths(value: Any, patterns: Iterable[str]) -> Any:
    """Return a deep copy of ``value`` without the dict keys whose path matches a pattern.

    Matching is by *path*, not by key name alone: ``blueprint.approval_state``
    strips the document-level lifecycle field but keeps ``claims[].approval_state``
    (a semantic claim status).  ``**.task_id`` strips the key at any depth.
    """

    compiled = tuple(_tokenize(pattern) for pattern in patterns)

    def walk(node: Any, path: tuple[str, ...]) -> Any:
        if isinstance(node, dict):
            result = {}
            for key, item in node.items():
                child = (*path, str(key))
                if any(_matches(pattern, child) for pattern in compiled):
                    continue
                result[key] = walk(item, child)
            return result
        if isinstance(node, list):
            return [walk(item, (*path, "[]")) for item in node]
        return node

    if not compiled:
        return json.loads(json.dumps(value))
    return walk(value, ())


def profile_patterns(profile: str, version: int) -> tuple[str, ...]:
    versions = PROFILES.get(profile)
    if versions is None:
        raise ValueError(f"unknown semantic fingerprint profile: {profile!r}")
    if version not in versions:
        raise ValueError(f"profile {profile!r} has no version {version!r}")
    return versions[version]


def semantic_fingerprint(profile: str, value: Any, *, version: int) -> str:
    """Digest of ``value`` after stripping the profile's provenance paths for ``version``."""

    return digest_value(strip_paths(value, profile_patterns(profile, version)))


def check_fingerprint_versions(previous: Mapping[str, Any] | None, current: Mapping[str, Any]) -> list[str]:
    """A chain never falls back to an older fingerprint version (rule 3.4-④)."""

    errors: list[str] = []
    previous = {**DEFAULT_FINGERPRINT_VERSIONS, **dict(previous or {})}
    for layer in FINGERPRINT_LAYERS:
        new = current.get(layer, DEFAULT_FINGERPRINT_VERSIONS[layer])
        old = previous.get(layer, 1)
        if not isinstance(new, int) or new < 1:
            errors.append(f"fingerprint_versions.{layer} must be a positive integer")
        elif isinstance(old, int) and new < old:
            errors.append(f"fingerprint_versions.{layer} downgraded from {old} to {new}")
    return errors


# --------------------------------------------------------------------------- classification

def _verdict(change_class: str, *, kind: str | None = None, reason_code: str | None = None,
             basis: str | None = None, admission: str | None = None) -> dict[str, Any]:
    if change_class not in CHANGE_CLASSES:
        raise ValueError(f"unknown change class: {change_class}")
    return {"class": change_class, "kind": kind, "reason_code": reason_code, "basis": basis, "admission": admission}


def judge_boundary(
    *,
    previous_facts: str | None,
    disk_facts: str | None,
    recomputed_facts: str | None = None,
    raw_equal: bool = True,
) -> dict[str, Any]:
    """Classify the boundary between the previous event and the bytes on disk *before* planning.

    * disk == previous after-state: legal, ``exact`` (raw bytes equal) or
      ``provenance-rewrite`` (semantically equal, bytes differ);
    * disk differs and nobody recomputed it: ``UNDECIDABLE``/``BOUNDARY_UNEXPLAINED``
      (the operator must supply the evidence that produced it);
    * disk equals a deterministic recompute from verified sources with the supplied
      evidence: legal, ``recompute-equal``;
    * disk differs from both: ``TAMPER``/``TAMPER_SUSPECTED``.
    """

    if disk_facts == previous_facts:
        return _verdict("LEGAL_CHANGE", kind="exact" if raw_equal else "provenance-rewrite")
    if recomputed_facts is None:
        return _verdict("UNDECIDABLE", reason_code="BOUNDARY_UNEXPLAINED")
    if recomputed_facts == disk_facts:
        return _verdict("LEGAL_CHANGE", kind="recompute-equal", basis="deterministic-recompute")
    return _verdict("TAMPER", reason_code="TAMPER_SUSPECTED")


def is_default_actor(actor: Any) -> bool:
    if not isinstance(actor, str) or not actor.strip():
        return True
    value = actor.strip()
    return value.casefold() in DEFAULT_ACTOR_VALUES or value.startswith(DEFAULT_ACTOR_PREFIXES)


def judge_change(
    *,
    anchor_facts: str | None,
    planned_facts: str | None,
    evidence_supplied: bool,
    actor_explicit: bool,
    reason_explicit: bool,
    takeover: bool = False,
) -> dict[str, Any]:
    """Classify an event-internal facts change (planned overlay vs the trusted anchor)."""

    if anchor_facts is not None and planned_facts == anchor_facts:
        return _verdict("LEGAL_CHANGE", admission="provenance-advance")
    if takeover:
        return _verdict("UNDECIDABLE", reason_code="TAKEOVER_CANNOT_ADVANCE")
    if evidence_supplied and actor_explicit and reason_explicit:
        return _verdict("LEGAL_CHANGE", basis="explicit-evidence", admission="evidence-advance")
    return _verdict("UNDECIDABLE", reason_code="ADVANCE_EVIDENCE_REQUIRED")


# --------------------------------------------------------------------------- ADVANCE section

def anchor_of(after: Mapping[str, Any] | None, fingerprint_versions: Mapping[str, Any] | None = None) -> dict[str, Any]:
    after = dict(after or {})
    return {
        "authority_sha256": after.get("authority_sha256"),
        "facts_sha256": after.get("facts_sha256"),
        "artifact_sha256": after.get("artifact_sha256"),
        "fingerprint_versions": {**DEFAULT_FINGERPRINT_VERSIONS, **dict(fingerprint_versions or {})},
    }


def build_rejudge(gates_run: list[dict[str, Any]], *, rules_version: str = FIXED_MINIMAL_RULES,
                  changed_paths: Iterable[str] = ()) -> dict[str, Any]:
    """Assemble ``ADVANCE.rejudge``; the verdict is the worst gate result (PASS < UNDECIDABLE < DENY)."""

    severity = {"PASS": 0, "UNDECIDABLE": 1, "DENY": 2}
    rows = []
    verdict = "PASS"
    for gate in gates_run:
        row = {
            "gate": str(gate["gate"]),
            "triggers": sorted(str(item) for item in gate.get("triggers", [])),
            "result": str(gate.get("result", "PASS")),
            "blocking": int(gate.get("blocking", 0)),
            "inherited": int(gate.get("inherited", 0)),
            "findings_sha256": gate.get("findings_sha256") or digest_value(gate.get("findings", [])),
        }
        if row["result"] not in REJUDGE_VERDICTS:
            raise ValueError(f"gate {row['gate']} has unknown result {row['result']!r}")
        if severity[row["result"]] > severity[verdict]:
            verdict = row["result"]
        rows.append(row)
    return {
        "gates_run": sorted(rows, key=lambda item: item["gate"]),
        "verdict": verdict,
        "selection": {
            "rules_version": rules_version,
            "changed_paths_sha256": digest_value(sorted(set(changed_paths))),
        },
    }


def build_advance(
    *,
    basis: str,
    actor: str,
    reason: str,
    evidence_refs: Iterable[str],
    evidence_sha256: str,
    old_anchor: Mapping[str, Any],
    new_anchor: Mapping[str, Any],
    affected_ids: Iterable[str],
    rejudge: Mapping[str, Any],
    transition: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    section: dict[str, Any] = {
        "schema": ADVANCE_SCHEMA,
        "basis": basis,
        "actor": actor,
        "reason": reason,
        "evidence_refs": sorted(set(str(item) for item in evidence_refs)),
        "evidence_sha256": evidence_sha256,
        "old_anchor": dict(old_anchor),
        "new_anchor": dict(new_anchor),
        "affected_ids": sorted(set(str(item) for item in affected_ids)),
        "rejudge": dict(rejudge),
    }
    if transition is not None:
        section["transition"] = dict(transition)
    return section


def _anchor_errors(label: str, anchor: Any) -> list[str]:
    if not isinstance(anchor, dict):
        return [f"advance.{label} must be an object"]
    errors = []
    for key in ("authority_sha256", "facts_sha256", "artifact_sha256"):
        if key not in anchor:
            errors.append(f"advance.{label}.{key} is required")
    versions = anchor.get("fingerprint_versions")
    if not isinstance(versions, dict) or set(versions) - set(FINGERPRINT_LAYERS):
        errors.append(f"advance.{label}.fingerprint_versions must map authority/facts/artifact to versions")
    return errors


def validate_advance(
    section: Any,
    *,
    event: Mapping[str, Any],
    previous_after: Mapping[str, Any] | None,
    lane: str,
    previous_fingerprint_versions: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return every reason the ADVANCE section of ``event`` is not acceptable."""

    if lane not in LANES:
        raise ValueError(f"unknown lane: {lane}")
    if not isinstance(section, dict):
        return ["advance must be an object"]
    errors: list[str] = []
    if section.get("schema") != ADVANCE_SCHEMA:
        errors.append(f"advance.schema must be {ADVANCE_SCHEMA}")
    basis = section.get("basis")
    if basis not in ADVANCE_BASES:
        errors.append(f"advance.basis must be one of {list(ADVANCE_BASES)}")
    actor = section.get("actor")
    if not isinstance(actor, str) or not actor.strip() or actor != event.get("actor"):
        errors.append("advance.actor must equal the event actor")
    elif is_default_actor(actor):
        errors.append("advance.actor must be an explicit operator, not a CLI default")
    reason = section.get("reason")
    if not isinstance(reason, str) or not reason.strip() or reason != event.get("reason"):
        errors.append("advance.reason must equal the event reason")
    elif PLACEHOLDER_RE.search(reason):
        errors.append("advance.reason must not be a placeholder")
    refs = section.get("evidence_refs")
    if not isinstance(refs, list) or any(not isinstance(item, str) for item in refs):
        errors.append("advance.evidence_refs must be a list of strings")
        refs = []
    if basis == "explicit-evidence" and not refs:
        errors.append("advance.evidence_refs must be non-empty for explicit-evidence")
    for item in refs:
        if not EVIDENCE_REF_RE.fullmatch(item):
            errors.append(f"advance.evidence_refs entry is malformed: {item!r}")
    if not isinstance(section.get("evidence_sha256"), str) or not SHA256_RE.fullmatch(section["evidence_sha256"]):
        errors.append("advance.evidence_sha256 must be a sha256 hex digest")
    errors.extend(_anchor_errors("old_anchor", section.get("old_anchor")))
    errors.extend(_anchor_errors("new_anchor", section.get("new_anchor")))
    old_anchor = section.get("old_anchor") if isinstance(section.get("old_anchor"), dict) else {}
    new_anchor = section.get("new_anchor") if isinstance(section.get("new_anchor"), dict) else {}
    transition = section.get("transition")
    if previous_after is not None:
        expected_old = anchor_of(previous_after, previous_fingerprint_versions)
        for key in ("authority_sha256", "facts_sha256", "artifact_sha256"):
            if old_anchor.get(key) != expected_old[key]:
                if isinstance(transition, dict) and transition.get("v1_matched") is True:
                    continue
                errors.append(f"advance.old_anchor.{key} must equal the previous event after-state")
    after = event.get("after") if isinstance(event.get("after"), dict) else {}
    for key in ("authority_sha256", "facts_sha256", "artifact_sha256"):
        if new_anchor.get(key) != after.get(key):
            errors.append(f"advance.new_anchor.{key} must equal the event after-state")
    errors.extend(
        check_fingerprint_versions(
            old_anchor.get("fingerprint_versions") if isinstance(old_anchor.get("fingerprint_versions"), dict) else None,
            new_anchor.get("fingerprint_versions") if isinstance(new_anchor.get("fingerprint_versions"), dict) else {},
        )
    )
    affected = section.get("affected_ids")
    if not isinstance(affected, list) or any(not isinstance(item, str) for item in affected):
        errors.append("advance.affected_ids must be a list of stable IDs")
    else:
        if affected != sorted(set(affected)):
            errors.append("advance.affected_ids must be sorted and unique")
        if basis == "explicit-evidence" and not affected:
            errors.append("advance.affected_ids must be non-empty for explicit-evidence")
        for item in affected:
            if not STABLE_ID_RE.fullmatch(item):
                errors.append(f"advance.affected_ids entry is not a stable ID: {item!r}")
    rejudge = section.get("rejudge")
    if not isinstance(rejudge, dict):
        errors.append("advance.rejudge must be an object")
    else:
        if rejudge.get("verdict") != "PASS":
            errors.append("advance.rejudge.verdict must be PASS for a persisted ADVANCE")
        rows = rejudge.get("gates_run")
        if not isinstance(rows, list) or not rows:
            errors.append("advance.rejudge.gates_run must be a non-empty list")
        else:
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("gate"), str):
                    errors.append("advance.rejudge.gates_run rows must name a gate")
                elif row.get("result") != "PASS":
                    errors.append(f"advance.rejudge gate {row['gate']} did not pass")
        selection = rejudge.get("selection")
        if not isinstance(selection, dict) or not isinstance(selection.get("rules_version"), str):
            errors.append("advance.rejudge.selection.rules_version is required")
    if transition is not None:
        if not isinstance(transition, dict):
            errors.append("advance.transition must be an object")
        else:
            if transition.get("layer") not in FINGERPRINT_LAYERS:
                errors.append("advance.transition.layer must be authority/facts/artifact")
            if not (isinstance(transition.get("from"), int) and isinstance(transition.get("to"), int)
                    and transition["to"] > transition["from"]):
                errors.append("advance.transition must move to a higher fingerprint version")
            if transition.get("v1_matched") is not True:
                errors.append("advance.transition.v1_matched must be true (a v1 mismatch is never laundered by v2)")
    return errors


# --------------------------------------------------------------------------- retirement ledger

def validate_retirements(
    entries: Any,
    *,
    lane: str,
    actor: str | None,
    candidates: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[str]:
    """Validate retirement ledger entries for ``lane``.

    ``candidates`` maps retirable IDs to their current record (for
    ``missing_retired``: records whose ``evidence_state`` is ``missing``).  When
    supplied, a ``missing_retired`` entry must name one of them.
    """

    if lane not in LANES:
        raise ValueError(f"unknown lane: {lane}")
    if entries is None:
        return []
    if not isinstance(entries, list):
        return ["retirements must be a list"]
    allowed = LANE_RETIREMENT_KINDS[lane]
    errors: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        where = f"retirements[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{where} must be an object")
            continue
        identity = entry.get("id")
        if not isinstance(identity, str) or not STABLE_ID_RE.fullmatch(identity):
            errors.append(f"{where}.id must be a stable ID")
            identity = None
        elif identity in seen:
            errors.append(f"{where}.id is duplicated: {identity}")
        else:
            seen.add(identity)
        kind = entry.get("kind")
        if kind not in RETIREMENT_KINDS:
            errors.append(f"{where}.kind must be one of {list(RETIREMENT_KINDS)}")
            kind = None
        elif kind not in allowed:
            errors.append(f"{where}.kind {kind} is not allowed in the {lane} lane")
        reason = entry.get("reason")
        if not isinstance(reason, str) or PLACEHOLDER_RE.search(reason):
            errors.append(f"{where}.reason must be explicit text (no TODO/placeholder)")
        entry_actor = entry.get("actor")
        if not isinstance(entry_actor, str) or not entry_actor.strip():
            errors.append(f"{where}.actor must be explicit")
        elif actor is not None and entry_actor != actor:
            errors.append(f"{where}.actor must equal the event actor")
        replacement = entry.get("replacement_id")
        if replacement is not None:
            if not isinstance(replacement, str) or not replacement.strip():
                errors.append(f"{where}.replacement_id must be a non-empty string or null")
            elif replacement == identity:
                errors.append(f"{where}.replacement_id must differ from id")
            elif kind == "receipt_superseded" and not re.fullmatch(r"[^#\s]+#sha256=[0-9a-f]{64}", replacement):
                errors.append(f"{where}.replacement_id must be path#sha256=<hex> for receipt_superseded")
        anchor = entry.get("last_anchor")
        if not isinstance(anchor, dict):
            errors.append(f"{where}.last_anchor must be an object")
        elif kind is not None:
            for key in RETIREMENT_ANCHOR_KEYS[kind]:
                if key not in anchor:
                    errors.append(f"{where}.last_anchor.{key} is required for {kind}")
        if kind == "missing_retired" and identity is not None and candidates is not None:
            current = candidates.get(identity)
            if current is None:
                errors.append(f"{where}.id {identity} is not a current missing record")
            elif isinstance(anchor, dict):
                for key in ("file_path", "symbol"):
                    if key in anchor and current.get(key) is not None and anchor[key] != current.get(key):
                        errors.append(f"{where}.last_anchor.{key} differs from the missing record")
            if replacement is not None and replacement in candidates:
                errors.append(f"{where}.replacement_id must name a live record, not another missing one")
    return errors


# --------------------------------------------------------------------------- BP approval binding

def verify_approval_binding(
    document: Mapping[str, Any],
    receipt: Mapping[str, Any] | None,
    *,
    semantic_sha256: str,
    at: str | None = None,
) -> list[str]:
    """Check that an approval receipt binds the *semantic* identity of a blueprint.

    ``semantic_sha256`` is ``semantic_fingerprint("bp-blueprint", document, version=2)``
    computed by the caller, so a compiled candidate and its promoted (published)
    form share one approval.  ``at`` is a timezone-aware ISO-8601 instant; the
    receipt must already be effective then.
    """

    if not isinstance(receipt, dict):
        return ["approval receipt is missing"]
    errors: list[str] = []
    blueprint = document.get("blueprint") if isinstance(document.get("blueprint"), dict) else {}
    if receipt.get("decision") != "approved":
        errors.append("approval receipt decision is not approved")
    for key, value in (("blueprint_id", blueprint.get("id")), ("blueprint_version", blueprint.get("version"))):
        if receipt.get(key) != value:
            errors.append(f"approval receipt {key} {receipt.get(key)!r} != blueprint {value!r}")
    if receipt.get("blueprint_semantic_sha256") != semantic_sha256:
        errors.append("approval receipt does not bind the blueprint semantic fingerprint")
    receipt_scopes = set(receipt.get("scope_ids") or [])
    document_scopes = set(document.get("scope_ids") or [])
    if not document_scopes <= receipt_scopes:
        errors.append(
            "approval receipt scope does not cover the blueprint scope: "
            + ", ".join(sorted(document_scopes - receipt_scopes))
        )
    effective_from = _instant(receipt.get("effective_from"))
    moment = _instant(at)
    if at is not None and (effective_from is None or moment is None):
        errors.append("approval receipt effective_from / evaluation time must be timezone-aware ISO-8601")
    elif effective_from is not None and moment is not None and effective_from > moment:
        errors.append(f"approval receipt is not yet effective ({receipt.get('effective_from')} > {at})")
    return errors


def _instant(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
