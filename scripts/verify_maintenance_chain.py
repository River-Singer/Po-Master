#!/usr/bin/env python3
"""Verify a PoMaster maintenance event chain, optionally from a checkpoint (F15).

PRD §3.6 / S12：事件链 append-only 永不压缩（D3），随 arch-challenge 等新事件类型
增长，从 tip 全量回验到 genesis 的 IO 成本线性上涨。本脚本给链验证加一个信任锚：

- ``--write-checkpoint``：先完整回验（tip→genesis 必须全过，否则拒绝落锚），然后把
  {genesis_event_id, last_event_id, cumulative_event_count, chain_head_sha256,
  created_at, created_by} 写成
  ``outputs/audit/maintenance-checkpoints/<chain>/<N>.yaml``。这是消费项目侧的
  运维操作，不是任何事务的一部分；一条事件不删（append-only 承诺不变）。
- ``--checkpoint-dir``：增量验证。从 tip 沿 previous_event_id 走到最近 checkpoint
  锚点为止（锚点之后的每个事件逐字节验 canonical/identity/provenance/receipt），
  锚点本身以其 chain_head_sha256 复核后被信任为「建立时已全验前缀」。任何
  checkpoint 数据不符（genesis 变了 / 计数与维护状态矛盾 / 锚点哈希不符 /
  last_event_id 不在链上 / 文件损坏）都 fail-closed 降级为全量重验，并在结果中如实
  报告 checkpoint 无效的原因——绝不静默跳过。

信任边界（明示，不是漏洞）：已 checkpoint 前缀内的事件被本轮跳过逐字复核；若该段
在事后被篡改而锚点文件未动，增量模式检测不到——这正是 checkpoint 的定义换取的
成本收益。任何被篡改的可检对象（锚点哈希、计数、后缀事件、genesis 重开）都会
触发 fail-closed 全量重验或稳定错误码失败。

takeover 重开 genesis 后，旧 checkpoint 的锚点不在新链上 → 全部候选不匹配 →
自动降级全量重验并通过新链；报告注明旧 checkpoint 因 genesis 变化失效。

对外语义契约（P3-b）：锚点被判无效但降级全量重验成功的运行，exit 0/ok 反映的是
**链本身完好**；自动消费方必须读取报告里的显式降级标记——``mode:"full"`` +
``checkpoint_used:false`` + ``checkpoint_valid:false`` + ``checkpoint_invalid_reason``
——来区分「从未启用 checkpoint」与「checkpoint 被破坏但链验过」。全量模式同时
附 ``state_cross_check``（与维护状态计数/genesis 的交叉校验结果，不一致不翻
ok 但必定可见）。

本脚本不改 pomaster_transaction.py（契约锁定）；只 import 其公开原语。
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
import sys
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pomaster_transaction import (  # noqa: E402
    MaintenanceError,
    TransactionError,
    canonical,
    safe_target,
    sha256,
    verify_event_chain,
    verify_event_chain_tip,
)

CHAIN_SPECS: dict[str, dict[str, str]] = {
    "audit": {
        "state": "outputs/audit/maintenance-current-state.yaml",
        "events": "outputs/audit/maintenance-events",
        "receipts": "",
    },
    "frontend": {
        "state": "outputs/frontend/20_verified/08_current-state.yaml",
        "events": "outputs/frontend/20_verified/maintenance-events",
        "receipts": "outputs/frontend/20_verified/maintenance-events",
    },
    "backend": {
        "state": "outputs/backend/20_verified/08-current-state.yaml",
        "events": "outputs/backend/20_verified/receipts/events",
        "receipts": "",
    },
}
DEFAULT_CHECKPOINT_ROOT = "outputs/audit/maintenance-checkpoints"
CHECKPOINT_DOCUMENT_TYPE = "maintenance-chain-checkpoint"


class CheckpointError(ValueError):
    """Raised when the requested operation cannot proceed fail-closed."""


# ---------------------------------------------------------------------------
# shared loading helpers
# ---------------------------------------------------------------------------

def _load_state(root: Path, spec: dict[str, str]) -> tuple[str | None, bytes | None]:
    path = root.joinpath(*PurePosixPath(spec["state"]).parts)
    if not path.is_file():
        return None, None
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise CheckpointError(f"chain state must be an object: {spec['state']}")
    latest = value.get("latest_event_id")
    if latest is not None and not isinstance(latest, str):
        raise CheckpointError(f"chain state latest_event_id is invalid: {latest!r}")
    return latest, path.read_bytes()


def _load_event_document(
    root: Path, event_root: str, event_id: str
) -> tuple[dict[str, Any], bytes]:
    path = safe_target(root, f"{event_root}/{event_id}.yaml")
    if not path.is_file():
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "maintenance event file is missing",
            hash_type=None,
            conflict_object=f"{event_root}/{event_id}.yaml",
            expected=event_id,
            actual=None,
            retryable=False,
            recovery_action="restore the immutable event or perform an explicit takeover",
        )
    raw = path.read_bytes()
    document = json.loads(raw.decode("utf-8"))
    if not isinstance(document, dict):
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "maintenance event file is not an object",
            hash_type=None,
            conflict_object=f"{event_root}/{event_id}.yaml",
            expected=event_id,
            actual=type(document).__name__,
            retryable=False,
            recovery_action="restore the original immutable event bytes",
        )
    return document, raw


def _check_receipt(
    root: Path, event_root: str, receipt_root: str,
    event: dict[str, Any], raw_event: bytes,
) -> None:
    """Per-event typed-receipt binding (frontend chain parity)."""

    if not receipt_root:
        return
    current = str(event["event_id"])
    event_relative = f"{event_root}/{current}.yaml"
    receipt_relative = f"{receipt_root}/{current}.receipt.yaml"
    receipt_path = safe_target(root, receipt_relative)
    if not receipt_path.is_file():
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "immutable maintenance event receipt is missing",
            hash_type=None,
            conflict_object=receipt_relative,
            expected=current,
            actual=None,
            retryable=False,
            recovery_action="restore the immutable typed receipt or perform an explicit takeover",
        )
    receipt_raw = receipt_path.read_bytes()
    try:
        receipt = json.loads(receipt_raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise MaintenanceError(
            "MAINTAIN_EVIDENCE_DRIFT",
            "immutable maintenance event receipt is unreadable",
            hash_type=None,
            conflict_object=receipt_relative,
            expected=current,
            actual=str(exc),
            retryable=False,
            recovery_action="restore the immutable typed receipt or perform an explicit takeover",
        ) from exc
    if (
        not isinstance(receipt, dict)
        or receipt.get("event_id") != current
        or receipt.get("event_ref") != event_relative
        or receipt.get("event_sha256") != sha256(raw_event)
        or receipt_raw != canonical(receipt)
    ):
        raise MaintenanceError(
            "MAINTAIN_EVENT_COLLISION",
            "immutable maintenance event receipt no longer matches its event",
            hash_type="event_receipt_sha256",
            conflict_object=receipt_relative,
            expected=str(receipt.get("event_sha256")) if isinstance(receipt, dict) else None,
            actual=sha256(raw_event),
            retryable=False,
            recovery_action="restore the original immutable event receipt bytes",
        )


class ChainWalker:
    """Verify events one by one (identity + receipts), tracking owner consistency."""

    def __init__(self, root: Path, *, event_root: str, receipt_root: str) -> None:
        self.root = root
        self.event_root = event_root
        self.receipt_root = receipt_root
        self.owner: tuple[Any, ...] | None = None

    def verify(self, event_id: str) -> tuple[dict[str, Any], bytes]:
        event, raw = _load_event_document(self.root, self.event_root, event_id)
        # Reuse the locked transaction primitive for byte-level verification.
        verified = verify_event_chain_tip(self.root, event_root=self.event_root, latest_event_id=event_id)
        assert verified is not None
        owner = (
            event.get("document_type"),
            event.get("component_id"),
            event.get("subject_id"),
        )
        if self.owner is None:
            self.owner = owner
        elif owner != self.owner:
            raise MaintenanceError(
                "MAINTAIN_EVENT_COLLISION",
                "maintenance event predecessor has a different owner or subject",
                hash_type=None,
                conflict_object=f"{self.event_root}/{event_id}.yaml",
                expected=str(self.owner),
                actual=str(owner),
                retryable=False,
                recovery_action="restore the original owner-consistent event chain",
            )
        _check_receipt(self.root, self.event_root, self.receipt_root, event, raw)
        return event, raw


# ---------------------------------------------------------------------------
# checkpoint parsing + full/incremental verification
# ---------------------------------------------------------------------------

def load_checkpoints(directory: Path) -> list[dict[str, Any]]:
    """Parse every checkpoint file; malformed files are reported, never fatal here."""

    checkpoints: list[dict[str, Any]] = []
    if not directory.is_dir():
        return checkpoints
    for path in sorted(directory.glob("*.yaml")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            checkpoints.append({"_file": path.name, "_valid": False, "_reason": "unreadable"})
            continue
        problems: list[str] = []
        if not isinstance(document, dict):
            problems.append("not an object")
        else:
            for field in (
                "genesis_event_id", "last_event_id", "cumulative_event_count",
                "created_at", "chain_head_sha256",
            ):
                if document.get(field) in (None, ""):
                    problems.append(f"missing {field}")
            count = document.get("cumulative_event_count")
            if not isinstance(count, int) or isinstance(count, bool) or count < 1:
                problems.append("cumulative_event_count must be a positive integer")
            head = document.get("chain_head_sha256")
            if not isinstance(head, str) or len(head) != 64:
                problems.append("chain_head_sha256 must be a sha256 hex digest")
        checkpoints.append({
            "_file": path.name,
            "_valid": not problems,
            "_reason": "; ".join(problems),
            **document,
        })
    return checkpoints


def _state_cross_check(
    root: Path, spec: dict[str, str],
    *, genesis_event_id: str | None, cumulative_event_count: int,
) -> dict[str, Any]:
    """Cross-check the verified chain against the maintenance-state counters.

    Every maintainer (normal maintain and arch-challenge alike) writes
    ``cumulative_event_count``/``genesis_event_id`` into the transaction-
    protected state projection. A divergence there never flips ``ok`` (the
    chain itself passed full verification), but it is surfaced for automated
    consumers instead of being invisible - P3-b remediation.
    """

    state_path = root.joinpath(*PurePosixPath(spec["state"]).parts)
    if not state_path.is_file():
        return {"performed": False, "consistent": None}
    document = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        return {"performed": False, "consistent": None}
    state_count = document.get("cumulative_event_count")
    state_genesis = document.get("genesis_event_id")
    count_consistent = (
        None if not isinstance(state_count, int) else state_count == cumulative_event_count
    )
    genesis_consistent = (
        None
        if not isinstance(state_genesis, str) or genesis_event_id is None
        else state_genesis == genesis_event_id
    )
    checked = [value for value in (count_consistent, genesis_consistent) if value is not None]
    return {
        "performed": bool(checked),
        "consistent": all(checked) if checked else None,
        **({} if not isinstance(state_count, int)
           else {"state_cumulative_event_count": state_count}),
        **({} if not isinstance(state_genesis, str)
           else {"state_genesis_event_id": state_genesis}),
    }


def full_chain_verification(
    root: Path, *, chain: str, spec: dict[str, str],
) -> dict[str, Any]:
    tip_id = spec["_tip"]
    verify_event_chain(
        root,
        event_root=spec["events"],
        latest_event_id=tip_id,
        event_receipt_root=spec["receipts"] or None,
    )
    genesis_event_id: str | None = None
    cumulative_event_count = 0
    cursor: dict[str, Any] | None = json.loads(
        safe_target(root, f"{spec['events']}/{tip_id}.yaml").read_bytes().decode("utf-8")
    )
    while isinstance(cursor, dict):
        cumulative_event_count += 1
        genesis_event_id = cursor.get("event_id")
        previous = cursor.get("previous_event_id")
        cursor = (
            json.loads(safe_target(root, f"{spec['events']}/{previous}.yaml").read_bytes().decode("utf-8"))
            if isinstance(previous, str)
            else None
        )
    return {
        "chain": chain,
        "mode": "full",
        "ok": True,
        "tip_event_id": tip_id,
        "genesis_event_id": genesis_event_id,
        "cumulative_event_count": cumulative_event_count,
        "state_cross_check": _state_cross_check(
            root, spec,
            genesis_event_id=genesis_event_id,
            cumulative_event_count=cumulative_event_count,
        ),
    }


def incremental_verification(
    root: Path, *, chain: str, spec: dict[str, str], checkpoint_dir: Path,
) -> dict[str, Any]:
    tip_id = spec["_tip"]
    parsed = load_checkpoints(checkpoint_dir)
    candidates = [
        item for item in parsed
        if item.get("_valid") and item.get("last_event_id") and item.get("cumulative_event_count")
    ]
    invalid_reasons: list[str] = []
    invalid_reasons.extend(f"{item['_file']}: {item['_reason']}" for item in parsed if not item.get("_valid"))

    state_document: dict[str, Any] | None = None
    state_path = root.joinpath(*PurePosixPath(spec["state"]).parts)
    if state_path.is_file():
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
        state_document = loaded if isinstance(loaded, dict) else None

    walker = ChainWalker(root, event_root=spec["events"], receipt_root=spec["receipts"])
    # Newest-first: the highest claimed anchor that survives its checks wins;
    # older checkpoints remain fallback anchors if the newest is corrupted.
    candidates.sort(key=lambda item: item["cumulative_event_count"], reverse=True)

    def finish(anchor: dict[str, Any], suffix_events: int) -> dict[str, Any]:
        total = int(anchor["cumulative_event_count"]) + suffix_events
        mismatch: list[str] = []
        state_count = state_document.get("cumulative_event_count") if state_document else None
        if isinstance(state_count, int) and state_count != total:
            mismatch.append(
                f"cumulative count disagrees with maintenance state ({total} vs {state_count})"
            )
        state_genesis = state_document.get("genesis_event_id") if state_document else None
        if isinstance(state_genesis, str) and isinstance(anchor.get("genesis_event_id"), str) \
                and state_genesis != anchor["genesis_event_id"]:
            mismatch.append(
                f"checkpoint genesis {anchor['genesis_event_id']} differs from "
                f"maintenance-state genesis {state_genesis}"
            )
        report = {
            "chain": chain,
            "mode": "incremental",
            "ok": not mismatch,
            "tip_event_id": tip_id,
            "checkpoint_anchor": anchor["last_event_id"],
            "checkpoint_file": anchor["_file"],
            "verified_suffix_events": suffix_events,
            "claimed_prefix_events": int(anchor["cumulative_event_count"]),
            "cumulative_event_count": total,
            "cumulative_count_consistent": not mismatch,
        }
        if mismatch:
            report["checkpoint_invalid_reason"] = "; ".join(mismatch)
        return report

    for anchor in candidates:
        anchor_id = str(anchor["last_event_id"])
        suffix = 0
        cursor: Any = tip_id
        hit_anchor = False
        while isinstance(cursor, str):
            if cursor == anchor_id:
                hit_anchor = True
                break
            try:
                event, _raw = walker.verify(cursor)
            except MaintenanceError:
                # Real damage between the tip and this anchor fails closed;
                # falling back to a full pass would report the same error.
                raise
            previous = event.get("previous_event_id")
            cursor = previous if isinstance(previous, str) else None
            suffix += 1
            if suffix > 4_000_000:  # defensive bound; cycles cannot loop forever
                break
        if not hit_anchor:
            invalid_reasons.append(
                f"{anchor['_file']}: anchor {anchor_id} is not reachable from the tip"
                " (chain restarted by takeover, or the checkpoint predates this chain)"
            )
            continue
        anchor_path = safe_target(root, f"{spec['events']}/{anchor_id}.yaml")
        if sha256(anchor_path.read_bytes()) != anchor["chain_head_sha256"]:
            invalid_reasons.append(
                f"{anchor['_file']}: chain_head_sha256 does not match the anchored event bytes"
            )
            continue
        report = finish(anchor, suffix)
        if report["ok"]:
            return report
        invalid_reasons.append(f"{anchor['_file']}: {report['checkpoint_invalid_reason']}")
        continue

    fallback = full_chain_verification(root, chain=chain, spec=spec)
    fallback["checkpoint_used"] = False
    if parsed:
        fallback["checkpoint_valid"] = False
        fallback["checkpoint_invalid_reason"] = "; ".join(invalid_reasons[-8:])
    else:
        fallback["checkpoint_valid"] = None
        fallback["note"] = f"no checkpoint found under {checkpoint_dir}"
    return fallback


# ---------------------------------------------------------------------------
# --write-checkpoint
# ---------------------------------------------------------------------------

def write_checkpoint(
    root: Path, *, chain: str, spec: dict[str, str],
    checkpoint_dir: Path, actor: str, created_at: str,
) -> dict[str, Any]:
    try:
        parsed_time = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise CheckpointError(f"--created-at must be timezone-aware ISO-8601: {created_at!r}") from exc
    if parsed_time.tzinfo is None:
        raise CheckpointError("--created-at must include a timezone offset")
    if not actor.strip():
        raise CheckpointError("--actor is required to attribute the checkpoint")

    verified = full_chain_verification(root, chain=chain, spec=spec)
    count = int(verified["cumulative_event_count"])
    tip_id = str(verified["tip_event_id"])
    tip_path = safe_target(root, f"{spec['events']}/{tip_id}.yaml")
    document = {
        "schema_version": 1,
        "document_type": CHECKPOINT_DOCUMENT_TYPE,
        "chain": chain,
        "checkpoint_index": count,
        "genesis_event_id": verified["genesis_event_id"],
        "last_event_id": tip_id,
        "chain_head_sha256": sha256(tip_path.read_bytes()),
        "cumulative_event_count": count,
        "created_at": created_at,
        "created_by": actor.strip(),
    }
    target = checkpoint_dir / f"{count:06d}.yaml"
    try:
        relative = target.resolve(strict=False).relative_to(root).as_posix()
    except ValueError as exc:
        raise CheckpointError(
            f"checkpoint directory must stay inside the project under outputs/: {target}"
        ) from exc
    resolved = safe_target(root, relative)
    payload = canonical(document)
    if resolved.is_file():
        if resolved.read_bytes() == payload:
            return {"ok": True, "written": False, "path": target.as_posix(), "checkpoint": document}
        raise CheckpointError(
            f"checkpoint {target.as_posix()} already exists with different content; "
            "a checkpoint at a given index is immutable"
        )
    resolved.parent.mkdir(parents=True, exist_ok=True)
    import os
    import tempfile

    descriptor, temporary = tempfile.mkstemp(prefix=".checkpoint-", suffix=".stage", dir=resolved.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, resolved)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"ok": True, "written": True, "path": target.as_posix(), "checkpoint": document}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    configure_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--chain", choices=sorted(CHAIN_SPECS), default="audit")
    parser.add_argument(
        "--checkpoint-dir", default=None,
        help=(
            "Checkpoint directory (project-relative, outputs/** only); defaults to "
            f"{DEFAULT_CHECKPOINT_ROOT}/<chain>"
        ),
    )
    parser.add_argument("--write-checkpoint", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--actor", default="")
    parser.add_argument("--created-at", default="")
    args = parser.parse_args(argv)

    if sys.platform.startswith("win"):
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                reconfigure(encoding="utf-8", errors="replace")

    root = args.project_root.resolve()
    spec = dict(CHAIN_SPECS[args.chain])
    checkpoint_dir_value = args.checkpoint_dir or f"{DEFAULT_CHECKPOINT_ROOT}/{args.chain}"
    checkpoint_dir = Path(checkpoint_dir_value)
    if not checkpoint_dir.is_absolute():
        checkpoint_dir = root / checkpoint_dir

    try:
        for label, relative in (("state", spec["state"]), ("events", spec["events"])):
            probe = safe_target(root, relative)
            del probe, label
        tip_id, _state_payload = _load_state(root, spec)
        if tip_id is None:
            print(json.dumps({
                "ok": True,
                "chain": args.chain,
                "mode": "empty",
                "decision": "no-chain" if not args.write_checkpoint else "nothing-to-checkpoint",
                "latest_event_id": None,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        spec["_tip"] = tip_id
        if args.write_checkpoint:
            if not args.confirm:
                print(json.dumps({
                    "ok": False,
                    "dry_run": True,
                    "errors": ["--write-checkpoint requires --confirm (fail-closed operations only)"],
                }, ensure_ascii=False, indent=2, sort_keys=True))
                return 2
            outcome = write_checkpoint(
                root, chain=args.chain, spec=spec,
                checkpoint_dir=checkpoint_dir, actor=args.actor, created_at=args.created_at,
            )
            print(json.dumps(outcome, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        report = incremental_verification(root, chain=args.chain, spec=spec, checkpoint_dir=checkpoint_dir)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report.get("ok") else 1
    except (MaintenanceError, CheckpointError, TransactionError) as exc:
        stable_error = exc.as_dict() if isinstance(exc, MaintenanceError) else None
        print(json.dumps({
            "ok": False,
            "chain": args.chain,
            "error": stable_error or {"message": str(exc)},
            "errors": [str(exc)],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({
            "ok": False,
            "chain": args.chain,
            "errors": [f"unreadable chain artifact: {exc}"],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
