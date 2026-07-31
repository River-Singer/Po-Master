---
id: frontend-stack:vite
capability: build-tooling
applies_to: [frontend]
requires: []
conflicts: []
coexistence: independent
stages: [prepare, implement, check, release]
---
# Vite Overlay

## Scope

本 Overlay 具体化 Vite 构建配置、环境变量与产物边界；不规定组件库或后端服务。

## Rules

- 入口、别名与插件经 vite.config 统一声明，禁止在业务代码硬编码绝对路径。
- 环境变量使用 VITE_ 前缀并经 import.meta.env 读取，禁止把敏感配置暴露到客户端产物。
- 构建产物分包经 manualChunks 显式规划，避免默认打包导致单 chunk 过大。
- 静态资源经 import 引用以获得带 hash 的产物路径，禁止直接写死相对路径。
- 开发代理经 server.proxy 配置，禁止在业务代码里手写跨域补丁。
- SSR 与 CSR 边界明确，禁止在 SSR 路径访问仅客户端 API。
- 依赖预构建与锁文件对齐，禁止使用未声明的临时依赖。

## Checklist

- [ ] 别名/插件/入口统一配置，环境变量前缀一致。
- [ ] 分包显式、资源经 import、代理经配置。
