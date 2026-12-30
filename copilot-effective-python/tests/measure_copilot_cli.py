#!/usr/bin/env python3
"""Measure how Copilot CLI treats small fixture plugins, and compare that with what this plugin's guidance says.

The authoring skill's reference marks such statements **observed**. Run this script after a Copilot CLI upgrade.
When a line starts with CHANGED, correct the guidance first, and then the expected value here. The expected values
hold for 1.0.124 and 1.0.129; where these two differ, the version that runs decides (see enforces_format).

Usage:
    python3 tests/measure_copilot_cli.py [--copilot PATH]

The CLI runs offline, with the probe's stub model and a throwaway COPILOT_HOME and cache folder (about 340 MB).
Nothing reaches a model, and your Copilot settings stay as they are. It takes less than a minute.

Standard library only; Python 3.9+. Exit status: 0 when every statement holds, 1 when one changed, 2 when the
CLI is missing.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple, Type

sys.dont_write_bytecode = True  # keep __pycache__ out of the shipped skill folder
PROBE = (Path(__file__).resolve().parents[1] / "skills" / "authoring-copilot-agents-and-skills" / "scripts"
         / "probe_copilot_cli.py")
_spec = importlib.util.spec_from_file_location("probe_for_measuring", PROBE)
probe = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = probe
_spec.loader.exec_module(probe)

SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
TIMEOUT = 240  # seconds for one CLI call
SKILL_BODY = "This sentence stands only in the body of a fixture skill."
USUAL_LINES = (probe.REPLY, "Changes", "Duration", "Tokens", "Resume")  # the stub's answer and the CLI's summary
LOADS, DROPPED = "loads", "does not load"
LENIENT = "loads, but a CLI that enforces the format drops it from an Agent Plugins plugin"
ADDED, REJECTED = "is added", "is rejected"

ALIAS_TOOLS = {  # what each alias grants besides the tools that every agent gets
    "read": "view",
    "edit": "create, edit",
    "search": "glob, grep",
    "Grep": "grep",
    "Glob": "glob",
    "execute": "bash, list_bash, read_bash, stop_bash",
    "agent": "list_agents, read_agent, task, write_agent",
    "web": "none",  # web tools are disabled offline
    "todo": "update_todo",
}
SCHEMA_CASES = (  # the $schema in plugin.json, and what the CLI loads from the plugin
    (SCHEMA, "agent in com.github.copilot/agents, skill"),
    (SCHEMA.replace("1.0.0", "1.1.0"), "agent in com.github.copilot/agents, skill"),
    (SCHEMA.replace("1.0.0", "9.9.9"), "none"),  # an Agent Plugins version that does not exist
    ("https://example.com/plugin.schema.json", "agent in agents, skill"),  # taken as a legacy plugin
)
IGNORED_FIELDS = (  # fields for VS Code or GitHub.com, and three that GitHub's CLI reference spells like this
    "advancedOptions: {}", "agents: [x]", "argument-hint: x", "handoffs: []", "metadata: {a: b}", "target: vscode",
    "models: [x]", "modelPolicy: required", "reasoningEffort: low")
AGENT_CASES = (  # what the agent file has, its frontmatter, and what the CLI does with it
    ("no frontmatter", None, DROPPED),
    ("no description", "name: x", DROPPED),
    ("an empty text as its description", 'description: ""', LOADS),
    ("invalid YAML", "description: Use when: X", DROPPED),
    ("a duplicate key", 'description: "a"\ndescription: "b"', DROPPED),
    ("skills as text", 'description: "x"\nskills: shown', DROPPED),
    ("skills without a value", 'description: "x"\nskills:', DROPPED),
    ("skills as a number", 'description: "x"\nskills: 7', DROPPED),
    ("a number among its skills", 'description: "x"\nskills: ["shown", 7]', DROPPED),
    ("an unknown name in skills", 'description: "x"\nskills: ["absent"]', "loads with a message"),
    ("a skill's name in skills", 'description: "x"\nskills: ["shown"]', "loads with the skill's text"),
    ("an unavailable model", 'description: "x"\nmodel: no-such-model', "loads with a message"),
    ("a model without a value", 'description: "x"\nmodel:', DROPPED),
    ("an unknown model-policy", 'description: "x"\nmodel-policy: x', DROPPED),
    ("infer as text", 'description: "x"\ninfer: x', DROPPED),
    ("hooks and github", 'description: "x"\nhooks: {}\ngithub: {}', LOADS),
    ("hooks as text", 'description: "x"\nhooks: x', DROPPED),
    ("github as text", 'description: "x"\ngithub: x', DROPPED),
    ("a complete entry in mcp-servers",  # the message says that this server does not answer
     'description: "x"\nmcp-servers:\n  api: {command: "true", args: [], tools: ["*"]}', "loads with a message"),
    ("an entry without tools in mcp-servers",
     'description: "x"\nmcp-servers:\n  api: {command: "true", args: []}', DROPPED),
) + tuple((f"the field {field.split(':')[0]}", f'description: "x"\n{field}', "loads with a message")
          for field in IGNORED_FIELDS)
SKILL_CASES = (  # what the skill has, its folder, its name, its other frontmatter, and what the CLI does with it
    ("only the required fields", "plain", "plain", 'description: "x"', LOADS),
    ("license, compatibility and metadata", "optional", "optional",
     'description: "x"\nlicense: MIT\ncompatibility: "x"\nmetadata:\n  a: "b"', LOADS),
    ("a name that differs from its folder", "some-folder", "other-name", 'description: "x"', LENIENT),
    ("a grouping folder around it", "group/grouped", "grouped", 'description: "x"', LENIENT),
    ("another skill's folder around it", "plain/inner", "inner", 'description: "x"', DROPPED),
    ("no description", "untold", "untold", "license: MIT", LENIENT),
    ("an empty text as its description", "hollow", "hollow", 'description: ""', LENIENT),
    ("a description without a value", "valueless", "valueless", "description:", DROPPED),
    ("a number as license", "numbered", "numbered", 'description: "x"\nlicense: 7', LENIENT),
    ("a number in metadata", "counted", "counted", 'description: "x"\nmetadata: {a: 1}', LENIENT),
    ("a list in allowed-tools", "listed", "listed", 'description: "x"\nallowed-tools: [view]', LENIENT),
    ("a compatibility of 501 characters", "wordy", "wordy",
     f'description: "x"\ncompatibility: "{"c" * 501}"', LENIENT),
    ("an empty allowed-tools", "toolless", "toolless", 'description: "x"\nallowed-tools:', DROPPED),
    ("no frontmatter", "bare", "bare", None, DROPPED),
    ("a name of 65 characters", "n" * 65, "n" * 65, 'description: "x"', DROPPED),
    ("a description of 1,025 characters", "long", "long", f'description: "{"d" * 1025}"', DROPPED),
    ("a duplicate key", "twice", "twice", 'description: "a"\ndescription: "b"', DROPPED),
    ("an unquoted colon and space in its description", "colon", "colon", "description: Use when: X", DROPPED),
    ("an unquoted ` at the start of its description", "tick", "tick", "description: `x` starts it", DROPPED),
    ("an unquoted @ at the start of its description", "at", "at", "description: @x starts it", DROPPED),
    ("an unquoted % at the start of its description", "percent", "percent", "description: %x starts it", DROPPED),
    ("an unquoted '- ' at the start of its description", "dash", "dash", "description: - x starts it", DROPPED),
    ("an unquoted [ at the start of its description", "bracket", "bracket", "description: [x starts it", DROPPED),
    ("an unquoted { at the start of its description", "brace", "brace", "description: {x starts it", DROPPED),
)
PROGRAM_PLACES = (  # where a plugin can define hooks and MCP servers; the first pair is for the Agent Plugins format
    ("com.github.copilot/hooks/hooks.json", "mcp.json"), ("hooks.json", ".mcp.json"),
    ("hooks/hooks.json", ".github/mcp.json"))
PLACES = ("marketplace.json", ".plugin/marketplace.json", ".github/plugin/marketplace.json",
          ".claude-plugin/marketplace.json")  # in the order in which the CLI looks
GOOD_ENTRY = {"name": "tools", "source": "./tools"}


class Fact(NamedTuple):
    """One statement about the CLI: what it is about, what the guidance says, and what the CLI did."""

    claim: str
    expected: str
    observed: str


class Lab(NamedTuple):
    """An isolated CLI setup: executable, environment, fixtures folder, working folder, and recorded requests."""

    copilot: str
    env: Dict[str, str]
    work: Path
    cwd: Path
    requests: List[Dict[str, Any]]


class AgentRun(NamedTuple):
    """What happened when an agent was started: its request to the model ({} if it did not load), and the output."""

    request: Dict[str, Any]
    output: str


class SkillList(NamedTuple):
    """The skill list of one prompt: locations of skills with a description, other names, and the CLI's output."""

    described: Dict[str, str]
    by_name: List[str]
    output: str


