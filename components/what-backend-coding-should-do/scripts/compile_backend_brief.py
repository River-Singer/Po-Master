#!/usr/bin/env python3
"""编译 `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`。"""

from backend_guide_contract import run_cli


if __name__ == "__main__":
    raise SystemExit(run_cli("brief"))
