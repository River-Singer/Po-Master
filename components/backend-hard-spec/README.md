# 后端硬规范 Provider

本仓库提供可安装、可选择注入、可验证的后端开发硬规范，以及独立的后端工程生命周期组件。

五层权威边界固定为：BP 管业务事实；`.trellis/spec/backend/**` 管通用后端规则；
`.trellis/spec/backend-project/**` 管项目专属开发约定；`outputs/backend/**` 与 handoff
lanes 管计划、验证证据和收据；`.trellis/spec/guides/backend/**` 只保存 owner compiler
生成的人类阅读视图。

provider 的消费项目安装集严格限定为：

- `assets/universal/**`：通用后端治理协议；
- `assets/stacks/**`：可独立组合的语言、框架、中间件、数据库与运行能力。

`assets/structure-governance.md` 和 `assets/templates/**` 是 provider 作者资产，不安装到消费项目。
安装目标只有 `.trellis/spec/backend/**`；provider 不写
`.trellis/spec/backend-project/**`、`.trellis/spec/guides/**` 或项目 `outputs/**`。

## 安装与升级

独立使用时先 dry-run，再显式确认：

```text
python scripts/inject.py --project-root <project>
python scripts/inject.py --project-root <project> --confirm
python scripts/inject.py --project-root <project> --verify-installed
```

PoMaster 受管项目不得直接确认覆盖现有 baseline；必须通过 PoMaster governance sync 完成
content lock、三方 hash、迁移预检和回滚。

## 任务编排

任务上下文通过消费项目原生 `task.py add-context` 写入 `implement.jsonl` 与 `check.jsonl`。
协议 catalog 的编号和语义 ID 发布后只追加；运行时允许新增协议与 Overlay，当前 32 个协议和
14 个 Overlay 仅由 release tests 固定为本次 reviewed snapshot。

完整使用契约见 [SKILL.md](SKILL.md)。PoMaster 合并边界见
[pomaster-merge-contract.md](references/pomaster-merge-contract.md)。
