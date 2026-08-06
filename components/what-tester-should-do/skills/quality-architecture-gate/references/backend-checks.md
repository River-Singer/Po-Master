# 后端综合检查（backend-checks 子流程）

当 `SKILL.md` §2.5 目标探测判定为 `backend`（或用户 `--target backend` 覆盖）时，事中执行改走本清单。本文件只列检查项与判定要点，不写具体工具调用命令——实际命令由主 agent 按项目实际配置与用户确认后执行（与 frontend-checks 保持一致：pomaster 不主动调用）。

覆盖八类：CODE / ARCH / SMOKE / BUSINESS / PERFORMANCE / SECURITY / COMPATIBILITY / NF。BUSINESS 与 frontend-checks 完全一致（文档驱动业务用例），本文件不重复。PERFORMANCE / SECURITY / COMPATIBILITY 是从原 NF 拆分出的一等维度；NF 保留失败恢复与弹性等剩余非功能项。

## CODE：纯代码与工程质量

- **lint / 静态检查**：按探测语言选择
  - JVM：`checkstyle` / `spotbugs` / `pmd` / `mvn compile` 类型检查；
  - Python：`mypy` / `ruff` / `flake8` / `pylint`；
  - PHP：`phpstan` / `psalm` / `php-cs-fixer`；
  - Go：`golangci-lint` / `go vet`；
  - Rust：`cargo clippy` / `cargo fmt --check`；
  - Ruby：`rubocop` / `sorbet`；
- **构建**：`mvn package` / `gradle build` / `pip build` / `go build` / `cargo build` / `composer install --no-dev` 等，构建产物无警告、无重复依赖、无冲突版本；
- **单元测试与契约测试**：JUnit / pytest / PHPUnit / go test / cargo test；OpenAPI / gRPC / 消费者驱动契约测试（Pact 或等价物）能对上游/下游断言；
- **覆盖率**：总覆盖率 + 执行类覆盖率（同 SKILL §6.3 步骤 9 与 `coverage-policy.md`，排除声明类、生成类、DTO/entity 空壳、fixture/mock/test），阈值沿用 `coverage-policy.md` §2；
- **锁文件与依赖**：`pom.xml` / `poetry.lock` / `go.sum` / `Cargo.lock` / `composer.lock` 与源代码一致；无未固定版本、无与生产不符的 SNAPSHOT/dev 依赖；
- **秘密扫描**：源码、配置、迁移脚本无硬编码密码/密钥/token。

## ARCH：目录分层与依赖

- **目录分层识别**：识别项目采用的分层约定，常见有：
  - 传统三层：`controller` / `service` / `repository`（或 `dao`）；
  - 六边形/整洁架构：`domain` / `application` / `infrastructure` / `interface`；
  - Go/Rust 常见：`cmd` / `internal` / `pkg`；
  - Node/Rails 常见：`routes` / `handlers`（或 `controllers`） / `models` / `services`；
  - 按项目 `AGENTS.md`、架构决策记录（ADR）或已有协议判定权威归属，不能只按目录名猜测；
- **依赖方向**：上层可依赖下层，禁止反向（如 `repository` 不得 import `controller`）；跨层穿透（controller 直接读 repository 绕过 service）与领域相互直调必须标记；
- **公开入口收敛**：对外公开入口仅出现在明确层
  - HTTP：`@RestController` / `@RequestMapping` / `router.HandleFunc` / Django `urls.py` / Flask `@app.route`；
  - RPC：gRPC servicer / Thrift handler；
  - 事件/消息：Kafka consumer / RabbitMQ listener / 定时任务 scheduler；
  - 公共契约（OpenAPI / proto / AsyncAPI）与实现一一对应，无遗漏、无孤儿实现；
- **循环依赖**：包/模块级循环依赖必须检出（Java `jdeps`、Python `pydeps`、Go `go mod graph`、Rust `cargo modules`），P0/P1 阻断；
- **DTO / Schema 一致性**：
  - 入参 DTO、出参 DTO、DB entity、内部 domain model 各司其职，不能同一个类既做 REST 序列化又做 ORM 映射；
  - OpenAPI / proto 定义与实际请求/响应结构字段名、类型、可空性一致；
  - 错误响应结构统一（全局异常处理器 / middleware），错误码与文档同步。

## SMOKE：启动与核心链路

- **进程启动**：服务在目标环境（本地/测试/预发）能启动，端口监听正常，依赖中间件（DB/Redis/MQ）连接建立无报错；
- **健康检查**：
  - `/health` / `/healthz` / `/actuator/health`：返回 200 且结构符合约定；
  - `/ready` / `/readyz`：真正反映依赖健康（DB ping、Redis ping、MQ 连接），不是永远返回 200；
  - 探针路由不需要鉴权，但也不泄露内部信息；
