"""Tests for the offline Copilot CLI probe, run against a fake CLI (stdlib unittest; Python 3.9+).

The fake copies what Copilot CLI 1.0.95, 1.0.108, and 1.0.124 print and send for the calls the
probe makes. It cannot notice a change in Copilot itself, so also run the probe after upgrading.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple
from unittest import mock

sys.dont_write_bytecode = True  # keep __pycache__ out of the shipped skill folder
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (PLUGIN_ROOT / "skills" / "authoring-copilot-agents-and-skills" / "scripts"
          / "probe_copilot_cli.py")
_spec = importlib.util.spec_from_file_location("probe_copilot_cli", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = probe
_spec.loader.exec_module(probe)

# The plugin has two agents. "manual" sets disable-model-invocation, so the CLI lets users select it
# but does not offer it to the model in the description of the `task` tool.
FAKE_CLI = '''
import json
import os
import sys
import urllib.request

INSTRUCTIONS = {
    "demo:manual": "You are the manual demo agent used by the probe tests.",
    "demo:normal": "You are the normal demo agent used by the probe tests.",
}
TASK_TOOL = """Custom agent: Launch specialized agents in separate context windows for specific tasks.

Available agent types:
- **explore**: Read-only exploration for multiple independent research threads.

- **general-purpose**: Full-capability agent for self-contained implementation.

User-provided custom agents:
- **demo:normal**: Reviews demo things."""

args = sys.argv[1:]
if "--version" in args:
    sys.exit(print("GitHub Copilot CLI 9.9.9."))
if "skill" in args:
    sys.exit(print("[]"))
agent = args[args.index("--agent") + 1] if "--agent" in args else None
if agent is not None and agent not in INSTRUCTIONS:
    listing = ", available: " + ", ".join(INSTRUCTIONS) if os.environ["FAKE_CLI_LISTS_AGENTS"] else ""
    sys.exit(f"No such agent: {agent}{listing}")
request = {
    "model": "gpt-4.1",
    "messages": [{"role": "system", "content": INSTRUCTIONS.get(agent, "You are Copilot.")},
                 {"role": "user", "content": args[args.index("-p") + 1]}],
    "tools": [{"type": "function", "function": {"name": "view", "description": "View a file."}},
              {"type": "function", "function": {"name": "task", "description": TASK_TOOL}}],
}
url = os.environ["COPILOT_PROVIDER_BASE_URL"] + "/chat/completions"
direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
direct.open(urllib.request.Request(url, data=json.dumps(request).encode())).read()
print("PROBE-OK")
'''


@unittest.skipIf(os.name == "nt", "the fake CLI needs a shebang line")
class AgentDiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.plugin = Path(tmp.name) / "plugin"
        agents = self.plugin / "com.github.copilot" / "agents"
        agents.mkdir(parents=True)
        (self.plugin / "plugin.json").write_text('{"name": "demo"}', encoding="utf-8")
        for name in ("manual", "normal"):
            (agents / f"{name}.agent.md").write_text(
                f'---\ndescription: "Demo."\n---\n\nYou are the {name} demo agent used by the probe tests.\n',
                encoding="utf-8")
        self.cli = Path(tmp.name) / "copilot"
        self.cli.write_text(f"#!{sys.executable}\n{FAKE_CLI}", encoding="utf-8")
        self.cli.chmod(0o755)

    def run_probe(self, *options: str, cli_lists_agents: bool) -> Tuple[int, Dict[str, Any]]:
        """Return the probe's exit status and JSON report for the demo plugin."""
        output = io.StringIO()
        environment = {"FAKE_CLI_LISTS_AGENTS": "yes" if cli_lists_agents else ""}
        with mock.patch.dict(os.environ, environment), contextlib.redirect_stdout(output):
            status = probe.main([str(self.plugin), "--copilot", str(self.cli), "--json", *options])
        return status, json.loads(output.getvalue())

    def test_reads_agents_offered_to_the_model_when_the_cli_prints_no_list(self) -> None:
        status, report = self.run_probe(cli_lists_agents=False)
        self.assertEqual(report["agents"], ["demo:normal"])
        self.assertIs(report.get("agent_list_complete"), False)  # demo:manual is missing
        self.assertEqual(status, 0)

    def test_agent_the_cli_accepts_is_discovered_even_if_unlisted(self) -> None:
        status, report = self.run_probe("--agent", "manual", cli_lists_agents=False)
        self.assertEqual(report["agents"], ["demo:normal", "demo:manual"])
        self.assertNotIn("agent_discovered", report["checks"])
        self.assertEqual(status, 0)

    def test_agent_the_cli_rejects_fails_the_probe(self) -> None:
        for cli_lists_agents in (False, True):
            with self.subTest(cli_lists_agents=cli_lists_agents):
                status, report = self.run_probe("--agent", "typo", cli_lists_agents=cli_lists_agents)
                self.assertIs(report["checks"].get("agent_discovered"), False)
                self.assertEqual(status, 1)

    def test_prefers_the_complete_list_that_older_clis_print(self) -> None:
        status, report = self.run_probe(cli_lists_agents=True)
        self.assertEqual(report["agents"], ["demo:manual", "demo:normal"])
        self.assertIs(report.get("agent_list_complete"), True)
        self.assertEqual(status, 0)


if __name__ == "__main__":
    unittest.main()
