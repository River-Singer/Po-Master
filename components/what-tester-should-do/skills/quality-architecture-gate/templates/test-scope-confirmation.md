# 测试范围确认记录

## 1. 当前状态

- 状态：`SCOPE_CONFIRMATION_PENDING`
- 范围版本：0
- 被测版本/提交：
- 默认目标环境：

## 2. 顶层测试类别确认

| ID | 测试类别 | 候选内容 | 推荐 | 用户选择 | 执行环境 | 写入等级 | 状态 |
|---|---|---|---|---|---|---|---|
| CODE | 纯代码与工程质量测试 |  | 是/否 | 待确认 | local | 无业务写入 | NOT_RUN |
| ARCH | 架构与前后端边界审查 |  | 是/否 | 待确认 | local/docs | 只读 | NOT_RUN |
| SMOKE | 冒烟测试 |  | 是/否 | 待确认 |  | 只读/可回滚 | NOT_RUN |
| BUSINESS | 文档驱动业务测试 |  | 是/否 | 待确认 |  | 只读/可回滚 | NOT_RUN |
| PERFORMANCE | 性能工程测试 |  | 是/否 | 待确认 |  | 只读/专项 | NOT_RUN |
| SECURITY | 前端安全测试 |  | 是/否 | 待确认 |  | 只读/专项 | NOT_RUN |
| COMPATIBILITY | 兼容性测试 |  | 是/否 | 待确认 |  | 只读 | NOT_RUN |
| NF | 非功能专项测试 |  | 是/否 | 待确认 |  | 只读/专项 | NOT_RUN |

## 3. CODE 纯代码测试子范围

- [ ] lint/stylelint/格式
- [ ] typecheck
- [ ] production build
- [ ] unit test
- [ ] component test
- [ ] integration/contract test
- [ ] coverage gate
- [ ] 依赖、秘密、死代码扫描
- 代码范围：全仓 / Git diff / 指定 package / 指定目录
- 排除项：

## 4. ARCH 架构审查子范围

- [ ] Owner layer 与目录职责
- [ ] 依赖方向、循环依赖和 public entry
- [ ] API/DTO/adapter 与前后端职责
- [ ] 架构臃肿、空壳 wrapper、重复状态
- [ ] 后端聚合/BFF 与迁移建议
- [ ] `CONTROL_DATA_FLOW_STATIC`
- 审查范围：全仓 / 变化范围 / 指定 domain/feature
- 控件候选分母/文件或页面范围：
- 静态分析工具/binding 与证据路径：
- unknown/runtime-only 处理：进入未验证项并生成 runtime confirmation 候选
- 排除项：

## 5. SMOKE 冒烟测试子范围

- 环境：local / test / staging / production
- 页面/路由：
- 核心链路：
- [ ] 首页和静态资源
- [ ] SPA 路由刷新
- [ ] 登录与会话恢复
- [ ] 核心 API 和反向代理
- [ ] 控制台与失败请求
- [ ] Nginx/HTTPS/缓存
- [ ] `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`（只读场景）
- runtime 控件/页面/control_ref：
- 需要保存的 locator/action、DOM、network/storage、console、回显证据：
- 是否允许登录：
- 是否严格只读：
- 浏览器/MCP/外部 URL：

## 6. BUSINESS 业务测试子范围

| 业务套件 | 用例 ID/模式 | 候选数 | P0/P1 | 用户选择 | 角色/账号 | 环境 | 写入与清理 |
|---|---|---:|---:|---|---|---|---|
|  |  |  |  |  |  |  |  |

- 选择方式：全量 / 仅 P0-P1 / 指定套件 / 指定标签 / 指定用例 ID
- 确认用例 ID 或模式：
- 排除用例：
- 测试数据：
- 写入等级：只读 / 可回滚写入 / 禁止生产写入
- 清理与回滚：
- `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION` 场景/control_ref：
- 静态审计不能证明的事实：
- runtime 证据与清理要求：

## 7. NF 非功能专项子范围

- [ ] 性能和 Bundle
- [ ] 请求瀑布与重复请求
- [ ] 大表格与主线程
- [ ] 可访问性
- [ ] 浏览器/分辨率兼容
- [ ] 前端安全与敏感信息
- [ ] 弱网、超时和失败恢复
- 环境与预算/基线：
- 排除项：

## 8. 推荐组合与残余风险

- 推荐启用类别：
- 推荐子范围：
- 推荐理由：
- 推荐排除：
- 未选择类别的残余风险：

## 9. 工具、账号与数据策略

- 本地命令：
- 浏览器/MCP：
- 外部 URL：
- 登录账号：
- 数据写入：
- 清理方式：
- 明确禁止操作：

## 10. 用户确认

- 确认状态：`PENDING`
- 用户原始确认：
- 确认时间：
- 确认测试类别：
- 各类别确认子范围：
- 排除类别/子项：
- 允许环境：
- 允许登录：
- 允许写入：
- 允许工具：

## 11. 范围变更记录

| 范围版本 | 时间 | 原因 | 新增类别/子范围 | 移除类别/子范围 | 用户确认 |
|---:|---|---|---|---|---|
|  |  |  |  |  |  |
