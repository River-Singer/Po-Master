# BACKLOG — BP Blueprint v1 后续机器化

只记录 BP 业务蓝图编译器的待办。页面/UI、API transport、代码、物理数据设计和技术 readiness 不属于本组件 backlog。

## 已交付：发布契约与 validator

- `scripts/bp_contract.py` 已校验 authority、version/hash、scope、六维状态、稳定 ID、证据/追踪、业务语义集合和禁止字段。
- `scripts/validate_bp_decision_delta.py` 已校验 base version/hash、authority、owner、approval、affected IDs、changes、exceptions、supersedes 和 resolution refs。
- `scripts/emit_bp_maintenance_receipt.py` 已实现 BP 维护回执；consumer acceptance receipt 归下游组件所有。
- validator 已拒绝页面/路由/布局/UI 状态、API transport、代码坐标和物理表字段。

## 已交付：确定性编译器

- `scripts/compile_bp_blueprint.py` 已读取锁定的 8 份 working source，校验引用、状态、禁止字段和双向追踪。
- 已原子写入 `30_publish/bp-blueprint.yaml` 与唯一 canonical 人类 handoff `.trellis/spec/guides/product/BP-BLUEPRINT.md`。
- 已实现默认 dry-run、`--confirm`、`--check`、字节幂等和失败回滚。

## P1：非文本证据提取

- 支持 PDF、PPTX、XLSX、图片和 Visio 的文本/表格/区域提取。
- 保留片段定位，不把 OCR 或解析结果自动提升为 confirmed。
- 结构化技术附件只能作为业务约束证据，不转化为 BP 技术设计。

## P1：大材料分片与全局对账

- 按来源和业务对象分片，保留 Background Card 固定上下文。
- 在 claim 层去重、发现跨块冲突并恢复全局稳定 ID。
- 最终执行输入片段→claim→语义对象→发布结论的双向覆盖检查。

## P1：证据与状态机器校验

- 自动聚合片段级证据目录和正反向追踪矩阵。
- 校验六维状态合法跃迁、APR 权限、有效期和 supersedes。
- 检测无证据结论、候选混入基线、失效来源继续生效和孤立 claim。

## P1：业务完整性与变更影响

- 按 `definition-of-complete.md` 检查业务对象必填语义。
- 只计算 business readiness；不得生成跨端技术 readiness。
- 根据决定和 delta 计算受影响的业务 ID 闭包，标记 stale 并生成新版本计划。

## P2：人类交付与导出

- 从同一机器源确定性编译 `BP-BLUEPRINT.md`，保证自包含目录、正文、证据摘要、缺口、决定和追踪索引。
- 可选导出 DOCX/PDF，但不得产生第二套可编辑事实源。

认领待办时先更新现有 reference 契约，再实现脚本和测试；不得扩大 BP 输出所有权。
