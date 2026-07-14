---
name: what-bp-should-do
description: "专给业务产品(BP)使用：把半成品的业务调研/设计文档（或访谈转写稿/纪要）经 背景建模→证据→原子claim→业务知识→文档视图 管线，整理成专业的、可追溯、可审计的《业务调研与产品蓝图设计文档》（Markdown）。六维状态(含审批/生效)严格区分 已确认/已陈述·待确认/推断/冲突/待核来源/缺失/待审核/阻断；五道质量门(背景/证据/推断/审批/就绪)防幻觉；正文用 [E-xxx] 引用 + 证据目录 + 结论矩阵，支持人工审计。Use when the user wants to turn a draft business blueprint/PRD/design doc, interview transcript, or rough research notes into a structured, professional, traceable business blueprint document with anti-hallucination gates and field-level gap analysis. v0.6 adds per-page 系统详设 output (clean body; default for structured spec inputs). v0.9 upgrades to a two-layer doc (business-blueprint layer + detailed-design layer; process-before-feature), with provenance-type tags, per-role readiness gates, and domain-model-as-candidate. v0.10 adds fragment-level evidence with bidirectional tracing, candidate-vs-baseline separation, global unique IDs, and a three-view split for heavy docs."
---

# what-bp-should-do — BP 业务调研文档整理与审计 Skill

把一份**半成品业务调研/设计文档**（或访谈转写稿、纪要、零散材料），整理成专业、可读、**可追溯、可审计、防幻觉**的《业务调研与产品蓝图设计文档》（Markdown）。

> v0.4：在 v0.3（四层管线 + 字段级 DoC + 双向追踪）基础上，补齐 log-02 三大能力——**项目背景建模（搞懂是什么项目）/ 防幻觉五道门（结论能不能下、能不能标通过）/ 证据引用体系（人能不能审计）**。
>
> v0.5：输出契约收紧为**单文档交付**——新增硬规则 **R0-5**（最终只交付一份 Markdown、开头必有目录索引、附录全部并入同一文档、中间/分模块文件须合并删除）；附录由 A~I 扩展为可续 **J 模块验收清单 / K 骨架模块验收 / L 业务确认表**（大型项目，均为同文档子节）；固化验收清单统计口径（主状态互斥求和、阻断为并集·重叠维度）。
>
> v0.6：新增**文档类型**分流——结构化规格输入（OpenSpec spec.md 等）默认产出 **系统详设 per-page**（逐页面×5 节 + 数据字典，正文干净）；访谈/草稿输入仍走业务蓝图（审计型）。新增硬规则 **R0-6**（正文只放已确认/源断言，未确认移末尾附录；正文零证据码零标签）+ **spec-source 信任层**（设计类内容放行进正文，高风险类仍受 R0-1 管）。
>
> v0.7：per-page 系统详设新增**提交前审核清单**（`document-structure.md`）——逐页自检 ①功能清单 ②交互效果(触发→页面变化) ③数据字典属性(含多语言齐备) ④公式清单与字段映射(计算密集域) ⑤概要原型(Mermaid/结构化文字+附录溯源) ⑥报表字段清单 ⑦高风险不越权；任一不过**返工该页**、未过不得提交。7 问为通用检查、过滤项目 specifics。
>
> v0.8：提交前审核清单扩为 **9 问**——新增 ⑧**涉外部系统时必出 Mermaid 集成泳道图**（BP 明确不涉则放过）、⑨**数据表归纳**（AI 据各页数据字典与功能主动归纳实体/表结构，单列「§数据设计」、标注待业务确认，勿等 BP 提供）。文档骨架新增 §5 数据设计。
>
> v0.9：系统详设升级为**两段式**（业务蓝图层 + 产品功能详设层）——**流程在前功能在后**。新增 **R0-9**（模块详设前须先建业务蓝图层：调研结论/上下文角色/AS-IS/TO-BE 端到端流程与场景/流程—功能映射；菜单归信息架构、通用能力后置、模块按业务能力分组如变更评估合并）；补 **R0-7** 文档身份与按角色就绪门禁（草案/研发未就绪/UIUX·Frontend·Backend Ready）、**R0-8** 领域候选非物理（台账拆实体、物理表移技术附录）、**R0-6 出处类型**（业务原文/AI归纳/产品建议/经验补充）、**R0-5 单一交付集**。骨架见 `document-structure.md` 末尾。
>
> v0.10：减负 + 证据细化 + 候选/基线分离 + 变更闭环。新增 **R0-10（证据片段级 + 双向追踪 + 附录 I 反向映射）**、**R0-11（候选 vs 基线章节级分离 + 全局唯一 ID）**；R0-3 强化（Background Card 前移§1 后作强制门禁）；R0-6 出处类型"业务原文"→"**源材料记载**"+证据状态 4 级（源材料记载/多源一致/业务已确认/已批准生效）；**三视图交付**（主文档过载时拆 业务蓝图书 / 功能设计说明书 / 证据与缺口审计册）；业务确认记录完整字段 + 变更影响矩阵闭环。