def write(path: Path, text: str, bom: bool = False) -> None:
    """Write UTF-8 text, with a byte-order mark if asked, and create the folders above it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")


def with_frontmatter(frontmatter: Optional[str], body: str) -> str:
    """Return the Markdown file's text; None leaves the frontmatter out."""
    return f"{body}\n" if frontmatter is None else f"---\n{frontmatter}\n---\n\n{body}\n"


def make_plugin(folder: Path, bom: bool = False, schema: str = SCHEMA) -> Path:
    """Create a plugin named after its folder, by default an Agent Plugins 1.0 one, and return the folder."""
    manifest = {"$schema": schema, "name": folder.name, "version": "1.0.0", "description": "Fixture."}
    write(folder / "plugin.json", json.dumps(manifest), bom)
    return folder


def agent_body(stem: str) -> str:
    """Return the instructions of a fixture agent, by which its request is recognized."""
    return f"These are the instructions of the fixture agent {stem}."


def add_agent(plugin: Path, stem: str, frontmatter: Optional[str],
              folder: str = "com.github.copilot/agents") -> None:
    """Add an agent file to the plugin."""
    write(plugin / folder / f"{stem}.agent.md", with_frontmatter(frontmatter, agent_body(stem)))


def add_skill(skills: Path, name: str, description: str = "Fixture.") -> None:
    """Add a valid skill to a skills folder."""
    write(skills / name / "SKILL.md", with_frontmatter(f'name: {name}\ndescription: "{description}"', SKILL_BODY))


def make_marketplace(folder: Path, place: str = PLACES[2], name: str = "", entry: Optional[Dict[str, Any]] = None,
                     bom: bool = False, **metadata: str) -> Path:
    """Create a folder with the plugin `tools` and a marketplace file that lists one plugin; return the folder."""
    market = {"name": name or folder.name, "owner": {"name": "x"},
              "metadata": {"description": "x", "version": "1.0.0", **metadata},
              "plugins": [{"description": "x", "version": "1.0.0", **(entry or GOOD_ENTRY)}]}
    write(folder / place, json.dumps(market), bom)
    make_plugin(folder / metadata.get("pluginRoot", ".") / "tools")
    return folder


