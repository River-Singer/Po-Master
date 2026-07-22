# Business Traceability

建立双向链路：来源片段 → claim → 业务语义对象 → 决定/缺口 → 发布蓝图；反向从任何发布结论回到证据和 authority。

## Evidence

每个 `E-` 必须包含 source、location、raw text、source status、authority level 和 supports。不得只引用整份文件。

## Forward check

每个 published baseline ID 必须关联：

- 至少一个 claim；
- 至少一个可定位 evidence 或正式 decision；
- 六维状态；
- scope 和 authority；
- 适用版本与生效信息。

## Reverse check

每个输入片段必须归入以下之一：

- 形成 claim/业务对象；
- 合并到另一个 claim；
- 形成 gap/conflict/candidate；
- 明确不采用并记录原因。

无归宿片段阻断发布。

## Graph

`06_traceability-graph.yaml` 使用稳定业务 ID 和有类型边。至少支持 `supports`、`derived_from`、`constrains`、`precedes`、`governs`、`accepted_by`、`supersedes`、`blocks`。禁止加入代码坐标或技术实现节点。

## Human view

`BP-BLUEPRINT.md` 文末生成：证据目录、结论—证据—批准矩阵、输入反向映射、未采用原因和变更影响摘要。正文保持干净，矩阵承担审计定位。
