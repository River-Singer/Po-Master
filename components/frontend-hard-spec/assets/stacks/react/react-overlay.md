---
id: frontend-stack:react
capability: ui-library
applies_to: [frontend]
requires: []
conflicts: [frontend-stack:vue]
coexistence: independent
stages: [prepare, implement, check, release]
---
# React Overlay

## Scope

本 Overlay 具体化 React 函数组件、Hooks、状态与渲染边界；不规定后端、构建工具或部署目标。

## Rules

- 组件必须使用函数组件 + Hooks，禁止 class 组件与函数组件混用。
- 状态优先 useState/useReducer，跨组件共享使用明确的外部 store，避免 props 逐层透传。
- JSX 必须单根返回；列表渲染使用稳定且唯一的 key，禁止用数组索引作 key。
- 副作用必须收敛在 useEffect，依赖数组显式声明并在需要时返回清理函数。
- 派生状态用 useMemo 缓存，避免在 render 中产生副作用或重复计算。
- 禁止直接修改 state 对象，必须返回新引用以触发可预期的重渲染。
- 事件订阅与定时器必须在 unmount 时清理，防止内存泄漏与过期回调。

## Checklist

- [ ] 函数组件 + Hooks 一致使用，无 class 组件混入。
- [ ] key 稳定唯一，effects 有清理，状态以不可变方式更新。
