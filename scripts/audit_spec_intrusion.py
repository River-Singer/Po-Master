#!/usr/bin/env python3
"""Audit .trellis/spec/** for AI-injected non-spec content.

Two-tier detection per GUIDES-GOVERNANCE.md §3 forbidden content list:
- Hard-fail: certain violations that block closeout (secrets, full test logs,
  build metrics, full commit diffs, long hash strings).
- Warning: probable violations that the main agent must confirm (session-like
  context, timestamp lines, dialog turns, universal-baseline pollution).

Detection patterns are hard-coded per task C decision (MVP). Extending the
pattern set requires a code change plus a structure migration; there is no
external config file.

CLI:
  python scripts/audit_spec_intrusion.py --project-root <path> [--json]
                                          [--component-owner <what-frontend|what-backend>]

Exit codes:
  0 - no findings
  1 - warnings only (main agent should confirm)
  2 - hard-fail findings (closeout blocker)
"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[1] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable


SCANNED_SUFFIXES = {".md", ".txt", ".yaml", ".yml", ".json"}

# Cap findings per (file, pattern) to avoid spamming when a file contains many
# similar matches.  Keeps the report actionable; the count is still recorded in
# the summary.
MAX_FINDINGS_PER_FILE_PER_PATTERN = 3

# Excerpt display limit (per finding).  Longer matches are truncated with
# ellipsis on both sides to avoid leaking full secrets into the report.
EXCERPT_LIMIT = 80


# ---------------------------------------------------------------------------
# Hard-fail patterns.  Each violation type resolves to a callable that yields
# (line_number, excerpt) tuples for a given file's lines.  Callables allow
# multi-line detectors (test log blocks, commit diffs) to look at neighbouring
# lines.
# ---------------------------------------------------------------------------

SECRET_KEY_TOKEN = re.compile(
    r"""(?ix)                                # case-insensitive, verbose
    \b(
        AKIA[0-9A-Z]{16}                      # AWS access key literal
        |aws_secret(?:_access_key)?           # AWS secret keyword
        |api[_\-]?key                         # API key keyword
        |secret_key                           # generic secret_key
        |passwd
        |password
        |token
    )\b
    \s*[:=]\s*                                # separator
    ["'`]?                                    # optional quote
    ([^\s"'`<>{}\[\]]{8,})                    # >=8 non-space, non-quote, non-placeholder value chars
    """,
)

# Reject placeholder-like values so we don't fire on doc examples.
_PLACEHOLDER_HINTS = (
    "<",
    ">",
    "example",
    "your-",
    "your_",
    "changeme",
    "placeholder",
    "xxxxxxxx",
    "********",
    "REPLACE",
    "TODO",
    "TBD",
    "None",
)

JWT_TOKEN = re.compile(
    r"\beyJ[A-Za-z0-9_\-]{6,}\.eyJ[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\b"
)

TEST_LOG_LINE = re.compile(
    r"""^\s*(?:
        \[?(?:PASS|FAIL|ERROR|WARN|DEBUG|INFO)\]?[ \t:]  # bracketed or plain log-level prefix
        |=====[= ]*.+[= ]*=====                          # pytest header/footer
    )""",
    re.VERBOSE,
)
TEST_LOG_MIN_STREAK = 5

BUILD_METRIC = re.compile(
    r"""(?ix)\b(
        (?:bundle|build|artifact)\s+size\s*[:=]?\s*\d+
        |coverage\s*[:=]?\s*\d+(?:\.\d+)?\s*%
        |artifact\s+hash\s*[:=]?\s*[a-f0-9]{16,}
    )""",
)

DIFF_MARKER = re.compile(r"^(diff --git\b|index [0-9a-f]{7,}\.\.[0-9a-f]{7,}|@@ .+ @@)")
DIFF_MIN_STREAK = 3

# Standalone hash strings.  We ignore lines that look like Source-Digest,
# Body-SHA256, or frontmatter fingerprints; the check is aimed at large-block
# hash dumps injected mid-body.
LONG_HASH = re.compile(r"\b[0-9a-f]{32,}\b")
_HASH_ALLOW_HINT = re.compile(
    r"""(?ix)\b(
        sha256
        |sha-256
        |sha1
        |md5
        |source[_-]?digest
        |body[_-]?sha256
        |tree[_-]?sha256
        |canonical[_-]?tree[_-]?sha256
        |content[_-]?hash
        |source[_-]?revision
        |provider[_-]?sha256
        |(?:canonical\s+)?tree\s+hash
        |blob
        |commit
        |integrity
        |etag
        |digest
        |fingerprint
        |semantic[_-]?hash
    )\b""",
)


# ---------------------------------------------------------------------------
# Warning patterns
# ---------------------------------------------------------------------------

SESSION_CONTEXT = re.compile(
    r"(Session-\d+|Turn-\d+|<system-reminder>|user_message|assistant_message)"
)

TIMESTAMP_LINE = re.compile(r"^\s*\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")

DIALOG_TURN = re.compile(r"^\s*(User|Assistant|Human|AI|Claude)\s*:\s+\S")

# ---------------------------------------------------------------------------
# Content-guard patterns (spec-content-guard mode)
# Scans .trellis/spec/frontend/**, .trellis/spec/backend/**, and
# .trellis/spec/guides/** for session/version/path/personal/TODO pollution.
# ---------------------------------------------------------------------------

CONTENT_GUARD_SESSION_LOG = re.compile(
    r"(?:\b(?:Session-\d+|Turn-\d+|user_message|assistant_message|log-20\d{2})\b"
    r"|<system-reminder>|本次对话|上轮讨论)",
    re.IGNORECASE,
)
CONTENT_GUARD_PERSONAL = re.compile(
    r"\bSerperior\b|由[^，。\n]{1,32}提出|经[^，。\n]{1,32}讨论", re.IGNORECASE
)
CONTENT_GUARD_TODO_FIXME = re.compile(r"\b(TODO|FIXME)\b")
CONTENT_GUARD_ABSOLUTE_PATH = re.compile(
    r"(?:\b[A-Za-z]:\\[^\s`]+|(?<![\w.])/Users/[^\s`]+|(?<![\w.])/home/[^\s`]+)"
)
CONTENT_GUARD_TRANSCRIPT_PATH = re.compile(r"\b(?:doc/)?log-20\d{2}[^\s`]*", re.IGNORECASE)
CONTENT_GUARD_VERSION = re.compile(r"\b(structure_version|v\d+)\b", re.IGNORECASE)

# Compiler-generated version markers that are intentionally embedded in spec files.
# These are not human-authored version drift; removing them would break downstream
# validators that rely on the marker to detect file format/version.
_CONTENT_GUARD_VERSION_MARKER_ALLOWLIST = {
    "POMASTER-FRONTEND-IMPLEMENTATION-BRIEF-V3",
}

CONTENT_GUARD_CATEGORIES = {
    "session_log_reference": CONTENT_GUARD_SESSION_LOG,
    "personal_attribution": CONTENT_GUARD_PERSONAL,
    "absolute_workstation_path": CONTENT_GUARD_ABSOLUTE_PATH,
    "transcript_path": CONTENT_GUARD_TRANSCRIPT_PATH,
    "todo_fixme": CONTENT_GUARD_TODO_FIXME,
    "version_marker": CONTENT_GUARD_VERSION,
}

CONTENT_GUARD_PROFILE_CATEGORIES = {
    # Project-writable normative protocols must not retain authoring-session
    # residue.  Version examples, dates and typed project-relative references
    # are intentionally allowed: they are legitimate protocol content.
    "normative_protocol": frozenset(CONTENT_GUARD_CATEGORIES),
    # Compiler-owned manuals and governance guides may cite outputs/** and
    # version history.  Only transcript/personal/absolute-host residue applies.
    "living_manual": frozenset(
        {"session_log_reference", "personal_attribution", "absolute_workstation_path", "transcript_path"}
    ),
    "governance_guide": frozenset(
        {"session_log_reference", "personal_attribution", "absolute_workstation_path", "transcript_path"}
    ),
}

# Baseline pollution: tokens that only make sense in a project guide.  We
# only fire when scanning `.trellis/spec/frontend/**` or
# `.trellis/spec/backend/**` universal baselines (never guides,
# guides or guides).
BASELINE_TENANT = re.compile(r"\btenant_[a-z0-9]{2,}\b")
BASELINE_API_ENDPOINT = re.compile(r"/api/v\d+/[a-z][a-z0-9\-]*/\d+")


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    file: str
    line: int
    pattern: str
    excerpt: str


@dataclass
class AuditReport:
    scan_scope: str
    scanned_files: int
    hard_fail: list[Finding] = field(default_factory=list)
    warning: list[Finding] = field(default_factory=list)

    @property
    def summary(self) -> dict[str, int]:
        return {
            "hard_fail_count": len(self.hard_fail),
            "warning_count": len(self.warning),
            "scanned_files": self.scanned_files,
        }


@dataclass
class ContentGuardViolation:
    file: str
    line: int
    profile: str
    category: str
    pattern: str
    excerpt: str


@dataclass
class ContentGuardReport:
    scan_scope: str
    scanned_files: int
    mode: str = "full_snapshot"
    review_range: str | None = None
    scope_errors: list[str] = field(default_factory=list)
    violations: list[ContentGuardViolation] = field(default_factory=list)

    @property
    def summary(self) -> dict[str, int]:
        return {
            "violation_count": len(self.violations),
            "scanned_files": self.scanned_files,
            "scope_error_count": len(self.scope_errors),
            "by_category": {
                category: sum(1 for v in self.violations if v.category == category)
                for category in CONTENT_GUARD_CATEGORIES
            },
        }


def _is_link_or_junction(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _sanitize_excerpt(text: str) -> str:
    stripped = text.strip()
    if len(stripped) <= EXCERPT_LIMIT:
        return stripped
    # Keep first and last chunks so both key context and secret prefix show.
    head = stripped[: EXCERPT_LIMIT // 2 - 2]
    tail = stripped[-(EXCERPT_LIMIT // 2 - 2) :]
    return f"{head}...{tail}"


def _looks_like_placeholder(value: str) -> bool:
    lowered = value.lower()
    if any(hint.lower() in lowered for hint in _PLACEHOLDER_HINTS):
        return True
    stripped = value.strip("'\"`")
    if not stripped:
        return True
    if set(stripped) <= {"*", "x", "?", ".", "-", "_"}:
        return True
    return False


def _scan_secret_line(rel_posix: str, lineno: int, line: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in SECRET_KEY_TOKEN.finditer(line):
        value = match.group(2)
        if _looks_like_placeholder(value):
            continue
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="secret_regex",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    for match in JWT_TOKEN.finditer(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="secret_regex",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    return findings


def _scan_build_metric(rel_posix: str, lineno: int, line: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in BUILD_METRIC.finditer(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="build_metric",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    return findings


def _scan_long_hash(
    rel_posix: str,
    lineno: int,
    line: str,
    context: str | None = None,
) -> list[Finding]:
    if _HASH_ALLOW_HINT.search(context or line):
        return []
    findings: list[Finding] = []
    for match in LONG_HASH.finditer(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="long_hash",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    return findings


def _scan_streaks(
    rel_posix: str,
    lines: list[str],
    pattern_re: re.Pattern[str],
    min_streak: int,
    pattern_name: str,
) -> list[Finding]:
    findings: list[Finding] = []
    streak = 0
    streak_start = -1
    for idx, line in enumerate(lines):
        if pattern_re.search(line):
            if streak == 0:
                streak_start = idx
            streak += 1
        else:
            if streak >= min_streak:
                excerpt = _sanitize_excerpt(lines[streak_start])
                findings.append(
                    Finding(
                        file=rel_posix,
                        line=streak_start + 1,
                        pattern=pattern_name,
                        excerpt=f"[streak={streak}] {excerpt}",
                    )
                )
            streak = 0
            streak_start = -1
    if streak >= min_streak and streak_start >= 0:
        excerpt = _sanitize_excerpt(lines[streak_start])
        findings.append(
            Finding(
                file=rel_posix,
                line=streak_start + 1,
                pattern=pattern_name,
                excerpt=f"[streak={streak}] {excerpt}",
            )
        )
    return findings


def _scan_warning_line(rel_posix: str, lineno: int, line: str) -> list[Finding]:
    findings: list[Finding] = []
    match = SESSION_CONTEXT.search(line)
    if match:
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="session_context",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    if TIMESTAMP_LINE.match(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="timestamp_line",
                excerpt=_sanitize_excerpt(line),
            )
        )
    if DIALOG_TURN.match(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="dialog_turn",
                excerpt=_sanitize_excerpt(line),
            )
        )
    return findings


def _scan_baseline_pollution(
    rel_posix: str, lineno: int, line: str
) -> list[Finding]:
    findings: list[Finding] = []
    for match in BASELINE_TENANT.finditer(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="baseline_pollution",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    for match in BASELINE_API_ENDPOINT.finditer(line):
        findings.append(
            Finding(
                file=rel_posix,
                line=lineno,
                pattern="baseline_pollution",
                excerpt=_sanitize_excerpt(match.group(0)),
            )
        )
    return findings


def _cap_per_pattern(findings: Iterable[Finding]) -> list[Finding]:
    counts: dict[tuple[str, str], int] = {}
    capped: list[Finding] = []
    for finding in findings:
        key = (finding.file, finding.pattern)
        counts[key] = counts.get(key, 0) + 1
        if counts[key] <= MAX_FINDINGS_PER_FILE_PER_PATTERN:
            capped.append(finding)
    return capped


def _iter_target_files(
    project_root: Path, scan_dirs: list[Path], follow_symlinks: bool = False
) -> Iterable[Path]:
    seen: set[Path] = set()
    for scan_dir in scan_dirs:
        if not scan_dir.exists():
            continue
        if _is_link_or_junction(scan_dir):
            # Refuse to descend into linked spec roots.  A symlinked spec tree
            # can only be reviewed after the operator resolves the link.
            continue
        for entry in sorted(scan_dir.rglob("*")):
            if _is_link_or_junction(entry):
                continue
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in SCANNED_SUFFIXES:
                continue
            resolved = entry.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            yield entry


def _resolve_scan_dirs(project_root: Path, component_owner: str | None) -> list[Path]:
    spec_root = project_root / ".trellis" / "spec"
    if component_owner is None:
        return [spec_root]
    if component_owner == "what-frontend":
        return [
            spec_root / "frontend",
            spec_root / "guides" / "frontend",
        ]
    if component_owner == "what-backend":
        return [
            spec_root / "backend",
            spec_root / "guides" / "backend",
        ]
    raise ValueError(
        f"unsupported component owner: {component_owner!r} "
        "(expected 'what-frontend' or 'what-backend')"
    )


def _is_universal_baseline(rel_posix: str) -> bool:
    """Return true when the file sits under a universal-baseline root that
    forbids project-specific facts (frontend/**, backend/**, but NOT
    guides or pomaster structure docs)."""
    parts = rel_posix.split("/")
    if len(parts) < 4:
        return False
    if parts[:3] != [".trellis", "spec", "frontend"] and parts[:3] != [
        ".trellis",
        "spec",
        "backend",
    ]:
        return False
    return True


def audit(project_root: Path, component_owner: str | None = None) -> AuditReport:
    project_root = project_root.resolve()
    scan_dirs = _resolve_scan_dirs(project_root, component_owner)
    scan_scope = (
        ".trellis/spec/**"
        if component_owner is None
        else " + ".join(str(p.relative_to(project_root)).replace("\\", "/") + "/**" for p in scan_dirs)
    )

    hard_fail: list[Finding] = []
    warning: list[Finding] = []
    scanned_count = 0

    for file_path in _iter_target_files(project_root, scan_dirs):
        rel_posix = file_path.relative_to(project_root).as_posix()
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            # Binary or unreadable files are skipped silently; specs must be
            # UTF-8 text and any binary lookalike is an anomaly the operator
            # should catch elsewhere.
            continue
        scanned_count += 1
        lines = text.splitlines()

        for idx, line in enumerate(lines):
            lineno = idx + 1
            hard_fail.extend(_scan_secret_line(rel_posix, lineno, line))
            hard_fail.extend(_scan_build_metric(rel_posix, lineno, line))
            hash_context = f"{lines[idx - 1]} {line}" if idx else line
            hard_fail.extend(_scan_long_hash(rel_posix, lineno, line, hash_context))
            warning.extend(_scan_warning_line(rel_posix, lineno, line))
            if _is_universal_baseline(rel_posix):
                warning.extend(_scan_baseline_pollution(rel_posix, lineno, line))

        hard_fail.extend(
            _scan_streaks(rel_posix, lines, TEST_LOG_LINE, TEST_LOG_MIN_STREAK, "test_log_block")
        )
        hard_fail.extend(
            _scan_streaks(rel_posix, lines, DIFF_MARKER, DIFF_MIN_STREAK, "commit_diff_block")
        )

    hard_fail = _cap_per_pattern(hard_fail)
    warning = _cap_per_pattern(warning)

    return AuditReport(
        scan_scope=scan_scope,
        scanned_files=scanned_count,
        hard_fail=hard_fail,
        warning=warning,
    )


def _format_yaml(report: AuditReport) -> str:
    def render_findings(findings: list[Finding]) -> str:
        if not findings:
            return " []\n"
        out = "\n"
        for finding in findings:
            excerpt = finding.excerpt.replace("\\", "\\\\").replace('"', '\\"')
            out += (
                f"  - file: {finding.file}\n"
                f"    line: {finding.line}\n"
                f"    pattern: {finding.pattern}\n"
                f"    excerpt: \"{excerpt}\"\n"
            )
        return out

    summary = report.summary
    return (
        f"scan_scope: {report.scan_scope}\n"
        f"scanned_files: {report.scanned_files}\n"
        f"hard_fail:{render_findings(report.hard_fail)}"
        f"warning:{render_findings(report.warning)}"
        f"summary:\n"
        f"  hard_fail_count: {summary['hard_fail_count']}\n"
        f"  warning_count: {summary['warning_count']}\n"
        f"  scanned_files: {summary['scanned_files']}\n"
    )


def _format_json(report: AuditReport) -> str:
    payload = {
        "scan_scope": report.scan_scope,
        "scanned_files": report.scanned_files,
        "hard_fail": [asdict(item) for item in report.hard_fail],
        "warning": [asdict(item) for item in report.warning],
        "summary": report.summary,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Content-guard implementation
# ---------------------------------------------------------------------------

def _content_guard_scan_dirs(project_root: Path) -> list[Path]:
    spec_root = project_root / ".trellis" / "spec"
    return [
        spec_root / "frontend",
        spec_root / "backend",
        spec_root / "guides",
    ]


def _scan_content_guard_line(
    rel_posix: str, lineno: int, line: str, profile: str
) -> list[ContentGuardViolation]:
    violations: list[ContentGuardViolation] = []
    enabled = CONTENT_GUARD_PROFILE_CATEGORIES[profile]
    for category, pattern in CONTENT_GUARD_CATEGORIES.items():
        if category not in enabled:
            continue
        for match in pattern.finditer(line):
            if category == "version_marker":
                # Skip matches that fall inside a compiler-generated marker.
                skip = False
                for marker in _CONTENT_GUARD_VERSION_MARKER_ALLOWLIST:
                    start = 0
                    while True:
                        idx = line.find(marker, start)
                        if idx == -1:
                            break
                        if idx <= match.start() and match.end() <= idx + len(marker):
                            skip = True
                            break
                        start = idx + 1
                    if skip:
                        break
                if skip:
                    continue
            violations.append(
                ContentGuardViolation(
                    file=rel_posix,
                    line=lineno,
                    profile=profile,
                    category=category,
                    pattern=pattern.pattern,
                    excerpt=_sanitize_excerpt(match.group(0)),
                )
            )
    return violations


def _content_guard_profile(rel_posix: str) -> str:
    if rel_posix.startswith((".trellis/spec/frontend/", ".trellis/spec/backend/")):
        return "normative_protocol"
    if rel_posix.startswith(
        (
            ".trellis/spec/guides/frontend/",
            ".trellis/spec/guides/backend/",
            ".trellis/spec/guides/product/",
        )
    ):
        return "living_manual"
    return "governance_guide"


def _active_markdown_lines(lines: list[str]) -> set[int]:
    """Return body line numbers outside frontmatter and fenced examples."""

    active: set[int] = set()
    in_frontmatter = bool(lines and lines[0].strip() == "---")
    in_fence = False
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if in_frontmatter:
            if index > 1 and stripped == "---":
                in_frontmatter = False
            continue
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            active.add(index)
    return active


def _parse_diff_lines(text: str) -> dict[str, set[int]]:
    changed: dict[str, set[int]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("+++ "):
            raw = line[4:].strip()
            current = None if raw == "/dev/null" else re.sub(r"^b/", "", raw)
            continue
        if current is None or not line.startswith("@@"):
            continue
        match = re.search(r"\+(\d+)(?:,(\d+))?", line)
        if not match:
            continue
        start = int(match.group(1))
        count = int(match.group(2) or "1")
        if count:
            changed.setdefault(current, set()).update(range(start, start + count))
    return changed


def _git_changed_lines(project_root: Path, review_range: str) -> tuple[dict[str, set[int]] | None, str | None]:
    commands = (
        (["git", "diff", "--unified=0", "--", ".trellis/spec"],
         ["git", "diff", "--cached", "--unified=0", "--", ".trellis/spec"])
        if review_range == "working-tree"
        else (["git", "diff", "--unified=0", review_range, "--", ".trellis/spec"],)
    )
    changed: dict[str, set[int]] = {}
    for argv in commands:
        try:
            completed = subprocess.run(
                argv,
                cwd=project_root,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"cannot inspect spec diff: {exc}"
        if completed.returncode != 0:
            detail = completed.stderr.strip().splitlines()[0] if completed.stderr.strip() else "git diff failed"
            return None, f"cannot inspect spec diff for {review_range}: {detail}"
        for path, lines in _parse_diff_lines(completed.stdout).items():
            changed.setdefault(path, set()).update(lines)
    if review_range == "working-tree":
        completed = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "--", ".trellis/spec"],
            cwd=project_root,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        if completed.returncode != 0:
            detail = completed.stderr.strip().splitlines()[0] if completed.stderr.strip() else "git ls-files failed"
            return None, f"cannot inspect untracked spec files: {detail}"
        for raw in completed.stdout.splitlines():
            relative = raw.strip().replace("\\", "/")
            target = project_root.joinpath(*Path(relative).parts)
            if target.is_file():
                try:
                    count = len(target.read_text(encoding="utf-8").splitlines())
                except (OSError, UnicodeError):
                    continue
                changed[relative] = set(range(1, count + 1))
    return changed, None


def content_guard(project_root: Path, review_range: str | None = None) -> ContentGuardReport:
    project_root = project_root.resolve()
    scan_dirs = _content_guard_scan_dirs(project_root)
    scan_scope = " + ".join(
        str(p.relative_to(project_root)).replace("\\", "/") + "/**" for p in scan_dirs
    )

    changed_lines: dict[str, set[int]] | None = None
    mode = "full_snapshot"
    scope_errors: list[str] = []
    if review_range:
        changed_lines, scope_error = _git_changed_lines(project_root, review_range)
        if changed_lines is None:
            # A full typed fallback is safer than silently skipping the guard;
            # the receipt records that diff narrowing was unavailable.
            scope_errors.append(scope_error or "spec diff scope is unavailable")
            mode = "full_snapshot_fallback"
        else:
            mode = "changed_lines"

    violations: list[ContentGuardViolation] = []
    scanned_count = 0

    for file_path in _iter_target_files(project_root, scan_dirs):
        rel_posix = file_path.relative_to(project_root).as_posix()
        if changed_lines is not None and rel_posix not in changed_lines:
            continue
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        scanned_count += 1
        lines = text.splitlines()
        active_lines = _active_markdown_lines(lines) if file_path.suffix.lower() == ".md" else set(range(1, len(lines) + 1))
        if changed_lines is not None:
            active_lines &= changed_lines.get(rel_posix, set())
        profile = _content_guard_profile(rel_posix)

        for idx, line in enumerate(lines):
            lineno = idx + 1
            if lineno in active_lines:
                violations.extend(_scan_content_guard_line(rel_posix, lineno, line, profile))

    return ContentGuardReport(
        scan_scope=scan_scope,
        scanned_files=scanned_count,
        mode=mode,
        review_range=review_range,
        scope_errors=scope_errors,
        violations=violations,
    )


def _format_content_guard_json(report: ContentGuardReport) -> str:
    payload = {
        "scan_scope": report.scan_scope,
        "scanned_files": report.scanned_files,
        "mode": report.mode,
        "review_range": report.review_range,
        "scope_errors": report.scope_errors,
        "violations": [asdict(item) for item in report.violations],
        "summary": report.summary,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _content_guard_report_path(project_root: Path) -> Path:
    return project_root / "outputs" / "audit" / "spec-content-guard-report.json"


def _exit_code(report: AuditReport) -> int:
    if report.hard_fail:
        return 2
    if report.warning:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        required=True,
        help="Project root containing .trellis/spec/**",
    )
    parser.add_argument(
        "--component-owner",
        choices=("what-frontend", "what-backend"),
        default=None,
        help="Restrict scan to the component's authority subtree.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of YAML.")
    parser.add_argument(
        "--content-guard",
        action="store_true",
        help=(
            "Run spec-content-guard mode: scan .trellis/spec/frontend/**, "
            ".trellis/spec/backend/**, and .trellis/spec/guides/** for "
            "dates, version markers, session/log references, personal "
            "attribution, non-project paths, and TODO/FIXME. Writes "
            "outputs/audit/spec-content-guard-report.json."
        ),
    )
    parser.add_argument(
        "--review-range",
        help="When used with --content-guard, narrow findings to added/changed spec lines when git can resolve the range.",
    )
    args = parser.parse_args(argv)

    if args.content_guard:
        try:
            report = content_guard(args.project_root, args.review_range)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2

        report_path = _content_guard_report_path(args.project_root)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_text = _format_content_guard_json(report)
        report_path.write_text(report_text, encoding="utf-8")

        print(report_text)
        return 1 if report.violations else 0

    try:
        report = audit(args.project_root, args.component_owner)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    if args.json:
        print(_format_json(report))
    else:
        print(_format_yaml(report), end="")
    return _exit_code(report)


if __name__ == "__main__":
    raise SystemExit(main())
