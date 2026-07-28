# Frontend v1/v2 迁移遗产（Legacy）

本目录集中存放 `what-frontend-coding-should-do` 组件的 v1/v2 时代产物。它们**不进入主流程**，只在下述条件下被显式调用。

## 目录内容

- `scripts/`
  - `compile_frontend_anatomy_v2.py` — v2 anatomy 编译器
  - `validate_frontend_delivery_v2.py` — v2 校验器
  - `migrate_frontend_delivery_v2_to_v3.py` — v2 输出树 → v3 输出树的一次性迁移器
  - `migrate_frontend_anatomy_v1.py` — v1 sidecar 布局 → v2 输出树的一次性迁移器
  - `render_frontend_delivery_views.py` — v2 role/light/full/multi-module 视图渲染器
- `references/`
  - `frontend-delivery-v2-contract.md`、`backend-candidate-contract-v2.md`、`code-impact-graph-v2.md`、`role-delivery-views-contract.md`
  - `schemas-v2/contract-index.json`、`document-contracts.json`、`frontend-delivery-v2.schema.json`
- `assets/`
  - `v1-anatomy/` — v1 sidecar 模板（原 `assets/frontend-anatomy/`），仅供 `migrate_frontend_anatomy_v1.py` 初始化使用
  - `frontend-delivery-v2/delivery-view-template.json` — v2 role 视图模板

## 何时会用到

- 消费者项目仍持有 `outputs/frontend/10_working/**` 或 `outputs/frontend/20_delivery/**`（v2 lane），需要跑一次 `migrate_frontend_delivery_v2_to_v3.py` 迁到 v3 lane。
- 消费者项目仍持有 `outputs/frontend-anatomy/` sidecar（v1 布局），需要先跑 `migrate_frontend_anatomy_v1.py` 到 v2，再跑 `migrate_frontend_delivery_v2_to_v3.py` 到 v3。
- 需要读取历史 v2 契约文档理解旧字段含义。

## 为什么保留

一次性迁移器还需要真实运行；schema、编译器、校验器是迁移器的依赖，删除任一个都会让迁移路径断裂。参见 `.trellis/tasks/07-28-brainstorm-de-versionize-pomaster-architecture/research/v2-v3-coexistence-audit.md`。

## 何时可以删除

等所有已知的外部消费者项目完成 v2 → v3 迁移，作为独立任务再走一次“删除 legacy/”。参见 `.trellis/spec/guides/de-versioning-policy.md` 的“未来演进策略”。

## 使用规约

- **主流程绝不引用本目录任何内容。** 主流程（`scripts/`、`references/schemas/`、`references/frontend-artifact-pipeline.md` 等）永远只走 v3 无后缀权威文件。
- 只在 SKILL.md `## Migrate legacy output` 或本 README 明确列出的迁移场景下手动调用本目录脚本。
- Legacy 内部脚本内部命名仍带 `_v2` / `_v1` 后缀，**这不是新增 vN 文件**，而是"已归档的 vN 遗产"，命名保留版本号帮助识别边界。此保留符合 `.trellis/spec/guides/de-versioning-policy.md` 的“归档命名允许保留原后缀”条款。
