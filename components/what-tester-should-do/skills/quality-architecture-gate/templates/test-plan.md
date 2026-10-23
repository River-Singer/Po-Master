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
|  |  |  |  | CODE/ARCH/SMOKE/BUSINESS/PERFORMANCE/SECURITY/COMPATIBILITY/NF |  |  |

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
- [ ] CONTROL_DATA_FLOW_STATIC（控件分母、结构链、unknown/runtime-only）

### SMOKE 冒烟测试

- [ ] 首页/静态资源
- [ ] 登录/会话
- [ ] 路由刷新
- [ ] API/Nginx/控制台
- [ ] 核心只读链路
- [ ] CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION（只读场景）

### BUSINESS 文档驱动业务测试

- 候选套件：
- 候选用例：
- P0/P1 数量：
- 角色、环境和写入策略：
- CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION 场景与证据：

### PERFORMANCE 性能工程

- [ ] 浏览器运行（FCP/LCP/TTI/CLS/INP/Long Task）
- [ ] 网络加载（请求瀑布/重复请求/弱网模拟）
- [ ] 代码体积（bundle/chunk/重复依赖）
- [ ] 运行时（主线程/内存/资源生命周期）
- [ ] 大数据（大表格/大列表/大数据集 FPS）

### SECURITY 前端安全

- [ ] XSS/CSRF/注入
- [ ] 敏感信息泄露
- [ ] 依赖漏洞
- [ ] 鉴权边界/越权
- [ ] 上传下载安全

### COMPATIBILITY 兼容性

- [ ] 浏览器/设备矩阵
- [ ] 分辨率/缩放
- [ ] polyfill/降级
- [ ] 第三方 SDK 兼容

### NF 非功能专项（剩余）

- [ ] 可访问性
- [ ] 可用性
- [ ] 失败恢复/弹性（超时/重试/降级/离线恢复）

## 4. 用户确认

- 状态：PENDING / CONFIRMED
- 范围版本：
- 确认测试类别：
- CODE 子范围：
- ARCH 子范围：
- CONTROL_DATA_FLOW_STATIC 控件分母/源码范围/工具：
- SMOKE 子范围：
- BUSINESS 套件/优先级/用例：
- CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION 场景/环境/写入与清理：
- PERFORMANCE 子范围：
- SECURITY 子范围：
- COMPATIBILITY 子范围：
- NF 子范围：
- 排除类别与子项：
- 目标环境：
- 登录与写入：
- 允许工具：

## 5. 不执行项

| 测试类别/子项 | 原因 | 剩余风险 |
|---|---|---|
|  |  |  |
