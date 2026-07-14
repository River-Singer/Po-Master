# frontend-hard-spec

> 一个自包含的 Claude Skill：把**框架无关的通用前端工程硬约束**（universal）一键注入到任意项目的 `.trellis/spec/frontend/`，并按规范自带的「默认注入基线」接好 Trellis manifest 桥。

---

## 这是什么

`frontend-hard-spec` 是一个**安装器型 Skill**。它内置一份 **universal** 前端工程协议库（41 个编号协议 + 1 个索引），运行后做两件事：

1. 把这份库注入目标项目的 `.trellis/spec/frontend/`；
2. 解析 `index.md` 的「默认注入基线」，向 `.trellis/spec/spec-manifest.jsonl` **追加缺失**的基线条目。

接好之后，Trellis 的原生机制（`seed_spec_context` → `inject-subagent-context`）就能在 implement / check 子 agent 被唤起时，自动把这些规范内联进它们的上下文。

一句话目标：**让"前端工程规范基线"像依赖一样可安装、可升级、跨项目复用。**

---

## 背景：为什么需要它

前端项目真正的稳定性，不来自某个框架的写法，而来自一套**跨技术栈的工程纪律**——治理、契约、安全、数据、体验、交付。缺了它，人和 AI 都容易各写各的：临场发明字段、随手新建组件、Mock 反向定义契约、金额精度飘忽、错误码各自为战。

`universal` 协议库把这套纪律沉淀成 41 条可验证的协议：每条都用 `MUST / MUST NOT / SHOULD / Contract / Checklist` 表达，能被审查、自动化、测试或明确证据验证。它**不规定 Vue / React / Svelte 怎么写**，只规定前端开发必须具备的治理与交付规则，因此任何前端项目都能直接复用。

把它做成 Skill，是为了让这套基线**可安装**——新项目一行命令装好，而不是手工拷贝、各自漂移。



---

## 目录结构

```
frontend-hard-spec/
├── SKILL.md                  # Skill 入口：frontmatter（name/description）+ 职责边界 + 安全规则
├── README.md                 # 本文件
├── scripts/
│   └── inject.py             # 注入脚本（Python 标准库实现，无第三方依赖）
└── assets/
    └── universal/            # 内置规范库（42 个 Markdown，即注入载荷）
        ├── index.md          # 总入口：协议地图 / 默认基线 / 冲突裁决 / 生命周期
        ├── 01-development-checklist-protocol.md
        ├── 02-ai-generated-code-protocol.md
        ├── 03-acceptance-gate-protocol.md
        ├── 04-security-protocol.md
        ├── 05-environment-configuration-protocol.md
        ├── 06-change-governance-protocol.md
        ├── 07-frontend-backend-communication-protocol.md
        ├── 08-role-responsibility-protocol.md
        ├── 09-module-boundary-protocol.md
        ├── 10-engineering-tooling-protocol.md
        ├── 11-dependency-package-management-protocol.md
        ├── …                 # 12–40 略
        └── 41-design-handoff-protocol.md
```

**各部分职责：**

- **`SKILL.md`** —— Skill 的自我描述与契约。frontmatter 的 `name` / `description` 决定它何时被匹配；正文写清职责边界、工作流程和安全规则，是 agent 决定"是否调用、如何调用"的依据。
- **`scripts/inject.py`** —— 唯一的执行体。靠 `__file__` 定位自身 `assets/`，因此与项目布局解耦；负责复制文件、解析基线、维护 manifest。
- **`assets/universal/`** —— 注入载荷。`index.md` 是规范体系的总入口与"事实来源"（协议地图、基线、冲突裁决都在这里），41 个编号协议是被注入的实体规则。

---

## 它如何工作

注入分三步，全部在 `inject.py` 内完成：

