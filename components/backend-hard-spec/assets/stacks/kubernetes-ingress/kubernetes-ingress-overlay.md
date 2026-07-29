---
id: backend-stack:kubernetes-ingress
capability: cluster-ingress
applies_to: [backend]
requires: []
conflicts: []
coexistence: explicit-entry-chain
stages: [prepare, implement, check, release]
---
# Kubernetes Ingress Overlay

## Scope

本 Overlay 具体化集群入口、Service 路由、TLS、annotation 与健康检查边界。

## Rules

- 必须记录实际 Ingress Controller、入口类和可信代理链。
- annotation 与超时不得依赖未审计的集群默认值。
- 与 Nginx 并存时必须记录完整入口链路与各自责任。

## Checklist

- [ ] manifest、路由、证书和回滚路径可复核。
- [ ] 控制器特有行为已在项目技术基线中声明。

