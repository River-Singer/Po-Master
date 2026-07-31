---
id: frontend-stack:css-modules
capability: styling-solution
applies_to: [frontend]
requires: []
conflicts: []
coexistence: independent
stages: [prepare, implement, check, release]
---
# CSS Modules Overlay

## Scope

本 Overlay 具体化 CSS Modules 局部作用域样式边界；不规定全局样式或设计 token 来源。

## Rules

- 样式文件与组件同目录同名，类名经模块导入使用，禁止全局类名污染。
- 复用样式经 composes 组合，禁止复制粘贴类定义造成漂移。
- 动态类名经变量绑定，禁止在模板中拼字符串绕过作用域。
- 全局样式必须显式 :global 声明，禁止隐式全局污染其它组件。
- 类型生成与构建对齐，禁止在 TS 中访问不存在的类名。
- 命名使用语义化短名，作用域保证唯一即可，禁止过长的 BEM 风格前缀。
- 动画与变量经模块导出，禁止从外部 CSS 直接覆盖内部变量。

## Checklist

- [ ] 类名经模块导入、composes 复用、:global 显式声明。
- [ ] 类型生成与构建对齐，无全局污染。
