---
name: frontend-hard-spec
description: 将自包含、框架无关且跨项目通用的前端硬约束协议库安装到目标项目的 .trellis/spec/frontend/，并在开发前按任务选择 semantic ID，通过 Trellis 原生 task.py add-context 编排 implement/check 上下文。适用于新项目建立通用基线、已有项目安全升级基线，以及持续追加新的通用协议；不生成项目事实、不维护项目专用规范、不修改 Trellis 本体。默认 dry-run，显式 --confirm 才写入。
---

# 通用前端硬约束

本 Skill 内置 `assets/universal/` 协议目录。当前目录由 `index.md`、45 个 append-only 编号协议以及 `meta/` 四份元规则组成；数量不是运行时常量,脚本始终从索引和实际文件校验目录。

## 每个协议必须有 YAML frontmatter

自 structure_version 8 起,每个 `NN-*.md` 协议以 `---` 起头的 YAML frontmatter 声明:

```yaml
---
id: master:<slug>-protocol
priority: P0 | P1 | P2
must:            # 3-5 条从 ## MUST 段提炼的可执行条款
  - <...>
must_not:        # 3-5 条从 ## MUST NOT 段提炼的可执行条款
  - <...>
scope_hint:     # 命中本 protocol 的任务类型关键词
  - <...>
---
```

`scripts/_protocol_frontmatter.py` 提供 `render_protocol_frontmatter()` 和 `parse_protocol_frontmatter()`(stdlib-only)。安装脚本 `inject.py` 在写入前校验 frontmatter 齐全且 id 命中 `master:*-protocol`。

## meta/ 元规则子目录

`assets/universal/meta/` 存放从原 `index.md` 拆出的重规则:

- `authority-and-priority.md` — 维护来源、优先级、冲突优先级、重复职责边界
- `lifecycle.md` — Spec 生命周期与冻结含义
- `dev-checklist.md` — 开发前后清单
- `global-prohibitions.md` — 目录硬约束、使用方式、单个协议标准结构

`inject.py --confirm` 会把 meta/ 复制到目标项目 `.trellis/spec/frontend/meta/`,消费项目里视作 baseline 的一部分,`.pomaster-baseline.json` / governance-sync 三方哈希继续覆盖它。

## 主 agent context 增强(install_spec_enforcement.py)

pomaster 顶级 `scripts/install_spec_enforcement.py` 在**消费项目**上打补丁:

1. `.claude/hooks/session-start.py` 追加 `<spec-tldr>` + `<spec-bound>` 注入,把所有 protocol 的 frontmatter 摘要与当前任务绑定 protocol 的正文放进 SessionStart `additionalContext`。
2. `.trellis/scripts/task.py` 追加 `bind-spec <task> <protocol-id>...` 子命令,把命中 protocol 写进 `task.json.spec_binding.protocols`,供上面的 hook 消费。

两处都用 `# pomaster:spec-enforcement-start` / `# pomaster:spec-enforcement-end` 标记边界,幂等,默认 `--dry-run`。install 脚本不改 pomaster 自身。

## 职责边界

负责：

- 把完整通用协议库安装到 `<project>/.trellis/spec/frontend/`。
- 从 `index.md` 解析默认基线、任务追加矩阵与 semantic ID。
- 使用 Trellis 原生 `task.py add-context`，把默认基线和本次任务命中的协议加入当前 task 的 `implement.jsonl`、`check.jsonl`。
- 安装和上下文编排均先 dry-run；只有 `--confirm` 才写入。
- 安装前校验索引、编号、文件名、UTF-8/LF、固定 12 章节和默认基线引用，发现漂移即拒绝继续。

不负责：

- 不修改 Trellis 脚本、hook、命令或配置。
- 不生成或维护项目技术选型、目录、字段、页面、接口、阈值等项目事实；这些进入 `.trellis/spec/frontend-project/**`。
- 不把特定框架、行业、组织或单一项目规则提升为 universal。
- 不主动删除、重编号或重命名已发布协议；需要废弃时保留 semantic ID 并提供迁移策略。

## 使用顺序

### 1. 安装或升级通用基线

在独立使用本 Skill 时：

```bash
python <inject.py绝对路径> --project-root <项目绝对路径> --dry-run
python <inject.py绝对路径> --project-root <项目绝对路径> --confirm
```

直接安装会用当前 universal 覆盖同名文件。已有项目若由 PoMaster 管理，必须使用 PoMaster 的 `governance_sync.py`，由三方哈希检查保护本地漂移，禁止直接执行本脚本的安装 `--confirm`。

### 2. 开发前编排当前 Trellis task

先完整读取已安装的 `.trellis/spec/frontend/index.md`，从“默认注入基线”与“按任务追加注入”取并集，以 semantic ID 记录选择理由，再预演：

```bash
python <inject.py绝对路径> \
  --project-root <项目绝对路径> \
  --curate-task <Trellis任务目录> \
  --protocol universal:data-model-protocol \
  --protocol universal:testing-protocol \
  --context-mode both \
  --dry-run
```

确认清单后把同一命令改为 `--confirm`。脚本调用项目现有的 `.trellis/scripts/task.py add-context` 和 `validate`，不改造 Trellis。

如果只需实现或检查上下文，使用 `--context-mode implement` 或 `--context-mode check`。重复运行必须幂等。

## legacy compatibility catalog

安装时仍会向 `.trellis/spec/spec-manifest.jsonl` 追加缺失的默认基线行，仅为历史项目或自定义 hook 兼容。标准 Trellis 不读取该文件完成任务上下文注入，不能把它当作主加载路径。

## Universal 准入规则

新增规则必须同时满足：

1. 对多数企业 Web 前端成立，且不依赖框架、目录或业务域。
2. 能写成可审查的 MUST / MUST NOT / SHOULD 和验证证据。
3. 有浏览器标准、权威安全指南、官方工具文档或跨项目复盘证据支持。
4. 不适合下沉到单个项目 overlay。
5. 明确唯一责任协议，避免同一规则在多文件中形成冲突来源。

新增协议只追加新编号、文件名和 semantic ID，并同步 `index.md` 的协议地图、任务矩阵、重复责任边界与必要基线。优先级 P0/P1/P2 与编号无关。

## 固定协议结构

每个编号协议必须按以下顺序保留全部章节：

```text
Scope · Non-Scope · Terms · MUST · MUST NOT · SHOULD · Contract ·
Checklist · Examples · Anti-patterns · Ownership · Change Policy
```

## 冲突与维护

- 通用基线是受管、只读依赖；项目学习只能写入 `.trellis/spec/frontend-project/**`。
- 项目 overlay 可以收紧或具体化通用规则，不得静默削弱安全、隐私、正确性和可访问性底线。
- 发现冲突时停止临场实现，记录通用条款、项目事实、影响、Owner 和裁决。
- `trellis-update-spec` 只更新项目 overlay；升级通用基线走本 Skill 或 PoMaster governance-sync。

## 安全规则

- 默认 dry-run；`--confirm` 与 `--dry-run` 同时出现时仍只有 `--confirm` 产生写入。
- 安装只写 `.trellis/spec/frontend/` 与兼容 catalog；任务编排只通过 Trellis 原生命令写选定 task 的 implement/check context。
- 项目根解析到文件系统根、项目根为符号链接、目录结构或编码校验失败时拒绝执行。
- 不静默覆盖 PoMaster 受管基线，不写 `.trellis/spec/frontend-project/**`。
