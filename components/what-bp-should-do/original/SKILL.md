---
name: what-bp-should-do
description: "把访谈、纪要、制度、草稿和业务样本编译为可追溯、可审批、可发布的权威业务蓝图。用于业务背景、证据、原子 claim、业务语义、业务缺口、业务决定、批准/生效和变更影响；不产出页面/UI、API transport、代码或物理数据设计。"
---

# what-bp-should-do — BP Blueprint v1

把异构业务材料编译为一个权威、版本化、可审计的业务蓝图。只拥有业务事实与业务决定；把技术实现留给下游工程组件。

## 硬边界

必须：

- 先建立 Background Card，再抽取证据和原子 claim。
- 为每个 claim 与业务对象维护六维状态：`coverage_status`、`evidence_status`、`applicability`、`maturity`、`approval_state`、`effective_state`。
- 分离已确认基线、候选和待裁决内容。
- 保留片段级证据、稳定 ID、双向追踪、业务缺口、批准/生效记录和变更影响。
- 只判定业务完整性与业务就绪；缺少正式业务决定时 fail closed。

禁止：

- 设计页面、路由、菜单、布局、组件、视觉、交互或 UI 状态。
- 定义 HTTP method/path、request/response schema、错误码、重试、幂等或其他 API transport 契约。
- 设计代码坐标、模块结构、物理表、索引、缓存、消息队列、部署或测试实现。
- 宣布 UIUX、Frontend、Backend 或 Test readiness。
- 把原始聊天、批量答复、AI 推断或外部知识直接提升为业务事实。

BP 可以记录下游必须保留的业务约束：参与者、目标、触发、上下文、业务对象/动作、前置条件、规则、业务状态、权责、失败、权限语义、审计要求、业务量、业务验收、流程、能力范围、工作环境约束和逻辑外部系统期望。不得替下游选择实现形式。

## 唯一输出契约

维护模块化、JSON-compatible 的机器事实源；确定性编译一份自包含的人类交付。Markdown 不是第二事实源。

```text
outputs/bp/
├─ 00_input/
│  ├─ source-register.yaml
│  └─ normalized-evidence/
├─ 10_working/
│  ├─ 01_background-card.yaml
│  ├─ 02_claim-register.yaml
│  ├─ 03_business-semantic-model.yaml
│  ├─ 04_gap-conflict-register.yaml
│  ├─ 05_decision-register.yaml
│  ├─ 06_traceability-graph.yaml
│  └─ 07_business-readiness.yaml
├─ 30_publish/
│  ├─ bp-blueprint.yaml
│  ├─ decision-deltas/
│  │  └─ <delta-id>.yaml
│  └─ bp-maintenance-receipt.yaml
└─ 90_archive/
```

- `.trellis/spec/guides/product/BP-BLUEPRINT.md` 是唯一 canonical 人类 handoff。必须自包含目录、业务正文、证据摘要、缺口、决定、状态和追踪索引，并携带 4 字段 frontmatter、`Source-Digest` 与 `Body-SHA256`。
- 历史路径 `outputs/bp/BP-BLUEPRINT.md` 仅用于迁移识别；当前 compiler 不再写入或读取它。迁移完成后应归档或删除旧副本，禁止把它继续声明为当前事实。
- `outputs/bp/10_working/**` 是维护源，不作为额外人类交付。
- `outputs/bp/30_publish/bp-blueprint.yaml` 是下游唯一完整业务输入。
- `decision-deltas/<delta-id>.yaml` 只能由 BP 权威流程发布。消费方的 acceptance receipt 由对应 Frontend/Backend 输入目录拥有，BP 不生成或回写。
- `bp-maintenance-receipt.yaml` 是 latest compatibility view；不可变历史位于 `outputs/bp/30_publish/maintenance-events/<event-id>.yaml` 及其 typed `.receipt.yaml`。BP blueprint/guide hash 永远不注入 task/review；未变事实只推进 provenance，事实变化仍由 BP compiler 正常编译，并以 `evidence-advance`（显式 actor/reason + 批准收据为证据）入链。
- 官方 `compile --confirm` / `--promote` 之后再维护是合法变化（磁盘 = 工作源确定性编译）；手改发布物且与编译结果不符判 `TAMPER_SUSPECTED`。`draft`/`compiled` 候选在 `outputs/bp/20_candidate/maintenance-events/**` 维护独立的 `bp-blueprint-candidate` 链，不写发布物、不需要批准收据。
- 不在 `outputs/bp/**` 生成 Markdown。

