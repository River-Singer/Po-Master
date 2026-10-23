---
name: quality-architecture-gate
description: 对前端或后端项目执行业务文档驱动、目录分层感知的综合质量验收。事前先探测项目目标（前端/后端），按探测结果分派到 frontend-checks 或 backend-checks 子流程，再采用事前、事中、事后三阶段闭环：先阅读业务与架构文档并生成可追溯测试用例，经过用户明确确认本轮测试类别与各类别子范围后再执行测试，最后完成覆盖率、架构边界、API 契约、前后端职责、性能体验、E2E/冒烟和发布门禁分析。当需要判断项目是否可联调、可提测、可发布，或评估当前开发方式是否过度设计和架构臃肿时使用。
---

# 质量与架构验收

## 1. 目标

本 Skill 不把“系统能跑起来”视为质量完成。它在事前阶段探测项目目标（前端或后端），按探测结果分派到 `frontend-checks` 或 `backend-checks` 子流程（探测规则见 §2.5，子流程差异见 §6.5）。两个子流程共享同一套三阶段闭环、范围确认模型、输出契约、测试类别分类和严重级别；仅检查项随目标不同而替换。本节七个问题以 `frontend-checks` 为主描述，`backend-checks` 的等价检查项见 §6.5。

本 Skill 回答七个问题：

1. 项目能否构建、运行和部署？
2. 代码是否遵守目录职责、依赖方向和公开入口？
3. 每个架构层是否有匹配其风险的测试？
4. 代码覆盖率是否覆盖了真正重要的规则、分支和失败路径？
5. 前端与后端职责是否清晰，是否存在重复业务逻辑或错误的数据编排？
6. 当前抽象是否降低维护成本，还是造成架构臃肿、请求瀑布和体验下降？
7. 当前版本是否允许进入联调、系统测试、预发布或生产？

本 Skill 将冒烟测试作为综合验收的一部分，而不是全部。测试必须遵循“事前建模与业务用例生成 → 用户确认测试类别及各类别子范围 → 事中分类执行与取证 → 事后归因与放行”的闭环。

本 Skill 的测试范围分为 `CODE` 纯代码测试、`ARCH` 架构与前后端边界审查、`SMOKE` 冒烟测试、`BUSINESS` 文档驱动业务测试、`PERFORMANCE` 性能工程、`SECURITY` 前端安全、`COMPATIBILITY` 兼容性和 `NF` 非功能专项（剩余）。业务测试用例只决定 `BUSINESS` 的执行清单，不能代替对其他测试类别的确认。

控件数据流不新增第九类。静态结构审计固定归入 `ARCH / CONTROL_DATA_FLOW_STATIC`；需要真实浏览器、网络、存储或服务端副作用证明的部分归入 `SMOKE` 或 `BUSINESS / CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`。两类子范围分别确认、执行和报告，详细契约见 `references/control-data-flow-audit.md`。

## 2. 调用方式

**必须由用户显式调用，禁止后台静默执行。**

触发方式：

- `/quality-architecture-gate`
- “执行质量与架构验收”
- “按目录结构检查测试和覆盖率”
- “审查架构职责、架构臃肿和用户体验”
- “判断这个项目是否可以提测或发布”
- “执行验证计划”或“运行 plan run 并诊断失败”
- “执行控件数据流审计”或“检查 control data flow”
- “执行前端质量与架构验收”（兼容旧说法，等价于 `--target frontend`）
- “执行后端质量与架构验收”（等价于 `--target backend`）

开始时宣布：

> 正在使用 quality-architecture-gate 技能执行质量与架构验收。

## 2.5 目标探测

事前阶段的第一步是**探测被测项目目标**，探测结果决定走 `frontend-checks` 还是 `backend-checks` 子流程。探测只读取项目根的 manifest 文件，不执行任何构建或测试命令。

### 2.5.1 探测规则

按以下顺序读取项目根目录的 manifest 文件：

| Manifest 文件 | 判定 |
|---|---|
| `package.json` 且 `dependencies`/`devDependencies` 含 Vue / React / Angular / Svelte / Nuxt / Next 等前端框架 | `frontend` |
| `pom.xml` | `backend`（JVM） |
| `composer.json` | `backend`（PHP） |
| `requirements.txt` / `pyproject.toml` | `backend`（Python） |
| `go.mod` | `backend`（Go） |
| `Cargo.toml` | `backend`（Rust） |

判定优先级：

1. **同时存在前端 manifest 和后端 manifest（monorepo）**：默认 `frontend`，并在事前缺口清单和日志中输出 `warning`，提示可用 `--target backend` 覆盖（MVP 不报错，不阻断）。
2. **只存在前端 manifest**：`frontend`。
3. **只存在后端 manifest**：`backend`。
4. **都无法识别**：默认 `frontend`，并在日志中输出 `warning`，提示用户用 `--target frontend|backend` 显式指定；若用户未指定，按 `frontend-checks` 子流程执行但标注探测不确定。

