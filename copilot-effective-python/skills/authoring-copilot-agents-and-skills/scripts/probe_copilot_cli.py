#!/usr/bin/env python3
"""Show what Copilot CLI loads from a plugin, without network access or model quota.

Runs the locally installed `copilot` with an isolated COPILOT_HOME, offline mode
(COPILOT_OFFLINE=true), and a throwaway local OpenAI-compatible endpoint
(COPILOT_PROVIDER_BASE_URL) that records the request the CLI would send to a
model. It reports the agents and skills the CLI discovers and, for one agent,
the tools it receives and whether its instructions reached the system prompt.
Copilot CLI 1.0.124 no longer prints its full agent list; there the report has
the agents offered to the model, plus the one named with --agent.
Your real ~/.copilot configuration and installed plugins are not touched.

Usage:
    python3 probe_copilot_cli.py PLUGIN_OR_REPO_DIR [--agent NAME] [--json] [--copilot PATH]

A directory with plugin.json is loaded with --plugin-dir (agents are named
<plugin>:<id>); otherwise the directory is used as the project, so its
.github/agents and .github/skills are discovered (agents are named <id>).

Standard library only; Python 3.9+. Exit status: 0 when every requested check
passed, 1 when a check failed, 2 when the CLI or plugin could not be used.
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
from typing import Any, Dict, List, Optional

MODEL = "gpt-4.1"
REPLY = "PROBE-OK"


def make_handler(store: List[Dict[str, Any]]):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep stderr quiet
            pass

        def _send(self, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            models = {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "probe"}]}
            self._send(json.dumps(models).encode())

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                request = json.loads(raw)
            except ValueError:
                request = {}
            store.append(request)
            now = int(time.time())
            if request.get("stream"):
                chunks = [
                    {"id": "probe", "object": "chat.completion.chunk", "created": now, "model": MODEL,
                     "choices": [{"index": 0, "delta": {"role": "assistant", "content": REPLY},
                                  "finish_reason": None}]},
                    {"id": "probe", "object": "chat.completion.chunk", "created": now, "model": MODEL,
                     "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
                ]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in chunks:
                    self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                body = {"id": "probe", "object": "chat.completion", "created": now, "model": MODEL,
                        "choices": [{"index": 0, "finish_reason": "stop",
                                     "message": {"role": "assistant", "content": REPLY}}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
                self._send(json.dumps(body).encode())

    return Handler


def run(command: List[str], env: Dict[str, str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(command, env=env, cwd=str(cwd), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout)


def plugin_name(plugin: Path) -> str:
    data = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
    return str(data["name"])


def agent_body_marker(root: Path, agent: str) -> Optional[str]:
    """Return a distinctive line from the agent's instructions, if the file can be found."""
    stem = agent.split(":", 1)[-1]
    for folder in (root / "com.github.copilot" / "agents", root / "agents",
                   root / ".github" / "agents"):
        for name in (f"{stem}.agent.md", f"{stem}.md"):
            path = folder / name
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                body = text.split("\n---", 2)[-1] if text.startswith("---") else text
                for line in body.splitlines():
                    line = line.strip()
                    if len(line) >= 30 and not line.startswith(("#", "-", "|", "`", "*")):
                        return line[:80]
    return None


