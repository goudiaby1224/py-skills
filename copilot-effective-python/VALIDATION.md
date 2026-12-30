# Validation record

Version 2.1.0, validated 2026-12-23 to 2026-12-29. Python checks ran on CPython 3.9.25, 3.10.21, 3.11.15, 3.12.15, 3.13.15, 3.14.10, and 3.15.2 (macOS arm64, via `uv`). Copilot checks ran on Copilot CLI 1.0.95, 1.0.108, 1.0.124, and 1.0.129. Version 2.0.1 was validated on 2026-12-19 with Copilot CLI 1.0.124, and version 2.0.0 on 2026-12-18 with 1.0.95, 1.0.108, and 1.0.124, both on the same interpreters.

The Python compatibility review and the authoring-agent tests below are from version 1.1.0, 2026-09-29 to 2026-09-30. They ran on CPython 3.9.25, 3.10.21, 3.11.15, 3.12.14, 3.13.15, 3.14.7, and 3.15.0rc2, and on Copilot CLI 1.0.86 and 1.0.89.

## Changes in version 2.1.0

### The marketplace can be added from GitHub

Copilot CLI looks for the marketplace file only at the root of what a user adds. Until version 2.0.1 the file lay in the plugin's folder, so nobody could add this repository from GitHub. It now lies in `.github/plugin/` at the repository's root, and `tests/test_marketplace_entry.py` checks its place, its target, and its version. The repository also has a README and a license (MIT).

### Statements about Copilot CLI are measured

Several statements in the authoring skill, its reference, and the agent came from Copilot CLI 1.0.86 and 1.0.89 and were no longer true. They are corrected and name the version where it matters. `tests/measure_copilot_cli.py` checks such statements on a real CLI: offline, in an isolated home, with a stub in place of the model. On 2026-12-23 there were 116:

| Copilot CLI | Statements with another result | What they concern |
|---|---|---|
| 1.0.129, 1.0.124 | 0 | |
| 1.0.108 | 5 | a plugin's MCP servers, a marketplace given as `./name`, three messages that this version does not print |
| 1.0.95 | 21 | these five, and the aliases `search` and `todo`, agent hooks, a byte-order mark in `plugin.json`, more messages |

The script expects different results where 1.0.129 is stricter than 1.0.124. For a plugin that declares the Agent Plugins format, 1.0.129 enforces the specification: it no longer loads a skill whose name differs from its folder, that has no description or a wrong field value, or that lies in a grouping folder. All 15 skills of this plugin load there.

### The validator reports what Copilot CLI drops

Copilot CLI drops many broken files without a message. These cases are errors now; version 2.0.1 reported nothing or only a warning:

- an agent with a wrong value in a field that the CLI knows, such as an empty `model`, or with an incomplete entry in `mcp-servers`
- an agent in a subfolder of a plugin's agents folder
- a plugin with a version of the Agent Plugins format that the CLI does not know
- a skill that breaks the specification, in a plugin that declares the Agent Plugins format

New warnings name a marketplace file below the root of its repository and a skill inside another skill's folder.

Since 2026-12-24, the validator also checks:

- **Marketplace files as strictly as the CLI.** One wrong field, or a missing owner, makes the CLI reject the whole marketplace, so each is an error. The rule for each field was measured on 1.0.95, 1.0.108, 1.0.124, and 1.0.129.
- **The fields `agents` and `skills` of a legacy `plugin.json`.** It follows them, and reports names from which the CLI loads nothing.

Four kinds of false alarms are gone: about version 1.1.0 of the Agent Plugins format, about marketplace files in `.plugin/` and `.claude-plugin/`, about YAML values that start on the line below their key, and about references such as `$COPILOT_MCP_API_KEY` in `headers`. The last two came up in a check of 226 agents and 487 skills from the public repository `github/awesome-copilot`. The validator now reads the frontmatter of all 713 files as PyYAML does.

### The probe stops before it starts programs, and fails when something is missing

