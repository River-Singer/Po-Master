# 原子 Claim：结构化抽取的最小单位

> 旧做法以"自然段"为分类单位，会丢信息——一句话常含多个事实。本文件规定：**最小处理单位 = 原子 claim（一条不可再分的事实/判断）**，而非段落。

## 一、为什么不是"逐段分类"

> "现在由业务专员从 Excel 里整理数据，经理审批后再发给财务，因为系统里看不到当前状态，所以经常催问。"

这一句至少含 **8 个原子事实**：一个角色、一个现状流程、一个使用工具、一个审批规则、一个数据流转、一个痛点、一个状态可见性需求、一个等待/通知问题。若整段只归为 `process`，其余 7 条全部丢失。

**正确流程：**
```
原始段落 → 拆成原子 claim → 每个 claim 单独分类 → 一个 claim 允许映射多个章节
```

## 二、Claim 分类 taxonomy（34 类）

按需取一个或多个。这套覆盖 25 章所需的全部信息类型。

| 类别 | claim_type |
| --- | --- |
| 背景与目标 | `background` `objective` `metric` |
| 范围 | `scope` `out_of_scope` |
| 组织与角色 | `stakeholder` `responsibility` |
| 规则与决策 | `policy` `decision` `constraint` `assumption` `dependency` `risk` |
| 需求 | `requirement` `solution_request`（业务直接给的解决方案，非真实需求） |
| 业务逻辑 | `business_rule` `process` `scenario` `exception` `state` |
| 数据 | `data_object` `data_field` `data_quality` |
| 集成 | `interface` |
| 横切 | `permission` `notification` `audit` `report` |
| 非功能/交付 | `non_functional` `migration` `acceptance` |
| 过程产物 | `pain_point`（痛点，常转为 requirement） `issue`（待确认） `recommendation`（优化建议） |

## 三、Claim schema

```yaml
- claim_id: CLM-014
  source_ref: INT-002@00:18:35          # 来源定位（访谈号/文件#锚点 + 时间戳）
  raw_span: "因为系统里看不到当前状态，所以经常催问"   # 原文片段
  claim: 当前处理状态对业务人员不可见              # 规范化事实（不改原义）
  claim_type:
    - pain_point                          # 注：pain_point 视作 issue/recommendation 的前置，可用 requirement 表达
    - requirement                         # 状态可见性需求
  entities:                               # 关联对象 ID
    - ROLE-001
    - STATE-???
  evidence_status: reported               # 见 status-model.md（可信度由 evidence_status 表达，不单列 confidence）
  coverage_status: partial
  applicability: required
  maturity: discovery
  approval_state: pending_review        # v0.4，见 approval-and-effectiveness.md
  effective_state: not_effective        # v0.4
  evidence_refs: [E-014]                # v0.4，片段级证据编号（见 traceability.md）
  inference_allowed: true               # v0.4，该类内容是否允许推断（见 inference-matrix.md）
  related_sections:                       # 允许多章节
    - "5.9"   # 痛点
    - "6.2"   # 原始需求
    - "10.x"  # 功能（状态可见）
    - "17.2"  # 待办/通知
  questions:                              # 该 claim 衍生的待确认
    - "状态不可见具体指哪几个环节？"
```

> `source_ref` 必须可回溯（见 `traceability.md`）。`evidence_status` 决定正文标签（见 `status-model.md`）。

## 四、多事实拆分示例

原文：*"现在由业务专员从 Excel 里整理数据，经理审批后再发给财务，因为系统里看不到当前状态，所以经常催问。"*

拆出的原子 claim（示例）：
| claim_id | claim | claim_type | related_sections |
| --- | --- | --- | --- |
| CLM-001 | 业务专员负责整理数据 | responsibility | 4.3 |
| CLM-002 | 现状流程：专员整理→经理审批→发财务 | process | 5.3/5.4 |
| CLM-003 | 使用 Excel 整理 | (工具，归 process 数据流转) | 5.7 |
| CLM-004 | 经理审批为必经环节 | business_rule | 11/15 |
| CLM-005 | 数据由专员→经理→财务流转 | process(数据流转) | 5.7 |
| CLM-006 | 系统看不到当前状态 | pain_point→requirement | 5.9/6.2 |
| CLM-007 | 经常催问（等待/通知缺失） | pain_point | 5.9/17.2 |
| CLM-008 | 需要状态可见 + 处理进度通知 | requirement | 10.x/17.2 |

## 五、抽取规则

1. **先拆再分类**：每句话拆到原子事实，再给每个 claim 分类，不要先给整段一个类。
2. **一 claim 多类型、多章节**：允许。`claim_type` 是数组，`related_sections` 是数组。
3. **区分 `solution_request` 与 `requirement`**：业务说"加个按钮"是 `solution_request`，要继续追问真实 `requirement`（目标/场景/没有它的后果）。
4. **区分 AS-IS 与 TO-BE**：现状事实标 `maturity: discovery` 且映射到第 5 章；期望/目标映射到第 6/7 章。
5. **保留原文 `raw_span`**，规范化 `claim` 不得改变原义（口语→专业可，改义不可）。
6. **不可追溯的 claim**：`evidence_status: unsupported`，正文标 `【待核来源】`。
7. **不得虚构 claim**：只能从材料抽取；推导出的标 `evidence_status: inferred`。

## 六、与下游衔接

- → `mapping-rules.md`：claim_type × 内容 → 决定主章节与关联对象。
- → `definition-of-complete.md`：claim 聚合成对象（流程/规则/接口…）后，按对象 DoC 判 complete/partial。
- → `traceability.md`：每个 claim 必须能正向（→正文）和反向（→来源）追踪。
