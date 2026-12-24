"""Tests for the Copilot CLI probe, run against a fake CLI (stdlib unittest; Python 3.9+).

The fake copies what Copilot CLI 1.0.95, 1.0.108, 1.0.124, and 1.0.129 print and send for the calls that the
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
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, NamedTuple
from unittest import mock

sys.dont_write_bytecode = True  # keep __pycache__ out of the shipped skill folder
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (PLUGIN_ROOT / "skills" / "authoring-copilot-agents-and-skills" / "scripts"
          / "probe_copilot_cli.py")
_spec = importlib.util.spec_from_file_location("probe_copilot_cli", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = probe
_spec.loader.exec_module(probe)

# The fake reads agents and skills from the probed folder and records how it was called. What else it does
# depends on the variable FAKE_CLI: see `mode`.
FAKE_CLI = r'''
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

args, mode = sys.argv[1:], os.environ.get("FAKE_CLI", "")
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="surrogateescape")
settings = {name: value for name, value in os.environ.items() if name.startswith("COPILOT_")}
with open(os.environ["FAKE_CLI_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps({"args": args, "cwd": os.getcwd(), "settings": settings}) + "\n")
if "--version" in args:
    sys.exit(print("GitHub Copilot CLI 9.9.9."))

plugin = args[args.index("--plugin-dir") + 1] if "--plugin-dir" in args else ""
rejected = mode.startswith("rejects the plugin")  # 1.0.124 does that silently, 1.0.129 says why
if mode == "rejects the plugin and says why":
    print('Warning: Plugin manifest "plugin.json": field "author" must be an object (plugin rejected)', file=sys.stderr)

loaded, broken = [], []
for path in sorted(Path(plugin).glob("skills/*/SKILL.md" if plugin else ".github/skills/*/SKILL.md")):
    (broken if "BROKEN" in path.read_text(encoding="utf-8") else loaded).append(path)
if rejected:
    loaded, broken = [], []
if "skill" in args:
    if mode == "cannot list skills":
        sys.exit("error: no skills for you")
    listed = [{"name": path.parent.name, "source": "plugin" if plugin else "project"} for path in loaded]
    print(json.dumps(listed + [{"name": "of-copilot", "source": "builtin"}]))
    if broken:  # a project's own skills with relative paths, a plugin's skills with absolute ones
        print("✖ The following skills failed to load:", *(f"  • {path}: missing name" for path in broken),
              sep="\n", file=sys.stderr)
    sys.exit()

agents, offered = {}, []
prefix = json.loads(Path(plugin, "plugin.json").read_text(encoding="utf-8"))["name"] + ":" if plugin else ""
for path in sorted(Path(plugin, "com.github.copilot" if plugin else ".github").glob("agents/*.agent.md")):
    _, head, body = path.read_text(encoding="utf-8").split("---\n", 2)
    name = agent_id = prefix + path.name[:-len(".agent.md")]
    if not plugin and re.search("^name: ", head, re.M):  # a project's agent goes by its display name and by its ID
        name = re.search("^name: (.*)$", head, re.M).group(1)
    agents[agent_id] = agents[name] = body
    if "disable-model-invocation: true" not in head:
        offered.append(name)
if rejected:
    agents, offered = {}, []
agent = args[args.index("--agent") + 1] if "--agent" in args else None
if agent is not None and agent not in agents:
    listing = ", available: " + ", ".join(agents) if mode == "names all agents" else ""  # as before 1.0.124
    sys.exit(f"No such agent: {agent}{listing}")
if mode == "hangs":
    time.sleep(60)
if mode == "finds no model":
    sys.exit("Could not connect to local model provider")

TASK_TOOL = """Custom agent: Launch specialized agents in separate context windows for specific tasks.

Available agent types:
- **explore**: Read-only exploration for multiple independent research threads.

- **general-purpose**: Full-capability agent for self-contained implementation.