## 核心原则（不可妥协）

> AI 负责**抽取、整理、结构化、发现缺口、提问**；**事实/规则/决策/审批由人工**；**需求价值与产品边界由产品判断**。**绝不虚构；绝不把"材料里有"当"已确认"；绝不自补公式/审批；绝不用外部联网补项目事实。**

## 何时使用

- 用户给了（半成品）业务调研/设计文档、业务蓝图/PRD 草稿、访谈纪要或转写稿，想产出专业结构化文档。
- **前提**：输入已是文字（草稿/纪要/转写稿）。非文本（pdf/pptx/xlsx/图片）解析见 `BACKLOG.md`，暂需转文本或人工补录。

## 工作流（Phase 0~6，7 相位 + 5 道横切质量门）

```
Phase 0  Background   定项目背景       → background-discovery.md（预读→画像→最小15问→Background Card→B0~B4 门禁）
Phase 1  Evidence     取材             → intake-and-mapping.md（文本提取；非文本→待办）
Phase 2  Claims       原子抽取+六维状态 → atomic-claims.md + status-model.md（34类；coverage/evidence/applicability/maturity/approval/effective）
Phase 3  Knowledge    映射+构建对象    → mapping-rules.md（决策表多映射；来源权威裁决）
Phase 4  Views        生成正文+附录    → document-structure.md + labels-and-marking.md + traceability.md（[E-xxx]引用+附录 A~L：核心 A~I，大型项目续 J/K/L）
Phase 5  Audit        字段级完成度+就绪 → definition-of-complete.md + gap-checklist.md + gap-taxonomy.md + dev-readiness.md
Phase 6  Iterate      迭代闭环         → iteration-loop.md（答复→更新→影响分析→新版本）

横切五道门（贯穿各相位，见各门 reference）：
  Background Gate(Phase0) · Evidence Gate(Phase2-4) · Inference Gate(Phase2-4)
  · Approval Gate(Phase4-6) · Readiness Gate(Phase5)
全程硬门禁：hard-rules.md（最高规则 R0-1~R0-6 + 14 条）
```

### 各相位要点

**Phase 0 — Background Discovery** ★：先预读形成项目画像（附证据+置信度），只对关键未知问最小 15 问，人类确认后生成 **Project Background Card**（业务域/子域/产品形态/网络环境/用户/流程边界/阶段/裁决人等 14 节）。按背景成熟度 **B0~B4** 决定能做到哪步（未达 B2 不映射、未达 B3 不出正式正文）。→ `background-discovery.md`

**Phase 1 — Evidence**：读取材料（docx/md/txt），保留层级与表格，编号来源 `INT-/DOC-/IMG-`。→ `intake-and-mapping.md`

