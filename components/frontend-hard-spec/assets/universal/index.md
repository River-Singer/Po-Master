# 通用前端工程协作协议总入口

> 本目录是框架无关的前端 hard spec。它不规定 Vue、React 或 Svelte 的写法，只规定前端开发必须具备的治理、契约、工程、体验和交付规则。

本 `index.md` 只保留 **地图 + 注入基线 + 追加注入表 + 元规则链接**。规范源权威性、生命周期、开发前后清单、全局禁止和协议文件结构约束都拆到了 `meta/` 子目录，避免入口文件继续膨胀。

## 元规则（拆分至 meta/）

- `meta/authority-and-priority.md` — 规范源权威性、维护来源、优先级定义、协议冲突优先级、重复职责边界。
- `meta/lifecycle.md` — Spec 生命周期表与冻结含义。
- `meta/dev-checklist.md` — 开发前 Pre-Development Checklist、开发后 Spec Update Review。
- `meta/global-prohibitions.md` — 目录结构硬约束、使用方式、单个协议文件标准结构。

## 协议地图

| 编号 | 优先级 | criticality | injection_mode | stages | triggers | 文档 id | 固定文件名 | 核心职责 |
|---:|:---:|:---:|:---:|:---:|:---:|---|---|---|
| 01 | P0 | critical | always | prepare,implement,check,release | - | `universal:development-checklist-protocol` | `01-development-checklist-protocol.md` | 开发动作、范围、同步和验证证据 |
| 02 | P0 | critical | always | prepare,implement,check,release | - | `universal:ai-generated-code-protocol` | `02-ai-generated-code-protocol.md` | AI 预检、复用、边界、事实和验证 |
| 03 | P0 | critical | always | prepare,implement,check,release | - | `universal:acceptance-gate-protocol` | `03-acceptance-gate-protocol.md` | Review、提测、上线门禁 |
| 04 | P0 | critical | always | prepare,implement,check,release | - | `universal:security-protocol` | `04-security-protocol.md` | 认证、XSS、敏感数据、文件和安全边界 |
| 05 | P0 | critical | always | prepare,implement,check,release | - | `universal:environment-configuration-protocol` | `05-environment-configuration-protocol.md` | 环境、变量、API、Mock、日志和配置 |
| 06 | P0 | critical | always | prepare,implement,check,release | - | `universal:change-governance-protocol` | `06-change-governance-protocol.md` | 公共变更、影响、兼容、废弃和迁移 |
| 07 | P0 | critical | always | prepare,implement,check,release | - | `universal:frontend-backend-communication-protocol` | `07-frontend-backend-communication-protocol.md` | 前后端正式契约、幂等、并发和版本 |
| 08 | P0 | critical | always | prepare,implement,check,release | - | `universal:role-responsibility-protocol` | `08-role-responsibility-protocol.md` | Owner、RACI、评审和裁决边界 |
| 09 | P0 | critical | always | prepare,implement,check,release | - | `universal:module-boundary-protocol` | `09-module-boundary-protocol.md` | 目录职责、依赖方向和公开入口 |
| 10 | P0 | critical | always | prepare,implement,check,release | - | `universal:engineering-tooling-protocol` | `10-engineering-tooling-protocol.md` | 类型、Lint、契约、测试、CI 和 ADR |
| 11 | P1 | standard | always | prepare,implement,check,release | - | `universal:dependency-package-management-protocol` | `11-dependency-package-management-protocol.md` | 包管理、锁文件、依赖评审和供应链 |
| 12 | P1 | standard | always | prepare,implement,check,release | - | `universal:business-rules-protocol` | `12-business-rules-protocol.md` | 领域规则、状态流转和后端兜底 |
| 13 | P1 | standard | always | prepare,implement,check,release | - | `universal:monetary-precision-protocol` | `13-monetary-precision-protocol.md` | 金额、币种、精度、舍入和汇总 |
| 14 | P1 | standard | always | prepare,implement,check,release | - | `universal:data-model-protocol` | `14-data-model-protocol.md` | DTO、Adapter、Domain Model、ViewModel |
| 15 | P1 | standard | always | prepare,implement,check,release | - | `universal:request-api-protocol` | `15-request-api-protocol.md` | 前端请求封装、取消、重试和错误归一化 |
| 16 | P1 | standard | always | prepare,implement,check,release | - | `universal:error-handling-protocol` | `16-error-handling-protocol.md` | 错误分类、呈现、边界和恢复 |
| 17 | P1 | standard | always | prepare,implement,check,release | - | `universal:permission-protocol` | `17-permission-protocol.md` | 菜单、页面、按钮、字段和数据范围 |
| 18 | P1 | standard | always | prepare,implement,check,release | - | `universal:state-management-protocol` | `18-state-management-protocol.md` | local/page/global/server/url/form 状态 |
| 19 | P1 | standard | always | prepare,implement,check,release | - | `universal:cache-protocol` | `19-cache-protocol.md` | 缓存 key、隔离、刷新和失效 |
| 20 | P1 | standard | always | prepare,implement,check,release | - | `universal:testing-protocol` | `20-testing-protocol.md` | 单元、组件、契约、E2E、视觉和性能测试 |
| 21 | P1 | standard | always | prepare,implement,check,release | - | `universal:design-system-protocol` | `21-design-system-protocol.md` | Token、组件视觉、状态和设计合法性 |
| 22 | P1 | standard | always | prepare,implement,check,release | - | `universal:theme-protocol` | `22-theme-protocol.md` | 主题 token、切换、持久化和第三方同步 |
| 23 | P1 | standard | always | prepare,implement,check,release | - | `universal:accessibility-protocol` | `23-accessibility-protocol.md` | 键盘、焦点、语义、读屏和对比度 |
| 24 | P1 | standard | always | prepare,implement,check,release | - | `universal:component-protocol` | `24-component-protocol.md` | 组件分层、复用、Props、Events、Slots |
| 25 | P1 | standard | always | prepare,implement,check,release | - | `universal:page-structure-protocol` | `25-page-structure-protocol.md` | Page Contract、页面类型和区域顺序 |
| 26 | P1 | standard | always | prepare,implement,check,release | - | `universal:style-layout-protocol` | `26-style-layout-protocol.md` | CSS、尺寸、溢出、层级和响应式 |
| 27 | P1 | standard | always | prepare,implement,check,release | - | `universal:rendering-state-protocol` | `27-rendering-state-protocol.md` | loading、empty、error、partial、offline |
| 28 | P1 | standard | always | prepare,implement,check,release | - | `universal:form-protocol` | `28-form-protocol.md` | 表单模型、校验、提交、草稿和冲突 |
| 29 | P1 | standard | always | prepare,implement,check,release | - | `universal:routing-url-protocol` | `29-routing-url-protocol.md` | 路由、URL 状态、返回恢复和异常页面 |
| 30 | P1 | standard | always | prepare,implement,check,release | - | `universal:data-grid-protocol` | `30-data-grid-protocol.md` | 表格壳、列宽、虚拟化、列配置和导出 |
| 31 | P1 | standard | always | prepare,implement,check,release | - | `universal:performance-protocol` | `31-performance-protocol.md` | 预算、分包、分页、虚拟化和并发 |
| 32 | P1 | standard | always | prepare,implement,check,release | - | `universal:file-import-export-protocol` | `32-file-import-export-protocol.md` | 文件、模板、导入、导出和任务结果 |
| 33 | P2 | advisory | always | prepare,implement,check,release | - | `universal:release-versioning-protocol` | `33-release-versioning-protocol.md` | 版本、灰度、发布、回滚和 breaking change |
| 34 | P2 | advisory | always | prepare,implement,check,release | - | `universal:monitoring-logging-protocol` | `34-monitoring-logging-protocol.md` | 错误、白屏、日志、版本和 source map |
| 35 | P2 | advisory | always | prepare,implement,check,release | - | `universal:mock-protocol` | `35-mock-protocol.md` | 契约 Mock、异常、大数据和启停 |
| 36 | P2 | advisory | always | prepare,implement,check,release | - | `universal:feature-flag-protocol` | `36-feature-flag-protocol.md` | 功能开关、灰度、关闭态和清理 |
| 37 | P2 | advisory | always | prepare,implement,check,release | - | `universal:browser-device-compatibility-protocol` | `37-browser-device-compatibility-protocol.md` | 浏览器、设备、分辨率和缩放矩阵 |
| 38 | P2 | advisory | always | prepare,implement,check,release | - | `universal:internationalization-protocol` | `38-internationalization-protocol.md` | i18n、日期、数字、币种、单位和枚举 |
| 39 | P2 | advisory | always | prepare,implement,check,release | - | `universal:copywriting-protocol` | `39-copywriting-protocol.md` | 按钮、确认、错误、空态和风险文案 |
| 40 | P2 | advisory | always | prepare,implement,check,release | - | `universal:analytics-protocol` | `40-analytics-protocol.md` | 行为事件、字段、时机、去重和隐私 |
| 41 | P2 | advisory | always | prepare,implement,check,release | - | `universal:design-handoff-protocol` | `41-design-handoff-protocol.md` | 设计状态、组件来源、视口和验收交付 |
| 42 | P1 | standard | always | prepare,implement,check,release | - | `universal:browser-runtime-lifecycle-protocol` | `42-browser-runtime-lifecycle-protocol.md` | 监听、请求、Worker、长连接和页面生命周期资源释放 |
| 43 | P1 | standard | always | prepare,implement,check,release | - | `universal:time-temporal-protocol` | `43-time-temporal-protocol.md` | 时间点、日期、时区、持续时长和 Clock 语义 |
| 44 | P0 | critical | always | prepare,implement,check,release | - | `universal:privacy-data-lifecycle-protocol` | `44-privacy-data-lifecycle-protocol.md` | 数据最小化、目的、用户控制、保留和清理 |
| 45 | P1 | standard | always | prepare,implement,check,release | - | `universal:browser-storage-protocol` | `45-browser-storage-protocol.md` | 客户端存储选择、隔离、迁移、配额和清理 |

