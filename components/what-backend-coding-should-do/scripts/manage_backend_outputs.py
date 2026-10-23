#!/usr/bin/env python3
"""安全初始化并校验项目级后端 Markdown 输出。"""

from __future__ import annotations

import sys as _cli_sys
from pathlib import Path as _CliPath

_CLI_SCRIPTS = str(_CliPath(__file__).resolve().parents[3] / "scripts")
if _CLI_SCRIPTS not in _cli_sys.path:
    _cli_sys.path.append(_CLI_SCRIPTS)
from cli_common import configure_utf8_console  # noqa: E402  P5-1 shared UTF-8 console

import argparse
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable, Sequence


COMPONENT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_ROOT = COMPONENT_ROOT / "templates" / "outputs"

REQUIRED_RELATIVE_FILES = (
    "outputs/backend/README.md",
    "outputs/backend/00_input/bp-baseline-reference.md",
    "outputs/backend/00_input/accepted-delta-register.md",
    "outputs/backend/10_planned/00-lifecycle.md",
    "outputs/backend/10_planned/01-architecture-decision.md",
    "outputs/backend/10_planned/02-technology-baseline.md",
    "outputs/backend/10_planned/03-system-deployment-topology.md",
    "outputs/backend/10_planned/04-technical-assessment.md",
    "outputs/backend/10_planned/05-domain-state-plan.md",
    "outputs/backend/10_planned/06-api-contract-plan.md",
    "outputs/backend/10_planned/07-database-schema-plan.md",
    "outputs/backend/10_planned/08-transaction-concurrency-plan.md",
    "outputs/backend/10_planned/09-cache-integration-plan.md",
    "outputs/backend/10_planned/10-security-permission-plan.md",
    "outputs/backend/10_planned/11-runtime-observability-plan.md",
    "outputs/backend/10_planned/12-test-acceptance-plan.md",
    "outputs/backend/10_planned/13-release-rollback-plan.md",
    "outputs/backend/10_planned/14-implementation-slice-register.md",
    "outputs/backend/10_planned/15-backend-decision-log.md",
    "outputs/backend/10_planned/16-api-change-register.md",
    "outputs/backend/10_planned/17-database-migration-register.md",
    "outputs/backend/10_planned/18-deviation-and-exception-register.md",
    "outputs/backend/20_verified/00-verification-snapshot.md",
    "outputs/backend/20_verified/01-architecture-implementation-map.md",
    "outputs/backend/20_verified/02-code-anatomy.md",
    "outputs/backend/20_verified/03-api-implementation-map.md",
    "outputs/backend/20_verified/04-database-implementation-map.md",
    "outputs/backend/20_verified/05-runtime-deployment-map.md",
    "outputs/backend/20_verified/06-test-evidence.md",
    "outputs/backend/20_verified/07-drift-register.md",
    "outputs/backend/20_verified/receipts/receipt-template.md",
    "outputs/handoffs/backend-to-bp/BACKEND-TO-BP.md",
    "outputs/handoffs/backend-to-test/BACKEND-TO-TEST.md",
)

ALLOWED_PREFIXES = (
    "outputs/backend/",
    "outputs/handoffs/backend-to-bp/",
    "outputs/handoffs/backend-to-test/",
)
MANAGED_SCAN_ROOTS = (
    "outputs/backend",
    "outputs/handoffs/backend-to-bp",
    "outputs/handoffs/backend-to-test",
)

ASCII_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
STATUS_RE = re.compile(r"^- 状态：([A-Za-z_-]+)\s*$", re.MULTILINE)
WINDOWS_ABSOLUTE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/][^\\/\s]+)"
)
PARENT_PATH_RE = re.compile(r"(?<![A-Za-z0-9_.-])\.\.[\\/]")
VERIFIED_CLAIM_RE = re.compile(r"已实现|已验证|实现完成|测试已通过|部署已完成")
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class OutputPolicyError(ValueError):
    """输出路径或节点违反组件安全策略。"""


@dataclass(frozen=True)
class InitEntry:
    relative_path: str
    action: str
    detail: str = ""