def system_text(request: Dict[str, Any]) -> str:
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


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("plugin", type=Path, help="plugin root containing plugin.json")
    parser.add_argument("--agent", help="agent to probe; the plugin prefix is added when omitted")
    parser.add_argument("--copilot", default="copilot", help="copilot executable (default: copilot)")
    parser.add_argument("--timeout", type=int, default=180, help="seconds per CLI call")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    plugin = args.plugin.resolve()
    exe = shutil.which(args.copilot)
    if exe is None:
        print(f"copilot executable not found: {args.copilot}", file=sys.stderr)
        return 2
    repo_mode = not (plugin / "plugin.json").is_file()
    if repo_mode and not any((plugin / sub).is_dir() for sub in
                             (".github/agents", ".github/skills", ".agents/skills", ".claude/skills")):
        print(f"{plugin} has neither plugin.json nor .github/agents or a project skills "
              "directory", file=sys.stderr)
        return 2
    name = plugin.name if repo_mode else plugin_name(plugin)
    report: Dict[str, Any] = {"plugin": None if repo_mode else name, "root": str(plugin),
                              "mode": "repository" if repo_mode else "plugin", "checks": {}}
    failed = False

    with tempfile.TemporaryDirectory(prefix="copilot-probe-") as tmp:
        tmp_path = Path(tmp)
        work = plugin if repo_mode else tmp_path / "work"
        work.mkdir(exist_ok=True)
        store: List[Dict[str, Any]] = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(os.environ)
        env.update({
            "COPILOT_HOME": str(tmp_path / "home"),
            "COPILOT_AUTO_UPDATE": "false",
            "COPILOT_OFFLINE": "true",
            "COPILOT_PROVIDER_BASE_URL": f"http://127.0.0.1:{server.server_address[1]}/v1",
            "COPILOT_PROVIDER_API_KEY": "probe",
            "COPILOT_MODEL": MODEL,
        })
        base = [exe, "--no-auto-update"] + ([] if repo_mode else ["--plugin-dir", str(plugin)])
        sources = ("project",) if repo_mode else ("plugin",)
        try:
            version = run([exe, "--version"], env, work, 60).stdout.strip().splitlines()
            report["copilot_version"] = version[0] if version else "unknown"

            listing = run(base + ["skill", "list", "--json"], env, work, args.timeout)
            try:
                skills = json.loads(listing.stdout)
            except ValueError:
                skills = []
                report["checks"]["skill_list_error"] = (listing.stderr or listing.stdout)[-500:]
            report["skills"] = sorted(s.get("name", "") for s in skills
                                      if isinstance(s, dict) and s.get("source") in sources)
            listing_text = listing.stdout + listing.stderr
            tail = listing_text.split("failed to load", 1)[1] if "failed to load" in listing_text else ""
            failures = [line.strip().lstrip("•").strip() for line in tail.splitlines()
                        if line.strip().startswith("•")]
            if failures:
                report["checks"]["skill_load_failures"] = failures
                if any(str(plugin) in failure for failure in failures):
                    failed = True  # a skill under the probed directory did not load

            missing = run(base + ["--agent", "__probe_missing_agent__", "-p", "probe", "-s"],
                          env, work, args.timeout)
            match = re.search(r"available:\s*(.*)", missing.stdout + missing.stderr)
            if match:
                report["agents"] = [a.strip() for a in match.group(1).split(",")]
            else:  # Copilot CLI 1.0.124 no longer prints the list; 1.0.108 still did
                run(base + ["-p", "probe", "-s"], env, work, args.timeout)
                report["agents"] = delegable_agents(store)
            report["agent_list_complete"] = match is not None

            if args.agent:
                agent = args.agent if ":" in args.agent or repo_mode else f"{name}:{args.agent}"
                report["agent"] = agent
                store.clear()
                result = run(base + ["--agent", agent, "-p", "Reply with one word.", "-s"],
                             env, work, args.timeout)
                report["agent_exit_status"] = result.returncode
                requests = [r for r in store if isinstance(r, dict) and r.get("messages")]
                if not requests:
                    failed = True
                    report["checks"]["agent_request_captured"] = False
                    report["agent_output"] = (result.stdout + result.stderr)[-800:]
                else:
                    if agent not in report["agents"]:
                        report["agents"].append(agent)  # the CLI runs only agents it discovered
                    request = next((r for r in requests if r.get("tools")), requests[0])
                    tools = []
                    for tool in request.get("tools", []):
                        fn = tool.get("function", tool) if isinstance(tool, dict) else {}
                        tools.append(fn.get("name", "?"))
                    report["agent_tools"] = tools
                    prompt = system_text(request)
                    marker = agent_body_marker(plugin, agent)
                    included = bool(marker) and " ".join(marker.split()) in " ".join(prompt.split())
                    report["checks"]["agent_request_captured"] = True
                    report["checks"]["agent_instructions_in_prompt"] = included if marker else None
                    report["skills_offered_to_agent"] = re.findall(r"<name>([^<]+)</name>", prompt)
                    if marker and not included:
                        failed = True
        except subprocess.TimeoutExpired as exc:
            report["checks"]["timeout"] = f"{exc.cmd[-1] if exc.cmd else ''} exceeded {args.timeout}s"
            failed = True
        finally:
            server.shutdown()
            server.server_close()

    if args.agent and report.get("agent") not in report.get("agents", []):
        report["checks"]["agent_discovered"] = False
        failed = True
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Copilot CLI: {report.get('copilot_version')}")
        print(f"{report['mode'].title()}: {name} ({plugin})")
        print(f"Agents discovered: {', '.join(report.get('agents', [])) or 'none'}")
        if not report.get("agent_list_complete", True):
            print("  (this CLI version lists only agents offered to the model; check others with --agent)")
        print(f"{'Project' if repo_mode else 'Plugin'} skills discovered "
              f"({len(report.get('skills', []))}): {', '.join(report.get('skills', [])) or 'none'}")
        if "agent" in report:
            print(f"Agent {report['agent']}:")
            print(f"  tools sent to the model: {', '.join(report.get('agent_tools', [])) or 'none'}")
            print(f"  instructions in system prompt: {report['checks'].get('agent_instructions_in_prompt')}")
            print(f"  skills offered: {len(report.get('skills_offered_to_agent', []))}")
        for key, value in report["checks"].items():
            if value not in (True, None):
                print(f"CHECK {key}: {value}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