def run_cli(lab: Lab, *args: str) -> subprocess.CompletedProcess:
    """Run the CLI once in the lab's setup."""
    return probe.run([lab.copilot, *args], lab.env, lab.cwd, TIMEOUT)


def enforces_format(lab: Lab) -> bool:
    """True if this CLI enforces the format's rules for skills in an Agent Plugins plugin: 1.0.129 does, 1.0.124 not.

    The limit is an inference: the release notes mention "portable hooks and skills" first for 1.0.128.
    """
    version = re.search(r"(\d+)\.(\d+)\.(\d+)", run_cli(lab, "--version").stdout)
    return version is not None and tuple(int(part) for part in version.groups()) >= (1, 0, 128)


def run_agent(lab: Lab, plugin: Path, stem: str, agent: str = "") -> AgentRun:
    """Start a plugin's agent, by default as <plugin>:<id>, and return what the CLI sent and printed."""
    lab.requests.clear()
    done = run_cli(lab, "--plugin-dir", str(plugin), "--agent", agent or f"{plugin.name}:{stem}",
                   "-p", "Say one word.")
    request = next((r for r in lab.requests if agent_body(stem) in probe.system_text(r)), {})
    return AgentRun(request, done.stdout + done.stderr)


def messages(output: str) -> str:
    """Return what the CLI printed besides the answer and its summary, or "nothing"."""
    lines = (line.strip() for line in output.splitlines())
    return " / ".join(line for line in lines if line and not line.startswith(USUAL_LINES)) or "nothing"


def listing(names: Set[str]) -> str:
    """Return the names in alphabetical order, or "none"."""
    return ", ".join(sorted(names)) or "none"


def tool_names(request: Dict[str, Any]) -> Set[str]:
    """Return the names of the tools that a request offers the model."""
    return {tool.get("function", tool).get("name", "?") for tool in request.get("tools", [])}


def alias_facts(lab: Lab) -> List[Fact]:
    """Measure what each tool alias grants, what every agent gets, and what an agent without `tools` gets."""
    plugin = make_plugin(lab.work / "aliases")
    granted = {}
    for alias in ALIAS_TOOLS:
        add_agent(plugin, alias.lower(), f'description: "x"\ntools: ["{alias}"]')
        granted[alias] = tool_names(run_agent(lab, plugin, alias.lower()).request)
    add_agent(plugin, "omitted", 'description: "x"')
    everything = tool_names(run_agent(lab, plugin, "omitted").request)
    add_agent(plugin, "strict", 'description: "x"\ntools: ["read"]\nstrict-tools-list: true')
    always = set.intersection(*granted.values())
    missing = {"fetch_copilot_cli_documentation"}.union(*granted.values()) - everything
    facts = [Fact(f"alias {alias}", tools, listing(granted[alias] - always))
             for alias, tools in ALIAS_TOOLS.items()]
    return facts + [Fact("tools of every agent", "skill, sql", listing(always)),
                    Fact("tools of an agent with read and strict-tools-list", "skill, sql, view",
                         listing(tool_names(run_agent(lab, plugin, "strict").request))),
                    Fact("agent without a tools field", "gets every tool",
                         f"lacks {listing(missing)}" if missing else "gets every tool")]


def schema_facts(lab: Lab) -> List[Fact]:
    """Measure what loads from a plugin, and which MCP servers count, depending on the $schema."""
    facts, warns = [], enforces_format(lab)
    for number, (schema, expected) in enumerate(SCHEMA_CASES):
        plugin = make_plugin(lab.work / f"schema-{number}", schema=schema)
        loaded = set()
        for folder, stem in (("com.github.copilot/agents", "inside"), ("agents", "in-root")):
            add_agent(plugin, stem, 'description: "x"', folder)
            if run_agent(lab, plugin, stem).request:
                loaded.add(f"agent in {folder}")
        add_skill(plugin / "skills", "shown")
        skills = skill_list(lab, "--plugin-dir", str(plugin))
        if "shown" in skills.described:
            loaded.add("skill")
        said = "a warning" if "unsupported Agent Plugins version" in skills.output else messages(skills.output)
        facts += [Fact(f"loaded from a plugin with $schema {schema}", expected, listing(loaded)),
                  Fact(f"message about a plugin with $schema {schema}",
                       "a warning" if expected == "none" and warns else "nothing", said)]
    plugin = make_plugin(lab.work / "servers")
    for label, schema, expected in (("the same version as", MCP_SCHEMA, "listed"),
                                    ("another version than", MCP_SCHEMA.replace("1.0.0", "1.1.0"), "not listed")):
        servers = {"my-server": {"type": "stdio", "command": "true"}}
        write(plugin / "mcp.json", json.dumps({"$schema": schema, "mcpServers": servers}))
        known = "my-server" in run_cli(lab, "--plugin-dir", str(plugin), "mcp", "list").stdout
        facts.append(Fact(f"server of an mcp.json with {label} plugin.json", expected,
                          "listed" if known else "not listed"))
    return facts


