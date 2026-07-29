# 后端工程输出组件

本组件同时提供两条明确分离的能力：

- 后端 `prepare / maintain / closeout` 生命周期、机器源 Markdown 模板、安全初始化/校验工具，以及两份只使用 Python 标准库的 deterministic guide compiler。
- 对 frontend-to-backend 精确提案的 receiver-only 接收、评审与确定性响应。

模板安装目标始终是消费项目根目录的 `outputs/`。工具默认 dry-run，只有 `init --confirm` 才创建缺失文件；它不会覆盖已有不同内容。

初始化后的 `20_verified` 使用 `unverified`，不会把空模板冒充实现事实。initializer 不创建
compiler-owned guides，也不触碰 PoMaster backend-to-frontend receiver 产物。

```text
python scripts/manage_backend_outputs.py --project-root <project> init
python scripts/manage_backend_outputs.py --project-root <project> init --confirm
python scripts/manage_backend_outputs.py --project-root <project> validate
python scripts/compile_backend_brief.py --project-root <project>
python scripts/compile_backend_brief.py --project-root <project> --confirm
python scripts/compile_backend_anatomy.py --project-root <project> --check
python scripts/manage_backend_contract_response.py --project-root <project> prepare ...
python scripts/manage_backend_contract_response.py --project-root <project> compile ...
```

生命周期权威边界、状态晋升和路径限制以 [SKILL.md](SKILL.md) 及 `references/` 为准。纯前端提案评审必须只走 receiver，不得因此初始化后端生命周期输出或编译 backend guides。
