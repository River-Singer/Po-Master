# BP Blueprint v1 文档与机器结构

机器 working sources 是维护事实源；`.trellis/spec/guides/product/BP-BLUEPRINT.md` 是唯一自包含人类 handoff。不要维护第二份 Markdown 正文，也不要把 working sidecar 当作额外交付。

## Locked output tree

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

## Human handoff manual

`.trellis/spec/guides/product/BP-BLUEPRINT.md` — 唯一自包含的人类 handoff 手册，由 `bp_contract.py compile` 从 `outputs/bp/10_working/**` 机器源确定性编译，携带 3 字段 YAML frontmatter(`id`/`owner`/`authority`/`status`)+ `POMASTER-GENERATED` 标记 + `Source-Digest` + `Body-SHA256`。**machine payload、maintenance receipt、decision-deltas 仍在 `outputs/bp/**` 下,只有人类手册文件搬到 spec/guides/。**

## Machine blueprint

`bp-blueprint.yaml` 至少包含：

- `schema_version`、`document_type: bp-blueprint`、`authority: bp-owner`；
- blueprint `id/version/sha256/issuer/issued_at/approval_state/effective_state`；
- 非空 `scope_ids`；
- 每个稳定语义 ID 的六维状态；
- 非空 `semantic_model`；
- provenance、evidence refs、decisions、gaps 和 traceability；
- candidate/baseline 分离。

允许的业务语义集合以 `bp-machine-contract-v1.md` 为准：modules、actors、goals、triggers、contexts、objects、actions、preconditions、rules、states、authorities、side_effects、failures、permissions、audits、volumes、acceptances、processes、capability_scopes、platform_constraints、work_environment_constraints、external_system_expectations。`modules` 只表示业务能力分组，不表示代码包、页面模块或部署单元。

不得包含页面、路由、布局、视觉/交互状态、API transport、代码坐标或物理数据设计。

## Decision delta

正式 delta 必须包含 base blueprint version/hash、delta ID/version、authority、owner、approval ref/time、affected IDs、changes、exceptions、supersedes 和 resolution refs。裸聊天或答复文档不是 delta。BP 只发布 delta；消费 acceptance receipt 由下游组件在自己的输入根生成。

## `BP-BLUEPRINT.md`

按以下稳定章节确定性生成：

1. 文档身份、版本、authority、approval/effective 状态和目录。
2. 管理摘要、业务背景、目标、范围和非范围。
3. 参与者、权责、上下文和业务边界。
4. AS-IS 基线；明确已知、未知和冲突。
5. TO-BE：分开呈现 approved baseline、candidate、pending decision。
6. 业务流程、场景、规则、状态、失败和补偿语义。
7. 业务对象、权限语义、审计、业务量和逻辑外部系统期望。
8. 业务验收、业务完整性和阻断。
9. 决定、风险、假设、依赖、缺口和变更影响。
10. 证据目录、结论—证据矩阵和输入反向映射。

正文采用干净、可读的业务叙述；不要在每段内联证据码或状态标签。每个稳定结论通过文末矩阵关联 evidence/claim/approval。候选、冲突和缺口必须位于明确章节，不能伪装成 baseline。

## 编译规则

- 从 working sources 全量重建 Markdown 和 published blueprint。
- 在生成标记与 source digest 中声明只读；检测直接编辑。
- 默认 dry-run；confirm 后原子写入；相同输入产生相同 bytes。
- 任何引用、authority、状态、hash、孤立节点或禁止字段错误都阻断发布。
- 输出目录不得出现第二份人类 Markdown handoff。

可执行机器契约见 `bp-machine-contract-v1.md`。
