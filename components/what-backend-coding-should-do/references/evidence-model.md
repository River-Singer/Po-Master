# 后端输出证据模型

## Planned

planned 表示编码前的目标设计。它可以引用 BP、ADR、技术标准与待实施坐标，但不能使用“已实现”“已验证”等事实性结论。状态固定为 `planned`。

## Verified

`20_verified` 的初始化脚手架状态为 `unverified`。verified 表示编码后可复核事实；晋升时必须清除“待填写”占位，并让每个事实绑定项目相对原始证据。

正式 Anatomy 必须覆盖五类彼此独立的原始证据：

- `repository-code`：repository revision 下的真实代码文件与稳定 symbol；
- `migration-schema`：migration、schema 或执行记录；
- `api-contract`：OpenAPI 或等价 API 契约及 hash；
- `tests`：自动化测试命令、报告和结果；
- `runtime-deployment`：部署清单、运行配置、日志、指标或 trace。

在 verified Markdown 中使用 `evidence_path[<class>]` 绑定类型化证据；通用
`evidence_path` 可补充其他原始证据，但不能替代五类覆盖。证据必须是项目内普通文件，
且 compiler 会读取并记录原始 bytes 的 SHA-256。

只有计划文本、聊天记录、截图描述、generated Markdown 或 outputs 中的自述不足以晋升 verified。

## Generated

generated 是从来源确定性编译到 `.trellis/spec/guides/backend/` 的阅读视图，不由 initializer
创建：

- `BACKEND-IMPLEMENTATION-BRIEF.md` 可以汇总 planned；
- `BACKEND-ANATOMY.md` 只能汇总完整 verified 来源、五类原始证据与同范围 receipts。

generated 不能反向成为 planned 或 verified 的唯一来源，也不能作为下一轮 generated 的递归输入。

## Handoff

handoff 记录跨角色影响和责任，不转移权威：

- backend-to-bp 只提出冲突、问题与建议，BP 通过正式 delta 决策。
- backend-to-frontend 记录后端 API/行为影响与接收响应，不修改 frontend-to-backend 提案。
- backend-to-test 记录测试范围、数据、环境、风险和证据坐标。

每条 handoff 必须绑定 task、review range、revision、BP baseline，并给出 `changed`、`already_current`、`no_relevant_impact` 或 `blocked`。
