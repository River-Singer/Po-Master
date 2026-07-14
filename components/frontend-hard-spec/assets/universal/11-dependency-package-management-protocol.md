# 11 依赖与包管理协议

## Scope

P1。管理包管理器、锁文件、依赖引入、版本、许可证、安全、升级和删除。

## Non-Scope

不规定具体框架选型，不替代供应链扫描和法律审查。

## Terms

- Runtime Dependency：进入生产运行路径的依赖。
- Development Dependency：仅构建、测试或开发使用。
- Dependency Budget：包体、维护、安全和替换成本预算。

## MUST

- 固定包管理器、锁文件和受信 registry。
- 引入前检查现有能力、维护状态、许可证、安全、包体和替代方案。
- 正确区分 runtime/dev 并保证可重复安装。
- 升级审查 breaking changes、测试和回滚。
- 删除未使用依赖及其配置、适配和文档。

## MUST NOT

- MUST NOT 为简单函数引入大型库。
- MUST NOT 并存职责重复的核心库而无批准。
- MUST NOT 手改或绕过锁文件。
- MUST NOT 忽略高危漏洞和许可证冲突。

## SHOULD

- SHOULD 选择维护活跃、tree-shakable、类型完整的依赖。
- SHOULD 通过 adapter 隔离高替换成本 API。

## Contract

```text
Package, Purpose, AlternativesChecked, RuntimeOrDev,
VersionPolicy, BundleImpact, License, Security, Owner, RemovalPlan
```

## Checklist

- [ ] 新增必要性已证明。
- [ ] 安全、许可、维护、包体已评估。
- [ ] 安装可重复。
- [ ] 有升级和移除策略。

## Examples

### 内容示例，可删除

引入表格引擎前比较现有组件、许可证、虚拟滚动、可访问性和长期维护，并通过 adapter 隔离。

## Anti-patterns

多个页面分别引入不同日期库，只为格式化日期，造成包体和时区行为不一致。

## Ownership

工程 Owner 维护策略，模块 Owner 负责新增，安全/法务裁决风险。

## Change Policy

新增或主版本升级需要评审记录；紧急安全升级可加速但必须补测试。
