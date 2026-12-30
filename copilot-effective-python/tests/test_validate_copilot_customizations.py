"""Tests for the Copilot customization validator (stdlib unittest; Python 3.9+).

Run from the plugin root on every supported interpreter, for example:
    for v in 3.9 3.10 3.11 3.12 3.13 3.14 3.15; do
        uv run --no-project --python $v python -m unittest discover -s tests
    done
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any, List, Optional
from unittest import mock

sys.dont_write_bytecode = True  # keep __pycache__ out of the shipped skill folder
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (PLUGIN_ROOT / "skills" / "authoring-copilot-agents-and-skills" / "scripts"
          / "validate_copilot_customizations.py")
REFERENCE = SCRIPT.parents[1] / "references" / "copilot-customization-reference.md"
_spec = importlib.util.spec_from_file_location("validate_copilot_customizations", SCRIPT)
vcc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = vcc
_spec.loader.exec_module(vcc)

AP1 = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AP1_1 = "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json"
AP1_MCP = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
AP1_1_MCP = "https://agent-plugins.org/schemas/1.1.0/mcp.schema.json"
GOOD_DESCRIPTION = "Use when testing the validator against a realistic skill description."
MISSING = object()  # stands for a field that is left out
SHA = "0123456789abcdef" * 2 + "01234567"
# Values that make Copilot CLI 1.0.95 to 1.0.129 reject the whole marketplace, and values that it accepts.
BAD_MARKET_FIELDS = {
    "name": (MISSING, 7, "", "Bad_Market", ".a", "a.", "a..b", "a b", "n" * 65),
    "owner": (MISSING, None, "Team", {}, {"name": 7}, {"name": "x", "email": 7}, {"name": "x", "email": "a@b"}),
    "metadata": (None, "x", [], {"version": 1}, {"description": None}, {"pluginRoot": 7}),
    "plugins": (MISSING, None, {}, "x"),
}
GOOD_MARKET_FIELDS = {
    "name": ("a--b", "-a", "a.b", "1", "n" * 64, "Upper"),
    "owner": ({"name": ""}, {"name": "x", "email": ""}, {"name": "x", "email": "o'brien+x@example.co.uk", "url": 7}),
    "metadata": ({}, {"version": "1", "description": "x", "pluginRoot": ".", "other": 7}),
    "unknown": (7,),
}
BAD_ENTRY_FIELDS = {
    "name": (MISSING, None, "", "a_b", "a.", "n" * 65),
    "source": (MISSING, None, 7, {}, [], {"repo": "a/b"}, {"source": "npm", "package": "x"}, {"source": "github"},
               {"source": "github", "repo": "a"}, {"source": "github", "repo": "a/b/c"},
               {"source": "github", "repo": "a/b", "ref": 1}, {"source": "github", "repo": "a/b", "sha": "main"},
               {"source": "url", "url": "git@github.com:a/b.git"}, {"source": "url", "url": ""},
               {"source": "git-subdir", "url": "https://example.com/x.git"},
               {"source": "git-subdir", "url": "x", "path": "x"}),
    "author": (None, "me", {}, {"name": 7}, {"name": "x", "email": "me"}, {"name": "x", "url": "example.com"}),
    "homepage": (None, 7, "", "example.com", "https://", "https://a b"),
    "repository": (None, {"url": "https://example.com"}, "git@github.com:a/b.git"),
    "strict": (None, "yes"),
    **{field: (None, 7) for field in ("description", "version", "license", "category")},
    **{field: (None, "x", [7]) for field in ("keywords", "tags")},
    **{field: (None, 7, {}, [7]) for field in ("commands", "agents", "skills")},
    **{field: (None, 7, []) for field in ("hooks", "mcpServers", "lspServers")},
}
GOOD_ENTRY_FIELDS = {
    "source": ({"source": "github", "repo": "a/b", "ref": "v1", "path": "x", "sha": SHA},
               {"source": "url", "url": "https://example.com/x.git"},
               {"source": "git-subdir", "url": "a/b", "path": "x"},
               {"source": "git-subdir", "url": "git@github.com:a/b.git", "path": "x"}),
    "author": ({"name": "x"}, {"name": "", "email": "me@example.com", "url": "https://example.com"}),
    "homepage": ("https://example.com/a b?c#d", "HTTP://EXAMPLE.COM", "mailto:me@example.com"),
    "keywords": ([], ["x"]), "strict": (False,), "unknown": (7,),
    **{field: ("x", ["x"], []) for field in ("commands", "agents", "skills")},
    **{field: ("x", {}) for field in ("hooks", "mcpServers", "lspServers")},
}


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def skill_md(name: str, description: str = GOOD_DESCRIPTION, extra: str = "",
             body: str = "# Title\n\nInstructions.\n") -> str:
    return f"---\nname: {name}\ndescription: \"{description}\"\n{extra}---\n\n{body}"


def agent_md(frontmatter: str, body: str = "# Agent\n\nDo the work.\n") -> str:
    return f"---\n{textwrap.dedent(frontmatter).strip()}\n---\n\n{body}"


class ValidatorCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def run_validator(self, *paths: Path, python_min=(3, 9)) -> List[vcc.Finding]:
        validator = vcc.Validator(python_min)
        for path in paths:
            validator.base = (path if path.is_dir() else path.parent).resolve()
            validator.validate_path(path)
        self.counts = validator.counts
        return validator.findings

    def assertFinding(self, findings, level: str, fragment: str) -> None:
        matches = [f for f in findings if f.level == level and fragment in f.message]
        self.assertTrue(matches, f"no {level} containing {fragment!r} in:\n" +
                        "\n".join(f"{f.level} {f.path}: {f.message}" for f in findings))

    def assertNoErrors(self, findings) -> None:
        errors = [f for f in findings if f.level == "ERROR"]
        self.assertEqual(errors, [], "\n".join(f"{f.path}: {f.message}" for f in errors))

    def make_plugin(self, manifest: Optional[dict] = None) -> Path:
        plugin = self.root / "plugin"
        data = manifest if manifest is not None else {"$schema": AP1, "name": "demo", "version": "1.0.0"}
        write(plugin / "plugin.json", json.dumps(data))
        return plugin


class MiniYamlTests(unittest.TestCase):
    def parse(self, text: str):
        return vcc.MiniYaml(textwrap.dedent(text).strip("\n")).parse()

    def test_scalars_lists_and_maps(self) -> None:
        data = self.parse("""
            name: demo
            description: "Use when: quoted colon is fine"
            flag: true
            count: 3
            empty:
            tools: ["read", 'edit', search, github/*]  # trailing comment
            metadata:
              owner: platform-team
              version: "1.0"
            handoffs:
              - label: Review
                agent: reviewer
                send: false
              - label: Plan
                agent: planner
            items:
            - one
            - two
            """)
        self.assertEqual(data["description"], "Use when: quoted colon is fine")
        self.assertIs(data["flag"], True)
        self.assertEqual(data["count"], 3)
        self.assertIsNone(data["empty"])
        self.assertEqual(data["tools"], ["read", "edit", "search", "github/*"])
        self.assertEqual(data["metadata"], {"owner": "platform-team", "version": "1.0"})
        self.assertEqual(data["handoffs"][0], {"label": "Review", "agent": "reviewer", "send": False})
        self.assertEqual(data["handoffs"][1]["agent"], "planner")
        self.assertEqual(data["items"], ["one", "two"])

    def test_block_and_multiline_scalars(self) -> None:
        data = self.parse("""
            folded: >
              first line
              second line

              new paragraph
            literal: |-
              keep
                indent
            plain: start of a long
              description that continues
            dq: "tab\\there \\u00e9 \\x41"
            sq: 'it''s'
            """)
        self.assertEqual(data["folded"], "first line second line\nnew paragraph\n")
        self.assertEqual(data["literal"], "keep\n  indent")
        self.assertEqual(data["plain"], "start of a long description that continues")
        self.assertEqual(data["dq"], "tab\there \u00e9 A")
        self.assertEqual(data["sq"], "it's")

    def test_multiline_flow_with_comments(self) -> None:
        data = self.parse("""
            tools: [
              "read",  # files
              "execute"
            ]
            env: {A: "1", B: two}
            """)
        self.assertEqual(data["tools"], ["read", "execute"])
        self.assertEqual(data["env"], {"A": "1", "B": "two"})

    def test_valid_constructs_copilot_accepts(self) -> None:
        data = self.parse("""
            license: !!str MIT
            count: !!str 3
            meta: {owner: team, flag}
            text: |2
                indented two extra
            """)
        self.assertEqual(data["license"], "MIT")
        self.assertEqual(data["count"], "3")
        self.assertEqual(data["meta"], {"owner": "team", "flag": None})
        self.assertEqual(data["text"], "  indented two extra\n")
        with self.assertRaises(vcc.YamlUnsupported):
            vcc.MiniYaml("base: &anchor value\ncopy: *anchor\n").parse()

    def test_indicator_characters_cannot_start_values(self) -> None:
        for value in ("`code` skill", "@team skill", "%done skill", "- item skill", ", x", "] x"):
            with self.subTest(value=value):
                with self.assertRaises(vcc.YamlError) as caught:
                    vcc.MiniYaml(f"description: {value}\n").parse()
                self.assertNotIsInstance(caught.exception, vcc.YamlUnsupported)
        self.assertEqual(vcc.MiniYaml('description: "`code` skill"\n').parse(),
                         {"description": "`code` skill"})

    def test_numbers_are_those_of_yaml_1_2(self) -> None:
        for text, value in (("+1", 1), ("-0", 0), ("0x1F", 31), ("0o17", 15), ("0b11", 3), ("1.", 1.0), ("01.5", 1.5),
                            ("1e3", 1000.0), ("-.5e+3", -500.0), (".inf", math.inf), ("-.INF", -math.inf),
                            ("017", "017"), ("0777", "0777"), ("0x", "0x"), ("0o8", "0o8"), ("1_000", "1_000"),
                            ("1e", "1e"), ("e3", "e3"), ("1.2.3", "1.2.3"), (".infinity", ".infinity"),
                            ("-.nan", "-.nan"), ("2026-12-24", "2026-12-24")):
            with self.subTest(text=text):
                self.assertEqual(vcc.MiniYaml(f"key: {text}\n").parse(), {"key": value})
        self.assertTrue(math.isnan(vcc.MiniYaml("key: .NaN\n").parse()["key"]))
        self.assertNotIsInstance(vcc.MiniYaml(f"key: {'9' * 5000}\n").parse()["key"], str)

    def test_lists_in_brackets(self) -> None:
        for text, value in (("[don't, it's]", ["don't", "it's"]), ("['it''s # ]', x] # c", ["it's # ]", "x"]),
                            ('["a \\" ] b", c]', ['a " ] b', "c"]), ("[a#b, x?, -y, a:b]", ["a#b", "x?", "-y", "a:b"]),
                            ("[a, b: 1]", ["a", {"b": 1}]), ("[a, # c]\n  b,\n  ]", ["a", "b"]),
                            ("{a: , b, 'c' : d}", {"a": None, "b": None, "c": "d"})):
            with self.subTest(text=text):
                self.assertEqual(vcc.MiniYaml(f"key: {text}\nlast: 1\n").parse(), {"key": value, "last": 1})
        for text in ("[a # c]", "[#1]", '["a",#1]', "{#a: 1}", "[:a]", "{a: :b}", "[?a]", "[> a]", "[|]", "[- a]",
                     "[a, , b]", "[, a]", "{a: 1,, b: 2}", "[a}"):
            with self.subTest(text=text), self.assertRaises(vcc.YamlError):
                vcc.MiniYaml(f"key: {text}\n").parse()

    def test_items_whose_dash_stands_alone(self) -> None:
        for text, value in (("-\n  a", ["a"]), ("-\n- a", [None, "a"]), ("- a\n-", ["a", None]),
                            ("-\n  a: 1\n  b: 2\n-\n  a: 3", [{"a": 1, "b": 2}, {"a": 3}])):
            with self.subTest(text=text):
                self.assertEqual(vcc.MiniYaml(f"key:\n{text}\nlast: 1\n").parse(), {"key": value, "last": 1})

    def test_keys(self) -> None:
        for text, key in (("a:b", "a:b"), ("'a b' ", "a b"), ('"a\\"b"', 'a"b'), ("a ", "a"), ("it's", "it's")):
            with self.subTest(text=text):
                self.assertEqual(vcc.MiniYaml(f"x: 1\n{text}: 2\n").parse(), {"x": 1, key: 2})
                self.assertEqual(vcc.MiniYaml(f"x:\n  - {text}: 2\n").parse(), {"x": [{key: 2}]})
        for text in ("? a\n: b", "x: 1\n? a\n: b"):
            with self.subTest(text=text), self.assertRaises(vcc.YamlUnsupported):
                vcc.MiniYaml(text).parse()

    def test_a_hard_space_is_no_space(self) -> None:
        with self.assertRaisesRegex(vcc.YamlError, "expected 'key: value'"):  # as when copied from a web page
            vcc.MiniYaml("name: a\ndescription:\u00a0Use when x\n").parse()

    def test_lines_inside_a_text(self) -> None:
        for text, value in (("|\n  a\n  ---\n  ...\n  b", "a\n---\n...\nb\n"), ("a\n  b\n\n  c", "a b\nc"),
                            ("a\n\n\n  b # note", "a\n\nb"), ("a\n  b\n\n  # note", "a b"), ("a\n\n", "a"),
                            ("|", ""), (">\n\n", ""), ("say 'a # b'", "say 'a")):
            with self.subTest(text=text):
                self.assertEqual(vcc.MiniYaml(f"key: {text}\nlast: 1\n").parse(), {"key": value, "last": 1})

    def test_forms_of_the_whole_frontmatter(self) -> None:
        for text in ("{a: 1,\n b: [x]}", "a: 1\nb: [x]\n...", "a: 1\nb: [x]\n... # note\n\n"):
            with self.subTest(text=text):
                self.assertEqual(vcc.load_frontmatter(f"---\n{text}\n---\n")[0], {"a": 1, "b": ["x"]})
        for text in ("just a text", "- a", "[a]"):
            with self.subTest(text=text), self.assertRaisesRegex(vcc.YamlError, "must be a YAML mapping"):
                vcc.load_frontmatter(f"---\n{text}\n---\n")

    def test_every_error_has_its_message(self) -> None:
        for text, message in (
                ("  a: 1\nb: 2", "unexpected content: 'b: 2'"), ("a:\n    b: 1\n  c: 2", "unexpected indentation"),
                ("- [a]\n  b: 1", "unexpected indentation"), ("- [a]\n  - b", "unexpected indentation"),
                ("a: 1\n- b", "sequence item where a mapping key was expected"),
                ("- - a", "nested inline sequences"), ("? a", "keys that start with '? '"),
                ("x: 1\nnonsense", "expected 'key: value', found 'nonsense'"),
                ('x: 1\n"a" b: 1', "malformed quoted key"), ('a: "x', "unterminated quoted scalar"),
                ('a: "x" y', "unexpected text after quoted scalar: 'y'"),
                ("a: [x] y", "unexpected text after flow collection: 'y'"),
                ("a: |x", "invalid block scalar header '|x'"), ("a: [!!str x]", "tags inside flow collections"),
                ("a: [x", "did not find the closing bracket"), ("a: [x}", "did not find expected ',' or ']'"),
                ('a: {"x" y}', "expected ':' in flow mapping"),
                ("a: [x,, y]", "found ',' where a value was expected")):
            with self.subTest(text=text), self.assertRaises(vcc.YamlError) as caught:
                vcc.MiniYaml(text).parse()
            self.assertIn(message, str(caught.exception))
        with self.assertRaisesRegex(vcc.YamlError, "no closing '---' line"):
            vcc.load_frontmatter("---\na: 1\n")

    def test_errors(self) -> None:
        cases = {
            "unclosed": "tools: [read, edit\n",
            "colon": "description: Use when: something happens\n",
            "duplicate": "name: a\nname: b\n",
            "tab": "metadata:\n\towner: x\n",
            "indent": "name: a\n  extra: b\n",
            "escape": 'description: "bad \\q escape"\n',
            "half a surrogate pair": 'description: "\\ud83d\\ude80"\n',  # what json.dumps writes for an emoji
            "beyond Unicode": 'description: "\\U00110000"\n',
            "control character": 'description: "a\x07b"\n',
            "control character in a comment": "name: a # \x7f\n",
            "duplicate in braces": 'metadata: {a: "1", "a": "2"}\n',
            "comment inside a text": "name: a\n  # note\n  b\n",
            "comment on the first line of a text": "name: a # note\n  b\n",
            "comment on the second line of a text": "name: a\n  b # note\n  c\n",
            "asterisk": "tools: *\n",
            "asterisk in a list": "tools: [*]\n",
            "asterisk in a block list": "globs:\n  - *.py\n",
            "two documents": "a: 1\n...\nb: 2\n",
        }
        for label, text in cases.items():
            with self.subTest(label):
                with self.assertRaises(vcc.YamlError) as caught:
                    vcc.MiniYaml(text).parse()
                self.assertNotIsInstance(caught.exception, vcc.YamlUnsupported)

    def test_value_that_starts_on_the_next_line(self) -> None:
        for text, value in (("[a, b]", ["a", "b"]), ('[\n    "a",\n    "b",\n  ]', ["a", "b"]), ("{a: b}", {"a": "b"}),
                            ('"Use when: x"', "Use when: x"), ('"one\n  two"', "one two"), ("one\n  two", "one two"),
                            ("'key': b", {"key": "b"}), ("C#: b", {"C#": "b"}), ("# why\n  a", "a")):
            with self.subTest(text=text):  # formatters such as Prettier write long values like this
                self.assertEqual(vcc.MiniYaml(f"key:\n  {text}\nlast: 1\n").parse(), {"key": value, "last": 1})
                self.assertEqual(vcc.MiniYaml(f"-\n  {text}\n- 1\n").parse(), [value, 1])

    def test_matches_pyyaml_on_common_frontmatter(self) -> None:
        try:
            import yaml  # type: ignore
        except ImportError:
            self.skipTest("PyYAML not installed; run with `uv run --with pyyaml` to compare")
        corpus = [
            'name: a\ndescription: "Use when: x"\ntools: ["read", "edit"]\n',
            "description: >\n  folded text\n  continues\nuser-invocable: false\n",
            "metadata:\n  a: '1'\n  b: two words\nlist:\n- x\n- y: 1\n  z: 2\n",
            "mcp-servers:\n  s:\n    type: local\n    command: run\n    args: ['--a', '--b']\n",
            "plain: one\n  two\n  three\nn: -12\nf: 1.5\nnull_value: ~\n",
            'handoffs:\n  - label: "Go"\n    agent: x\n    prompt: |\n      line 1\n      line 2\n',
            "license: !!str MIT\nmeta: {owner: team, flag}\ntext: |2\n    two extra\n",
            'description: "quoted: colon # and hash"\nempty: ""\nsq: \'it\'\'s\'\n',
            'description:\n  "Use when: x\n  y"\ntools:\n  [\n    "read",\n    "edit",\n  ]\nplain:\n    one\n  two\n',
            "metadata:\n  { a: b }\nC#:\n  F#: 1\nitems:\n  -\n    [a]\n  -\n    b\n    c\n",
            "text: |\n  a\n  ---\n  b\nplain: a\n  b\n\n  c\n\n\n  d # note\nlast: 1\n",
            "{name: a,\n description: [b, c]}\n",
            "a:\n-\n  b: 1\n  c: [don't, \"x\" ] # d\n-\n- d\ne: say 'f # g'\nh:i: |\n",
        ]
        for text in corpus:
            with self.subTest(text=text):
                self.assertEqual(vcc.MiniYaml(text).parse(), yaml.safe_load(text))
        rejected = ["description: `x`\n", "description: @x\n", "description: %x\n",
                    "description: - x\n", "description: Use when: x\n", "tools: [a, b\n",
                    "a: 1\na: 2\n"]
        for text in rejected:
            with self.subTest(rejected=text):
                with self.assertRaises(vcc.YamlError):
                    vcc.MiniYaml(text).parse()
                if text != "a: 1\na: 2\n":  # PyYAML keeps the last duplicate; Copilot rejects it
                    with self.assertRaises(yaml.YAMLError):
                        yaml.safe_load(text)


class SkillTests(ValidatorCase):
    def test_valid_skill_has_no_findings(self) -> None:
        folder = self.root / "skills" / "good-skill"
        write(folder / "SKILL.md", skill_md("good-skill", body="See [ref](references/ref.md).\n"))
        write(folder / "references" / "ref.md", "# Ref\n")
        findings = self.run_validator(self.root / "skills")
        self.assertEqual(findings, [])
        self.assertEqual(self.counts["skills"], 1)

    def test_name_rules(self) -> None:
        cases = {
            "mismatch": ("folder-a", "other-name", "must match its directory"),
            "upper": ("Upper-Name", "Upper-Name", "lowercase letters"),
            "double": ("double--hyphen", "double--hyphen", "single hyphens"),
            "long": ("a" * 65, "a" * 65, "the limit is 64"),
        }
        for label, (folder, name, fragment) in cases.items():
            with self.subTest(label):
                path = write(self.root / label / folder / "SKILL.md", skill_md(name))
                self.assertFinding(self.run_validator(path), "ERROR", fragment)

    def test_description_rules(self) -> None:
        long_path = write(self.root / "a" / "long-desc" / "SKILL.md", skill_md("long-desc", "x" * 1025))
        self.assertFinding(self.run_validator(long_path), "ERROR", "the limit is 1024")
        missing = write(self.root / "b" / "no-desc" / "SKILL.md", "---\nname: no-desc\n---\nBody\n")
        self.assertFinding(self.run_validator(missing), "ERROR", "'description' is required")
        colon = write(self.root / "c" / "colon" / "SKILL.md",
                      "---\nname: colon\ndescription: Use when: tests run\n---\nBody\n")
        self.assertFinding(self.run_validator(colon), "ERROR", "mapping values are not allowed")
        vague = write(self.root / "d" / "vague" / "SKILL.md", skill_md("vague", "Helps with PDFs."))
        self.assertFinding(self.run_validator(vague), "INFO", "does not say when")

    def test_scripts_and_the_text_that_names_them(self) -> None:
        folder = self.root / "skills" / "demo"
        named = "`python3 <skill-dir>/scripts/run.py --all`"
        write(folder / "scripts" / "run.py", "import helper\n")
        write(folder / "scripts" / "helper.py", "")
        write(folder / "scripts" / "sub" / "deep.py", "")
        write(folder / "scripts" / "table.json", "{}")
        everything = f"Run {named}, then `scripts/sub/deep.py`.\n"
        gone = "SKILL.md names scripts/gone.py, which is not in the skill's folder"
        cases = {
            "all named": (everything, []),  # run.py imports helper.py, and table.json is no script
            "in a link": (everything.replace(named, "[run](scripts/run.py)"), []),
            "not named": ("Run `scripts/sub/deep.py`.\n", ["no file of the skill names this script, so agents will not "
                                                           "run it; name it in SKILL.md, or remove it"]),
            "missing": (everything + "```sh\npython3 scripts/gone.py\n```\n", [gone]),
            "missing, with the folder": (everything + "Run `python3 \"<skill-dir>/scripts/gone.py\"`.\n", [gone]),
            "missing, named twice": (everything + "`scripts/gone.py` `scripts/gone.py`\n", [gone]),
            "of another folder": (everything + "Run `../other/scripts/gone.py` and `tools/scripts/gone.py`.\n", []),
            "in a comment": (everything + "<!-- made by scripts/gone.py -->\n", []),
        }
        for label, (body, expected) in cases.items():
            with self.subTest(label):
                write(folder / "SKILL.md", skill_md("demo", body=body))
                findings = [f for f in self.run_validator(folder) if f.path != "(run)"]
                self.assertEqual([(f.level, f.message) for f in findings], [("WARNING", text) for text in expected])

    def test_scripts_named_in_a_skill_without_scripts(self) -> None:
        # Such a path mostly means a script of the user's project, so it is no reason for a warning.
        path = write(self.root / "demo" / "SKILL.md", skill_md("demo", body="Run `scripts/build.py`.\n"))
        self.assertEqual(self.run_validator(path), [])

    def test_structure_rules(self) -> None:
        no_fm = write(self.root / "a" / "no-fm" / "SKILL.md", "# No frontmatter\n")
        self.assertFinding(self.run_validator(no_fm), "ERROR", "missing YAML frontmatter")
        lower = write(self.root / "b" / "lower" / "skill.md", skill_md("lower"))
        self.assertFinding(self.run_validator(lower.parent), "ERROR", "rename to SKILL.md")
        for frontmatter in ("only text", "- a\n- b"):  # a project's skill loads, a plugin's skill does not
            no_mapping = write(self.root / "c" / "demo" / "SKILL.md", f"---\n{frontmatter}\n---\nBody\n")
            self.assertFinding(self.run_validator(no_mapping), "ERROR", "or loads it without its name and description")
        write(self.root / "skills" / "group" / "inner" / "SKILL.md", skill_md("inner"))
        write(self.root / "skills" / "group" / "bad" / "SKILL.md", skill_md("wrong-name"))
        findings = self.run_validator(self.root / "skills")
        self.assertFinding(findings, "WARNING", "nested in a grouping folder")
        self.assertFinding(findings, "ERROR", "must match its directory")  # nested skills are validated
        self.assertEqual(self.counts["skills"], 2)

    def skill_findings(self, skills: Path, fields: str) -> List[vcc.Finding]:
        """Return the findings about one skill with these fields, checked by its own path."""
        folder = write(skills / "demo" / "SKILL.md", skill_md("demo", extra=fields + "\n")).parent
        return self.run_validator(folder)

    def test_who_may_start_a_skill(self) -> None:
        for fields, level, message in (
                ("user-invocable: 1", "ERROR", "user-invocable must be true or false"),
                ("disable-model-invocation: yes", "ERROR", "disable-model-invocation must be true or false"),
                ("user-invocable: false\ndisable-model-invocation: true", "WARNING", "makes the skill unusable")):
            with self.subTest(fields=fields):
                self.assertFinding(self.skill_findings(self.root / "skills", fields), level, message)

    def test_skill_without_a_name_file_or_body(self) -> None:
        for content, level, message in (
                ("---\ndescription: Use when x.\n---\nBody\n", "ERROR", "'name' is required and must be a string"),
                (skill_md("demo", body=" \n"), "WARNING", "instructions body is empty"),
                (skill_md("demo", body="x\n" * 501), "WARNING", "keep SKILL.md under 500 lines")):
            with self.subTest(message=message):
                folder = write(self.root / "skills" / "demo" / "SKILL.md", content).parent
                self.assertFinding(self.run_validator(folder), level, message)
        validator = vcc.Validator((3, 9))
        validator.validate_skill_dir(self.root)
        self.assertFinding(validator.findings, "ERROR", "missing SKILL.md")

    def test_two_skills_with_one_name(self) -> None:
        for folder in ("demo", "group/demo"):
            write(self.root / "skills" / folder / "SKILL.md", skill_md("demo"))
        self.assertFinding(self.run_validator(self.root / "skills"), "ERROR", "duplicate skill name 'demo' (also in ")

    def test_large_file_in_a_skill(self) -> None:
        folder = write(self.root / "demo" / "SKILL.md", skill_md("demo")).parent
        for size, expected in ((5 * 1024 * 1024, []), (5 * 1024 * 1024 + 1, ["bundled file exceeds 5 MB"])):
            with self.subTest(size=size):
                with open(folder / "model.bin", "wb") as file:
                    file.truncate(size)
                self.assertEqual([f.message for f in self.run_validator(folder)], expected)

    def test_wrong_values_count_more_in_a_plugin(self) -> None:
        plugin, project = self.make_plugin(), self.root / "project" / ".github"
        legacy = self.root / "legacy"
        write(legacy / "plugin.json", json.dumps({"name": "legacy", "version": "1.0.0", "description": "x"}))
        for fields in ("license: 7", "license:", "metadata: {a: 1}", "metadata: [a]", "metadata:",
                       "allowed-tools: [view]"):
            with self.subTest(fields=fields):
                self.assertFinding(self.skill_findings(plugin / "skills", fields), "ERROR",
                                   "does not load the skill from an Agent Plugins plugin")
                for skills in (project / "skills", legacy / "skills", plugin / ".github" / "skills"):
                    findings = self.skill_findings(skills, fields)
                    self.assertEqual([f.level for f in findings], ["WARNING"])

    def test_wrong_values_that_count_everywhere(self) -> None:
        for fields in ("compatibility:", "allowed-tools:", "allowed-tools: 7", "allowed-tools: [7]",
                       "argument-hint: 0", "argument-hint: [x]"):
            with self.subTest(fields=fields):
                self.assertEqual([f.level for f in self.skill_findings(self.root / "skills", fields)], ["ERROR"])
        self.assertEqual(self.skill_findings(self.root / "skills", "argument-hint:"), [])

    def test_grouping_folder_in_a_plugin(self) -> None:
        plugin = self.make_plugin()
        write(plugin / "skills" / "group" / "deep" / "SKILL.md", skill_md("deep"))
        for given in (plugin, plugin / "skills"):
            with self.subTest(given=given.name):
                self.assertFinding(self.run_validator(given), "ERROR", "nested in a grouping folder")

    def test_skill_inside_another_skill_is_reported(self) -> None:
        outer = self.root / "skills" / "outer"
        write(outer / "SKILL.md", skill_md("outer"))
        write(outer / "more" / "inner" / "SKILL.md", skill_md("inner"))
        write(outer / "assets" / "template" / "SKILL.md", skill_md("template"))  # material, not a skill
        findings = self.run_validator(self.root / "skills")
        self.assertEqual([(f.level, Path(f.path)) for f in findings], [("WARNING", Path("outer/more/inner"))])
        self.assertFinding(findings, "WARNING", "inside another skill's folder")
        self.assertEqual(self.counts["skills"], 1)

    def test_indicator_led_description_is_an_error(self) -> None:
        path = write(self.root / "a" / "tick" / "SKILL.md",
                     "---\nname: tick\ndescription: `code` skill for things\n---\nBody\n")
        self.assertFinding(self.run_validator(path), "ERROR", "cannot start an unquoted value")

    def test_trailing_space_delimiters_and_crlf(self) -> None:
        path = write(self.root / "a" / "crlf" / "SKILL.md", "")
        path.write_bytes(b"--- \r\nname: crlf\r\ndescription: \"Use when testing CRLF.\"\r\n---\r\nBody\r\n")
        self.assertNoErrors(self.run_validator(path))

    def test_description_length_counts_utf16_units(self) -> None:
        emoji = "\U0001F600"  # one code point, two UTF-16 code units
        description = "Use when " + emoji * 10 + "x" * (1015 - 9 - 10)
        self.assertEqual(len(description), 1015)
        path = write(self.root / "a" / "wide" / "SKILL.md", skill_md("wide", description))
        self.assertFinding(self.run_validator(path), "ERROR", "UTF-16 code units")

    def test_bom_in_markdown_warns(self) -> None:
        path = write(self.root / "a" / "bom" / "SKILL.md", "")
        path.write_bytes(b"\xef\xbb\xbf" + skill_md("bom").encode())
        findings = self.run_validator(path)
        self.assertFinding(findings, "WARNING", "byte-order mark")
        self.assertNoErrors(findings)

    def test_one_unreadable_skill_does_not_hide_the_others(self) -> None:
        write(self.root / "skills" / "a" / "SKILL.md", skill_md("a", "Use when \\ud83d\\ude80 flies."))
        write(self.root / "skills" / "b" / "SKILL.md", skill_md("other"))
        findings = self.run_validator(self.root / "skills")
        self.assertFinding(findings, "ERROR", "stands for no character")
        self.assertFinding(findings, "ERROR", "must match its directory name")

    def test_unsupported_yaml_is_a_warning(self) -> None:
        path = write(self.root / "a" / "anchor" / "SKILL.md",
                     "---\nname: &n anchor\ndescription: \"Use when anchors.\"\n---\nBody\n")
        findings = self.run_validator(path)
        self.assertFinding(findings, "WARNING", "does not parse")
        self.assertNoErrors(findings)

    def test_optional_fields(self) -> None:
        extra = 'compatibility: "' + "x" * 501 + '"\nallowed-tools: shell\nflavor: mint\n'
        path = write(self.root / "a" / "opts" / "SKILL.md", skill_md("opts", extra=extra))
        findings = self.run_validator(path)
        self.assertFinding(findings, "ERROR", "compatibility must be")
        self.assertFinding(findings, "WARNING", "pre-approves shell")
        self.assertFinding(findings, "WARNING", "unknown frontmatter field 'flavor'")

    def test_links(self) -> None:
        body = ("[missing](references/nope.md) [web](https://example.com) [anchor](#x) "
                "`[code](not/a/link.md)`\n")
        path = write(self.root / "a" / "links" / "SKILL.md", skill_md("links", body=body))
        findings = self.run_validator(path)
        errors = [f for f in findings if f.level == "ERROR"]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("references/nope.md", errors[0].message)

    def link_findings(self, body: str) -> List[vcc.Finding]:
        folder = self.root / "a" / "links"
        for name in ("references/my guide.md", "notes(1).md"):
            write(folder / name, "x")
        return self.run_validator(write(folder / "SKILL.md", skill_md("links", body=body)))

    def test_links_that_are_right_or_only_examples(self) -> None:
        for body in ("[x](references/my%20guide.md#part)", "[x](<references/my guide.md>)", "[x](notes(1).md 'title')",
                     "[x](mailto:me@example.com)", "[x](references)", "<!-- [x](old.md)\n[x](old.md) -->",
                     "~~~markdown\n[x](made-up.md)\n~~~", "- ```\n  [x](made-up.md)\n  ```",
                     "> ```\n> [x](made-up.md)\n> ```", "````\n```\n[x](made-up.md)\n```\n[x](made-up.md)\n````",
                     "``[x](made-up.md) with ` inside``", "```\n[x](made-up.md)", "<!-- [x](made-up.md)"):
            with self.subTest(body=body):
                self.assertEqual(self.link_findings(body + "\n"), [])

    def test_broken_links_between_the_examples(self) -> None:
        for before in ("", "```\n[x](a.md)\n```\n", "<!-- [x](a.md)\n-->\n", "~~~\n```\n~~~\n",
                       "1. ```\n   x\n   ```\n", "```x``` `y`\n"):
            for link in ("[x](nope.md)", "[`code`](nope.md)", "[x](<nope.md>)", "[x](nope.md#part)"):
                with self.subTest(before=before, link=link):
                    findings = self.link_findings(before + link + "\n")
                    self.assertEqual([(f.level, f.line) for f in findings], [("ERROR", 6 + before.count("\n"))])
                    self.assertIn("'nope.md' does not exist", findings[0].message)

    def test_names_too_long_for_the_file_system(self) -> None:
        name = "x" * 300 + ".md"
        self.assertFinding(self.link_findings(f"[x]({name})\n"), "ERROR", "does not exist")
        write(self.root / "a" / "links" / "scripts" / "tool.py", '"""x"""\n')
        findings = self.link_findings(f"Run scripts/tool.py, then scripts/{'x' * 300}.py.\n")
        self.assertFinding(findings, "WARNING", "is not in the skill's folder")

    def test_absolute_links(self) -> None:
        for target in ("/etc/hosts", "C:\\docs\\a.md", "c:/docs/a.md"):
            with self.subTest(target=target):
                self.assertFinding(self.link_findings(f"[x]({target})\n"), "WARNING", "absolute local path")

    def test_python_floor_above_running_interpreter_is_not_an_error(self) -> None:
        folder = self.root / "a" / "future"
        write(folder / "SKILL.md", skill_md("future"))
        write(folder / "scripts" / "tool.py", "match 1:\n    case 1:\n        pass\n")
        validator = vcc.Validator((3, 99))
        validator.validate_path(folder)
        validator.finish()
        self.assertEqual([f for f in validator.findings if f.level == "ERROR"], [])
        self.assertTrue(any("not syntax-checked" in f.message for f in validator.findings))

    def test_note_says_what_the_python_check_does_not_find(self) -> None:
        folder = self.root / "a" / "library"
        write(folder / "SKILL.md", skill_md("library"))
        write(folder / "scripts" / "tool.py", "import tomllib\n")  # valid syntax, but missing before Python 3.11
        for floor in ((3, 9), sys.version_info[:2]):
            with self.subTest(floor=floor):
                validator = vcc.Validator(floor)
                validator.validate_path(folder)
                validator.finish()
                self.assertFinding(validator.findings, "INFO", "only the syntax")
                self.assertFinding(validator.findings, "INFO",
                                   "run each script's tests under Python {}.{}".format(*floor))

    def test_nul_byte_script_reports_instead_of_crashing(self) -> None:
        folder = self.root / "a" / "nul"
        write(folder / "SKILL.md", skill_md("nul"))
        (folder / "scripts").mkdir()
        (folder / "scripts" / "bad.py").write_bytes(b"x = 1\x00\n")
        self.assertFinding(self.run_validator(folder), "ERROR", "Python syntax error")

    def test_python_scripts_checked_against_minimum(self) -> None:
        folder = self.root / "a" / "scripted"
        write(folder / "SKILL.md", skill_md("scripted"))
        write(folder / "scripts" / "new_syntax.py", "match 1:\n    case 1:\n        pass\n")
        write(folder / "scripts" / "escapes.py", "PATTERN = '\\d+'\n")
        findings = self.run_validator(folder)
        newer = [f for f in findings if "new_syntax.py" in f.path]
        self.assertTrue(newer and newer[0].level in ("ERROR", "WARNING"), findings)
        self.assertTrue(any("escapes.py" in f.path and "escape" in f.message for f in findings),
                        findings)


class AgentTests(ValidatorCase):
    def agent(self, frontmatter: str, body: str = "# Agent\n\nWork.\n", name: str = "demo-agent"):
        plugin = self.make_plugin()
        write(plugin / "com.github.copilot" / "agents" / f"{name}.agent.md", agent_md(frontmatter, body))
        return self.run_validator(plugin)

    def test_valid_agent(self) -> None:
        findings = self.agent('description: "Reviews things."\n'
                              'tools: ["read", "search", "Grep", "Glob", "execute"]')
        self.assertEqual(findings, [])
        self.assertEqual(self.counts["agents"], 1)

    def test_required_description(self) -> None:
        for number, fields in enumerate(("name: x", "description:", "description: 7", "description: [x]")):
            with self.subTest(fields=fields):
                findings = self.agent(fields, name=f"case-{number}")
                self.assertFinding(findings, "ERROR", "'description' is required; Copilot skips agents without it")
        for number, fields in enumerate(('description: ""', 'description: " "')):  # Copilot CLI loads such an agent
            with self.subTest(fields=fields):
                findings = [f for f in self.agent(fields, name=f"empty-{number}") if f"empty-{number}." in f.path]
                self.assertEqual([f.level for f in findings], ["ERROR"])
                self.assertIn("description is empty", findings[0].message)

    def test_field_rules(self) -> None:
        findings = self.agent("description: x\ninfer: false\ntarget: everywhere\n"
                              "user-invocable: yes\nreasoning-effort: extreme\nsparkle: 1")
        self.assertFinding(findings, "WARNING", "'infer' is retired")
        self.assertFinding(findings, "ERROR", "target must be")
        self.assertFinding(findings, "ERROR", "user-invocable must be true or false")
        self.assertFinding(findings, "WARNING", "reasoning-effort should be")
        self.assertFinding(findings, "WARNING", "unknown frontmatter field 'sparkle'")
        findings = self.agent("description: x\ntarget: vscode", name="t2")
        self.assertFinding(findings, "WARNING", "Copilot CLI ignores the field")

    def test_tools(self) -> None:
        findings = self.agent('description: x\ntools: ["read", "search", "codebase"]')
        self.assertFinding(findings, "INFO", "before 1.0.107")
        self.assertFinding(findings, "WARNING", "'codebase' is not a documented")
        self.assertFinding(self.agent("description: x\ntools: 7", name="t2"), "ERROR",
                           "tools must be a list")

    def test_search_alone_passes_strict(self) -> None:
        findings = self.agent('description: x\ntools: ["read", "search"]')
        self.assertEqual([f for f in findings if f.level != "INFO"], [])

    def agent_findings(self, number: int, fields: str) -> List[vcc.Finding]:
        """Return only the findings about one more agent with these fields."""
        name = f"case-{number}"
        return [f for f in self.agent(f"description: x\n{fields}", name=name) if f"{name}." in f.path]

    def test_fields_with_a_value_of_the_wrong_kind(self) -> None:
        cases = (("argument-hint: [x]", "argument-hint must be a string"), ("agents: x", "agents must be a list of"),
                 ("handoffs: x", "handoffs must be a list of mappings"),
                 ("handoffs:\n  - {label: a, agent: b, prompt: c, send: 1}", "handoffs[0].send must be true or false"),
                 ("mcp-servers: [x]", "mcp-servers must be a mapping"),
                 ("mcp-servers: {api: x}", "mcp-servers.api must be a mapping"))
        for number, (fields, message) in enumerate(cases):
            with self.subTest(fields=fields):
                self.assertFinding(self.agent_findings(number, fields), "ERROR", message)

    def test_fields_that_are_valid_but_surprise(self) -> None:
        cases = (("name: Other", "INFO", "is a display name; the agent ID is 'case-0'"),
                 ("user-invocable: false\ndisable-model-invocation: true", "WARNING", "the agent unusable"),
                 ("tools: []", "INFO", "so the agent has no tools"),
                 ('tools: ["*", read]', "INFO", "'*' already grants every tool"),
                 ("hooks: {sessionStart: []}", "INFO", "only the shape of hooks is checked"),
                 ("mcp-servers: {}", "INFO", "is not used by VS Code and other IDEs"))
        for number, (fields, level, message) in enumerate(cases):
            with self.subTest(fields=fields):
                self.assertFinding(self.agent_findings(number, fields), level, message)

    def test_agent_without_instructions(self) -> None:
        self.assertFinding(self.agent("description: x", body="\n"), "WARNING", "agent instructions body is empty")

    def test_two_agents_with_one_id(self) -> None:
        for name in ("helper.agent.md", "helper.md"):
            write(self.root / "agents" / name, agent_md("description: x"))
        self.assertFinding(self.run_validator(self.root / "agents"), "ERROR", "duplicate agent ID 'helper' (also ")

    def test_values_that_keep_the_agent_from_loading(self) -> None:
        cases = ("name:", "name: 7", "model:", "model: 7", "model: []", "model: [7]", 'model: [x, ""]',
                 "infer: text", "infer:",
                 "strict-tools-list: text", "skills: demo", "skills:", 'skills: ["demo", 7]',
                 "model-policy: nonsense", "model-policy:", "reasoning-effort: 7", "reasoning-effort:",
                 "hooks: text", "hooks:", "hooks: {SessionStart: 7}", "hooks: {SessionStart: [7]}",
                 "github: text", "github:", "github: {toolsets: repos}", "github: {toolsets: [7]}",
                 "github: {permissions: 7}", "github: {permissions: {contents: 7}}")
        for number, fields in enumerate(cases):
            with self.subTest(fields=fields):
                self.assertFinding(self.agent_findings(number, fields), "ERROR",
                                   f"{fields.split(':')[0]} must be ")
                self.assertFinding(self.agent_findings(number, fields), "ERROR", "does not load the agent")

    def test_values_that_the_cli_accepts(self) -> None:
        cases = ('skills: ["demo", "plugin:demo"]', "model: x\nmodel-policy: preferred", "model: [x, y]", 'model: ""',
                 "strict-tools-list: true", "reasoning-effort: max", "github: {}",
                 "github: {toolsets: [repos], permissions: {contents: read}}", "hooks: {}", "mcp-servers:",
                 "hooks:\n  SessionStart:\n    - type: command\n      command: ./start.sh")
        for number, fields in enumerate(cases):
            with self.subTest(fields=fields):
                self.assertEqual([f for f in self.agent_findings(number, fields) if f.level != "INFO"], [])

    def test_fields_that_the_cli_ignores_get_a_note(self) -> None:
        cases = ("argument-hint: x", "agents: [x]", "advancedOptions: {}", 'metadata: {owner: "x"}',
                 "handoffs:\n  - label: Go\n    agent: x\n    prompt: y")
        for number, fields in enumerate(cases):
            with self.subTest(fields=fields):
                findings = self.agent_findings(number, fields)
                self.assertFinding(findings, "INFO", "Copilot CLI ignores it")
                self.assertEqual([f for f in findings if f.level != "INFO"], [])

    def test_body_limit_and_file_names(self) -> None:
        findings = self.agent("description: x", body="a" * 30001)
        self.assertFinding(findings, "ERROR", "at most 30000")
        plugin = self.root / "plugin"
        write(plugin / "com.github.copilot" / "agents" / "bad name.agent.md", agent_md("description: x"))
        write(plugin / "com.github.copilot" / "agents" / "Upper_Case.agent.md", agent_md("description: y"))
        findings = self.run_validator(plugin)
        self.assertFinding(findings, "ERROR", "may contain only letters")
        self.assertFinding(findings, "WARNING", "lowercase, hyphenated")

    def test_wrong_types_report_instead_of_crashing(self) -> None:
        findings = self.agent("description: x\nreasoning-effort: [high]\nmcp-servers:\n"
                              "  api:\n    type: local\n    env: [A, B]")
        self.assertFinding(findings, "ERROR", "reasoning-effort must be a string")
        self.assertFinding(findings, "ERROR", "headers and env must map names to text")

    def test_indicator_led_agent_description(self) -> None:
        self.assertFinding(self.agent("description: `code` agent"), "ERROR",
                           "cannot start an unquoted value")

    def test_agent_in_a_subfolder_of_a_project(self) -> None:
        agents = self.root / ".github" / "agents"
        write(agents / "reviewer.agent.md", "---\ndescription: x\n---\n\nBody.\n")
        write(agents / "team" / "reviewer.agent.md", "---\ndescription: x\n---\n\nBody.\n")
        write(agents / "team" / "broken.agent.md", "---\nname: Broken\n---\n\nBody.\n")
        for given in (self.root, agents):
            with self.subTest(given=given.name):
                findings = self.run_validator(given)
                self.assertEqual(self.counts["agents"], 3)
                self.assertFinding(findings, "INFO", "starts this agent as 'team--reviewer'")
                self.assertEqual([(f.level, Path(f.path).name) for f in findings if f.level != "INFO"],
                                 [("ERROR", "broken.agent.md")])  # it has no description

    def test_agent_in_a_subfolder_of_a_plugin(self) -> None:
        text = "---\ndescription: x\n---\n\nBody.\n"
        modern = self.make_plugin()
        write(modern / "com.github.copilot" / "agents" / "team" / "lost.agent.md", text)
        legacy = self.root / "legacy"
        write(legacy / "agents" / "team" / "lost.agent.md", text)
        for listed, errors in ((None, 1), (["agents/", "agents/team/"], 0)):
            manifest = {"name": "legacy", "version": "1.0.0", "description": "x"}
            write(legacy / "plugin.json", json.dumps(dict(manifest, agents=listed) if listed else manifest))
            with self.subTest(listed=listed):
                lost = [f for f in self.run_validator(legacy) if "does not load agents from subfolders" in f.message]
                self.assertEqual(len(lost), errors)
        for given in (modern, modern / "com.github.copilot" / "agents"):
            with self.subTest(given=given.name):
                self.assertFinding(self.run_validator(given), "ERROR", "does not load agents from subfolders")

    def test_notes_in_a_subfolder_are_not_agents(self) -> None:
        text = "---\ndescription: x\n---\n\nBody.\n"
        agents = self.root / ".github" / "agents"
        legacy = self.root / "legacy"
        write(legacy / "plugin.json", json.dumps({"name": "legacy", "version": "1.0.0", "description": "x"}))
        for folder in (agents, legacy / "agents"):
            write(folder / "reviewer.agent.md", text)
            write(folder / "references" / "checklist.md", "# Checklist\n")
        for given in (self.root, legacy):
            with self.subTest(given="project" if given is self.root else "plugin"):
                self.assertEqual(self.run_validator(given), [])
                self.assertEqual(self.counts["agents"], 1)

    def test_incomplete_mcp_server_keeps_the_agent_from_loading(self) -> None:
        local, remote = "'command' (text), 'args' (a list)", "'url' (text)"
        cases = (('{command: x, args: []}', local), ('{type: local, command: x, tools: ["*"]}', local),
                 ('{type: stdio, args: [], tools: ["*"]}', local), ('{command: x, args: [7], tools: ["*"]}', local),
                 ('{command: x, args: [], tools: "*"}', local), ('{type: http, url: "https://x.example"}', remote),
                 ('{type: sse, tools: ["*"]}', remote),
                 ('{type: streamable-http, url: "https://x.example", tools: ["*"]}', "type 'local', 'stdio', 'http'"),
                 ('{command: x, args: [], tools: ["*"], env: {PORT: 80}}', "headers and env must map names to text"),
                 ('{command: x, args: [], tools: ["*"], timeout: "30000"}', "timeout must be a number"),
                 ('{command: x, args: [], tools: ["*"], cwd: 7}', "cwd must be text"))
        for number, (entry, fragment) in enumerate(cases):
            with self.subTest(entry=entry):
                findings = self.agent_findings(number, f"mcp-servers:\n  api: {entry}")
                self.assertFinding(findings, "ERROR", fragment)
                self.assertFinding(findings, "ERROR", "does not load the agent")

    def test_complete_mcp_servers(self) -> None:
        cases = ('{command: x, args: ["-y"], tools: ["*"], env: {PORT: "80", KEY: "${KEY}"}, cwd: ".", timeout: 30000}',
                 '{type: http, url: "https://x.example", tools: [], headers: {A: "b"}}')
        for number, entry in enumerate(cases):
            with self.subTest(entry=entry):
                findings = self.agent_findings(number, f"mcp-servers:\n  api: {entry}")
                self.assertEqual([f for f in findings if f.level != "INFO"], [])

    def test_mcp_servers_example_in_the_reference(self) -> None:
        text = REFERENCE.read_text(encoding="utf-8")
        example, = re.findall(r"^```yaml\n(mcp-servers:\n.*?)\n```$", text, re.DOTALL | re.MULTILINE)
        self.assertEqual([f for f in self.agent_findings(0, example) if f.level != "INFO"], [])
        keys = re.findall(r"^    (?!type:)\w+: .*\n?", example, re.MULTILINE)
        self.assertEqual(len(keys), 5)  # command, args and tools; url and tools
        for number, line in enumerate(keys, 1):
            with self.subTest(without=line.strip()):  # the reference says that each of these keys is needed
                head, tail = example.rsplit(line, 1) if number > 3 else example.split(line, 1)
                self.assertFinding(self.agent_findings(number, head + tail), "ERROR", "does not load the agent")

    def test_references_to_secrets(self) -> None:
        forms = ("$COPILOT_MCP_KEY", "${COPILOT_MCP_KEY}", "${COPILOT_MCP_KEY:-none}", "Bearer $COPILOT_MCP_KEY",
                 "${{ secrets.COPILOT_MCP_KEY }}", "${{ vars.COPILOT_MCP_KEY }}", "${input:key}")
        web = '{type: http, url: "https://x.example", tools: ["*"], headers: {Authorization: "VALUE"}}'
        own = '{command: x, args: [], tools: ["*"], env: {API_KEY: "VALUE"}}'
        for number, value in enumerate(forms + ("Bearer abc", "COPILOT_MCP_KEY")):  # the last two are plain text
            servers = f"mcp-servers:\n  web: {web}\n  own: {own}".replace("VALUE", value)
            with self.subTest(value=value):
                errors = [f.message for f in self.agent_findings(number, servers) if f.level != "INFO"]
                self.assertEqual(len(errors), 0 if value in forms else 2, errors)

    def test_which_names_are_those_of_secrets(self) -> None:
        for names, expected in ((("API_TOKEN", "accessToken", "OPENAI_API_KEY", "apikey", "SECRET_KEY", "DB_PASSWORD",
                                  "TOKENS_SECRET"), 1),
                                (("MAX_TOKENS", "TOKENIZER_LANG", "API_KEY_FILE", "TOKEN_URL", "SECRETS_DIR",
                                  "PASSWORD_PATH"), 0)):
            for number, name in enumerate(names):
                with self.subTest(name=name):
                    fields = ('mcp-servers:\n  s: {type: local, command: run, args: [], tools: ["*"], '
                              f'env: {{{name}: "4096"}}}}')
                    errors = [f.message for f in self.agent_findings(number, fields) if f.level == "ERROR"]
                    self.assertEqual(len(errors), expected, errors)

    def test_handoffs_need_label_agent_and_prompt(self) -> None:
        entry = {"label": "Go", "agent": "reviewer", "prompt": "Review it."}
        for number, missing in enumerate([None, *entry]):
            keys = ", ".join(f"{key}: {value}" for key, value in entry.items() if key != missing)
            with self.subTest(missing=missing):
                findings = self.agent_findings(number, f"handoffs:\n  - {{{keys}}}")
                if missing is None:
                    self.assertNoErrors(findings)
                else:
                    self.assertFinding(findings, "ERROR", "handoffs[0] needs")

    def test_handoffs_and_mcp(self) -> None:
        findings = self.agent(
            "description: x\nhandoffs:\n  - label: Go\nmcp-servers:\n  api:\n    type: http\n"
            "    url: https://example.com\n    headers:\n      Authorization: Bearer abc\n"
            "    env:\n      API_TOKEN: literal-secret")
        self.assertFinding(findings, "ERROR", "handoffs[0] needs")
        self.assertFinding(findings, "ERROR", "carries credentials")
        self.assertFinding(findings, "ERROR", "looks like a literal secret")


class PluginTests(ValidatorCase):
    def test_agent_plugins_closed_schema(self) -> None:
        plugin = self.make_plugin({"$schema": AP1, "name": "Bad_Name", "agents": "agents/"})
        write(plugin / "agents" / "root.agent.md", agent_md("description: x"))
        findings = self.run_validator(plugin)
        self.assertFinding(findings, "ERROR", "field 'agents' is not allowed")
        self.assertFinding(findings, "ERROR", "must be 1-64 lowercase")
        self.assertFinding(findings, "ERROR", "only from com.github.copilot/agents/")

    def test_bom_in_plugin_json_warns(self) -> None:
        plugin = self.make_plugin()
        manifest = plugin / "plugin.json"
        manifest.write_bytes(b"\xef\xbb\xbf" + manifest.read_bytes())
        findings = self.run_validator(plugin)
        self.assertFinding(findings, "WARNING", "byte-order mark")
        self.assertNoErrors(findings)

    def test_legacy_and_unknown_schema(self) -> None:
        plugin = self.make_plugin({"name": "legacy-demo"})
        write(plugin / "com.github.copilot" / "agents" / "x.agent.md", agent_md("description: x"))
        self.assertFinding(self.run_validator(plugin), "WARNING", "legacy manifests load agents")
        for schema in ("https://example.com/plugin.schema.json", AP1.replace("https", "http"), AP1 + "/", AP1_MCP, 7):
            with self.subTest(schema=schema):
                self.make_plugin({"$schema": schema, "name": "other"})
                self.assertFinding(self.run_validator(plugin), "WARNING", "unrecognized $schema")

    def make_legacy_plugin(self, place: str = "plugin.json", **fields: Any) -> Path:
        """Write a plugin with agents a and b, skills s, t and u, and these fields in its plugin.json."""
        plugin = self.root / "legacy"
        write(plugin / place, json.dumps(dict({"name": "legacy", "version": "1.0.0", "description": "x"}, **fields)))
        for agent in ("agents/a", "custom/b"):
            write(plugin / f"{agent}.agent.md", agent_md("description: x"))
        for skill in ("skills/s", "custom/t", "skills/group/u"):
            write(plugin / skill / "SKILL.md", skill_md(skill.split("/")[-1]))
        return plugin

    def test_places_that_a_legacy_manifest_names(self) -> None:
        for fields, agents, skills in (  # what Copilot CLI 1.0.95 to 1.0.129 loads
                ({}, 1, 2), ({"agents": None, "skills": ""}, 1, 2), ({"agents": [], "skills": []}, 0, 0),
                ({"agents": "agents/a.agent.md"}, 1, 2), ({"agents": ["./custom/b.agent.md", "agents"]}, 2, 2),
                ({"agents": "custom/"}, 1, 2), ({"skills": ["skills/s"]}, 1, 1), ({"skills": "custom"}, 1, 1),
                ({"skills": ["skills", "skills/s", "custom/t/"]}, 1, 3), ({"skills": "./"}, 1, 3)):
            with self.subTest(fields=fields):
                self.assertNoErrors(self.run_validator(self.make_legacy_plugin(**fields)))
                self.assertEqual((self.counts["agents"], self.counts["skills"]), (agents, skills))

    def test_places_from_which_nothing_loads(self) -> None:
        write(self.root / "outside" / "x.agent.md", agent_md("description: x"))
        for key, values in {"agents": (7, {}, ["agents", 7], "nowhere", ["agents/none.agent.md"], "../outside",
                                       "plugin.json", str(self.root / "outside"), "x" * 300),
                            "skills": (7, {}, ["skills", 7], "nowhere", ["skills/s/SKILL.md"], "../outside", "x" * 300)}.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    findings = self.run_validator(self.make_legacy_plugin(**{key: value}))
                    self.assertFinding(findings, "ERROR", f"loads no {key} from it and prints no message")
                    self.assertEqual(self.counts[key], 0)

    def test_a_missing_place_does_not_hide_the_others(self) -> None:
        findings = self.run_validator(self.make_legacy_plugin(agents=["nowhere", "custom"]))
        self.assertFinding(findings, "ERROR", "agents names 'nowhere'")
        self.assertEqual(self.counts["agents"], 1)

    def test_every_place_of_plugin_json(self) -> None:
        for place in (".plugin/plugin.json", ".github/plugin/plugin.json", ".claude-plugin/plugin.json"):
            plugin = self.make_legacy_plugin(place)
            for given in (plugin, plugin / place):
                with self.subTest(place=place, given=given.name):
                    self.assertNoErrors(self.run_validator(given))
                    self.assertEqual((self.counts["plugins"], self.counts["agents"], self.counts["skills"]), (1, 1, 2))
            (plugin / place).unlink()

    def test_agent_plugins_manifest_belongs_at_the_root(self) -> None:
        plugin = self.root / "plugin"
        write(plugin / ".claude-plugin" / "plugin.json", json.dumps({"$schema": AP1, "name": "demo"}))
        self.assertFinding(self.run_validator(plugin), "ERROR", "must be the plugin.json at the plugin's root")

    def test_which_of_two_manifests_counts(self) -> None:
        plugin = self.make_legacy_plugin(agents="custom")
        write(plugin / ".plugin" / "plugin.json", json.dumps({"name": "legacy", "agents": "nowhere"}))
        self.assertFinding(self.run_validator(plugin), "ERROR", "agents names 'nowhere'")
        write(plugin / "plugin.json", json.dumps({"$schema": AP1, "name": "demo"}))
        self.assertEqual([f for f in self.run_validator(plugin) if "nowhere" in f.message], [])

    def test_skill_at_the_root_of_a_plugin(self) -> None:
        legacy = self.root / "legacy"
        write(legacy / "plugin.json", json.dumps({"name": "legacy"}))
        write(legacy / "SKILL.md", skill_md("legacy"))
        self.assertEqual(self.run_validator(legacy), [])
        self.assertEqual(self.counts["skills"], 1)
        findings = self.run_validator(self.make_legacy_plugin())  # now it has a skills folder, too
        self.assertFinding(findings, "WARNING", "ignores a SKILL.md at the root")
        self.assertEqual([f for f in findings if "inside another skill" in f.message], [])
        self.assertEqual(self.counts["skills"], 2)
        plugin = self.make_plugin()
        write(plugin / "SKILL.md", skill_md("plugin"))
        self.assertFinding(self.run_validator(plugin), "WARNING", "no root SKILL.md fallback")
        self.assertEqual(self.counts["skills"], 0)

    def test_agent_plugins_1_1(self) -> None:
        plugin = self.make_plugin({"$schema": AP1_1, "name": "demo", "displayName": "Demo",
                                   "privacyPolicyUrl": "https://example.com/privacy",
                                   "termsOfServiceUrl": "https://example.com/terms"})
        write(plugin / "com.github.copilot" / "agents" / "helper.agent.md", agent_md("description: x"))
        write(plugin / "hooks.json", "{}")  # a portable component since 1.1
        findings = self.run_validator(plugin)
        self.assertEqual([f for f in findings if f.level != "INFO"], [])
        self.assertFinding(findings, "INFO", "VS Code documents only Agent Plugins 1.0")
        self.assertEqual(self.counts["agents"], 1)

    def test_manifest_values_of_the_wrong_kind(self) -> None:
        author, keywords, extensions = "author may contain only", "keywords must be a list", "extensions must map"
        for fields, message in (({"name": MISSING}, "'name' is required"), ({"name": 7}, "'name' is required"),
                                ({"author": "me"}, author), ({"author": {"name": "x", "phone": "7"}}, author),
                                ({"keywords": "x"}, keywords), ({"keywords": [7]}, keywords),
                                ({"extensions": []}, extensions), ({"extensions": {"com.example": 7}}, extensions)):
            with self.subTest(fields=fields):
                manifest = dict({"$schema": AP1, "name": "demo"}, **fields)
                self.make_plugin({key: value for key, value in manifest.items() if value is not MISSING})
                self.assertFinding(self.run_validator(self.root / "plugin"), "ERROR", message)

    def test_legacy_manifest_with_a_wrong_name_or_an_unknown_field(self) -> None:
        for name in (None, 7, "Bad_Name", "n" * 65):
            with self.subTest(name=name):
                self.assertFinding(self.run_validator(self.make_legacy_plugin(name=name)), "ERROR",
                                   "'name' is required: 1-64 lowercase letters")
        findings = self.run_validator(self.make_legacy_plugin(flavor="mint"))
        self.assertFinding(findings, "WARNING", "unknown plugin.json field 'flavor'")

    def test_text_fields_must_be_text(self) -> None:
        for field in ("version", "displayName", "privacyPolicyUrl", "termsOfServiceUrl"):
            with self.subTest(field=field):
                plugin = self.make_plugin({"$schema": AP1_1, "name": "demo", field: 7})
                self.assertFinding(self.run_validator(plugin), "ERROR", f"{field} must be a string")

    def test_fields_and_hooks_of_1_1_do_not_count_in_1_0(self) -> None:
        plugin = self.make_plugin({"$schema": AP1, "name": "demo", "displayName": "Demo"})
        write(plugin / "hooks.json", "{}")
        findings = self.run_validator(plugin)
        self.assertFinding(findings, "ERROR", "field 'displayName' is not allowed")
        self.assertFinding(findings, "WARNING", "it is ignored at the root")

    def test_unknown_agent_plugins_version_is_an_error(self) -> None:
        for version in ("9.9.9", "1.1"):
            with self.subTest(version=version):
                plugin = self.make_plugin({"$schema": AP1.replace("1.0.0", version), "name": "demo"})
                write(plugin / "com.github.copilot" / "agents" / "helper.agent.md", agent_md("description: x"))
                findings = self.run_validator(plugin)
                self.assertFinding(findings, "ERROR", "loads nothing from this plugin")
                self.assertEqual([f for f in findings if "legacy" in f.message], [])
                self.assertEqual(self.counts["agents"], 1)

    def test_mcp_json_needs_the_version_of_plugin_json(self) -> None:
        servers = {"s": {"type": "stdio", "command": "tool"}}
        for plugin_schema, right, wrong in ((AP1, AP1_MCP, AP1_1_MCP), (AP1_1, AP1_1_MCP, AP1_MCP)):
            with self.subTest(plugin_schema=plugin_schema):
                plugin = self.make_plugin({"$schema": plugin_schema, "name": "demo"})
                write(plugin / "mcp.json", json.dumps({"$schema": right, "mcpServers": servers}))
                self.assertNoErrors(self.run_validator(plugin))
                write(plugin / "mcp.json", json.dumps({"$schema": wrong, "mcpServers": servers}))
                self.assertFinding(self.run_validator(plugin), "ERROR", right)

    def test_mcp_json(self) -> None:
        plugin, web = self.make_plugin(), {"type": "sse", "url": "https://example.com"}
        for server, message in (({"type": "stdio", "command": "../escape"}, "command must be a bare executable name"),
                                ({"type": "streamable-http", "url": "http://example.com"}, "url must use HTTPS"),
                                ({"type": "local", "command": "x"}, "type must be stdio, streamable-http, or sse"),
                                ("x", "type must be stdio, streamable-http, or sse"),
                                (dict(web, headers=["X: 1"]), "headers must be a mapping"),
                                (dict(web, headers={"Authorization": "Bearer x"}), "must not carry credentials")):
            with self.subTest(server=server):
                write(plugin / "mcp.json", json.dumps({"$schema": AP1_MCP, "mcpServers": {"s": server}}))
                self.assertFinding(self.run_validator(plugin), "ERROR", message)

    def test_mcp_file_with_a_dot(self) -> None:
        plugin = self.make_plugin()
        write(plugin / ".mcp.json", "{}")
        self.assertFinding(self.run_validator(plugin), "WARNING", ".mcp.json is ignored")


class MarketplaceTests(ValidatorCase):
    def list_plugin(self, entry: Optional[dict] = None, **fields: Any) -> List[vcc.Finding]:
        """Check a marketplace that lists ./plugin, with these changes of the entry and of the file's own fields."""
        listed = dict({"name": "demo", "source": "./plugin"}, **entry or {})
        market = dict({"name": "market", "owner": {"name": "Team"},
                       "plugins": [{key: value for key, value in listed.items() if value is not MISSING}]}, **fields)
        write(self.root / ".github" / "plugin" / "marketplace.json",
              json.dumps({key: value for key, value in market.items() if value is not MISSING}))
        return self.run_validator(self.root)

    def test_fields_that_make_the_cli_reject_the_marketplace(self) -> None:
        self.make_plugin()
        for field, values in BAD_MARKET_FIELDS.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertFinding(self.list_plugin(**{field: value}), "ERROR", f"'{field}'")
        for field, values in BAD_ENTRY_FIELDS.items():
            for value in values:
                with self.subTest(entry_field=field, value=value):
                    self.assertFinding(self.list_plugin({field: value}), "ERROR", f"plugins[0].{field}")

    def test_fields_that_the_cli_accepts(self) -> None:
        self.make_plugin()
        for field, values in GOOD_MARKET_FIELDS.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertNoErrors(self.list_plugin(**{field: value}))
        for field, values in GOOD_ENTRY_FIELDS.items():
            for value in values:
                with self.subTest(entry_field=field, value=value):
                    self.assertNoErrors(self.list_plugin({field: value}))

    def test_marketplace_without_plugins(self) -> None:
        findings = self.list_plugin(plugins=[])
        self.assertFinding(findings, "WARNING", "lists no plugins")
        self.assertNoErrors(findings)

    def test_untidy_names_get_a_warning(self) -> None:
        self.make_plugin({"$schema": AP1, "name": "demo"})
        self.assertFinding(self.list_plugin(name="Market"), "WARNING", "marketplace 'name' 'Market' should be")
        self.assertFinding(self.list_plugin({"name": "a--b"}), "WARNING", "plugins[0].name 'a--b' should be")

    def test_sources_start_at_plugin_root(self) -> None:
        write(self.root / "plugins" / "demo" / "plugin.json", json.dumps({"$schema": AP1, "name": "demo"}))
        for plugin_root, source in (("./plugins", "demo"), ("plugins", "./demo"), ("plugins/", "demo/"),
                                    ("", "plugins/demo"), (".", "./plugins/demo"), ("plugins/demo", "")):
            with self.subTest(plugin_root=plugin_root, source=source):
                self.assertEqual(self.list_plugin({"source": source}, metadata={"pluginRoot": plugin_root}), [])
                self.assertEqual(self.counts["plugins"], 1)
        self.assertFinding(self.list_plugin({"source": "./plugins/demo"}, metadata={"pluginRoot": "plugins"}),
                           "ERROR", "does not exist")

    def test_source_with_a_name_too_long_for_the_file_system(self) -> None:
        name = "x" * 300
        for source, metadata in ((f"./{name}", {}), ("demo", {"pluginRoot": name})):
            with self.subTest(metadata=metadata):
                self.assertFinding(self.list_plugin({"source": source}, metadata=metadata), "ERROR", "does not exist")

    def test_source_outside_the_marketplace(self) -> None:
        folder, self.root = self.root, self.root / "market"
        write(folder / "outside" / "plugin.json", json.dumps({"$schema": AP1, "name": "demo"}))
        for source, metadata in (("../outside", {}), ("./x/../../outside", {}), (str(folder / "outside"), {}),
                                 ("outside", {"pluginRoot": ".."})):
            with self.subTest(source=source):
                self.assertFinding(self.list_plugin({"source": source}, metadata=metadata), "ERROR",
                                   "outside the marketplace")
                self.assertEqual(self.counts["plugins"], 0)

    def test_link_inside_the_marketplace_may_point_outside(self) -> None:
        folder, self.root = self.root, self.root / "market"
        write(folder / "outside" / "plugin.json", json.dumps({"$schema": AP1, "name": "demo"}))
        self.root.mkdir()
        try:
            (self.root / "plugin").symlink_to(folder / "outside", target_is_directory=True)
        except OSError as exc:  # Windows without developer mode
            self.skipTest(str(exc))
        self.assertNoErrors(self.list_plugin())
        self.assertEqual(self.counts["plugins"], 1)

    def test_marketplace_entries(self) -> None:
        self.make_plugin()
        write(self.root / ".github" / "plugin" / "marketplace.json", json.dumps({
            "name": "Bad_Market", "owner": {"name": "Team"},
            "plugins": [{"name": "demo-x", "source": "./plugin"},
                        {"name": "missing-source"},
                        {"name": "nowhere", "source": "./nope"}]}))
        findings = self.run_validator(self.root)
        self.assertFinding(findings, "ERROR", "marketplace 'name' must be")
        self.assertFinding(findings, "ERROR", "plugins[1].source is required")
        self.assertFinding(findings, "ERROR", "does not exist")
        self.assertFinding(findings, "WARNING", "differs from plugin.json name")

    def test_marketplace_that_is_no_object_or_lists_none(self) -> None:
        path = write(self.root / "other" / "marketplace.json", "[]")
        self.assertFinding(self.run_validator(path), "ERROR", "marketplace.json must contain a JSON object")
        self.assertFinding(self.list_plugin(plugins=["x"]), "ERROR", "plugins[0] must be an object")

    def test_two_plugins_with_one_name(self) -> None:
        self.make_plugin()
        remote = {"source": "github", "repo": "a/b"}
        findings = self.list_plugin(plugins=[{"name": "demo", "source": source} for source in ("./plugin", remote)])
        self.assertFinding(findings, "ERROR", "duplicate plugin name 'demo'")
        self.assertFinding(findings, "INFO", "plugins[1].source is a remote source")

    def test_entry_with_another_version_than_the_plugin(self) -> None:
        self.make_plugin()
        self.assertEqual(self.list_plugin({"version": "1.0.0"}), [])
        self.assertFinding(self.list_plugin({"version": "2.0.0"}), "WARNING",
                           "version '2.0.0' differs from plugin.json version '1.0.0'")

    def test_plugin_without_a_manifest_is_checked_all_the_same(self) -> None:
        write(self.root / "plugin" / "skills" / "demo" / "SKILL.md", skill_md("other"))
        write(self.root / "plugin" / "agents" / "helper.agent.md", agent_md("name: x"))
        findings = self.list_plugin()
        self.assertFinding(findings, "WARNING", "has no plugin.json")
        self.assertFinding(findings, "ERROR", "must match its directory name")
        self.assertFinding(findings, "ERROR", "'description' is required")

    def test_plugin_with_its_manifest_in_another_place(self) -> None:
        write(self.root / "plugin" / ".claude-plugin" / "plugin.json", json.dumps({"name": "other"}))
        self.assertFinding(self.list_plugin(), "WARNING", "differs from plugin.json name")
        self.assertEqual(self.counts["plugins"], 1)

    def test_every_place_where_the_cli_looks_counts_from_the_root(self) -> None:
        self.make_plugin()
        for place in ("marketplace.json", ".plugin/marketplace.json", ".github/plugin/marketplace.json",
                      ".claude-plugin/marketplace.json"):
            path = write(self.root / place, json.dumps({
                "name": "market", "owner": {"name": "Team"}, "plugins": [{"name": "demo", "source": "./plugin"}]}))
            for given in (self.root, path):
                with self.subTest(place=place, given="root" if given is self.root else "file"):
                    self.assertEqual(self.run_validator(given), [])
                    self.assertEqual((self.counts["marketplaces"], self.counts["plugins"]), (1, 1))
            path.unlink()

    def test_broken_manifest_is_reported_once(self) -> None:
        plugin = self.make_plugin()
        market = {"name": "market", "owner": {"name": "Team"}, "plugins": [{"name": "demo", "source": "./plugin"}]}
        listing = write(self.root / "marketplace.json", json.dumps(market))
        for text, fragment in (("{", "invalid JSON"), ("[]", "must contain a JSON object")):
            write(plugin / "plugin.json", text)
            for given in (self.root, listing):
                with self.subTest(text=text, given="root" if given is self.root else "file"):
                    findings = self.run_validator(given)
                    self.assertEqual(len([f for f in findings if fragment in f.message]), 1)

    def test_entry_is_compared_with_a_plugin_that_was_already_checked(self) -> None:
        plugin = self.make_plugin()
        market = {"name": "market", "owner": {"name": "Team"}, "plugins": [{"name": "other", "source": "./plugin"}]}
        listing = write(self.root / "marketplace.json", json.dumps(market))
        validator = vcc.Validator((3, 9))
        validator.validate_path(plugin)
        validator.validate_path(listing)
        self.assertFinding(validator.findings, "WARNING", "differs from plugin.json name")

    def test_file_below_the_root_of_its_repository(self) -> None:
        plugin = self.make_plugin()
        market = {"name": "market", "owner": {"name": "Team"}, "plugins": [{"name": "demo", "source": "./"}]}
        inside = write(plugin / ".github" / "plugin" / "marketplace.json", json.dumps(market))
        self.assertEqual(self.run_validator(plugin), [])  # not in a repository, so its folder may be the root
        (self.root / ".git").mkdir()
        for given in (plugin, inside):
            self.assertFinding(self.run_validator(given), "WARNING", "not at the root of its repository")
        market["plugins"][0]["source"] = "./plugin"
        write(self.root / "marketplace.json", json.dumps(market))
        self.assertEqual(self.run_validator(plugin), [])  # users get the file at the root

    def test_only_the_file_that_the_cli_reads_is_checked(self) -> None:
        self.make_plugin()
        write(self.root / ".claude-plugin" / "marketplace.json", '{"name": "for another tool"}')
        self.assertFinding(self.run_validator(self.root), "ERROR", "'plugins' is required")
        write(self.root / ".github" / "plugin" / "marketplace.json", json.dumps({
            "name": "market", "owner": {"name": "Team"}, "plugins": [{"name": "demo", "source": "./plugin"}]}))
        self.assertEqual(self.run_validator(self.root), [])

    def test_bom_in_marketplace_json_is_an_error(self) -> None:
        self.make_plugin()
        path = write(self.root / ".github" / "plugin" / "marketplace.json", json.dumps({
            "name": "market", "owner": {"name": "Team"}, "plugins": [{"name": "demo", "source": "./plugin"}]}))
        self.assertNoErrors(self.run_validator(self.root))
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.assertFinding(self.run_validator(self.root), "ERROR", "byte-order mark")


class RepositoryTests(ValidatorCase):
    def test_repository_layout(self) -> None:
        write(self.root / ".github" / "agents" / "helper.agent.md", agent_md("description: x"))
        write(self.root / ".github" / "skills" / "repo-skill" / "SKILL.md", skill_md("repo-skill"))
        findings = self.run_validator(self.root)
        self.assertNoErrors(findings)
        self.assertEqual((self.counts["agents"], self.counts["skills"]), (1, 1))

    def test_empty_directory_warns(self) -> None:
        self.assertFinding(self.run_validator(self.root), "WARNING", "no Copilot agents")
        self.assertFinding(self.run_validator(self.root / "none"), "ERROR", "path does not exist")
        self.assertFinding(self.run_validator(write(self.root / "x.txt", "x")), "ERROR", "unrecognized file")

    def test_files_that_cannot_be_read(self) -> None:
        path = write(self.root / "helper.agent.md", agent_md("description: x"))
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            self.assertFinding(self.run_validator(path), "ERROR", "cannot read file: denied")
        path.write_bytes("---\ndescription: caf\u00e9\n---\nWork.\n".encode("latin-1"))
        self.assertFinding(self.run_validator(path), "ERROR", "file is not valid UTF-8")

    def test_paths_from_the_current_folder(self) -> None:
        write(self.root / "skills" / "demo" / "SKILL.md", skill_md("demo"))
        write(self.root / ".github" / "agents" / "helper.agent.md", agent_md("description: x"))
        self.addCleanup(os.chdir, os.getcwd())
        for folder, given, kind in (("skills/demo", ".", "skills"), ("skills/demo", "SKILL.md", "skills"),
                                    ("skills", ".", "skills"), ("skills", "demo/..", "skills"),
                                    (".github/agents", ".", "agents"), (".github/agents", "helper.agent.md", "agents")):
            with self.subTest(folder=folder, given=given):
                os.chdir(self.root / folder)
                self.assertEqual(self.run_validator(Path(given)), [])
                self.assertEqual(self.counts[kind], 1)

    def test_linked_skill_keeps_the_name_of_the_link(self) -> None:
        write(self.root / "shared" / "original" / "SKILL.md", skill_md("demo"))
        (self.root / "skills").mkdir()
        try:
            (self.root / "skills" / "demo").symlink_to(self.root / "shared" / "original", target_is_directory=True)
        except OSError as exc:  # Windows without developer mode
            self.skipTest(str(exc))
        self.assertEqual(self.run_validator(self.root / "skills" / "demo"), [])

    def test_folders_with_agents_and_skills(self) -> None:
        for folder in (".github", ".claude", ".copilot"):
            write(self.root / folder / "agents" / f"of-{folder[1:]}.agent.md", agent_md("description: x"))
        for folder in (".github", ".claude", ".copilot", ".agents"):
            write(self.root / folder / "skills" / f"of-{folder[1:]}" / "SKILL.md", skill_md(f"of-{folder[1:]}"))
        for given, agents, skills in ((".", 3, 4), (".github", 1, 1), (".claude", 1, 1), (".copilot", 1, 1),
                                      (".agents", 0, 1), (".claude/agents", 1, 0)):
            with self.subTest(given=given):
                self.assertEqual(self.run_validator(self.root / given), [])
                self.assertEqual((self.counts["agents"], self.counts["skills"]), (agents, skills))

    def test_plain_md_agent_files_load_but_get_a_note_outside_the_claude_folder(self) -> None:
        for folder, expected in ((".claude", []), (".github", ["INFO"])):
            write(self.root / folder / "agents" / "helper.md", agent_md("description: x"))
            with self.subTest(folder=folder):
                self.assertEqual([f.level for f in self.run_validator(self.root / folder)], expected)

    def test_this_plugin_is_clean(self) -> None:
        findings = self.run_validator(PLUGIN_ROOT)
        self.assertNoErrors(findings)
        self.assertEqual([f for f in findings if f.level == "WARNING"], [])
        self.assertGreaterEqual(self.counts["skills"], 15)
        self.assertGreaterEqual(self.counts["agents"], 1)

    def test_cli_rejects_unsupported_python_min(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                vcc.main(["--python-min", "2.7", str(self.root)])
        self.assertEqual(caught.exception.code, 2)

    def test_characters_that_the_console_lacks(self) -> None:
        folder = write(self.root / "demo" / "SKILL.md", skill_md("\U0001F680")).parent
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), str(folder)], capture_output=True, text=True,
                              env=dict(os.environ, PYTHONIOENCODING="cp1252"))
        self.assertIn("name '\\U0001f680' must use lowercase letters", done.stdout, done.stderr)

    def test_cli_exit_status_and_json(self) -> None:
        folder = self.root / "bad-skill"
        write(folder / "SKILL.md", "# missing frontmatter\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = vcc.main(["--json", str(folder)])
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out.getvalue())["summary"]["errors"], 1)


if __name__ == "__main__":
    unittest.main()
