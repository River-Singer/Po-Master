# 符号级代码影响图 v2（仅迁移兼容）

> Deprecated：v3 把计划 traceability 放入 `10_planned/06_traceability-plan.yaml`，把真实影响图放入 `20_verified/05_traceability-impact-graph.yaml`。`scan_repository_impact.py` 不再进入新项目主流程。

## 坐标与证据

长期主坐标只能是仓库相对 `file_path` 加稳定 exported/semantic `symbol`。行号只属于同时绑定 commit、blob hash 或 file SHA-256 的验证快照，不能充当主键。覆盖 `component`、`hook`、`store`、`action`、`selector`、`API operation`、`schema/type`、`utility`、`route`、`test`。

坐标状态为 `PLANNED / DISCOVERED / VERIFIED / STALE / MISSING`。无仓库时只能有 PLANNED；静态扫描只产生 DISCOVERED；只有显式 verification 的路径、符号和 file hash 全部匹配才提升为 VERIFIED。缺失坐标保留为 MISSING，不生成替代路径或符号。

关系只使用 `renders / imports / invokes / reads / writes / guards / transforms / verified_by`，证据分成 `direct-verified / transitive-candidate / unknown`。`direct-verified` 映射必须指向 VERIFIED symbol，并携带匹配的 file SHA-256。

## 扫描与查询

使用 `scripts/scan_repository_impact.py` 扫描仓库，可选合并原 trace graph、产品到代码的显式 mapping 与 verification。默认 dry-run；仅 `--confirm` 原子写入 `outputs/frontend/10_working/06_traceability-impact-graph.repository.yaml`。

用 `--query-id` 或 `--query-coordinate file/path::symbol` 执行双向查询。业务/规则/scene 向下返回 symbol、API、file 与 test；symbol 向上返回产品语义，向下返回调用/契约/测试。每条结果保留完整路径和路径中最弱的证据等级，禁止把传递候选展示为直接验证。
