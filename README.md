# PoMaster

> SOP 与 Markdown 驱动的 Codex + Trellis 产品交付 skill 包。
>
> A SOP-and-Markdown driven skill package for Codex + Trellis product delivery.

## 项目简介 / Project overview

<details lang="zh" open>
<summary>中文</summary>

PoMaster 是一个面向 Codex / Trellis 的企业级产品交付 skill 包。它不是前端框架、后端框架，也不是 Trellis 的替代品；它是一层严格的 SOP 编排：把业务真相、前端交付证据、后端契约响应、质量门禁和任务收尾回执放进各自可追责的 Markdown / YAML / JSON 轨道里。

它的核心审美很克制：不靠“记忆里的最佳实践”，而靠可读取、可复盘、可发布、可验证的 SOP 与文档契约驱动 agent 行为。

</details>

<details lang="en">
<summary>English</summary>

PoMaster is an enterprise product-delivery skill package for Codex and Trellis. It is not a frontend framework, a backend framework, or a Trellis replacement. It is a strict SOP orchestration layer that keeps business truth, frontend delivery evidence, backend contract responses, quality gates, and closeout receipts in separate accountable Markdown / YAML / JSON lanes.

Its center of gravity is deliberately modest: agent behavior is driven by readable, replayable, publishable, and verifiable SOP contracts instead of remembered best practices.

</details>

## PoMaster 做什么 / What PoMaster does

<details lang="zh" open>
<summary>中文</summary>

PoMaster 协调九个固定组件：五个核心组件承载真实交付权责，四个角色组件挂载 SOP 节点级 sub-skill 目录但不拥有 `outputs/**` 写权限。

| 组件 | 状态 | 成熟度 | 职责 |
| --- | --- | --- | --- |
| `what-bp-should-do` | vendored | HARDENED | 将访谈、纪要、制度、草稿和业务样本规范化为可追踪 BP 蓝图。 |
| `frontend-hard-spec` | vendored | MATURE | 将通用前端工程协议安装进 Trellis specs。 |
| `what-frontend-coding-should-do` | active | OPERATIONAL | 准备前端交付计划（含六层页面组合治理 + API 需求登记），维护开发后的 Anatomy，扫描实现证据，并协调后端 handoff。 |
| `what-backend-coding-should-do` | active | SCAFFOLDED | 准备、维护、收口后端实现指南，并保留隔离的 frontend-contract receiver 模式。 |
| `backend-hard-spec` | vendored | SCAFFOLDED | 安装并验证锁定的通用后端治理基线。 |
| `what-architect-should-do` | role | SCAFFOLDED | 架构选型、仓库结构审查、技术评估；当前挂载 `check-project-structure`。 |
| `what-tester-should-do` | role | FOUNDATIONAL | 质量门禁、测试计划、spec replay 与调试 SOP；当前挂载 `quality-architecture-gate`、`replay-against-spec`、`debug-mode`。 |
| `what-designer-should-do` | role skeleton | NOT_STARTED | 视觉设计与 handoff；当前是 PR-1 骨架，`skills/` 为空。 |
| `what-documenter-should-do` | role skeleton | NOT_STARTED | 文档与交付物；当前是 PR-1 骨架，`skills/` 为空。 |

`状态`（vendored / active / role / role skeleton）只表示组件是否被挂载和可路由；`成熟度` 才表示内容做到多深。两者正交：vendored 组件可能 SCAFFOLDED（backend-hard-spec）也可能 MATURE（frontend-hard-spec），active 组件可能 NOT_STARTED（designer/documenter）也可能 OPERATIONAL（frontend-coding）。成熟度定义见 `manifests/components.lock.yaml` 的 `maturity` 字段与 `tests/contracts/test_maturity_model.py`。

它刻意把所有权拆开：

- BP 只负责业务真相。
- Frontend 负责技术推导、实现证据、UI/content truth 与 Anatomy。
- Backend 分四类权威：BP 事实、`.trellis/spec/backend/**` 后端代码规范基线、`outputs/backend/**` 与 handoff 机器证据、`.trellis/spec/guides/**` 中的项目说明/架构/后端 living manual。
- Backend/API owner 通过显式 receiver response 确认或拒绝 frontend contract baseline。
- Trellis 仍然是任务流转权威。

</details>

<details lang="en">
<summary>English</summary>

