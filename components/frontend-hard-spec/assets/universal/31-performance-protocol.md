---
id: master:performance-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 定义首屏、包体、交互和核心页面预算
  - 路由、图表和重组件按需加载
  - 大列表服务端分页，宽表虚拟化
  - 搜索防抖、旧请求取消、过期响应丢弃
  - 长任务异步执行并可恢复
must_not:
  - 一次渲染大数据全部节点
  - 每次按键立即请求
  - 让旧响应覆盖新状态
  - 在 render 中执行复杂计算
  - 为追求性能分数牺牲安全、正确性、可访问性或用户可恢复性
scope_hint:
  - 新建/修改页面
  - 新建/修改组件
  - 性能预算
  - 宽表虚拟化
  - 长连接与 Worker
---
# 31 性能协议

## Scope

P1。定义首屏、包体、请求、列表、表格、图表、长任务和渲染稳定的性能规则。

## Non-Scope

不替代后端容量规划和基础设施性能，不允许只追分数牺牲正确性。

## Terms

- Performance Budget：可验证的时间、大小或资源阈值。
- Virtualization：仅渲染可见窗口数据。
- Stale Response：已被新请求替代的旧响应。

## MUST

- 定义首屏、包体、交互和核心页面预算。
- 路由、图表和重组件按需加载。
- 大列表服务端分页，宽表虚拟化。
- 搜索防抖、旧请求取消、过期响应丢弃。
- 长任务异步执行并可恢复。
- 性能变更用同数据量测量并记录结果。
- 性能预算必须区分实验室数据与真实用户数据，记录设备、网络、浏览器、采样窗口、指标版本和 p75 等统计口径。
- 启用真实用户监测时，核心 Web Vitals 应按当前稳定定义分设备评估；默认参考目标为 p75 的 LCP ≤ 2.5s、INP ≤ 200ms、CLS ≤ 0.1，项目可基于证据收紧或批准例外。
- 页面隐藏、恢复与离开时必须暂停不必要工作并释放资源，恢复后重新校验数据新鲜度；遵守浏览器运行时生命周期协议。

## MUST NOT

- MUST NOT 一次渲染大数据全部节点。
- MUST NOT 每次按键立即请求。
- MUST NOT 让旧响应覆盖新状态。
- MUST NOT 在 render 中执行复杂计算。
- MUST NOT 为追求性能分数牺牲安全、正确性、可访问性或用户可恢复性。
- MUST NOT 混用不同版本、不同环境或不同统计口径的性能结果作直接回归结论。

## SHOULD

- SHOULD 监控真实用户核心指标和业务交互时间。
- SHOULD 保持行高、工具栏和 loading 尺寸稳定。

## Contract

```text
Scenario, DatasetSize, BudgetMetric, Threshold,
MeasurementMethod, Baseline, Owner
```

## Checklist

- [ ] 预算和数据量明确。
- [ ] 分包、分页、虚拟化合理。
- [ ] 请求并发安全。
- [ ] 有测量证据。
- [ ] 实验室/真实用户口径、指标版本和分位数已记录。
- [ ] 隐藏、恢复与离开场景无无效工作和资源泄漏。

## Examples

### 内容示例，可删除

筛选输入防抖并取消旧请求，详情抽屉按需加载，导出创建后台任务。

## Anti-patterns

下载十万行到浏览器假分页，导致内存和交互崩溃。

## Ownership

前端性能 Owner 维护预算，模块 Owner 修复回归，后端 Owner 配合数据和接口容量。

## Change Policy

预算放宽必须有数据和批准；新增重依赖或核心页面需建立基线。
