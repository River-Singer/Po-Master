# Po-Master

> A SOP-and-Markdown driven skill package for Codex + Trellis product delivery.

<p align="center">
  <a href="#中文">中文</a>
  ·
  <a href="#english">English</a>
</p>

---

## 中文

Po-Master 是一个面向 Codex / Trellis 的企业级产品交付 skill 包。它不是前端框架、后端框架，也不是 Trellis 的替代品；它是一层严格的 SOP 编排：把业务真相、前端交付证据、后端契约响应、质量门禁和任务收尾回执放进各自可追责的 Markdown / YAML / JSON 轨道里。

它的核心审美很克制：不靠“记忆里的最佳实践”，而靠可读取、可复盘、可发布、可验证的 SOP 与文档契约驱动 agent 行为。

[English version](#english)

## What Po-Master does

Po-Master 协调九个固定组件：五个核心组件承载真实交付权责，四个角色组件挂载 SOP 节点级 sub-skill 目录但不拥有 `outputs/**` 写权限。

| Component | Status | Responsibility |
| --- | --- | --- |
| `what-bp-should-do` | vendored | 将访谈、纪要、制度、草稿和业务样本规范化为可追踪 BP 蓝图。 |
| `frontend-hard-spec` | vendored | 将通用前端工程协议安装进 Trellis specs。 |
| `what-frontend-coding-should-do` | active | 准备前端交付计划，维护开发后的 Anatomy，扫描实现证据，并协调后端 handoff。 |
| `what-backend-coding-should-do` | active | 准备、维护、收口后端实现指南，并保留隔离的 frontend-contract receiver 模式。 |
| `backend-hard-spec` | vendored | 安装并验证锁定的通用后端治理基线。 |
| `what-architect-should-do` | role | 架构选型、仓库结构审查、技术评估；当前挂载 `check-project-structure`。 |
| `what-tester-should-do` | role | 质量门禁、测试计划、spec replay 与调试 SOP；当前挂载 `quality-architecture-gate`、`replay-against-spec`、`debug-mode`。 |
| `what-designer-should-do` | role skeleton | 视觉设计与 handoff；当前是 PR-1 骨架，`skills/` 为空。 |
| `what-documenter-should-do` | role skeleton | 文档与交付物；当前是 PR-1 骨架，`skills/` 为空。 |

它刻意把所有权拆开：

- BP 只负责业务真相。
- Frontend 负责技术推导、实现证据、UI/content truth 与 Anatomy。
- Backend 分五层权威：BP 事实、`.trellis/spec/backend/**` 通用基线、`.trellis/spec/backend-project/**` 项目约定、`outputs/backend/**` 与 handoff 机器证据、两个确定性后端 living manual。
- Backend/API owner 通过显式 receiver response 确认或拒绝 frontend contract baseline。
- Trellis 仍然是任务流转权威。

## Skill Capability Topology

```mermaid
flowchart TB
  U["User intent / task delta"] --> R["router.py<br/>recommend only, never auto-invoke"]
  R --> N0["N0 repo / requirement audit"]
  R --> N1["N1 BP blueprint"]
  R --> N2["N2 visual handoff"]
  R --> N3["N3 frontend prepare"]
  R --> N4["N4 implementation / backend lifecycle"]
  R --> N5["N5 quality and testing"]
  R --> N6["N6 frontend maintain / backend receiver"]
  R --> N7["N7 docs and deliverables"]
  R --> N8["N8 closeout"]
  R --> XDBG["X-DBG debug diagnosis"]

  N1 --> BP["what-bp-should-do<br/>outputs/bp/**"]
  N3 --> FH["frontend-hard-spec<br/>.trellis/spec/frontend/**"]
  N3 --> FE["what-frontend-coding-should-do<br/>outputs/frontend/**"]
  N4 --> BH["backend-hard-spec<br/>.trellis/spec/backend/**"]
  N4 --> BE["what-backend-coding-should-do<br/>outputs/backend/**"]
  N6 --> FE
  N6 --> BR["backend receiver-only<br/>outputs/handoffs/backend-to-frontend/**"]
  N0 --> AR["what-architect-should-do<br/>check-project-structure"]
  N5 --> QA["what-tester-should-do<br/>quality gate / replay / debug"]
  XDBG --> QA
  N2 --> DS["what-designer-should-do<br/>role catalog, no outputs root"]
  N7 --> DOC["what-documenter-should-do<br/>role catalog, no outputs root"]
  N8 --> TR["Trellis closeout<br/>update-spec / commit / finish-work"]

  BP --> FE
  FE --> BR
  BR --> FE
  BE --> TR
  QA --> TR
```

## Skill Usage Workflow

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Main as Main agent
  participant Router as scripts/router.py
  participant Skill as Loaded skill
  participant Trellis as Trellis task/spec
  participant Outputs as outputs/** / handoffs/**

  User->>Main: Describe intent or task delta
  Main->>Router: Optional intent routing
  Router-->>Main: SOP node + candidate skill + manual_invoke_only
  Main->>User: Confirm selected route when execution would run a sub-skill script
  Main->>Skill: Read role/core SKILL.md completely
  Skill->>Trellis: Read scoped specs, task context, adapters
  Skill->>Outputs: Write only declared owner roots
  Skill-->>Main: Receipt, blockers, changed_outputs
  Main->>Trellis: update-spec when durable knowledge changed
  Main->>Trellis: commit, then finish-work
```

Practical flow:

```text
intent
-> router recommendation
-> read the owning component SKILL.md
-> apply the adapter/reference contracts
-> run dry-run-first tooling when available
-> write only owned outputs
-> aggregate receipts
-> trellis-update-spec
-> commit
-> trellis-finish-work
```

## Repository layout

```text
pomaster/
├── SKILL.md
├── requirements.txt
├── agents/
├── adapters/
├── components/
├── manifests/
│   └── components.lock.yaml
├── references/
├── scripts/
└── tests/
```

Key scripts:

- `scripts/pomaster.py` - unified dry-run-first prepare / maintain / closeout / status / recover entrypoint.
- `scripts/governance_sync.py` - frontend/backend baseline installation with three-way drift protection.
- `scripts/install_spec_enforcement.py` - installs SessionStart `<spec-tldr>` / `<spec-bound>` and `task.py bind-spec` support into a consumer project.
- `scripts/verify_directory_lock.py` - validates the controlled package structure and component locks.
- `scripts/validate_output_ownership.py` - prevents components from writing outside declared output roots.
- `scripts/audit_spec_intrusion.py` - audits `.trellis/spec/**` for AI-injected non-spec content.
- `scripts/publish_skill.py` - publishes the authoritative package into `.agents/skills/pomaster`.
- `scripts/sync_component.py` - stages, diffs, and transactionally replaces a locked vendored component zone.
- `scripts/hash_component_tree.py` - computes byte-exact per-file and tree SHA-256 locks.
- `scripts/aggregate_maintenance_receipts.py` - validates and aggregates component maintenance receipts.
- `scripts/router.py` - recommends SOP nodes and skills from the catalog; it never auto-invokes.
- `scripts/pomaster_transaction.py` - durable project-local transaction support for PoMaster-owned outputs.

## Delivery truth gates

Po-Master fails closed when evidence is ambiguous or stale:

- frontend action-to-acceptance bindings must be explicit;
- UI content truth is scanned from source evidence;
- custom components and external render dependencies require approved adapters;
- frontend Anatomy source digests must match current sidecars;
- closeout recomputes current state instead of trusting old-looking Markdown.

The goal is simple: a handoff must not look complete while the database, API, UI behavior, or evidence chain is still under-specified.

## Backend governance

The backend provider publication is byte-locked to `README.md`, `SKILL.md`, `assets/**`, and `scripts/inject.py`. Consumer installation is narrower: only `assets/universal/**` and `assets/stacks/**` are installed under `.trellis/spec/backend/**`.

Preview governance installation first. A pre-existing unmanaged `.trellis/spec/backend/**` tree is a migration blocker; project rules belong in `.trellis/spec/backend-project/**`, and task facts belong in outputs or handoffs.

Backend lifecycle compiles exactly two human-facing manuals:

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

Frontend-proposal review remains receiver-only and writes only `outputs/handoffs/backend-to-frontend/**`.

## Installation for local development

Use Python 3.11+ and install the pinned runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

On Windows inside Codex Desktop, the bundled Python runtime can also be used when available.

## Validation

Run package checks from the `pomaster/` repository root:

```bash
python scripts/verify_directory_lock.py
python scripts/verify_directory_lock.py --check-sources
python scripts/validate_output_ownership.py
python -m unittest discover -s tests -v
python scripts/publish_skill.py --verify-only
```

Expected behavior:

- directory and ownership checks return `ok: true`;
- tests pass, with platform-specific skips allowed when Windows symlink/junction privileges are unavailable;
- publish verification reports identical source and destination tree hashes after `publish_skill.py --confirm`.

## Publishing into a Codex/Trellis workspace

The authoritative source is this `pomaster/` package. The generated discovery copy lives at:

```text
.agents/skills/pomaster/
```

Publish with:

```bash
python scripts/publish_skill.py --confirm
python scripts/publish_skill.py --verify-only
```

Do not edit `.agents/skills/pomaster/` directly.

## Using the skill

Invoke Po-Master when a Trellis task touches BP material, product delivery knowledge, frontend planning, frontend implementation maintenance, frontend-hard-spec governance, backend lifecycle work, or frontend-to-backend handoff contracts.

Typical closeout:

```text
$pomaster maintain
-> aggregate component receipts
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

For structure rollback, recover any active transaction first, preserve receiver-lane bytes, restore legacy backend guides only from the verified migration archive, and restore the package manifest/tree/provider placeholder as one package revision. See `references/upgrade-and-rollback.md`.

## Design note

Po-Master treats FSD, BFF, REST, and GraphQL as concepts from different architectural layers. It does not assume every frontend project should use “FSD + logical BFF + REST/GraphQL hybrid evolution.” Each project declares its actual boundary, and Po-Master verifies evidence against that declared boundary.

---

## English

Po-Master is an enterprise product-delivery skill package for Codex and Trellis. It is not a frontend framework, a backend framework, or a Trellis replacement. It is a strict SOP orchestration layer that keeps business truth, frontend delivery evidence, backend contract responses, quality gates, and closeout receipts in separate accountable Markdown / YAML / JSON lanes.

Its center of gravity is deliberately modest: agent behavior is driven by readable, replayable, publishable, and verifiable SOP contracts instead of remembered best practices.

[中文版](#中文)

## What Po-Master does

Po-Master coordinates nine fixed components: five core components with delivery authority, plus four role components that mount SOP-node-scoped sub-skill catalogs without owning any `outputs/**` roots.

| Component | Status | Responsibility |
| --- | --- | --- |
| `what-bp-should-do` | vendored | Normalizes interviews, notes, policies, drafts, and samples into a traceable BP blueprint. |
| `frontend-hard-spec` | vendored | Installs universal frontend engineering protocols into Trellis specs. |
| `what-frontend-coding-should-do` | active | Prepares frontend delivery plans, maintains post-development Anatomy, scans implementation evidence, and coordinates backend handoffs. |
| `what-backend-coding-should-do` | active | Prepares, maintains, and closes out backend implementation guides while preserving isolated frontend-contract receiver mode. |
| `backend-hard-spec` | vendored | Installs and verifies the locked universal backend governance baseline. |
| `what-architect-should-do` | role | Architecture selection, repository-structure review, and technical assessment; currently mounts `check-project-structure`. |
| `what-tester-should-do` | role | Quality gates, test planning, spec replay, and debug SOP; currently mounts `quality-architecture-gate`, `replay-against-spec`, and `debug-mode`. |
| `what-designer-should-do` | role skeleton | Visual design and handoff; PR-1 skeleton with an empty `skills/` directory. |
| `what-documenter-should-do` | role skeleton | Documentation and deliverables; PR-1 skeleton with an empty `skills/` directory. |

The ownership model is intentionally explicit:

- BP owns business truth.
- Frontend owns technical derivation, implementation evidence, UI/content truth, and Anatomy.
- Backend has five authority layers: BP facts, `.trellis/spec/backend/**` universal baseline, `.trellis/spec/backend-project/**` project conventions, `outputs/backend/**` plus handoff machine evidence, and two deterministic backend living manuals.
- Backend/API owners confirm or reject frontend contract baselines through explicit receiver responses.
- Trellis remains the task workflow authority.

## Skill Capability Topology

```mermaid
flowchart TB
  U["User intent / task delta"] --> R["router.py<br/>recommend only, never auto-invoke"]
  R --> N0["N0 repo / requirement audit"]
  R --> N1["N1 BP blueprint"]
  R --> N2["N2 visual handoff"]
  R --> N3["N3 frontend prepare"]
  R --> N4["N4 implementation / backend lifecycle"]
  R --> N5["N5 quality and testing"]
  R --> N6["N6 frontend maintain / backend receiver"]
  R --> N7["N7 docs and deliverables"]
  R --> N8["N8 closeout"]
  R --> XDBG["X-DBG debug diagnosis"]

  N1 --> BP["what-bp-should-do<br/>outputs/bp/**"]
  N3 --> FH["frontend-hard-spec<br/>.trellis/spec/frontend/**"]
  N3 --> FE["what-frontend-coding-should-do<br/>outputs/frontend/**"]
  N4 --> BH["backend-hard-spec<br/>.trellis/spec/backend/**"]
  N4 --> BE["what-backend-coding-should-do<br/>outputs/backend/**"]
  N6 --> FE
  N6 --> BR["backend receiver-only<br/>outputs/handoffs/backend-to-frontend/**"]
  N0 --> AR["what-architect-should-do<br/>check-project-structure"]
  N5 --> QA["what-tester-should-do<br/>quality gate / replay / debug"]
  XDBG --> QA
  N2 --> DS["what-designer-should-do<br/>role catalog, no outputs root"]
  N7 --> DOC["what-documenter-should-do<br/>role catalog, no outputs root"]
  N8 --> TR["Trellis closeout<br/>update-spec / commit / finish-work"]

  BP --> FE
  FE --> BR
  BR --> FE
  BE --> TR
  QA --> TR
```

## Skill Usage Workflow

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Main as Main agent
  participant Router as scripts/router.py
  participant Skill as Loaded skill
  participant Trellis as Trellis task/spec
  participant Outputs as outputs/** / handoffs/**

  User->>Main: Describe intent or task delta
  Main->>Router: Optional intent routing
  Router-->>Main: SOP node + candidate skill + manual_invoke_only
  Main->>User: Confirm selected route when execution would run a sub-skill script
  Main->>Skill: Read role/core SKILL.md completely
  Skill->>Trellis: Read scoped specs, task context, adapters
  Skill->>Outputs: Write only declared owner roots
  Skill-->>Main: Receipt, blockers, changed_outputs
  Main->>Trellis: update-spec when durable knowledge changed
  Main->>Trellis: commit, then finish-work
```

Practical flow:

```text
intent
-> router recommendation
-> read the owning component SKILL.md
-> apply the adapter/reference contracts
-> run dry-run-first tooling when available
-> write only owned outputs
-> aggregate receipts
-> trellis-update-spec
-> commit
-> trellis-finish-work
```

## Repository layout

```text
pomaster/
├── SKILL.md
├── requirements.txt
├── agents/
├── adapters/
├── components/
├── manifests/
│   └── components.lock.yaml
├── references/
├── scripts/
└── tests/
```

Key scripts:

- `scripts/pomaster.py` - unified dry-run-first prepare / maintain / closeout / status / recover entrypoint.
- `scripts/governance_sync.py` - frontend/backend baseline installation with three-way drift protection.
- `scripts/install_spec_enforcement.py` - installs SessionStart `<spec-tldr>` / `<spec-bound>` and `task.py bind-spec` support into a consumer project.
- `scripts/verify_directory_lock.py` - validates the controlled package structure and component locks.
- `scripts/validate_output_ownership.py` - prevents components from writing outside declared output roots.
- `scripts/audit_spec_intrusion.py` - audits `.trellis/spec/**` for AI-injected non-spec content.
- `scripts/publish_skill.py` - publishes the authoritative package into `.agents/skills/pomaster`.
- `scripts/sync_component.py` - stages, diffs, and transactionally replaces a locked vendored component zone.
- `scripts/hash_component_tree.py` - computes byte-exact per-file and tree SHA-256 locks.
- `scripts/aggregate_maintenance_receipts.py` - validates and aggregates component maintenance receipts.
- `scripts/router.py` - recommends SOP nodes and skills from the catalog; it never auto-invokes.
- `scripts/pomaster_transaction.py` - durable project-local transaction support for PoMaster-owned outputs.

## Delivery truth gates

Po-Master fails closed when evidence is ambiguous or stale:

- frontend action-to-acceptance bindings must be explicit;
- UI content truth is scanned from source evidence;
- custom components and external render dependencies require approved adapters;
- frontend Anatomy source digests must match current sidecars;
- closeout recomputes current state instead of trusting old-looking Markdown.

The goal is simple: a handoff must not look complete while the database, API, UI behavior, or evidence chain is still under-specified.

## Backend governance

The backend provider publication is byte-locked to `README.md`, `SKILL.md`, `assets/**`, and `scripts/inject.py`. Consumer installation is narrower: only `assets/universal/**` and `assets/stacks/**` are installed under `.trellis/spec/backend/**`.

Preview governance installation first. A pre-existing unmanaged `.trellis/spec/backend/**` tree is a migration blocker; project rules belong in `.trellis/spec/backend-project/**`, and task facts belong in outputs or handoffs.

Backend lifecycle compiles exactly two human-facing manuals:

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

Frontend-proposal review remains receiver-only and writes only `outputs/handoffs/backend-to-frontend/**`.

## Installation for local development

Use Python 3.11+ and install the pinned runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

On Windows inside Codex Desktop, the bundled Python runtime can also be used when available.

## Validation

Run package checks from the `pomaster/` repository root:

```bash
python scripts/verify_directory_lock.py
python scripts/verify_directory_lock.py --check-sources
python scripts/validate_output_ownership.py
python -m unittest discover -s tests -v
python scripts/publish_skill.py --verify-only
```

Expected behavior:

- directory and ownership checks return `ok: true`;
- tests pass, with platform-specific skips allowed when Windows symlink/junction privileges are unavailable;
- publish verification reports identical source and destination tree hashes after `publish_skill.py --confirm`.

## Publishing into a Codex/Trellis workspace

The authoritative source is this `pomaster/` package. The generated discovery copy lives at:

```text
.agents/skills/pomaster/
```

Publish with:

```bash
python scripts/publish_skill.py --confirm
python scripts/publish_skill.py --verify-only
```

Do not edit `.agents/skills/pomaster/` directly.

## Using the skill

Invoke Po-Master when a Trellis task touches BP material, product delivery knowledge, frontend planning, frontend implementation maintenance, frontend-hard-spec governance, backend lifecycle work, or frontend-to-backend handoff contracts.

Typical closeout:

```text
$pomaster maintain
-> aggregate component receipts
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

For structure rollback, recover any active transaction first, preserve receiver-lane bytes, restore legacy backend guides only from the verified migration archive, and restore the package manifest/tree/provider placeholder as one package revision. See `references/upgrade-and-rollback.md`.

## Design note

Po-Master treats FSD, BFF, REST, and GraphQL as concepts from different architectural layers. It does not assume every frontend project should use “FSD + logical BFF + REST/GraphQL hybrid evolution.” Each project declares its actual boundary, and Po-Master verifies evidence against that declared boundary.