执行机器发布、delta 校验和维护回执前，读取 `references/bp-machine-contract-v1.md`。使用 `scripts/compile_bp_blueprint.py`、`scripts/validate_bp_decision_delta.py` 与 `scripts/emit_bp_maintenance_receipt.py`；默认 dry-run，只有显式 `--confirm` 才写入。

`compiled` 候选提升为 `published` 只用 `scripts/compile_bp_blueprint.py --promote --approval-receipt <收据> --confirm`：收据必须绑定当前候选的语义指纹并已生效，脚本才会改写 Background Card 的三个状态字段并原子发布；业务内容不变的提升在维护链上只算 provenance 推进。

## 执行顺序

1. **Background**：预读材料，形成带证据和置信度的项目画像；只追问关键未知；确认 Background Card。见 `references/background-discovery.md`。
2. **Evidence**：登记来源，切分片段级证据，保留定位和原文。见 `references/intake-and-mapping.md`、`references/evidence-gate.md`。
3. **Claims**：拆成原子 claim，分配稳定 ID 和六维状态；禁止按段落粗分类。见 `references/atomic-claims.md`、`references/status-model.md`。
4. **Business model**：把 claim 映射为业务语义、流程、规则、状态、权责、约束和业务验收；分离候选与基线。见 `references/mapping-rules.md`。
5. **Gaps and decisions**：登记缺失、模糊、冲突、无证据、过期、范围和依赖问题；只由有权业务角色裁决。见 `references/gap-taxonomy.md`、`references/approval-and-effectiveness.md`。
6. **Business readiness**：检查范围、语义、规则、状态、权责、例外、业务验收与关键决定是否足以发布；只输出 business-ready / blocked 结论及原因。`07_business-readiness.yaml` 由 `scripts/derive_business_readiness.py --confirm` 从 gap 台账派生，编译时会重推并拒绝手写的 ready。见 `references/definition-of-complete.md`、`references/dev-readiness.md`。
7. **Trace and publish**：验证每个发布结论有来源、每个输入片段有归宿；生成机器蓝图和唯一 Markdown handoff。见 `references/traceability.md`、`references/document-structure.md`。
8. **Iterate**：业务答复先进入决定记录，再传播到 claim、语义模型、缺口、追踪和版本；生成新蓝图或正式 delta。见 `references/iteration-loop.md`。

## 发布门禁

仅当以下条件全部满足，才发布 `bp-blueprint.yaml`：

- 有 blueprint ID、version、hash、authority、issuer、issued_at、approval/effective 状态和非空 `scope_ids`。
- scope 内每个稳定语义 ID 都有六维状态。
- `semantic_model` 非空，且只包含业务拥有的集合。
- 每个 baseline 结论可追溯到证据或正式决定。
- 冲突、缺口、候选和阻断未被伪装成 confirmed/effective。
- 未出现前端、UI/UX、API transport、代码或物理数据设计字段。

正式 delta 必须绑定 base blueprint version/hash、delta version、authority、accountable owner、approval reference/time、affected IDs、changes、exceptions、supersedes 和 resolution refs。普通答复只能成为 BP 整理输入，不能直接成为 delta。

## Reference routing

- 背景：`background-discovery.md`
- 证据与外部知识：`intake-and-mapping.md`、`evidence-gate.md`、`external-knowledge-policy.md`
- 原子事实与状态：`atomic-claims.md`、`status-model.md`
- 映射与推断：`mapping-rules.md`、`inference-matrix.md`
- 批准与生效：`approval-and-effectiveness.md`
- 业务结构与完整性：`document-structure.md`、`definition-of-complete.md`、`dev-readiness.md`
- 缺口：`gap-checklist.md`、`gap-taxonomy.md`
- 追踪与标记：`traceability.md`、`labels-and-marking.md`
- 业务流程表达：`flowcharts.md`
- 深挖与迭代：`deep-dive-guide.md`、`iteration-loop.md`
- 总规则：`hard-rules.md`
- 机器契约与 CLI：`bp-machine-contract-v1.md`
- 后续增强：`BACKLOG.md`
