---
id: master:security-protocol
priority: P0
criticality: critical
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 统一定义 token、cookie、CSRF、退出和刷新策略
  - 所有输入、URL、文件名、消息和 HTML 默认不可信
  - 不可信数据必须在进入系统时校验，并在输出到不同上下文时使用对应的编码、净化或安全类型
  - 字段脱敏、复制、导出和日志必须遵守数据权限
  - 上传和下载必须由服务端再次校验权限、类型和范围
must_not:
  - 渲染未经清洗的 HTML
  - 将 secret、token 或生产凭据写入源码、URL、日志或公开变量
  - 将 session identifier、refresh token 或等价凭据持久化到可被脚本读取的存储，除非存在经安全 Owner 批准且有期限的例外
  - 用前端隐藏替代后端鉴权
  - 在监控或埋点记录敏感原值
scope_hint:
  - 所有开发任务
  - 认证
  - XSS/CSRF
  - 敏感数据
  - 文件上传下载
  - 第三方 SDK
---
# 04 安全协议

## Scope

P0。约束前端认证信息、XSS、CSRF、敏感数据、权限边界、文件和第三方内容安全。

## Non-Scope

不替代后端鉴权、服务端校验、安全审计、基础设施和组织安全政策。

## Terms

- Secret：不得进入浏览器产物的凭据。
- Sensitive Data：受隐私、业务或权限保护的数据。
- Sanitization：按白名单清洗不可信内容。
- Dangerous Sink：把字符串解释为 HTML、脚本、URL、CSS 或导航目标的浏览器入口。
- Third-party Execution：在本页面 origin 或受信 iframe 中执行的外部脚本、标签或组件。

## MUST

- 统一定义 token、cookie、CSRF、退出和刷新策略。
- 所有输入、URL、文件名、消息和 HTML 默认不可信。
- 不可信数据必须在进入系统时校验，并在输出到不同上下文时使用对应的编码、净化或安全类型；类型声明不能替代运行时校验。
- 字段脱敏、复制、导出和日志必须遵守数据权限。
- 上传和下载必须由服务端再次校验权限、类型和范围。
- 安全失败必须采用保守默认行为。
- Cookie 会话必须明确 `Secure`、`HttpOnly`、`SameSite`、Domain、Path 和生命周期；状态变更请求必须有正式 CSRF 防护，不能只依赖 SameSite。
- 跨窗口消息必须固定 `targetOrigin`，接收端校验 `origin`、`source` 和消息 schema；消息内容只按数据处理。
- return URL、外链、下载地址和资源 URL 必须限制为安全协议及受信来源，不得由不可信参数直接决定。
- 第三方脚本、iframe 和标签必须记录 Owner、来源、权限、数据范围、完整性/版本、CSP 与撤除方式，并遵循最小能力原则。
- 注销、切换账号/租户、权限变化或会话失效时必须清除敏感缓存、存储、订阅、Worker 和长连接。

## MUST NOT

- MUST NOT 渲染未经清洗的 HTML。
- MUST NOT 将 secret、token 或生产凭据写入源码、URL、日志或公开变量。
- MUST NOT 将 session identifier、refresh token 或等价凭据持久化到可被脚本读取的存储，除非存在经安全 Owner 批准且有期限的例外。
- MUST NOT 用前端隐藏替代后端鉴权。
- MUST NOT 在监控或埋点记录敏感原值。
- MUST NOT 对敏感消息使用 `postMessage('*')`，或把跨窗口消息直接解释为 HTML/代码。
- MUST NOT 以关闭 CSP、CSRF、证书校验、输入校验或浏览器安全策略作为长期联调方案。

## SHOULD

- SHOULD 使用由 report-only 逐步收紧到 enforce 的 CSP、受控 sanitizer/Trusted Types、依赖安全扫描和短期下载 URL；CSP 是纵深防御，不能替代输出编码和净化。
- SHOULD 对外部静态资源使用自托管、完整性校验或受控沙箱，并限制 iframe 能力和未使用的浏览器权限。
- SHOULD 对高风险输入、文件和权限变化建立专项测试。

## Contract

```text
DataClass, AllowedStorage, DisplayRule, MaskRule,
CopyRule, ExportRule, LogRule, BackendEnforcement,
CookiePolicy, CsrfPolicy, CspPolicy, TrustedSinks,
CrossOriginMessaging, ThirdPartyExecution, LogoutCleanup
```

## Checklist

- [ ] 不可信输入有安全处理。
- [ ] 敏感信息未进入不安全位置。
- [ ] 前后端权限边界一致。
- [ ] 文件和 HTML 有明确策略。
- [ ] 日志与埋点已脱敏。
- [ ] Cookie/CSRF、跨窗口消息、外链和第三方执行已审查。
- [ ] 注销及身份/权限变化会清理敏感上下文。

## Examples

### 内容示例，可删除

错误响应先转成安全错误码和用户文案，仅显示可追踪编号，不渲染原始 HTML。

## Anti-patterns

把 access token 放进 URL，或前端拿到全量敏感数据后仅通过 CSS 隐藏。

## Ownership

安全 Owner 负责政策，平台 Owner 负责基础能力，业务与后端 Owner 负责数据权限，前端负责安全呈现。

## Change Policy

任何安全放宽必须经过风险评估、批准和期限；高危问题修复优先于交互便利性。