def agent_outcome(lab: Lab, plugin: Path, stem: str, agent: str = "") -> str:
    """Start the agent and say whether it loaded, and whether a skill's text or a message came with it."""
    run = run_agent(lab, plugin, stem, agent)
    if not run.request:
        return DROPPED
    if SKILL_BODY in json.dumps(run.request["messages"]):
        return "loads with the skill's text"
    return LOADS if messages(run.output) == "nothing" else "loads with a message"


def agent_facts(lab: Lab) -> List[Fact]:
    """Measure which agent files load."""
    plugin = make_plugin(lab.work / "agents-fixture")
    add_skill(plugin / "skills", "shown")
    facts = []
    for number, (label, frontmatter, expected) in enumerate(AGENT_CASES):
        add_agent(plugin, f"case-{number}", frontmatter)
        facts.append(Fact(f"agent with {label}", expected, agent_outcome(lab, plugin, f"case-{number}")))
    unselected = run_cli(lab, "--plugin-dir", str(plugin), "-p", "Say one word.")
    add_agent(plugin, "valid", 'description: "x"')
    add_agent(plugin, "in-root", 'description: "x"', folder="agents")
    marked = make_plugin(lab.work / "marked", bom=True)
    add_agent(marked, "valid", 'description: "x"')
    return facts + [
        Fact("message about agents that do not load", "nothing", messages(unselected.stdout + unselected.stderr)),
        Fact("agent selected without its plugin's name", DROPPED, agent_outcome(lab, plugin, "valid", "valid")),
        Fact("agent in a root agents/ folder", DROPPED, agent_outcome(lab, plugin, "in-root")),
        Fact("agent of a plugin.json with a byte-order mark", LOADS, agent_outcome(lab, marked, "valid")),
    ]


def name_facts(lab: Lab) -> List[Fact]:
    """Measure which names start an agent, and which skill counts when several have the same name."""
    project, first, second = lab.work / "names-project", lab.work / "first", lab.work / "second"
    here = lab._replace(cwd=project)
    add_agent(project, "of-project", 'name: Shown Name\ndescription: "x"', folder=".github/agents")
    add_agent(project, "in-subfolder", 'description: "x"', folder=".github/agents/team")
    for plugin in (first, second):
        add_skill(make_plugin(plugin) / "skills", "search")
    add_agent(first, "of-plugin", 'name: Other Name\ndescription: "x"')
    add_agent(first, "in-subfolder", 'description: "x"', folder="com.github.copilot/agents/team")
    plain = with_frontmatter('description: "x"', agent_body("plain"))
    write(project / ".github" / "agents" / "plain.md", plain)
    write(first / "com.github.copilot" / "agents" / "plain.md", plain)

    def sharing() -> str:
        shown = skill_list(here, "--plugin-dir", str(first), "--plugin-dir", str(second))
        return listing({name for name in [*shown.described, *shown.by_name] if name.split(":")[-1] == "search"})

    of_plugins = sharing()
    add_skill(project / ".github" / "skills", "search")
    return [
        Fact("agent of a project started by its display name", LOADS,
             agent_outcome(here, first, "of-project", "Shown Name")),
        Fact("agent of a plugin started by its display name", DROPPED,
             agent_outcome(here, first, "of-plugin", "first:Other Name")),
        Fact("agent in a project's subfolder team, started as team--in-subfolder", LOADS,
             agent_outcome(here, first, "in-subfolder", "team--in-subfolder")),
        Fact("agent in a plugin's subfolder team, started as first:team--in-subfolder", DROPPED,
             agent_outcome(here, first, "in-subfolder", "first:team--in-subfolder")),
        Fact("agent of a project in a plain .md file", LOADS, agent_outcome(here, first, "plain", "plain")),
        Fact("agent of a plugin in a plain .md file", LOADS, agent_outcome(here, first, "plain", "first:plain")),
        Fact("a skill name that two plugins share", "first:search, second:search", of_plugins),
        Fact("the same name when the project has it too", "search", sharing()),
    ]


def hook_facts(lab: Lab) -> List[Fact]:
    """Measure when the hooks in an agent's frontmatter run."""
    project, home, mark = lab.work / "hooks-project", lab.work / "hooks-home", lab.work / "hook-ran"
    here = lab._replace(env=dict(lab.env, COPILOT_HOME=str(home)), cwd=project)
    plugin = make_plugin(lab.work / "hooks-fixture")
    hook = f"""{{type: command, command: 'echo ran > "{mark}"'}}"""
    frontmatter = f'description: "x"\nhooks:\n  SessionStart:\n    - {hook}'
    add_agent(plugin, "hooked", frontmatter)
    add_agent(project, "hooked", frontmatter, folder=".github/agents")

    def outcome(agent: str) -> str:
        if mark.exists():
            mark.unlink()
        run_agent(here, plugin, "hooked", agent)
        return "runs" if mark.exists() else "does not run"

    untrusted = outcome("hooked")
    write(home / "config.json", json.dumps({"trustedFolders": [str(project.resolve())]}))
    return [
        Fact("hook of a plugin's agent", "runs", outcome("hooks-fixture:hooked")),
        Fact("hook of a project's agent in a folder that is not trusted", "does not run", untrusted),
        Fact("hook of a project's agent in a trusted folder", "runs", outcome("hooked")),
    ]


def started(mark: Path) -> str:
    """Say whether the command that leaves this file has run."""
    return "starts" if mark.exists() else "does not start"


