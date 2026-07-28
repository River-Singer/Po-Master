# Frontend Delivery v2 contract（仅迁移兼容）

> Deprecated：新项目与新任务必须使用 `references/schemas/v3/**` 和 `frontend-artifact-pipeline-v3.md`。本契约只用于读取、校验和迁移已有 v2 输出，不再作为主流程。

## 权威边界

Frontend v2 只接受版本化 BP 蓝图或 BP 权威流程发布的决定增量。BP 拥有业务事实；Frontend 拥有技术评估、派生工程模型、方向性反馈与候选后端契约；Backend/API owner 才能批准正式接口基线。过程 YAML 使用 JSON-compatible 子集并作为事实源，Markdown 与 `FRONTEND-ANATOMY.md` 均为生成视图。

## 锁定输出树

```text
outputs/
├─ frontend/
│  ├─ 00_input/
│  │  ├─ blueprint-baseline.yaml
│  │  ├─ decision-deltas/<delta-id>.yaml
│  │  └─ decision-deltas/<delta-id>.accepted-receipt.yaml
│  ├─ 10_working/
│  │  ├─ 00_working-status.yaml
│  │  ├─ 01_frontend-domain-projection.yaml
│  │  ├─ 02_process-task-interface-model.yaml
│  │  ├─ 03_technical-assessment.yaml
│  │  ├─ 04_bp-feedback-register.yaml
│  │  ├─ 05_engineering-decision-log.yaml
│  │  ├─ 06_traceability-impact-graph.yaml
│  │  ├─ 07_frontend-readiness-audit.yaml
│  │  ├─ 08_uiux-functional-spec.yaml
│  │  ├─ feedback-list.md
│  │  └─ bp-response-template.md
│  ├─ 20_delivery/
│  │  ├─ 00_delivery-index.md
│  │  ├─ 01_frontend-product-anatomy.md
│  │  ├─ 02_uiux-spec.md
│  │  ├─ 03_frontend-engineering-spec.md
│  │  ├─ 04_backend-capability-and-api-proposal.md
│  │  ├─ 05_code-map-and-impact-matrix.md
│  │  ├─ 06_technical-feedback-and-readiness.md
│  │  ├─ shared/
│  │  └─ modules/<module-id>/
│  └─ 90_archive/anatomy-v1/
├─ handoffs/
│  ├─ frontend-to-bp/
│  └─ frontend-to-backend/
└─ FRONTEND-ANATOMY.md
```

`outputs/frontend-anatomy/**` 是迁移期 v1 根，只能由后续受控迁移读取或归档，不得承载新的 v2 事实。

## 机器契约

- `schemas/v2/contract-index.json` 锁定路径、所有权、逻辑模型和 profile 物理布局。
- `schemas/v2/document-contracts.json` 锁定 `schema_version: 2` 文档的必填字段和枚举。
- `../scripts/validate_frontend_delivery_v2.py` 使用 Python 标准库校验契约、PoMaster manifest 和单份 JSON-compatible 文档。

```text
python <component>/scripts/validate_frontend_delivery_v2.py
python <component>/scripts/validate_frontend_delivery_v2.py --document-type blueprint-baseline --document outputs/frontend/00_input/blueprint-baseline.yaml
```

校验失败必须阻止后续写入或状态提升。项目模式同时检查当前 profile、required UIUX source、delta/receipt 配对、Anatomy digest、14 章、trace path 与 Ready 模块完整性。验证器只验证契约，不批准 BP 决定、exception、profile 或后端基线。

## 状态与 profile 不变量

- BP 六维状态必须原样保留：coverage、evidence、applicability、maturity、approval、effective 互不推导。
- Feedback 使用 `open / awaiting-response / answered-pending-normalization / resolved / accepted-risk / deferred / superseded / stale / conflict`。
- Readiness 按 `uiux / frontend / backend-dependency / test` 分开；安全、授权、合规与数据完整性红线不可 exception。
- Backend operation 使用 `proposal / confirmed / baseline / changed`；`baseline` 必须有 Backend/API owner、版本与批准证据。
- UI/UX provider 可选，但 provider-neutral `08_uiux-functional-spec.yaml` 必需并覆盖每个页面。Ready 模块关联页面的工作上下文、信息架构、布局、业务/请求/编辑/模式状态、权限、反馈恢复、键盘可访问性与验收不得为 gap 或空值；授权回执同时绑定 readiness 与 UIUX SHA-256。
- `light / full / multi-module` 只改变物理拆分，八类过程语义和七类交付语义始终完整；用户确认或明确覆盖 profile 前不得编译最终交付。
- 三种 profile 都必须生成完整、自包含、不可直接编辑的 `outputs/FRONTEND-ANATOMY.md`。
