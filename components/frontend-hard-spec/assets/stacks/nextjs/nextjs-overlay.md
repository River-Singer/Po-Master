---
id: frontend-stack:nextjs
capability: application-framework
applies_to: [frontend]
requires: [frontend-stack:react]
conflicts: []
coexistence: independent
stages: [prepare, implement, check, release]
---
# Next.js Overlay

## Scope

本 Overlay 具体化 Next.js 文件路由、Server/Client 组件与数据获取边界；不规定数据库或部署平台。

## Rules

- 遵循文件路由约定，路由段语义与目录结构一致，禁止绕过路由手写入口。
- 明确 Server/Client 组件边界，使用浏览器 API 或 Hooks 的组件必须显式声明 use client 指令。
- 数据获取按场景选择 getServerSideProps/getStaticProps 或 RSC，禁止在 Server Component 调用浏览器 API。
- 页面元数据经 Metadata API 声明，禁止手写 head 标签绕过框架。
- 动态路由与 catch-all 参数必须显式校验，禁止直接信任路径片段。
- 路由段级鉴权与布局边界一致，鉴权失败必须重定向到统一入口。
- 构建时与运行时数据分离，禁止把仅客户端状态泄漏到 Server Component。

## Checklist

- [ ] Server/Client 边界与 use client 标注一致。
- [ ] 路由参数校验、鉴权重定向、元数据声明完整。
