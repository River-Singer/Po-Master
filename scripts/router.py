#!/usr/bin/env python3
"""PoMaster intent router.

Read the SKILL catalog under ``references/skill-index.md`` and, given a
free-form intent string, recommend which SOP node the user is likely in
and which skills fit best. The router is a **read-only, no-side-effect
thin dispatcher** that emits a JSON recommendation on stdout. It never
invokes a skill, writes to disk, or mutates the manifest.

Usage
-----
    python scripts/router.py --intent "帮我审查一下仓库的目录结构"
    python scripts/router.py --intent "前端提测前跑一下质量门禁" --top 3

Output schema
-------------
    {
      "ok": true,
      "intent": "<echoed>",
      "top_sop_nodes": [{"sop_node": "N0", "score": 4}, ...],
      "recommended_skills": [
        {
          "id": "check-project-structure",
          "path": "components/what-architect-should-do/skills/check-project-structure",
          "sop_node": "N0",
          "score": 4,
          "matched_triggers": ["仓库审查", "目录结构"],
          "owner_component": "what-architect-should-do",
          "mode": null,
          "required_dependencies": [],
          "external_dependencies": [],
          "overlaps_with": [],
          "execution_hint": "manual_invoke_only",
          "summary_zh": "..."
        }
      ],
      "fallback": null,
      "confidence": "high" | "medium" | "low"
    }

If no trigger scores above the threshold, ``recommended_skills`` is empty
and ``fallback`` explains what the main agent should do (usually: read
``references/skill-index.md`` directly and pick).
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

sys.dont_write_bytecode = True

# Ensure UTF-8 stdout on Windows consoles (default cp936/GBK would mojibake
# Chinese triggers and summaries). ``reconfigure`` is a no-op on POSIX and
# on modern Pythons where PYTHONUTF8=1 is already set.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
DEFAULT_INDEX = PACKAGE_ROOT / "references" / "skill-index.md"

# Score threshold below which we ask the main agent to fall back to
# reading the index. Set low so single-keyword matches still win when the
# intent is short.
MIN_CONFIDENT_SCORE = 1


class RouterError(Exception):
    """Raised when the skill index is unreadable or malformed."""


def _read_index_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RouterError(f"cannot read skill index: {path}: {exc}") from exc


def _extract_skill_blocks(text: str) -> list[dict[str, Any]]:
    """Extract every ```yaml block that carries a list of skill entries.

    ``skill-index.md`` fences each SOP section as ``yaml`` and each block
    is a top-level YAML sequence: ``- id: ... \\n  triggers: [...]``.
    ``yaml.safe_load`` returns a list of mappings; we keep only entries
    with both ``id`` and ``triggers`` to skip commentary blocks.
    """

    pattern = re.compile(r"```yaml\r?\n(.*?)\r?\n```", flags=re.DOTALL)
    blocks: list[dict[str, Any]] = []
    for match in pattern.finditer(text):
        body = match.group(1)
        try:
            parsed = yaml.safe_load(body)
        except yaml.YAMLError as exc:
            raise RouterError(f"malformed yaml block in skill-index: {exc}") from exc
        entries: list[Any]
        if isinstance(parsed, list):
            entries = parsed
        elif isinstance(parsed, dict):
            entries = [parsed]
        else:
            continue
        for entry in entries:
            if isinstance(entry, dict) and "id" in entry and "triggers" in entry:
                blocks.append(entry)
    return blocks


def load_skills(index_path: Path | str | None = None) -> list[dict[str, Any]]:
    path = Path(index_path) if index_path else DEFAULT_INDEX
    return _extract_skill_blocks(_read_index_text(path))


def score_skill(intent: str, skill: dict[str, Any]) -> tuple[int, list[str]]:
    """Return (score, matched_triggers).

    Scoring rule: case-insensitive substring match on each trigger token.
    Score = number of triggers matched. This is deliberately simple and
    fully deterministic; ``tests/integration/test_router_e2e.py`` pins it.
    """

    triggers = skill.get("triggers") or []
    intent_lower = intent.casefold()
    matched: list[str] = []
    for trigger in triggers:
        if not isinstance(trigger, str) or not trigger:
            continue
        if trigger.casefold() in intent_lower:
            matched.append(trigger)
    return len(matched), matched


def _confidence(top_score: int) -> str:
    if top_score >= 3:
        return "high"
    if top_score >= 1:
        return "medium"
    return "low"


def route(intent: str, index_path: Path | str | None = None, top: int = 3) -> dict[str, Any]:
    skills = load_skills(index_path)
    scored: list[dict[str, Any]] = []
    for skill in skills:
        score, matched = score_skill(intent, skill)
        if score <= 0:
            continue
        scored.append(
            {
                "id": skill["id"],
                "path": skill.get("path"),
                "sop_node": skill.get("sop_node"),
                "score": score,
                "matched_triggers": matched,
                "owner_component": skill.get("owner_component"),
                "mode": skill.get("mode"),
                "required_dependencies": skill.get("required_dependencies") or [],
                "external_dependencies": skill.get("external_dependencies") or [],
                "overlaps_with": skill.get("overlaps_with") or [],
                "execution_hint": skill.get("execution_hint", "manual_invoke_only"),
                "summary_zh": skill.get("summary_zh"),
            }
        )
    scored.sort(key=lambda item: (-item["score"], item["id"]))
    recommended = scored[:top]

    node_scores: dict[str, int] = {}
    for item in scored:
        node = item["sop_node"]
        if not node:
            continue
        node_scores[node] = node_scores.get(node, 0) + item["score"]
    top_nodes = [
        {"sop_node": node, "score": score}
        for node, score in sorted(node_scores.items(), key=lambda pair: (-pair[1], pair[0]))
    ]

    fallback: str | None = None
    if not recommended:
        fallback = (
            "no triggers matched; main agent should read "
            "references/skill-index.md and pick a skill manually"
        )

    return {
        "ok": True,
        "intent": intent,
        "top_sop_nodes": top_nodes[: max(top, 1)],
        "recommended_skills": recommended,
        "fallback": fallback,
        "confidence": _confidence(recommended[0]["score"] if recommended else 0),
    }


def main() -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--intent", type=str, help="Free-form user intent (Chinese or English)")
    parser.add_argument(
        "--index",
        type=Path,
        default=None,
        help="Override path to skill-index.md (default: references/skill-index.md)",
    )
    parser.add_argument("--top", type=int, default=3, help="Max number of skills to return (default 3)")
    args = parser.parse_args()

    if not args.intent:
        print(
            json.dumps(
                {"ok": False, "error": "missing --intent"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    try:
        result = route(args.intent, args.index, args.top)
    except RouterError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
