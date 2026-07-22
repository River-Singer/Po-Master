# 状态标记与人类交付

六维状态存在于 working machine sources。唯一人类 handoff 采用干净正文，不在每段内联 `[E-xxx]` 或 `【状态】`。

## Machine labels

使用 `status-model.md` 的原始枚举，不发明并行状态：

- coverage：missing / partial / complete
- evidence：unsupported / reported / documented / corroborated / confirmed / inferred / conflicting
- applicability：required / conditional / not_applicable / deferred / out_of_scope
- maturity：discovery / blueprint / functional_design / dev_ready / accepted
- approval：draft / pending_review / reviewed / approved / rejected / superseded
- effective：not_effective / effective / expired / withdrawn

## Human rendering

- 正文只写 approved/effective baseline，连续、专业、可阅读。
- 单独章节呈现 candidate、pending decision、gap、conflict、risk 和 superseded 摘要。
- 文末证据矩阵关联 `结论 ID → claim → evidence → approval`；不要在正文散布证据码。
- AI 推断使用 `INF-`，建议使用 `REC-`，不得混入事实 `E-/CLM-/APR-`。
- P0/P1/P2/P3 只表示业务影响优先级，不表示技术 readiness。

## ID prefixes

`E-` evidence、`CLM-` claim、`APR-` approval、`DEC-` decision、`GAP-` gap、`CONFLICT-` conflict、`INF-` inference、`REC-` recommendation，以及业务对象的 `ACTOR-/GOAL-/PROC-/RULE-/STATE-/OBJ-BIZ-/AC-BIZ-`。

ID 一旦发布不得换义或复用。合并时保留 `merged_into`，替代时保留 `supersedes`。