PoMaster coordinates nine fixed components: five core components with delivery authority, plus four role components that mount SOP-node-scoped sub-skill catalogs without owning any `outputs/**` roots.

| Component | Status | Maturity | Responsibility |
| --- | --- | --- | --- |
| `what-bp-should-do` | vendored | HARDENED | Normalizes interviews, notes, policies, drafts, and samples into a traceable BP blueprint. |
| `frontend-hard-spec` | vendored | MATURE | Installs universal frontend engineering protocols into Trellis specs. |
| `what-frontend-coding-should-do` | active | OPERATIONAL | Prepares frontend delivery plans (including six-layer page-composition governance + API requirement registry), maintains post-development Anatomy, scans implementation evidence, and coordinates backend handoffs. |
| `what-backend-coding-should-do` | active | SCAFFOLDED | Prepares, maintains, and closes out backend implementation guides while preserving isolated frontend-contract receiver mode. |
| `backend-hard-spec` | vendored | SCAFFOLDED | Installs and verifies the locked universal backend governance baseline. |
| `what-architect-should-do` | role | SCAFFOLDED | Architecture selection, repository-structure review, and technical assessment; currently mounts `check-project-structure`. |
| `what-tester-should-do` | role | FOUNDATIONAL | Quality gates, test planning, spec replay, and debug SOP; currently mounts `quality-architecture-gate`, `replay-against-spec`, and `debug-mode`. |
| `what-designer-should-do` | role skeleton | NOT_STARTED | Visual design and handoff; PR-1 skeleton with an empty `skills/` directory. |
| `what-documenter-should-do` | role skeleton | NOT_STARTED | Documentation and deliverables; PR-1 skeleton with an empty `skills/` directory. |

`Status` (vendored / active / role / role skeleton) only signals whether a component is mounted and routable; `Maturity` signals how deep its content runs. The two are orthogonal: a vendored component may be SCAFFOLDED (backend-hard-spec) or MATURE (frontend-hard-spec), and an active component may be NOT_STARTED (designer/documenter) or OPERATIONAL (frontend-coding). Maturity levels are defined in the `maturity` field of `manifests/components.lock.yaml` and enforced by `tests/contracts/test_maturity_model.py`.

The ownership model is intentionally explicit:

- BP owns business truth.
- Frontend owns technical derivation, implementation evidence, UI/content truth, and Anatomy.
- Backend has four authority classes: BP facts, `.trellis/spec/backend/**` backend code-spec baseline, `outputs/backend/**` plus handoff machine evidence, and `.trellis/spec/guides/**` project guides / architecture / backend living manuals.
- Backend/API owners confirm or reject frontend contract baselines through explicit receiver responses.
- Trellis remains the task workflow authority.

</details>

## 当前成熟度快照 / Current maturity snapshot

<details lang="zh" open>
<summary>中文</summary>

成熟度模型（7 级）与 `package_status` 正交，记录在 `manifests/components.lock.yaml` 的 `maturity` 字段：

| 级别 | 含义 |
| --- | --- |
| NOT_STARTED | 只有规划或骨架，无正式内容 |
| SCAFFOLDED | 已有目录、模板、Schema 和入口 |
| FOUNDATIONAL | 已有基础规则和最小流程 |
| PARTIAL | 部分场景可端到端运行 |
| OPERATIONAL | 核心流程可在真实任务上运行 |
| HARDENED | 经真实项目、测试和异常场景验证 |
| MATURE | 稳定、完整并可持续演进 |

当前快照（2026-07-31）：

- **已做深**：BP 蓝图编译（HARDENED）、前端 Hard Spec（MATURE）、前端交付生命周期（OPERATIONAL）。
- **已搭骨架**：后端 Hard Spec、后端 lifecycle、架构角色（均 SCAFFOLDED）；测试角色（FOUNDATIONAL）。
- **未动工**：视觉设计、文档交付角色（NOT_STARTED）。

后端 Lane 虽已建立生命周期、模板与 receiver，但核心内容仍为占位符；在真实后端项目施工前不应视为与前端同级成熟。

</details>

<details lang="en">
<summary>English</summary>

The 7-level maturity model is orthogonal to `package_status` and recorded in the `maturity` field of `manifests/components.lock.yaml`:

