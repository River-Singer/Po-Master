---
name: frontend-hard-spec
description: 把内置的通用前端硬约束协议（universal：01-41 + index，框架无关）注入到当前项目的 .trellis/spec/frontend/，并按 universal/index.md 解析出的「默认注入基线」补齐 .trellis/spec/spec-manifest.jsonl（仅追加缺失行）。适用于为新项目安装前端工程规范基线或刷新 universal 升级。不改 Trellis 源码、不注入 master（项目专用版）、不删既有 manifest 行。默认 --dry-run，--confirm 才写入。
---

# 通用前端硬约束注入

把本 Skill 内置的 universal 前端协议（41 个编号协议 + index，框架无关）安装到 `<项目根>/.trellis/spec/frontend/`，并补齐 `.trellis/spec/spec-manifest.jsonl` 的默认注入基线，让 Trellis 原生机制（seed_spec_context → inject-subagent-context）能加载它们。

## 职责边界

本 Skill 负责：

- 把内置 `assets/universal/*.md` 复制到 `.trellis/spec/frontend/`。
- 解析 `assets/universal/index.md` 的「默认注入基线」，向 `spec-manifest.jsonl` **追加缺失**的基线条目。

本 Skill 不负责：

- 不修改 Trellis 脚本、钩子或配置。
- 不删除 `spec-manifest.jsonl` 既有条目（只追加缺失的基线行）。
- 不注入 master（项目专用版）或其他层规范。
- 不生成项目事实、字段、接口或替项目选技术栈。

## universal vs master（重要）

- **universal**：框架无关的通用前端 hard spec，本 Skill 内置。
- **master**：项目专用版（位于 `doc/frontend-hard-spec/master`），需手动注入，不在本 Skill 范围。
- 二者**文件名相同**（01-41 + index）但**内容不同**。在已有 master 内容的项目运行本 Skill，会以 universal 内容**覆盖** `.trellis/spec/frontend/` 下同名文件。manifest 行因文件名相同而仍然有效。

## 工作流程

1. `--dry-run`（默认）：查看将复制的文件清单、目标目录、将追加的 manifest 基线行。
2. 确认无误后用 `--confirm` 实际写入。
3. 报告复制文件数与 manifest 变化。

## 脚本调用

脚本位于本 Skill 的 `scripts/inject.py`，调用前解析为绝对路径（不要凭记忆猜路径）。stdlib 实现，无需第三方依赖。

~~~bash
python <inject.py 绝对路径> --dry-run
python <inject.py 绝对路径> --confirm
~~~

默认从 cwd 向上探测项目根（含 `.git` 或 `.trellis` 的目录）；可用 `--project-root <绝对路径>` 显式指定。

## 安全规则

- 默认 `--dry-run` 不写入；必须显式 `--confirm` 才实际写入。
- 只写入 `.trellis/spec/frontend/` 和 `.trellis/spec/spec-manifest.jsonl`，不触碰其他路径。
- 项目根解析到文件系统根目录或本身是符号链接时拒绝执行。
- `spec-manifest.jsonl` 只追加缺失的基线行，保留所有既有行（含非本 Skill 管理的行）。
