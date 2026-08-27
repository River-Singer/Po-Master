#!/usr/bin/env python3
"""Architecture Challenge（F11，PR-9，能力域 F：时间轴治理 - 开发中上报通道）.

现状缺口（PRD §0 S9）：任意 lane 在开发中发现架构撑不住时只有 5 个稳定错误码的
fail-closed 拦截出口，没有「有凭据地反对」的结构化上报。本模块提供零写入意图
（zero-write-intent）的挑战事件形态：挑战不产生任何治理文件变更，只向 root 维护
事件链（outputs/audit/maintenance-events）追加一条携带 ``challenge`` 段的事件 +
维护审计状态投影。幂等性天然成立：``event_id`` 由完整 payload 决定（与既有机制
一致），同一意图重放收敛到同一个不可变事件。

分类路由（PRD 第 9 章）：六分类是「挑战内容的路由分类」，不是治理状态机词汇——
五态判定（F1 decision-vocabulary）保持正交，这里不新造概念词、不改 F1。路由结果
作为挑战段的 ``routing`` 字段存储（决策建议而非执行）：真正的执行仍走各自 lane 的
既有流程（coding lane 自修 / architect 受理或转 ACR / bp 澄清需求）。

D8 契约：ACR PROPOSED 只收 challenge 事件或人工——EVOLUTION_REQUIRED 类挑战的
routing 明确指向 ``manage_acr.py create``（trigger.source_ref 标注本事件引用），
本模块绝不直接改基线。

防撞车（same_intent six-tuple）：既有 maintain 入口的同意图短路比较的是
(task, review, actor, reason, time, after/components) 六元组。挑战段不在该六元组内，
因此两次内容不同的挑战即使六元组撞车也会得到不同的 event_id（payload 含 challenge
段），并由调用方以「候选 event_id == 现存 tip event_id」作为唯一复用判据；后续普通
maintain 事务的比较对象是 components 列表（挑战事件恒为空列表），同样不会错认领
挑战事件。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pomaster_transaction import canonical, sha256

# 与 manage_acr.LANES / pomaster.py --lane choices 保持一致的 lane 枚举。
# 这里独立声明：挑战发起方标注只需「合法 lane 名」，不需要引入 ACR 权威逻辑。
LANES = ("frontend", "backend", "bp", "architect", "designer", "documenter")

# F11 事件形态标记：挑战是维护事件链上的新事件类型，但 root 链信封没有
# event_type 字段——以 challenge 段的存在性 + 段内 type 字段表达类型。
ARCH_CHALLENGE_EVENT_TYPE = "arch-challenge"

# 六分类路由枚举（GPT 八主题 §F）。这是路由分类常量，不是治理状态：
# 不进 F1 decision-vocabulary（正交声明仍然成立——五态回答「存量是否足够」，
# 本枚举回答「这份异议该由谁接手」）。
CHALLENGE_CATEGORIES = (
    "IMPLEMENTATION_ISSUE",
    "DOCUMENT_GAP",
    "ARCHITECTURE_CORRECTION",
    "ARCHITECTURE_EXTENSION",
    "EVOLUTION_REQUIRED",
    "BUSINESS_UNCERTAINTY",
)


class ChallengeError(ValueError):
    """Raised when a challenge cannot be formed (fail-closed input validation)."""


def route_for(category: str) -> dict[str, Any]:
    """Return the stored routing advice record for a challenge category."""

    routing = {
        "IMPLEMENTATION_ISSUE": {
            "target_lane": "coding",
            "recommended_action": "return-to-coding-lane-self-fix",
            "acr_entry_required": False,
        },
        "DOCUMENT_GAP": {
            "target_lane": "coding",
            "recommended_action": "return-to-coding-lane-fill-document",
            "acr_entry_required": False,
        },
        "ARCHITECTURE_CORRECTION": {
            "target_lane": "architect",
            "recommended_action": "architect-review-correction",
            "acr_entry_required": False,
        },
        "ARCHITECTURE_EXTENSION": {
            "target_lane": "architect",
            "recommended_action": "architect-review-extension",
            "acr_entry_required": False,
        },
        "EVOLUTION_REQUIRED": {
            # D8: 走 ACR；manage_acr.py create 以 --source-ref 标注本挑战事件。
            "target_lane": "architect",
            "recommended_action": "raise-acr-via-manage-acr-create-with-challenge-source",
            "acr_entry_required": True,
        },
        "BUSINESS_UNCERTAINTY": {
            "target_lane": "bp",
            "recommended_action": "bp-clarify-business-requirement",
            "acr_entry_required": False,
        },
    }
    return routing[category]


def validate_evidence(root: Path, raw_evidence: list[str]) -> list[dict[str, str]]:
    """Bind each cited evidence path to project-local existing-file bytes.

    反臆想：每条证据必须是项目内真实存在的文件，并钉住其字节哈希；确认事务时
    这些路径进入 read-set，dry-run 到 confirm 之间证据漂移会以稳定错误码失败。
    """

    resolved_root = root.resolve()
    bindings: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in raw_evidence:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = resolved_root / candidate
        try:
            resolved = candidate.resolve(strict=True)
            relative = resolved.relative_to(resolved_root).as_posix()
        except (OSError, ValueError) as exc:
            raise ChallengeError(
                f"challenge evidence must be an existing project-local file: {raw!r} ({exc})"
            ) from exc
        if not resolved.is_file():
            raise ChallengeError(f"challenge evidence must be a file: {relative}")
        if relative in seen:
            continue
        seen.add(relative)
        bindings.append({"path": relative, "sha256": sha256(resolved.read_bytes())})
    if not bindings:
        raise ChallengeError("a challenge requires at least one evidence reference")
    return bindings


def build_challenge_section(
    *,
    root: Path,
    category: str,
    subject: str,
    proposed_direction: str,
    raised_by: str,
    evidence: list[dict[str, str]],
) -> dict[str, Any]:
    """Validate inputs and assemble the event-embeddable challenge section."""

    if category not in CHALLENGE_CATEGORIES:
        raise ChallengeError(
            f"unknown challenge category: {category!r} (expected one of "
            f"{list(CHALLENGE_CATEGORIES)})"
        )
    subject_text = (subject or "").strip()
    if not subject_text:
        raise ChallengeError("challenge subject is required (which architecture fact is challenged)")
    direction_text = (proposed_direction or "").strip()
    if not direction_text:
        raise ChallengeError("challenge proposed-direction is required (decision advice, never executed)")
    if raised_by not in LANES:
        raise ChallengeError(f"raised-by lane must be one of {list(LANES)}, got {raised_by!r}")

    core = {
        "category": category,
        "subject": subject_text,
        "proposed_direction": direction_text,
        "raised_by": raised_by,
        "evidence": [dict(item) for item in sorted(evidence, key=lambda item: item["path"])],
    }
    return {
        "type": ARCH_CHALLENGE_EVENT_TYPE,
        "schema_version": 1,
        # challenge_id 只锚定挑战内容本身（不含路由建议与信封字段），因此
        # 路由映射演进不会改变历史挑战的身份。
        "challenge_id": f"CHL-{sha256(canonical(core))[:12].upper()}",
        **core,
        "routing": route_for(category),
    }


def collect_chain_events(root: Path, *, event_root: str, latest_event_id: str | None) -> list[dict[str, Any]]:
    """Replay an event chain tip->genesis without mutating anything.

    Used by the read-only ``arch-challenge --list`` query: challenge payloads are
    recoverable from the immutable chain, never from a parallel factsource.
    Returns documents ordered oldest-first.
    """

    from pomaster_transaction import safe_target  # local import: reused lazily

    documents: list[dict[str, Any]] = []
    current: str | None = latest_event_id
    seen: set[str] = set()
    while isinstance(current, str):
        if current in seen:
            raise ChallengeError(f"maintenance event chain contains a cycle at {current}")
        seen.add(current)
        path = safe_target(root, f"{event_root}/{current}.yaml")
        if not path.is_file():
            break
        value = json_loads(path.read_bytes())
        if not isinstance(value, dict):
            raise ChallengeError(f"maintenance event is not an object: {current}")
        documents.append(value)
        nxt = value.get("previous_event_id")
        current = nxt if isinstance(nxt, str) else None
    documents.reverse()
    return documents


def json_loads(payload: bytes) -> Any:
    return json.loads(payload.decode("utf-8"))


__all__ = [
    "ARCH_CHALLENGE_EVENT_TYPE",
    "ChallengeError",
    "CHALLENGE_CATEGORIES",
    "LANES",
    "build_challenge_section",
    "collect_chain_events",
    "json_loads",
    "route_for",
    "validate_evidence",
]