| Level | Meaning |
| --- | --- |
| NOT_STARTED | Only planning or skeleton, no formal content |
| SCAFFOLDED | Directory, templates, schema, and entry exist |
| FOUNDATIONAL | Basic rules and a minimal flow exist |
| PARTIAL | Some scenarios run end-to-end |
| OPERATIONAL | Core flow runs on real tasks |
| HARDENED | Validated on real projects with exceptions/drift handled |
| MATURE | Stable, complete, and evolvable |

Current snapshot (2026-07-31):

- **Deep**: BP blueprint compilation (HARDENED), frontend Hard Spec (MATURE), frontend delivery lifecycle (OPERATIONAL).
- **Skeleton only**: backend Hard Spec, backend lifecycle, architect role (all SCAFFOLDED); tester role (FOUNDATIONAL).
- **Not started**: visual design, documenter roles (NOT_STARTED).

The backend lane has lifecycle, templates, and a receiver, but its core content is still placeholder; it must not be treated as peer-mature with the frontend until a real backend project is built on it.

</details>

## 能力拓扑图 / Skill capability topology

<details lang="zh" open>
<summary>中文</summary>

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

</details>

<details lang="en">
<summary>English</summary>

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

</details>

## 使用流程 / Skill usage workflow

<details lang="zh" open>
<summary>中文</summary>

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

实际流程：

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

</details>

<details lang="en">
<summary>English</summary>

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

</details>

## 仓库目录 / Repository layout

<details lang="zh" open>
<summary>中文</summary>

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

核心脚本：

- `scripts/pomaster.py` - 统一的 dry-run-first 准备 / 维护 / 收尾 / 状态 / 恢复入口。
- `scripts/governance_sync.py` - 前端/后端基线安装，带三方漂移保护。
- `scripts/install_spec_enforcement.py` - 在消费项目中安装 SessionStart `<spec-tldr>` / `<spec-bound>` 以及 `task.py bind-spec` 支持。
- `scripts/verify_directory_lock.py` - 验证受控包结构与组件锁定。
- `scripts/validate_output_ownership.py` - 防止组件写入声明之外的输出根目录。
- `scripts/audit_spec_intrusion.py` - 审计 `.trellis/spec/**` 中的 AI 注入非 spec 内容。
- `scripts/publish_skill.py` - 将权威包发布到 `.agents/skills/pomaster`。
- `scripts/sync_component.py` - 分段、对比并事务性替换锁定的 vendored 组件区域。
- `scripts/hash_component_tree.py` - 计算逐字节精确的文件与树 SHA-256 锁定。
- `scripts/aggregate_maintenance_receipts.py` - 验证并汇总组件维护回执。
- `scripts/router.py` - 从目录推荐 SOP 节点与技能；从不自动调用。
- `scripts/pomaster_transaction.py` - 为 PoMaster 拥有的输出提供耐久的项目本地事务支持。

</details>

<details lang="en">
<summary>English</summary>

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

</details>

## 交付真相门禁 / Delivery truth gates

<details lang="zh" open>
<summary>中文</summary>

PoMaster 在证据模糊或过期时 fail closed：

- 前端 action-to-acceptance 绑定必须显式；
- UI content truth 从源证据扫描；
- 自定义组件与外部渲染依赖需要已批准的适配器；
- 前端 Anatomy source digests 必须与当前 sidecars 匹配；
- 页面组合治理（六层 registry + 逐页 Screen Blueprint + API 需求登记）在缺登记或留有 `TODO` 占位时 fail-closed；
- 只有 ACCEPTED 的 API 需求才流入 frontend-backend-contract（`api_requirement_traceability` 追溯）；
- 维护回执携带 11 项开发后输出清单（`post_development_output`），closeout 不依赖看起来陈旧的 Markdown，而是重新计算当前状态。

目标很简单：handoff 不能在数据库、API、UI 行为或证据链仍未明确时看起来已经完成。

</details>

<details lang="en">
<summary>English</summary>

PoMaster fails closed when evidence is ambiguous or stale:

- frontend action-to-acceptance bindings must be explicit;
- UI content truth is scanned from source evidence;
- custom components and external render dependencies require approved adapters;
- frontend Anatomy source digests must match current sidecars;
- page-composition governance (six-layer registries + per-page Screen Blueprint + API requirement registry) fails closed when a registry is missing or carries `TODO` placeholders;
- only ACCEPTED API requirements feed the frontend-backend contract (`api_requirement_traceability`);
- the maintenance receipt carries an 11-item post-development output checklist (`post_development_output`), and closeout recomputes current state instead of trusting old-looking Markdown.

