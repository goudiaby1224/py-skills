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
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional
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
manifest = {}
for place in ("plugin.json", ".plugin/plugin.json", ".github/plugin/plugin.json", ".claude-plugin/plugin.json"):
    if plugin and not manifest and Path(plugin, place).is_file():
        manifest = json.loads(Path(plugin, place).read_text(encoding="utf-8-sig"))
rejected = mode.startswith("rejects the plugin")  # 1.0.124 does that silently, 1.0.129 says why
if mode == "rejects the plugin and says why":
    print('Warning: Plugin manifest "plugin.json": field "author" must be an object (plugin rejected)', file=sys.stderr)

loaded, broken = [], []  # paths are absolute, except for the project's own skills
for root, places, source in ([(Path(plugin), "skills/*/SKILL.md", "plugin")] if plugin else
                             [(Path(), ".github/skills/*/SKILL.md", "project"),
                              (Path.cwd().parent, ".github/skills/*/SKILL.md", "inherited")]):
    for path in sorted(root.glob(places)):
        if "BROKEN" in path.read_text(encoding="utf-8"):
            broken.append(path)
        else:
            loaded.append({"name": path.parent.name, "source": source})
if rejected:
    loaded, broken = [], []
if "skill" in args:
    if mode == "cannot list skills":
        sys.exit("error: no skills for you")
    print(json.dumps(loaded + [{"name": "of-copilot", "source": "builtin"}]))
    if broken:
        print("✖ The following skills failed to load:", *(f"  • {path}: missing name" for path in broken),
              sep="\n", file=sys.stderr)
    sys.exit()

agents, offered = {}, []
folders = [Path(".github/agents"), Path(".claude/agents")]
if plugin:
    folders = [Path(plugin, "com.github.copilot/agents" if "$schema" in manifest else "agents")]
for folder, path in ((folder, path) for folder in folders for path in sorted(folder.rglob("*.agent.md"))):
    _, head, body = path.read_text(encoding="utf-8").split("---\n", 2)
    name = agent_id = "--".join(path.relative_to(folder).parts)[:-len(".agent.md")]
    if plugin:
        name = agent_id = f"{manifest['name']}:{agent_id}"
    elif re.search("^name: ", head, re.M):  # a project's agent goes by its display name and by its ID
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