### 2.5.2 用户覆盖

用户可在调用时显式指定目标，覆盖探测结果：

- `--target frontend`：强制走 `frontend-checks`；
- `--target backend`：强制走 `backend-checks`。

显式指定优先于自动探测；探测结果与显式指定不一致时，以显式指定为准并在日志中记录差异。

### 2.5.3 探测落地

探测结果写入 `planning/pre-test-analysis.md` 和 `report-data.json.project.target`，取值为 `frontend` / `backend`。后续 §6.3 事中执行按此结果分派到对应子流程。`frontend-checks` 子流程的检查项见 §6.3 步骤 7-10 与 `references/layer-test-matrix.md`、`references/vue-vite-nginx-checks.md`、`references/frontend-backend-boundary.md`、`references/architecture-bloat-ux-checks.md`；`backend-checks` 子流程的检查项见 §6.5 与 `references/backend-checks.md`。

## 2.6 POMaster 验证计划执行桥

目标项目安装 POMaster vNext CLI 时，开发 agent 在用户已确认的测试范围内使用以下固定链路：

```text
pomaster plan compile --task <TASK.*>
pomaster plan run --task <TASK.*> --execution-id <AGX-n> --diagnose-on-failure
pomaster control-data-flow analyze [--report-only]
运行时确认候选 → replay-against-spec → closeout
```

`plan compile` 负责把 acceptance、影响闭包和 catalog tool binding 编译成可执行义务；`plan run` 调用真实工具并写入 GRN。失败、阻塞、工具缺席和 `NOT_RUN` 都保持非绿，`--diagnose-on-failure` 只补诊断证据，不替代修复或复测。CLI 不在座时按 §6 手工执行同一语义链，并在报告中记录缺席能力。

`CONTROL_DATA_FLOW` 的静态 analyzer 与运行时确认是两层证据：静态 `proven` / `broken` / `unknown` 结论必须保留来源和锚点；动态边、跨框架边界、浏览器反馈或标记为 `runtime_confirmation_required` 的项目只能形成候选。候选实际执行并绑定证据之前，不得计为 PASS。

## 3. 工具和安全约束

### 3.1 项目内工具

用户显式调用本 Skill 后，事前阶段只允许读取文档、源码、配置和已有报告。生成测试用例并获得用户范围确认后，才可使用项目已经安装和声明的测试工具，例如：

- ESLint、Stylelint、TypeScript；
- Vitest、Jest、Vue Test Utils、Testing Library；
- Playwright、Cypress；
- Istanbul、V8 coverage、c8；
- dependency-cruiser、Madge、Knip；
- Lighthouse CI、axe；
- Vite/Webpack bundle analyzer；
- 项目已有的架构扫描、契约测试和质量门禁脚本。

禁止因为“测试方便”而自动安装新依赖。若缺少工具，只输出建议和配置模板，除非用户明确批准安装。

### 3.2 浏览器、MCP 和外部环境

使用浏览器 MCP、远程浏览器、外部测试平台、测试账号或非本地 URL 前，必须明确说明：

1. 使用什么工具；
2. 检查哪些内容；
3. 是否访问外部环境；
4. 是否登录；
5. 是否可能产生业务写入；
6. 数据如何清理。

这些权限应纳入“测试范围确认卡”。用户已在范围确认中明确同意时，不重复确认；范围外的新工具、账号、环境或写入行为必须追加确认。生产环境默认只读。

### 3.3 禁止行为

- 不猜测环境变量、账号、接口语义和业务规则；
- 不把前端校验当作后端安全校验；
- 不提交、审批、支付、删除或修改生产数据；
- 不为提高覆盖率编写无意义断言；
- 不擅自调整覆盖率阈值以使构建通过；
- 不自动修改架构协议、API 契约或业务计算口径；
- 不把未执行的测试写成“通过”。

## 4. 输入与证据优先级

事前阶段按顺序读取并登记来源：

1. 用户提供的业务文档：业务蓝图、BP、PRD、流程、角色、权限、规则、字段、公式、原型和验收标准；
2. 项目级 AI/开发说明：`AGENTS.md`、`CLAUDE.md` 等；
3. 架构协议、模块边界协议、目录规范；
4. OpenAPI/GraphQL Schema、DTO、错误码和接口文档；
5. `package.json`、锁文件、构建与测试配置；
6. `src/`、`tests/` 和部署目录；
7. CI/CD、Docker、Nginx、CDN、环境配置；
8. 已有测试用例、缺陷、覆盖率、性能和线上监控报告。