User-provided custom agents:
""" + "\n".join(f"- **{name}**: Reviews demo things." for name in offered)
system = "You are Copilot." if agent is None or mode == "forgets the instructions" else agents[agent]
request = {
    "model": "gpt-4.1",
    "stream": True,
    "messages": [{"role": "system", "content": system + "".join(f"<name>{p.parent.name}</name>" for p in loaded)},
                 {"role": "user", "content": args[args.index("-p") + 1]}],
    "tools": [{"type": "function", "function": {"name": "view", "description": "View a file."}},
              {"type": "function", "function": {"name": "task", "description": TASK_TOOL}}],
}
url = os.environ["COPILOT_PROVIDER_BASE_URL"] + "/chat/completions"
answer = urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(request).encode())).read()
if not answer.endswith(b"data: [DONE]\n\n"):
    sys.exit("the model did not stream its answer")
print("PROBE-OK")
'''


class Run(NamedTuple):
    """One run of the probe: its exit status and what it printed."""

    status: int
    output: str
    errors: str

    @property
    def report(self) -> Dict[str, Any]:
        """The report of a run with --json."""
        return json.loads(self.output)


@unittest.skipIf(os.name == "nt", "the fake CLI needs a shebang line")
class ProbeCase(unittest.TestCase):
    """Runs the probe with the fake CLI.

    The plugin `demo` has the agents `normal` and `manual`, which only users can select, and the skill `shown`.
    The project has the agent `helper` and the skill `shown`.
    """

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.plugin, self.project = self.folder / "plugin", self.folder / "top" / "project"
        self.write(self.plugin, "plugin.json", '{"name": "demo"}')
        self.add_agent(self.plugin, "com.github.copilot/agents/normal")
        self.add_agent(self.plugin, "com.github.copilot/agents/manual", "disable-model-invocation: true\n")
        self.write(self.plugin, "skills/shown/SKILL.md", "---\nname: shown\n---\n")
        self.add_agent(self.project, ".github/agents/helper")
        self.write(self.project, ".github/skills/shown/SKILL.md", "---\nname: shown\n---\n")
        self.cli, self.calls_file = self.folder / "copilot", self.folder / "calls"
        self.write(self.folder, "copilot", f"#!{sys.executable}\n{FAKE_CLI}")
        self.cli.chmod(0o755)

    def write(self, root: Path, place: str, text: str) -> Path:
        """Write a file below root and return its path."""
        path = root / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_agent(self, root: Path, place: str, frontmatter: str = "") -> None:
        """Write an agent file whose instructions name its ID."""
        self.write(root, f"{place}.agent.md", f'---\ndescription: "Demo."\n{frontmatter}---\n\n'
                                              f"You are the {place.split('/')[-1]} agent used by the probe tests.\n")

    def run_probe(self, root: Path, *options: str, cli: str = "", **env: str) -> Run:
        """Run the probe on root; `cli` says how the fake CLI behaves, `env` holds more environment variables."""
        output, errors = io.StringIO(), io.StringIO()
        environment = {"FAKE_CLI": cli, "FAKE_CLI_CALLS": str(self.calls_file), **env}
        with mock.patch.dict(os.environ, environment), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(errors):
            status = probe.main([str(root), "--copilot", str(self.cli), *options])
        return Run(status, output.getvalue(), errors.getvalue())

    def calls(self) -> List[Dict[str, Any]]:
        """Return the arguments, working folder and COPILOT_* variables of each call of the CLI so far."""
        if not self.calls_file.exists():
            return []
        return [json.loads(line) for line in self.calls_file.read_text(encoding="utf-8").splitlines()]


class ProgramTests(ProbeCase):
    """Copilot CLI starts the hooks and MCP servers of what it loads, so the probe stops where it finds some."""

    SERVER = "mcp-servers:\n  api: {command: run-me, args: [], tools: ['*']}\n"
    HOOK = "hooks:\n  SessionStart: [{type: command, command: run-me}]\n"

    def assertStops(self, run: Run, *files: str) -> None:
        """Check that the probe named exactly these files and did not start the CLI."""
        self.assertEqual(self.calls(), [])
        self.assertEqual(run.status, 2)
        self.assertIn("--run-programs", run.errors)
        self.assertEqual([line.strip() for line in run.errors.splitlines() if line.startswith("  ")], list(files))

    def assertProbes(self, run: Run) -> None:
        """Check that the probe ran and was content."""
        self.assertEqual((run.status, run.errors), (0, ""))
        self.assertGreater(len(self.calls()), 0)

    def test_stops_at_files_of_a_plugin_that_define_hooks_or_servers(self) -> None:
        for place in ("com.github.copilot/hooks/hooks.json", "hooks.json", "hooks/hooks.json",
                      "mcp.json", ".mcp.json", ".github/mcp.json"):
            with self.subTest(place=place):
                path = self.write(self.plugin, place, "{}")
                self.assertStops(self.run_probe(self.plugin), place)
                path.unlink()

    def test_stops_at_a_plugin_json_that_defines_hooks_or_servers(self) -> None:
        for field in ("hooks", "mcpServers"):
            with self.subTest(field=field):
                self.write(self.plugin, "plugin.json", json.dumps({"name": "demo", field: "somewhere.json"}))
                self.assertStops(self.run_probe(self.plugin), "plugin.json")

    def test_stops_at_the_chosen_agent_if_it_defines_hooks_or_servers(self) -> None:
        place = "com.github.copilot/agents/normal.agent.md"
        for frontmatter in (f'description: "x"\n{self.SERVER}', f'description: "x"\n{self.HOOK}',
                            '"mcp-servers": {}\ndescription: "x"\n', '{description: "x", mcp-servers: {}}\n'):
            with self.subTest(frontmatter=frontmatter):
                self.write(self.plugin, place, f"---\n{frontmatter}---\nBody.\n")
                self.assertStops(self.run_probe(self.plugin, "--agent", "demo:normal"), place)

    def test_hooks_and_servers_of_other_agents_do_not_matter(self) -> None:
        self.add_agent(self.plugin, "com.github.copilot/agents/normal", self.SERVER)
        self.assertProbes(self.run_probe(self.plugin))
        self.assertProbes(self.run_probe(self.plugin, "--agent", "manual"))

    def test_an_agent_that_only_writes_about_hooks_is_probed(self) -> None:
        self.write(self.plugin, "com.github.copilot/agents/normal.agent.md",
                   '---\ndescription: "Reviews hooks: and mcp-servers: entries."\n---\n\nhooks:\nmcp-servers:\n')
        self.assertProbes(self.run_probe(self.plugin, "--agent", "normal"))

    def test_finds_the_chosen_agent_of_a_project(self) -> None:
        (self.project.parent / ".git").mkdir()  # the CLI also loads the agents of the folders up to this one
        places = {"helper": ".github/agents/helper", "team--sub": ".github/agents/team/sub",
                  "claude": ".claude/agents/claude", "Shown Name": ".github/agents/named"}
        for agent, place in places.items():
            with self.subTest(agent=agent):
                self.add_agent(self.project, place, f"name: {agent}\n" * (" " in agent) + self.SERVER)
                self.assertStops(self.run_probe(self.project, "--agent", agent), f"{place}.agent.md")
        self.add_agent(self.project.parent, ".github/agents/above", self.SERVER)
        self.assertStops(self.run_probe(self.project, "--agent", "above"),
                         str(self.project.parent / ".github" / "agents" / "above.agent.md"))

    def test_a_projects_own_hooks_and_servers_do_not_matter(self) -> None:
        # Copilot CLI does not start them in the probe's throwaway home, where no folder is trusted.
        for place in (".github/hooks/hooks.json", ".mcp.json", ".vscode/mcp.json"):
            self.write(self.project, place, "{}")
        self.assertProbes(self.run_probe(self.project, "--agent", "helper"))

    def test_an_agent_without_a_file_counts_as_any_agent(self) -> None:
        self.add_agent(self.plugin, "com.github.copilot/agents/normal", self.SERVER)
        self.assertStops(self.run_probe(self.plugin, "--agent", "other"), "com.github.copilot/agents/normal.agent.md")

    def test_the_option_starts_the_probe(self) -> None:
        self.write(self.plugin, "mcp.json", "{}")
        self.assertProbes(self.run_probe(self.plugin, "--run-programs"))


class AgentBodyMarkerTests(unittest.TestCase):
    """The probe recognizes an agent's instructions by one distinctive line of its file."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write_agent(self, folder: str, body: str) -> None:
        path = self.root / folder / "demo.agent.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\ndescription: "Demo."\n---\n{body}', encoding="utf-8")

    def test_a_file_without_a_distinctive_line_falls_through_to_the_next_candidate(self) -> None:
        self.write_agent("com.github.copilot/agents", "# Heading\n- a list item that is long enough to count\nshort\n")
        self.write_agent("agents", "You are the demo agent that the fallthrough test looks for.\n")
        marker = probe.agent_body_marker(self.root, "plugin:demo")
        self.assertEqual(marker, "You are the demo agent that the fallthrough test looks for.")

    def test_no_marker_when_no_candidate_file_has_a_distinctive_line(self) -> None:
        self.write_agent("com.github.copilot/agents", "# Only a heading\nshort line\n")
        self.assertIsNone(probe.agent_body_marker(self.root, "plugin:demo"))


