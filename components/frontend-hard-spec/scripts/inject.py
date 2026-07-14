#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""frontend-hard-spec skill: inject universal frontend specs into .trellis/spec/frontend.

Self-contained: locates its own bundled assets/ via __file__, so it works regardless
of cwd. Stdlib-only. Safe by default (--dry-run); writes only under
.trellis/spec/frontend/ and .trellis/spec/spec-manifest.jsonl.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

# Force UTF-8 stdout on Windows so Chinese output is readable (matches other hooks).
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass

# --- locations relative to this script (do NOT hardcode project paths) ---
SKILL_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_DIR / "assets" / "universal"

# --- target layout inside the project ---
FRONTEND_LAYER = "frontend"
FRONTEND_TARGET = Path(".trellis") / "spec" / FRONTEND_LAYER
MANIFEST_PATH = Path(".trellis") / "spec" / "spec-manifest.jsonl"
MANIFEST_FILE_PREFIX = f".trellis/spec/{FRONTEND_LAYER}/"

BASELINE_HEADING = "默认注入基线"
# Fallback if index.md parsing fails (matches universal v1 baseline).
FALLBACK_BASELINE = [
    "index.md",
    "01-development-checklist-protocol.md",
    "02-ai-generated-code-protocol.md",
    "03-acceptance-gate-protocol.md",
    "04-security-protocol.md",
    "06-change-governance-protocol.md",
    "08-role-responsibility-protocol.md",
    "09-module-boundary-protocol.md",
    "10-engineering-tooling-protocol.md",
]

TABLE_NUM_RE = re.compile(r"^\d{1,2}$")
TABLE_PRIO_RE = re.compile(r"^P[012]$")
DOCID_RE = re.compile(r"^[A-Za-z][\w-]*:[\w-]+$")


def eprint(*a):
    print(*a, file=sys.stderr)


def find_project_root(explicit):
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            raise SystemExit(f"[frontend-hard-spec] --project-root 不存在或不是目录: {explicit}")
        return p
    cur = Path.cwd().resolve()
    for cand in [cur, *cur.parents]:
        if (cand / ".git").exists() or (cand / ".trellis").exists():
            return cand
    return cur


def safety_check_root(path: Path):
    resolved = path.resolve()
    if resolved == resolved.parent:
        raise SystemExit("[frontend-hard-spec] 拒绝：项目根解析到文件系统根目录。")
    if path.is_symlink():
        raise SystemExit(f"[frontend-hard-spec] 拒绝：项目根是符号链接: {path}")


def parse_universal_index(index_text: str):
    """Return ordered list of (filename, reason) for the default baseline.

    Parses the protocol-map table (docid -> filename/responsibility) and the
    ``默认注入基线`` code block, then maps baseline doc-ids to filenames.
    Falls back to FALLBACK_BASELINE if parsing yields nothing.
    """
    docmap = {}
    for line in index_text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 5:
            continue
        num, prio, docid_cell, fname_cell, resp = cells[:5]
        if not (TABLE_NUM_RE.match(num) and TABLE_PRIO_RE.match(prio)):
            continue
        docid = docid_cell.strip("`").strip()
        fname = fname_cell.strip("`").strip()
        if DOCID_RE.match(docid) and fname.endswith(".md"):
            docmap[docid] = (fname, resp)

    passed_heading = False
    in_block = False
    ids = []
    for line in index_text.splitlines():
        if BASELINE_HEADING in line:
            passed_heading = True
            continue
        if not passed_heading:
            continue
        stripped = line.strip()
        if stripped.startswith("```"):
            in_block = not in_block
            continue
        if in_block:
            if DOCID_RE.match(stripped):
                ids.append(stripped)
        elif stripped.startswith("#"):
            break

    rows = []
    for did in ids:
        if did.endswith(":index"):
            rows.append(("index.md", "通用前端协议总入口/索引"))
        elif did in docmap:
            fname, resp = docmap[did]
            rows.append((fname, f"{did} — {resp}"))

    if not rows:
        eprint("[frontend-hard-spec] WARN: 未能从 index.md 解析基线，使用内置兜底基线。")
        rows = [(f, "") for f in FALLBACK_BASELINE]
    return rows


def iter_assets():
    if not ASSETS_DIR.is_dir():
        raise SystemExit(f"[frontend-hard-spec] 找不到内置资产目录: {ASSETS_DIR}")
    files = sorted(p for p in ASSETS_DIR.iterdir() if p.is_file() and p.suffix == ".md")
    if not files:
        raise SystemExit(f"[frontend-hard-spec] 内置资产目录为空: {ASSETS_DIR}")
    return files


def plan_manifest(manifest_path: Path, baseline_rows):
    """Additive only. Return (existing_lines, rows_to_add)."""
    existing_files = set()
    lines = []
    if manifest_path.exists():
        for raw in manifest_path.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s:
                continue
            lines.append(s)
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            f = obj.get("file")
            if isinstance(f, str):
                existing_files.add(f)
    to_add = []
    for fname, reason in baseline_rows:
        fpath = MANIFEST_FILE_PREFIX + fname
        if fpath in existing_files:
            continue
        existing_files.add(fpath)
        to_add.append((fpath, reason))
    return lines, to_add


def main():
    ap = argparse.ArgumentParser(prog="frontend-hard-spec")
    ap.add_argument("--project-root", default=None, help="项目根绝对路径（默认自动探测）")
    ap.add_argument("--dry-run", action="store_true", help="默认行为：只预演不写入")
    ap.add_argument("--confirm", action="store_true", help="实际写入")
    args = ap.parse_args()

    write = args.confirm

    root = find_project_root(args.project_root)
    safety_check_root(root)

    assets = iter_assets()
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    baseline = parse_universal_index(index_text)

    fe_target = root / FRONTEND_TARGET
    manifest = root / MANIFEST_PATH

    existing_lines, to_add = plan_manifest(manifest, baseline)

    print(f"[frontend-hard-spec] 项目根: {root}")
    print(f"[frontend-hard-spec] 内置 universal 文件: {len(assets)} 个")
    print(f"[frontend-hard-spec] 目标目录: {fe_target}")
    print(f"[frontend-hard-spec] 解析的默认基线 ({len(baseline)}): {[f for f, _ in baseline]}")
    print(f"[frontend-hard-spec] manifest: {manifest}")
    print(f"[frontend-hard-spec]   既有行 {len(existing_lines)}；待追加基线行 {len(to_add)}")
    for f, r in to_add:
        print(f"    + {f}  ({r})" if r else f"    + {f}")

    if not write:
        print("[frontend-hard-spec] DRY-RUN：未写入。确认后加 --confirm 执行。")
        return

    fe_target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for a in assets:
        shutil.copy2(a, fe_target / a.name)
        copied += 1
    print(f"[frontend-hard-spec] 已复制 {copied} 个文件到 {fe_target}")

    new_lines = list(existing_lines)
    for f, r in to_add:
        obj = {"file": f}
        if r:
            obj["reason"] = r
        new_lines.append(json.dumps(obj, ensure_ascii=False))
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    print(f"[frontend-hard-spec] manifest 已更新：追加 {len(to_add)} 行，总计 {len(new_lines)} 行。")


if __name__ == "__main__":
    main()
