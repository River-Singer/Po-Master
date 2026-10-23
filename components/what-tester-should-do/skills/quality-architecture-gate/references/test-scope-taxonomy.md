# 测试范围分类与确认模型

## 1. 核心定义

“测试范围确认”首先确认本轮启用哪些测试类别，不等同于只确认业务测试用例 ID。

本 Skill 使用八类顶层测试范围：

| ID | 测试类别 | 核心问题 | 典型内容 |
|---|---|---|---|
| `CODE` | 纯代码与工程质量测试 | 代码本身是否正确、可构建、可维护 | lint、stylelint、typecheck、build、单元测试、组件测试、集成测试、契约测试、覆盖率、依赖与秘密扫描 |
| `ARCH` | 架构与前后端边界审查 | 代码放置、依赖方向、职责和控件结构链是否合理 | Owner layer、public entry、循环依赖、API/DTO/adapter、前后端权威规则、`CONTROL_DATA_FLOW_STATIC`、空壳 wrapper、BFF 建议 |
| `SMOKE` | 冒烟测试 | 系统在目标环境是否具备最低可用性 | 首页、登录、静态资源、核心路由、API 代理、控制台错误、Nginx/HTTPS/缓存、核心只读链路、只读 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION` |
| `BUSINESS` | 文档驱动业务测试 | 业务规则和流程是否符合文档 | 角色权限、主流程、异常流程、字段校验、公式、状态流转、CRUD、关键控件 runtime confirmation、审计、回退与恢复 |
| `PERFORMANCE` | 性能工程测试 | 浏览器运行、网络加载、代码体积、运行时、交互体验与资源生命周期是否达标 | FCP/LCP/TTI/CLS/INP、Long Task、bundle/chunk/重复依赖、请求瀑布与重复请求、弱网模拟、内存与资源释放、大表格/大列表/大数据集滚动 FPS |
| `SECURITY` | 前端安全测试 | 前端是否满足安全边界 | XSS/CSRF、注入、敏感信息泄露、依赖漏洞、鉴权边界与越权、上传下载安全 |
| `COMPATIBILITY` | 兼容性测试 | 浏览器/设备/分辨率兼容是否达标 | 浏览器与设备矩阵、分辨率与缩放、polyfill、降级策略、第三方 SDK 兼容 |
| `NF` | 非功能专项（剩余） | 未被专项维度覆盖的体验与质量属性 | 可访问性、可用性、失败恢复与弹性（超时/重试/降级/离线恢复） |

`PERFORMANCE`、`SECURITY`、`COMPATIBILITY` 是从原 `NF` 拆分出的一等维度，使性能与安全成为架构期约束而非测试期才发现；`NF` 保留剩余非功能项（可访问性、可用性、弹性恢复）。八类可以独立启用，也可以组合执行。不得因为选择了“全量”就默认获得生产写入权限。

## 2. 各类别的确认粒度

### 2.1 CODE：纯代码测试

至少确认以下子项是否执行：

- 静态检查：lint、stylelint、格式、秘密和死代码；
- 类型与构建：typecheck、production build；
- 自动化测试：unit、component、integration、contract；
- 覆盖率：全局、关键层、变化代码；
- 执行范围：全仓、指定 package、指定目录、Git diff。

CODE 默认只访问本地源码和项目命令，不登录业务账号，不写业务数据。

### 2.2 ARCH：架构审查

至少确认：

- 是否检查全部目录层或仅变化范围；
- 是否审查前后端职责和接口聚合；
- 是否检查架构臃肿、重复状态、空壳抽象；
- 是否输出后端/BFF、契约和迁移建议。
- 是否执行 `CONTROL_DATA_FLOW_STATIC`，以及控件候选目录、文件/页面范围、工具绑定和证据要求。

ARCH 通常为只读，但可能读取架构、API 和业务文档。

### 2.3 SMOKE：冒烟测试

至少确认：

- 目标环境：local、test、staging 或 production；
- 页面范围：首页、登录页、核心路由、指定页面；
- 是否检查 API、静态资源、控制台、网络和 SPA 刷新；
- 是否允许登录；
- 是否严格只读；
- 浏览器、MCP 或外部 URL 权限。
- 是否补证 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`，以及控件/页面、locator、网络/存储、回显断言和证据保存范围。

生产冒烟默认只读，禁止创建、修改、审批、删除业务数据。

### 2.4 BUSINESS：业务测试

业务测试必须先阅读业务文档并生成用例，然后确认：