业务文档用于确定“系统应该做什么”，代码、契约和运行证据用于确定“系统实际做了什么”。若二者冲突，必须记录冲突和 `TODO_CONFIRM`，不得自行选择一方作为最终业务口径。

若项目已有协议，以项目协议为准；本 Skill 的默认规则只能补充，不能覆盖项目已批准的 P0/P1 规则。任何无法读取、版本不明或相互矛盾的输入，都必须进入事前缺口清单。

## 5. 项目规模与严格度

| 类型 | 验收策略 |
|---|---|
| Demo/原型 | 构建、核心规则、关键页面、最低冒烟；允许低覆盖率但必须标出债务 |
| 小型团队项目 | 完整分层测试建议、变化覆盖率、API 契约和关键 E2E |
| 企业项目 | 全量架构边界、分层覆盖率、契约、性能、可访问性、发布门禁 |
| 过渡迁移项目 | 新代码执行目标架构；遗留代码采用基线不下降和触碰即治理 |
| Monorepo | 逐包检查并增加跨包依赖、公共 API 和重复依赖审查 |

## 6. 三阶段测试闭环与强制确认门

详细规则见 `references/test-lifecycle-and-scope-confirmation.md` 和 `references/test-scope-taxonomy.md`。

### 6.1 状态机

每次执行必须处于以下一个状态：

```text
PRE_TEST_ANALYSIS
    ↓
SCOPE_CONFIRMATION_PENDING
    ↓ 用户明确确认
SCOPE_CONFIRMED
    ↓
TEST_EXECUTION
    ↓
POST_TEST_ANALYSIS
    ↓
COMPLETED
```

禁止从 `PRE_TEST_ANALYSIS` 或 `SCOPE_CONFIRMATION_PENDING` 直接进入测试执行。没有用户明确确认时，所有测试门禁保持 `NOT_RUN`，总体状态保持 `UNVERIFIED`。

### 6.2 事前：理解业务、生成业务用例、确认测试类别与子范围

#### 步骤 0：初始化报告目录

在被测项目根目录创建本次独立报告目录，初始化：

- `planning/pre-test-analysis.md`；
- `planning/test-cases.md`；
- `planning/test-scope-confirmation.md`；
- `result-check.md`；
- `report-data.json`；
- `final-report.html`；
- `evidence/`。

此时 `report-data.json.lifecycle.phase` 必须为 `PRE_TEST_ANALYSIS`。

#### 步骤 1：建立输入文档清单

记录每份输入的：

- 文档名称、版本、日期和 Owner；
- 覆盖的业务域、角色、流程和规则；
- 是否为已确认事实；
- 与其他文档是否冲突；
- 可追溯引用位置；
- 缺失或需要确认的内容。

优先读取用户提供的业务文档，再读取源码和测试。不得只根据页面名称猜业务规则。

#### 步骤 2：建立业务与系统测试模型

从文档中提取：

- 用户角色和权限边界；
- 核心业务对象、状态和生命周期；
- 主流程、分支流程、异常流程和回退流程；
- 字段、校验、公式、精度和权威口径；
- 页面、路由、组件、接口和后端服务映射；
- 数据创建、修改、删除和审计风险；
- 性能、兼容性、安全和可访问性要求；
- 前端预览规则与后端权威规则的边界。

输出业务需求到测试条件的可追溯矩阵。每个高风险需求必须至少映射一个正向用例和一个失败/边界用例。

#### 步骤 3：建立项目、架构与变更画像

识别：

- 框架、构建工具、包管理器、路由和状态管理；
- 请求层、服务端状态缓存、表单和 UI 组件库；
- 可交互控件入口、事件绑定、状态库、请求/持久化边界和可用的浏览器运行时证据工具；
- 单元、组件、集成、契约、E2E 和覆盖率工具；
- 目录层、Owner、依赖方向和公开入口；
- 原型目录、目标目录和迁移状态；
- Git diff 或用户指定变更范围；
- 变更影响的 domain、feature、contract、权限、接口、计算和性能。

禁止仅根据常见目录名推断职责；必须优先读取项目协议。

#### 步骤 4：生成候选测试资产

开始测试前，先生成两类候选资产：

1. **测试类别子范围清单**：为 `CODE`、`ARCH`、`SMOKE`、`BUSINESS`、`PERFORMANCE`、`SECURITY`、`COMPATIBILITY` 和 `NF` 列出可执行子项、执行方法、环境、风险和证据要求；
2. **BUSINESS 业务测试用例**：依据业务文档生成可追溯的详细用例。

纯代码测试、架构审查和冒烟测试不需要被强行伪装成业务用例 ID，但必须形成可确认的子范围清单。BUSINESS 用例必须至少包含：

