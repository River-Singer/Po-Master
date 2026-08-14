# 六维状态模型

每个原子 claim 和稳定业务语义对象都必须有六个独立维度。不得由一个维度推导另一个维度。

## 1. `coverage_status`

`missing | partial | complete`

描述必需业务信息是否齐全，不描述可信度。

## 2. `evidence_status`

`unsupported | reported | documented | corroborated | confirmed | inferred | conflicting`

- `reported`：有人陈述，未经正式确认。
- `documented`：材料有记载，未经正式确认。
- `corroborated`：多个独立来源一致，仍未正式确认。
- `confirmed`：有权业务角色正式确认，或来源本身是当前有效权威。
- `inferred`：AI 推导，只能作为候选。

## 3. `applicability`

`required | conditional | not_applicable | deferred | out_of_scope`

`not_applicable` 必须有证据；材料未提及不等于不适用。

## 4. `maturity`

`discovery | blueprint | functional_design | dev_ready | accepted`

保留该兼容枚举，但按业务含义解释：

- `discovery`：已发现，尚未形成蓝图候选。
- `blueprint`：已进入业务蓝图候选。
- `functional_design`：业务能力、流程、规则、状态和业务验收已定义。
- `dev_ready`：业务基线足以供下游工程分析，不代表任何技术端 ready。
- `accepted`：有正式业务验收/接受记录，不代表技术实现验收。

## 5. `approval_state`

`draft | pending_review | reviewed | approved | rejected | superseded`

## 6. `effective_state`

`not_effective | effective | expired | withdrawn`

## 制品生命周期 `artifact_state`

`draft | compiled | published`

制品状态独立于上述六维状态，描述 **BP blueprint 文档自身** 的生命周期，而不是某个 claim 的业务状态：

- `draft`：工作草案，无发布约束。
- `compiled`：候选制品，已从 working sources 编译出确定性 bytes 和 hash，允许 `approval_state`/`effective_state` 仍为 `pending_review`/`not_effective`，**不得自声明 `approved` 或 `effective`**。
- `published`：已通过外部批准与生效证据（`bp-approval-receipt`）提升为当前 baseline，必须同时满足 `approval_state=approved` 且 `effective_state=effective`。

这消除了旧契约中“为了编译就必须伪造已批准/已生效”的缺陷。

## 已确认基线条件

发布为当前 baseline 必须同时满足：

- `evidence_status=confirmed`；
- 未被拒绝或替代；
- 当前版本与适用范围明确；
- 需要正式批准的业务对象具备 `approval_state=approved`；
- 需要生效的业务对象具备 `effective_state=effective`；
- 作为当前 baseline 的 blueprint 文档具备 `artifact_state=published`。

其他内容必须位于候选、gap、conflict 或 archive，不得混入 baseline。

## 跃迁

AI 只能识别记录，不能执行以下跃迁：

- reported/documented/corroborated → confirmed；
- draft/pending_review/reviewed → approved；
- not_effective → effective；
- dev_ready → accepted。

每次跃迁绑定确认人/批准人、权限、对象 ID、对象版本、范围、结论、时间和证据引用。上游来源过期、撤回或被替代时，相关下游对象必须进入 stale 处理并重新评估。
