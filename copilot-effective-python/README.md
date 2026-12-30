# Effective Python: GitHub Copilot plugin

A GitHub Copilot plugin with three parts:

- **Fourteen chapter skills.** One for each chapter of Brett Slatkin's *Effective Python*, third edition, covering Items 1-125 as original, practical development instructions. They were written from the ebook, and its text is not bundled here.
- **A custom agent, `copilot-agent-skill-author`.** It writes, packages, and reviews in-house Copilot agents and skills.
- **The agent's companion skill, `authoring-copilot-agents-and-skills`.** It holds the agent's rules, a reference, a validator, and a probe that shows what Copilot CLI loads.

Each skill works on its own. The collection is written in English, and it adapts advice to the target project's supported Python versions rather than assuming the newest interpreter.

## Python version support

The chapter skills target projects on **Python 3.9 through 3.15**:

- **Version gates.** Every feature newer than 3.9 is labeled with its minimum version (for example "Python 3.11+") and paired with a 3.9-compatible fallback.
- **Later changes.** Behavior that is deprecated, removed, or changed in later releases is called out, for example PEP 649 annotations and the `multiprocessing` default start method in 3.14, and lazy imports and the UTF-8 default in 3.15.
- **Version notes.** Each skill ends its decision guidance with a "Version notes" table of further version-sensitive behavior in its chapter.
- **Verification.** Each skill's verification asks for checks on both the oldest and the newest supported interpreter.

Python 3.9 reached end of life upstream in October 2025. The skills still support it because the minimum version is the project's decision. They never raise `requires-python` to simplify a change. The helper scripts in this plugin use only the standard library and run on Python 3.9-3.15.

## Plugin layout

```text
.github/plugin/marketplace.json          # at the repository root: offers the plugin below
copilot-effective-python/
├── plugin.json                          # Agent Plugins 1.0 manifest (name: effective-python)
├── com.github.copilot/agents/
│   └── copilot-agent-skill-author.agent.md
├── skills/
│   ├── <chapter-topic>/SKILL.md                    (14 chapter skills, such as functions/)
│   └── authoring-copilot-agents-and-skills/
│       ├── SKILL.md
│       ├── references/copilot-customization-reference.md
│       └── scripts/validate_copilot_customizations.py, probe_copilot_cli.py
├── tests/                               # stdlib unittest suites (validator, probe, script shape, marketplace entry,
│                                        # Python version claims) and measure_copilot_cli.py
├── COVERAGE.md
├── LICENSE
└── VALIDATION.md
```

Copilot discovers skills in the immediate subdirectories of `skills/` that contain a `SKILL.md`. Because the manifest uses the Agent Plugins 1.0 schema, Copilot loads custom agents only from `com.github.copilot/agents/`. It ignores a root `agents/` folder.

### Skill names

Each chapter skill is named after its chapter's topic, such as `functions` or `testing-and-debugging`. Before version 2.0.0 the names were `effective-python-NN-<topic>`. Update prompts that use the old names, and delete copied folders that still have them.

The names are short, so check for clashes. With the plugin installed, a project or personal skill named `functions` hides the plugin's `functions`, and Copilot prints no message. If another plugin has a skill named `functions`, Copilot lists both, as `effective-python:functions` and `<other-plugin>:functions` (observed in Copilot CLI 1.0.124).

## Install the plugin (GitHub Copilot CLI)

Add the repository as a marketplace, then install the plugin by name:

```sh
copilot plugin marketplace add goudiaby1224/py-skills
copilot plugin install effective-python@effective-python-marketplace
```

