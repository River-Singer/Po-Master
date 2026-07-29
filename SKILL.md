---
name: pomaster
description: "Orchestrate enterprise product delivery across BP blueprint normalization, universal frontend governance, frontend preparation and post-development anatomy maintenance, parallel frontend-to-backend handoff, and pre-closeout knowledge review. Use when a Trellis task involves BP materials or blueprint deltas, enterprise Web frontend planning/implementation/maintenance, frontend-hard-spec injection, API contract coordination, project handoff, or explicit $pomaster maintain. PoMaster keeps Trellis upgradeable: it does not modify Trellis runtime, hooks, commands, workflow, or configuration."
---

# PoMaster

Route nine fixed product-development components as one package without blending their authority: five core components (BP normalization, universal frontend governance, frontend prepare/maintain, backend contract receiver, plus the backend-hard-spec placeholder) plus four role components that hold SOP-node-scoped sub-skill catalogs without owning any `outputs/**` roots. The embedded component files are runtime inputs; external absolute source paths recorded in the manifest are provenance for controlled upgrades only and are never runtime dependencies.

## Start from the current task

1. Read the current Trellis task, its selected context, and the relevant diff/review range. Do not load all Trellis documents.
2. From the authoritative `pomaster/` package, run `python scripts/verify_directory_lock.py` before loading a vendored component.
3. Classify all nine fixed slots as `loaded`, `not_applicable`, `unavailable`, or `placeholder`.
4. For each loaded component, read its complete `SKILL.md`, then apply its adapter. Never replace an original workflow with an adapter summary.
5. Keep BP facts, planned frontend artifacts, verified anatomy, handoffs, code rules, and task receipts in their declared owners. Role components own no `outputs/**`; their sub-skill invocations write only to paths the invoking user or sub-skill contract chooses.

## 意图路由与 SOP 推荐

PoMaster v5 引入外部 skill 索引与意图路由器。用户描述需求后，主 agent 可以：

1. 运行 `python scripts/router.py --intent "<用户原话>"`，得到候选 SOP 节点（`sop-node-map.md` 定义的 9 纵向 + 4 横向切面之一）与推荐 skill 列表。
2. 把推荐结果与用户确认；**router 永不自动调用 skill**（`execution_hint: manual_invoke_only`）。
3. 用户同意后，主 agent 显式打开 `references/skills/<node>/<skill>/SKILL.md` 或 `SKILL.zh.md`，按 skill 自己的 workflow 执行。

`references/skills/**` 是**只读参考镜像**，不改变 `fixed_component_ids` 五槽契约、不进 `output_ownership`、不参与 `governance_sync.py` 流水线（详见 `references/skill-catalog-contract.md`）。skill 目录内附的 scripts 只能由主 agent 显式调用，PoMaster 自身不代跑。

## Route components

### BP source normalization and blueprint maintenance

Read `components/what-bp-should-do/original/SKILL.md`, then `adapters/what-bp-should-do.md`.

This component accepts heterogeneous source material and formats, produces a structured business blueprint, marks certain/uncertain/conflicting/development-critical claims, and exposes missing business logic. It owns `outputs/bp/**`. It does not design frontend pages, routes, UI states, or code.

### Universal frontend governance

Read `components/frontend-hard-spec/SKILL.md`, then `adapters/frontend-hard-spec.md`.

Use `scripts/governance_sync.py` to install the embedded universal protocols safely into `.trellis/spec/frontend/**`. The original injector runs only against staging; three-way hash comparison blocks local baseline drift. At implementation, select default plus task-matched semantic IDs and let the original `inject.py --curate-task` call native `task.py add-context`.

Frontend-hard-spec owns universal implementation rules. Project-specific learned rules remain under `.trellis/spec/frontend-project/**` and are maintained only by native `trellis-update-spec`.

### Enterprise Web frontend

Read `components/what-frontend-coding-should-do/SKILL.md`, then `adapters/what-frontend-coding-should-do.md`.