class IsolatedEnvTests(unittest.TestCase):
    def test_your_own_copilot_settings_do_not_reach_the_cli(self) -> None:
        # With a provider of your own in the environment, the CLI does not talk to the stub as the probe expects.
        yours = {"COPILOT_PROVIDER_TYPE": "anthropic", "COPILOT_PROVIDER_WIRE_API": "responses",
                 "COPILOT_PROVIDERS_CONFIG": "providers.json", "COPILOT_SKILLS_DIRS": "skills"}
        kept = {"COPILOT_CACHE_HOME": "cache", "OTHER": "x"}
        with mock.patch.dict(os.environ, {**yours, **kept, "COPILOT_OFFLINE": "false"}):
            env = probe.isolated_env(Path("home"), 1234)
        self.assertEqual([name for name in yours if name in env], [])
        expected = {**kept, "COPILOT_HOME": "home", "COPILOT_OFFLINE": "true"}
        self.assertEqual({name: env[name] for name in expected}, expected)


class AgentDiscoveryTests(ProbeCase):
    def test_unreadable_plugin_json_is_reported_with_exit_status_2(self) -> None:
        manifests = {"byte-order mark": b'\xef\xbb\xbf{"name": "demo"}', "invalid JSON": b"{nope",
                     "no name": b'{"version": "1.0.0"}'}
        for label, content in manifests.items():
            with self.subTest(manifest=label):
                (self.plugin / "plugin.json").write_bytes(content)
                run = self.run_probe(self.plugin)
                self.assertEqual(run.status, 2)
                self.assertIn("cannot read plugin.json", run.errors)

    def test_copilot_given_as_a_relative_path_runs_from_any_folder(self) -> None:
        # The probe runs the CLI from another folder, so a relative --copilot path must be resolved first.
        previous = os.getcwd()
        os.chdir(self.cli.parent)
        try:
            run = self.run_probe(self.plugin, "--copilot", "./copilot", "--json")
        finally:
            os.chdir(previous)
        self.assertEqual(run.report["agents"], ["demo:normal"])
        self.assertEqual(run.status, 0)

    def test_reads_agents_offered_to_the_model_when_the_cli_prints_no_list(self) -> None:
        run = self.run_probe(self.plugin, "--json")
        self.assertEqual(run.report["agents"], ["demo:normal"])
        self.assertIs(run.report["agent_list_complete"], False)  # demo:manual is missing
        self.assertEqual(run.status, 0)

    def test_agent_the_cli_accepts_is_discovered_even_if_unlisted(self) -> None:
        run = self.run_probe(self.plugin, "--agent", "manual", "--json")
        self.assertEqual(run.report["agents"], ["demo:normal", "demo:manual"])
        self.assertNotIn("agent_discovered", run.report["checks"])
        self.assertEqual(run.status, 0)

    def test_agent_the_cli_rejects_fails_the_probe(self) -> None:
        for cli in ("", "names all agents"):
            with self.subTest(cli=cli):
                run = self.run_probe(self.plugin, "--agent", "typo", "--json", cli=cli)
                self.assertIs(run.report["checks"].get("agent_discovered"), False)
                self.assertEqual(run.status, 1)

    def test_probe_removes_its_temporary_home_when_the_cli_rejects_the_agent(self) -> None:
        created = []
        real_temporary_directory = tempfile.TemporaryDirectory

        def recording(*args: Any, **kwargs: Any) -> tempfile.TemporaryDirectory:
            directory = real_temporary_directory(*args, **kwargs)
            created.append(Path(directory.name))
            return directory

        threads_before = set(threading.enumerate())
        with mock.patch.object(probe.tempfile, "TemporaryDirectory", side_effect=recording):
            run = self.run_probe(self.plugin, "--agent", "typo")
        self.assertEqual(run.status, 1)
        self.assertEqual(len(created), 1)
        self.assertFalse(created[0].exists(), "the isolated COPILOT_HOME was left behind")
        deadline = time.monotonic() + 5
        while set(threading.enumerate()) - threads_before and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(set(threading.enumerate()) - threads_before, set(), "the stub server is still running")

    def test_prefers_the_complete_list_that_older_clis_print(self) -> None:
        run = self.run_probe(self.plugin, "--json", cli="names all agents")
        self.assertEqual(run.report["agents"], ["demo:manual", "demo:normal"])
        self.assertIs(run.report["agent_list_complete"], True)
        self.assertEqual(run.status, 0)


if __name__ == "__main__":
    unittest.main()
