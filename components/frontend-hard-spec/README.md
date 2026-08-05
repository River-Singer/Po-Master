# frontend-hard-spec

> 可注入、可刷新、可审计的企业 Web 前端通用硬约束起始集。它只维护跨项目成立的工程底线；项目事实与项目选择由项目自己在同一个 spec 目录内维护。

## 它解决什么

`frontend-hard-spec` 把一套框架无关的 universal 协议**初始注入**到任意 Trellis 项目的 `.trellis/spec/frontend/`，并在具体开发任务开始前，使用 Trellis 原生 task context 命令把真正相关的协议加入 `implement.jsonl` 和 `check.jsonl`。注入后该目录归项目所有、可自由增量补充。

当前载荷包含：

- `index.md`：协议地图、默认基线、任务选择矩阵、责任边界和维护规则。
- 45 个编号协议：治理、安全、依赖、数据、请求、状态、测试、可访问性、性能、监控、浏览器生命周期、时间、隐私、浏览器存储等。
- `scripts/inject.py`：无第三方依赖的注入、目录校验和任务上下文编排器。

协议数会持续增加，因此运行时不写死数量。编号、文件名和 semantic ID 只追加不复用；P0/P1/P2 优先级不由编号决定。

## 与项目规范的边界

```text
.trellis/spec/frontend/    项目自己的可写前端 spec 目录（本 Skill 播种 45 个通用协议起始集）
.trellis/spec/guides/**    编译产出的活手册与手写思考指南
```

属于 universal 的例子：外部数据运行时校验、XSS/CSRF 防护、异步取消与迟到结果处理、可访问性底线、资源释放、隐私最小化。

属于项目自有规则的例子：采用 Vue 或 React、目录名、状态库、接口字段、业务错误码、浏览器版本矩阵、具体性能预算、页面和模块边界。

**这些规则 MUST 就地写进 `.trellis/spec/frontend/` 里对应主题的编号协议文件，MUST NOT 新建平行文件。** 用 `index.md` 的「主题 → 协议」路由表定位该改哪个文件（状态管理→18、金额→13、权限→17、表单→28……）。重跑注入默认只补齐缺失文件、不覆盖已存在文件，所以就地维护是安全的。`.trellis/spec/frontend-project/**` 已废弃删除，不再使用。

`trellis-update-spec` 维护项目 spec：就地编辑编号协议文件。通用协议起始集的升级走本 Skill 或 PoMaster 的非破坏性 seed。

## 目录结构

```text
frontend-hard-spec/
├── SKILL.md
├── README.md
├── scripts/
│   └── inject.py
└── assets/
    └── universal/
        ├── index.md
        ├── 01-development-checklist-protocol.md
        ├── ...
        ├── 41-design-handoff-protocol.md
        ├── 42-browser-runtime-lifecycle-protocol.md
        ├── 43-time-temporal-protocol.md
        ├── 44-privacy-data-lifecycle-protocol.md
        └── 45-browser-storage-protocol.md
```

每个编号协议都固定使用 12 个章节：

```text
Scope · Non-Scope · Terms · MUST · MUST NOT · SHOULD · Contract ·
Checklist · Examples · Anti-patterns · Ownership · Change Policy
```

## 使用方法

### 初始注入或刷新

先预演：

```bash
python scripts/inject.py --project-root /path/to/project --dry-run
```

确认目录、文件数和默认基线后写入：

```bash
python scripts/inject.py --project-root /path/to/project --confirm
```

脚本会校验 index 与文件一一对应、编号/文件名合法、UTF-8 无 BOM、LF、末尾换行、固定章节顺序以及默认基线引用。任一不一致都会 fail closed。重跑**只补齐缺失的协议文件，不覆盖任何已存在文件**，你对协议的就地维护和项目新增文件都原样保留；要强制回到 provider 字节需显式加 `--refresh-protocols`。

PoMaster 管理的项目也可以走等价的非锁定 re-seed：

```bash
python pomaster/scripts/governance_sync.py --project-root /path/to/project
python pomaster/scripts/governance_sync.py --project-root /path/to/project --confirm
```

### 为当前 Trellis task 选取协议

先读已安装的 `.trellis/spec/frontend/index.md`，选择默认基线和任务矩阵命中的 semantic ID。预演：

```bash
python scripts/inject.py \
  --project-root /path/to/project \
  --curate-task .trellis/tasks/07-15-example \
  --protocol universal:data-model-protocol \
  --protocol universal:testing-protocol \
  --context-mode both \
  --dry-run
```

清单正确后使用相同参数加 `--confirm`。脚本只调用项目现有的：

```text
python .trellis/scripts/task.py add-context <task-dir> implement <spec-path> <reason>
python .trellis/scripts/task.py add-context <task-dir> check <spec-path> <reason>
python .trellis/scripts/task.py validate <task-dir>
```

它不会修改 Trellis 本体。重复编排应保持幂等。

## 关于 spec-manifest.jsonl

安装器仍会补齐 `.trellis/spec/spec-manifest.jsonl` 的默认基线，作为历史项目或自定义 hook 的兼容 catalog。标准 Trellis 不依靠该文件自动加载 task context，因此主流程必须使用原生 `task.py add-context`。

## 默认基线与按需加载

当前默认基线为 `index` 加 9 个协议：开发检查、AI 代码、验收门禁、安全、变更治理、角色责任、模块边界、工程工具和隐私数据生命周期。

其余协议按任务命中加载。例如：

- API / schema / 金额：07、12、13、14、15、20、43。
- 表单 / 交互 / 可访问性：20、21、23、28、30。
- 性能 / 浏览器生命周期：20、31、37、42。
- 登录 / 存储 / 隐私：04、18、39、44、45。

完整矩阵以 `assets/universal/index.md` 为唯一事实源。

## 通用规则如何增长

新规则只有在以下条件都成立时进入 universal：

1. 多数企业 Web 前端都适用，不依赖框架、目录、组织或业务域。
2. 能形成可验证的 MUST / MUST NOT / SHOULD。
3. 有标准、权威指南、官方文档或跨项目复盘证据。
4. 不应只作为某个项目自己的规则留在项目 spec 文件里。
5. 能确定唯一责任协议，不制造重复或冲突。

维护时只追加编号与 semantic ID，同步协议地图、任务矩阵和重复责任边界；需要废弃的规则保留身份并记录迁移，而不是重编号或静默删除。

## 安全特性

- 默认 dry-run，显式 `--confirm` 才写入。
- 拒绝文件系统根目录和符号链接项目根。
- 注入器只写 provider 协议文件与兼容 catalog，不修改 Trellis hook/config。
- 已存在的协议文件与项目新增文件永不被覆盖或判为非法（除非显式 `--refresh-protocols`）；`--verify-installed` 只检查 provider 协议是否齐全，就地编辑报告为 `project_edited_files`。
