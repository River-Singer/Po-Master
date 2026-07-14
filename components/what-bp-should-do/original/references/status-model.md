# 状态模型：六维状态（取代"已有 = 已确认"，分离审批与生效）

> v0.3 用四维状态废除了"已有=已确认"。v0.4 再加两维 **approval（审批）** 与 **effective（生效）**，彻底分离"内容存在 / 内容可信 / 经过确认 / 批准生效"——解决"本来没通过，AI 自动标通过"。**这是全 skill 唯一的状态模型，不与任何文件并存。**

每个**原子 claim**（见 `atomic-claims.md`）和每个**章节/对象**都打这六个维度。六维相互独立，不可互相推导。

---

## 一、六维状态

### 1. coverage_status（覆盖度）—— 有没有、全不全
| 值 | 含义 |
| --- | --- |
| `missing` | 完全没有内容 |
| `partial` | 有主题但必填字段不全（缺哪些见 `definition-of-complete.md`） |
| `complete` | 必填字段齐全 |

### 2. evidence_status（证据状态）—— 可不可信、谁说的  ★ 决定正文标签（7 值）
| 值 | 含义 | 典型权威 |
| --- | --- | --- |
| `unsupported` | 无来源 / 来源不可追溯 | — |
| `reported` | 有人陈述过，未经正式确认（单人访谈、一线描述） | B/C |
| `documented` | 文件中有记录（草稿、历史文档），但未经负责人确认 | C |
| `corroborated` | 多个独立来源一致，但尚未正式签字 | B |
| `confirmed` | 业务正式确认 / 生效中正式制度、合同、法规 / 已签署基线 | A |
| `inferred` | AI 根据上下文推导，无直接证据 | D |
| `conflicting` | 不同来源说法不一致 | — |

### 3. applicability（适用性）—— 本场景要不要
`required` / `conditional`(条件须写明) / `not_applicable`(须有证据) / `deferred`(本期不做) / `out_of_scope`。

### 4. maturity（成熟度，claim/对象级，5 命名值）—— 离可交付还差多远
`discovery` / `blueprint` / `functional_design` / `dev_ready` / `accepted`。
> 每功能另有独立的 **readiness**（见 `dev-readiness.md`），与 maturity 分层不混用。
> **maturity ≠ 项目阶段**：项目阶段是 `project_stage` D0~D5（见 `background-discovery.md` §6），二者映射（项目级阶段 → 该阶段下 claim/对象的典型 maturity）：
>
> | project_stage | 典型 maturity | 说明 |
> | --- | --- | --- |
> | D0 原始调研 | discovery | 刚发现，原始素材 |
> | D1 现状分析 | discovery | AS-IS、根因 |
> | D2 业务蓝图 | blueprint | TO-BE 蓝图级 |
> | D3 功能设计 | functional_design | 功能/页面/状态/规则 |
> | D4 研发就绪 | dev_ready | 字段/规则/接口齐全 |
> | D5 验收就绪 | accepted | 已验收 |
>
> claim/对象的 `maturity` 字段统一用 5 命名值；`project_stage` 用 D0~D5，键名不混用。

### 5. approval_state（审批状态）★ v0.4 新增
| 值 | 含义 |
| --- | --- |
| `draft` | 草稿 |
| `pending_review` | 待审核 |
| `reviewed` | 已审阅（≠批准） |
| `approved` | 已批准 |
| `rejected` | 已否决 |
| `superseded` | 已被新版本替代 |

### 6. effective_state（生效状态）★ v0.4 新增
| 值 | 含义 |
| --- | --- |
| `not_effective` | 未生效 |
| `effective` | 生效中 |
| `expired` | 已过期 |
| `withdrawn` | 已撤回 |

---

## 二、`【已确认】` 的严格条件（核心规则）

**正文打 `【已确认】` 须同时满足：**
1. `evidence_status = confirmed`（权威 A 或业务负责人确认）；
2. 来源**未废止、未过期**（`effective_state = effective`，注意生效日期/版本）；
3. **未被更高权威或更新来源推翻**（`approval_state ≠ superseded/rejected`，无 conflicting 更优一方）；
4. **高风险对象**（公式/口径/价格/审批/权限/接口/验收，见 `evidence-gate.md`）还须 `approval_state = approved` 且 `effective_state = effective`（见 `approval-and-effectiveness.md`）。