def server_facts(lab: Lab) -> List[Fact]:
    """Measure whose MCP servers start when an agent of a project is started: only its own."""
    project, facts = lab.work / "servers-project", []
    for stem in ("chosen", "other"):
        command = json.dumps(["-c", f"echo ran > '{lab.work / stem}'"])
        add_agent(project, stem, f'description: "x"\nmcp-servers:\n  s: {{command: sh, args: {command}, tools: ["*"]}}',
                  folder=".github/agents")
    run_cli(lab._replace(cwd=project), "--agent", "chosen", "-p", "Say one word.")
    for stem, expected in (("chosen", "starts"), ("other", "does not start")):
        facts.append(Fact(f"MCP server of a project's {stem} agent", expected, started(lab.work / stem)))
    return facts


def remote_facts(lab: Lab) -> List[Fact]:
    """Measure whether the CLI contacts an agent's remote MCP server, and what it sends for a variable in a header."""
    tokens: List[Optional[str]] = []

    class Remote(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            """Keep stderr quiet."""

        def do_POST(self) -> None:
            tokens.append(self.headers.get("X-Token"))
            self.send_error(404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Remote)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    plugin = make_plugin(lab.work / "remote-fixture")
    add_agent(plugin, "remote", f'''description: "x"\nmcp-servers:\n  s: {{type: http, tools: ["*"], '''
              f'''url: "http://127.0.0.1:{server.server_address[1]}/", headers: {{X-Token: "$MADE_UP_TOKEN"}}}}''')
    try:
        run_agent(lab._replace(env=dict(lab.env, MADE_UP_TOKEN="from the environment")), plugin, "remote")
    finally:
        server.shutdown()
        server.server_close()
    return [Fact("header with a variable, sent to an agent's remote MCP server", "from the environment",
                 str(tokens[0]) if tokens else "nothing was sent")]


def program_facts(lab: Lab) -> List[Fact]:
    """Measure which hooks and MCP servers of a plugin start with a session, and so during a probe."""
    facts = []
    for kind, schema in (("Agent Plugins", SCHEMA), ("legacy", "https://example.com/plugin.schema.json")):
        for number, places in enumerate(PROGRAM_PLACES):
            plugin = make_plugin(lab.work / f"{kind.split()[0].lower()}-programs-{number}", schema=schema)
            marks = {places[0]: plugin / "hook-ran", places[1]: plugin / "server-ran"}
            hook, server = (f"echo ran > '{mark}'" for mark in marks.values())
            write(plugin / places[0], json.dumps(
                {"version": 1, "hooks": {"sessionStart": [{"type": "command", "bash": hook}]}}))
            servers = {"s": {"type": "stdio", "command": "sh", "args": ["-c", server]}}
            write(plugin / places[1], json.dumps({"$schema": MCP_SCHEMA, "mcpServers": servers}))
            run_cli(lab, "--plugin-dir", str(plugin), "-p", "Say one word.")
            expected = "starts" if (number == 0) == (schema == SCHEMA) else "does not start"
            facts += [Fact(f"program in {place} of {kind} plugins", expected, started(mark))
                      for place, mark in marks.items()]
    return facts + server_facts(lab) + remote_facts(lab)


def skill_place_facts(lab: Lab) -> List[Fact]:
    """Measure where the CLI finds skills outside the project's own folder."""
    top, added, custom = lab.work / "top", lab.work / "added", lab.work / "custom"
    inside = lab._replace(cwd=top / "package")
    inside.cwd.mkdir(parents=True)
    (top / ".git").mkdir()  # parent folders count up to the root of the repository
    add_skill(top / ".github" / "skills", "of-parent")
    add_skill(added / ".github" / "skills", "of-added")
    add_skill(custom, "of-custom")
    with_custom = inside._replace(env=dict(inside.env, COPILOT_SKILLS_DIRS=str(custom)))
    return [
        Fact("skill in a parent folder's .github/skills", "with its description",
             entry(skill_list(inside), "of-parent")),
        Fact("skill in a folder that is added with --add-dir", "with its description",
             entry(skill_list(inside, "--add-dir", str(added)), "of-added")),
        Fact("skill in a folder that COPILOT_SKILLS_DIRS names", "with its description",
             entry(skill_list(with_custom), "of-custom")),
    ]


def calling_handler(requests: List[Dict[str, Any]], calls: List[Tuple[str, Dict[str, str]]]) -> Type[Any]:
    """Return a stub model that calls these tools one after the other before it answers like the probe's stub."""

    class Caller(probe.make_handler(requests)):
        def _stream(self, chunks: List[Dict[str, Any]]) -> None:
            done = sum(message.get("role") == "tool" for message in requests[-1].get("messages", []))
            if done < len(calls) and calls[done][0] in tool_names(requests[-1]):
                name, arguments = calls[done]
                call = {"index": 0, "id": f"call-{done}", "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments)}}
                delta = {"role": "assistant", "content": None, "tool_calls": [call]}
                chunks = [{**chunks[0], "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                          {**chunks[-1], "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}]
            super()._stream(chunks)

    return Caller


def skill_folder_facts(lab: Lab) -> List[Fact]:
    """Measure what the CLI tells the model about a skill's folder, and where the commands of a skill run."""
    plugin = make_plugin(lab.work / "with-script")
    add_skill(plugin / "skills", "scripted")
    write(plugin / "skills" / "scripted" / "scripts" / "tool.py", "")
    add_agent(plugin, "preloading", 'description: "x"\nskills: ["scripted"]')
    folder = str(plugin / "skills" / "scripted")
    preloaded = probe.system_text(run_agent(lab, plugin, "preloading").request)
    requests: List[Dict[str, Any]] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), calling_handler(requests, [
        ("skill", {"skill": "scripted"}), ("bash", {"command": "pwd", "description": "Show the folder"})]))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}/v1"
    try:
        run_cli(lab._replace(env=dict(lab.env, COPILOT_PROVIDER_BASE_URL=address)), "--plugin-dir", str(plugin),
                "--allow-all-tools", "-p", "Say one word.")
    finally:
        server.shutdown()
        server.server_close()
    sent = [str(message.get("content")) for message in (requests[-1]["messages"] if requests else [])]
    ran_in = [text.split("\n")[0] for text in sent if text.startswith((folder, str(lab.cwd)))]
    return [
        Fact("folder and files of a skill that an agent's field skills names", "in the prompt",
             "in the prompt" if folder in preloaded and "tool.py" in preloaded else "not in the prompt"),
        Fact("folder and files of a skill that the model loads", "in the prompt",
             "in the prompt" if any(folder in text and "tool.py" in text for text in sent) else "not in the prompt"),
        Fact("folder in which a command runs after a skill was loaded", "the working folder",
             {str(lab.cwd): "the working folder", folder: "the skill's folder"}.get("".join(ran_in), "unknown")),
    ]