```text
        ┌─────────────────┐
        │  assets/universal │  ← 脚本靠 __file__ 自定位，不依赖项目路径
        └────────┬────────┘
                 │ 1. 复制 42 个 .md
                 ▼
   .trellis/spec/frontend/     （目标：项目的 Trellis spec 区）

                 │ 2. 解析 index.md
                 │    · 协议地图表  → doc-id : 文件名 / 职责
                 │    · 「默认注入基线」代码块 → 基线 doc-id 列表
                 ▼
          基线 = 9 个文件        （index + 01,02,03,04,06,08,09,10）

                 │ 3. 追加缺失行（仅追加，不删既有行）
                 ▼
   .trellis/spec/spec-manifest.jsonl
```

**设计要点：**

- **基线是解析出来的，不是硬编码的。** `inject.py` 直接读 `index.md` 的协议地图与基线代码块。universal 升级、基线调整时，Skill 自动跟随，无需改脚本。
- **manifest 只追加，不删除。** 任何既有 manifest 行（含非本 Skill 管理的）都原样保留；只把缺失的基线条目补上。重复运行幂等。
- **不用 directory 行。** Trellis 的 inject hook 对每个 `type:"directory"` 行**非递归且硬上限 20 个文件**，42 个协议用一行 directory 会静默丢 22 个。所以基线一律用单文件行。
- **自包含。** 不引用 `doc/frontend-hard-spec/universal/`，自带 `assets/` 副本；脚本的资产定位与目标项目根相互独立。

---

## 使用

```bash
# 1. 预演（默认即 dry-run，不写入）：看将复制哪些文件、追加哪些 manifest 行
python scripts/inject.py --dry-run

# 2. 确认后实际写入
python scripts/inject.py --confirm

# 3. 指定项目根（默认从 cwd 向上探测 .git / .trellis）
python scripts/inject.py --project-root /path/to/project --confirm
```

成功后，目标项目的 `.trellis/spec/frontend/` 即拥有 universal 全部 42 份协议，`spec-manifest.jsonl` 含 9 条默认基线；之后新建的 Trellis 任务会自动把这 9 份基线 seed 进 implement / check 上下文。

---

## 协议体系一览（摘自 `assets/universal/index.md`）

**单个协议的标准结构**（12 段，顺序固定，不适用则保留标题写 `N/A`）：

```
Scope · Non-Scope · Terms · MUST · MUST NOT · SHOULD · Contract ·
Checklist · Examples · Anti-patterns · Ownership · Change Policy
```

**优先级与编号：**

| 等级 | 含义 | 编号 | 注入策略 |
|---|---|---|---|
| **P0** | 治理 / 安全 / 环境 / 跨层契约底座 | 01–10 | 默认注入基线（其中 05、07 按环境/API 任务追加） |
| **P1** | 核心架构 / 数据 / UI / 高频工程 | 11–32 | 命中场景强制注入 |
| **P2** | 发布 / 运营 / 兼容 / 协作 | 33–41 | 命中场景强制执行 |

**默认注入基线（9）：** `index` + `01` + `02` + `03` + `04` + `06` + `08` + `09` + `10`。任务命中其它场景时，按 `index.md` 的「按任务追加注入」矩阵取并集补齐。

**冲突裁决优先级（节选）：** 项目特定协议 > 通用协议；前后端正式契约 > Mock；Design Token > 单页临时样式；公共组件 API > 页面临时封装；安全 > 交互便利；后端鉴权 > 前端权限显示。

> 完整规则（协议地图、生命周期、Spec Update Review、冲突裁决全文）以 `assets/universal/index.md` 为唯一事实来源。

---

## 安全规则

- 默认 `--dry-run`，不写入；必须显式 `--confirm` 才落盘。
- 只写 `.trellis/spec/frontend/` 与 `.trellis/spec/spec-manifest.jsonl`，不触碰其他路径。
- 项目根解析到文件系统根、或本身是符号链接时，拒绝执行。
- `spec-manifest.jsonl` 只追加缺失的基线行，保留所有既有行。