Choose one explicit mode:

- `prepare`: consume only the authoritative BP blueprint/delta; perform technical assessment, return technical conflicts to BP, compile provider-neutral UI/UX and an implementation brief, select frontend-hard-spec IDs, and start the backend proposal in parallel. It must not generate a final precise Anatomy before real code/evidence exists.
- `maintain`: after the first implementation and every later frontend change, reconcile the task/diff with real code, API, test, build, and runtime evidence; synchronize the backend handoff; then compile the single self-contained `FRONTEND-ANATOMY.md`.

UI/UX providers are optional. BP owns business meaning; Frontend owns technical decisions and derived UI/UX; Backend/API owners approve contract baselines. `contract-first-parallel` permits frontend code completion against a current proposal while integration/release remains blocked.

### Backend slots

`backend-hard-spec` remains a placeholder: return `load_state: placeholder` and `decision: null` and never activate `.trellis/spec/backend`.

`what-backend-coding-should-do` is an active receiver-only component. Load it only for contract intake/review and accountable needs-change, rejected, confirmed, baseline, or controlled-change responses. It owns only `outputs/handoffs/backend-to-frontend/**`. It must not plan backend code, generate database migrations, scan backend repositories, claim runtime/post-development evidence, or create Backend Anatomy.

### Role components（v5 新增，共 4 个）

Role components 是 v5 新引入的组件类型：**它们没有 `outputs/**` 写权限**，只作为 SOP-节点-scoped 的 sub-skill 目录持有者。当意图路由（`scripts/router.py`）命中某个 role 时，主 agent 先读该 role 的 `SKILL.md` 获得上下文，再打开具体 sub-skill 的 `SKILL.md` 或 `SKILL.zh.md`。

- **`what-architect-should-do`**（N0 + N3）：架构选型、仓库结构审查、技术评估。当前挂载 `check-project-structure`。读 `components/what-architect-should-do/SKILL.md`，然后应用 `adapters/what-architect-should-do.md`。
- **`what-tester-should-do`**（N5 + X-DBG）：质量门禁、测试计划、调试 SOP。当前挂载 `frontend-quality-architecture-gate`、`debug-mode`。读 `components/what-tester-should-do/SKILL.md`，然后应用 `adapters/what-tester-should-do.md`。
- **`what-designer-should-do`**（N2）：视觉设计与 handoff。PR-1 骨架，`skills/` 为空。读 `components/what-designer-should-do/SKILL.md`，然后应用 `adapters/what-designer-should-do.md`。
- **`what-documenter-should-do`**（N7）：文档与交付物。PR-1 骨架，`skills/` 为空。读 `components/what-documenter-should-do/SKILL.md`，然后应用 `adapters/what-documenter-should-do.md`。

Sub-skill 内附的 scripts（例如 `frontend-quality-architecture-gate` 的 4 个 mjs、`debug-mode` 的埋点行为）**只能由主 agent 在与用户显式确认后调用**；pomaster 与 adapter 都不主动触发（详见 `references/skill-catalog-contract.md`）。

## Maintain before closeout

For PoMaster-orchestrated work, run every relevant loaded component's maintenance before Trellis Phase 3.4. Frontend maintenance is mandatory whenever frontend code, API use, tests, runtime behavior, product navigation, or handoff contracts may have changed.

```text
$pomaster maintain
→ aggregate component receipts
→ trellis-update-spec
→ Trellis Phase 3.4 commit
→ trellis-finish-work
```

The frontend component must produce same-task/same-review-range Anatomy and backend-handoff lane receipts. Its P7 documentation closeout needs both lanes current; P6 integration/release remains independent. `changed_outputs` lists only files actually rewritten.

Direct native Trellis work must invoke `$pomaster maintain` explicitly when non-spec product or delivery knowledge may have changed. Do not modify, wrap, hook, shadow, or duplicate `trellis-finish-work`, `trellis-update-spec`, `.trellis/workflow.md`, commands, runtime, or configuration.