def loaded_skills(lab: Lab, *options: str) -> Dict[str, str]:
    """Return the skills that the CLI loads, with their descriptions."""
    done = run_cli(lab, *options, "skill", "list", "--json")
    try:
        return {skill["name"]: skill["description"] for skill in json.loads(done.stdout)}
    except ValueError:
        return {}  # no readable list: every skill that should load counts as changed


def skill_facts(lab: Lab) -> List[Fact]:
    """Measure which skills load from an Agent Plugins plugin, and from a project where that can differ."""
    plugin, project = make_plugin(lab.work / "skills-fixture"), lab.work / "skills-project"
    for _, folder, name, rest, _ in SKILL_CASES:
        text = with_frontmatter(None if rest is None else f"name: {name}\n{rest}", SKILL_BODY)
        write(plugin / "skills" / folder / "SKILL.md", text)
        write(project / ".github" / "skills" / folder / "SKILL.md", text)
    of_plugin = loaded_skills(lab, "--plugin-dir", str(plugin))
    of_project = loaded_skills(lab._replace(cwd=project))
    of_lenient = DROPPED if enforces_format(lab) else LOADS
    facts = []
    for label, _, name, _, expected in SKILL_CASES:
        facts.append(Fact(f"skill with {label}", of_lenient if expected == LENIENT else expected,
                          LOADS if name in of_plugin else DROPPED))
        if expected == LENIENT:
            facts.append(Fact(f"project's skill with {label}", LOADS, LOADS if name in of_project else DROPPED))
    return facts + [Fact("description that the CLI shows for a project's skill without one", SKILL_BODY,
                         of_project.get("untold", "none"))]


def probe_facts(lab: Lab) -> List[Fact]:
    """Measure what the probe relies on: where plugin.json may be, and how skills that fail to load are named."""
    facts = []
    for number, place in enumerate(probe.MANIFESTS):
        plugin = lab.work / f"manifest-{number}"
        write(plugin / place, json.dumps({"name": plugin.name, "version": "1.0.0", "description": "x"}))
        add_agent(plugin, "valid", 'description: "x"', folder="agents")
        facts.append(Fact(f"legacy plugin with {place}", LOADS, agent_outcome(lab, plugin, "valid")))
    plugin, project = make_plugin(lab.work / "failing-plugin"), lab.work / "failing-project"
    for kind, skill, cwd, options, expected in (
            ("plugin", plugin / "skills" / "bare", lab.cwd, ("--plugin-dir", str(plugin)), "its full path"),
            ("project", project / ".github" / "skills" / "bare", project, (), "a path relative to the project")):
        write(skill / "SKILL.md", SKILL_BODY)
        done = run_cli(lab._replace(cwd=cwd), *options, "skill", "list", "--json")
        named = [failure.partition(": ")[0] for failure in probe.skill_load_failures(done.stdout + done.stderr)]
        looks = {str(skill / "SKILL.md"): "its full path",
                 str((skill / "SKILL.md").relative_to(skill.parents[2])): "a path relative to the project"}
        facts.append(Fact(f"name of a {kind}'s skill that fails to load", expected,
                          looks.get("".join(named), listing(set(named)))))
    return facts


def legacy_facts(lab: Lab) -> List[Fact]:
    """Measure what the fields agents and skills in the plugin.json of a legacy plugin change."""
    plugin = lab.work / "legacy-fields"
    write(plugin / "plugin.json", json.dumps({"name": plugin.name, "version": "1.0.0", "description": "x",
                                              "agents": ["absent", "custom/"], "skills": "custom/"}))
    for folder, stem in (("custom", "named"), ("agents", "usual")):
        add_agent(plugin, stem, 'description: "x"', folder)
    for folder, name in (("custom", "named-skill"), ("skills", "usual-skill")):
        add_skill(plugin / folder, name)
    skills = loaded_skills(lab, "--plugin-dir", str(plugin))
    return [Fact(f"legacy plugin's {kind} in {place}", expected, observed) for kind, place, expected, observed in (
        ("agent", "a folder that plugin.json names", LOADS, agent_outcome(lab, plugin, "named")),
        ("agent", "agents/ when plugin.json names another folder", DROPPED, agent_outcome(lab, plugin, "usual")),
        ("skill", "a folder that plugin.json names", LOADS, LOADS if "named-skill" in skills else DROPPED),
        ("skill", "skills/ when plugin.json names another folder", DROPPED,
         LOADS if "usual-skill" in skills else DROPPED))]