**Phase 2 — Claims** ★：以**原子 claim**（非段落）按 34 类拆分，填 claim schema（含 `evidence_refs[E-xxx]`）；打**六维状态**。`【已确认】` 仅当 evidence=confirmed（高风险另需 approval+effective）。→ `atomic-claims.md`、`status-model.md`

**Phase 3 — Knowledge**：按映射决策表落章节与对象，允许多映射；冲突按权威(A>B>C>D)裁决。→ `mapping-rules.md`

**Phase 4 — Views**：先出覆盖度报告交确认，再生成**正文**（标签克制，关键结论用 `[E-xxx｜状态]` 引用）+ **附录 A~L**（核心 A~I；大型/多模块项目续 J 模块验收清单 / K 骨架模块验收 / L 业务确认表，见 `hard-rules.md` R0-5）。→ `document-structure.md`、`labels-and-marking.md`、`traceability.md`

**Phase 5 — Audit** ★：六层粗查 + 字段级 DoC（partial 列缺字段）+ **研发就绪**（每功能 readiness，可 `blocked`）+ Golden Sample。缺口按 ~14 类分型进附录。→ `definition-of-complete.md`、`gap-checklist.md`、`gap-taxonomy.md`、`dev-readiness.md`

**Phase 6 — Iterate**：业务答复→更新 claim/关 ISSUE→影响分析→更新流程/规则/功能/验收→重跑审计→新版本。→ `iteration-loop.md`

### 五道门（防幻觉，详见各 reference）

- **Background Gate**：无 Background Card 不准正式映射（`background-discovery.md`）。
- **Evidence Gate**：每类内容最低证据；高风险对象(公式/口径/权限/审批/接口/验收) `generation_permission`，无证据只出骨架/待确认（`evidence-gate.md`）。
- **Inference Gate**：禁止推断矩阵 + AI 输出权限表（`inference-matrix.md`）。
- **Approval Gate**：AI 不能 待确认→已确认/待审核→已批准/待验收→已通过；审批须 APR 记录（`approval-and-effectiveness.md`）。
- **Readiness Gate**：每功能就绪级 + Golden Sample，可阻断（`dev-readiness.md`）。
- 外部知识：默认禁联网补事实（`external-knowledge-policy.md`）。

## 输出契约（v0.6，单文档交付 · 见 `hard-rules.md` R0-5/R0-6）

- **先选文档类型**（见 `document-structure.md`、`background-discovery.md` §六）：输入为结构化规格（OpenSpec spec.md 等）→ **系统详设 两段式**（业务蓝图层 + 产品功能详设层；流程在前功能在后 R0-9；正文干净 + 出处类型 R0-6）；输入为访谈/草稿 → 业务蓝图（25 章，审计型）。**选错类型 = 结构错**。
- **最终交付 = 且仅 = 一份 Markdown**：`业务调研与产品蓝图设计文档_<主题>.md`。输出目录最终**只含这一份文件**，不得散落多个 `.md`。
- **开头目录索引**：封面之后、正文之前，自动生成锚点目录（覆盖主要章节 H1–H3 与全部附录），便于导航与审计定位。
- **结构** = 封面 + **目录索引** + 文档治理(0章) + 正文(1~25 章) + AI 分析附录。
- **附录全部并入同一文档**（不拆独立文件）：核心 **A~I**（见 `labels-and-marking.md`）；大型/多模块项目可续：
  - **J 模块验收清单**（字段/规则级验收项 + 状态 + 证据；待确认/缺失项验收标准写「待业务定义」）
  - **K 骨架/半骨架模块验收**（缺失项一律=「精确业务提问」，**禁编**字段/算法/布局）
  - **L 业务确认表**（冲突裁决 / 待确认 / 阻断缺口，可打印逐条勾，供业务填回，驱动 Phase 6 迭代）
