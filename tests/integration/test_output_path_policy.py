from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PACKAGE_ROOT / "components" / "what-frontend-coding-should-do" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from output_path_policy import OutputPathError, resolve_output_path  # noqa: E402


class OutputPathPolicyTest(unittest.TestCase):
    def test_resolved_internal_symlink_cannot_cross_into_forbidden_owner(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            forbidden = root / ".trellis/spec/frontend"
            forbidden.mkdir(parents=True)
            allowed = root / "outputs/frontend"
            allowed.mkdir(parents=True)
            link = allowed / "redirected"
            try:
                os.symlink(forbidden, link, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"current Windows policy cannot create a test symlink: {exc}")

            with self.assertRaises(OutputPathError):
                resolve_output_path(
                    root,
                    "outputs/frontend/redirected/owned.yaml",
                    allowed_roots=("outputs/frontend",),
                )


if __name__ == "__main__":
    unittest.main()