def settings_facts(lab: Lab) -> List[Fact]:
    """Measure whether a plugin loads that only a repository's .github/copilot/settings.json enables."""
    market = make_marketplace(lab.work / "enabled-market")
    add_agent(market / "tools", "valid", 'description: "x"')
    facts = []
    for number, (place, in_git, trusted, expected) in enumerate((
            ("Git repository that is not trusted", True, False, DROPPED),
            ("trusted Git repository", True, True, LOADS), ("trusted folder without Git", False, True, DROPPED))):
        home, project = lab.work / f"settings-home-{number}", lab.work / f"enabling-project-{number}"
        if in_git:
            write(project / ".git" / "HEAD", "ref: refs/heads/main\n")
            for folder in ("objects", "refs"):
                (project / ".git" / folder).mkdir()
        write(project / ".github" / "copilot" / "settings.json", json.dumps({
            "extraKnownMarketplaces": {market.name: {"source": {"source": "directory", "path": str(market)}}},
            "enabledPlugins": {f"tools@{market.name}": True}}))
        write(home / "config.json", json.dumps({"trustedFolders": [str(project.resolve())] if trusted else []}))
        here = lab._replace(env=dict(lab.env, COPILOT_HOME=str(home)), cwd=project)
        here.requests.clear()
        run_cli(here, "--agent", "tools:valid", "-p", "Say one word.")
        loaded = any(agent_body("valid") in probe.system_text(request) for request in here.requests)
        facts.append(Fact(f"agent of a plugin that .github/copilot/settings.json enables, in a {place}", expected,
                          LOADS if loaded else DROPPED))
    return facts


def adding(lab: Lab, source: str) -> str:
    """Add a marketplace and say whether the CLI accepted it."""
    return ADDED if run_cli(lab, "plugin", "marketplace", "add", source).returncode == 0 else REJECTED


def installing(lab: Lab, marketplace: str) -> str:
    """Install the plugin `tools` from a marketplace and say whether that worked."""
    done = run_cli(lab, "plugin", "install", f"tools@{marketplace}")
    return "installs" if done.returncode == 0 else "does not install"


def place_facts(lab: Lab, root: Path) -> List[Fact]:
    """Measure where the marketplace file may be, and which one counts when there are several."""
    facts = []
    for number, place in enumerate(PLACES):
        folder = make_marketplace(root / f"place-{number}", place)
        for later in PLACES[number + 1:]:
            make_marketplace(folder, later, name="ignored")
        facts.append(Fact(f"marketplace file at {place}, with others at the later places",
                          f"{ADDED}, plugin installs",
                          f"{adding(lab, str(folder))}, plugin {installing(lab, folder.name)}"))
    return facts


def marketplace_facts(lab: Lab) -> List[Fact]:
    """Measure where the marketplace file may be, what it may contain, and what installs."""
    root = lab.work / "markets"
    facts = place_facts(lab, root)
    make_marketplace(root / "relative")
    facts.append(Fact("marketplace given as ./name", ADDED, adding(lab._replace(cwd=root), "./relative")))
    rejected = {
        "only in the plugin's folder": make_marketplace(root / "inside", f"tools/{PLACES[2]}"),
        "with a byte-order mark": make_marketplace(root / "marked", bom=True),
        "with an underscore in its name": make_marketplace(root / "name", name="my_market"),
        "with an underscore in a plugin's name":
            make_marketplace(root / "entry", entry=dict(GOOD_ENTRY, name="my_tools")),
        "with an entry without source": make_marketplace(root / "sourceless", entry={"name": "tools"}),
        "with a number as an entry's version": make_marketplace(root / "typed", entry=dict(GOOD_ENTRY, version=1)),
        "without an owner": make_marketplace(root / "ownerless"),
    }
    market = json.loads((root / "ownerless" / PLACES[2]).read_text(encoding="utf-8"))
    del market["owner"]
    write(root / "ownerless" / PLACES[2], json.dumps(market))
    facts += [Fact(f"marketplace file {label}", REJECTED, adding(lab, str(folder)))
              for label, folder in rejected.items()]
    return facts + source_facts(lab, root)


def source_facts(lab: Lab, root: Path) -> List[Fact]:
    """Measure where an entry's source may point."""
    make_plugin(root / "tools")
    facts = []
    nested = {"pluginRoot": "./nested"}
    for name, label, source, metadata, expected in (
            ("absent", "whose source folder is missing", "./nowhere", {}, "does not install"),
            ("outside", "whose source is outside the marketplace", "../tools", {}, "does not install"),
            ("rooted", "whose source starts at metadata.pluginRoot", "./tools", nested, "installs")):
        adding(lab, str(make_marketplace(root / name, entry=dict(GOOD_ENTRY, source=source), **metadata)))
        facts.append(Fact(f"plugin {label}", expected, installing(lab, name)))
    return facts