import urllib.request  # here, because it is slow to load and most calls do without it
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
    "messages": [{"role": "system", "content": system + "".join(f"<name>{skill['name']}</name>" for skill in loaded)},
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

    SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.plugin, self.project = self.folder / "plugin", self.folder / "top" / "project"
        self.write(self.plugin, "plugin.json", json.dumps({"$schema": self.SCHEMA, "name": "demo"}))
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


class InstructionTests(ProbeCase):
    """The probe recognizes an agent's instructions by one distinctive line of its file."""

    def included(self, run: Run) -> Optional[bool]:
        """Return whether the probe found the instructions in the prompt; None if it could not tell."""
        return run.report["checks"]["agent_instructions_in_prompt"]

    def test_finds_the_instructions_of_a_plugins_agent(self) -> None:
        for agent in ("normal", "demo:normal", "manual"):
            with self.subTest(agent=agent):
                run = self.run_probe(self.plugin, "--agent", agent, "--json")
                self.assertEqual((run.status, self.included(run)), (0, True))
                self.assertEqual(run.report["agent"], f"demo:{agent.split(':')[-1]}")

    def test_finds_the_instructions_of_a_projects_agent_wherever_it_is(self) -> None:
        self.add_agent(self.project, ".github/agents/team/sub")
        self.add_agent(self.project, ".claude/agents/claude")
        self.add_agent(self.project, ".github/agents/named", "name: Shown Name\n")
        for agent in ("helper", "team--sub", "claude", "named", "Shown Name"):
            with self.subTest(agent=agent):
                run = self.run_probe(self.project, "--agent", agent, "--json")
                self.assertEqual((run.status, self.included(run)), (0, True))
                self.assertEqual(run.report["agents"], ["helper", "Shown Name", "team--sub", "claude"])

    def test_missing_instructions_fail_the_probe(self) -> None:
        run = self.run_probe(self.plugin, "--agent", "normal", "--json", cli="forgets the instructions")
        self.assertEqual((run.status, self.included(run)), (1, False))

    def test_says_so_when_no_line_identifies_the_instructions(self) -> None:
        # The file in agents/ belongs to another tool: in this format, Copilot CLI does not read it.
        self.write(self.plugin, "com.github.copilot/agents/normal.agent.md",
                   '---\ndescription: "x"\n---\n# Heading\n- a list item that is long enough to count\nshort\n')
        self.write(self.plugin, "agents/normal.md", "You are an agent for quite another tool, not for this one.\n")
        run = self.run_probe(self.plugin, "--agent", "normal", "--json")
        self.assertEqual((run.status, self.included(run)), (0, None))
        self.assertIn("instructions in system prompt: not checked",
                      self.run_probe(self.plugin, "--agent", "normal").output)


class SkillTests(ProbeCase):
    BROKEN = "---\ndescription: BROKEN\n---\n"

    def test_lists_the_skills_of_the_probed_folder_only(self) -> None:
        self.write(self.project.parent, ".github/skills/inherited/SKILL.md", "---\nname: inherited\n---\n")
        for root in (self.plugin, self.project):
            with self.subTest(root=root.name):
                run = self.run_probe(root, "--json")
                self.assertEqual((run.status, run.report["skills"]), (0, ["shown"]))
                self.assertEqual(run.report["checks"], {})

    def test_a_skill_that_does_not_load_fails_the_probe(self) -> None:
        for root, folder in ((self.plugin, "skills"), (self.project, ".github/skills")):
            with self.subTest(root=root.name):
                self.write(root, f"{folder}/wrong/SKILL.md", self.BROKEN)
                run = self.run_probe(root, "--json")
                self.assertEqual((run.status, run.report["skills"]), (1, ["shown"]))
                [failure] = run.report["checks"]["skill_load_failures"]
                self.assertIn(f"{folder}/wrong/SKILL.md: missing name", failure)

    def test_a_broken_skill_above_the_project_is_only_named(self) -> None:
        self.write(self.project.parent, ".github/skills/wrong/SKILL.md", self.BROKEN)
        run = self.run_probe(self.project, "--json")
        self.assertEqual((run.status, len(run.report["checks"]["skill_load_failures"])), (0, 1))

    def test_a_skill_list_that_cannot_be_read_fails_the_probe(self) -> None:
        shutil.rmtree(self.plugin / "skills")  # with skills, it would fail because none of them is listed
        run = self.run_probe(self.plugin, "--json", cli="cannot list skills")
        self.assertEqual(run.status, 1)
        self.assertIn("no skills for you", run.report["checks"]["skill_list_error"])


class NothingLoadedTests(ProbeCase):
    """Copilot CLI rejects a plugin as a whole for one wrong field in plugin.json."""

    def test_a_rejected_plugin_fails_the_probe(self) -> None:
        only_agents, only_skills = self.folder / "only-agents", self.folder / "only-skills"
        shutil.copytree(self.plugin, only_agents, ignore=shutil.ignore_patterns("skills"))
        shutil.copytree(self.plugin, only_skills, ignore=shutil.ignore_patterns("com.github.copilot"))
        for cli in ("rejects the plugin", "rejects the plugin and says why"):
            for root in (self.plugin, only_agents, only_skills):
                with self.subTest(cli=cli, root=root.name):
                    run = self.run_probe(root, "--json", cli=cli)
                    self.assertEqual((run.status, run.report["agents"], run.report["skills"]), (1, [], []))

    def test_the_clis_reason_is_passed_on(self) -> None:
        run = self.run_probe(self.plugin, cli="rejects the plugin and says why")
        self.assertIn('field "author" must be an object (plugin rejected)', run.output)

    def test_agents_that_only_users_can_select_are_not_missed(self) -> None:
        shutil.rmtree(self.plugin / "skills")
        for frontmatter in ("disable-model-invocation: true\n", "disable-model-invocation: true\ninfer: false\n"):
            self.add_agent(self.plugin, "com.github.copilot/agents/normal", frontmatter)
            run = self.run_probe(self.plugin, "--json")
            self.assertEqual((run.status, run.report["agents"]), (0, []))

    def test_an_empty_plugin_is_no_failure(self) -> None:
        self.write(self.folder, "empty/plugin.json", '{"name": "empty"}')
        self.assertEqual(self.run_probe(self.folder / "empty").status, 0)


class InvocationTests(ProbeCase):
    """How the probe calls the CLI, and what it does when a call goes wrong."""

    def test_a_plugin_is_loaded_from_outside_with_a_throwaway_home(self) -> None:
        run = self.run_probe(self.plugin, "--agent", "normal")
        self.assertEqual(run.status, 0)
        calls = [call for call in self.calls() if "--version" not in call["args"]]
        self.assertGreater(len(calls), 2)
        for call in calls:
            self.assertEqual(call["args"][:3], ["--no-auto-update", "--plugin-dir", str(self.plugin)])
            self.assertNotIn(str(self.folder), call["cwd"])
            self.assertIn("copilot-probe-", call["settings"]["COPILOT_HOME"])
            self.assertEqual(call["settings"]["COPILOT_AUTO_UPDATE"], "false")

    def test_a_project_is_probed_from_inside(self) -> None:
        self.assertEqual(self.run_probe(self.project, "--agent", "helper").status, 0)
        self.assertEqual({call["cwd"] for call in self.calls()}, {str(self.project)})
        self.assertEqual([call for call in self.calls() if "--plugin-dir" in call["args"]], [])

    def test_finds_plugin_json_where_the_cli_does(self) -> None:
        for number, place in enumerate((".plugin", ".github/plugin", ".claude-plugin")):
            with self.subTest(place=place):
                root = self.folder / f"legacy-{number}"
                self.write(root, f"{place}/plugin.json", '{"name": "old"}')
                self.add_agent(root, "agents/normal")
                run = self.run_probe(root, "--agent", "normal", "--json")
                self.assertEqual((run.status, run.report["agents"]), (0, ["old:normal"]))

    def test_a_project_that_is_also_a_plugin_for_another_tool_stays_a_project(self) -> None:
        self.write(self.project, ".claude-plugin/plugin.json", '{"name": "for-claude"}')
        run = self.run_probe(self.project, "--agent", "helper", "--json")
        self.assertEqual((run.status, run.report["mode"]), (0, "repository"))

    def test_what_cannot_be_probed_ends_with_exit_status_2(self) -> None:
        (self.folder / "neither").mkdir()
        run = self.run_probe(self.folder / "neither")
        self.assertEqual((run.status, run.output), (2, ""))
        self.assertIn("plugin.json", run.errors)
        run = self.run_probe(self.plugin, "--copilot", "no-such-copilot")
        self.assertEqual((run.status, run.output), (2, ""))
        self.assertIn("no-such-copilot", run.errors)

    def test_a_call_that_takes_too_long_fails_the_probe(self) -> None:
        run = self.run_probe(self.plugin, "--agent", "normal", "--timeout", "1", "--json", cli="hangs")
        self.assertEqual(run.status, 1)
        self.assertEqual(list(run.report["checks"]), ["timeout"])  # it does not say that the agent is missing

    def test_a_proxy_does_not_hide_the_local_model(self) -> None:
        dead = "http://127.0.0.1:9"
        for others in ("", "example.com"):
            with self.subTest(no_proxy=others):
                run = self.run_probe(self.plugin, "--agent", "normal", http_proxy=dead, HTTP_PROXY=dead,
                                     no_proxy=others, NO_PROXY=others)
                self.assertEqual(run.status, 0)

    def test_shows_what_the_cli_says_when_no_request_arrives(self) -> None:
        run = self.run_probe(self.plugin, "--agent", "normal", cli="finds no model")
        self.assertEqual(run.status, 1)
        self.assertIn("Could not connect to local model provider", run.output)

    def test_works_where_the_console_knows_only_ascii(self) -> None:
        self.write(self.plugin, "skills/wr\u00f6ng/SKILL.md", SkillTests.BROKEN)
        environment = {**os.environ, "LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0",
                       "FAKE_CLI_CALLS": str(self.calls_file)}
        environment.pop("PYTHONIOENCODING", None)
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), str(self.plugin), "--copilot", str(self.cli)],
                              env=environment, capture_output=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (1, b""))
        self.assertIn(b"skill_load_failures", done.stdout)