- **核心 API 只读烟雾**：
  - 关键只读接口（列表、详情、字典）返回 2xx；
  - 响应结构与 OpenAPI 一致（字段、类型、包装层）；
  - 错误路径（404、401、400）返回统一错误结构；
- **DB / Redis / MQ 连接**：
  - 连接字符串、账号、权限、超时配置正确；
  - 连接池大小与并发量匹配（不是默认值就一定合理）；
  - 数据库迁移脚本已执行到目标版本，`schema_version` / `flyway_schema_history` / `alembic_version` 一致；
- **配置检查**：
  - 环境变量、`application.yml` / `.env` / `config.toml` 在目标环境已生效；
  - 未把开发环境的 debug / verbose logging 带到生产；
  - 密钥、证书从 secret manager / vault 注入，不落盘也不进日志。

## BUSINESS：文档驱动业务测试

与 frontend-checks 的 BUSINESS 完全一致：从 BP/PRD/流程文档/接口文档生成可追溯用例，经用户在"测试范围确认卡"中确认子范围后执行。重点覆盖：

- 业务主链路（下单、审批、支付、发货、结算等）；
- 角色权限与数据范围（IDOR、越权、租户隔离）；
- 字段校验、业务计算与精度（金额、库存、税费、汇率）；
- 状态流转（订单状态机、审批流、生命周期）；
- 并发与幂等（重复提交、并发扣减、幂等键）；
- 事务边界（跨库、跨服务、SAGA/TCC）；
- 审计与回退（软删除、版本、变更日志）。

BUSINESS 用例的字段结构、优先级、追溯要求见 `SKILL.md` §6.2 步骤 4。

## PERFORMANCE：性能

- **接口延迟与吞吐**：
  - 核心接口 P95 / P99 延迟与吞吐量满足 SLA；
  - 慢查询（>100ms 或项目阈值）有 explain 计划，无全表扫、无 N+1、索引命中；
  - 缓存命中率与失效策略合理（穿透、雪崩、击穿有对应措施）；
- **并发与连接池**：
  - 高并发写入（秒杀、扣减、库存）有锁或乐观并发控制，无丢失更新；
  - DB / Redis / HTTP client 连接池大小、超时、重试、熔断配置合理，无连接泄漏；
  - 竞态条件与幂等键覆盖到位；
- **慢查询与 SQL**：
  - 关键查询有 explain 结果与索引证据；
  - 无字符串拼接 SQL（防注入）；
  - 分页避免深度偏移（OFFSET N 大 N 场景）。

## SECURITY：安全

- **注入**：SQL、NoSQL、命令、LDAP、模板注入全部用参数化或转义；
- **鉴权边界**：接口按角色/权限过滤，`GET /users/{id}` 类接口检查 `id` 归属；无凭证请求返回 401，权限不足返回 403；
- **CSRF**：状态修改接口（POST/PUT/DELETE）在 Cookie 会话模式下有 CSRF token 或 SameSite=Strict/Lax；
- **敏感信息**：日志、错误响应、监控指标不泄露密钥、密码、身份证、手机号、token；
- **审计**：写操作有审计日志（who / when / what / before / after），可追溯；
- **依赖漏洞**：`npm audit` / `pip-audit` / `mvn dependency-check` / `cargo audit` 无 P0/P1 未修复。

## COMPATIBILITY：兼容性

- **API 版本兼容**：破坏性变更走版本化与废弃窗口，旧版本客户端在窗口内可用；
- **契约兼容**：OpenAPI / proto 定义与实现一一对应，字段新增不破坏旧消费者，字段移除走废弃流程；
- **数据兼容**：数据库迁移脚本向前兼容（扩列可空、缩列走窗口），回滚不丢数据；
- **运行时兼容**：目标 JDK / Python / Go / Node 版本与生产一致，无仅高版本可用的 API。

## NF：非功能专项（剩余）

- **失败恢复**：
  - 下游服务/DB/Redis 不可用时有超时、重试、熔断、降级；
  - 消息消费失败有死信队列或人工干预路径；
  - 数据一致性场景（跨服务事务）有对账/补偿机制。

## 归因映射（backend-checks 版）

沿用 `SKILL.md` §8 归因体系，但把前端专有归因替换为后端等价：

- `FE-CODE` → `BE-CODE`：controller / service / repository / 模型 / 迁移脚本 / 消息处理器实现问题；
- `BOUNDARY` 聚焦：服务内部的分层职责、服务之间的契约、后端与前端契约的服务侧责任；
- `DEPLOY` 聚焦：容器、编排、配置、迁移脚本、健康探针；
- 其它归因（`ARCH`、`TEST`、`COVERAGE`、`API-CONTRACT`、`BACKEND`、`PERF`、`DATA`、`SECURITY`、`UNKNOWN`）语义不变。

放行结论与四阶段判断（联调 / 系统测试 / 预发布 / 生产）与 frontend-checks 共用 `SKILL.md` §6.4 步骤 15。