> 任何 `reported/documented/corroborated`（哪怕文档白纸黑字写了）一律不得标 `【已确认】`，只能标 `【已陈述·待确认】`。

---

## 三、evidence_status → 正文标签 映射

| evidence_status | 正文标签 | 附录 |
| --- | --- | --- |
| `confirmed` | `【已确认】`（高风险还需审批+生效） | — |
| `corroborated` | `【已陈述·待确认】`(多源一致) | A |
| `documented` | `【已陈述·待确认】`(见文件) | A |
| `reported` | `【已陈述·待确认】` | A |
| `unsupported` | `【待核来源】` | A |
| `inferred` | `【推断】` | D |
| `conflicting` | `【信息冲突】` | C |

> 按内容性质另有：`【信息缺失】`(coverage 关键缺失)→B；`【风险-Px】`→E；`【建议】`/`【建议深入调研-Px】`→G/F；v0.4 新增 `【待审核】`/`【有条件通过】`/`【阻断】`(见下)。优先级 P0/P1/P2/P3。

### 审批/生效相关标签（v0.4 新增，由 approval/effective 触发）
- `【待审核】`：approval=pending_review（已形成但无审批结论）
- `【有条件通过】`：approval=approved 但带条件（条件未满足前不得进"已批准/已生效"）
- `【阻断】`：缺失导致无法继续设计/开发（见 `dev-readiness.md`）

---

## 四、coverage × evidence 常见组合处理

| coverage | evidence | 处理 |
| --- | --- | --- |
| `complete` | `confirmed` | 进正文，`【已确认】`（高风险另需审批+生效） |
| `complete` | `reported/documented/corroborated` | 进正文，`【已陈述·待确认】`，附录 A |
| `partial` | reported 类 | 已有部分进正文，缺字段标 `【信息缺失】`，附录 B |
| `missing` | — | 占位"本节待补充"+`【信息缺失】`，附录 B（高价值→F） |
| any | `conflicting` | `【信息冲突】`，附录 C，按权威裁决 |
| any | `unsupported` | `【待核来源】`，附录 A |

---

## 五、来源权威等级（冲突裁决，详见 `mapping-rules.md`）

| 等级 | 来源 |
| --- | --- |
| **A** | 生效中正式制度/合同/法规；已签署蓝图/确认纪要；业务负责人明确确认 |
| **B** | 当前系统实际操作与数据样本；业务负责人非正式确认；多独立来源一致 |
| **C** | 一线人员访谈；历史/草稿文档 |
| **D** | AI 推断 |

冲突：高等级覆盖低等级；同等级→`【信息冲突】`交业务裁决；新版本/新生效日期优于旧的；始终记录裁决人。

---

## 六、状态跃迁只能由人工记录驱动（★ v0.4 最高规则）

AI **无权**完成下列跃迁——只能识别材料中是否存在确认/审批记录（详见 `approval-and-effectiveness.md`）：
- 待确认 → 已确认（**evidence 维度**：须业务负责人确认/签字）
- 待审核 → 已批准（**approval_state 维度**：须 APR-xxx 记录）
- 待验收 → 已通过（**maturity/readiness 维度**：`maturity: dev_ready→accepted` / `readiness: Dev Ready→Accepted`，须验收记录或 Golden Sample 业务确认；**非** approval/effective 维度）

跃迁必须绑定可追溯的人工记录。状态链（链中"证据已确认"= evidence=confirmed，**不等于**正文标签【已确认】）：
```
信息缺失 → 来源陈述 → 待确认 → 证据已确认 → [高风险: 待审核 → 有条件通过/已批准] → 已生效
(coverage)  (evidence)            (evidence=confirmed)    (approval_state)            (effective_state)
```
- **非高风险**：证据已确认 + effective=effective → 正文【已确认】。
- **高风险**：证据已确认 → 正文【待审核】；须 approval=approved + effective=effective 才升【已确认】（见 `approval-and-effectiveness.md` §8）。

---

## 七、与旧规则/各门的关系

- v0.3 四维 → v0.4 六维（+approval +effective），evidence 由 5 值扩为 7 值；`【已确认】`条件更严。
- Evidence Gate（`evidence-gate.md`）：高风险对象无证据不得生成正式内容。
- Approval Gate（`approval-and-effectiveness.md`）：审批/生效状态机 + 跃迁规则。
- 迁移要点不变：`已有`只代表 coverage≠missing；是否 `【已确认】`看 evidence（+高风险的 approval/effective）。