class ReportTests(ProbeCase):
    def test_reports_what_the_agent_gets(self) -> None:
        report = self.run_probe(self.plugin, "--agent", "normal", "--json").report
        self.assertEqual(report["agent_tools"], ["view", "task"])
        self.assertEqual(report["skills_offered_to_agent"], ["shown"])
        self.assertEqual(report["agent_exit_status"], 0)  # the CLI got the answer as a stream, as it asked
        self.assertEqual(report["copilot_version"], "GitHub Copilot CLI 9.9.9.")

    def test_text_for_people(self) -> None:
        self.write(self.plugin, "skills/wrong/SKILL.md", SkillTests.BROKEN)
        lines = self.run_probe(self.plugin, "--agent", "normal").output.splitlines()
        self.assertEqual(lines[:-1], [
            "Copilot CLI: GitHub Copilot CLI 9.9.9.",
            f"Plugin: demo ({self.plugin})",
            "Agents discovered: demo:normal",
            "  (this CLI version lists only agents offered to the model; check others with --agent)",
            "Plugin skills discovered (1): shown",
            "Agent demo:normal:",
            "  tools sent to the model: view, task",
            "  instructions in system prompt: True",
            "  skills offered: 1",
        ])
        self.assertIn("CHECK skill_load_failures: ", lines[-1])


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


    def test_your_proxy_exceptions_stay(self) -> None:
        for name in ("NO_PROXY", "no_proxy"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "example.com"}, clear=True):
                env = probe.isolated_env(Path("home"), 1234)
                self.assertEqual((env["NO_PROXY"], env["no_proxy"]), ("example.com,127.0.0.1",) * 2)