The goal is simple: a handoff must not look complete while the database, API, UI behavior, or evidence chain is still under-specified.

</details>

## 输出文档体系 / Output document system

<details lang="zh" open>
<summary>中文</summary>

PoMaster 把所有可验证事实写成机器 source（JSON-formed YAML），Markdown 只是这些 source 的确定性编译视图，没有独立权威。输出按职责分层：

| 层 | 目录 | 含义 |
| --- | --- | --- |
| 输入 | `00_input/` | 不可变基线（蓝图、决策 delta） |
| 计划 | `10_planned/` | 开发前机器事实，编译器 derive + scaffold 产出，门禁对 `TODO` fail-closed |
| 验证 | `20_verified/` | 开发后仓库证据，只能来自扫描 / 代码哈希 |
| 生成 | `30_generated/` | 确定性编译 Markdown |
| 交接 | `outputs/handoffs/` | 跨角色能力 / 接口交接 |
| 指南 | `.trellis/spec/guides/` | 活体手册（`authority: canonical`） |

前端计划层（`outputs/frontend/10_planned/`）包含完整的页面组合治理：六层全局 registry（Application Shell / Page Template / Page Anatomy / Action Placement / Navigation Transition）+ 逐页 Screen Blueprint + API 需求登记 + 组件 / 模式 / 样式归属登记 + 错误映射 / Mock 契约 / 格式化器登记。前端->后端 contract 通过 `api_requirement_traceability` 追溯 ACCEPTED 需求；维护回执通过 `post_development_output` 携带 11 项开发后清单。

完整的输出文档总目录（每份文档的路径 / document_type / 用途 / 结构）见：

```text
outputs/what-skill-will-output/README.md
```

该目录以 `contract-index.json`、`document-contracts.json`、`components.lock.yaml` 三份注册表为唯一事实源，覆盖前端 / 后端 / BP / 交接 / 编排器共约 115 个输出文档。

</details>

<details lang="en">
<summary>English</summary>

PoMaster writes every verifiable fact as a machine source (JSON-formed YAML); Markdown is only a deterministic compiled view of those sources and has no independent authority. Outputs are layered by responsibility:

| Layer | Directory | Meaning |
| --- | --- | --- |
| Input | `00_input/` | Immutable baseline (blueprint, decision deltas) |
| Planned | `10_planned/` | Pre-development machine facts; compilers derive + scaffold, gates fail closed on `TODO` |
| Verified | `20_verified/` | Post-development repository evidence; only from scans / code hashes |
| Generated | `30_generated/` | Deterministic compiled Markdown |
| Handoffs | `outputs/handoffs/` | Cross-role capability / interface handoff |
| Guides | `.trellis/spec/guides/` | Living manuals (`authority: canonical`) |

The frontend planned layer (`outputs/frontend/10_planned/`) carries the full page-composition governance: six global registries (Application Shell / Page Template / Page Anatomy / Action Placement / Navigation Transition) + per-page Screen Blueprint + API requirement registry + component / pattern / style-ownership registries + error mapping / mock contract / formatter registry. The frontend-to-backend contract traces ACCEPTED requirements via `api_requirement_traceability`; the maintenance receipt carries the 11-item post-development checklist via `post_development_output`.

The complete output document catalog (path / document_type / purpose / structure for every document) lives at:

```text
outputs/what-skill-will-output/README.md
```

That catalog is sourced exclusively from the `contract-index.json`, `document-contracts.json`, and `components.lock.yaml` registries and covers ~115 output documents across frontend / backend / BP / handoffs / orchestrator.

</details>

## 后端治理 / Backend governance

<details lang="zh" open>
<summary>中文</summary>

后端 provider 发布被逐字节锁定到 `README.md`、`SKILL.md`、`assets/**` 和 `scripts/inject.py`。消费端安装范围更窄：只有 `assets/universal/**` 和 `assets/stacks/**` 会被安装到 `.trellis/spec/backend/**` 下。

先预览治理安装。预先存在的未管理 `.trellis/spec/backend/**` 树是迁移阻塞项；项目知识应放在 `.trellis/spec/guides/**`，任务事实应放在 outputs 或 handoffs 中。

后端生命周期只产出两份面向人的手册：

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

前端提案评审保持 receiver-only，只写入 `outputs/handoffs/backend-to-frontend/**`。

