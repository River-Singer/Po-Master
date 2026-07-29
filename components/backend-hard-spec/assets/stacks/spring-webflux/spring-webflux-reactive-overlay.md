---
id: backend-stack:spring-webflux
capability: reactive-web-framework
applies_to: [java, spring-boot]
requires: [backend-stack:java, backend-stack:spring-boot]
conflicts: []
coexistence: explicit-scope
stages: [prepare, implement, check]
---
# Spring WebFlux 响应式 Overlay

## Scope

本 Overlay 具体化响应式请求链、背压、调度器和非阻塞边界。

## Rules

- 必须识别并隔离阻塞 I/O，不得在事件循环中执行不可控阻塞操作。
- 必须验证取消、超时、背压和上下文传播。
- 与 Spring MVC 并存时必须记录模块、端口或应用边界。

## Checklist

- [ ] Java 与 Spring Boot 依赖已显式选择。
- [ ] 阻塞边界与容量证据可复核。

