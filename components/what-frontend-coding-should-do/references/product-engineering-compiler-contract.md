# 产品工程编译器契约

`scripts/compile_frontend_product_engineering.py` 只消费正式的
`blueprint-baseline`。业务语义必须位于根级 `semantic_model`，并以稳定 ID
表达。允许的业务语义集合是：`actors / goals / triggers / contexts / objects /
actions / preconditions / rules / states / authorities / side_effects / failures /
permissions / audits / volumes / acceptances / processes / tasks / modules /
capability_scopes / platform_constraints / work_environment_constraints /
external_system_expectations`。其中 `processes`
和 `tasks` 只描述业务过程、执行者、输入输出、约束与结果，不描述屏幕实现。
`modules` 只作为业务能力分组读取，不解释为代码包、页面模块或部署单元。
Frontend 不要求 BP 提供 `pages / page / page_id / routes / layout / UI states`。
`modules`、`backend_dependencies`、`exceptions` 和 `trace_edges` 仅是编译提示，
不是第二份业务事实。

决定文件只有与 `accept-delta` 生成的相邻或显式 `blueprint-delta-acceptance-receipt` 配对后才能消费。编译器校验 delta SHA、基线 hash、BP authority、owner、approval ref/time、supersedes、
生效状态和受影响 ID，并拒绝任意路径裸 delta；它不把聊天答案、反馈表或未应用 delta 合并成产品事实。决定引起
的语义变化必须已经存在于 baseline 的 `semantic_model` 中。

兼容入口默认保留 v2 行为；显式 `--consumer-model-version 3` 时，编译器固定向
`outputs/frontend/10_planned/` 生成以下 JSON-compatible YAML：

- `01_domain-projection.yaml`
- `02_process-task-interface.yaml`
- `06_traceability-plan.yaml`
- `07_readiness.yaml`

`02_process-task-interface.yaml` 根据业务 process/task 稳定生成 Frontend-owned
`PAGE-*` planned candidate，再为其产生 provider-neutral UI/UX 功能提案，供
`08_uiux-functional-spec.yaml` 确定性编译。随后 `compile_frontend_preimplementation.py`
组合完整 planned bundle，生成 `09_implementation-plan.yaml` 和单一
`outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md`。页面、route、布局、请求/编辑/模式状态、
反馈恢复和可访问性都属于 Frontend/UIUX 派生物，不回写为 BP 事实。业务权限、规则、
对象、状态与验收必须以源 ID 追溯，派生内容保持 `proposed`。

默认拒绝含 `pages/page/page_id` 的旧 BP。只有显式
`--allow-legacy-ui-hints` 才能迁移读取；复制的 route 和 UI 字段必须标记
`legacy-bp-ui-hint-non-authoritative`/`legacy-hint-non-authoritative`，状态保持
`proposed`，不得提升 authority。

默认 dry-run；只有 `--confirm` 才事务写入。`--changed-id` 仅使可达的下游节点和相关
readiness gate 局部进入 `stale`，不得把未受影响模块整体失效。无仓库扫描证据时，
节点只能是 `planned / stale / missing`，边只能是 `transitive-candidate / unknown`；
不得生成真实文件路径、导出符号、稳定行号或 `direct-verified`。计划坐标必须使用显式 `planned` 语义，且不能被 `FRONTEND-ANATOMY.md` 当成当前代码事实。

readiness 分别审计 `uiux / frontend / backend-dependency / test`。产品工程编译器通过可选 `--uiux-spec` 读取正式的 `08_uiux-functional-spec.yaml`，校验其 BP hash 与逐页结构，并以它计算 UIUX gate；未提供 08 或任一 Frontend 派生页面的关键功能字段仍为 gap/空值时，UIUX gate 必须 `not-ready/blocked`，不能仅因已生成 page candidate 就宣称 Ready。v3 分开记录 `frontend_implementation_allowed` 与 `integration_release_allowed`。后端依赖未完成时可选择 `contract-first-parallel`，但 P2 前至少存在 current proposal，并持续将集成/发布标为阻断；Backend 未确认不得反向否定前端授权。批准的 exception
必须包含 owner、scope、业务后果、补偿、到期、失效条件与批准引用。security、
authorization、compliance 和 data-integrity 歧义不可豁免。
