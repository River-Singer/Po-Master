# 迁移兼容资产（禁止作为 v3 输入）

本目录中的 schema-v1 分片仅用于诊断历史手工交接，不是当前 authoring
template，也不被 v3 compiler 消费。新交接必须使用
`scripts/manage_frontend_backend_source.py init|audit|update|reconcile` 维护
`outputs/handoffs/frontend-to-backend/source/**`，再由
`compile_frontend_backend_handoff.py` 生成 contract、候选 OpenAPI、Markdown
和回执。禁止复制本目录后手写正式 sync receipt。