- 唯一用例 ID；
- 来源需求/文档/规则；
- 优先级 P0-P3；
- 业务域、角色、页面、接口和目标目录层；
- 前置条件和测试数据；
- 操作步骤；
- 预期结果；
- 是否产生数据写入及清理策略；
- 所需账号、环境和工具；
- 自动化候选与覆盖率归属；
- 证据要求。

BUSINESS 用例至少覆盖：

- 业务主链路、分支、异常和回退；
- 角色权限和数据范围；
- 字段校验、业务计算、精度和边界；
- 状态流转、重复提交、并发和失败恢复；
- 页面、接口与后端权威规则的一致性。

测试类别清单和 BUSINESS 用例统一写入 `planning/test-cases.md`。必须分别汇总八类测试的候选范围，并单独统计 BUSINESS 的候选用例数量、P0/P1 数量、执行条件和数据写入等级。

前端项目还必须把控件候选分母写入 `ARCH / CONTROL_DATA_FLOW_STATIC`；对动态分派、真实 API、浏览器调度、服务端持久化、刷新读回或可见反馈等静态不可证明事实，生成对应的 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION` 候选，不得把它们并入静态通过数。

#### 步骤 5：强制确认测试类别与各类别子范围

生成业务用例后，AI 必须停止并向用户展示“测试范围确认卡”。确认卡首先列出本轮是否启用以下顶层测试类别：

1. `CODE`：纯代码与工程质量测试，包括 lint、typecheck、build、单元/组件/契约测试和覆盖率；
2. `ARCH`：目录依赖、公开入口、API 与前后端职责、架构臃肿、BFF 建议，以及可单独选择的 `CONTROL_DATA_FLOW_STATIC`；
3. `SMOKE`：目标环境的首页、登录、静态资源、路由、API、控制台、核心只读链路，以及确认的 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`；
4. `BUSINESS`：依据业务文档生成的待测试用例；涉及关键控件时列出对应的 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`；
5. `NF`：性能、Bundle、大表格、可访问性、兼容性、安全和失败恢复。

然后分别列出每个类别的候选子范围、推荐状态、环境、工具、账号、写入等级、排除项和残余风险。`BUSINESS` 还必须列出候选套件、用例数量、P0/P1 数量及可选的用例 ID/优先级范围。

用户确认必须同时确定“启用哪些测试类别”和“每类测到什么程度”。例如：

> 确认 CODE 全量、ARCH 全量、SMOKE 测试环境核心路由且只读、BUSINESS 仅 P0/P1 用例、PERFORMANCE 仅 bundle 与大表格、NF 仅可访问性；允许测试账号登录，禁止生产写入。

也可以确认已经完整列明的推荐组合。只有完成上述确认，才可将状态改为 `SCOPE_CONFIRMED`。

以下行为不构成确认：

- 用户只说“开始分析”；
- 用户只上传文档；
- 用户只说“都测一下”但确认卡没有列明类别与子范围；
- AI 自己给出推荐范围；
- 之前对项目开发范围的确认；
- 没有列出用例或套件的泛化“可以测试”。

确认内容写入 `planning/test-scope-confirmation.md`、`report-data.json.lifecycle.scopeConfirmation` 和 `report-data.json.testScope.categories`。未确认前禁止运行 lint、typecheck、build、unit、coverage、E2E、浏览器测试或远程环境检查；只允许读取文档、源码、配置和已有报告，生成计划与用例。

### 6.3 事中：按确认范围执行、取证和控制偏差

> **子流程分派**：本节步骤 6-11 描述的是 **`frontend-checks` 子流程**（Vue/React/Angular 等前端项目的检查项），行为与改造前等价。若 §2.5 探测结果为 `backend`，则改走 **§6.5 `backend-checks` 子流程**，本节步骤 7-10 的前端专有检查（`vue-vite-nginx-checks`、`layer-test-matrix` 的 app/platform/api/domains/... 层、`frontend-backend-boundary` 的前端侧、`architecture-bloat-ux-checks`）替换为 §6.5 的后端检查项；步骤 6（范围冻结）、步骤 11（实时记录）、§6.4 事后归因与放行在两个子流程间共享不变。

#### 步骤 6：冻结测试范围

将用户确认的：

- 顶层测试类别；
- 每个类别的子范围；
- BUSINESS 测试套件、优先级、标签或用例 ID；
- 环境；
- 账号和权限；
- 数据写入规则；
- 允许工具；
- 排除项；

写入范围快照。事中只能执行范围快照内的类别和子范围。未选择的类别必须保持 `SKIPPED_BY_CONFIRMATION` 或 `NOT_RUN`，不得显示为通过。

若需要新增测试类别、切换环境、提高写入等级，或发现新的 P0/P1 风险需要扩大子范围，必须：

1. 暂停相关扩展测试；
2. 记录发现和建议新增用例；
3. 向用户追加确认；
4. 获得确认后更新范围版本。

不得静默扩测。

#### 步骤 7：执行 CODE 与 ARCH 类别

仅当用户确认相应类别时，按确认子范围和项目已有脚本执行：

- 锁文件、lint、stylelint、typecheck、build；
- 测试发现、依赖、秘密和生产构建检查；
- Owner layer、依赖方向、public entry、跨 domain 和循环依赖；
- 生成物、过渡 wrapper 和架构迁移约束。
- `CONTROL_DATA_FLOW_STATIC`：对确认的控件分母追踪 control → event → handler/action → state/transform → transport/storage/effect → response/readback → rendered feedback；分别记录 proven、broken、unknown、not_applicable 和源码锚。

静态结果只证明配置分母内的结构接线。零分母、工具未运行、解析失败或存在 unknown 时不得写成通过；需要 runtime 补证的事实必须进入 SMOKE/BUSINESS 候选或未验证项。

构建失败、类型错误、秘密泄露或核心架构阻断必须立即记录，但除安全或环境风险外，不擅自停止其他已确认且仍可执行的独立用例。

#### 步骤 8：执行 BUSINESS、SMOKE 与分层测试

仅执行用户确认的 BUSINESS 和 SMOKE 子范围；测试必须跟随职责，详细矩阵见 `references/layer-test-matrix.md`：

- `app`：启动、Provider、路由和错误边界；
- `platform`：认证、权限、运行配置、query、监控和 worker；
- `api`：HTTP、错误映射、序列化、取消、重试和契约；
- `domains`：规则、计算、adapter、store/composable 和领域组件；
- `features`：跨领域用例和状态机；
- `shared`：组件、hooks、utils 和可访问性；
- `pages`：路由参数、数据状态、页面装配和交互；
- `generated`：生成一致性、类型检查和禁止手改；
- 部署与关键用户链路：E2E、Nginx、缓存、代理和冒烟。

对已确认的 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`，按 `references/control-data-flow-audit.md` 记录 locator/action、DOM 前后状态、相关网络或存储证据、console error 与最终回显/恢复断言。不得用截图像素变化替代数据链证明，也不得把未运行的 runtime 场景计入静态通过。

