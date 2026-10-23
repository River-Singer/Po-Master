# 后端工程生命周期

## 模式分离

标准开发顺序为 `prepare → implementation → maintain → closeout`。`prepare` 与 `maintain`
不得在同一文档中混写 planned 和 verified。

纯 frontend proposal/backend contract intake 使用 receiver-only：
`manage_backend_contract_response.py prepare|compile`。receiver-only 不初始化 backend outputs，
不编译 Brief/Anatomy，也不扫描后端实现。

## Prepare

1. B0：绑定有效 BP baseline、正式 delta、版本与 hash。
2. 完成技术审计与问题分类。
3. 依次冻结架构决策、技术基线、部署拓扑。
4. 编写领域、API、数据库、事务并发、缓存集成、安全权限、运行观测、测试验收和发布回滚计划。
5. 选择并双向注入 hard-spec context。
6. B1：计划就绪；B2：用户授权实施。

## Maintain

1. B3：绑定 task、review range、revision 和测试证据。
2. 把计划与真实模块、构建产物、部署单元、契约和运行事实核对。
3. 只将有证据的条目晋升为 verified。
4. 把差异写入 drift register。
5. 同步适用的 handoff 通道；backend-to-frontend 仍由 receiver 工具单独维护。
6. 从完整 verified 来源、五类原始证据与同范围 verified receipt 编译
   `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`。

## Closeout

1. B4：API 与 frontend handoff 当前有效。
2. B5：数据库、migration、回滚和数据修复证据有效。
3. B6：运行、观测、安全和发布证据满足任务要求。
4. B7：Anatomy 与 receipts 同源、同范围、hash 当前。

任何关键门禁失败时，结论为 `blocked`，不得通过修改状态文字绕过。

B3–B6 不只看文件状态，还做最小内容核验（`evaluate_backend_gates.py`）：
architecture map 的结论恰为 `matched` 或 `drifted`；API map 每行 Controller
坐标是项目内存在的文件且含路由字面量，`06-api-contract-plan.md` 的每个操作在
API map 都有一行；database map 引用的迁移文件存在；test evidence 引用的测试
文件存在且含所列用例名。`maintain` 的 evidence-advance 只因本次改动的 map
内的发现而被拒（`ADVANCE_REJUDGE_FAILED`）。

B0 沿 BP 发布事件链判定 `bp-baseline-reference.md` 声明的 SHA（粗模式）：等于当前
发布版本直接通过；在链上且后端计划未消费任何 BP ID（`- 消费 BP ID：` 行与
`10_planned/*.md` 中出现的 BP ID）时通过并提示 provenance-advance；消费了 ID 时
拦截并列出受影响 ID；不在链上时拦截（不可判），逐 ID 复核后重钉 SHA。
