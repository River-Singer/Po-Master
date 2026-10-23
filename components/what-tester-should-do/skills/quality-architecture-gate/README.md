# quality-architecture-gate

一个面向企业前端或后端项目的综合质量门禁 Skill。

事前先探测项目目标（前端/后端，探测规则见 `SKILL.md` §2.5），按探测结果分派到 `frontend-checks` 或 `backend-checks` 子流程，再采用事前、事中、事后闭环。事前先读取业务文档并生成业务测试用例，开始执行前由用户确认本轮启用的测试类别与子范围：

- `CODE`：纯代码与工程质量测试；
- `ARCH`：架构与分层/职责边界审查；
- `SMOKE`：冒烟测试；
- `BUSINESS`：文档驱动业务测试；
- `PERFORMANCE`：性能工程测试；
- `SECURITY`：前端安全测试；
- `COMPATIBILITY`：兼容性测试；
- `NF`：剩余非功能专项测试。

控件数据流沿用这八类：静态结构链归 `ARCH / CONTROL_DATA_FLOW_STATIC`，真实浏览器、网络、存储与回显补证归 `SMOKE` 或 `BUSINESS / CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`。静态通过不代表运行时成功。

frontend-checks 子流程按项目目录层执行差异化检查：

- 架构边界和依赖方向；
- app/platform/api/domain/feature/shared/page/generated 分层测试；
- Vitest/Istanbul 覆盖率、执行类覆盖率与变化覆盖率；
- OpenAPI/DTO/API adapter 契约；
- 前端与后端职责；
- 架构臃肿、重复抽象和认知成本；
- 包体积、请求瀑布、主线程和用户体验；
- Playwright E2E 与部署后冒烟；
- 发布阻断结论。

backend-checks 子流程（最小集，详见 `references/backend-checks.md`）执行 controller/service/repository 分层、依赖方向、启动与健康检查、核心 API 烟雾、DB 连接、性能/并发/慢查询/安全等检查。

## 调用

```text
/quality-architecture-gate
```

示例：

```text
请使用 quality-architecture-gate 检查当前项目。
先读取业务和架构文档，生成 BUSINESS 业务测试用例与八类候选测试范围；
在执行任何命令前，先让我确认本轮启用 CODE、ARCH、SMOKE、BUSINESS、PERFORMANCE、SECURITY、COMPATIBILITY、NF 中的哪些类别及其子范围。
```

## 文件

- `SKILL.md`：完整执行协议；
- `references/layer-test-matrix.md`：按目录层测试矩阵（frontend-checks）；
- `references/coverage-policy.md`：覆盖率门禁（含执行类覆盖率）；
- `references/frontend-backend-boundary.md`：前后端职责判定（frontend-checks）；
- `references/architecture-bloat-ux-checks.md`：架构臃肿与体验检查（frontend-checks）；
- `references/vue-vite-nginx-checks.md`：Vue/Vite/Nginx 专项（frontend-checks）；
- `references/backend-checks.md`：backend-checks 子流程最小可执行检查集；
- `templates/frontend-quality-gate-report.md`：报告模板；
- `templates/test-plan.md`：变更驱动测试计划；
- `scripts/import-boundary-scan.mjs`：零依赖 import 边界初筛；
- `scripts/coverage-gate.mjs`：覆盖率阈值检查（含执行类覆盖率）；
- `SKILL.md` §2.5：由主 agent 执行的目标探测规则
  （frontend/backend/monorepo；没有独立 detector 脚本）；
- `config/quality-gate.example.json`：默认配置示例。

- `references/test-scope-taxonomy.md`：测试类别与确认模型；
- `references/control-data-flow-audit.md`：控件静态结构链、runtime 补证、计数与 fail-closed 报告契约；
- `references/test-lifecycle-and-scope-confirmation.md`：三阶段生命周期与强制确认门。