To install from a clone instead, add the clone's root folder: `copilot plugin marketplace add /path/to/py-skills`. A local marketplace is loaded live from disk, so edits take effect in the next session. To try the plugin for one session without installing it, run `copilot --plugin-dir ./copilot-effective-python`. Direct path installs still work but are deprecated. See [GitHub's CLI plugin reference](https://docs.github.com/en/copilot/reference/cli-plugin-reference).

Plugin agents are namespaced by plugin. Start a session with the authoring agent like this. The bare agent name fails with "No such agent".

```sh
copilot --agent effective-python:copilot-agent-skill-author
```

Then type your request, for example "Create a release-notes skill with a Python helper for our plugin". Copilot asks before it writes files or runs commands. With `-p "<request>"` it cannot ask, so it refuses them unless you add options such as `--allow-tool write`.

In any session, use `/agent` to pick the agent and `/skills` to list the skills.

### If you have many other skills

Copilot CLI lists your project and personal skills before the plugin's, and the list has room for 15,000 characters. Skills that no longer fit are listed by name only, so Copilot cannot see what they are for. In a test with 23 personal skills, none of this plugin's 15 descriptions fit. If you have about 20 skills or more, raise the limit in your shell profile:

```sh
export SKILL_CHAR_BUDGET=30000
```

The longer list takes more of each prompt. In Copilot CLI 1.0.123 and later, this command prints a line if descriptions are still left out. It uses one model request:

```sh
copilot -p "Say hi" --output-format json | grep skill_budget
```

## Use without the plugin

- **Skills.** Copy any `skills/<name>/` folder into a repository's `.github/skills/` directory, or into `~/.copilot/skills/` for personal use. Keep folder names and the exact `SKILL.md` filename unchanged.
- **Agent.** Copy `com.github.copilot/agents/copilot-agent-skill-author.agent.md` into `.github/agents/` or `~/.copilot/agents/`. Copy the `authoring-copilot-agents-and-skills` skill folder with it, because the agent loads that skill. Without it, the agent works from its built-in rules and reports that the bundled checks could not run.
- **Copilot cloud agent on GitHub.com.** Commit the agent file to `.github/agents/` and the skill folders to `.github/skills/` on the default branch. Or enable the plugin, as described in the next section.
- **VS Code.** Run **Chat: Install Plugin from Source** and enter the path of this folder. A plugin that you installed with Copilot CLI also appears in VS Code. See [VS Code agent plugins](https://code.visualstudio.com/docs/agent-customization/agent-plugins).

See [GitHub's supported locations](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills).

## Enable the plugin for a whole repository

Commit this as `.github/copilot/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "effective-python-marketplace": { "source": { "source": "github", "repo": "goudiaby1224/py-skills" } }
  },
  "enabledPlugins": { "effective-python@effective-python-marketplace": true }
}
```

Copilot CLI then loads the plugin for everyone who works in the repository and trusts its folder. The Copilot cloud agent reads the same file, as [GitHub documents](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/configuring-agent-settings); this was not tested here.

## Example requests

- "Use the loops-and-iterators skill to fix this CSV normalization function for generator inputs without unbounded buffering. The project supports Python 3.9."
- "Use the concurrency-and-parallelism skill to stop this async service from blocking on its SDK. Verify timeout and shutdown behavior."
- "Use the testing-and-debugging skill to add a deterministic regression test for this failure."
- With the authoring agent: "Create an in-house `python-api-reviewer` agent and a supporting skill in our plugin, restricted to read, search, edit, and shell tools, and verify that they load in Copilot CLI."

Copilot selects relevant skills from their descriptions and the request; naming a skill makes your intent explicit. See [how Copilot uses skills](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/add-skills#how-copilot-uses-agent-skills).

## Checks

Run these from the plugin root. The scripts and tests use only the Python standard library; the probe and `measure_copilot_cli.py` also need Copilot CLI, and the test loop uses `uv` to run each interpreter. For a complete syntax check of helper scripts, also run the validator under the oldest supported Python.

```sh
# Static checks for agents, skills, plugin.json, and marketplace.json (exit 1 on errors and, with --strict, on warnings).
# ".." is the repository root, which holds marketplace.json.
python3 skills/authoring-copilot-agents-and-skills/scripts/validate_copilot_customizations.py --strict ..

# What Copilot CLI actually loads, without using model quota. The CLI starts the hooks and MCP servers that the
# files define (this plugin has none), so the probe names such files and stops, unless you add --run-programs
python3 skills/authoring-copilot-agents-and-skills/scripts/probe_copilot_cli.py . --agent copilot-agent-skill-author

# Validator and probe tests, the scripts' shape, the marketplace entry, and the skills' Python version claims, on every supported interpreter
for v in 3.9 3.10 3.11 3.12 3.13 3.14 3.15; do uv run --no-project --python $v python -B -m unittest discover -s tests; done

# After a Copilot CLI upgrade: does the CLI still behave as the authoring guidance says? Offline; names each change
python3 tests/measure_copilot_cli.py
```

## Scope and validation

These skills are focused development guides. They do not copy the chapters and do not replace the book. This is an independent project, not affiliated with or endorsed by the book's author or publisher. They support requested implementation, refactoring, debugging, and review while preserving project contracts and authorization boundaries. Their metadata pre-approves no tool permissions.

`VALIDATION.md` records what was checked and how:

- what changed in version 2.1.0: a marketplace that can be added from GitHub, measured statements about Copilot CLI, a stricter validator, agent runs that changed no skill, and a later check of how skills refer to their scripts
- what changed in version 2.0.1: the bundled scripts' shape, a probe fix, and wording tests that added nothing
- what changed in version 2.0.0, with the agent runs behind its code-shape guidance
- the Python 3.9-3.15 review, with almost every version claim probed on real interpreters
- format validation
- the Copilot CLI loading and install checks
- the limits of that evidence

## Chapter map

See `COVERAGE.md` for every chapter, its item range, and its skill path. Each decision bullet inside a skill keeps its item number for traceability.