class AgentDiscoveryTests(ProbeCase):
    def test_unreadable_plugin_json_is_reported_with_exit_status_2(self) -> None:
        manifests = {"invalid JSON": b"{nope", "no name": b'{"version": "1.0.0"}'}
        for label, content in manifests.items():
            with self.subTest(manifest=label):
                (self.plugin / "plugin.json").write_bytes(content)
                run = self.run_probe(self.plugin)
                self.assertEqual(run.status, 2)
                self.assertIn("cannot read plugin.json", run.errors)

    def test_plugin_json_with_a_byte_order_mark_is_probed(self) -> None:
        # Copilot CLI 1.0.107 and later load such a plugin; what an older one leaves out, the checks report.
        manifest = self.plugin / "plugin.json"
        manifest.write_bytes(b"\xef\xbb\xbf" + manifest.read_bytes())
        run = self.run_probe(self.plugin, "--json")
        self.assertEqual((run.status, run.report["plugin"]), (0, "demo"), run.errors)

    def test_another_copilot_gets_a_cache_folder_of_its_own(self) -> None:
        # A version that lands in the real cache is what the user's own `copilot` command starts from then on.
        other = self.folder / "other" / "copilot"
        other.parent.mkdir()
        shutil.copy2(self.cli, other)

        def caches(copilot: Path, **env: str) -> List[Optional[str]]:
            before = len(self.calls())
            run = self.run_probe(self.plugin, "--copilot", str(copilot), PATH=str(self.folder), **env)
            self.assertEqual(run.status, 0, run.errors)
            return sorted({call["settings"].get("COPILOT_CACHE_HOME") for call in self.calls()[before:]}, key=str)

        with mock.patch.dict(os.environ):
            os.environ.pop("COPILOT_CACHE_HOME", None)
            self.assertEqual(caches(self.cli), [None])  # the installed one keeps the cache it already uses
            self.assertEqual(caches(other, COPILOT_CACHE_HOME="mine"), ["mine"])
            (temporary,) = caches(other)
            self.assertIsNotNone(temporary)
            self.assertFalse(Path(temporary).exists(), "the probe left its cache folder behind")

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
