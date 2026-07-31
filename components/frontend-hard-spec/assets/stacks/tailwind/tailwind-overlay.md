---
id: frontend-stack:tailwind
capability: styling-utility
applies_to: [frontend]
requires: []
conflicts: []
coexistence: independent
stages: [prepare, implement, check, release]
---
# Tailwind CSS Overlay

## Scope

本 Overlay 具体化 Tailwind 原子化样式与设计 token 边界；不规定组件库或构建工具。

## Rules

- 原子类是唯一样式来源，禁止与手写 CSS 或内联 style 重复定义同一属性。
- 设计 token 经 tailwind.config 统一声明，禁止在业务代码硬编码颜色或间距。
- 响应式与状态前缀使用一致，断点定义来自配置而非临时数值。
- 暗色模式统一使用 class 策略，禁止混用 media 策略导致切换不一致。
- 组件级重复类名抽取为组合类或组件，禁止在大面积复制粘贴原子类。
- 自定义类经 @layer 或 plugin 注册，禁止散落在全局样式造成优先级混乱。
- 生产构建必须启用 purge/content 配置，避免未使用样式膨胀产物。

## Checklist

- [ ] token 来自配置、断点一致、暗色策略统一。
- [ ] 无重复定义、无散落全局样式，purge 已启用。