#### 步骤 9：覆盖率与风险覆盖

覆盖率同时检查：

- statements、lines、functions、branches；
- **执行类覆盖率（executable coverage）**：排除声明类文件（`*.d.ts`、纯 `types.ts`、纯 barrel `index.ts`、`src/generated/**`、fixture/mock/test）后的执行类代码覆盖率，作为重点门禁；总覆盖率作为参考；
- 变化代码覆盖率；
- 关键模块覆盖率；
- 已确认用例对需求和风险的覆盖；
- 未覆盖代码对应的业务风险。

默认阈值和规则沿用 `references/coverage-policy.md`（§2 阈值表含 `Executable` 列，执行类阈值比 total 严）。声明类文件的排除靠 istanbul/c8/pytest-cov 的 exclude 配置实现，不重造 AST；`scripts/coverage-gate.mjs` 在校验 total/group 阈值之外，额外输出“执行类覆盖率”一行并校验 `executableThresholds`。覆盖率只能证明代码被执行，不能替代业务断言和需求追溯。

#### 步骤 10：执行 ARCH 与 NF 专项

仅在用户确认 ARCH 或 NF 时，执行 `references/frontend-backend-boundary.md` 和 `references/architecture-bloat-ux-checks.md`：

- 契约来源、DTO、adapter 和错误归一化；
- 前端预览与后端权威规则；
- 鉴权、事务、幂等、审计和一致性；
- 请求瀑布、重复状态、空壳 wrapper 和变更扩散；
- 包体积、主线程、大表格、loading、错误恢复和可访问性。

#### 步骤 11：实时记录用例结果与证据

每个确认用例只能使用以下状态：

- `PASS`；
- `FAIL`；
- `BLOCKED`；
- `NOT_RUN`；
- `SKIPPED_BY_CONFIRMATION`；
- `NOT_APPLICABLE`。

必须记录实际结果、证据路径、问题 ID、执行环境和偏差。不得把“未执行”合并为“通过”。

### 6.4 事后：归因、补测、放行和汇报

#### 步骤 12：完成需求—用例—结果追溯

核对：

- 每个已确认需求是否有用例；
- 每个确认用例是否有结果；
- 每个失败结果是否有问题 ID；
- 每个 P0/P1 是否有 Owner、修复动作和回归用例；
- 每个未执行项是否有剩余风险。

#### 步骤 13：根因与整体架构分析

