"""Run the BP component's machine-contract tests as part of ``pytest tests`` (PM-TEST-02).

The BP test module lives inside the content-locked ``what-bp-should-do/original``
zone, so it cannot move into ``tests/``.  Loading it here by path keeps the
locked bytes untouched while making ``pytest tests`` (and the test ratchet)
cover it; a regression in ``bp_contract.py`` can no longer hide in a suite
nobody runs.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parents[2]
BP_TESTS = PACKAGE_ROOT / "components" / "what-bp-should-do" / "original" / "tests" / "test_bp_machine_contract.py"
sys.dont_write_bytecode = True


def _load_bp_test_module():
    spec = importlib.util.spec_from_file_location("pomaster_bp_machine_contract_tests", BP_TESTS)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load BP machine-contract tests from {BP_TESTS}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_bp = _load_bp_test_module()
_EXPORTED = []
for _name, _value in vars(_bp).items():
    if isinstance(_value, type) and issubclass(_value, unittest.TestCase) and _value.__module__ == _bp.__name__:
        globals()[_name] = _value
        _EXPORTED.append(_name)
del _name, _value


class BpSuiteWiringTests(unittest.TestCase):
    def test_bp_suite_is_loaded_and_non_empty(self) -> None:
        self.assertTrue(BP_TESTS.is_file(), BP_TESTS)
        self.assertGreaterEqual(len(_EXPORTED), 5, _EXPORTED)


if __name__ == "__main__":
    unittest.main()