- 业务域或测试套件；
- 用例 ID、优先级或标签范围；
- 角色与账号；
- 环境；
- 测试数据和写入等级；
- 清理、回滚和审计要求。
- 哪些关键控件需要 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`，以及实际 API/持久化/刷新读回的预期。

业务测试用例是 BUSINESS 类别的执行清单，不代表 CODE、ARCH、SMOKE、PERFORMANCE、SECURITY、COMPATIBILITY 或 NF 的范围。

### 2.5 NF：非功能专项（剩余）

至少确认启用哪些专项：

- 可访问性（键盘、焦点、语义、对比度、读屏）；
- 可用性（错误提示、空态、loading 体验、操作可恢复性）；
- 失败恢复与弹性（超时、重试、降级、离线恢复）。

注：性能、安全、兼容性已拆分为 `PERFORMANCE` / `SECURITY` / `COMPATIBILITY` 一等维度，不再计入 NF。

### 2.6 PERFORMANCE：性能工程

至少确认启用哪些子项（参考 `31-performance-protocol` 与 performance-budget）：

- 浏览器运行性能：FCP/LCP/TTI/CLS/INP、Long Task（>50ms 关注、>200ms 严重）；
- 网络加载性能：请求瀑布、重复请求、弱网模拟（Fast 3G / Slow 4G / 高延迟 / 丢包）；
- 代码体积管理：bundle 大小、chunk 数量、重复依赖、未使用依赖；
- 运行时性能：主线程阻塞、内存与资源生命周期（detached DOM、listener、store 残留、websocket 未关闭）；
- 交互体验性能：核心 Web Vitals 分设备 p75 口径；
- 大数据性能：大表格/大列表/大数据集打开时间、编辑响应、滚动 FPS、内存。

性能预算（performance-budget）按页类型差异化；分层性能责任见 `31-performance-protocol` §分层性能责任。

### 2.7 SECURITY：前端安全

至少确认启用哪些子项：

- XSS / CSRF / 注入（HTML/模板/命令）；
- 敏感信息泄露（日志、错误响应、URL、存储）；
- 依赖漏洞（`npm audit` 等）；
- 鉴权边界与越权（IDOR、401/403、数据范围）；
- 上传下载安全。

### 2.8 COMPATIBILITY：兼容性

至少确认启用哪些子项：

- 浏览器与设备矩阵（参考 `37-browser-device-compatibility-protocol`）；
- 分辨率与缩放；
- polyfill 与降级策略；
- 第三方 SDK 兼容。

## 3. 推荐确认卡

```text
请确认本次测试类别与子范围：

[ ] CODE 纯代码测试
    - 静态检查 / 类型 / 构建 / 单元 / 组件 / 契约 / 覆盖率
    - 范围：全仓 / 变化代码 / 指定目录

[ ] ARCH 架构与前后端边界审查
    - 目录依赖 / public entry / API 职责 / 架构臃肿 / BFF 建议
    - CONTROL_DATA_FLOW_STATIC：控件分母 / 源码范围 / adapter 或工具 / 证据路径

[ ] SMOKE 冒烟测试
    - 环境：...
    - 页面与核心链路：...
    - 是否登录：...
    - 是否只读：...
    - CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION（只读场景）：...

[ ] BUSINESS 业务测试
    - 候选业务套件与用例：...
    - 推荐优先级：...
    - 写入与清理：...
    - CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION（关键业务控件）：...

[ ] PERFORMANCE 性能工程
    - 浏览器运行 / 网络加载 / 代码体积 / 运行时 / 交互体验 / 大数据
    - 预算口径与页类型差异化：...

[ ] SECURITY 前端安全
    - XSS/CSRF/注入 / 敏感信息 / 依赖漏洞 / 鉴权边界 / 上传下载

[ ] COMPATIBILITY 兼容性
    - 浏览器与设备矩阵 / 分辨率与缩放 / polyfill 与降级

[ ] NF 非功能专项（剩余）
    - 可访问性 / 可用性 / 失败恢复与弹性
```

推荐用户回复格式：

```text
确认：CODE 全量；ARCH 全量；SMOKE 测试环境核心路由，只读并允许登录；
BUSINESS 仅 P0/P1 用例；PERFORMANCE 仅 bundle 与大表格；SECURITY 仅依赖漏洞与越权；
COMPATIBILITY 仅目标浏览器矩阵；NF 仅可访问性。禁止生产写入。
```

## 4. 确认与扩展规则

- 用户可以直接确认预先列明的“推荐组合”；
- 未被选择的类别保持 `SKIPPED_BY_CONFIRMATION` 或 `NOT_RUN`，不得显示为通过；
- 类别已确认不等于其内部无限扩展，事中仍受已确认子范围约束；
- 新增测试类别、环境、账号、写入等级或明显扩大业务用例集，必须追加确认；
- 同一类别内为复核失败而重复执行同一用例，不视为扩展范围；
- 静态阅读和生成测试用例属于事前分析，不属于 CODE 已执行。
- `CONTROL_DATA_FLOW_STATIC` 和 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION` 必须分别确认；确认静态审计不会自动授权浏览器、账号、外部环境或业务写入。
