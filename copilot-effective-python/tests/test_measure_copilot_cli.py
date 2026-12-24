"""Tests for how measure_copilot_cli.py reports (stdlib unittest; Python 3.9+).

The measuring itself needs Copilot CLI, so it is not part of this suite.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().with_name("measure_copilot_cli.py")
_spec = importlib.util.spec_from_file_location("measure_copilot_cli", SCRIPT)
mcc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = mcc
_spec.loader.exec_module(mcc)


class ReportTests(unittest.TestCase):
    def test_a_changed_fact_is_named_and_fails(self) -> None:
        facts = [mcc.Fact("alias read", "view", "view"), mcc.Fact("alias search", "grep, glob", "none")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = mcc.report(facts)
        self.assertEqual(status, 1)
        self.assertIn("CHANGED alias search: expected grep, glob; observed none", out.getvalue())
        self.assertNotIn("CHANGED alias read", out.getvalue())

    def test_unchanged_facts_pass(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = mcc.report([mcc.Fact("alias read", "view", "view")])
        self.assertEqual(status, 0)
        self.assertNotIn("CHANGED", out.getvalue())


class IsolationTests(unittest.TestCase):
    def test_your_own_cache_and_list_budget_do_not_count(self) -> None:
        # In your cache folder, a CLI version given with --copilot would become the one that `copilot` starts.
        with mock.patch.dict(os.environ, {"COPILOT_CACHE_HOME": "yours", "SKILL_CHAR_BUDGET": "30000"}):
            env = mcc.isolated_env(Path("work"), 1234)
        self.assertEqual(env["COPILOT_CACHE_HOME"], str(Path("work") / "cache"))
        self.assertNotIn("SKILL_CHAR_BUDGET", env)


class MainTests(unittest.TestCase):
    def test_a_missing_cli_is_a_usage_problem(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status = mcc.main(["--copilot", "no-such-copilot"])
        self.assertEqual(status, 2)
        self.assertIn("no-such-copilot", err.getvalue())


if __name__ == "__main__":
    unittest.main()
