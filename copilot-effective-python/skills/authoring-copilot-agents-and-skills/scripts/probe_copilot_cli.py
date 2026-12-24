#!/usr/bin/env python3
"""Show what Copilot CLI loads from a plugin or a project, without using model quota.

Runs the locally installed `copilot` with a throwaway COPILOT_HOME, offline mode
(COPILOT_OFFLINE=true), and a local stand-in for the model
(COPILOT_PROVIDER_BASE_URL) that records the request the CLI would send to a
model. It reports the agents and skills the CLI discovers and, for one agent,
the tools it receives and whether its instructions reached the system prompt.
Copilot CLI 1.0.124 no longer prints its full agent list; there the report has
the agents offered to the model, plus the one named with --agent.
Your real ~/.copilot configuration and installed plugins are not touched.

This is not a sandbox: Copilot CLI starts the hooks and MCP servers that a plugin
or the probed agent defines, under your account, and connects to remote servers.
Where the probe finds such definitions, it names the files and stops. Read them,
and add --run-programs only if you trust what they start.

Usage:
    python3 probe_copilot_cli.py PLUGIN_OR_REPO_DIR [--agent NAME] [--run-programs]
                                 [--json] [--copilot PATH] [--timeout SECONDS]

A directory with plugin.json is loaded with --plugin-dir (agents are named
<plugin>:<id>); otherwise the directory is used as the project, so its
.github/agents and .github/skills are discovered (agents are named <id>).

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
from typing import Any, Dict, List, NamedTuple, Optional, Type

MODEL = "gpt-4.1"
REPLY = "PROBE-OK"
PROJECT_DIRS = (".github/agents", ".github/skills", ".agents/skills", ".claude/skills")
# Files in which a plugin defines hooks or MCP servers. Which of them count depends on the plugin's format.
PROGRAM_FILES = ("com.github.copilot/hooks/hooks.json", "hooks.json", "hooks/hooks.json",
                 "mcp.json", ".mcp.json", ".github/mcp.json")
PROGRAM_FIELDS = re.compile(r"""(^|[{,])\s*["']?(hooks|mcp-servers)["']?\s*:""", re.MULTILINE)  # of an agent
USAGE = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


class Target(NamedTuple):
    """What to probe: the directory, whether it is a project or a plugin, its name, and the CLI to run."""

    root: Path
    repo_mode: bool
    name: str
    exe: str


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
    return subprocess.run(command, env=env, cwd=str(cwd), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout)


def plugin_name(plugin: Path) -> str:
    """Return the name in the plugin's plugin.json."""
    data = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
    return str(data["name"])


def agent_files(target: Target) -> List[Path]:
    """Return the files that may define agents; for a project also those of its parent folders in the repository."""
    if not target.repo_mode:
        return sorted(target.root.rglob("*.md"))
    folders = [target.root, *target.root.parents]
    top = next((number for number, folder in enumerate(folders) if (folder / ".git").exists()), 0)
    return [path for folder in folders[:top + 1] for place in (".github/agents", ".claude/agents")
            for path in sorted((folder / place).rglob("*.md"))]


def _frontmatter(path: Path) -> str:
    """The text between the first two lines with ---, or nothing."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return text[3:].partition("\n---")[0] if text.startswith("---") else ""


def _names(path: Path) -> List[str]:
    """What an agent's file can be called: its ID without subfolders, and its display name."""
    shown = re.search(r"^name:\s*(.+?)\s*$", _frontmatter(path), re.MULTILINE)
    return [re.sub(r"(\.agent)?\.md$", "", path.name)] + ([shown.group(1).strip("\"'")] if shown else [])


def program_files(target: Target, agent: Optional[str]) -> List[Path]:
    """Return the files with hooks or MCP servers that Copilot CLI may start when it loads the target and the agent."""
    found = []
    if not target.repo_mode:  # those of a project need a trusted folder, and the throwaway home trusts none
        found = [target.root / place for place in PROGRAM_FILES if (target.root / place).is_file()]
        manifest = json.loads((target.root / "plugin.json").read_text(encoding="utf-8"))
        if manifest.get("hooks") or manifest.get("mcpServers"):
            found.append(target.root / "plugin.json")
    if agent:
        files = agent_files(target)
        wanted = agent.split(":", 1)[-1]
        chosen = [path for path in files if any(wanted == name or wanted.endswith(f"--{name}") for name in _names(path))]
        found += [path for path in chosen or files if PROGRAM_FIELDS.search(_frontmatter(path))]
    return found


def agent_body_marker(root: Path, agent: str) -> Optional[str]:
    """Return a distinctive line from the agent's instructions, if the file can be found."""
    stem = agent.split(":", 1)[-1]
    for folder in (root / "com.github.copilot" / "agents", root / "agents", root / ".github" / "agents"):
        for path in (folder / f"{stem}.agent.md", folder / f"{stem}.md"):
            marker = _distinctive_line(path) if path.is_file() else None
            if marker:
                return marker
    return None


def _distinctive_line(path: Path) -> Optional[str]:
    """The first body line of the file that is at least 30 characters and not markup, cut to 80 characters."""
    text = path.read_text(encoding="utf-8")
    body = text.split("\n---", 2)[-1] if text.startswith("---") else text
    for line in body.splitlines():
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


def check_skills(session: Session, target: Target, report: Dict[str, Any]) -> bool:
    """Record the skills the CLI lists and those that failed to load; True if one under the root failed."""
    listing = run(session.base + ["skill", "list", "--json"], session.env, session.work, session.timeout)
    try:
        skills = json.loads(listing.stdout)
    except ValueError:
        skills = []
        report["checks"]["skill_list_error"] = (listing.stderr or listing.stdout)[-500:]
    sources = ("project",) if target.repo_mode else ("plugin",)
    report["skills"] = sorted(s.get("name", "") for s in skills
                              if isinstance(s, dict) and s.get("source") in sources)
    failures = skill_load_failures(listing.stdout + listing.stderr)
    if failures:
        report["checks"]["skill_load_failures"] = failures
    return any(str(target.root) in failure for failure in failures)  # a skill under the root did not load


def discover_agents(session: Session, report: Dict[str, Any]) -> None:
    """Record the agents the CLI knows: its own list where it prints one, else those offered to the model."""
    missing = run(session.base + ["--agent", "__probe_missing_agent__", "-p", "probe", "-s"],
                  session.env, session.work, session.timeout)
    match = re.search(r"available:\s*(.*)", missing.stdout + missing.stderr)
    if match:
        report["agents"] = [a.strip() for a in match.group(1).split(",")]
    else:  # Copilot CLI 1.0.124 no longer prints the list; 1.0.108 still did
        run(session.base + ["-p", "probe", "-s"], session.env, session.work, session.timeout)
        report["agents"] = delegable_agents(session.store)
    report["agent_list_complete"] = match is not None


def record_agent_request(request: Dict[str, Any], root: Path, agent: str, report: Dict[str, Any]) -> bool:
    """Record the tools, instructions, and skills in the agent's request; True if its instructions are missing."""
    tools = []
    for tool in request.get("tools", []):
        fn = tool.get("function", tool) if isinstance(tool, dict) else {}
        tools.append(fn.get("name", "?"))
    report["agent_tools"] = tools
    prompt = system_text(request)
    marker = agent_body_marker(root, agent)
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
    if not requests:
        report["checks"]["agent_request_captured"] = False
        report["agent_output"] = (result.stdout + result.stderr)[-800:]
        return True
    if agent not in report["agents"]:
        report["agents"].append(agent)  # the CLI runs only agents it discovered
    request = next((r for r in requests if r.get("tools")), requests[0])
    return record_agent_request(request, target.root, agent, report)


def run_checks(session: Session, target: Target, agent: Optional[str], report: Dict[str, Any]) -> bool:
    """Ask the CLI for its version, skills, and agents, then probe one agent; True if a check failed."""
    version = run([target.exe, "--version"], session.env, session.work, 60).stdout.strip().splitlines()
    report["copilot_version"] = version[0] if version else "unknown"
    failed = check_skills(session, target, report)
    discover_agents(session, report)
    if agent:
        failed = check_agent(session, target, agent, report) or failed
    return failed


def isolated_env(home: Path, port: int) -> Dict[str, str]:
    """This process's environment, offline, with a throwaway COPILOT_HOME and the stub model on port.

    Your own COPILOT_* settings are left out, except the cache folder: with your own model provider in them, the
    CLI would not talk to the stub.
    """
    env = {name: value for name, value in os.environ.items()
           if not name.startswith("COPILOT_") or name == "COPILOT_CACHE_HOME"}
    env.update({
        "COPILOT_HOME": str(home),
        "COPILOT_AUTO_UPDATE": "false",
        "COPILOT_OFFLINE": "true",
        "COPILOT_PROVIDER_BASE_URL": f"http://127.0.0.1:{port}/v1",
        "COPILOT_PROVIDER_API_KEY": "probe",
        "COPILOT_MODEL": MODEL,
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
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = isolated_env(tmp_path / "home", server.server_address[1])
        base = [target.exe, "--no-auto-update"] + ([] if target.repo_mode else ["--plugin-dir", str(target.root)])
        try:
            return run_checks(Session(base, env, work, timeout, store), target, agent, report)
        except subprocess.TimeoutExpired as exc:
            report["checks"]["timeout"] = f"{exc.cmd[-1] if exc.cmd else ''} exceeded {timeout}s"
            return True
        finally:
            server.shutdown()
            server.server_close()


def find_target(directory: Path, copilot: str) -> Optional[Target]:
    """Resolve what to probe; print the reason to stderr and return None when it cannot be probed."""
    root = directory.resolve()
    exe = shutil.which(copilot)
    if exe is None:
        print(f"copilot executable not found: {copilot}", file=sys.stderr)
        return None
    exe = os.path.abspath(exe)  # the CLI runs in another folder, so "./copilot" must not stay relative
    repo_mode = not (root / "plugin.json").is_file()
    if repo_mode and not any((root / sub).is_dir() for sub in PROJECT_DIRS):
        print(f"{root} has neither plugin.json nor .github/agents or a project skills directory", file=sys.stderr)
        return None
    if repo_mode:
        return Target(root, repo_mode, root.name, exe)
    name = _readable_plugin_name(root)
    return None if name is None else Target(root, repo_mode, name, exe)


def _readable_plugin_name(root: Path) -> Optional[str]:
    """The plugin's name, or None after printing why plugin.json cannot be read (a BOM, bad JSON, no name)."""
    try:
        return plugin_name(root)
    except (OSError, ValueError) as exc:
        print(f"cannot read plugin.json: {exc}", file=sys.stderr)
    except (KeyError, TypeError):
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
    if "agent" in report:
        print(f"Agent {report['agent']}:")
        print(f"  tools sent to the model: {', '.join(report.get('agent_tools', [])) or 'none'}")
        print(f"  instructions in system prompt: {report['checks'].get('agent_instructions_in_prompt')}")
        print(f"  skills offered: {len(report.get('skills_offered_to_agent', []))}")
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
    if args.agent and report.get("agent") not in report.get("agents", []):
        report["checks"]["agent_discovered"] = False
        failed = True
    print_report(report, target, args.json)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