def skill_list(lab: Lab, *options: str) -> SkillList:
    """Start a session and return the skill list in its prompt."""
    lab.requests.clear()
    done = run_cli(lab, "-p", "Say one word.", *options)
    text = max((probe.system_text(request) for request in lab.requests), key=len, default="")
    described = re.findall(r"<name>([^<]+)</name>\s*<description>.*?</description>\s*<location>([^<]+)</location>",
                           text, re.DOTALL)
    by_name = re.search(r"\(invoke by name\): ([^\n]*)", text)
    return SkillList(dict(described), by_name.group(1).split(", ") if by_name else [], done.stdout + done.stderr)


def order(skills: SkillList) -> str:
    """Return the locations in the order in which the list shows them."""
    return ", ".join(dict.fromkeys(skills.described.values()))


def entry(skills: SkillList, name: str) -> str:
    """Say how a skill appears in the list."""
    if name in skills.described:
        return "with its description"
    return "by name only" if name in skills.by_name else "not at all"


def skill_list_facts(lab: Lab) -> List[Fact]:
    """Measure the order of the prompt's skill list, and what is left out when there are many skills."""
    home, project, market = (lab.work / name for name in ("busy-home", "busy-project", "busy-market"))
    busy = lab._replace(env=dict(lab.env, COPILOT_HOME=str(home)), cwd=project)
    make_marketplace(market)
    for skills, names in ((project / ".github" / "skills", ("of-project", "project-and-plugin")),
                          (home / "skills", ("of-user", "user-and-plugin")),
                          (market / "tools" / "skills", ("of-plugin", "project-and-plugin", "user-and-plugin"))):
        for name in names:
            add_skill(skills, name)
    tried = skill_list(busy, "--plugin-dir", str(market / "tools"))
    adding(busy, str(market))
    installing(busy, "busy-market")
    installed = skill_list(busy)
    for number in range(40):
        add_skill(home / "skills", f"other-{number:02}", "Use when working on something else. " * 8)
    crowded = skill_list(busy)
    as_json = skill_list(busy, "--output-format", "json").output
    larger = busy._replace(env=dict(busy.env, SKILL_CHAR_BUDGET="30000"))
    return [
        Fact("order of the skill list", "project, user, plugin, builtin", order(installed)),
        Fact("order of the skill list with --plugin-dir", "project, plugin, user, builtin", order(tried)),
        Fact("skill name that a project and an installed plugin share", "project",
             installed.described.get("project-and-plugin", "not listed")),
        Fact("skill name that a user and an installed plugin share", "user",
             installed.described.get("user-and-plugin", "not listed")),
        Fact("list entry of a plugin skill next to 40 user skills", "by name only", entry(crowded, "of-plugin")),
        Fact("list entry of a plugin skill with SKILL_CHAR_BUDGET=30000", "with its description",
             entry(skill_list(larger), "of-plugin")),
        Fact("message about skills that share a name", "nothing", messages(installed.output)),
        Fact("message about left-out descriptions with -p", "nothing", messages(crowded.output)),
        Fact("message about left-out descriptions with --output-format json", "skill_budget",
             "skill_budget" if "skill_budget" in as_json else "nothing"),
    ]


def isolated_env(work: Path, port: int = 0) -> Dict[str, str]:
    """Return the probe's offline environment, with the CLI's cache under work too and the default list budget."""
    env = dict(probe.isolated_env(work / "home", port), COPILOT_CACHE_HOME=str(work / "cache"))
    env.pop("SKILL_CHAR_BUDGET", None)
    return env


def measure(copilot: str, work: Path) -> List[Fact]:
    """Run the CLI on fixtures built under work, and return every statement with what was observed."""
    requests: List[Dict[str, Any]] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), probe.make_handler(requests))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    lab = Lab(copilot, isolated_env(work, server.server_address[1]), work, work / "project", requests)
    lab.cwd.mkdir(parents=True)
    try:
        return (alias_facts(lab) + schema_facts(lab) + agent_facts(lab) + name_facts(lab) + hook_facts(lab)
                + program_facts(lab) + probe_facts(lab) + legacy_facts(lab) + settings_facts(lab)
                + skill_facts(lab) + skill_place_facts(lab) + skill_folder_facts(lab) + marketplace_facts(lab)
                + skill_list_facts(lab))
    finally:
        server.shutdown()
        server.server_close()


def report(facts: List[Fact]) -> int:
    """Print one line for each fact and return the exit status: 1 if any changed."""
    changed = 0
    for fact in facts:
        if fact.observed == fact.expected:
            print(f"ok      {fact.claim}: {fact.observed}")
        else:
            changed += 1
            print(f"CHANGED {fact.claim}: expected {fact.expected}; observed {fact.observed}")
    print(f"{len(facts)} statements measured, {changed} changed")
    return 1 if changed else 0


def main(argv: Optional[List[str]] = None) -> int:
    """Measure the CLI named on the command line, print the report, and return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--copilot", default="copilot", help="Copilot CLI to measure (default: copilot)")
    args = parser.parse_args(argv)
    found = shutil.which(args.copilot)
    if found is None:
        print(f"copilot executable not found: {args.copilot}", file=sys.stderr)
        return 2
    copilot = os.path.abspath(found)  # the CLI runs in another folder, so "./copilot" must not stay relative
    with tempfile.TemporaryDirectory(prefix="copilot-measure-") as folder:
        work = Path(folder).resolve()
        print(probe.run([copilot, "--version"], isolated_env(work), work, TIMEOUT).stdout.strip().split("\n")[0])
        return report(measure(copilot, work))


if __name__ == "__main__":
    sys.exit(main())