def _relative_parts(value: str | os.PathLike[str]) -> tuple[str, ...]:
    raw = os.fspath(value)
    if not raw:
        raise OutputPolicyError("受管输出路径不能为空")
    if PurePosixPath(raw).is_absolute() or PureWindowsPath(raw).is_absolute():
        raise OutputPolicyError(f"拒绝绝对受管输出路径：{raw}")
    parts = tuple(part for part in re.split(r"[\\/]+", raw) if part not in ("", "."))
    if not parts or ".." in parts:
        raise OutputPolicyError(f"拒绝包含 .. 的受管输出路径：{raw}")
    return parts


def _is_linklike(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(
        attributes & FILE_ATTRIBUTE_REPARSE_POINT
    )


def _assert_no_link_nodes(project_root: Path, parts: Iterable[str]) -> None:
    current = project_root
    if _is_linklike(current):
        raise OutputPolicyError(f"项目根不能是链接或 reparse point：{current}")
    for part in parts:
        current = current / part
        if _is_linklike(current):
            raise OutputPolicyError(f"拒绝链接或 junction 节点：{current}")


def _is_allowed_relative(relative_path: str) -> bool:
    return relative_path.startswith(ALLOWED_PREFIXES)


def _is_allowed_node(relative_path: str, *, is_directory: bool) -> bool:
    if not is_directory:
        return _is_allowed_relative(relative_path)
    marker = relative_path.rstrip("/") + "/"
    return any(
        marker.startswith(prefix) or prefix.startswith(marker)
        for prefix in ALLOWED_PREFIXES
    )


def resolve_project_root(value: str | os.PathLike[str]) -> Path:
    raw = Path(value)
    if not raw.exists():
        raise OutputPolicyError(f"项目根不存在：{raw}")
    if not raw.is_dir():
        raise OutputPolicyError(f"项目根不是目录：{raw}")
    if _is_linklike(raw):
        raise OutputPolicyError(f"项目根不能是链接或 reparse point：{raw}")
    return raw.resolve(strict=True)


def safe_output_path(
    project_root: str | os.PathLike[str],
    relative_path: str | os.PathLike[str],
) -> Path:
    """解析固定受管输出路径，并拒绝绝对路径、..、越界和链接节点。"""

    root = resolve_project_root(project_root)
    parts = _relative_parts(relative_path)
    canonical_relative = "/".join(parts)
    if not _is_allowed_relative(canonical_relative):
        raise OutputPolicyError(f"受管路径不在后端输出写集：{canonical_relative}")

    _assert_no_link_nodes(root, parts)
    candidate = root.joinpath(*parts)
    try:
        candidate.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise OutputPolicyError(f"受管路径逃逸项目根：{canonical_relative}") from exc
    return candidate


def _template_manifest() -> dict[str, Path]:
    if not TEMPLATE_ROOT.is_dir() or _is_linklike(TEMPLATE_ROOT):
        raise OutputPolicyError(f"模板根缺失或不可信：{TEMPLATE_ROOT}")

    manifest: dict[str, Path] = {}
    for path in sorted(TEMPLATE_ROOT.rglob("*")):
        if _is_linklike(path):
            raise OutputPolicyError(f"模板内禁止链接或 junction：{path}")
        if not path.is_file():
            continue
        relative = "outputs/" + path.relative_to(TEMPLATE_ROOT).as_posix()
        if not _is_allowed_relative(relative):
            raise OutputPolicyError(f"模板路径越出受管写集：{relative}")
        manifest[relative] = path

    required = set(REQUIRED_RELATIVE_FILES)
    actual = set(manifest)
    missing = sorted(required - actual)
    unexpected = sorted(actual - required)
    if missing or unexpected:
        details = []
        if missing:
            details.append("缺少模板：" + "、".join(missing))
        if unexpected:
            details.append("未登记模板：" + "、".join(unexpected))
        raise OutputPolicyError("；".join(details))
    return manifest


def _decode_markdown(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        raise OutputPolicyError(f"Markdown 不得包含 UTF-8 BOM：{path}")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise OutputPolicyError(f"Markdown 不是有效 UTF-8：{path}") from exc


def _has_chinese_body(text: str) -> bool:
    return len(CJK_RE.findall(text)) >= 4


def _validate_template_body(relative: str, path: Path) -> None:
    if not all(ASCII_NAME_RE.fullmatch(part) for part in relative.split("/")):
        raise OutputPolicyError(f"模板目录或文件名必须为英文 ASCII：{relative}")
    text = _decode_markdown(path)
    if not _has_chinese_body(text):
        raise OutputPolicyError(f"模板缺少中文正文或中文占位：{relative}")
    if "待填写" not in text:
        raise OutputPolicyError(f"模板缺少中文“待填写”占位：{relative}")


def build_init_plan(
    project_root: str | os.PathLike[str], *, preserve_existing: bool = False
) -> list[InitEntry]:
    """Plan template initialization.

    ``preserve_existing`` (P2-7, PM-BE-02): an existing file whose content
    differs from the template is the project's filled-in fact source, so it is
    marked ``preserve`` (never overwritten, never a conflict).  Only missing
    files are created.  A non-file target is still a conflict.
    """
    root = resolve_project_root(project_root)
    manifest = _template_manifest()
    plan: list[InitEntry] = []
    for relative, template in manifest.items():
        _validate_template_body(relative, template)
        target = safe_output_path(root, relative)
        if not target.exists():
            plan.append(InitEntry(relative, "create"))
        elif not target.is_file():
            plan.append(InitEntry(relative, "conflict", "目标不是普通文件"))
        elif target.read_bytes() == template.read_bytes():
            plan.append(InitEntry(relative, "current"))
        elif preserve_existing:
            plan.append(InitEntry(relative, "preserve", "已有项目内容，保留不覆盖"))
        else:
            plan.append(InitEntry(relative, "conflict", "已有不同内容，拒绝覆盖"))
    return plan


def initialize_outputs(
    project_root: str | os.PathLike[str], *, confirm: bool = False
) -> list[InitEntry]:
    root = resolve_project_root(project_root)
    plan = build_init_plan(root)
    conflicts = [entry for entry in plan if entry.action == "conflict"]
    if conflicts or not confirm:
        return plan

    manifest = _template_manifest()
    for entry in plan:
        if entry.action != "create":
            continue
        target = safe_output_path(root, entry.relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        _assert_no_link_nodes(root, _relative_parts(entry.relative_path)[:-1])
        try:
            with target.open("xb") as stream:
                stream.write(manifest[entry.relative_path].read_bytes())
        except FileExistsError as exc:
            raise OutputPolicyError(
                f"写入期间目标被创建，拒绝覆盖：{entry.relative_path}"
            ) from exc
    return plan


def _managed_walk(root: Path) -> Iterable[Path]:
    for relative_root in MANAGED_SCAN_ROOTS:
        managed_root = root.joinpath(*relative_root.split("/"))
        if not managed_root.exists():
            continue
        yield managed_root
        if _is_linklike(managed_root) or not managed_root.is_dir():
            continue
        for current, directory_names, file_names in os.walk(
            managed_root, followlinks=False
        ):
            current_path = Path(current)
            for name in list(directory_names):
                child = current_path / name
                yield child
                if _is_linklike(child):
                    directory_names.remove(name)
            for name in file_names:
                yield current_path / name


def _allowed_statuses(relative: str) -> frozenset[str]:
    if relative == "outputs/backend/README.md":
        return frozenset({"initialized"})
    if relative.startswith("outputs/backend/00_input/"):
        return frozenset({"referenced"})
    if relative.startswith("outputs/backend/10_planned/"):
        return frozenset({"planned"})
    if relative.startswith("outputs/backend/20_verified/"):
        return frozenset({"unverified", "verified"})
    if relative.startswith("outputs/handoffs/"):
        return frozenset({"draft"})
    return frozenset()


def validate_outputs(project_root: str | os.PathLike[str]) -> list[str]:
    root = resolve_project_root(project_root)
    issues: list[str] = []

    try:
        _template_manifest()
    except OutputPolicyError as exc:
        issues.append(f"组件模板无效：{exc}")

    for relative in REQUIRED_RELATIVE_FILES:
        try:
            target = safe_output_path(root, relative)
        except OutputPolicyError as exc:
            issues.append(str(exc))
            continue
        if not target.exists():
            issues.append(f"缺少必需文档：{relative}")
        elif not target.is_file():
            issues.append(f"必需文档不是普通文件：{relative}")

    for path in _managed_walk(root):
        relative = path.relative_to(root).as_posix()
        if _is_linklike(path):
            issues.append(f"受管输出中禁止链接或 junction：{relative}")
            continue
        if not _is_allowed_node(relative, is_directory=path.is_dir()):
            issues.append(f"outputs 含未授权路径：{relative}")
            continue
        if not all(ASCII_NAME_RE.fullmatch(part) for part in relative.split("/")):
            issues.append(f"目录或文件名必须为英文 ASCII：{relative}")
        if path.is_dir():
            continue
        if path.suffix.lower() != ".md":
            issues.append(f"受管输出只允许 Markdown 文档：{relative}")
            continue
        try:
            text = _decode_markdown(path)
        except OutputPolicyError as exc:
            issues.append(str(exc))
            continue
        if not _has_chinese_body(text):
            issues.append(f"Markdown 缺少中文正文或中文占位：{relative}")

        allowed = _allowed_statuses(relative)
        statuses = STATUS_RE.findall(text)
        if allowed and (len(statuses) != 1 or statuses[0] not in allowed):
            found = "、".join(statuses) if statuses else "缺失"
            issues.append(
                f"状态边界错误：{relative} 允许 {sorted(allowed)}，实际为 {found}"
            )
        status = statuses[0] if len(statuses) == 1 else None
        if relative.startswith("outputs/backend/10_planned/") and "状态：verified" in text:
            issues.append(f"planned 文档不得声明 verified：{relative}")
        if (
            relative.startswith("outputs/backend/10_planned/")
            and VERIFIED_CLAIM_RE.search(text)
        ):
            issues.append(f"planned 文档含已实现/已验证事实声明：{relative}")
        if relative.startswith("outputs/backend/20_verified/"):
            if "状态：planned" in text:
                issues.append(f"verified 文档不得声明 planned：{relative}")
            if status == "verified" and "待填写" in text:
                issues.append(f"verified 文档仍含待填写占位：{relative}")
            if status == "verified" and not any(
                marker in text for marker in ("证据", "SHA-256", "项目相对")
            ):
                issues.append(f"verified 文档缺少可复核证据占位：{relative}")
        if WINDOWS_ABSOLUTE_PATH_RE.search(text):
            issues.append(f"文档含机器绝对路径：{relative}")
        if PARENT_PATH_RE.search(text):
            issues.append(f"文档含父目录逃逸坐标：{relative}")

    return sorted(set(issues))


def _print_init_plan(plan: Sequence[InitEntry], *, confirm: bool) -> None:
    mode = "confirm" if confirm else "dry-run"
    for entry in plan:
        suffix = f"（{entry.detail}）" if entry.detail else ""
        print(f"[{mode}] {entry.action}: {entry.relative_path}{suffix}")
    counts = {
        action: sum(entry.action == action for entry in plan)
        for action in ("create", "current", "conflict")
    }
    print(
        f"[{mode}] 汇总：create={counts['create']} "
        f"current={counts['current']} conflict={counts['conflict']}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", default=".", help="消费项目根目录")
    parser.add_argument(
        "--confirm",
        action="store_true",
        dest="global_confirm",
        help="仅对 init 生效；显式允许创建缺失文件",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="预览或初始化固定输出模板")
    init_parser.add_argument("--project-root", dest="sub_project_root")
    init_parser.add_argument("--confirm", action="store_true", dest="sub_confirm")

    validate_parser = subparsers.add_parser("validate", help="只读校验后端输出")
    validate_parser.add_argument("--project-root", dest="sub_project_root")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    configure_utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    project_root = args.sub_project_root or args.project_root
    confirm = bool(args.global_confirm or getattr(args, "sub_confirm", False))

    if args.command == "validate" and confirm:
        parser.error("validate 是只读命令，不接受 --confirm")

    try:
        if args.command == "init":
            plan = initialize_outputs(project_root, confirm=confirm)
            _print_init_plan(plan, confirm=confirm)
            return 2 if any(entry.action == "conflict" for entry in plan) else 0

        issues = validate_outputs(project_root)
        if issues:
            for issue in issues:
                print(f"[invalid] {issue}", file=sys.stderr)
            print(f"[invalid] 共 {len(issues)} 个问题", file=sys.stderr)
            return 1
        print("[valid] 后端输出目录通过校验")
        return 0
    except OutputPolicyError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
