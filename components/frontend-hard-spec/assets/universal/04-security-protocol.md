# 04 安全协议

## Scope

P0。约束前端认证信息、XSS、CSRF、敏感数据、权限边界、文件和第三方内容安全。

## Non-Scope

不替代后端鉴权、服务端校验、安全审计、基础设施和组织安全政策。

## Terms

- Secret：不得进入浏览器产物的凭据。
- Sensitive Data：受隐私、业务或权限保护的数据。
- Sanitization：按白名单清洗不可信内容。

## MUST

- 统一定义 token、cookie、CSRF、退出和刷新策略。
- 所有输入、URL、文件名、消息和 HTML 默认不可信。
- 字段脱敏、复制、导出和日志必须遵守数据权限。
- 上传和下载必须由服务端再次校验权限、类型和范围。
- 安全失败必须采用保守默认行为。

## MUST NOT

- MUST NOT 渲染未经清洗的 HTML。
- MUST NOT 将 secret、token 或生产凭据写入源码、URL、日志或公开变量。
- MUST NOT 用前端隐藏替代后端鉴权。
- MUST NOT 在监控或埋点记录敏感原值。

## SHOULD

- SHOULD 使用 CSP、受控 sanitizer、依赖安全扫描和短期下载 URL。
- SHOULD 对高风险输入、文件和权限变化建立专项测试。

## Contract

```text
DataClass, AllowedStorage, DisplayRule, MaskRule,
CopyRule, ExportRule, LogRule, BackendEnforcement
```

## Checklist

- [ ] 不可信输入有安全处理。
- [ ] 敏感信息未进入不安全位置。
- [ ] 前后端权限边界一致。
- [ ] 文件和 HTML 有明确策略。
- [ ] 日志与埋点已脱敏。

## Examples

### 内容示例，可删除

错误响应先转成安全错误码和用户文案，仅显示可追踪编号，不渲染原始 HTML。

## Anti-patterns

把 access token 放进 URL，或前端拿到全量敏感数据后仅通过 CSS 隐藏。

## Ownership

安全 Owner 负责政策，平台 Owner 负责基础能力，业务与后端 Owner 负责数据权限，前端负责安全呈现。

## Change Policy

任何安全放宽必须经过风险评估、批准和期限；高危问题修复优先于交互便利性。
