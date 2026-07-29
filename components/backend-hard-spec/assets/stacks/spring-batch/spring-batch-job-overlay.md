---
id: backend-stack:spring-batch
capability: batch-processing
applies_to: [java, spring-boot]
requires: [backend-stack:java, backend-stack:spring-boot]
conflicts: []
coexistence: explicit-job
stages: [prepare, implement, check, release]
---
# Spring Batch 作业 Overlay

## Scope

本 Overlay 具体化 Job、Step、重启、分片、元数据和批处理事务边界。

## Rules

- 作业参数、实例身份、重启语义和幂等边界必须稳定。
- 分片、重试、跳过和失败恢复必须有数据一致性证据。
- 调度系统与 Spring Batch 的职责必须分开记录。

## Checklist

- [ ] Java 与 Spring Boot 依赖已显式选择。
- [ ] 重跑、取消、并发和结果保留策略已验证。