从整体架构角度判断：

- 缺陷属于前端实现、后端实现、契约、业务文档还是环境；
- 当前分层是否帮助后端，还是把跨领域编排和权威规则错误留在前端；
- 是否存在架构臃肿、重复状态、无意义抽象或客户端重计算；
- 缺陷是否会造成性能、可维护性、数据一致性或用户体验问题；
- 是否需要后端聚合/BFF、契约调整或业务 Owner 裁决。

#### 步骤 14：覆盖率复核与回归资产沉淀

输出：

- 覆盖率门禁结论；
- 需求覆盖缺口；
- 建议新增的单元、组件、契约、E2E 和冒烟测试；
- 可自动化用例；
- 必须进入长期回归集的 P0/P1 用例；
- 因文档缺失或环境阻塞而无法验证的残余风险。

#### 步骤 15：最终结论、落盘和一致性校验

最终结论只能是：

- ✅ **通过**：无 P0/P1，确认范围全部完成，质量门禁满足，关键证据完整；
- ⚠️ **有条件通过**：无 P0，存在受控 P1/P2，有 Owner、期限和绕行方案；
- ❌ **不通过**：存在 P0，关键 P1 未受控，或确认范围内关键用例/覆盖率/架构/契约门禁失败；
- ❔ **无法判定**：确认范围中的关键源码、环境、账号、契约或证据缺失。

放行阶段必须单独判断：联调、系统测试、预发布和生产。

所有结果必须写入
`outputs/skill-invocations/<timestamp>-quality-architecture-gate/`。更新
`result-check.md`、`report-data.json` 和 `final-report.html`，并校验：

- 测试范围版本、已确认测试类别、各类别子范围和用户确认记录一致；
- 每个测试类别的候选、确认、执行、通过、失败、阻塞、排除数量一致；
- BUSINESS 用例总数、确认数、执行数、通过数、失败数、阻塞数一致；
- 控件数据流静态与 runtime 补证的候选、确认、执行、proven/passed、broken/failed、unknown/blocked 和未运行数量一致；
- P0-P3 数量和问题 ID 一致；
- 覆盖率和放行结论一致；
- 未确认、未执行和不适用没有被显示为通过。

最终回复只提供报告目录、总体结论、确认范围完成情况和关键阻断项，不在聊天中复制整份报告。

### 6.5 backend-checks 子流程

当 §2.5 探测结果为 `backend`（或用户 `--target backend` 覆盖）时，事中执行改走本子流程。它与 `frontend-checks` 共享同一套三阶段状态机（§6.1）、范围确认门（§6.2 步骤 5）、实时记录规则（§6.3 步骤 11）、事后归因与放行（§6.4）；仅把前端专有检查项替换为后端等价检查项。详细可执行清单见 `references/backend-checks.md`，本节列出最小集。

backend-checks 不绑定具体语言脚本，实际工具调用由主 agent 按项目配置执行（与 frontend-checks 一致：pomaster 不主动调用，需主 agent 与用户确认后执行）。

#### 6.5.1 CODE：纯代码与工程质量

- **lint / 静态检查**：按探测语言选择——JVM 用 `mvn compile`/`checkstyle`/`spotbugs`，Python 用 `mypy`/`ruff`/`flake8`，PHP 用 `phpstan`，Go 用 `golangci-lint`，Rust 用 `cargo clippy`；
- **build**：`mvn package` / `pip build` / `go build` / `cargo build` 等项目构建命令；
- **unit / contract test**：JUnit/pytest/PHPUnit/go test/cargo test，以及 OpenAPI/消费者驱动契约测试；
- **coverage**：总覆盖率 + 执行类覆盖率（同 §6.3 步骤 9，排除声明类/生成类/DTO/fixture/mock/test），阈值沿用 `references/coverage-policy.md` §2。

#### 6.5.2 ARCH：目录分层与依赖

- **目录分层**：识别 `controller`/`service`/`repository`（或 `routes`/`handlers`/`models`，或 `cmd`/`internal`/`pkg`）等分层约定，按项目协议判定职责归属；
- **依赖方向**：上层依赖下层，禁止反向（如 controller 不被 repository 依赖）；跨层穿透与循环依赖必须标记；
- **public entry**：对外公开入口（API 路由、RPC handler、事件消费者）收敛在明确层，内部实现不暴露；
- **循环依赖**：包/模块级循环依赖必须检出并阻断或标记 P0/P1。

#### 6.5.3 SMOKE：启动与核心链路

- **启动**：服务能在目标环境启动，端口/配置/依赖中间件就绪；
- **健康检查**：`/health` 或等价探针返回正常；
- **核心 API 烟雾**：核心只读接口返回 2xx 且结构正确；
- **DB 连接**：数据库/缓存/MQ 连接池可建立，连接配置与权限正确。

