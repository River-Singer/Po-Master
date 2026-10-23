"""Content gate registry engine: select and re-run content gates (P3-1, PM-CONTENT-03).

Lane-agnostic.  A lane registers its content gates as :class:`GateSpec` rows
(``frontend_gate_registry.FRONTEND_GATES``, ``bp_contract.BP_REJUDGE_GATES``,
``evaluate_backend_gates.BACKEND_REJUDGE_GATES``).  One registry then serves
three callers:

* ``run_gate_set(phase="code-check")`` -- the delivery validator runs every
  cross-check (equivalent error set to the former hand-written call list);
* ``run_gate_set(phase="authorize")`` -- P2 authorization runs the unified set;
* ``select()`` + ``run()`` -- an ADVANCE re-judgement re-runs only the gates
  whose triggers match the changed paths / affected IDs.  Scanner gates scan the
  whole tree, but only findings inside the changed files block; the others are
  counted as ``inherited`` so historical debt never deadlocks a legal advance.

Stdlib only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from legal_advance import build_rejudge

RULES_VERSION = "rejudge-rules-v1"
PHASES = ("authorize", "code-check", "maintain")
KINDS = ("doc", "scan")
VERDICT_SEVERITY = {"PASS": 0, "UNDECIDABLE": 1, "DENY": 2}


@dataclass(frozen=True)
class Finding:
    gate: str
    message: str
    file: str | None = None
    line: int | None = None
    rule: str | None = None
    id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "gate": self.gate, "message": self.message, "file": self.file,
            "line": self.line, "rule": self.rule, "id": self.id,
        }


@dataclass
class GateContext:
    root: Path
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    changed_paths: frozenset[str] = frozenset()
    affected_ids: frozenset[str] = frozenset()
    task_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GateSpec:
    id: str
    lane: str
    phases: tuple[str, ...]
    triggers: tuple[str, ...]
    cost: int
    kind: str
    run: Callable[[GateContext], Sequence[Any]]
    opt_in_layer: str | None = None
    opt_in_probe: Callable[[Path, Mapping[str, Any]], bool] | None = None
    description: str = ""
    # A broad gate (e.g. "any outputs/** change") never counts as understanding a
    # path, so an otherwise unmatched planning document still selects the
    # conservative set.
    broad: bool = False

    def matches(self, path: str) -> bool:
        return any(glob_match(path, pattern) for pattern in self.triggers)


_GLOB_CACHE: dict[str, re.Pattern[str]] = {}


def glob_match(path: str, pattern: str) -> bool:
    """Path glob: ``**/`` any directories (also none), ``**`` anything, ``*`` / ``?`` within a segment."""

    compiled = _GLOB_CACHE.get(pattern)
    if compiled is None:
        out = []
        index = 0
        while index < len(pattern):
            if pattern.startswith("**/", index):
                out.append("(?:.*/)?")
                index += 3
            elif pattern.startswith("**", index):
                out.append(".*")
                index += 2
            elif pattern[index] == "*":
                out.append("[^/]*")
                index += 1
            elif pattern[index] == "?":
                out.append("[^/]")
                index += 1
            else:
                out.append(re.escape(pattern[index]))
                index += 1
        compiled = re.compile("^" + "".join(out) + "$")
        _GLOB_CACHE[pattern] = compiled
    return compiled.match(path.replace("\\", "/")) is not None


class GateRegistry:
    """An ordered, uniquely keyed set of gates."""

    def __init__(self, gates: Iterable[GateSpec]) -> None:
        self.gates: tuple[GateSpec, ...] = tuple(gates)
        self._by_id: dict[str, GateSpec] = {}
        for gate in self.gates:
            if gate.id in self._by_id:
                raise ValueError(f"duplicate content gate id: {gate.id}")
            if gate.kind not in KINDS:
                raise ValueError(f"{gate.id}: kind must be one of {KINDS}")
            unknown = set(gate.phases) - set(PHASES)
            if unknown or not gate.phases:
                raise ValueError(f"{gate.id}: phases must be a non-empty subset of {PHASES}")
            if (gate.opt_in_layer is None) != (gate.opt_in_probe is None):
                raise ValueError(f"{gate.id}: opt_in_layer and opt_in_probe go together")
            self._by_id[gate.id] = gate

    def __iter__(self):
        return iter(self.gates)

    def by_id(self, gate_id: str) -> GateSpec:
        return self._by_id[gate_id]

    def ids(self, prefix: str = "") -> list[str]:
        return [gate.id for gate in self.gates if gate.id.startswith(prefix)]

    def for_phase(self, phase: str) -> list[GateSpec]:
        if phase not in PHASES:
            raise ValueError(f"unknown phase: {phase}")
        return [gate for gate in self.gates if phase in gate.phases]

    def opt_in_visibility(self) -> list[tuple[str, Callable[[Path, Mapping[str, Any]], bool]]]:
        """``(layer, probe)`` for every opt-in layer, in registration order (one row per layer)."""

        seen: set[str] = set()
        rows = []
        for gate in self.gates:
            if gate.opt_in_layer is not None and gate.opt_in_layer not in seen:
                seen.add(gate.opt_in_layer)
                assert gate.opt_in_probe is not None
                rows.append((gate.opt_in_layer, gate.opt_in_probe))
        return rows


def select(
    registry: GateRegistry,
    changed_paths: Iterable[str],
    affected_ids: Iterable[str] = (),
    *,
    phase: str = "maintain",
    resolver: Callable[[str], Iterable[str]] | None = None,
    conservative: Callable[[str], bool] | None = None,
) -> list[tuple[str, list[str]]]:
    """Gates triggered by ``changed_paths`` / ``affected_ids``, cheapest first.

    A changed path that matches no gate but satisfies ``conservative`` (for
    example "lies under the planned root") selects the whole ``authorize`` set:
    an unknown planning document is never judged by nothing.
    """

    gates = registry.for_phase(phase)
    picked: dict[str, set[str]] = {}
    for path in sorted(set(changed_paths)):
        hits = [gate for gate in gates if gate.matches(path)]
        if (
            conservative is not None
            and conservative(path)
            and not any(not gate.broad for gate in hits)
        ):
            hits = [gate for gate in gates if "authorize" in gate.phases]
        for gate in hits:
            picked.setdefault(gate.id, set()).add(path)
    if resolver is not None:
        for identity in sorted(set(affected_ids)):
            for path in resolver(identity):
                for gate in gates:
                    if gate.matches(path):
                        picked.setdefault(gate.id, set()).add(f"id:{identity}")
    return sorted(
        ((gate_id, sorted(triggers)) for gate_id, triggers in picked.items()),
        key=lambda item: (registry.by_id(item[0]).cost, item[0]),
    )


_FILE_SUFFIXES = "css|scss|less|sass|ts|tsx|js|jsx|mjs|cjs|vue|html|yaml|yml|json|md"
_LEADING_PATH_RE = re.compile(rf"^(?:[a-z-]+: )?([^\s:]+\.(?:{_FILE_SUFFIXES}))(?::(\d+))?(?=[\s:]|$)")


def to_findings(gate: GateSpec, raw: Sequence[Any], changed_paths: Iterable[str] = ()) -> list[Finding]:
    """Normalize a gate's raw output (strings, dicts or findings) into :class:`Finding` rows."""

    changed = sorted(set(changed_paths), key=len, reverse=True)
    findings: list[Finding] = []
    for item in raw:
        if isinstance(item, Finding):
            findings.append(item)
            continue
        if isinstance(item, dict):
            message = str(item.get("message") or item.get("reason") or item)
            file = item.get("file") if isinstance(item.get("file"), str) else None
            line = item.get("line") if isinstance(item.get("line"), int) else None
            findings.append(Finding(
                gate.id, message, file=file, line=line,
                rule=str(item["rule"]) if item.get("rule") is not None else None,
                id=str(item["id"]) if item.get("id") is not None else None,
            ))
            continue
        message = str(item)
        file = next((path for path in changed if path in message), None)
        line = None
        if file is not None:
            located = re.search(re.escape(file) + r":(\d+)", message)
            line = int(located.group(1)) if located else None
        else:
            match = _LEADING_PATH_RE.match(message)
            if match:
                file = match.group(1)
                line = int(match.group(2)) if match.group(2) else None
        findings.append(Finding(gate.id, message, file=file, line=line))
    return findings


