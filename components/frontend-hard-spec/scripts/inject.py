#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install universal frontend specs and curate native Trellis task context.

Self-contained: locates its own bundled assets/ via __file__, so it works regardless
of cwd. Stdlib-only. Safe by default (--dry-run); writes only under
.trellis/spec/frontend/, the legacy compatibility catalog, and explicitly selected
Trellis task implement/check JSONL files through Trellis' native task.py command.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _protocol_frontmatter import parse_protocol_frontmatter, strip_frontmatter  # noqa: E402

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
TABLE_NUM_RE = re.compile(r"^\d{1,3}$")
TABLE_PRIO_RE = re.compile(r"^P[012]$")
DOCID_RE = re.compile(r"^[A-Za-z][\w-]*:[\w-]+$")
PROTOCOL_FILE_RE = re.compile(r"^(?P<number>\d{2,3})-[a-z0-9-]+-protocol\.md$")
REQUIRED_SECTIONS = [
    "Scope",
    "Non-Scope",
    "Terms",
    "MUST",
    "MUST NOT",
    "SHOULD",
    "Contract",
    "Checklist",
    "Examples",
    "Anti-patterns",
    "Ownership",
    "Change Policy",
]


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


def parse_protocol_map(index_text: str):
    """Return and validate doc-id metadata parsed from the protocol map."""
    docmap = {}
    numbers = set()
    filenames = set()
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
            if docid in docmap:
                raise SystemExit(f"[frontend-hard-spec] index 存在重复文档 ID: {docid}")
            if num in numbers:
                raise SystemExit(f"[frontend-hard-spec] index 存在重复编号: {num}")
            if fname in filenames:
                raise SystemExit(f"[frontend-hard-spec] index 存在重复文件名: {fname}")
            numbers.add(num)
            filenames.add(fname)
            docmap[docid] = {"filename": fname, "reason": resp, "priority": prio, "number": num}
    if not docmap:
        raise SystemExit("[frontend-hard-spec] index 未解析出任何协议地图条目。")
    return docmap


def parse_baseline_ids(index_text: str):
    """Return ordered semantic IDs from the default-baseline code block."""

    passed_heading = False
    in_block = False
    ids = []
    for line in index_text.splitlines():
        if line.strip() == f"## {BASELINE_HEADING}":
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

    if not ids:
        raise SystemExit("[frontend-hard-spec] 未能从 index.md 解析默认注入基线，拒绝继续。")
    return ids


def parse_universal_index(index_text: str):
    """Return ordered ``(filename, reason)`` rows for the default baseline."""
    docmap = parse_protocol_map(index_text)
    rows = []
    for did in parse_baseline_ids(index_text):
        if did == "universal:index":
            rows.append(("index.md", "通用前端协议总入口/索引"))
            continue
        if did not in docmap:
            raise SystemExit(f"[frontend-hard-spec] 默认基线引用未知文档 ID: {did}")
        meta = docmap[did]
        rows.append((meta["filename"], f"{did} — {meta['reason']}"))
    return rows


def iter_assets():
    if not ASSETS_DIR.is_dir():
        raise SystemExit(f"[frontend-hard-spec] 找不到内置资产目录: {ASSETS_DIR}")
    files = sorted(p for p in ASSETS_DIR.iterdir() if p.is_file() and p.suffix == ".md")
    if not files:
        raise SystemExit(f"[frontend-hard-spec] 内置资产目录为空: {ASSETS_DIR}")
    return files


def iter_meta_assets():
    """Return the meta/*.md elaboration files (Not part of the protocol map)."""
    meta_dir = ASSETS_DIR / "meta"
    if not meta_dir.is_dir():
        return []
    return sorted(p for p in meta_dir.iterdir() if p.is_file() and p.suffix == ".md")