</details>

<details lang="en">
<summary>English</summary>

The backend provider publication is byte-locked to `README.md`, `SKILL.md`, `assets/**`, and `scripts/inject.py`. Consumer installation is narrower: only `assets/universal/**` and `assets/stacks/**` are installed under `.trellis/spec/backend/**`.

Preview governance installation first. A pre-existing unmanaged `.trellis/spec/backend/**` tree is a migration blocker; project knowledge belongs in `.trellis/spec/guides/**`, and task facts belong in outputs or handoffs.

Backend lifecycle compiles exactly two human-facing manuals:

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

Frontend-proposal review remains receiver-only and writes only `outputs/handoffs/backend-to-frontend/**`.

</details>

## 本地开发环境安装 / Installation for local development

<details lang="zh" open>
<summary>中文</summary>

使用 Python 3.11+ 并安装固定的运行时依赖：

```bash
python -m pip install -r requirements.txt
```

在 Windows 上的 Codex Desktop 中，若可用也可以使用捆绑的 Python 运行时。

</details>

<details lang="en">
<summary>English</summary>

Use Python 3.11+ and install the pinned runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

On Windows inside Codex Desktop, the bundled Python runtime can also be used when available.

</details>

## 验证 / Validation

<details lang="zh" open>
<summary>中文</summary>

从 `pomaster/` 仓库根目录运行包检查：

```bash
python scripts/verify_directory_lock.py
python scripts/verify_directory_lock.py --check-sources
python scripts/validate_output_ownership.py
python -m unittest discover -s tests -v
python scripts/publish_skill.py --verify-only
```

期望行为：

- 目录与所有权检查返回 `ok: true`；
- 测试通过，当 Windows symlink/junction 权限不可用时允许平台特定跳过；
- 在 `publish_skill.py --confirm` 之后，发布验证报告源与目标树哈希一致。

</details>

<details lang="en">
<summary>English</summary>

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

</details>

## 发布到 Codex/Trellis 工作区 / Publishing into a Codex/Trellis workspace

<details lang="zh" open>
<summary>中文</summary>

权威来源是这里的 `pomaster/` 包。生成的发现副本位于：

```text
.agents/skills/pomaster/
```

发布命令：

```bash
python scripts/publish_skill.py --confirm
python scripts/publish_skill.py --verify-only
```

不要直接编辑 `.agents/skills/pomaster/`。

</details>

<details lang="en">
<summary>English</summary>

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

</details>

## 使用技能 / Using the skill

<details lang="zh" open>
<summary>中文</summary>

当 Trellis 任务涉及 BP 材料、产品交付知识、前端规划、前端实现维护、frontend-hard-spec 治理、后端生命周期工作或前端到后端 handoff 契约时，调用 PoMaster。

典型收尾：

```text
$pomaster maintain
-> aggregate component receipts
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

如需结构回滚，先恢复所有活跃事务，保留 receiver-lane 字节，只从已验证的迁移归档恢复旧后端指南，并一次性恢复包清单/树/provider 占位符。详见 `references/upgrade-and-rollback.md`。

</details>

<details lang="en">
<summary>English</summary>

Invoke PoMaster when a Trellis task touches BP material, product delivery knowledge, frontend planning, frontend implementation maintenance, frontend-hard-spec governance, backend lifecycle work, or frontend-to-backend handoff contracts.

Typical closeout:

```text
$pomaster maintain
-> aggregate component receipts
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

For structure rollback, recover any active transaction first, preserve receiver-lane bytes, restore legacy backend guides only from the verified migration archive, and restore the package manifest/tree/provider placeholder as one package revision. See `references/upgrade-and-rollback.md`.

</details>

## 设计说明 / Design note

<details lang="zh" open>
<summary>中文</summary>

PoMaster 把 FSD、BFF、REST 和 GraphQL 视为不同架构层的概念。它不假设每个前端项目都应该使用“FSD + 逻辑 BFF + REST/GraphQL 混合演进”。每个项目声明自己的实际边界，PoMaster 依据该声明边界验证证据。

</details>

<details lang="en">
<summary>English</summary>

PoMaster treats FSD, BFF, REST, and GraphQL as concepts from different architectural layers. It does not assume every frontend project should use "FSD + logical BFF + REST/GraphQL hybrid evolution." Each project declares its actual boundary, and PoMaster verifies evidence against that declared boundary.

</details>
