# 架构臃肿与用户体验检查

## 1. 复杂度分为两类

- 必要复杂度：业务本身的权限、状态、计算、领域边界和审计要求；
- 偶然复杂度：目录、框架、空壳封装、重复状态和工具堆叠造成的额外成本。

Skill 的目标不是消灭分层，而是识别“边界带来的收益是否大于成本”。

## 2. 架构臃肿信号

### 2.1 变更扩散

简单需求需要修改：

```text
page → feature → domain service → domain api → shared api → generated client
```

若每层都只是原样传递，应标记“空壳链路”。

记录：

- 修改文件数；
- 跨越层数；
- 真正包含语义转换的层数；
- 测试文件数；
- 是否能删除某层而不失去边界价值。

### 2.2 状态重复

检查同一 server state 是否同时存在：

- Query cache；
- Pinia/Vuex；
- composable ref；
- page local state；
- localStorage/sessionStorage。

重复状态容易产生过期、同步和回退问题。Pinia 更适合客户端/领域交互状态，Query 更适合服务端状态；项目可有不同约定，但必须唯一明确。

### 2.3 过度抽象

- 单次使用即进入 shared；
- 单页简单操作被包装成 feature；
- 每个 endpoint 都有一层无转换 adapter；
- 每个组件都有 composable，但没有复用或隔离价值；
- 公开入口导出大量内部实现；
- index.ts 形成循环依赖；
- 过渡 wrapper 无退役时间；
- 目录名称比业务概念更难理解。

### 2.4 工具堆叠

- 多个状态库解决同类问题；
- 多个请求库；
- 多套表单、日期、国际化或组件库；
- 重复 polyfill；
- 同一依赖多个版本；
- 大型工具只使用极少功能。

## 3. 用户体验与架构的连接

### 请求瀑布

症状：页面必须等待 A → B → C 才可用。

检查：

- 哪些请求可以并行；
- 哪些数据可由后端聚合；
- 哪些数据可延迟加载；
- 权限/配置是否阻塞全部内容；
- 相同 endpoint 是否重复调用。

### 主线程阻塞

来源：

- 大 JSON 解析；
- 前端大规模 BOM/成本计算；
- 未虚拟化表格；
- 同步导入导出；
- 大量深层响应式对象；
- 频繁 watch 和重复 computed；
- 图表一次性渲染过多节点。

建议评估 worker、后端异步任务、分块处理和虚拟化。

### 包体积与路由

检查：

- 初始 chunk 是否包含仅少数页面使用的重型库；
- 路由懒加载是否真实生效；
- 同一库是否重复打包；
- 图表、编辑器、Excel、PDF 库是否按需加载；
- locale、icons、moment-like 数据是否全量引入；
- 新版本相对基线的体积变化。

没有项目预算时，优先做“基线比较 + 最大贡献依赖”，不把通用数字直接当硬门禁。

### 可恢复体验

- loading 有明确阶段；
- 失败可重试；
- 用户输入不因接口失败丢失；
- 乐观更新失败可回滚；
- 版本冲突给出可操作选择；
- 长任务可离开后恢复查看；
- chunk 加载失败可提示刷新而非白屏；
- 登录过期不会造成多次弹窗和跳转。

## 4. 建议度量

| 指标 | 目的 |
|---|---|
| change files/layers | 衡量变更扩散 |
| wrapper semantic ratio | 有语义 wrapper / wrapper 总数 |
| public export count | 监控公共面扩大 |
| circular dependency count | 监控边界腐化 |
| initial/route chunk delta | 监控包体积增长 |
| requests before usable | 监控首屏扇出 |
| duplicate requests | 监控缓存和生命周期问题 |
| main-thread long tasks | 监控客户端计算负担 |
| recoverable error ratio | 监控失败体验 |
| legacy migration delta | 迁移是否真实前进 |

这些指标应与项目基线比较，而不是机械追求统一数字。

## 5. 简化顺序

1. 删除重复状态和重复请求；
2. 合并无语义 wrapper；
3. 收窄公共入口；
4. 将权威业务逻辑后移；
5. 将跨领域 fan-out 转为后端/BFF 聚合；
6. 拆分重型依赖和路由 chunk；
7. 清理迁移桥接和遗留目录；
8. 最后再做目录级大重构。
