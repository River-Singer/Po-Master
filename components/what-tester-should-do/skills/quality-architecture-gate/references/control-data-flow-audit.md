# 控件数据流审计

## 1. 定位

控件数据流审计保持现有八类顶层测试范围：

- 静态结构审计归入 `ARCH / CONTROL_DATA_FLOW_STATIC`；
- 真实浏览器或运行环境补证归入 `SMOKE` 或 `BUSINESS / CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`。

两者必须分别确认、执行和报告。静态链闭合不等于用户旅程成功，运行时未执行时不得据此放行。

## 2. 审计分母与链路

审计分母是本次确认范围内的可交互控件 occurrence，包括表单输入、选择器、开关、按钮、表格行操作、分页和排序。每条链使用稳定 `control_ref`，至少追踪：

```text
control → event → handler/action → state/transform
        → transport/storage/effect → response/readback → rendered feedback
```

每个节点和边必须保存仓库相对文件、行列、解析状态与原因。静态审计只能把配置分母内可由源码证明的结构链标记为 `proven`。

## 3. 标准结论

| 结论 | 含义 |
|---|---|
| `proven` | 配置分母内结构链闭合，且该链没有未知边或确定缺口 |
| `broken` | 存在可复核的确定缺口，如 handler 缺失、值未消费、载荷漂移或响应未回填 |
| `unknown` | 动态分派、跨边界封装、解析失败或其他盲区使静态工具无法判定 |
| `not_applicable` | 经范围确认后该控件不承担被审计的数据流义务 |

零控件分母、解析器未配置、工具未运行或证据缺失均不得产生 `PASS`。动态边不得按名称猜测后标绿。

## 4. 静态审计记录

`CONTROL_DATA_FLOW_STATIC` 至少记录：

- candidate、confirmed、executed 控件分母；
- proven、broken、unknown、notApplicable 数量；
- 确定缺口的 `control_ref`、断点阶段、规则 ID 和源码锚；
- unknown 的盲区原因和所需 runtime probe；
- 工具/adapter/binding 身份、源码快照或提交锚、证据路径；
- 明细是否截断。

推荐规则 ID：`CDF.EVENT_HANDLER_UNRESOLVED`、`CDF.ACTION_CHAIN_UNRESOLVED`、`CDF.EFFECT_SINK_MISSING`、`CDF.READBACK_MISSING`、`CDF.RENDER_FEEDBACK_MISSING`、`CDF.AMBIGUOUS_DYNAMIC_EDGE`、`CDF.RUNTIME_CONFIRMATION_REQUIRED`。

静态子范围只有在 confirmed 与 executed 分母一致、executed 非零、broken=0、unknown=0 且证据完整时才可为 `PASS`。有确定缺口为 `FAIL`；有盲区为 `WARN` 或 `BLOCKED`；未确认或未执行为 `NOT_RUN` / `SKIPPED_BY_CONFIRMATION`。

## 5. 运行时补证

`CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION` 只覆盖范围确认卡中列明的页面、控件、角色、账号、环境和写入等级。证据至少包括：

- control locator 与实际 action；
- before/after DOM 或可见状态；
- 相关 request/response 或存储读写；
- console error；
- 最终回显、错误、loading、恢复或刷新读回断言。

若产生写入，必须沿用 BUSINESS 的数据清理和审计要求。Playwright trace、HAR 或截图只证明实际执行过的场景，不能扩展成全量控件分母。

## 6. 报告与放行

最终报告必须独立展示静态与运行时的候选、确认、执行和结论。以下情况必须进入未验证项：

- 静态结果为 unknown；
- 静态报告要求 runtime confirmation，但对应场景未确认或未执行；
- runtime 证据与当前提交、环境或范围版本不一致；
- 只有截图像素变化，没有请求、状态或回显的可复核证据。

控件数据流总体状态取静态和已确认 runtime 子范围的最坏状态。任一关键确认项 `NOT_RUN`、`BLOCKED` 或 `unknown` 时，不得显示为绿色通过。