def run(
    registry: GateRegistry,
    selection: Sequence[tuple[str, Sequence[str]]],
    ctx: GateContext,
    *,
    removed_opt_in_layers: Iterable[str] = (),
    retired_opt_in_layers: Iterable[str] = (),
) -> dict[str, Any]:
    """Run the selected gates without short-circuiting (the full violation list is the point)."""

    rows: list[dict[str, Any]] = []
    violations: list[Finding] = []
    verdict = "PASS"
    for gate_id, triggers in selection:
        gate = registry.by_id(gate_id)
        try:
            raw = list(gate.run(ctx) or [])
        except Exception as exc:  # noqa: BLE001 - a crashing gate is UNDECIDABLE, never PASS
            rows.append({
                "gate": gate_id, "triggers": list(triggers), "result": "UNDECIDABLE",
                "blocking": 0, "inherited": 0, "findings": [f"{type(exc).__name__}: {exc}"],
            })
            verdict = _worst(verdict, "UNDECIDABLE")
            continue
        findings = to_findings(gate, raw, ctx.changed_paths)
        if gate.kind == "doc":
            blocking, inherited = findings, []
        else:
            # A scanner finding blocks when it lies in a changed file or cannot be
            # attributed to a file at all; findings in untouched files are debt
            # carried forward (counted, not blocking).
            blocking = [item for item in findings if item.file is None or item.file in ctx.changed_paths]
            inherited = [item for item in findings if item.file is not None and item.file not in ctx.changed_paths]
        rows.append({
            "gate": gate_id,
            "triggers": list(triggers),
            "result": "DENY" if blocking else "PASS",
            "blocking": len(blocking),
            "inherited": len(inherited),
            "findings": sorted(item.message for item in blocking),
        })
        violations.extend(blocking)
        if blocking:
            verdict = _worst(verdict, "DENY")
    for layer in sorted(set(removed_opt_in_layers) - set(retired_opt_in_layers)):
        message = f"opt-in layer {layer} was adopted at the anchor and is now absent without an opt_in_retired entry"
        rows.append({
            "gate": f"opt_in_removed:{layer}", "triggers": [f"layer:{layer}"], "result": "DENY",
            "blocking": 1, "inherited": 0, "findings": [message],
        })
        violations.append(Finding(f"opt_in_removed:{layer}", message, rule="opt_in_retired"))
        verdict = "DENY"
    return {"gates_run": rows, "verdict": verdict, "violations": [item.as_dict() for item in violations]}