- **正文关键结论带 `[E-xxx｜状态]`**；文末证据目录 + 结论—证据矩阵 + 审计视图。
- **流程图**：简单 Mermaid；复杂流程先 Process IR 过门禁再渲染。
- **附录开头放"整体完整度打分表"**（含 readiness blocked 计数）。**验收清单统计口径**：主状态四态（ready/待确认/缺失/冲突）互斥、其和=合计；**阻断为并集·重叠维度**（凡阻断开发项均计入"其中·阻断"，可与缺失/待确认/冲突重叠，不入合计求和）——多份子节口径须一致、可横向比较。
- **合并与清理**（大型项目分模块/分阶段起草时）：交付前必须把所有分模块/中间草稿文件合并入主文档（去重首行标题、标题降级后嵌入对应附录子节），**删除中间文件**，确保输出目录最终只剩唯一一份蓝图 `.md`。

## 确定性边界与待办

- 本 skill 把规则精确到 schema/决策表/字段清单/权限表/状态机，使 AI **高度确定**执行；真正机器校验需代码 → `BACKLOG.md`。
- v0.4 仅产 Markdown（Word 导出/非文本解析/校验器见 BACKLOG）。

## 参考文件索引

| 文件 | 用途 |
| --- | --- |
| `references/background-discovery.md` | Phase 0：Background Card、最小15问+分层库、B0~B4、阶段/文档配置/适用性 |
| `references/intake-and-mapping.md` | Phase 1：取材、原子 claim、覆盖度报告 |
| `references/atomic-claims.md` | Phase 2：原子 claim、34 类、六维状态字段 |
| `references/status-model.md` | Phase 2：六维状态、`【已确认】`条件、状态跃迁规则 |
| `references/mapping-rules.md` | Phase 3：映射决策表、字段/规则去向、权威裁决 |
| `references/document-structure.md` | Phase 4：文档类型（业务蓝图 / 系统详设两段式）+ 25 章结构 + per-page 5 节模板 + **两段式骨架（v0.9）** + **三视图/TO-BE分节/AS-IS待验证/全局ID（v0.10）** + 模块模板 + 编号 |
| `references/labels-and-marking.md` | Phase 4：12 标签、P0-P3、状态链、引用语法、附录 A~L（核心 A~I + 可选 J/K/L） |
| `references/traceability.md` | Phase 4：citation 体系、证据目录、结论矩阵、审计视图 |
| `references/evidence-gate.md` | 门：内容最低证据、高风险对象 generation_permission |
| `references/inference-matrix.md` | 门：禁止推断矩阵、AI 输出权限表 |
| `references/approval-and-effectiveness.md` | 门：approval/effective 状态机、AI 不跃迁、APR |
| `references/dev-readiness.md` | 门：每功能就绪、Golden Sample、阻断 |
| `references/external-knowledge-policy.md` | 门：默认禁联网补事实 |
| `references/definition-of-complete.md` | Phase 5：各类对象字段级 DoC |
| `references/gap-checklist.md` | Phase 5：六层粗查 + DoC + 就绪 + 打分表 |
| `references/gap-taxonomy.md` | Phase 5：~14 种缺口类型 |
| `references/flowcharts.md` | 流程图：Mermaid/PlantUML、复杂流程强制 IR |
| `references/deep-dive-guide.md` | 6 类深挖信号 + 优化建议维度 |
| `references/hard-rules.md` | 最高规则 R0-1~R0-11（R0-5 单一交付集 / R0-6 正文干净+出处类型+证据状态4级 / R0-7 身份与按角色就绪门禁 / R0-8 领域候选非物理 / R0-9 流程在前 / R0-10 证据片段级+双向追踪 / R0-11 候选vs基线+全局唯一ID）+ 14 条硬规则 + 自检 |
| `references/iteration-loop.md` | Phase 6：答复→更新→影响分析→新版本 |
| `BACKLOG.md` | 待办：非文本解析/大文档分片/校验器/Word 导出 |