#### 6.5.4 BUSINESS：文档驱动业务测试

与 frontend-checks 的 BUSINESS 完全一致：从 BP/PRD/流程文档生成可追溯用例，经用户确认子范围后执行。重点覆盖业务主链路、权限与数据范围、字段校验、业务计算与精度、状态流转、并发与幂等、审计与回退。

#### 6.5.5 NF：非功能专项

- **性能**：核心接口 P95/P99 延迟与吞吐，慢查询与 N+1；
- **并发**：并发写入与锁、竞态、幂等键；
- **连接池**：DB/缓存/HTTP 客户端连接池配置与泄漏；
- **慢查询**：SQL 执行计划、缺失索引、全表扫描；
- **安全**：注入（SQL/NoSQL/命令）、XSS、CSRF、越权（IDOR）、敏感信息泄露、鉴权与会话。

#### 6.5.6 归因与放行

backend-checks 的归因维度沿用 §8，但 `FE-CODE` 替换为 `BE-CODE`（controller/service/repository/模型/迁移实现），`BOUNDARY` 聚焦服务内分层与服务间契约，`DEPLOY` 聚焦容器/编排/配置/迁移脚本。放行结论与四阶段判断（联调/系统测试/预发布/生产）与 frontend-checks 共用 §6.4 步骤 15。

## 7. 严重级别

### P0：阻断

- 无法构建、白屏、核心入口不可用；
- 认证或权限绕过；
- 权威业务计算错误或前后端口径不可控；
- 关键 API 契约破坏且无兼容方案；
- 核心数据写错、丢失、重复提交或不可恢复；
- 重大跨层依赖违规导致循环或无法发布；
- 关键业务规则、权限、adapter 的覆盖率门禁失败；
- 生产密钥进入前端包；
- 核心链路在目标环境不可完成。

### P1：高风险

- 重要页面或功能严重受损；
- 大量请求瀑布、重复请求或明显主线程阻塞；
- 401/403、超时、失败状态不可恢复；
- 新代码未遵守目标目录或公共入口；
- adapter 复制业务规则或 DTO 漂移；
- 变化代码覆盖率未达标；
- 架构复杂度显著增加且无收益证明。

### P2：一般问题

- 次要功能、边界状态、可访问性或性能退化；
- 局部重复抽象、命名和职责不清；
- 测试缺少部分异常路径；
- 非关键路由或视觉问题。

### P3：改进建议

- 可维护性、可读性、测试数据组织、报告可视化和工具优化。

## 8. 问题归因

- `ARCH`：目录、依赖、公共入口、循环依赖；
- `TEST`：测试策略、断言、稳定性、测试数据；
- `COVERAGE`：覆盖率和未覆盖风险；
- `FE-CODE`：组件、页面、状态、路由和运行时；
- `API-CONTRACT`：Schema、DTO、错误码和版本兼容；
- `BOUNDARY`：前后端职责与业务权威性；
- `BACKEND`：后端实现、聚合、性能或鉴权；
- `DEPLOY`：Nginx、CDN、容器、证书、缓存；
- `PERF`：包体积、主线程、请求、渲染和缓存；
- `UX`：loading、错误、恢复、反馈、可访问性；
- `DATA`：测试数据、环境数据和数据状态；
- `SECURITY`：秘密、XSS、CSRF、权限和敏感信息；
- `UNKNOWN`：证据不足。

## 9. 输出目录与报告要求

输出必须符合 `references/output-contract.md`，并在被测项目根目录形成：

```text
outputs/skill-invocations/<YYYYMMDD-HHmmss>-quality-architecture-gate/
├── planning/
│   ├── pre-test-analysis.md
│   ├── test-cases.md
│   └── test-scope-confirmation.md
├── result-check.md
├── final-report.html
├── report-data.json
└── evidence/
```

其中：

- `planning/pre-test-analysis.md` 保存输入文档清单、业务测试模型、缺口和冲突；
- `planning/test-cases.md` 保存带来源追溯的候选与确认测试用例；
- `planning/test-scope-confirmation.md` 保存用户确认的范围快照和范围变更记录；
- `result-check.md` 使用 `templates/frontend-quality-gate-report.md`，保存完整技术检查；
- `report-data.json` 使用 `templates/report-data.example.json` 的字段结构，作为机器可读事实源；事后阶段完成 CODE 类别执行并拿到 coverage summary 后，`report-data.json` 必须写入 `effectiveCode` 字段（`{ statements, source, tool }`，取自覆盖率工具的 statements 总数；未执行 CODE 或无 summary 时 `statements: "no-runtime-data"`、`tool: "none"`；详见 `references/output-contract.md`）。
- `report-data.json.controlDataFlow` 分别保存 static 与 runtimeConfirmation；两者缺失或 `NOT_RUN` 时 HTML 必须保持中性状态并进入未验证口径。
- `final-report.html` 由 `scripts/render-final-report.mjs` 生成，面向最终汇报；
- `final-report.html` 必须为可离线打开、可打印、无外部依赖的单文件；
- Markdown、JSON、HTML 中的结论、数字、问题 ID 和放行阶段必须完全一致；
- 所有证据使用报告目录内相对路径，保证报告目录可整体移动和归档。

