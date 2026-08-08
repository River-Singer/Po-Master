# 后端硬规范 Provider

本仓库提供可注入、可选择注入、可验证的后端开发硬规范，以及独立的后端工程生命周期组件。

四层权威边界固定为：BP 管业务事实；`.trellis/spec/backend/**` 是项目自己的可写后端 spec
目录（provider 播种通用规则起始集，项目通过就地编辑编号协议补充专属开发约定）；`outputs/backend/**`
与 handoff lanes 管计划、验证证据和收据；`.trellis/spec/guides/backend/**` 只保存 owner
compiler 生成的人类阅读视图。

provider 的消费项目注入集严格限定为：

- `assets/universal/**`：通用后端治理协议；
- `assets/stacks/**`：可独立组合的语言、框架、中间件、数据库与运行能力。

`assets/structure-governance.md` 和 `assets/templates/**` 是 provider 作者资产，不注入到消费项目。
注入目标只有 `.trellis/spec/backend/**`；provider 不写 `.trellis/spec/guides/**` 或项目
`outputs/**`，也不删除或拒绝项目在 `.trellis/spec/backend/` 内新增的 spec 文件。

## 初始注入与刷新

独立使用时先 dry-run，再显式确认：

```text
python scripts/inject.py --project-root <project>
python scripts/inject.py --project-root <project> --confirm
python scripts/inject.py --project-root <project> --verify-installed
```

重跑**只补齐缺失的协议/overlay 文件，不覆盖任何已存在文件**——项目就是通过就地编辑这些编号
协议来维护自己的 spec 的，所以就地维护和项目新增文件都原字节保留。要强制回到 provider 字节需
显式加 `--refresh-protocols`。不写 `.provider-lock.json`。PoMaster 受管项目可通过 PoMaster
的非破坏性 seed 完成缺失文件补齐。

**维护后端 spec 时 MUST 就地编辑对应编号协议/overlay 文件，MUST NOT 新建平行文件**；用
`index.md` 的「主题 → 协议」路由表定位目标文件。

## 任务编排

任务上下文通过消费项目原生 `task.py add-context` 写入 `implement.jsonl` 与 `check.jsonl`。
协议 catalog 的编号和语义 ID 发布后只追加；运行时允许新增协议与 Overlay，当前 32 个协议和
14 个 Overlay 仅由 release tests 固定为本次 reviewed snapshot。

完整使用契约见 [SKILL.md](SKILL.md)。PoMaster 合并边界见
[PoMaster component contract](../../references/component-contract.md)。
