#!/usr/bin/env python3
"""Show what Copilot CLI loads from a plugin or a project, without using model quota.

Runs the locally installed `copilot` with a throwaway COPILOT_HOME, offline mode
(COPILOT_OFFLINE=true), and a local stand-in for the model
(COPILOT_PROVIDER_BASE_URL) that records the request the CLI would send to a
model. It reports the agents and skills the CLI discovers and, for one agent,
the tools it receives and whether its instructions reached the system prompt.
Copilot CLI 1.0.124 no longer prints its full agent list; there the report has
the agents offered to the model, plus the one named with --agent.
Your real ~/.copilot configuration and installed plugins are not touched. A CLI
named with --copilot, other than the installed one, also gets a temporary cache
folder (about 340 MB) unless COPILOT_CACHE_HOME is set.

This is not a sandbox: Copilot CLI starts the hooks and MCP servers that a plugin
or the probed agent defines, under your account, and connects to remote servers.
Where the probe finds such definitions, it names the files and stops. Read them,
and add --run-programs only if you trust what they start.

Usage:
    python3 probe_copilot_cli.py PLUGIN_OR_REPO_DIR [--agent NAME] [--run-programs]
                                 [--json] [--copilot PATH] [--timeout SECONDS]

A directory with plugin.json is loaded with --plugin-dir (agents are named
<plugin>:<id>); otherwise the directory is used as the project, so its
.github/agents and .github/skills are discovered (agents are listed by their
display name, or else by <id>; --agent takes both).

Standard library only; Python 3.9+. Exit status: 0 when every requested check
passed, 1 when a check failed, 2 when the CLI or plugin could not be used or the
files define programs and --run-programs is missing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple, Type

MODEL = "gpt-4.1"
REPLY = "PROBE-OK"
PROJECT_AGENTS = (".github/agents", ".claude/agents")
PROJECT_SKILLS = (".github/skills", ".agents/skills", ".claude/skills")
# Where Copilot CLI looks for plugin.json; in the Agent Plugins format it is at the root.
MANIFESTS = ("plugin.json", ".plugin/plugin.json", ".github/plugin/plugin.json", ".claude-plugin/plugin.json")
# Files in which a plugin defines hooks or MCP servers. Which of them count depends on the plugin's format.
PROGRAM_FILES = ("com.github.copilot/hooks/hooks.json", "hooks.json", "hooks/hooks.json",
                 "mcp.json", ".mcp.json", ".github/mcp.json")
PROGRAM_FIELDS = re.compile(r"""(^|[{,])\s*["']?(hooks|mcp-servers)["']?\s*:""", re.MULTILINE)  # of an agent
USAGE = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


class Target(NamedTuple):
    """What to probe: the directory, its plugin.json and the fields in it (None and {} for a project), and the CLI."""

    root: Path
    manifest: Optional[Path]
    fields: Dict[str, Any]
    exe: str

    @property
    def repo_mode(self) -> bool:
        """Whether the directory is probed as a project."""
        return self.manifest is None

    @property
    def name(self) -> str:
        """The plugin's name, or that of the project's folder."""
        return str(self.fields.get("name", self.root.name))


class Session(NamedTuple):
    """One isolated CLI setup: command prefix, environment, working folder, timeout, and recorded requests."""

    base: List[str]
    env: Dict[str, str]
    work: Path
    timeout: int
    store: List[Dict[str, Any]]


def _completion_chunks(now: int) -> List[Dict[str, Any]]:
    """The streamed reply: one chunk with the text, one that ends the message."""
    return [
        {"id": "probe", "object": "chat.completion.chunk", "created": now, "model": MODEL,
         "choices": [{"index": 0, "delta": {"role": "assistant", "content": REPLY}, "finish_reason": None}]},
        {"id": "probe", "object": "chat.completion.chunk", "created": now, "model": MODEL,
         "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": USAGE},
    ]


def _completion(now: int) -> Dict[str, Any]:
    """The reply to a request that does not ask for a stream."""
    return {"id": "probe", "object": "chat.completion", "created": now, "model": MODEL,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": REPLY}}],
            "usage": USAGE}


class _ModelStub(BaseHTTPRequestHandler):
    """A local OpenAI-compatible endpoint that records each chat request and replies PROBE-OK."""

    store: List[Dict[str, Any]]  # set by make_handler

    def log_message(self, *args: Any) -> None:
        """Keep stderr quiet."""

    def _send(self, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, chunks: List[Dict[str, Any]]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")

    def do_GET(self) -> None:
        """Answer the model-list request with the one probe model."""
        models = {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "probe"}]}
        self._send(json.dumps(models).encode())

    def do_POST(self) -> None:
        """Record the chat request and reply, streamed when the request asks for a stream."""
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            request = json.loads(raw)
        except ValueError:
            request = {}
        self.store.append(request)
        now = int(time.time())
        if request.get("stream"):
            self._stream(_completion_chunks(now))
        else:
            self._send(json.dumps(_completion(now)).encode())


def make_handler(store: List[Dict[str, Any]]) -> Type[BaseHTTPRequestHandler]:
    """Return a stub-model request handler class that appends each chat request to store."""
    return type("Handler", (_ModelStub,), {"store": store})


def run(command: List[str], env: Dict[str, str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    """Run a CLI command without input and return its result; raises TimeoutExpired after timeout seconds."""
    return subprocess.run(command, env=env, cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def agent_folders(target: Target) -> List[Path]:
    """Return the folders that may hold the agents, the likeliest first; a project inherits those of its parents."""
    if not target.repo_mode:
        return [target.root / "com.github.copilot" / "agents", target.root / "agents", target.root]
    folders = [target.root, *target.root.parents]
    top = next((number for number, folder in enumerate(folders) if (folder / ".git").exists()), 0)
    return [folder / place for folder in folders[:top + 1] for place in PROJECT_AGENTS]


def _split(path: Path) -> Tuple[str, str]:
    """The frontmatter of a Markdown file, empty if it has none, and the text below it."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.startswith("---"):
        return "", text
    frontmatter, _, body = text[3:].partition("\n---")
    return frontmatter, body


def _display_name(path: Path) -> Optional[str]:
    """The `name` in the frontmatter of an agent's file."""
    shown = re.search(r"^name:\s*(.+?)\s*$", _split(path)[0], re.MULTILINE)
    return shown.group(1).strip("\"'") if shown else None


def find_agent(target: Target, agent: str) -> Optional[Path]:
    """Return the file of an agent, given its ID (a subfolder counts as `folder--`) or its display name."""
    wanted = agent.split(":", 1)[-1]
    for folder in agent_folders(target):
        for path in sorted(folder.rglob("*.md")):
            stem = re.sub(r"(\.agent)?\.md$", "", path.name)
            if wanted in (stem, _display_name(path)) or wanted.endswith(f"--{stem}"):
                return path
    return None


def program_files(target: Target, agent: Optional[str]) -> List[Path]:
    """Return the files with hooks or MCP servers that Copilot CLI may start when it loads the target and the agent."""
    found = []
    if target.manifest:  # those of a project need a trusted folder, and the throwaway home trusts none
        found = [target.root / place for place in PROGRAM_FILES if (target.root / place).is_file()]
        if target.fields.get("hooks") or target.fields.get("mcpServers"):
            found.append(target.manifest)
    if agent:
        chosen = find_agent(target, agent)
        files = [chosen] if chosen else [p for folder in agent_folders(target) for p in sorted(folder.rglob("*.md"))]
        found += [path for path in dict.fromkeys(files) if PROGRAM_FIELDS.search(_split(path)[0])]
    return found


def _distinctive_line(path: Path) -> Optional[str]:
    """The first body line of the file that is at least 30 characters and not markup, cut to 80 characters."""
    for line in _split(path)[1].splitlines():
        line = line.strip()
        if len(line) >= 30 and not line.startswith(("#", "-", "|", "`", "*")):
            return line[:80]
    return None


def system_text(request: Dict[str, Any]) -> str:
    """Return the text of the request's system and developer messages, joined with newlines."""
    parts = []
    for message in request.get("messages", []):
        if message.get("role") in ("system", "developer"):
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
            parts.append(str(content))
    return "\n".join(parts)


def delegable_agents(requests: List[Dict[str, Any]]) -> List[str]:
    """Return the custom agents Copilot offers the model, read from its `task` tool.

    Agents with `disable-model-invocation: true` are not among them.
    """
    for request in requests:
        for tool in request.get("tools", []):
            function = tool.get("function", tool)
            if function.get("name") == "task":
                custom = function.get("description", "").partition("User-provided custom agents:")[2]
                return re.findall(r"^- \*\*([^*]+)\*\*:", custom, re.MULTILINE)
    return []


def skill_load_failures(output: str) -> List[str]:
    """Return the bullet lines the CLI prints after "failed to load", without their bullets."""
    tail = output.split("failed to load", 1)[1] if "failed to load" in output else ""
    return [line.strip().lstrip("•").strip() for line in tail.splitlines() if line.strip().startswith("•")]


def _is_own(failure: str, target: Target) -> bool:
    """Whether a skill that failed to load is the target's: the CLI prints relative paths for a project's own skills."""
    return str(target.root) in failure or (target.repo_mode and not os.path.isabs(failure))


def check_skills(session: Session, target: Target, report: Dict[str, Any]) -> bool:
    """Record the skills the CLI lists, its warnings, and what failed to load; True if the target has a problem."""
    checks = report["checks"]
    listing = run(session.base + ["skill", "list", "--json"], session.env, session.work, session.timeout)
    try:
        skills = json.loads(listing.stdout)
    except ValueError:
        skills = []
        checks["skill_list_error"] = (listing.stderr or listing.stdout)[-500:]
    source = "project" if target.repo_mode else "plugin"
    report["skills"] = sorted(s.get("name", "") for s in skills if isinstance(s, dict) and s.get("source") == source)
    lines = [line.strip() for line in (listing.stdout + listing.stderr).splitlines()]
    warnings = [line for line in lines if line.startswith("Warning:")]  # 1.0.129 says there why it rejects a plugin
    if warnings:
        checks["cli_warnings"] = warnings
    failures = skill_load_failures(listing.stdout + listing.stderr)
    if failures:
        checks["skill_load_failures"] = failures
    return "skill_list_error" in checks or any(_is_own(failure, target) for failure in failures)


def _files(root: Path, folders: Iterable[str], pattern: str) -> List[Path]:
    """The files in these folders below root that match the pattern."""
    return [path for folder in folders for path in (root / folder).glob(pattern)]


def _is_offered(path: Path) -> bool:
    """Whether the CLI offers this agent to the model, which is how the probe sees agents without --agent."""
    return not re.search(r"^(disable-model-invocation:\s*true|infer:\s*false)", _split(path)[0], re.MULTILINE)


def check_loaded(target: Target, report: Dict[str, Any]) -> bool:
    """Record whether the CLI lists no agent or no skill although the target has some; True if so."""
    if target.repo_mode:
        agents, skills = PROJECT_AGENTS, PROJECT_SKILLS
    else:  # the format decides about the folder for agents
        agents, skills = ("com.github.copilot/agents" if "$schema" in target.fields else "agents",), ("skills",)
    missing = []
    if not report["agents"] and any(map(_is_offered, _files(target.root, agents, "*.agent.md"))):
        missing.append("agents")
    if not report["skills"] and _files(target.root, skills, "*/SKILL.md"):
        missing.append("skills")
    if missing:
        report["checks"]["nothing_loaded"] = f"Copilot CLI lists none of the folder's {' and '.join(missing)}"
    return bool(missing)


def discover_agents(session: Session, report: Dict[str, Any]) -> None:
    """Record the agents the CLI knows: its own list where it prints one, else those offered to the model."""
    missing = run(session.base + ["--agent", "__probe_missing_agent__", "-p", "probe", "-s"],
                  session.env, session.work, session.timeout)
    match = re.search(r"available:\s*(.*)", missing.stdout + missing.stderr)
    if match:
        report["agents"] = [a.strip() for a in match.group(1).split(",") if a.strip()]
    else:  # Copilot CLI 1.0.124 no longer prints the list; 1.0.108 still did
        run(session.base + ["-p", "probe", "-s"], session.env, session.work, session.timeout)
        report["agents"] = delegable_agents(session.store)
    report["agent_list_complete"] = match is not None


def record_agent_request(request: Dict[str, Any], path: Optional[Path], report: Dict[str, Any]) -> bool:
    """Record the tools, instructions, and skills in the agent's request; True if its instructions are missing."""
    tools = []
    for tool in request.get("tools", []):
        fn = tool.get("function", tool) if isinstance(tool, dict) else {}
        tools.append(fn.get("name", "?"))
    report["agent_tools"] = tools
    prompt = system_text(request)
    marker = _distinctive_line(path) if path else None
    included = bool(marker) and " ".join(marker.split()) in " ".join(prompt.split())
    report["checks"]["agent_request_captured"] = True
    report["checks"]["agent_instructions_in_prompt"] = included if marker else None
    report["skills_offered_to_agent"] = re.findall(r"<name>([^<]+)</name>", prompt)
    return bool(marker) and not included


def check_agent(session: Session, target: Target, requested: str, report: Dict[str, Any]) -> bool:
    """Run one agent against the stub model and record what the CLI sent; True if a check failed."""
    agent = requested if ":" in requested or target.repo_mode else f"{target.name}:{requested}"
    report["agent"] = agent
    session.store.clear()
    result = run(session.base + ["--agent", agent, "-p", "Reply with one word.", "-s"],
                 session.env, session.work, session.timeout)
    report["agent_exit_status"] = result.returncode
    requests = [r for r in session.store if isinstance(r, dict) and r.get("messages")]
    path = find_agent(target, agent)
    listed = agent in report["agents"] or (path is not None and _display_name(path) in report["agents"])
    if not requests:
        report["checks"]["agent_request_captured"] = False
        if not listed:
            report["checks"]["agent_discovered"] = False
        report["agent_output"] = (result.stdout + result.stderr).strip()[-800:]
        return True
    if not listed:
        report["agents"].append(agent)  # the CLI runs only agents it discovered
    request = next((r for r in requests if r.get("tools")), requests[0])
    return record_agent_request(request, path, report)


def run_checks(session: Session, target: Target, agent: Optional[str], report: Dict[str, Any]) -> bool:
    """Ask the CLI for its version, skills, and agents, then probe one agent; True if a check failed."""
    version = run([target.exe, "--version"], session.env, session.work, 60).stdout.strip().splitlines()
    report["copilot_version"] = version[0] if version else "unknown"
    failed = check_skills(session, target, report)
    discover_agents(session, report)
    if agent:
        failed = check_agent(session, target, agent, report) or failed
    return check_loaded(target, report) or failed


def isolated_env(home: Path, port: int) -> Dict[str, str]:
    """This process's environment, offline, with a throwaway COPILOT_HOME and the stub model on port.

    Your own COPILOT_* settings are left out, except the cache folder: with your own model provider in them, the
    CLI would not talk to the stub. A proxy would not find the stub either, so it does not apply to 127.0.0.1.
    """
    env = {name: value for name, value in os.environ.items()
           if not name.startswith("COPILOT_") or name == "COPILOT_CACHE_HOME"}
    direct = ",".join(filter(None, (env.get("no_proxy") or env.get("NO_PROXY"), "127.0.0.1")))
    env.update({
        "COPILOT_HOME": str(home),
        "COPILOT_AUTO_UPDATE": "false",
        "COPILOT_OFFLINE": "true",
        "COPILOT_PROVIDER_BASE_URL": f"http://127.0.0.1:{port}/v1",
        "COPILOT_PROVIDER_API_KEY": "probe",
        "COPILOT_MODEL": MODEL,
        "NO_PROXY": direct,
        "no_proxy": direct,
    })
    return env


def run_probe(target: Target, agent: Optional[str], timeout: int, report: Dict[str, Any]) -> bool:
    """Run the checks with a stub model and a COPILOT_HOME removed afterwards; True if a check failed."""
    with tempfile.TemporaryDirectory(prefix="copilot-probe-") as tmp:
        tmp_path = Path(tmp)
        work = target.root if target.repo_mode else tmp_path / "work"
        work.mkdir(exist_ok=True)
        store: List[Dict[str, Any]] = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()  # polls for the shutdown
        env = isolated_env(tmp_path / "home", server.server_address[1])
        if not _is_installed_cli(target.exe):  # its version would become the one that `copilot` starts
            env.setdefault("COPILOT_CACHE_HOME", str(tmp_path / "cache"))
        base = [target.exe, "--no-auto-update"] + ([] if target.repo_mode else ["--plugin-dir", str(target.root)])
        try:
            return run_checks(Session(base, env, work, timeout, store), target, agent, report)
        except subprocess.TimeoutExpired as exc:
            report["checks"]["timeout"] = f"{exc.cmd[-1] if exc.cmd else ''} exceeded {timeout}s"
            return True
        finally:
            server.shutdown()
            server.server_close()


def _is_installed_cli(exe: str) -> bool:
    """Whether exe is the file that the command `copilot` runs."""
    installed = shutil.which("copilot")
    return installed is not None and os.path.realpath(installed) == os.path.realpath(exe)


def find_target(directory: Path, copilot: str) -> Optional[Target]:
    """Resolve what to probe; print the reason to stderr and return None when it cannot be probed."""
    root = directory.resolve()
    exe = shutil.which(copilot)
    if exe is None:
        print(f"copilot executable not found: {copilot}", file=sys.stderr)
        return None
    exe = os.path.abspath(exe)  # the CLI runs in another folder, so "./copilot" must not stay relative
    is_project = any((root / place).is_dir() for place in PROJECT_AGENTS + PROJECT_SKILLS)
    places = MANIFESTS[:1] if is_project else MANIFESTS  # a project can also be a plugin for another tool
    manifest = next((root / place for place in places if (root / place).is_file()), None)
    if manifest is None and not is_project:
        print(f"{root} has neither a plugin.json nor a project's folder for agents or skills", file=sys.stderr)
        return None
    fields = {} if manifest is None else _read_manifest(manifest)
    return None if fields is None else Target(root, manifest, fields, exe)


def _read_manifest(manifest: Path) -> Optional[Dict[str, Any]]:
    """The fields of plugin.json, or None after printing why they cannot be used (bad JSON, no name)."""
    try:
        fields = json.loads(manifest.read_text(encoding="utf-8-sig"))  # Copilot CLI accepts a byte-order mark
    except (OSError, ValueError) as exc:
        print(f"cannot read plugin.json: {exc}", file=sys.stderr)
        return None
    if isinstance(fields, dict) and "name" in fields:
        return fields
    print('cannot read plugin.json: it is not a JSON object with a "name"', file=sys.stderr)
    return None


def print_programs(files: List[Path], root: Path) -> None:
    """Say on stderr which files define programs, and what to do about it."""
    print("Not probed: Copilot CLI may start hooks or MCP servers that these files define, under your account:",
          file=sys.stderr)
    for path in files:
        print(f"  {path.relative_to(root) if root in path.parents else path}", file=sys.stderr)
    print("Read them. If you trust what they start, run the probe again with --run-programs.", file=sys.stderr)


def print_report(report: Dict[str, Any], target: Target, as_json: bool) -> None:
    """Print the report as JSON, or as lines for people with each failed check last."""
    if as_json:
        print(json.dumps(report, indent=2))
        return
    print(f"Copilot CLI: {report.get('copilot_version')}")
    print(f"{report['mode'].title()}: {target.name} ({target.root})")
    print(f"Agents discovered: {', '.join(report.get('agents', [])) or 'none'}")
    if not report.get("agent_list_complete", True):
        print("  (this CLI version lists only agents offered to the model; check others with --agent)")
    print(f"{'Project' if target.repo_mode else 'Plugin'} skills discovered "
          f"({len(report.get('skills', []))}): {', '.join(report.get('skills', [])) or 'none'}")
    if "agent_tools" in report:
        included = report["checks"]["agent_instructions_in_prompt"]
        print(f"Agent {report['agent']}:")
        print(f"  tools sent to the model: {', '.join(report['agent_tools']) or 'none'}")
        print("  instructions in system prompt: "
              f"{'not checked, no line of its file identifies them' if included is None else included}")
        print(f"  skills offered: {len(report['skills_offered_to_agent'])}")
    elif "agent_output" in report:
        print(f"Agent {report['agent']} did not reach the model. Copilot CLI says: "
              f"{report['agent_output'] or 'nothing'}")
    for key, value in report["checks"].items():
        if value not in (True, None):
            print(f"CHECK {key}: {value}")


def main(argv: Optional[List[str]] = None) -> int:
    """Probe the directory named on the command line, print the report, and return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("plugin", type=Path, help="folder of the plugin or project")
    parser.add_argument("--agent", help="agent to probe; the plugin prefix is added when omitted")
    parser.add_argument("--run-programs", action="store_true",
                        help="probe even if the files define hooks or MCP servers, which Copilot CLI then starts")
    parser.add_argument("--copilot", default="copilot", help="copilot executable (default: copilot)")
    parser.add_argument("--timeout", type=int, default=180, help="seconds per CLI call")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    target = find_target(args.plugin, args.copilot)
    if target is None:
        return 2
    programs = [] if args.run_programs else program_files(target, args.agent)
    if programs:
        print_programs(programs, target.root)
        return 2
    report: Dict[str, Any] = {"plugin": None if target.repo_mode else target.name, "root": str(target.root),
                              "mode": "repository" if target.repo_mode else "plugin", "checks": {}}
    failed = run_probe(target, args.agent, args.timeout, report)
    print_report(report, target, args.json)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # names may have characters that the console lacks
    sys.exit(main())