## Enforce authority and ownership

- Reject writes outside active roots in `manifests/components.lock.yaml` and overlaps with another active/reserved owner.
- Accept BP truth only through the BP authority flow. Repository observations, mocks, chat, and inference cannot become product truth.
- Accept frontend API details as `proposal`; only the accountable Backend/API receiver response, bound to the exact proposal ID/version/hash and persisted bytes, may record `confirmed`, `baseline`, or `changed`.
- Keep generated Markdown read-only. Planned sources cannot masquerade as verified code facts; generated Markdown cannot be a compiler source.
- Load frontend-hard-spec only for governance/implementation. Never copy its protocol正文 into the frontend plan or Anatomy.
- Preserve unknowns and conflicts. Stop only affected slices when safe; do not erase unaffected Ready or verified work.

Read `references/component-contract.md` for slot states, `references/output-ownership.md` before writes, and `references/maintenance-contract.md` before closeout. Read publish, upgrade, rollback, baseline/overlay, or structure references only when performing those operations.

## Directory Lock

This exact `structure_version: 5` tree is the package contract. Version 5 expands `fixed_component_ids` from five to nine by adding four **role components** — `what-architect-should-do`, `what-tester-should-do`, `what-designer-should-do`, `what-documenter-should-do` — each holding a `skills/` sub-skill catalog with no `outputs/**` write authority. Role sub-skills are written in Chinese (upstream translated and verified; no shadow docs). It also adds the intent-routing manifest (`references/skill-index.md`, `references/sop-node-map.md`, `references/skill-catalog-contract.md`) and the read-only router at `scripts/router.py`. Every sub-skill invocation writes its `report.md` + `summary.html` to the orchestrator-owned root `outputs/skill-invocations/<YYYYMMDD-HHMMSS>-<skill-id>/`. `references/skills/**` is retained for cross-cutting X-EXT / X-META / X-REF skills that lack a natural role owner (empty in PR-1). Changes require the controlled migration policy in `.trellis/spec/pomaster/structure-migration-policy.md` (with historical entries in `.trellis/spec/pomaster/structure-history.md`), matching `manifests/components.lock.yaml`, full validation, and republishing. Files hidden below `assets/universal/`, component legacy asset folders, and test fixture folders remain governed by their component/content locks.