完整技术报告至少包括：

1. 一句话结论；
2. 三阶段状态、范围版本和用户确认记录；
3. 已确认测试类别及各类别子范围；
4. 各类别候选、确认、执行、通过、失败、阻塞和排除统计；
5. BUSINESS 候选、确认、执行、通过、失败、阻塞和排除用例统计；
6. 已读取业务文档、冲突、缺口和需求追溯；
7. 验收边界和证据限制；
8. 项目与架构画像；
9. 变更与风险地图；
10. 架构边界结果；
11. 分层测试矩阵；
12. 覆盖率总览及关键未覆盖代码；
13. API 契约与前后端职责表；
14. 后端协作收益与负担；
15. 架构臃肿和可删除抽象；
16. 性能与用户体验；
17. E2E/冒烟结果；
18. 控件数据流静态结构与运行时补证；
19. P0/P1 问题；
20. 未确认、排除和未验证项；
21. 放行建议和回归修复计划。

每个失败项必须包含：

- 规则或测试 ID；
- 文件/路由/接口；
- 预期与实际；
- 可复核证据；
- 初步根因；
- 影响；
- 建议 Owner；
- 最小修复动作；
- 需要补充的测试；
- 是否阻断。

## 10. 核心判定原则

1. **覆盖率不是目标，风险覆盖才是目标。**
2. **前端可以做快速反馈，但后端必须维护权威业务、安全和一致性。**
3. **adapter 必须消化差异；没有差异时不应为了分层而制造空壳。**
4. **跨领域编排若涉及权限、一致性、性能或事务，应优先后移到后端/BFF。**
5. **shared 必须无业务语义；复用次数不是唯一标准，所有者和变化原因更重要。**
6. **新代码遵守目标架构，遗留代码采用可量化迁移，不做一次性大爆炸重构。**
7. **用户体验问题可能来自架构：请求瀑布、重复状态、过度抽象和客户端重计算都要被测试发现。**
8. **不能执行就写“未验证”，不能把静态推断写成运行通过。**
9. **先生成业务测试用例，再由用户确认本轮测试类别和各类别子范围；未确认不得测试，扩类或扩测必须追加确认。**

---

## 11. 输出契约（pomaster 集成）

本 skill 每次调用产出至：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-quality-architecture-gate/`

包含：

- `result-check.md` — **主报告**（承担 `report.md` 角色），按第 9 节要求的 20 项验收结果与失败项字段展开
- `final-report.html` — **HTML 最终汇报**（承担 `summary.html` 角色），面向人类的可读仪表盘，展示放行结论、八类测试统计、关键发现与证据链接
- `planning/` — 事前阶段产出：`pre-test-analysis.md`、`test-cases.md`、`test-scope-confirmation.md`
- `report-data.json` — 机器可读的结构化数据，用于 HTML 渲染与后续机器审计
- `invocation.json` — pomaster 统一索引读取的 freshness 回执（`role-skill-invocation`），由渲染脚本 `--finalize-invocation --task-id <id> --review-range <range> --repository-revision <rev>` 生成：`artifact_roles` 声明 `result-check.md` 为 report、`final-report.html` 为 summary，两者与 `report-data.json`（`source_digest`）的 sha256 由脚本计算，`result` 由 `decision.status` 映射
- `evidence/{logs,coverage,screenshots,network,artifacts}/` — 事中阶段收集到的证据

**目录生成方式**：由 `scripts/create-report-output.mjs` 自动创建。调用示例：

```bash
node scripts/create-report-output.mjs --root <项目根> [--timestamp YYYYMMDD-HHmmss]
```

脚本会生成完整目录、渲染 HTML、并把绝对路径输出到 stdout（同时传 `--task-id --review-range --repository-revision` 时顺带生成初始 `invocation.json`；填完报告后再跑一次 `node scripts/render-final-report.mjs --input <目录>/report-data.json --finalize-invocation ...` 刷新）。渲染前先按契约校验 `report-data.json` 形状（`schemaVersion` 白名单、必填字段），不合契约 exit 3；历史报告可加 `--lenient` 只告警。**pomaster 不主动调用**——由主 agent 在与用户确认本轮测试范围后显式 `node` 执行。