Copilot CLI starts the hooks and MCP servers that a plugin or the probed agent defines, under the user's account. Since 2026-12-24, the probe names the files with such definitions and exits with status 2, unless `--run-programs` is given. It also fails when the CLI rejects the plugin, when a skill does not load, and when it cannot read the skill list; before, it reported success in these cases.

### Guidance

- **Item 65 in `metaclasses-and-attributes`:** on Python 3.14 and newer, `inspect.get_annotations(cls)` raises `NameError` while an unquoted field type is not defined yet. The item now names the `format` argument that prevents this.
- **Authoring skill, reference, and agent:** they now cover the agent field `skills`, the limit for the list of skill descriptions, clashes of names, the places where agents and skills are found, and the fields that only VS Code or the cloud agent reads. The agent now also tries the acceptance prompts that it writes in step 2, as the skill already asked.
- **Version claims:** `tests/test_version_claims.py` covers 121 claims, 31 more than before.

### Agent runs on 2026-12-23: no skill and no name changed

The rules for a pass were fixed before 73 runs of Claude Sonnet 5.5. One more run tried to refute the conclusions.

| Question | Result | Decision |
|---|---|---|
| Do agents recognize the right skill? 30 requests and 6 that need none, 27 runs | Median of 30: 28 with descriptions, 27 by name alone, 27 by name with a `python-` prefix | Names stay |
| Do seven chapter skills with little or no earlier evidence help with code? 8 tasks, 40 runs | Sonnet avoided nearly all planned mistakes without the skills too, so the runs show neither help nor harm. On the largest task the skills cost 47% more tokens | Skills stay |
| Does a new description of `strings-and-slicing` catch requests that today's misses? 6 runs | No difference: both caught two new requests in 3 of 3 runs. Today's also caught the request that it had missed in three earlier runs | Description stays |

### Check of 2026-12-28: scripts that belong to a skill

All 15 skills and the agent were read again and compared with the documentation of that day. The newest Copilot CLI was still 1.0.129; the checks of that day ran on 1.0.124. Corrected:

- **Path of a skill's script:** the template in the reference ran `python3 scripts/...` from the repository root. That fails, because commands run in the user's working directory and not in the skill's folder. The template and the agent now write `<skill-dir>/scripts/...`. `tests/measure_copilot_cli.py` measures this too.
- **Validator:** it warns when `SKILL.md` names a script that the skill lacks, and when no file of a skill names one of its scripts. Of 588 public skills, 63 with scripts, one got such a warning, and rightly. A plain `.md` agent file gets a note instead of a warning, because GitHub and VS Code document it and the CLI loads it.
- **Probe:** it accepts a `plugin.json` with a byte-order mark, as the CLI does. Another CLI named with `--copilot` gets a temporary cache folder; before, its version could become the one that the user's `copilot` command starts.

New guidance was tested and not added. It said when to bundle a script, which chapter skills to load for it, how to tie it to its skill, and what an agent needs that uses it. The rules were fixed before 12 runs of Claude Sonnet, which wrote a skill with a script (6 runs) or an agent with such a skill (6 runs):

| Measure | Without the guidance | With it | Needed |
|---|---|---|---|
| Opened one to three fitting chapter skills | 5 of 6 | 6 of 6 | 5, and 3 more than without |
| `SKILL.md` gives the command, input, output, every exit status, and the next step for each | 2 of 6 | 4 of 6 | 5, and 3 more than without |
| The agent names the skill, has a fallback, and gets only the tools it needs | 3 of 3 | 3 of 3 | 3, against at most 1 |
| A script does the step that needs one | 3 of 3 | 3 of 3 | 3, against at most 1 |

All 12 results pass their hidden checks on Python 3.9 and 3.15.2, the validator, and the probe, and none mentions this plugin or its chapter skills. The second measure is inconclusive, not a proof that the guidance is useless. Claude scored it by reading, without seeing which result had the guidance. The runs were told to read every skill that fits the task, so they do not show how often Copilot's models would open the chapter skills.