def to_rejudge(result: Mapping[str, Any], changed_paths: Iterable[str]) -> dict[str, Any]:
    """``ADVANCE.rejudge`` from a :func:`run` result (callers persist it only when PASS)."""

    return build_rejudge(list(result["gates_run"]), rules_version=RULES_VERSION, changed_paths=changed_paths)


def run_gate_set(
    registry: GateRegistry,
    ctx: GateContext,
    *,
    phase: str,
    prefix: bool = False,
    on_error: str = "raise",
) -> list[str]:
    """Run every gate of ``phase`` in registration order and return their error strings.

    ``prefix`` tags each error with ``[gate-id]``.  ``on_error="report"`` turns a
    crashing gate into a blocking error (fail-closed) instead of raising.
    """

    errors: list[str] = []
    for gate in registry.for_phase(phase):
        try:
            raw = list(gate.run(ctx) or [])
        except Exception as exc:  # noqa: BLE001
            if on_error == "raise":
                raise
            raw = [f"判卷器异常（fail-closed）: {type(exc).__name__}: {exc}"]
        for item in to_findings(gate, raw):
            errors.append(f"[{gate.id}] {item.message}" if prefix else item.message)
    return errors


def _worst(left: str, right: str) -> str:
    return left if VERDICT_SEVERITY[left] >= VERDICT_SEVERITY[right] else right
