# 前端变更驱动测试计划

> 本模板是事前分析的辅助视图。正式事前产物使用 `pre-test-analysis.md`、`test-cases.md` 和 `test-scope-confirmation.md`。生成 BUSINESS 业务用例和各类别候选子范围后，必须等待用户确认；确认前不得执行测试。

## 1. 变更说明

- 需求/缺陷：
- 变更文件：
- Owner layers：
- Affected domains/features：
- 公共 contract：
- 前后端接口：
- 数据写入：
- 权限影响：
- 性能影响：

## 2. 风险映射

| 风险 | 来源 | 触发变更 | 失败影响 | 对应测试类别 | BUSINESS 用例 ID | 证据 |
|---|---|---|---|---|---|---|
|  |  |  |  | CODE/ARCH/SMOKE/BUSINESS/NF |  |  |

## 3. 候选测试类别

### CODE 纯代码与工程质量

- [ ] lint/stylelint/格式
- [ ] typecheck/build
- [ ] unit/component/integration/contract
- [ ] coverage + changed coverage
- [ ] 依赖、秘密、死代码

### ARCH 架构与前后端边界

- [ ] Owner layer/public entry
- [ ] 依赖方向/循环依赖
- [ ] API/DTO/adapter/权威规则
- [ ] 空壳抽象/重复状态/BFF

### SMOKE 冒烟测试

- [ ] 首页/静态资源
- [ ] 登录/会话
- [ ] 路由刷新
- [ ] API/Nginx/控制台
- [ ] 核心只读链路

### BUSINESS 文档驱动业务测试

- 候选套件：
- 候选用例：
- P0/P1 数量：
- 角色、环境和写入策略：

### NF 非功能专项

- [ ] 性能/Bundle/请求
- [ ] 大表格/主线程
- [ ] 可访问性/兼容性
- [ ] 安全/弱网/恢复

## 4. 用户确认

- 状态：PENDING / CONFIRMED
- 范围版本：
- 确认测试类别：
- CODE 子范围：
- ARCH 子范围：
- SMOKE 子范围：
- BUSINESS 套件/优先级/用例：
- NF 子范围：
- 排除类别与子项：
- 目标环境：
- 登录与写入：
- 允许工具：

## 5. 不执行项

| 测试类别/子项 | 原因 | 剩余风险 |
|---|---|---|
|  |  |  |