def validate_catalog(assets, index_text: str):
    """Fail closed when index, files, encoding, or protocol structure drift."""
    docmap = parse_protocol_map(index_text)
    actual = {path.name for path in assets if path.name != "index.md"}
    expected = {meta["filename"] for meta in docmap.values()}
    invalid_names = sorted(name for name in actual if not PROTOCOL_FILE_RE.match(name))
    if invalid_names:
        raise SystemExit(f"[frontend-hard-spec] 非法协议文件名: {invalid_names}")
    if actual != expected:
        missing = sorted(expected - actual)
        orphaned = sorted(actual - expected)
        raise SystemExit(
            f"[frontend-hard-spec] index 与协议文件不一致；缺失={missing}，孤儿={orphaned}"
        )
    for path in assets:
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw or not raw.endswith(b"\n"):
            raise SystemExit(f"[frontend-hard-spec] 文件必须为 UTF-8 无 BOM、LF 且以换行结束: {path.name}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SystemExit(f"[frontend-hard-spec] 非 UTF-8 文件: {path.name}: {exc}") from exc
        if path.name == "index.md":
            continue
        block, body = strip_frontmatter(text)
        if block is None:
            raise SystemExit(f"[frontend-hard-spec] 协议缺少 YAML frontmatter: {path.name}")
        parsed = parse_protocol_frontmatter(block)
        if parsed is None:
            raise SystemExit(f"[frontend-hard-spec] frontmatter 解析失败: {path.name}")
        for key in ("id", "priority", "must", "must_not", "scope_hint"):
            if key not in parsed:
                raise SystemExit(f"[frontend-hard-spec] frontmatter 缺少字段 {key}: {path.name}")
        if not re.match(r"^master:[a-z0-9-]+-protocol$", str(parsed["id"])):
            raise SystemExit(f"[frontend-hard-spec] frontmatter id 非法: {path.name}: {parsed['id']}")
        if str(parsed["priority"]) not in ("P0", "P1", "P2"):
            raise SystemExit(f"[frontend-hard-spec] frontmatter priority 非法: {path.name}")
        sections = [line[3:].strip() for line in body.splitlines() if line.startswith("## ")]
        if sections != REQUIRED_SECTIONS:
            raise SystemExit(
                f"[frontend-hard-spec] 协议章节不完整或顺序错误: {path.name}: {sections}"
            )
    parse_universal_index(index_text)
    return docmap


def curate_task_context(root: Path, task_dir: str, requested_ids, confirm: bool, context_mode: str):
    """Add baseline and task-matched specs via native Trellis ``task.py add-context``."""
    assets = iter_assets()
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    docmap = validate_catalog(assets, index_text)
    baseline_ids = parse_baseline_ids(index_text)
    selected_ids = []
    for did in [*baseline_ids, *requested_ids]:
        if did != "universal:index" and did not in docmap:
            raise SystemExit(f"[frontend-hard-spec] 未知协议 ID: {did}")
        if did not in selected_ids:
            selected_ids.append(did)

    task_script = root / ".trellis" / "scripts" / "task.py"
    if not task_script.is_file():
        raise SystemExit(f"[frontend-hard-spec] 未找到 Trellis 原生 task.py: {task_script}")
    modes = ["implement", "check"] if context_mode == "both" else [context_mode]
    plan = []
    for did in selected_ids:
        filename = "index.md" if did == "universal:index" else docmap[did]["filename"]
        installed = root / FRONTEND_TARGET / filename
        if not installed.is_file():
            raise SystemExit(f"[frontend-hard-spec] 规范尚未安装或缺失: {installed}")
        relative = (FRONTEND_TARGET / filename).as_posix()
        reason_kind = "default baseline" if did in baseline_ids else "task match"
        for mode in modes:
            plan.append({"mode": mode, "id": did, "path": relative, "reason": f"frontend-hard-spec {reason_kind}: {did}"})

    print(json.dumps({"task_dir": task_dir, "dry_run": not confirm, "entries": plan}, ensure_ascii=False, indent=2))
    if not confirm:
        print("[frontend-hard-spec] DRY-RUN：未修改 Trellis task context。")
        return

    for entry in plan:
        command = [
            sys.executable,
            str(task_script),
            "add-context",
            task_dir,
            entry["mode"],
            entry["path"],
            entry["reason"],
        ]
        completed = subprocess.run(command, cwd=root, text=True, capture_output=True, encoding="utf-8")
        if completed.returncode != 0:
            raise SystemExit(
                f"[frontend-hard-spec] Trellis add-context 失败: {completed.stderr or completed.stdout}"
            )
    validated = subprocess.run(
        [sys.executable, str(task_script), "validate", task_dir],
        cwd=root,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if validated.returncode != 0:
        raise SystemExit(f"[frontend-hard-spec] Trellis context 校验失败: {validated.stderr or validated.stdout}")
    print(validated.stdout.rstrip())


def plan_manifest(manifest_path: Path, baseline_rows):
    """Plan additions to the legacy/custom-hook compatibility catalog."""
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
            f = obj.get("file") or obj.get("path")
            if isinstance(f, str):
                existing_files.add(f.replace("\\", "/"))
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
    ap.add_argument("--curate-task", help="不安装；为指定 Trellis task 编排 implement/check 上下文")
    ap.add_argument(
        "--protocol",
        action="append",
        default=[],
        help="任务命中的额外 semantic ID；可重复，默认基线始终自动加入",
    )
    ap.add_argument(
        "--context-mode",
        choices=("implement", "check", "both"),
        default="both",
        help="编排到 implement、check 或两者（默认 both）",
    )
    args = ap.parse_args()

    write = args.confirm

    root = find_project_root(args.project_root)
    safety_check_root(root)

    if args.curate_task:
        curate_task_context(root, args.curate_task, args.protocol, write, args.context_mode)
        return

    assets = iter_assets()
    index_text = (ASSETS_DIR / "index.md").read_text(encoding="utf-8")
    validate_catalog(assets, index_text)
    baseline = parse_universal_index(index_text)

    fe_target = root / FRONTEND_TARGET
    manifest = root / MANIFEST_PATH

    existing_lines, to_add = plan_manifest(manifest, baseline)

    print(f"[frontend-hard-spec] 项目根: {root}")
    print(f"[frontend-hard-spec] 内置 universal 文件: {len(assets)} 个")
    meta_assets = iter_meta_assets()
    print(f"[frontend-hard-spec] 内置 meta 文件: {len(meta_assets)} 个 -> {[m.name for m in meta_assets]}")
    print(f"[frontend-hard-spec] 目标目录: {fe_target}")
    print(f"[frontend-hard-spec] 解析的默认基线 ({len(baseline)}): {[f for f, _ in baseline]}")
    print(f"[frontend-hard-spec] legacy/custom-hook compatibility catalog: {manifest}")
    print(f"[frontend-hard-spec]   既有行 {len(existing_lines)}；待追加兼容基线行 {len(to_add)}")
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

    meta_assets = iter_meta_assets()
    if meta_assets:
        meta_target = fe_target / "meta"
        meta_target.mkdir(parents=True, exist_ok=True)
        for m in meta_assets:
            shutil.copy2(m, meta_target / m.name)
        print(f"[frontend-hard-spec] 已复制 {len(meta_assets)} 个 meta 文件到 {meta_target}")

    new_lines = list(existing_lines)
    for f, r in to_add:
        obj = {"file": f}
        if r:
            obj["reason"] = r
        new_lines.append(json.dumps(obj, ensure_ascii=False))
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    print(f"[frontend-hard-spec] 兼容 catalog 已更新：追加 {len(to_add)} 行，总计 {len(new_lines)} 行。")


if __name__ == "__main__":
    main()