<!-- DIRECTORY_LOCK:START -->
```text
pomaster/
├─ .gitattributes
├─ .gitignore
├─ README.md
├─ requirements.txt
├─ SKILL.md
├─ agents/
│  └─ openai.yaml
├─ manifests/
│  └─ components.lock.yaml
├─ adapters/
│  ├─ frontend-hard-spec.md
│  ├─ backend-hard-spec.md
│  ├─ what-bp-should-do.md
│  ├─ what-frontend-coding-should-do.md
│  ├─ what-backend-coding-should-do.md
│  ├─ what-architect-should-do.md
│  ├─ what-tester-should-do.md
│  ├─ what-designer-should-do.md
│  └─ what-documenter-should-do.md
├─ references/
│  ├─ component-contract.md
│  ├─ maintenance-contract.md
│  ├─ output-ownership.md
│  ├─ spec-baseline-and-overlay.md
│  ├─ publish-contract.md
│  ├─ upgrade-and-rollback.md
│  ├─ sop-node-map.md
│  ├─ skill-catalog-contract.md
│  ├─ skill-index.md
│  └─ skills/
│     └─ .gitkeep
├─ scripts/
│  ├─ verify_directory_lock.py
│  ├─ hash_component_tree.py
│  ├─ sync_component.py
│  ├─ governance_sync.py
│  ├─ publish_skill.py
│  ├─ aggregate_maintenance_receipts.py
│  ├─ validate_output_ownership.py
│  ├─ pomaster.py
│  ├─ pomaster_transaction.py
│  └─ router.py
├─ tests/
│  ├─ contracts/
│  ├─ integration/
│  └─ fixtures/
└─ components/
   ├─ frontend-hard-spec/
   │  ├─ SKILL.md
   │  ├─ README.md
   │  ├─ scripts/inject.py
   │  └─ assets/universal/
   ├─ backend-hard-spec/
   │  └─ SKILL.md
   ├─ what-bp-should-do/
   │  ├─ original/
   │  │  ├─ SKILL.md
   │  │  ├─ BACKLOG.md
   │  │  ├─ agents/openai.yaml
   │  │  ├─ references/
   │  │  │  ├─ approval-and-effectiveness.md
   │  │  │  ├─ atomic-claims.md
   │  │  │  ├─ background-discovery.md
   │  │  │  ├─ bp-machine-contract-v1.md
   │  │  │  ├─ deep-dive-guide.md
   │  │  │  ├─ definition-of-complete.md
   │  │  │  ├─ dev-readiness.md
   │  │  │  ├─ document-structure.md
   │  │  │  ├─ evidence-gate.md
   │  │  │  ├─ external-knowledge-policy.md
   │  │  │  ├─ flowcharts.md
   │  │  │  ├─ gap-checklist.md
   │  │  │  ├─ gap-taxonomy.md
   │  │  │  ├─ hard-rules.md
   │  │  │  ├─ inference-matrix.md
   │  │  │  ├─ intake-and-mapping.md
   │  │  │  ├─ iteration-loop.md
   │  │  │  ├─ labels-and-marking.md
   │  │  │  ├─ mapping-rules.md
   │  │  │  ├─ status-model.md
   │  │  │  └─ traceability.md
   │  │  ├─ scripts/
   │  │  │  ├─ _guide_frontmatter.py
   │  │  │  ├─ bp_contract.py
   │  │  │  ├─ compile_bp_blueprint.py
   │  │  │  ├─ validate_bp_decision_delta.py
   │  │  │  └─ emit_bp_maintenance_receipt.py
   │  │  └─ tests/test_bp_machine_contract.py
   │  └─ external/log-20260710-02.md
   ├─ what-frontend-coding-should-do/
   │  ├─ SKILL.md
   │  ├─ agents/openai.yaml
   │  ├─ references/
   │  │  ├─ anatomy-manual-contract.md
   │  │  ├─ backend-handoff-contract.md
   │  │  ├─ backend-parallel-handoff.md
   │  │  ├─ blueprint-feedback-loop.md
   │  │  ├─ design-provider-contract.md
   │  │  ├─ evidence-model.md
   │  │  ├─ frontend-artifact-pipeline.md
   │  │  ├─ maintenance-validation.md
   │  │  ├─ optional-uiux-pro-max-adapter.md
   │  │  ├─ output-path-policy.md
   │  │  ├─ post-development-code-anatomy-contract.md
   │  │  ├─ product-engineering-compiler-contract.md
   │  │  ├─ workflow.md
   │  │  └─ schemas/
   │  │     ├─ contract-index.json
   │  │     ├─ document-contracts.json
   │  │     └─ frontend-delivery.schema.json
   │  ├─ assets/
   │  │  └─ frontend-to-backend/
   │  ├─ scripts/
   │  │  ├─ compile_backend_candidate_contract.py
   │  │  ├─ compile_frontend_anatomy.py
   │  │  ├─ compile_frontend_backend_handoff.py
   │  │  ├─ compile_predevelopment_confirmation.py
   │  │  ├─ delivery_truth_contract.py
   │  │  ├─ frontend_backend_contract.py
   │  │  ├─ compile_frontend_preimplementation.py
   │  │  ├─ compile_frontend_product_engineering.py
   │  │  ├─ compile_frontend_technical_audit.py
   │  │  ├─ compile_uiux_functional_spec.py
   │  │  ├─ _guide_frontmatter.py
   │  │  ├─ manage_blueprint_feedback.py
   │  │  ├─ manage_frontend_lifecycle.py
   │  │  ├─ manage_frontend_action_responsibility.py
   │  │  ├─ manage_frontend_backend_source.py
   │  │  ├─ output_path_policy.py
   │  │  ├─ reconcile_frontend_verification.py
   │  │  ├─ render_frontend_anatomy.py
   │  │  ├─ scan_frontend_facts.py
   │  │  ├─ scan_frontend_implementation.py
   │  │  ├─ scan_ui_content_truth.py
   │  │  ├─ scan_repository_impact.py
   │  │  ├─ react_content_adapter.py
   │  │  ├─ update_anatomy_sources.py
   │  │  ├─ validate_frontend_anatomy.py
   │  │  └─ validate_frontend_delivery.py
   │  └─ legacy/
   │     ├─ scripts/
   │     │  ├─ compile_frontend_anatomy_v2.py
   │     │  ├─ migrate_frontend_anatomy_v1.py
   │     │  ├─ migrate_frontend_delivery_v2_to_v3.py
   │     │  ├─ migrate_living_manuals_to_guides.py
   │     │  ├─ render_frontend_delivery_views.py
   │     │  └─ validate_frontend_delivery_v2.py
   │     ├─ references/
   │     │  ├─ backend-candidate-contract-v2.md
   │     │  ├─ code-impact-graph-v2.md
   │     │  ├─ frontend-delivery-v2-contract.md
   │     │  ├─ role-delivery-views-contract.md
   │     │  └─ schemas-v2/
   │     │     ├─ contract-index.json
   │     │     ├─ document-contracts.json
   │     │     └─ frontend-delivery-v2.schema.json
   │     ├─ assets/
   │     │  ├─ frontend-delivery-v2/
   │     │  └─ v1-anatomy/
   │     └─ README.md
   ├─ what-backend-coding-should-do/
   │  ├─ SKILL.md
   │  ├─ references/
   │  │  └─ backend-response-contract.md
   │  └─ scripts/
   │     └─ manage_backend_contract_response.py
   ├─ what-architect-should-do/
   │  ├─ SKILL.md
   │  └─ skills/
   │     └─ check-project-structure/
   │        └─ SKILL.md
   ├─ what-tester-should-do/
   │  ├─ SKILL.md
   │  └─ skills/
   │     ├─ frontend-quality-architecture-gate/
   │     │  ├─ SKILL.md
   │     │  ├─ README.md
   │     │  ├─ config/
   │     │  ├─ references/
   │     │  ├─ scripts/
   │     │  └─ templates/
   │     └─ debug-mode/
   │        └─ SKILL.md
   ├─ what-designer-should-do/
   │  ├─ SKILL.md
   │  └─ skills/
   │     └─ .gitkeep
   └─ what-documenter-should-do/
      ├─ SKILL.md
      └─ skills/
         └─ .gitkeep
```
<!-- DIRECTORY_LOCK:END -->

## Protect sources and publication

- Treat `components/frontend-hard-spec/**`, `components/what-bp-should-do/original/**`, and `components/what-bp-should-do/external/**` as immutable vendored zones. Upgrade them only with `scripts/sync_component.py` using staging, dry-run, explicit confirmation, and whole-zone replacement.
- Put orchestration changes in adapters/root references; do not patch a vendor file in place.
- Treat repository-root `pomaster/` as authoritative and `.agents/skills/pomaster/` as generated. Publish only with `scripts/publish_skill.py`; never edit the discovery copy directly.
- Install the exact runtime dependencies in `requirements.txt` before accepting ordinary YAML or React content sources. Without PyYAML and the pinned tree-sitter TypeScript parser, tooling fails closed.
- Before handoff run directory/source lock, ownership validation, Python compilation, the full test suite, Skill quick validation, dry-run publication, confirmed publication, and verify-only publication with zero cache artifacts.
