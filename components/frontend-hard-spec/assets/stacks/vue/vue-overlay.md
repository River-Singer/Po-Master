---
id: frontend-stack:vue
capability: ui-library
applies_to: [frontend]
requires: []
conflicts: [frontend-stack:react]
coexistence: independent
stages: [prepare, implement, check, release]
---
# Vue Overlay

## Scope

本 Overlay 具体化 Vue 单文件组件、Composition API 与响应式边界；不规定后端、构建工具或部署目标。

## Rules

- 组件必须使用 SFC + Composition API，禁止与 Options API 混用以免心智模型分裂。
- 响应式状态使用 ref/reactive，跨组件共享使用明确的 store，避免 props 逐层透传。
- template 必须单根；v-for 必须绑定稳定且唯一的 key，禁止用索引作 key。
- 侦听副作用收敛在 watch/watchEffect，显式声明依赖并在需要时返回清理函数。
- 计算属性用 computed 缓存派生状态，避免在 template 中写复杂计算或副作用。
- 禁止直接改写响应式对象的原始引用，必须通过响应式 API 触发可预期的更新。
- 事件监听与定时器必须在 onUnmounted 清理，防止内存泄漏与过期回调。

## Checklist

- [ ] SFC + Composition API 一致使用，无 Options API 混入。
- [ ] v-for key 稳定唯一，watch 有清理，响应式更新可预期。
