---
id: backend-stack:jpa
capability: persistence-framework
applies_to: [java]
requires: [backend-stack:java]
conflicts: []
coexistence: explicit-scope
stages: [prepare, implement, check]
---
# JPA 持久化 Overlay

## Scope

本 Overlay 具体化实体生命周期、关联加载、查询与持久化上下文边界。

## Rules

- Entity 不得直接替代 API DTO 或领域契约。
- 必须验证关联加载、N+1、脏检查、批处理和事务边界。
- 与 MyBatis 并存时必须声明模块或数据源范围。

## Checklist

- [ ] Java 依赖已显式选择。
- [ ] schema、迁移和实体映射不存在未经解释的漂移。

