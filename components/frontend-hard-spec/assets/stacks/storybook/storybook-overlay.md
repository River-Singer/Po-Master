---
id: frontend-stack:storybook
capability: component-workbench
applies_to: [frontend]
requires: []
conflicts: []
coexistence: independent
stages: [prepare, implement, check, release]
---
# Storybook Overlay

## Scope

本 Overlay 具体化 Storybook 组件工作台与故事组织边界；不规定业务页面或构建工具。

## Rules

- stories 文件与组件同目录，命名遵循 *.stories.* 约定。
- 每个组件至少覆盖一个 story，关键状态与边界态必须有故事。
- args 类型必须对齐组件 props，禁止用 any 绕过类型校验。
- 故事数据使用固定样例，禁止耦合真实业务接口或敏感数据。
- 加载项经配置统一启用，禁止在单个故事内引入散落的副作用脚本。
- 视觉回归基线必须可复现，禁止依赖时间或随机值导致基线漂移。
- 文档经 MDX/autodocs 生成，禁止让故事与组件实际 API 脱节。

## Checklist

- [ ] stories 同目录、关键状态覆盖、args 类型对齐。
- [ ] 无业务数据耦合，视觉回归基线稳定。