### Release review of 2026-12-29

A Claude agent that had not seen the work before read all changes since version 2.0.0 and found nothing that breaks the plugin. Corrected afterwards:

- **Validator:** a file name of more than 255 characters in a link or manifest, or a number of more than 4,300 digits, ended it with a traceback. It now reports the file as missing and reads the number.
- **License:** an installed copy contains only the plugin's folder, so that folder now holds the license text too. `tests/test_marketplace_entry.py` compares the two copies.
- **This record:** outdated counts, and the changes of 2026-12-24 that it did not mention.

`tests/measure_copilot_cli.py` now has 157 statements, and on 2026-12-29 none differed on 1.0.124 or 1.0.129, the newest version. The six added since 2026-12-28 were not measured on older versions: three on where a skill's files are, two on plain `.md` agents, and one on a `settings.json` outside a Git repository. The probe and an installation from the repository's folder also passed on 1.0.129.

## Changes in version 2.0.1

### The bundled scripts follow the helper-script contract

The authoring skill and agent tell agents that a helper script keeps functions under about 40 lines, nests at most three deep, and gives every public function a docstring and type hints. The 2026-12-17 review found that the plugin's own two scripts did not. Both do now:

| In `validate_copilot_customizations.py` and `probe_copilot_cli.py` | Version 2.0.0 | Version 2.0.1 |
|---|---|---|
| Longest function, without its docstring | 132 lines (the probe's `main`) | 40 lines |
| Functions over 40 lines | 8 | 0 |
| Deepest nesting | 5 | 3 |
| Public functions with a docstring | 5 of 27 | 37 of 37 |

Apart from the probe fixes below, their behavior did not change. Before any edit, 171 cases were recorded twice on Python 3.9 and 3.15.2, with identical results. After the change, all 171 gave the same output, error output, and exit status on both versions. The cases ran:

- the validator on a corpus with one case per check family, on this plugin, and on the 28 helper skills written in the wording tests of 2026-12-18 and 2026-12-19;
- the probe against Copilot CLI 1.0.124, and against a fake CLI for the paths the real one does not take: unreadable skill lists, skills that fail to load, timeouts, and agent instructions missing from the prompt.

Together with the unit tests, these cases run every line of the functions that were split or rewritten, except three: two errors in the YAML flow parser, which the balanced-bracket check rules out, and "missing SKILL.md", which needs an unreadable folder that the cases do not create.

`tests/test_bundled_script_shape.py` checks the contract on every bundled script, so a later change cannot break it unnoticed.

### Probe fixes

- With `--copilot` given as a relative path, such as `./bin/copilot`, the probe crashed with `FileNotFoundError`, because it runs the CLI from another folder. It now resolves the path first.
- A `plugin.json` with a byte-order mark, invalid JSON, or no `name` stopped the probe with a traceback and exit status 1. The probe now says why it cannot read the file and exits 2, as it does for other plugins it cannot use.

`tests/test_probe_copilot_cli.py` covers both. It also checks that the probe removes its temporary `COPILOT_HOME` and stops its stub server when the CLI rejects an agent, and how it finds the distinctive line of an agent's instructions.

### Wording tests on 2026-12-19: nothing added

The second round named two of its rejected wording changes as worth testing again. They were tested once more, each in its own copy of the plugin, with pass rules fixed before 32 Claude Sonnet runs:

| Change | Result | Decision |
|---|---|---|
| Step 4 of the chapter skills: numbers with business meaning are named constants | Pricing task: 3 of 5 outputs without it, 5 of 5 with it; the rule needed a margin of 3. New rental-quote task: 0 of 5 with and without; every output in both groups leaves a bare 2 for "half" or "double" | Not added |
| Helper-script contract: docstrings state arguments, return value, and exceptions | Link-checker task: 0 of 3 with and without. Across the link-checker and duplicate-file tasks, helpers written with it more often state something false: 3 of 6 against 1 of 6, mostly a promise of absolute paths that are relative when the folder is given as a relative path | Not added |

The Item 31 rewrite dropped on 2026-12-17, which asked for named results, is no longer needed: on the two refactoring tasks, 18 of 20 outputs returned a `NamedTuple` through step 4 alone.

## Changes in version 2.0.0

### Renamed chapter skills

The 14 chapter skills lost their `effective-python-NN-` prefix: `effective-python-05-functions` is now `functions`. Prompts and copied folders that use the old names stop matching, so the major version changed.

Short names can clash. When a skill of a project or a person has the same name as the plugin's, Copilot CLI 1.0.124 keeps one of them and prints no message:

- With the plugin installed, a personal or project skill named `functions` hid the plugin's.
- With `--plugin-dir`, a project skill hid the plugin's, and the plugin's hid a personal one.

### Guidance on the shape of generated code

A review on 2026-12-17 found that the 1.1.0 skills did not ask for docstrings, type hints, or a standard script layout at the point where an agent writes code. Claude Sonnet sub-agents did four coding tasks, one of them held out, with three runs for each setup: no skills (three of the tasks), the 1.1.0 skills, and edited skills.

| In the code the agents wrote | No skills, or 1.1.0 | Edited skills |
|---|---|---|
| Public functions with type hints | 0 of 66 | 36 of 39 |
| Public functions with docstrings | 22 of 66 | 37 of 39 |
| Command-line entry points declared `main() -> int` | 0 of 12 | 6 of 6 |
| Outputs that keep records in a `NamedTuple` or dataclass | 1 of 21 | 8 of 12 |

All 33 outputs passed the hidden tests on Python 3.9 and 3.15.2. Three edits were kept:

- **Chapter skills:** a new step 4 in each workflow, on the shape of added code.
- **Authoring skill and agent:** a contract for helper scripts, with a script template in the reference.
- **Authoring skill:** a sentence on what a skill body contains. Its benefit is the least certain. The review's verifier could not tie the better score to a visible change; a later reading found three. All three edited runs put the command in the numbered steps, gave a default directory, and said what to do after exit status 2. None of the three 1.1.0 runs did any of these.

The edits ask for most of what the table counts. The numbers show that agents follow them, not that people find the code more readable. On one task, the edited skills also had a rewrite of Item 31 that was dropped afterwards, so two of the eight outputs with named records may not be due to the kept edits.

The script template changed after those runs. The tested version crashed with `TypeError` when a commit subject contained a form feed or U+2028. It now splits git's output on NUL and decodes it as UTF-8. It ran correctly on Python 3.9 and 3.15.2 with those subjects, an empty subject, invalid UTF-8, an empty range, and a bad revision.

### Second round of wording tests

The same review proposed six more wording changes without testing them. On 2026-12-18, Claude Sonnet sub-agents tested five of them on the review's four tasks and on two new, held-out ones: speed up and clean up a billing script, and add a skill with a link-checking helper script. There were 48 runs, then 3 with the wording that shipped. Two changes were added:

| Change | Measure | Outputs that meet it without the change | With it |
|---|---|---|---|
| Step 4 of the chapter skills: a command-line module has a module docstring with its command line | The module docstring gives the command line | 1 of 8 | 7 of 8 |
| `performance`: time the original code first, then report before and after on the same workload | Both were done | 2 of 8 | 8 of 8 |

For these two, the measure and the pass rule were fixed before the runs and did not change. The 3 runs with the shipped wording, all on the billing task, met both measures and passed the hidden tests.

Four changes were not added:

| Change | Why not |
|---|---|
| Docstrings state arguments, return value, and exceptions | Missed the pass rule in the first tests (7 of 11 outputs against 1 of 11). In helper scripts it later passed a second test, but only under rules changed after outputs had been read, and 3 of 5 scripts then had a false statement in a docstring, against 0 of 5 without it. In chapter skills it was 4 of 5 against 3 of 5. |
| Numbers with business meaning are named constants | Missed the pass rule on one task (3 of 5 against 1 of 5). On the held-out task all outputs did this, with and without it. |
| Loop bodies nested deeper than three levels move to a helper function | No effect: 0 of 3 with and without it. |
| Descriptions leave out what the skill does | Not run. The Agent Skills specification and GitHub's documentation ask for it. |

As in the first round, the wording asks for what is measured. Agents follow it; whether people find the code easier to read was not tested. Code gets longer: on the billing task, the median output had 98 lines with the shipped wording and 84 without.

### Probe fix

Copilot CLI 1.0.124 no longer prints the agent list that the probe parsed, so the 1.1.0 probe reported no agents and exited 1. The probe now falls back to the agents offered to the model in the `task` tool, and adds the one named with `--agent` when the CLI accepts it. Agents with `disable-model-invocation: true` are not offered to the model, so probe each of them with `--agent`.

The fix gave the expected result on CLI 1.0.95, 1.0.108, and 1.0.124 for a normal agent, a user-only agent, and a broken one. `tests/test_probe_copilot_cli.py` covers it with a fake CLI.

## Format and coverage

- Run on the repository root, `skills/authoring-copilot-agents-and-skills/scripts/validate_copilot_customizations.py --strict` checks 1 plugin, 1 marketplace, 15 skills, and 1 agent. It reports 0 errors and 0 warnings under both Python 3.9 and 3.15.2.
- **Frontmatter.** Every `SKILL.md` frontmatter contains exactly `name` and `description`, and each name matches its folder. The agent's frontmatter has `name`, `description`, and `tools`, using documented aliases only.
- **Item coverage.** All Items 1-125 occur in chapter-specific decision guidance, in their correct chapter; the revisions kept every item number.
- **Size.** Each chapter skill has 822-1152 words and is well under 500 lines. The agent body has about 10,100 characters, against the cloud agent's 30,000-character limit.
- **Contents.** Chapter skill folders contain only `SKILL.md`. The authoring skill adds `references/` and `scripts/`. Both scripts use only the standard library and follow the helper-script contract, which `tests/test_bundled_script_shape.py` checks.

## Python 3.9-3.15 compatibility review

The review ran in five steps:

1. **Review.** Four reviewers each covered a group of chapters (1-4, 5-8, 9-11, 12-14). For each skill, they listed every Python syntax form, standard-library API, flag, and runtime behavior it names or implies, then probed each version claim on all seven interpreters.
2. **Adversarial verification.** Four verifiers tried to refute each finding, re-running probes for every version number in the finding and its proposed wording, and re-read the skills for anything missed. Of 59 findings, 28 were confirmed, 29 corrected, and 2 refuted as low value; both refuted facts now appear only where useful, in version notes. The verifiers added 6 findings of their own, 2 of which merged into existing edits.
3. **Independent re-probe.** The lead re-probed every verifier-only finding on all seven interpreters: Enum formatting in 3.11, `exec` and `locals()` in 3.13, and `Popen(process_group=)` in 3.11. The same run added two findings: `bool(NotImplemented)` raises in 3.14, and `entry_points(group=)` needs 3.10.
4. **Authoring-agent test.** The agent test below found that the 3.9 fallback `entry_points().get(...)` raises `AttributeError` from 3.12. The version notes now give a branch that works on every version.
5. **Final independent review.** A reviewer that could not write to the repository re-probed the finished skills and found no wrong version number. It did find three text problems, each fixed and re-probed:
   - The temporary-file fallback in `testing-and-debugging` did not work: `shutil.rmtree` silently leaves a file behind.
   - `functions` omitted that `inspect.iscoroutinefunction` does not recognize `AsyncMock` on 3.9.
   - `dictionaries` and `collaboration` described `X | None` annotations under `from __future__ import annotations` differently.

The review produced 59 decision-bullet revisions: 11 high, 31 medium, and 17 low severity. They break down as follows:

| Kind of change | Count |
|---|---|
| Version-sensitive pitfalls the guidance had omitted | 29 |
| Behavior that breaks or changes in a later release | 20 |
| Clarifications | 7 |
| Newer features recommended without a version gate | 3 |

No existing version number in the skills was wrong. Each skill also gained a "Version notes" table (37 rows in total) and a verification bullet requiring both the oldest and newest supported interpreters.

Examples of what changed:

- PEP 701 f-strings (3.12) compile on new interpreters but fail on 3.9-3.11.
- Enum formatting changed in 3.11.
- From 3.11, dataclasses reject unhashable defaults such as a non-frozen dataclass instance, which 3.9-3.10 silently share.
- Stacking `@classmethod` on `@property` stopped working in 3.13.
- PEP 649 annotation access (3.14) breaks metaclass field discovery.
- `multiprocessing` defaults to `forkserver` in 3.14. This was verified in CPython source, not run on Linux.
- PEP 765 (3.14) warns on control flow out of `finally`.
- 3.15 adds lazy imports and makes UTF-8 the default text encoding.
- `unittest` aliases were removed in 3.12, and `Mock` assertion typos behave differently from 3.12.
- mypy 2.x cannot target Python 3.9.

`tests/test_version_claims.py` turns 121 of the skills' version claims into regression checks, each tagged with its chapter and item. It passes on all seven interpreters. Run it again with each new Python release.

## Copilot authoring agent and skill

- **Baseline without the new files.** Two agents without the new guidance were asked to add a Copilot agent and skill to a copy of this plugin. Both placed the agent correctly. One declared `tools: ["read", "search", "edit", "execute"]` and stated these "work in all three products", but that version of Copilot CLI granted no search tools for `search` alone. The other agent found that only through lengthy manual experiments. Neither left reusable checks.
- **Same task with the new files.** A fresh agent given only the new agent and skill text did the following:
  - listed `Grep` and `Glob` alongside `search`
  - ran the validator under 3.9 and 3.14, with 0 errors and 0 warnings
  - probed its agent in plugin and repository modes: correct IDs, the intended tools, instructions present in the prompt
  - installed the plugin through the marketplace in an isolated home, and confirmed that the bare agent ID is rejected
  - reported VS Code and the cloud agent as not verified
- **Final review of the tooling.** The independent review also found validator and probe defects. Each was fixed, verified against Copilot CLI 1.0.89 where it concerns Copilot behavior, and covered by a test:
  - Unquoted values starting with characters such as `` ` ``, `@`, or `-` went undetected, though Copilot drops those files.
  - A byte-order mark in `plugin.json` was only a warning, though it dropped every plugin agent. It is a warning again now, because Copilot CLI 1.0.107 and later load the agents.
  - Valid YAML that Copilot accepts (tags, indentation indicators, implicit nulls, `---` with trailing spaces) produced false errors.
  - Some wrong field types crashed the validator.
  - The nested-skill rule was outdated for CLI 1.0.88+.
  - The probe exited 0 when skills failed to load.
  - The Python-floor check depended on the running interpreter.
  - Description lengths were counted in code points instead of UTF-16 units.
- **Tests.** `tests/` holds 180 tests and passes on all seven interpreters. The validator tests include a differential test of the built-in YAML parser against PyYAML, covering both accepted and rejected inputs; it ran and passed where PyYAML is installed.
- **Copilot CLI observations.** These were made on CLI 1.0.86 and 1.0.89 with the probe: a throwaway `COPILOT_HOME`, a local stand-in for the model, and no model quota. Three have changed since: 1.0.124 grants `grep` and `glob` for `search` alone, and it loads the agents of a plugin whose `plugin.json` has a byte-order mark; 1.0.129 no longer loads an Agent Plugins plugin's skills from grouping folders. `tests/measure_copilot_cli.py` measures these observations again.
  - Agent loading:
    - An Agent Plugins 1.0 plugin loads agents only from `com.github.copilot/agents/`; a root `agents/` folder and an `agents` manifest field are ignored.
    - Plugin agents need the `<plugin>:<id>` name.
    - Agents without `description`, or with invalid YAML or a duplicate key, are dropped without a message.
  - With a UTF-8 byte-order mark in `plugin.json`, the plugin's skills load but none of its agents do.
  - Skill loading: skills with over-long names or descriptions, missing frontmatter, invalid YAML, or duplicate keys do not load. 1.0.86 dropped them without a message; 1.0.89 lists them under "failed to load". Description length is counted in UTF-16 code units. Unquoted values that start with `` ` ``, `@`, `%`, or `- ` are invalid YAML. Since 1.0.88, skills inside grouping folders also load.
  - Tool aliases: `search` alone grants no search tools, while `Grep` and `Glob` grant `grep` and `glob`.
  - Marketplace names: names with underscores are rejected.

## Plugin packaging

- **Manifest.** `plugin.json` uses the Agent Plugins 1.0 schema. `.github/plugin/marketplace.json` at the repository root lists the plugin with `"source": "./copilot-effective-python"`. `tests/test_marketplace_entry.py` checks that the source exists and that both files name the same version.
- **Install check.** The check ran on 2026-12-23 with Copilot CLI 1.0.95, 1.0.124, and 1.0.129 in an isolated `COPILOT_HOME`. `plugin marketplace add` with the repository root, followed by `plugin install effective-python@effective-python-marketplace`, reported "Installed 15 skills", and `plugin list` showed v2.1.0. The agent was available as `effective-python:copilot-agent-skill-author`, and its bare ID was rejected. The real `~/.copilot/installed-plugins` was unchanged. On 2026-12-29, Copilot CLI 1.0.129 also installed the plugin from this repository on GitHub, from the branch that became this version. The installed files were identical to the commit, and the probe passed on them.
- **Earlier cleanup.** Version 1.0.0 removed the ZIP archives and the duplicate `.github/skills/` copies, which were byte-identical to `skills/`.

## Limits

- **Surfaces not exercised:** VS Code, the Copilot cloud agent, and organization-level agents.
- **No real model sessions.** The probe uses a stub model, so it proves loading, tool resolution, and prompt assembly, not that a real model selects a skill or follows its guidance. Copilot quota was unavailable during this work. All agent runs used Claude Sonnet, not Copilot. The second round for version 2.0.0 used the new skill names: in 49 of 51 runs the agent picked at least one skill that fits the task, and in 2 it read none. Whether Copilot's models choose as well is untested; the descriptions, which Copilot matches against the request, did not change.
- **Web tools untested.** Offline mode disables web tools, so the `web` alias was not observed.
- **One platform.** Python probes ran only on macOS arm64. Linux- and Windows-specific claims, such as the `multiprocessing` start method, rest on CPython source and documentation.
- **Python 3.15.** The compatibility review used 3.15.0rc2. The 121 claims in `tests/test_version_claims.py` also pass on 3.15.2; the review's other 3.15 results were not repeated on the final release.
- **CPython only.** The claims were checked on CPython only, not other implementations.
- **YAML subset.** The validator parses the subset of YAML used in frontmatter, including tags and block-scalar indentation indicators. It reports anchors, aliases, and nested inline sequences as unchecked warnings rather than guessing.
- **Copilot changes quickly.** Two CLI releases shipped during this work. After upgrading, run `tests/measure_copilot_cli.py`, the probe, and the tests.

Compatibility references: [GitHub custom agents configuration](https://docs.github.com/en/copilot/reference/custom-agents-configuration), [GitHub CLI plugin reference](https://docs.github.com/en/copilot/reference/cli-plugin-reference), [GitHub skill documentation](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/add-skills), [Agent Skills specification](https://agentskills.io/specification), and [Agent Plugins specification](https://agent-plugins.org/specification).
