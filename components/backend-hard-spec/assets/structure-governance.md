# Backend Hard Spec 结构治理

## Scope

本文定义 backend-hard-spec 规范包的目录职责、准入条件、变更治理、注入规则与发布门禁。

## Non-Scope

- 不记录任何消费项目的 endpoint、table、column、业务状态、环境阈值或责任人。
- 不替代 `assets/universal/` 中的编号协议正文。
- 不代替消费项目维护其在 `.trellis/spec/backend/` 内新增的项目专属规范文件。

## Package Zones

- `universal/` 保存跨项目、跨框架仍成立的编号协议和唯一目录索引。
- `stacks/<capability>/` 每个目录只保存一种可独立选择的技术能力。
- `stacks/profiles/` 只保存可选组合预设，不代表默认技术基线。
- `templates/` 保存协议、索引、Overlay、Profile 与注入矩阵的作者模板。
- `scripts/` 保存安装、选择、注入和完整性校验工具。

## Admission Rules

进入 `universal/` 的规则必须跨项目成立、可由 review、测试、自动化或运行证据验证，并且不得包含项目字段、环境名称、组织流程或未经确认的数值阈值。技术栈特有规则进入对应 Overlay；项目事实进入消费项目自己的工程产物。

## Protocol Contract

编号协议必须声明稳定的 `id`、`criticality`、`injection_mode`、`stages` 和 `triggers`，并严格按 `Scope`、`Non-Scope`、`Terms`、`MUST`、`MUST NOT`、`SHOULD`、`Contract`、`Checklist`、`Examples`、`Anti-patterns`、`Ownership`、`Change Policy` 排列章节。编号只表示稳定地址，不表示优先级。

## Change Governance

- 已发布编号、语义 ID 和 canonical filename 只追加，不重排、不复用。
- 重命名、合并或废弃必须提供迁移说明、兼容窗口和替代语义 ID。
- 修改默认注入集合、stage 或 trigger 时必须同步索引、测试和发布说明。

## Injection Governance

- 注入目标只能位于消费项目的 `.trellis/spec/backend/`，且只写 provider 自己的协议/overlay 文件。
- 该目录是消费项目可写的 spec 目录：注入不删除、不覆盖、不拒绝项目自行新增的规范文件，也不写 provider lock。
- 注入先按 stage 过滤，再加入 always 基线、triggered 命中项和显式 reference。
- `criticality` 只决定违规严重度，不参与是否默认加载的计算。
- Profile 展开必须去重并校验 Overlay 的依赖、冲突和确定性顺序。
- 任务注入必须使用 Trellis 原生 `task.py add-context`，并默认同时写入 implement/check context。
- 安装与任务编排默认 dry-run，只有 `--confirm` 可以写入。

## Evidence Rules

每条 MUST 与 MUST NOT 都必须能绑定代码坐标、评审记录、自动化检查、测试报告、迁移结果或运行证据。没有可复核证据时只能声明 planned、unknown 或 blocked，不得声明 verified。

## Conflict Policy

安全和数据完整性规则优先于便利性与局部示例；正式契约优先于 Mock 和历史样例；数据库迁移与已发布 schema 优先于陈旧实体示例；Stack Overlay 只能收紧或具体化 universal，不得放宽其底线。无法自动消解的组合必须阻断并要求显式决策。

## Release Checklist

- [ ] 当前 release snapshot 与索引声明的 32 个编号协议一致；运行时允许后续 append-only 增长。
- [ ] 语义 ID、编号、文件名、元数据和索引一致。
- [ ] 所有协议使用固定章节顺序、UTF-8 无 BOM、LF 和末尾换行。
- [ ] always 协议严格为 5 个，并继续接受 stage 过滤。
- [ ] 当前 release snapshot 的 14 个 Overlay 与可选 Profile 均通过依赖和冲突校验；运行时不把 14 作为永久上限。
- [ ] dry-run、安装、选择、双 context 注入和 provider bytes/hash 测试通过。
