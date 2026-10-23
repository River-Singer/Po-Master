#!/usr/bin/env python3
"""MVP replay-against-spec collector.

Scans `.trellis/spec/**` for MUST NOT / MUST rules, snapshots any
`action-responsibility-matrix.yaml`, and emits a checklist that a main agent
plus the user must replay manually against the current task's diff/repo.

No AST-level semantic comparison is attempted; this is a pure text collector.

CLI:
  python scripts/replay.py --project-root <root> --output-dir <dir>
                           [--task-id <t>] [--review-range <range>]

Output:
  <output-dir>/report.md
  <output-dir>/summary.html
  <output-dir>/report-data.json
  <output-dir>/evidence/spec-snippets/*.txt
  <output-dir>/evidence/matrix-snapshot.yaml (when matrix exists)
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[5] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import datetime as _dt
import hashlib
import html
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable


MUST_NOT_PATTERNS = [
    (re.compile(r"\bMUST NOT\b|\bMUST-NOT\b|\bDo not\b|\bDon't\b"), "en-must-not"),
    (re.compile(r"禁止|不允许|不得|严禁"), "zh-forbid"),
]

MUST_PATTERNS = [
    (re.compile(r"\bMUST\b(?! NOT)"), "en-must"),
    (re.compile(r"必须"), "zh-must"),
]

MATRIX_REL = Path("outputs/frontend/10_planned/10_action-responsibility-matrix.yaml")


class ReplayError(RuntimeError):
    """Raised when replay inputs violate the invocation contract."""


@dataclass
class RuleEntry:
    id: str
    source_file: str
    source_line: int
    matched_by: str
    rule_text: str


@dataclass
class ReplayReport:
    task_id: str | None
    review_range: str | None
    project_root: str
    generated_at: str
    must_not: list[RuleEntry] = field(default_factory=list)
    must: list[RuleEntry] = field(default_factory=list)
    matrix_state: str = "matrix_not_found"
    matrix_path: str | None = None
    matrix_action_ids: list[str] = field(default_factory=list)


def _is_link_or_junction(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _validated_output_dir(project_root: Path, output_dir: Path) -> Path:
    """Resolve and validate an unused directory below the invocation root."""
    project_root = project_root.expanduser().resolve()
    raw_output = output_dir.expanduser()
    if ".." in raw_output.parts:
        raise ReplayError("--output-dir must not contain '..' path segments")

    candidate = raw_output if raw_output.is_absolute() else project_root / raw_output
    candidate = candidate.absolute()
    invocation_root = project_root / "outputs" / "skill-invocations"

    resolved_invocation_root = invocation_root.resolve()
    try:
        resolved_invocation_root.relative_to(project_root)
    except ValueError as exc:
        raise ReplayError("skill invocation root escapes project root through a link") from exc

    resolved_candidate = candidate.resolve()
    try:
        resolved_relative = resolved_candidate.relative_to(resolved_invocation_root)
    except ValueError as exc:
        raise ReplayError("--output-dir escapes the skill invocation root through a link") from exc
    if resolved_relative == Path("."):
        raise ReplayError("--output-dir must name a child invocation directory")
    if candidate.exists():
        if _is_link_or_junction(candidate):
            raise ReplayError("--output-dir must not itself be a symlink or junction")
        if not candidate.is_dir():
            raise ReplayError("--output-dir exists and is not a directory")
        if any(candidate.iterdir()):
            raise ReplayError("--output-dir already exists and is not empty")
    return resolved_candidate


def _iter_spec_files(project_root: Path) -> Iterable[Path]:
    spec_root = project_root / ".trellis" / "spec"
    if not spec_root.exists() or _is_link_or_junction(spec_root):
        return
    for entry in sorted(spec_root.rglob("*.md")):
        if _is_link_or_junction(entry):
            continue
        if entry.is_file():
            yield entry


def _extract_paragraph(lines: list[str], start_idx: int, max_lines: int = 8) -> str:
    """Return the paragraph starting at start_idx, terminating on blank line or heading."""
    out: list[str] = []
    for idx in range(start_idx, min(start_idx + max_lines, len(lines))):
        line = lines[idx]
        stripped = line.strip()
        if idx != start_idx and (not stripped or stripped.startswith("#")):
            break
        out.append(line.rstrip())
    return "\n".join(out).strip()


def _scan_rules(
    project_root: Path,
) -> tuple[list[RuleEntry], list[RuleEntry]]:
    must_not: list[RuleEntry] = []
    must: list[RuleEntry] = []
    counter_not = 0
    counter_must = 0
    for path in _iter_spec_files(project_root):
        rel = path.relative_to(project_root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lines = text.splitlines()
        for idx, line in enumerate(lines):
            for pattern, tag in MUST_NOT_PATTERNS:
                if pattern.search(line):
                    counter_not += 1
                    must_not.append(
                        RuleEntry(
                            id=f"must-not-{counter_not}",
                            source_file=rel,
                            source_line=idx + 1,
                            matched_by=tag,
                            rule_text=_extract_paragraph(lines, idx),
                        )
                    )
                    break
            for pattern, tag in MUST_PATTERNS:
                if pattern.search(line):
                    counter_must += 1
                    must.append(
                        RuleEntry(
                            id=f"must-{counter_must}",
                            source_file=rel,
                            source_line=idx + 1,
                            matched_by=tag,
                            rule_text=_extract_paragraph(lines, idx),
                        )
                    )
                    break
    return must_not, must


def _scan_matrix(project_root: Path) -> tuple[str, str | None, list[str]]:
    matrix_path = project_root / MATRIX_REL
    if not matrix_path.exists():
        return "matrix_not_found", None, []
    try:
        text = matrix_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "matrix_not_found", None, []
    # MVP heuristic: pick lines that look like `- action_id: xxx` or `action_id: xxx`.
    action_ids: list[str] = []
    for match in re.finditer(r"^\s*(?:-\s*)?action[_-]?id\s*:\s*['\"]?([A-Za-z0-9_\-.]+)", text, re.MULTILINE):
        action_ids.append(match.group(1))
    # Fall back to `id:` under `actions:` block when action_id key not used.
    if not action_ids:
        for match in re.finditer(r"^\s*-\s*id\s*:\s*['\"]?([A-Za-z0-9_\-.]+)", text, re.MULTILINE):
            action_ids.append(match.group(1))
    return "present", MATRIX_REL.as_posix(), action_ids


def _write_evidence(output_dir: Path, report: ReplayReport, project_root: Path) -> None:
    ev_root = output_dir / "evidence"
    snippets = ev_root / "spec-snippets"
    snippets.mkdir(parents=True, exist_ok=True)
    for entry in list(report.must_not) + list(report.must):
        digest = hashlib.sha256(f"{entry.source_file}:{entry.source_line}".encode()).hexdigest()[:12]
        (snippets / f"{entry.id}-{digest}.txt").write_text(
            f"# {entry.id}\n# source: {entry.source_file}:{entry.source_line}\n\n{entry.rule_text}\n",
            encoding="utf-8",
        )
    if report.matrix_state == "present" and report.matrix_path:
        src = project_root / report.matrix_path
        if src.exists():
            try:
                (ev_root / "matrix-snapshot.yaml").write_text(
                    src.read_text(encoding="utf-8"), encoding="utf-8"
                )
            except (OSError, UnicodeDecodeError):
                pass
    (ev_root / "code-coordinates.md").write_text(
        "# 主 agent replay 时填入代码坐标\n\n"
        "对每条 checklist 条目，若判定为 hit / missing_impl / uncovered，"
        "在此列出对应代码坐标（文件、行、符号名）。\n",
        encoding="utf-8",
    )


def _write_report_json(output_dir: Path, report: ReplayReport) -> None:
    payload = {
        "meta": {
            "task_id": report.task_id,
            "review_range": report.review_range,
            "project_root": report.project_root,
            "generated_at": report.generated_at,
            "spec_scan_scope": ".trellis/spec/**",
        },
        "checklist": {
            "must_not": [
                {
                    **asdict(entry),
                    "verdict": "unreviewed",
                    "notes": "",
                }
                for entry in report.must_not
            ],
            "must": [
                {
                    **asdict(entry),
                    "implementation_verdict": "unreviewed",
                    "test_coverage_verdict": "unreviewed",
                    "notes": "",
                }
                for entry in report.must
            ],
            "matrix": {
                "state": report.matrix_state,
                "matrix_path": report.matrix_path,
                "entries": [
                    {"action_id": aid, "verdict": "unreviewed"}
                    for aid in report.matrix_action_ids
                ],
            },
            "field_consistency": [],
        },
        "summary": {
            "must_not_hit": 0,
            "must_missing_impl": 0,
            "must_uncovered": 0,
            "matrix_missing_impl": 0,
            "closeout_recommendation": "needs-user-confirmation",
        },
    }
    (output_dir / "report-data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_report_md(output_dir: Path, report: ReplayReport) -> None:
    lines: list[str] = []
    lines.append("# replay-against-spec 复盘报告")
    lines.append("")
    lines.append(f"- task_id: `{report.task_id or '<未提供>'}`")
    lines.append(f"- review_range: `{report.review_range or '<未提供>'}`")
    lines.append(f"- project_root: `{report.project_root}`")
    lines.append(f"- generated_at: `{report.generated_at}`")
    lines.append(f"- must_not 条数: {len(report.must_not)}")
    lines.append(f"- must 条数: {len(report.must)}")
    lines.append(f"- matrix: {report.matrix_state}")
    lines.append("")
    lines.append("## 一句话结论")
    lines.append("")
    total = len(report.must_not) + len(report.must)
    lines.append(f"本轮抓到 {total} 条 spec 条款待主 agent 与用户 replay 判断；脚本未做自动裁决。")
    lines.append("")

    lines.append("## A. MUST NOT / 禁止条款")
    lines.append("")
    if not report.must_not:
        lines.append("- 无匹配条目。")
    else:
        for entry in report.must_not:
            lines.append(f"### {entry.id}")
            lines.append(f"- 来源: `{entry.source_file}:{entry.source_line}` (匹配 `{entry.matched_by}`)")
            lines.append("- 原文:")
            lines.append("")
            lines.append("  ```")
            for text_line in entry.rule_text.splitlines():
                lines.append(f"  {text_line}")
            lines.append("  ```")
            lines.append("- verdict: `unreviewed`（主 agent 补充 `hit|clear|ambiguous`）")
            lines.append("")

    lines.append("## B. MUST / 必须条款")
    lines.append("")
    if not report.must:
        lines.append("- 无匹配条目。")
    else:
        for entry in report.must:
            lines.append(f"### {entry.id}")
            lines.append(f"- 来源: `{entry.source_file}:{entry.source_line}` (匹配 `{entry.matched_by}`)")
            lines.append("- 原文:")
            lines.append("")
            lines.append("  ```")
            for text_line in entry.rule_text.splitlines():
                lines.append(f"  {text_line}")
            lines.append("  ```")
            lines.append("- implementation_verdict: `unreviewed` (implemented|missing_impl|ambiguous)")
            lines.append("- test_coverage_verdict: `unreviewed` (covered|uncovered|ambiguous)")
            lines.append("")

    lines.append("## C. action-responsibility matrix 一致性")
    lines.append("")
    if report.matrix_state == "matrix_not_found":
        lines.append("- matrix 不存在，跳过。")
    else:
        lines.append(f"- matrix: `{report.matrix_path}`")
        lines.append(f"- action 条数: {len(report.matrix_action_ids)}")
        for aid in report.matrix_action_ids:
            lines.append(f"  - `{aid}` — verdict: `unreviewed` (matched|missing_impl|matrix_absent)")
    lines.append("")

    lines.append("## D. 字段名 / 口径一致性（人工判断）")
    lines.append("")
    lines.append("由主 agent 依据 BP / spec 字段口径与代码交叉核对。填入本节。")
    lines.append("")

    lines.append("## 放行建议")
    lines.append("")
    lines.append("`needs-user-confirmation`（脚本 MVP 不做自动裁决，主 agent replay 后更新为 `allow-closeout` 或 `block-closeout`）。")
    lines.append("")

    (output_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _render_summary_html(report: ReplayReport) -> str:
    """Return a deterministic, standalone, escaped HTML summary."""
    escape = lambda value: html.escape(str(value), quote=True)
    task_id = escape(report.task_id or "未提供")
    review_range = escape(report.review_range or "未提供")
    project_root = escape(report.project_root)
    generated_at = escape(report.generated_at)
    matrix_state = escape(report.matrix_state)
    total = len(report.must_not) + len(report.must)
    return (
        "<!doctype html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        "  <meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
        "  <title>replay-against-spec 摘要</title>\n"
        "  <style>"
        "body{font-family:system-ui,sans-serif;max-width:860px;margin:40px auto;"
        "padding:0 20px;color:#172033}dl{display:grid;grid-template-columns:max-content 1fr;"
        "gap:8px 18px}dt{font-weight:700}.metric{display:inline-block;margin:8px 12px 8px 0;"
        "padding:12px 16px;border:1px solid #ccd3df;border-radius:8px}"
        "code{overflow-wrap:anywhere}</style>\n"
        "</head>\n"
        "<body>\n"
        "  <h1>replay-against-spec 复盘摘要</h1>\n"
        f"  <p>共收集 {total} 条 spec 条款，等待主 agent 与用户逐条裁决。</p>\n"
        f'  <div class="metric"><strong>{len(report.must_not)}</strong><br>MUST NOT</div>\n'
        f'  <div class="metric"><strong>{len(report.must)}</strong><br>MUST</div>\n'
        f'  <div class="metric"><strong>{len(report.matrix_action_ids)}</strong><br>Matrix actions</div>\n'
        "  <dl>\n"
        f"    <dt>task_id</dt><dd><code>{task_id}</code></dd>\n"
        f"    <dt>review_range</dt><dd><code>{review_range}</code></dd>\n"
        f"    <dt>project_root</dt><dd><code>{project_root}</code></dd>\n"
        f"    <dt>generated_at</dt><dd><code>{generated_at}</code></dd>\n"
        f"    <dt>matrix</dt><dd><code>{matrix_state}</code></dd>\n"
        "    <dt>closeout</dt><dd><code>needs-user-confirmation</code></dd>\n"
        "  </dl>\n"
        '  <p><a href="report.md">打开 Markdown 主报告</a></p>\n'
        "</body>\n"
        "</html>\n"
    )


def _write_summary_html(output_dir: Path, report: ReplayReport) -> None:
    (output_dir / "summary.html").write_text(
        _render_summary_html(report),
        encoding="utf-8",
    )


def run(project_root: Path, output_dir: Path, task_id: str | None, review_range: str | None) -> ReplayReport:
    project_root = project_root.resolve()
    output_dir = _validated_output_dir(project_root, output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    must_not, must = _scan_rules(project_root)
    matrix_state, matrix_path, action_ids = _scan_matrix(project_root)
    report = ReplayReport(
        task_id=task_id,
        review_range=review_range,
        project_root=str(project_root),
        generated_at=_dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        must_not=must_not,
        must=must,
        matrix_state=matrix_state,
        matrix_path=matrix_path,
        matrix_action_ids=action_ids,
    )
    _write_evidence(output_dir, report, project_root)
    _write_report_json(output_dir, report)
    _write_report_md(output_dir, report)
    _write_summary_html(output_dir, report)
    return report


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--task-id", type=str, default=None)
    parser.add_argument("--review-range", type=str, default=None)
    args = parser.parse_args(argv)

    if not (args.project_root / ".trellis" / "spec").exists():
        print(
            json.dumps({"ok": False, "error": "no .trellis/spec directory under project root"}),
            file=sys.stderr,
        )
        return 2
    try:
        report = run(args.project_root, args.output_dir, args.task_id, args.review_range)
    except (ReplayError, OSError) as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    print(
        json.dumps(
            {
                "ok": True,
                "output_dir": str(args.output_dir.resolve()),
                "must_not": len(report.must_not),
                "must": len(report.must),
                "matrix_state": report.matrix_state,
                "matrix_actions": len(report.matrix_action_ids),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
