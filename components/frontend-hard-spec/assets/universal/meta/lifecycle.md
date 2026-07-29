# Spec 生命周期

> 从 `index.md` 拆出：状态定义、冻结含义、Baseline 后修改规则。

| 状态 | 含义 | 可用于开发 |
|---|---|---|
| Draft | 项目启动后的目录、模板、候选规则和未确认项 | 否 |
| Candidate | PRD、原型、技术方向、接口风格初步确认，可支撑垂直切片 | 仅限明确标注的切片或 Spike |
| Baseline | 需求、设计、接口、权限、数据模型、测试验收已确认 | 是 |
| Controlled Change | 开发开始后对 Baseline 的受控修改 | 是，但必须记录影响与批准 |
| Release Review | 上线后根据真实问题回填，形成下一版 Baseline | 否，作为下一周期输入 |

## 冻结含义

- Frozen/Baseline 表示“可以作为开发依据”，不是永远不能改。
- Baseline 后修改公共组件、接口字段、权限码、错误码、Design Token、目录边界、状态模型、金额精度或验收门禁，必须走 `universal:change-governance-protocol` 的受控变更流程。
- 前端通用 spec 应在 Sprint 0、技术方案评审或首个垂直切片完成后冻结为 v1.0。
- 需求级 spec 应在需求进入开发前冻结。
- 公共组件 spec 应在首次公共复用前冻结。
- 接口 spec 应在联调前冻结。