## 默认注入基线

使用本规范时默认注入：

```text
universal:index
universal:development-checklist-protocol
universal:ai-generated-code-protocol
universal:acceptance-gate-protocol
universal:security-protocol
universal:change-governance-protocol
universal:role-responsibility-protocol
universal:module-boundary-protocol
universal:engineering-tooling-protocol
universal:privacy-data-lifecycle-protocol
```

环境、API 或运行行为相关任务追加 `universal:environment-configuration-protocol` 和 `universal:frontend-backend-communication-protocol`。

## 按任务追加注入

| 任务类型 | 必须追加的协议 |
|---|---|
| 新增/升级/删除依赖 | 11、20、33 |
| 业务规则、状态流转 | 12、14、16、17、20 |
| 金额、比例、报表 | 12、13、14、20、43 |
| API、联调、认证、错误 | 05、07、14–19、35、42 |
| 新建/修改页面 | 21–29、31、37–39、41、42 |
| 新建/修改组件 | 21–24、26–28、31、41、42 |
| 宽表、报表、列宽 | 19、20、23、26、27、30、31 |
| 表单和编辑流程 | 12–19、23、28 |
| 导入导出和异步任务 | 04、07、16、17、19、20、31、32、34、35、42、45 |
| 发布、灰度、回滚 | 03–06、20、33、34、36 |
| 埋点和用户行为 | 04、08、34、40、44 |
| 日期、时间、时区、日程 | 07、14、20、28、38、43 |
| 定时器、监听、订阅、实时连接、Worker | 15、18、20、31、34、42 |
| Cookie、Web Storage、IndexedDB、离线缓存 | 04、18、19、20、44、45 |
| 个人信息、敏感权限、第三方 SDK | 04、08、20、34、40、44、45 |

同一任务命中多行时取并集；数字用于查表，实际注入必须使用文档 ID。
