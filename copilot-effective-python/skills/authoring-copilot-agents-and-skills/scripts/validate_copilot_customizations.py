#!/usr/bin/env python3
"""Validate GitHub Copilot custom agents, agent skills, plugins, and marketplaces.

Standard library only; runs on Python 3.9 and newer. The checks encode the
Agent Skills specification, the Agent Plugins 1.0 and 1.1 manifest schemas, GitHub's
custom-agent reference, and behavior observed in Copilot CLI 1.0.95 to 1.0.129
(a malformed agent disappears without a message; a malformed skill does not load).

Usage:
    python3 validate_copilot_customizations.py [--json] [--strict]
        [--python-min 3.9] PATH [PATH ...]

PATH may be a plugin root, a repository root or your home directory (scans the
agents/ and skills/ of .github, .claude, .agents and .copilot), one of these
folders, a skill directory, a skills/ or agents/ directory, a SKILL.md, an
*.agent.md, a plugin.json, or a marketplace.json.

Exit status: 0 when no errors were found (warnings allowed unless --strict),
1 when errors were found, 2 for usage problems.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import unquote, urlsplit

AP1_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AP_SCHEMA = re.compile(r"https://agent-plugins\.org/schemas/(.*)/plugin\.schema\.json")
AP1_KEYS = {"$schema", "name", "version", "description", "author", "homepage",
            "repository", "license", "keywords", "extensions"}
# The manifest fields of each Agent Plugins version that Copilot CLI knows.
AP_VERSION_KEYS = {"1.0.0": AP1_KEYS,
                   "1.1.0": AP1_KEYS | {"displayName", "privacyPolicyUrl", "termsOfServiceUrl"}}
LEGACY_KEYS = {"name", "version", "description", "author", "homepage", "repository",
               "license", "keywords", "agents", "skills", "commands", "hooks",
               "mcpServers", "lspServers", "extensions", "category", "tags"}
AP1_PLUGIN_NAME = re.compile(r"^(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")
LEGACY_PLUGIN_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
MARKET_NAME = re.compile(r"(?!\.)(?!.*\.\.)[A-Za-z0-9.-]{1,64}(?<!\.)")
SKILL_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
AGENT_FILE_CHARS = re.compile(r"^[A-Za-z0-9._-]+$")
AGENT_FILE_STYLE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")
EMAIL = re.compile(r"(?!\.)(?!.*\.\.)[a-z0-9_'+.-]*[a-z0-9_+-]@(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}", re.I | re.A)

SKILL_KEYS = {"name", "description", "license", "compatibility", "metadata",
              "allowed-tools", "argument-hint", "user-invocable",
              "disable-model-invocation", "context"}
AGENT_KEYS = {"name", "description", "tools", "model", "target", "infer",
              "disable-model-invocation", "user-invocable", "mcp-servers", "metadata",
              "handoffs", "argument-hint", "agents", "model-policy", "reasoning-effort",
              "include-custom-instructions", "deferred-tool-loading", "strict-tools-list", "skills",
              "hooks", "github", "advancedOptions"}
# Agent fields that Copilot CLI ignores (newer versions print a warning), and where they work.
CLI_IGNORED_AGENT_KEYS = {"advancedOptions": "VS Code's Local harness", "agents": "VS Code's Local harness",
                          "argument-hint": "VS Code's Local harness", "handoffs": "VS Code and other IDEs",
                          "metadata": "the cloud agent"}
# Where Copilot CLI looks below the folder that a user adds as a marketplace; it reads the first file it finds.
MARKETPLACE_FILES = ("marketplace.json", ".plugin/marketplace.json", ".github/plugin/marketplace.json",
                     ".claude-plugin/marketplace.json")
# The same for a plugin's manifest; only a plugin.json at the root with an Agent Plugins $schema comes before them.
PLUGIN_FILES = (".plugin/plugin.json", "plugin.json", ".github/plugin/plugin.json", ".claude-plugin/plugin.json")
# Where a project (.github, .claude, .agents) or your home folder (.copilot, .agents) keeps agents and skills.
AGENT_PLACES = (".github/agents", ".claude/agents", ".copilot/agents")
SKILL_PLACES = (".github/skills", ".claude/skills", ".agents/skills", ".copilot/skills")
REASONING_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
TOOL_ALIASES = {"read", "edit", "search", "execute", "agent", "web", "todo"}
TOOL_COMPAT = {"shell", "bash", "powershell", "notebookread", "view", "multiedit", "write",
               "notebookedit", "grep", "glob", "custom-agent", "task", "websearch",
               "webfetch", "todowrite"}
NAMESPACED_TOOL = re.compile(r"^[A-Za-z0-9_.-]+/(?:\*|[A-Za-z0-9_.-]+)$")
CREDENTIAL_HEADERS = {"authorization", "proxy-authorization", "cookie", "set-cookie",
                      "api-key", "x-api-key", "x-api-token", "x-auth-token",
                      "x-access-token", "access-token"}
# Names such as API_TOKEN and SECRET_KEY, but not MAX_TOKENS, TOKENIZER_LANG or API_KEY_FILE.
SECRET_NAME = re.compile(r"(?:token(?!s|iz)|secret|password|api[_-]?key)(?!.*(?:file|path|dir|url)$)", re.I)
SECRET_REFERENCE = "use a reference instead, for example $COPILOT_MCP_API_KEY for an Agents secret on GitHub"
AGENT_BODY_LIMIT = 30000
MAX_ASSET_BYTES = 5 * 1024 * 1024
SCRIPT_SUFFIXES = {".py", ".sh", ".ps1", ".js", ".mjs", ".ts", ".rb"}
# A script of the skill itself: scripts/x.py, also after ./ or a placeholder such as <skill-dir>/ or ${SKILL_DIR}/.
SCRIPT_PATH = re.compile(r"(?<![\w./>}~*-])(?:\./|[<{$]+[\w -]*(?:skill|base)[\w -]*[>}]?/)?"
                         r"(scripts/[\w./-]+\.(?:py|sh|ps1|js|mjs|ts|rb))\b", re.IGNORECASE)
LINK = re.compile(r"""\[[^\]]*\]\((<[^<>\n]*>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+(?:"[^"]*"|'[^']*'))?\)""")
# Code blocks, HTML comments and code within a line; an unclosed block or comment runs to the end of the text.
NO_PROSE = re.compile(r"^[ \t>]*(?:(?:[-*+]|\d+[.)])[ \t]+)*(`{3,}(?=[^`\n]*$)|~{3,}).*?(?:^[ \t>]*\1[`~]*[ \t]*$|\Z)"
                      r"|<!--.*?(?:-->|\Z)|(`+)(?!`)[^\n]*?(?<!`)\2(?!`)", re.DOTALL | re.MULTILINE)


@dataclass
class Finding:
    level: str
    path: str
    message: str
    line: Optional[int] = None


class YamlError(ValueError):
    def __init__(self, message: str, line: Optional[int] = None) -> None:
        super().__init__(message)
        self.line = line


class YamlUnsupported(YamlError):
    """Valid YAML that this subset parser does not interpret (anchors, aliases, ...)."""


def js_length(text: str) -> int:
    """Length as Copilot measures it: UTF-16 code units, like JavaScript's String.length."""
    return len(text.encode("utf-16-le")) // 2


# --------------------------------------------------------------------------
# A small YAML subset parser for frontmatter (block maps and sequences, flow
# collections, quoted, plain, and block scalars). Results do not depend on
# whether PyYAML is installed. Scalars follow the YAML 1.2 core schema, as in
# Copilot CLI: 1e3 and 0x1F are numbers, 017 and yes are texts.
# --------------------------------------------------------------------------

_INT = re.compile(r"[-+]?(?:0|[1-9][0-9]*|0x[0-9A-Fa-f]+|0o[0-7]+|0b[01]+)")
_FLOAT = re.compile(r"[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?|[-+]?[0-9]+[eE][-+]?[0-9]+"
                    r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ufffe\uffff]")  # YAML forbids them everywhere


def _typed(text: str) -> Any:
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if _INT.fullmatch(text):
        try:
            return int(text, 0)
        except ValueError:  # Python refuses to read more than 4,300 decimal digits
            return float(text)
    if _FLOAT.fullmatch(text):
        return float(re.sub(r"\.(?=[in])", "", text.lower()))  # Python writes .inf and .nan without the dot
    return text


_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v",
            "f": "\f", "r": "\r", "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\",
            "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029"}


def _decode_double(text: str, lineno: int) -> str:
    """Decode the escape sequences of a YAML double-quoted scalar."""
    out: List[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nxt = text[i + 1:i + 2]
        if nxt in _ESCAPES and nxt:
            out.append(_ESCAPES[nxt])
            i += 2
            continue
        width = {"x": 2, "u": 4, "U": 8}.get(nxt)
        digits = text[i + 2:i + 2 + width] if width else ""
        if width and len(digits) == width and re.match(r"^[0-9A-Fa-f]+$", digits):
            code = int(digits, 16)
            if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
                raise YamlError(f"'\\{nxt}{digits}' stands for no character in YAML; write an emoji itself, "
                                "or like '\\U0001F680'", lineno)
            out.append(chr(code))
            i += 2 + width
            continue
        raise YamlError(f"invalid escape sequence '\\{nxt}' in a double-quoted scalar", lineno)
    return "".join(out)


def _check_plain_start(text: str, lineno: int) -> None:
    """Reject unquoted values that YAML cannot start a plain scalar with."""
    if text[:1] in ("`", "@", "%", ",", "]", "}"):
        raise YamlError(f"found character {text[0]!r} that cannot start an unquoted value; "
                        "quote the value", lineno)
    if re.match(r"[-?:]([ \t]|$)", text):
        raise YamlError(f"an unquoted value cannot start with {text[0]!r} followed by a space "
                        "(read as YAML structure); quote the value", lineno)


def _strip_comment(text: str) -> str:
    """Remove a comment from text outside quotes: a # that follows a space, or stands first, starts one."""
    return re.split(r"(?:^|[ \t])#", text, maxsplit=1)[0].rstrip()


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


class MiniYaml:
    def __init__(self, source: str, first_line: int = 2) -> None:
        self.source = source
        self.lines: List[Tuple[int, int, str]] = []  # (lineno, indent, raw text)
        for offset, raw in enumerate(source.split("\n")):
            raw = raw.rstrip("\r")
            lineno = first_line + offset
            stripped = raw.lstrip(" ")
            if raw.strip() and "\t" in raw[:len(raw) - len(raw.lstrip())]:
                raise YamlError("tab characters are not allowed in YAML indentation", lineno)
            control = _CONTROL.search(raw)
            if control:
                raise YamlError(f"control character {control.group()!r} is not allowed in YAML", lineno)
            self.lines.append((lineno, len(raw) - len(stripped), raw))
        self.pos = 0

    # -- helpers ---------------------------------------------------------
    def _skip_blank(self) -> None:
        while self.pos < len(self.lines):
            text = self.lines[self.pos][2].strip()
            if text and not text.startswith("#"):
                return
            self.pos += 1

    def parse(self) -> Any:
        """Parse the whole source; return its value, or None when it holds only blank lines and comments."""
        end = next((i for i, (_, _, raw) in enumerate(self.lines) if re.match(r"(---|\.\.\.)(\s|$)", raw)), None)
        if end is not None:  # an unindented "..." ends the YAML, and "---" starts another document
            self.pos = end + 1
            self._skip_blank()
            if self.pos < len(self.lines) or self.lines[end][2].startswith("---"):
                raise YamlError("multiple YAML documents in frontmatter", self.lines[end][0])
            del self.lines[end:]
            self.pos = 0
        self._skip_blank()
        if self.pos >= len(self.lines):
            return None
        value = self._nested(-1)
        self._skip_blank()
        if self.pos < len(self.lines):
            lineno, _, raw = self.lines[self.pos]
            raise YamlError(f"unexpected content: {raw.strip()[:60]!r}", lineno)
        return value

    def _block(self, indent: int) -> Any:
        self._skip_blank()
        _, ind, raw = self.lines[self.pos]
        return self._sequence(ind) if _is_item(raw.strip()) else self._mapping(ind)

    def _mapping(self, indent: int) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        while True:
            self._skip_blank()
            if self.pos >= len(self.lines):
                return result
            lineno, ind, raw = self.lines[self.pos]
            if ind < indent:
                return result
            if ind > indent:
                raise YamlError("unexpected indentation", lineno)
            text = raw.strip()
            if _is_item(text):
                raise YamlError("sequence item where a mapping key was expected", lineno)
            key, rest = self._split_key(text, lineno)
            if key in result:
                raise YamlError(f"duplicate key {key!r}", lineno)
            self.pos += 1
            result[key] = self._value(rest, indent, lineno)

    def _sequence(self, indent: int) -> List[Any]:
        result: List[Any] = []
        while True:
            self._skip_blank()
            if self.pos >= len(self.lines):
                return result
            lineno, ind, raw = self.lines[self.pos]
            text = raw.strip()
            if ind < indent or not _is_item(text):
                if ind > indent:
                    raise YamlError("unexpected indentation", lineno)
                return result
            if ind > indent:
                raise YamlError("unexpected indentation", lineno)
            item = text[1:].strip()
            if _is_item(item):
                raise YamlUnsupported("nested inline sequences ('- - item')", lineno)
            if item.startswith("#"):
                item = ""
            if not item:
                self.pos += 1
                self._skip_blank()
                if self.pos < len(self.lines) and self.lines[self.pos][1] > indent:
                    result.append(self._nested(indent))
                else:
                    result.append(None)
                continue
            child_indent = ind + (len(raw.lstrip(" ")) - len(raw.lstrip(" ")[1:].lstrip(" ")))
            if self._looks_like_key(item):
                # "- key: value" starts a mapping indented at the item column.
                self.lines[self.pos] = (lineno, child_indent, " " * child_indent + item)
                result.append(self._mapping(child_indent))
            else:
                self.pos += 1
                result.append(self._value(item, indent, lineno))

    def _nested(self, indent: int) -> Any:
        """Read a value that starts on the line below its key or dash: a block, a scalar, or a list in brackets."""
        lineno, child_indent, raw = self.lines[self.pos]
        text = raw.strip()
        if _is_item(text) or self._looks_like_key(text) or text.startswith("? "):
            return self._block(child_indent)
        self.pos += 1
        return self._value(text, indent, lineno)

    def _looks_like_key(self, text: str) -> bool:
        """True if a line starts with "key:", so that a mapping starts there."""
        if text.startswith(("\"", "'")):
            end = self._closing_quote(text, text[0])
            return end > 0 and re.match(r"[ \t]*:([ \t]|$)", text[end + 1:]) is not None
        return not text.startswith(("[", "{")) and re.search(r":([ \t]|$)", _strip_comment(text)) is not None

    def _split_key(self, text: str, lineno: int) -> Tuple[str, str]:
        if text.startswith("? "):
            raise YamlUnsupported("keys that start with '? '", lineno)
        if text.startswith(("\"", "'")):
            end = self._closing_quote(text, text[0])
            after = re.match(r"[ \t]*:(?:[ \t]+(.*)|$)", text[end + 1:]) if end > 0 else None
            if not after:
                raise YamlError("malformed quoted key", lineno)
            return self._unquote(text[:end + 1], lineno), (after.group(1) or "").strip()
        match = re.match(r"([^:#].*?):(?:[ \t]+(.*)|$)", text)  # a colon inside a key has no space after it
        if not match or text.startswith(tuple("[{&*!|>%@`")):
            raise YamlError(f"expected 'key: value', found {text[:60]!r}", lineno)
        return match.group(1).strip(), (match.group(2) or "").strip()

    def _value(self, rest: str, indent: int, lineno: int) -> Any:
        rest = rest.strip()
        if rest.startswith(("&", "*")):
            raise self._anchor_or_alias(rest, lineno)
        if rest.startswith("!"):
            tag, remainder = re.match(r"^(!<[^>]*>|!\S*)\s*(.*)$", rest).groups()
            if tag == "!!str" and remainder and not remainder.startswith(tuple("\"'|>[{")):
                return _strip_comment(remainder)
            return self._value(remainder, indent, lineno)
        if rest.startswith(tuple("|>")):
            return self._block_scalar(rest, indent, lineno)
        if rest.startswith(tuple("[{")):
            return self._flow(rest, lineno)
        if rest.startswith(tuple("\"'")):
            return self._quoted(rest, indent, lineno)
        ended, rest = rest != _strip_comment(rest), _strip_comment(rest)  # a comment ends a plain text
        if rest:
            _check_plain_start(rest, lineno)
        if rest == "":
            self._skip_blank()
            if self.pos < len(self.lines) and self.lines[self.pos][1] > indent:
                return self._nested(indent)
            if (self.pos < len(self.lines) and self.lines[self.pos][1] == indent
                    and _is_item(self.lines[self.pos][2].strip())):
                return self._sequence(indent)
            return None
        if re.search(r":([ \t]|$)", rest):
            raise YamlError("mapping values are not allowed here; quote values that "
                            "contain a colon followed by a space", lineno)
        return _typed(rest) if ended else self._plain_scalar(rest, indent)

    def _anchor_or_alias(self, text: str, lineno: int) -> YamlError:
        """Return the error for a value that starts with & or *; an alias is only valid if its anchor exists."""
        name = re.match(r"[&*]([^\s,\[\]{}]*)", text).group(1)
        if not name or text[0] == "*" and f"&{name}" not in self.source:
            return YamlError(f"an unquoted value cannot start with {text[0]!r}; quote the value", lineno)
        return YamlUnsupported("anchors and aliases", lineno)

    def _plain_scalar(self, text: str, indent: int) -> Any:
        """Join a plain scalar's continuation lines (indented deeper than indent) onto its first line, text.

        A line break becomes a space, and each empty line in between becomes a line break.
        """
        first, ended = self.pos, False
        while not ended:
            following = next((i for i in range(self.pos, len(self.lines)) if self.lines[i][2].strip()), None)
            if following is None:
                break
            lineno, line_indent, raw = self.lines[following]
            line = _strip_comment(raw.strip())
            if line_indent <= indent or not line:
                break
            if re.search(r":([ \t]|$)", line):
                raise YamlError("mapping values are not allowed here; quote values that "
                                "contain a colon followed by a space", lineno)
            text += ("\n" * (following - self.pos) or " ") + line
            ended = line != raw.strip()
            self.pos = following + 1
        return _typed(text) if self.pos == first else text

    def _quoted(self, rest: str, indent: int, lineno: int) -> str:
        quote = rest[0]
        buffer = rest
        while True:
            end = self._closing_quote(buffer, quote)
            if end >= 0:
                tail = _strip_comment(buffer[end + 1:]).strip()
                if tail:
                    raise YamlError(f"unexpected text after quoted scalar: {tail[:40]!r}", lineno)
                return self._unquote(buffer[:end + 1], lineno)
            if self.pos >= len(self.lines):
                raise YamlError("unterminated quoted scalar", lineno)
            buffer += "\n" + self.lines[self.pos][2].strip()
            self.pos += 1

    @staticmethod
    def _closing_quote(text: str, quote: str) -> int:
        i = 1
        while i < len(text):
            ch = text[i]
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                if quote == "'" and text[i + 1:i + 2] == "'":
                    i += 2
                    continue
                return i
            i += 1
        return -1

    @staticmethod
    def _unquote(token: str, lineno: int) -> str:
        quote, inner = token[0], token[1:-1]
        lines = inner.split("\n")
        folded = lines[0].rstrip(" ") if len(lines) > 1 else lines[0]
        for part in lines[1:]:
            if quote == '"' and re.search(r"(?<!\\)(?:\\\\)*\\$", folded):
                folded = folded[:-1] + part  # escaped line break joins without a space
            elif part == "":
                folded += "\n"
            else:
                folded += ("" if folded.endswith("\n") else " ") + part
        if quote == "'":
            return folded.replace("''", "'")
        return _decode_double(folded, lineno)

    def _block_scalar(self, header: str, indent: int, lineno: int) -> str:
        header = _strip_comment(header)
        match = re.match(r"^([|>])(?:([1-9])([+-]?)|([+-])([1-9]?))?$", header)
        if not match:
            raise YamlError(f"invalid block scalar header {header!r}", lineno)
        style = match.group(1)
        digit = match.group(2) or match.group(5) or ""
        chomp = match.group(3) or match.group(4) or ""
        body: List[str] = []
        block_indent = indent + int(digit) if digit else None
        while self.pos < len(self.lines):
            _, ind, raw = self.lines[self.pos]
            if raw.strip() == "":
                body.append("")
                self.pos += 1
                continue
            if ind <= indent:
                break
            if block_indent is None:
                block_indent = ind
            if ind < block_indent:
                break
            body.append(raw[block_indent:])
            self.pos += 1
        while body and body[-1] == "" and chomp != "+":
            body.pop()
        if style == "|":
            text = "\n".join(body)
        else:
            text, previous_blank = "", False
            for line in body:
                if line == "":
                    text += "\n"
                    previous_blank = True
                elif text and not text.endswith("\n") and not previous_blank:
                    text += " " + line
                else:
                    text += line
                    previous_blank = False
        return text if chomp == "-" or not body else text + "\n"

    def _flow(self, rest: str, lineno: int) -> Any:
        buffer, complete = self._flow_text(rest)
        while not complete:
            if self.pos >= len(self.lines):
                raise YamlError("did not find the closing bracket of a flow collection", lineno)
            buffer, complete = self._flow_text(f"{buffer} {self.lines[self.pos][2].strip()}")
            self.pos += 1
        value, end = self._flow_value(buffer, 0, lineno)
        tail = _strip_comment(buffer[end:]).strip()
        if tail:
            raise YamlError(f"unexpected text after flow collection: {tail[:40]!r}", lineno)
        return value

    @staticmethod
    def _flow_text(text: str) -> Tuple[str, bool]:
        """Return the text of a flow collection and whether its last bracket is there; if not, up to a comment."""
        depth, quote, i = 0, "", 0
        while i < len(text):
            ch = text[i]
            if quote:
                if quote == '"' and ch == "\\" or quote == "'" and text[i:i + 2] == "''":
                    i += 1  # the next character is escaped
                elif ch == quote:
                    quote = ""
            elif ch in "\"'" and text[:i].rstrip()[-1] in "[{,:":  # inside a word, as in don't, it is a letter
                quote = ch
            elif ch == "#" and text[i - 1] in " \t[{,":
                return text[:i].rstrip(), False
            elif ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
                if depth == 0:
                    return text, True
            i += 1
        return text, False

    def _flow_value(self, text: str, i: int, lineno: int) -> Tuple[Any, int]:
        while text[i] == " ":
            i += 1
        ch = text[i]
        if ch in "[{":
            return self._flow_collection(text, i, lineno)
        if ch in "\"'":
            end = self._closing_quote(text[i:], ch)
            return self._unquote(text[i:i + end + 1], lineno), i + end + 1
        if ch in "&*":
            raise self._anchor_or_alias(text[i:], lineno)
        if ch == "!":
            raise YamlUnsupported("tags inside flow collections", lineno)
        if ch in "`@%|>?:" or text.startswith("- ", i):
            raise YamlError(f"found character {ch!r} that cannot start an unquoted value; quote the value", lineno)
        token = re.match(r"[^,\[\]{}:]*(?::(?![ \t,\]}])[^,\[\]{}:]*)*", text[i:]).group()
        return _typed(token.strip()), i + len(token)

    def _flow_collection(self, text: str, i: int, lineno: int) -> Tuple[Any, int]:
        """Parse the flow sequence or mapping that opens at text[i]; return it and the index after it."""
        ch = text[i]
        closing = "]" if ch == "[" else "}"
        items: List[Any] = []
        mapping: Dict[str, Any] = {}
        i += 1
        while True:
            while i < len(text) and text[i] in " ":
                i += 1
            if i < len(text) and text[i] == closing:
                return (items if ch == "[" else mapping), i + 1
            if text.startswith(",", i):
                raise YamlError("found ',' where a value was expected", lineno)
            if ch == "[":
                value, end = self._flow_value(text, i, lineno)
                if text[end:].lstrip().startswith(":"):  # "[a: b]" is a list with a mapping
                    key, value, end = self._flow_pair(text, i, lineno)
                    value = {key: value}
                items.append(value)
                i = end
            else:
                key, value, i = self._flow_pair(text, i, lineno)
                if key in mapping:
                    raise YamlError(f"duplicate key {key!r}", lineno)
                mapping[key] = value
            while i < len(text) and text[i] == " ":
                i += 1
            if i < len(text) and text[i] == ",":
                i += 1
                continue
            if i < len(text) and text[i] == closing:
                return (items if ch == "[" else mapping), i + 1
            raise YamlError("did not find expected ',' or '" + closing + "'", lineno)

    def _flow_pair(self, text: str, i: int, lineno: int) -> Tuple[str, Any, int]:
        """Parse "key: value", or a bare "key", in a flow mapping; return the key, value, and next index."""
        key, i = self._flow_value(text, i, lineno)
        while i < len(text) and text[i] == " ":
            i += 1
        if i < len(text) and text[i] in ",}":
            value = None  # "{flag}" means flag: null
        elif i < len(text) and text[i] == ":":
            value, i = self._flow_value(text, i + 1, lineno)
        else:
            raise YamlError("expected ':' in flow mapping", lineno)
        return str(key), value, i


def load_frontmatter(text: str) -> Tuple[Optional[Dict[str, Any]], str, str, int]:
    """Return (data, raw_yaml, body, body_first_line). data is None without frontmatter."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return None, "", text, 1
    for index in range(1, len(lines)):
        if lines[index].rstrip() == "---":
            raw = "\n".join(lines[1:index])
            body = "\n".join(lines[index + 1:])
            data = MiniYaml(raw).parse()
            if data is None:
                data = {}
            if not isinstance(data, dict):
                raise YamlError("frontmatter must be a YAML mapping of keys to values", 2)
            return data, raw, body, index + 2
    raise YamlError("frontmatter starts with '---' but has no closing '---' line", 1)


def _described_folder(path: Path) -> Path:
    """The folder that a plugin.json or marketplace.json is about, and from which the paths in it start."""
    folder = Path(os.path.abspath(path)).parent
    if folder.name == "plugin" and folder.parent.name == ".github":
        return folder.parent.parent
    return folder.parent if folder.name in (".plugin", ".claude-plugin") else folder


def _source_folder(root: Path, plugin_root: str, source: str) -> Path:
    """The folder of a plugin: its source starts at metadata.pluginRoot if the marketplace sets one."""
    return Path(os.path.normpath(root / (f"{plugin_root}/{source}" if plugin_root else source)))


def _repository_root(folder: Path) -> Optional[Path]:
    """The root of the git repository that contains the folder, or None."""
    return next((place for place in (folder, *folder.parents) if (place / ".git").exists()), None)


def _skill_file_name(folder: Path) -> Optional[str]:
    """Return the on-disk spelling of SKILL.md in folder (case-insensitive file systems hide it)."""
    try:
        names = [p.name for p in folder.iterdir() if p.is_file()]
    except OSError:
        return None
    if "SKILL.md" in names:
        return "SKILL.md"
    return next((n for n in names if n.lower() == "skill.md"), None)


def _is_agent_plugin(root: Path) -> bool:
    """True if a plugin's folder has a plugin.json with an Agent Plugins $schema."""
    try:
        manifest = json.loads((root / "plugin.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and bool(AP_SCHEMA.fullmatch(str(manifest.get("$schema"))))


def _in_agent_plugin(folder: Path) -> bool:
    """True if a skill folder lies in the skills/ folder of an Agent Plugins plugin."""
    folder = folder.resolve()
    root = next((parent for parent in folder.parents if (parent / "plugin.json").is_file()), None)
    return root is not None and folder.relative_to(root).parts[0] == "skills" and _is_agent_plugin(root)


def _plugin_file(root: Path) -> Optional[Path]:
    """The manifest that Copilot CLI reads in a plugin's folder, or None."""
    if _is_agent_plugin(root):
        return root / "plugin.json"
    return next((root / place for place in PLUGIN_FILES if (root / place).is_file()), None)


def _nested_skill_dirs(folder: Path, depth: int = 0) -> List[Path]:
    """Skill folders below a grouping folder; discovery stops at the first SKILL.md."""
    if depth > 8:
        return []
    found: List[Path] = []
    try:
        children = sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return found
    for child in children:
        if _skill_file_name(child):
            found.append(child)
        else:
            found.extend(_nested_skill_dirs(child, depth + 1))
    return found


def key_line(raw: str, key: str) -> Optional[int]:
    """Return the file line of key in the frontmatter text raw (the opening "---" is line 1), or None."""
    for offset, line in enumerate(raw.splitlines()):
        if re.match(r"^\s*[\"']?" + re.escape(key) + r"[\"']?\s*:", line):
            return offset + 2
    return None


# --------------------------------------------------------------------------
# What an agent's fields must hold. Copilot CLI checks every field it knows:
# with a wrong value the agent does not load, and no message says so
# (observed in 1.0.108 and 1.0.124; 1.0.95 does not check hooks yet).
# --------------------------------------------------------------------------

def _is_text(value: Any) -> bool:
    return isinstance(value, str)


def _is_flag(value: Any) -> bool:
    return isinstance(value, bool)


def _is_list_of(kind: type, value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, kind) for item in value)


def _is_model(value: Any) -> bool:
    return _is_text(value) or (_is_list_of(str, value) and bool(value) and all(value))


def _is_text_map(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(item, str) for item in value.values())


def _is_hook_map(value: Any) -> bool:
    return isinstance(value, dict) and all(_is_list_of(dict, hooks) for hooks in value.values())


def _is_github(value: Any) -> bool:
    return (isinstance(value, dict) and _is_list_of(str, value.get("toolsets", []))
            and _is_text_map(value.get("permissions", {})))


FieldRules = Dict[str, Tuple[Callable[[Any], bool], str]]  # for each field: which values fit, and what it must be

AGENT_VALUES: FieldRules = {
    "name": (_is_text, "a string"),
    "model": (_is_model, "a string or a list of strings that are not empty"),
    "model-policy": (lambda value: value in ("preferred", "required"), "'preferred' or 'required'"),
    "reasoning-effort": (_is_text, "a string"),
    "skills": (lambda value: _is_list_of(str, value), "a list of skill names"),
    "hooks": (_is_hook_map, "a mapping of event names to lists of hooks"),
    "github": (_is_github, "a mapping of 'toolsets' to a list of names and 'permissions' to a mapping"),
    "infer": (_is_flag, "true or false"),
    "disable-model-invocation": (_is_flag, "true or false"),
    "user-invocable": (_is_flag, "true or false"),
    "include-custom-instructions": (_is_flag, "true or false"),
    "deferred-tool-loading": (_is_flag, "true or false"),
    "strict-tools-list": (_is_flag, "true or false"),
}
NOT_LOADED = "Copilot CLI does not load the agent and prints no message"


def _mcp_server_needs(config: Dict[str, Any]) -> Optional[str]:
    """Return what an agent's mcp-servers entry must have and lacks, or None."""
    kind = config.get("type", "local")
    if kind in ("local", "stdio"):
        complete = _is_text(config.get("command")) and _is_list_of(str, config.get("args"))
        needed = "'command' (text), 'args' (a list) and 'tools' (a list, [\"*\"] for all)"
    elif kind in ("http", "sse"):
        complete = _is_text(config.get("url"))
        needed = "'url' (text) and 'tools' (a list, [\"*\"] for all)"
    else:
        return "type 'local', 'stdio', 'http' or 'sse'"
    return None if complete and _is_list_of(str, config.get("tools")) else needed


# --------------------------------------------------------------------------
# What the fields of a marketplace.json must hold. With one wrong value, null
# included, Copilot CLI rejects the file and with it every plugin that it
# lists (the same in 1.0.95, 1.0.108, 1.0.124 and 1.0.129).
# --------------------------------------------------------------------------

def _is_email(value: Any) -> bool:
    return value == "" or _is_text(value) and bool(EMAIL.fullmatch(value))


def _is_url(value: Any) -> bool:
    if not _is_text(value):
        return False
    try:
        parts = urlsplit(value.strip())
    except ValueError:  # such as a host with an opening bracket only
        return False
    return bool(parts.scheme) and (parts.scheme not in ("http", "https") or bool(re.fullmatch(r"\S+", parts.netloc)))


def _is_owner(value: Any) -> bool:
    return isinstance(value, dict) and _is_text(value.get("name")) and _is_email(value.get("email", ""))


def _is_author(value: Any) -> bool:
    return _is_owner(value) and ("url" not in value or _is_url(value["url"]))


def _is_market_metadata(value: Any) -> bool:
    return isinstance(value, dict) and all(_is_text(value.get(key, "")) for key in ("version", "description",
                                                                                   "pluginRoot"))


def _is_market_name(value: Any) -> bool:
    return _is_text(value) and bool(MARKET_NAME.fullmatch(value))


def _is_text_or_texts(value: Any) -> bool:
    return _is_text(value) or _is_list_of(str, value)


def _is_text_or_object(value: Any) -> bool:
    return isinstance(value, (str, dict))


def _is_remote_source(value: Any) -> bool:
    if not isinstance(value, dict) or not all(_is_text(value.get(key, "")) for key in ("ref", "path")):
        return False
    if not re.fullmatch(r"[0-9A-Fa-f]{40}", str(value.get("sha", "0" * 40))):
        return False
    kind, url = value.get("source"), value.get("url")
    if kind == "github":
        return bool(re.fullmatch(r"[^/]+/[^/]+", str(value.get("repo"))))
    if kind == "git-subdir":  # its url may also be owner/repo or git@host:owner/repo.git
        return bool(value.get("path")) and (_is_url(url) or bool(re.fullmatch(r"\S+/\S+", str(url))))
    return kind == "url" and _is_url(url)


_MARKET_NAME_RULE = (_is_market_name, "1-64 letters, digits, hyphens and single dots, with no dot at either end")
_TEXT_RULE = (_is_text, "a string")
_TEXTS_RULE = (lambda value: _is_list_of(str, value), "a list of strings")
_URL_RULE = (_is_url, "a URL such as https://example.com")
_PATHS_RULE = (_is_text_or_texts, "a string or a list of strings")
_CONFIG_RULE = (_is_text_or_object, "a string or an object")
MARKET_VALUES: FieldRules = {
    "name": _MARKET_NAME_RULE,
    "owner": (_is_owner, "an object with a string 'name' and, if given, a valid 'email'"),
    "metadata": (_is_market_metadata, "an object whose 'version', 'description' and 'pluginRoot' are strings"),
    "plugins": (lambda value: isinstance(value, list), "a list"),
}
ENTRY_VALUES: FieldRules = {
    "name": _MARKET_NAME_RULE,
    "source": (lambda value: _is_text(value) or _is_remote_source(value),
               "a folder of the marketplace such as './my-plugin', {'source': 'github', 'repo': 'owner/repo'}, "
               "{'source': 'url', 'url': URL} or {'source': 'git-subdir', 'url': URL, 'path': FOLDER}"),
    "description": _TEXT_RULE, "version": _TEXT_RULE, "license": _TEXT_RULE, "category": _TEXT_RULE,
    "author": (_is_author, "an object with a string 'name' and, if given, a valid 'email' and 'url'"),
    "homepage": _URL_RULE, "repository": _URL_RULE,
    "keywords": _TEXTS_RULE, "tags": _TEXTS_RULE,
    "commands": _PATHS_RULE, "agents": _PATHS_RULE, "skills": _PATHS_RULE,
    "hooks": _CONFIG_RULE, "mcpServers": _CONFIG_RULE, "lspServers": _CONFIG_RULE,
    "strict": (_is_flag, "true or false"),
}
REQUIRED_IN_MARKETPLACE = {"name", "owner", "plugins", "source"}
NOT_ADDED = "otherwise Copilot CLI rejects the whole marketplace"


# --------------------------------------------------------------------------
# Validator
# --------------------------------------------------------------------------

class Validator:
    def __init__(self, python_min: Tuple[int, int]) -> None:
        self.findings: List[Finding] = []
        self.python_min = python_min
        self.counts = {"skills": 0, "agents": 0, "plugins": 0, "marketplaces": 0}
        self._seen: Set[Path] = set()
        self._manifests: Dict[Path, Dict[str, Any]] = {}  # plugin.json files that were read, for the marketplace check
        self.base: Optional[Path] = None
        self._python_checked = 0
        self._python_unchecked = 0

    # -- reporting -------------------------------------------------------
    def _rel(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.base)) if self.base else str(path)
        except ValueError:
            return str(path)

    def error(self, path: Path, message: str, line: Optional[int] = None) -> None:
        """Record an error about path, at line when given."""
        self.findings.append(Finding("ERROR", self._rel(path), message, line))

    def warning(self, path: Path, message: str, line: Optional[int] = None) -> None:
        """Record a warning about path, at line when given."""
        self.findings.append(Finding("WARNING", self._rel(path), message, line))

    def info(self, path: Path, message: str, line: Optional[int] = None) -> None:
        """Record a note about path, at line when given."""
        self.findings.append(Finding("INFO", self._rel(path), message, line))

    def _once(self, path: Path) -> bool:
        resolved = path.resolve()
        if resolved in self._seen:
            return False
        self._seen.add(resolved)
        return True

    def _read(self, path: Path, bom: str = "warn") -> Optional[str]:
        try:
            data = path.read_bytes()
        except OSError as exc:
            self.error(path, f"cannot read file: {exc}")
            return None
        if data.startswith(b"\xef\xbb\xbf"):
            if bom == "error":
                self.error(path, "file starts with a UTF-8 byte-order mark; save it as UTF-8 without "
                                 "a BOM (Copilot CLI rejects a marketplace.json that has one)")
            elif bom == "warn":
                self.warning(path, "file starts with a UTF-8 byte-order mark; current Copilot CLI "
                                   "accepts it, but save it without a BOM for other tools and "
                                   "older CLI versions")
            data = data[3:]
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            self.error(path, f"file is not valid UTF-8: {exc}")
            return None

    def _load_json(self, path: Path, bom: str = "warn") -> Optional[Any]:
        text = self._read(path, bom)
        if text is None:
            return None
        try:
            return json.loads(text)
        except ValueError as exc:
            self.error(path, f"invalid JSON: {exc}")
            return None

    # -- dispatch --------------------------------------------------------
    def validate_path(self, path: Path) -> None:
        """Check path as what it is: a customization file, a plugin, a repository, or a skills or agents folder."""
        path = Path(os.path.abspath(path))  # "." has no name to compare; resolve() would leave a link's own name
        if path.is_file():
            self._validate_file(path)
        elif path.is_dir():
            before = len(self.findings), dict(self.counts)
            self._validate_folder(path)
            if (len(self.findings), self.counts) == before:
                self.warning(path, "no Copilot agents, skills, plugin, or marketplace found here")
        else:
            self.error(path, "path does not exist")

    def _validate_file(self, path: Path) -> None:
        if path.name.lower() == "skill.md":
            self.validate_skill_dir(path.parent)
        elif path.name.endswith(".agent.md"):
            self.validate_agent(path)
        elif path.name == "plugin.json":
            self.validate_plugin(_described_folder(path))
        elif path.name == "marketplace.json":
            self.validate_marketplace(path)
        else:
            self.error(path, "unrecognized file; expected SKILL.md, *.agent.md, "
                             "plugin.json, or marketplace.json")

    def _validate_folder(self, path: Path) -> None:
        if _plugin_file(path):
            self.validate_plugin(path)
        elif _skill_file_name(path):
            self.validate_skill_dir(path)
        elif path.name == "skills":
            self.validate_skills_dir(path)
        elif path.name == "agents":
            in_plugin = path.parent.name == "com.github.copilot" or _plugin_file(path.parent) is not None
            self.validate_agents_dir(path, plugin_folders=[path] if in_plugin else None)
        market = next((path / place for place in MARKETPLACE_FILES if (path / place).is_file()), None)
        if market:
            self.validate_marketplace(market)
        for places, check in ((AGENT_PLACES, self.validate_agents_dir), (SKILL_PLACES, self.validate_skills_dir)):
            for place in places:  # path is the folder that holds .github, or .github itself
                folder = path / place if path.name != place.split("/")[0] else path.parent / place
                if folder.is_dir():
                    check(folder)

    # -- skills ----------------------------------------------------------
    def validate_skills_dir(self, skills: Path) -> None:
        """Check every skill in a skills/ folder, including skills nested in grouping folders, and duplicates."""
        names: Dict[str, Path] = {}
        for child in sorted(p for p in skills.iterdir() if p.is_dir()):
            if _skill_file_name(child):
                found = [(child, False)]
            else:
                found = [(nested, True) for nested in _nested_skill_dirs(child)]
            for folder, nested in found:
                if nested:
                    self._unfit_for_plugins(folder / "SKILL.md", "skill is nested in a grouping folder; the Agent "
                                            "Plugins specification and surfaces other than Copilot CLI look only at "
                                            f"{skills.name}/<name>/SKILL.md")
                name = self.validate_skill_dir(folder)
                if name and name in names:
                    self.error(folder / "SKILL.md", f"duplicate skill name {name!r} "
                               f"(also in {self._rel(names[name])})")
                if name:
                    names[name] = folder

    def _parse_frontmatter(self, path: Path, text: str, invalid: str,
                           missing: str) -> Optional[Tuple[Dict[str, Any], str, str, int]]:
        """Return (data, raw, body, body_line), or report why the frontmatter is unusable and return None."""
        try:
            data, raw, body, body_line = load_frontmatter(text)
        except YamlUnsupported as exc:
            self.warning(path, f"frontmatter uses {exc}, which this validator does not parse; "
                               "other checks were skipped, so confirm loading with "
                               "probe_copilot_cli.py", exc.line)
            return None
        except YamlError as exc:
            self.error(path, f"invalid YAML frontmatter: {exc}; {invalid}", exc.line)
            return None
        if data is None:
            self.error(path, missing, 1)
            return None
        return data, raw, body, body_line

    def validate_skill_dir(self, folder: Path) -> Optional[str]:
        """Check a skill folder: SKILL.md's name, frontmatter, and body, and its bundled files.

        Returns the skill's name, or None when the folder was already checked, its SKILL.md is unusable, or the
        name is not a string.
        """
        if not self._once(folder):
            return None
        parsed = self._load_skill(folder)
        if parsed is None:
            return None
        skill = folder / "SKILL.md"
        data, raw, body, body_line = parsed
        name = data.get("name")
        self._check_skill_name(skill, name, raw, folder)
        self._check_skill_description(skill, data.get("description"), raw)
        self._check_skill_fields(skill, data, raw)
        self._check_body(skill, body, body_line, folder)
        self._check_skill_files(folder)
        self._check_script_names(skill, body, body_line, folder)
        for inner in _nested_skill_dirs(folder):
            if inner.relative_to(folder).parts[0] not in ("assets", "references", "scripts"):
                self.warning(inner, "this skill is inside another skill's folder, so Copilot CLI does not load "
                                    "it; move it beside that skill")
        return name if isinstance(name, str) else None

    def _load_skill(self, folder: Path) -> Optional[Tuple[Dict[str, Any], str, str, int]]:
        """Read and parse the folder's SKILL.md; report why when it is unusable and return None."""
        actual = _skill_file_name(folder)
        if actual != "SKILL.md":
            if actual:
                self.error(folder / actual, "rename to SKILL.md; the specification and "
                                            "Agent Plugins discovery require that exact name")
            else:
                self.error(folder, "missing SKILL.md")
            return None
        self.counts["skills"] += 1
        skill = folder / "SKILL.md"
        text = self._read(skill)
        if text is None:
            return None
        return self._parse_frontmatter(skill, text, "Copilot fails to load this skill, or loads it without its name "
                                       "and description", "missing YAML frontmatter; the file must start with a "
                                       "'---' line, and Copilot will not load the skill")

    def _check_skill_name(self, skill: Path, name: Any, raw: str, folder: Path) -> None:
        if not isinstance(name, str) or not name:
            self.error(skill, "frontmatter 'name' is required and must be a string", 2)
            return
        line = key_line(raw, "name")
        if len(name) > 64:
            self.error(skill, f"name is {len(name)} characters; the limit is 64 "
                              "and Copilot will not load the skill", line)
        if not SKILL_NAME.match(name):
            self.error(skill, f"name {name!r} must use lowercase letters, digits, and single "
                              "hyphens, without leading or trailing hyphens", line)
        if name != folder.name:
            self.error(skill, f"name {name!r} must match its directory name "
                              f"{folder.name!r}", line)

    def _check_skill_description(self, skill: Path, description: Any, raw: str) -> None:
        line = key_line(raw, "description")
        if not isinstance(description, str) or not description.strip():
            self.error(skill, "frontmatter 'description' is required and must be a non-empty "
                              "string", line or 2)
            return
        if js_length(description) > 1024:
            self.error(skill, f"description is {js_length(description)} characters as Copilot "
                              "counts them (UTF-16 code units); the limit is 1024 and Copilot "
                              "will not load the skill", line)
        if not re.search(r"\bwhen\b", description, re.IGNORECASE):
            self.info(skill, "description does not say when to use the skill; Copilot "
                             "selects skills from this text", line)

    def _unfit_for_plugins(self, path: Path, message: str, line: Optional[int] = None) -> None:
        """Report what Copilot CLI accepts in a project, but not in the skills of an Agent Plugins plugin."""
        if _in_agent_plugin(path.parent):
            self.error(path, f"{message}; Copilot CLI 1.0.129 does not load the skill from an Agent Plugins plugin",
                       line)
        else:
            self.warning(path, message, line)

    def _check_allowed_tools(self, skill: Path, allowed: Any, line: Optional[int]) -> None:
        if isinstance(allowed, list) and all(isinstance(tool, str) for tool in allowed):
            self._unfit_for_plugins(skill, "allowed-tools should be a space-separated string", line)
        elif not isinstance(allowed, str):
            self.error(skill, "allowed-tools must be a space-separated string; otherwise Copilot CLI does not load "
                              "the skill", line)
        if re.search(r"\b(shell|bash|powershell|execute)\b", str(allowed), re.IGNORECASE):
            self.warning(skill, "allowed-tools pre-approves shell commands, removing the confirmation step; keep it "
                                "only for reviewed, trusted scripts", line)

    def _check_skill_fields(self, skill: Path, data: Dict[str, Any], raw: str) -> None:
        compatibility = data.get("compatibility", "x")
        if not isinstance(compatibility, str) or not 1 <= js_length(compatibility) <= 500:
            self.error(skill, "compatibility must be a string of 1-500 characters",
                       key_line(raw, "compatibility"))
        if not isinstance(data.get("license", ""), str):
            self._unfit_for_plugins(skill, "license should be a string", key_line(raw, "license"))
        self._check_string_map(skill, data, raw, "metadata")
        if "allowed-tools" in data:
            self._check_allowed_tools(skill, data["allowed-tools"], key_line(raw, "allowed-tools"))
        for key in ("user-invocable", "disable-model-invocation"):
            if key in data and not isinstance(data[key], bool):
                self.error(skill, f"{key} must be true or false", key_line(raw, key))
        if data.get("user-invocable") is False and data.get("disable-model-invocation") is True:
            self.warning(skill, "user-invocable: false with disable-model-invocation: true "
                                "makes the skill unusable")
        if not isinstance(data.get("argument-hint"), (str, type(None))):
            self.error(skill, "argument-hint must be a string", key_line(raw, "argument-hint"))
        for key in sorted(set(data) - SKILL_KEYS):
            self.warning(skill, f"unknown frontmatter field {key!r}; Copilot ignores it",
                         key_line(raw, key))

    def _check_string_map(self, path: Path, data: Dict[str, Any], raw: str, key: str) -> None:
        if key not in data:
            return
        value = data[key]
        if not isinstance(value, dict):
            self._unfit_for_plugins(path, f"{key} should be a mapping of string keys to string values",
                                    key_line(raw, key))
        elif any(not isinstance(v, str) for v in value.values()):
            self._unfit_for_plugins(path, f"{key} values should be strings; quote numbers and booleans",
                                    key_line(raw, key))

    def _check_body(self, path: Path, body: str, body_line: int, folder: Path) -> None:
        if not body.strip():
            self.warning(path, "instructions body is empty")
            return
        line_count = body.count("\n") + 1
        if line_count > 500:
            self.warning(path, f"body has {line_count} lines; keep SKILL.md under 500 lines and "
                               "move detail into referenced files")
        self._check_links(path, body, body_line, folder)

    def _check_links(self, path: Path, body: str, body_line: int, folder: Path) -> None:
        """Report links to missing files, but not those that are only shown in code or commented out."""
        prose = NO_PROSE.sub(lambda left_out: "\n" * left_out.group().count("\n"), body)
        for link in LINK.finditer(prose):
            target, line = link.group(1).strip("<>"), body_line + prose.count("\n", 0, link.start())
            if re.match(r"^[a-z][a-z0-9+.-]+:", target, re.IGNORECASE) or target.startswith("#"):
                continue  # a web address or a heading; a single letter before the colon is a Windows drive
            name = target.split("#", 1)[0]
            if name.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", name):
                self.warning(path, f"link {target!r} uses an absolute local path", line)
            elif name and not os.path.exists(folder / name) and not os.path.exists(folder / unquote(name)):
                self.error(path, f"link target {name!r} does not exist relative to {self._rel(folder)}", line)

    def _check_skill_files(self, folder: Path) -> None:
        for file in sorted(folder.rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            if file.stat().st_size > MAX_ASSET_BYTES:
                self.warning(file, "bundled file exceeds 5 MB")
            if file.suffix == ".py":
                self._check_python(file)

    def _check_script_names(self, skill: Path, body: str, body_line: int, folder: Path) -> None:
        """Report scripts that SKILL.md names but the skill lacks, and scripts that no file of the skill names."""
        if not (folder / "scripts").is_dir():
            return  # a path such as scripts/build.py then mostly means a script of the user's project
        shown = re.sub(r"<!--.*?(?:-->|\Z)", lambda left_out: "\n" * left_out.group().count("\n"), body, flags=re.DOTALL)
        first = {found.group(1): found.start() for found in reversed(list(SCRIPT_PATH.finditer(shown)))}
        for name, start in sorted(first.items(), key=lambda item: item[1]):
            if not os.path.exists(folder / name):
                self.warning(skill, f"SKILL.md names {name}, which is not in the skill's folder",
                             body_line + shown.count("\n", 0, start))
        texts = {file: file.read_text(encoding="utf-8", errors="replace") for file in sorted(folder.rglob("*"))
                 if file.suffix in SCRIPT_SUFFIXES | {".md"} and file.is_file() and "__pycache__" not in file.parts}
        for script in texts:
            if folder / "scripts" not in script.parents or re.match(r"__|test_", script.name):
                continue
            named = re.compile(rf"\b{re.escape(script.stem)}\b")  # also as a module: import x, python -m scripts.x
            if not any(named.search(text) for file, text in texts.items() if file != script):
                self.warning(script, "no file of the skill names this script, so agents will not run it; name it in "
                                     "SKILL.md, or remove it")

    def _check_python(self, file: Path) -> None:
        source = self._read(file, bom="ignore")
        if source is None:
            return
        if sys.version_info[:2] < self.python_min:
            self._python_unchecked += 1  # an older interpreter would reject valid newer syntax
            return
        self._python_checked += 1
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                compile(source, str(file), "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as exc:
                message = exc.msg if isinstance(exc, SyntaxError) else str(exc)
                self.error(file, f"Python syntax error: {message}", getattr(exc, "lineno", None))
                return
            for item in caught:
                self.warning(file, f"{item.category.__name__}: {item.message}", item.lineno)
            if sys.version_info[:2] > self.python_min:
                try:
                    ast.parse(source, str(file), feature_version=self.python_min)
                except (SyntaxError, ValueError) as exc:
                    message = exc.msg if isinstance(exc, SyntaxError) else str(exc)
                    self.warning(file, f"syntax newer than Python {self.python_min[0]}."
                                       f"{self.python_min[1]}: {message} (best-effort check; "
                                       "run under the minimum interpreter to confirm)",
                                 getattr(exc, "lineno", None))

    def finish(self) -> None:
        """Add run-level notes; call once after all paths were validated."""
        running = "{}.{}".format(*sys.version_info[:2])
        floor = "{}.{}".format(*self.python_min)
        if self._python_unchecked:
            self.findings.append(Finding(
                "INFO", "(run)", f"{self._python_unchecked} Python file(s) were not syntax-checked: "
                f"Python {running} is older than --python-min {floor}"))
        if self._python_checked:
            self.findings.append(Finding(
                "INFO", "(run)", f"only the syntax of {self._python_checked} Python file(s) was checked; "
                "a newer library feature, such as tomllib, zip(strict=) or a runtime X | None, shows only "
                f"when the code runs, so run each script's tests under Python {floor}"))
        if self._python_checked and sys.version_info[:2] > self.python_min:
            self.findings.append(Finding(
                "INFO", "(run)", f"Python {running} finds most, but not all, syntax that is too new for "
                f"{floor} (it misses nested same-quote f-strings), so also run this validator under "
                f"Python {floor}"))

    # -- agents ----------------------------------------------------------
    def validate_agents_dir(self, agents: Path, plugin_folders: Optional[List[Path]] = None) -> None:
        """Check every agent file in an agents folder and its subfolders, and report duplicate agent IDs.

        For a plugin, plugin_folders holds all folders from which it loads agents: Copilot CLI looks only at
        the files that lie directly in them. A plain .md file in a subfolder counts as notes, not as an agent.
        """
        ids: Dict[str, Path] = {}
        for file in sorted(p for p in agents.rglob("*") if p.is_file() and p.suffix == ".md"):
            if file.parent != agents and not file.name.endswith(".agent.md"):
                continue
            if plugin_folders is not None and file.parent != agents:
                if file.parent not in plugin_folders:
                    self.error(file, "Copilot CLI does not load agents from subfolders of a plugin's agents "
                                     f"folder and prints no message; move the file to {agents.name}/")
                continue
            if not file.name.endswith(".agent.md") and agents.parent.name != ".claude":
                self.info(file, "a plain .md file here loads as an agent; the usual ending .agent.md tells agents "
                                "from notes")
            agent_id = self.validate_agent(file, agents)
            if agent_id:
                if agent_id in ids:
                    self.error(file, f"duplicate agent ID {agent_id!r} "
                                     f"(also {self._rel(ids[agent_id])})")
                ids[agent_id] = file

    def validate_agent(self, file: Path, agents: Optional[Path] = None) -> Optional[str]:
        """Check a custom agent file: its name, frontmatter fields, and instructions body.

        agents is the agents folder in which the file was found. Returns the agent ID, or None when the file
        was already checked.
        """
        if not self._once(file):
            return None
        self.counts["agents"] += 1
        stem = self._agent_id(file, agents or file.parent)
        text = self._read(file)
        if text is None:
            return stem
        parsed = self._parse_frontmatter(file, text, "Copilot skips this agent",
                                         "missing YAML frontmatter; Copilot skips agents without a "
                                         "frontmatter 'description'")
        if parsed is None:
            return stem
        data, raw, body, body_line = parsed
        self._check_agent_identity(file, data, raw, stem)
        self._check_tools(file, data, raw)
        self._check_agent_fields(file, data, raw)
        self._check_handoffs(file, data, raw)
        self._check_mcp_servers(file, data, raw)
        self._check_string_map(file, data, raw, "metadata")
        self._check_agent_rest(file, data, raw, body, body_line)
        return stem

    def _agent_id(self, file: Path, agents: Path) -> str:
        """Return the agent ID, reporting file names Copilot rejects or that break the style.

        The ID is the file name without .agent.md or .md, after the names of the subfolders: team--reviewer.
        """
        stem = file.name[:-len(".agent.md")] if file.name.endswith(".agent.md") else file.stem
        if not AGENT_FILE_CHARS.match(stem):
            self.error(file, f"agent file name {file.name!r} may contain only letters, digits, "
                             "'.', '-', and '_'; the agent ID comes from the file name")
        elif not AGENT_FILE_STYLE.match(stem):
            self.warning(file, f"use a lowercase, hyphenated file name such as "
                               f"{stem.lower().replace('_', '-')!r}.agent.md")
        subfolders = file.parent.relative_to(agents).parts
        if subfolders:
            stem = "--".join([*subfolders, stem])
            self.info(file, f"Copilot CLI starts this agent as {stem!r}; VS Code and the cloud agent do not "
                            "document agents in subfolders")
        return stem

    def _check_agent_identity(self, file: Path, data: Dict[str, Any], raw: str, stem: str) -> None:
        description, line = data.get("description"), key_line(raw, "description") or 2
        if not isinstance(description, str):
            self.error(file, "frontmatter 'description' is required; Copilot skips agents without it", line)
        elif not description.strip():
            self.error(file, "description is empty; say what the agent does and when to select it", line)
        name = data.get("name")
        if isinstance(name, str) and name != stem:
            self.info(file, f"name {name!r} is a display name; the agent ID is {stem!r} "
                            "(from the file name)", key_line(raw, "name"))

    def _check_agent_fields(self, file: Path, data: Dict[str, Any], raw: str) -> None:
        for key, (accepts, requirement) in AGENT_VALUES.items():
            if key in data and not accepts(data[key]):
                self.error(file, f"{key} must be {requirement}; with any other value {NOT_LOADED}",
                           key_line(raw, key))
        effort = data.get("reasoning-effort")
        if isinstance(effort, str) and effort not in REASONING_EFFORTS:
            self.warning(file, "reasoning-effort should be one of " + ", ".join(sorted(REASONING_EFFORTS)),
                         key_line(raw, "reasoning-effort"))
        if "infer" in data:
            self.warning(file, "'infer' is retired; use disable-model-invocation and "
                               "user-invocable", key_line(raw, "infer"))
        if data.get("user-invocable") is False and data.get("disable-model-invocation") is True:
            self.warning(file, "user-invocable: false with disable-model-invocation: true makes "
                               "the agent unusable")
        if data.get("hooks"):
            self.info(file, "only the shape of hooks is checked; an unknown event or an incomplete hook also "
                            "keeps the agent from loading, so start it with probe_copilot_cli.py --agent",
                      key_line(raw, "hooks"))
        self._check_ide_fields(file, data, raw)

    def _check_ide_fields(self, file: Path, data: Dict[str, Any], raw: str) -> None:
        """Check the fields that Copilot CLI ignores."""
        target = data.get("target")
        if target is not None:
            if target not in ("vscode", "github-copilot"):
                self.error(file, "target must be 'vscode' or 'github-copilot'", key_line(raw, "target"))
            else:
                self.warning(file, f"target {target!r} names one environment for the agent; omit it for a "
                                   "cross-surface agent. Copilot CLI ignores the field, and VS Code uses it "
                                   "only to check the file", key_line(raw, "target"))
        if "argument-hint" in data and not isinstance(data["argument-hint"], str):
            self.error(file, "argument-hint must be a string", key_line(raw, "argument-hint"))
        if "agents" in data and not _is_list_of(str, data["agents"]):
            self.error(file, "agents must be a list of agent names", key_line(raw, "agents"))
        for key, place in CLI_IGNORED_AGENT_KEYS.items():
            if key in data:
                self.info(file, f"{key} works only in {place}; Copilot CLI ignores it", key_line(raw, key))

    def _check_agent_rest(self, file: Path, data: Dict[str, Any], raw: str, body: str, body_line: int) -> None:
        for key in sorted(set(data) - AGENT_KEYS):
            self.warning(file, f"unknown frontmatter field {key!r}; Copilot CLI warns and other "
                               "surfaces ignore it", key_line(raw, key))
        if not body.strip():
            self.warning(file, "agent instructions body is empty")
        elif js_length(body) > AGENT_BODY_LIMIT:
            self.error(file, f"instructions body is {js_length(body)} characters; Copilot cloud "
                             f"agent accepts at most {AGENT_BODY_LIMIT}", body_line)

    def _check_tools(self, file: Path, data: Dict[str, Any], raw: str) -> None:
        if "tools" not in data:
            return
        tools = data["tools"]
        line = key_line(raw, "tools")
        if isinstance(tools, str):
            tools = [t.strip() for t in tools.split(",") if t.strip()]
        if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
            self.error(file, "tools must be a list of strings or a comma-separated string", line)
            return
        if not tools:
            self.info(file, "tools is empty, so the agent has no tools", line)
            return
        lowered = {t.lower() for t in tools}
        for tool in tools:
            low = tool.lower()
            if tool == "*" or low in TOOL_ALIASES or low in TOOL_COMPAT:
                continue
            if NAMESPACED_TOOL.match(tool):
                continue
            self.warning(file, f"tool {tool!r} is not a documented cross-surface alias; "
                               "surfaces that do not define it ignore it", line)
        if "search" in lowered and not {"grep", "glob"} & lowered:
            self.info(file, "Copilot CLI before 1.0.107 may grant no file-search tools for 'search' "
                            "alone; add 'Grep' and 'Glob' if the agent must work there", line)
        if "*" in tools and len(tools) > 1:
            self.info(file, "'*' already grants every tool; the other entries are redundant", line)

    def _check_handoffs(self, file: Path, data: Dict[str, Any], raw: str) -> None:
        if "handoffs" not in data:
            return
        handoffs = data["handoffs"]
        line = key_line(raw, "handoffs")
        if not isinstance(handoffs, list):
            self.error(file, "handoffs must be a list of mappings", line)
            return
        for index, item in enumerate(handoffs):
            if not isinstance(item, dict) or not all(isinstance(item.get(key), str)
                                                     for key in ("label", "agent", "prompt")):
                self.error(file, f"handoffs[{index}] needs string 'label', 'agent' and 'prompt'", line)
            elif "send" in item and not isinstance(item["send"], bool):
                self.error(file, f"handoffs[{index}].send must be true or false", line)

    def _check_mcp_servers(self, file: Path, data: Dict[str, Any], raw: str) -> None:
        if "mcp-servers" not in data:
            return
        servers = {} if data["mcp-servers"] is None else data["mcp-servers"]
        line = key_line(raw, "mcp-servers")
        if not isinstance(servers, dict):
            self.error(file, "mcp-servers must be a mapping of server names to configurations", line)
            return
        self.info(file, "mcp-servers in agent frontmatter is not used by VS Code and other IDEs",
                  line)
        for server, config in servers.items():
            if isinstance(config, dict):
                self._check_mcp_server(file, f"mcp-servers.{server}", config, line)
            else:
                self.error(file, f"mcp-servers.{server} must be a mapping", line)

    def _check_mcp_server(self, file: Path, label: str, config: Dict[str, Any], line: Optional[int]) -> None:
        needed = _mcp_server_needs(config)
        if needed:
            self.error(file, f"{label} needs {needed}; otherwise {NOT_LOADED}", line)
        if not _is_text(config.get("cwd", "")) or not isinstance(config.get("timeout", 0), (int, float)):
            self.error(file, f"{label} cwd must be text and timeout must be a number; otherwise {NOT_LOADED}", line)
        headers, env = config.get("headers", {}), config.get("env", {})
        if not _is_text_map(headers) or not _is_text_map(env):
            self.error(file, f"{label} headers and env must map names to text (quote numbers); "
                             f"otherwise {NOT_LOADED}", line)
            return
        for header, value in headers.items():
            if str(header).lower() in CREDENTIAL_HEADERS and "$" not in value:
                self.error(file, f"{label} header {header!r} carries credentials; {SECRET_REFERENCE}", line)
        for env_key, env_value in env.items():
            if SECRET_NAME.search(str(env_key)) and env_value and "$" not in env_value:
                self.error(file, f"{label} env {env_key!r} looks like a literal secret; {SECRET_REFERENCE}", line)

    # -- plugins ---------------------------------------------------------
    def validate_plugin(self, root: Path) -> None:
        """Check a plugin's plugin.json and the skills and agents it loads."""
        manifest = _plugin_file(root) or root / "plugin.json"
        if not self._once(manifest):
            return
        self.counts["plugins"] += 1
        data = self._load_json(manifest)
        if not isinstance(data, dict):
            if data is not None:
                self.error(manifest, "plugin.json must contain a JSON object")
            return
        self._manifests[manifest.resolve()] = data
        agent_plugins = AP_SCHEMA.fullmatch(str(data.get("$schema")))
        if agent_plugins:
            if manifest.parent != root:
                self.error(manifest, "an Agent Plugins manifest must be the plugin.json at the plugin's root; Copilot "
                                     "CLI 1.0.129 rejects this plugin")
            self._check_components(*self._ap_layout(root, manifest, data, version=agent_plugins.group(1)))
        else:
            self._check_components(*self._legacy_layout(root, manifest, data))

    def _check_components(self, skills: List[Path], agents: List[Path]) -> None:
        """Check the skills and agents that a plugin loads from these folders and files, if they exist."""
        for place in skills:
            if place.is_dir() and _skill_file_name(place):
                self.validate_skill_dir(place)
            elif place.is_dir():
                self.validate_skills_dir(place)
        for place in agents:
            if place.is_dir():
                self.validate_agents_dir(place, plugin_folders=agents)
            elif place.is_file():
                self.validate_agent(place)

    def _ap_layout(self, root: Path, manifest: Path, data: Dict[str, Any],
                   version: str) -> Tuple[List[Path], List[Path]]:
        """Check an Agent Plugins plugin's manifest and layout; return its skills and agents folders."""
        if version in AP_VERSION_KEYS:
            self._check_ap_manifest(manifest, data, version)
        else:
            self.error(manifest, f"Copilot CLI does not know Agent Plugins version {version!r}: it loads "
                                 "nothing from this plugin (1.0.124 does not even say so). Use " + AP1_SCHEMA)
        legacy_agents = root / "agents"
        if legacy_agents.is_dir() and any(legacy_agents.glob("*.md")):
            self.error(legacy_agents, "Agent Plugins manifests load agents only from "
                                      "com.github.copilot/agents/; these files are ignored")
        portable_hooks = version != "1.0.0"  # since 1.1, hooks.json at the root is a component of its own
        for name in ("commands", "rules", "lsp.json") + (() if portable_hooks else ("hooks", "hooks.json")):
            if (root / name).exists():
                self.warning(root / name, "Agent Plugins manifests read this component only under "
                                          "com.github.copilot/; it is ignored at the root")
        if (root / ".mcp.json").exists():
            self.warning(root / ".mcp.json", "Agent Plugins manifests use a root mcp.json with its "
                                             "own $schema; .mcp.json is ignored")
        if (root / "SKILL.md").exists():
            self.warning(root / "SKILL.md", "Agent Plugins manifests have no root SKILL.md fallback; "
                                            "put skills under skills/<name>/SKILL.md")
        if (root / "mcp.json").is_file():
            self._check_ap_mcp(root / "mcp.json", version)
        return [root / "skills"], [root / "com.github.copilot" / "agents"]

    def _legacy_layout(self, root: Path, manifest: Path, data: Dict[str, Any]) -> Tuple[List[Path], List[Path]]:
        """Check a legacy plugin's manifest and layout; return the places of its skills and agents."""
        schema = data.get("$schema")
        if schema is not None:
            self.warning(manifest, f"unrecognized $schema {schema!r}; Copilot treated such "
                                   "manifests as legacy. Use " + AP1_SCHEMA)
        self._check_legacy_manifest(manifest, data)
        namespaced = root / "com.github.copilot" / "agents"
        if namespaced.is_dir() and any(namespaced.glob("*.md")):
            self.warning(namespaced, "legacy manifests load agents from agents/ (or the "
                                     "'agents' field), not com.github.copilot/agents/; add the "
                                     "Agent Plugins 1.0 $schema or move these files")
        skills = self._named_places(root, manifest, data, "skills")
        if _skill_file_name(root) and (root / "skills").is_dir():
            self.warning(root / "SKILL.md", "Copilot CLI ignores a SKILL.md at the root of a plugin that has a "
                                            "skills folder; move it to skills/<name>/")
        elif _skill_file_name(root):
            skills.append(root)
        return skills, self._named_places(root, manifest, data, "agents")

    def _named_places(self, root: Path, manifest: Path, data: Dict[str, Any], key: str) -> List[Path]:
        """Return the folders and files from which a legacy plugin loads its skills or agents.

        The manifest names them in the field key; without a value, it is the folder of that name. Report what
        Copilot CLI passes over: one item that is no text disables the whole field.
        """
        nothing = f"Copilot CLI loads no {key} from it and prints no message"
        if data.get(key) in (None, ""):
            return [root / key]
        if not _is_text_or_texts(data[key]):
            self.error(manifest, f"{key} must be a string or a list of strings; {nothing}")
            return []
        places = []
        for item in [data[key]] if _is_text(data[key]) else data[key]:
            place = Path(os.path.normpath(root / item))
            usable = os.path.isdir(place) or key == "agents" and os.path.isfile(place) and place.suffix == ".md"
            if usable and root in (place, *place.parents):
                places.append(place)
            else:
                kind = "folder or .md file" if key == "agents" else "folder"
                self.error(manifest, f"{key} names {item!r}, which is no {kind} in the plugin; {nothing}")
        return places

    def _check_ap_manifest(self, manifest: Path, data: Dict[str, Any], version: str) -> None:
        if version != "1.0.0":
            self.info(manifest, f"Copilot CLI loads Agent Plugins {version}, but VS Code documents only "
                                "Agent Plugins 1.0 (December 2026)")
        for key in sorted(set(data) - AP_VERSION_KEYS[version]):
            self.error(manifest, f"field {key!r} is not allowed by the closed Agent Plugins {version} "
                                 "schema; Copilot ignores it (components use fixed locations)")
        name = data.get("name")
        if not isinstance(name, str) or not name:
            self.error(manifest, "'name' is required")
        elif len(name) > 64 or not AP1_PLUGIN_NAME.match(name):
            self.error(manifest, f"name {name!r} must be 1-64 lowercase letters, digits, '-' or '.', "
                                 "start and end alphanumeric, with no '--' or '..'")
        for key in ("version", "displayName", "description", "homepage", "repository", "license",
                    "privacyPolicyUrl", "termsOfServiceUrl"):
            if key in data and not isinstance(data[key], str):
                self.error(manifest, f"{key} must be a string")
        author = data.get("author")
        if author is not None:
            if not isinstance(author, dict) or set(author) - {"name", "email", "url"} or \
                    any(not isinstance(v, str) for v in author.values()):
                self.error(manifest, "author may contain only string name, email, and url")
        keywords = data.get("keywords")
        if keywords is not None and not (isinstance(keywords, list) and
                                         all(isinstance(k, str) for k in keywords)):
            self.error(manifest, "keywords must be a list of strings")
        extensions = data.get("extensions")
        if extensions is not None and not (isinstance(extensions, dict) and
                                           all(isinstance(v, dict) for v in extensions.values())):
            self.error(manifest, "extensions must map namespaces to objects")

    def _check_legacy_manifest(self, manifest: Path, data: Dict[str, Any]) -> None:
        name = data.get("name")
        if not isinstance(name, str) or len(name) > 64 or not LEGACY_PLUGIN_NAME.match(name):
            self.error(manifest, "'name' is required: 1-64 lowercase letters, digits, and hyphens")
        for key in sorted(set(data) - LEGACY_KEYS - {"$schema"}):
            self.warning(manifest, f"unknown plugin.json field {key!r}")

    def _check_ap_mcp(self, path: Path, version: str) -> None:
        data = self._load_json(path)
        if data is None:
            return
        schema = f"https://agent-plugins.org/schemas/{version}/mcp.schema.json"
        if not isinstance(data, dict) or data.get("$schema") != schema or \
                not isinstance(data.get("mcpServers"), dict) or set(data) - {"$schema", "mcpServers"}:
            self.error(path, f"mcp.json must contain only $schema ({schema}, the version of plugin.json) "
                             "and an mcpServers object; otherwise Copilot loads none of its servers")
            return
        for name, server in data["mcpServers"].items():
            kind = server.get("type") if isinstance(server, dict) else None
            if kind not in ("stdio", "streamable-http", "sse"):
                self.error(path, f"mcpServers.{name}.type must be stdio, streamable-http, or sse")
                continue
            if kind == "stdio":
                self._check_mcp_stdio(path, name, server)
            else:
                self._check_mcp_remote(path, name, server)

    def _check_mcp_stdio(self, path: Path, name: str, server: Dict[str, Any]) -> None:
        command = server.get("command")
        if not isinstance(command, str) or not command or \
                not (command.startswith("./") or "/" not in command and "\\" not in command):
            self.error(path, f"mcpServers.{name}.command must be a bare executable name or "
                             "a plugin-relative path starting with './'")

    def _check_mcp_remote(self, path: Path, name: str, server: Dict[str, Any]) -> None:
        url = server.get("url")
        if not isinstance(url, str) or not re.match(r"^https://|^http://(localhost|127\.|\[::1\])", url):
            self.error(path, f"mcpServers.{name}.url must use HTTPS (HTTP only for loopback)")
        headers = server.get("headers") or {}
        if not isinstance(headers, dict):
            self.error(path, f"mcpServers.{name}.headers must be a mapping")
            return
        for header in headers:
            if str(header).lower() in CREDENTIAL_HEADERS:
                self.error(path, f"mcpServers.{name} header {header!r} must not carry "
                                 "credentials in package files")

    # -- marketplaces ----------------------------------------------------
    def validate_marketplace(self, path: Path) -> None:
        """Check a marketplace.json and every local plugin it lists."""
        if not self._once(path):
            return
        self.counts["marketplaces"] += 1
        root = _described_folder(path)
        repository = _repository_root(root.resolve())
        if repository and not any((repository / place).is_file() for place in MARKETPLACE_FILES):
            self.warning(path, "this marketplace file is not at the root of its repository, where `copilot plugin "
                               "marketplace add owner/repo` looks for it; move it to .github/plugin/ at the root, "
                               "and point each source at its plugin's folder")
        data = self._load_json(path, bom="error")
        if not isinstance(data, dict):
            if data is not None:
                self.error(path, "marketplace.json must contain a JSON object")
            return
        self._check_market_values(path, "marketplace '{}'", data, MARKET_VALUES)
        plugins, names = data.get("plugins"), set()
        for index, entry in enumerate(plugins if isinstance(plugins, list) else []):
            label = f"plugins[{index}]"
            if not isinstance(entry, dict):
                self.error(path, f"{label} must be an object; {NOT_ADDED}")
                continue
            self._check_market_values(path, label + ".{}", entry, ENTRY_VALUES)
            if _is_text(entry.get("name")) and entry["name"] in names:
                self.error(path, f"duplicate plugin name {entry['name']!r}; {NOT_ADDED}")
            names.add(str(entry.get("name")))
            if _is_text(entry.get("source")):
                self._check_local_plugin(path, label, entry, root, data.get("metadata"))
            elif _is_remote_source(entry.get("source")):
                self.info(path, f"{label}.source is a remote source; it was not validated locally")
        if plugins == []:
            self.warning(path, "the marketplace lists no plugins")

    def _check_market_values(self, path: Path, label: str, data: Dict[str, Any], rules: FieldRules) -> None:
        """Report the fields of a marketplace file, or of one of its entries, that make Copilot CLI reject it."""
        for key, (accepts, requirement) in rules.items():
            if key in data and not accepts(data[key]):
                self.error(path, f"{label.format(key)} must be {requirement}; {NOT_ADDED}")
            elif key not in data and key in REQUIRED_IN_MARKETPLACE:
                self.error(path, f"{label.format(key)} is required: {requirement}; {NOT_ADDED}")
        name = data.get("name")
        if _is_market_name(name) and not AGENT_FILE_STYLE.match(name):
            self.warning(path, f"{label.format('name')} {name!r} should be lowercase words that are joined by single "
                               "hyphens; users type it in 'plugin@marketplace'")

    def _check_local_plugin(self, path: Path, label: str, entry: Dict[str, Any], root: Path, metadata: Any) -> None:
        """Check the plugin that an entry lists from a folder of the marketplace, and compare the two."""
        plugin_root = metadata.get("pluginRoot", "") if _is_market_metadata(metadata) else ""
        source, folder = entry["source"], _source_folder(root, plugin_root, entry["source"])
        if root not in (folder, *folder.parents):
            self.error(path, f"{label}.source {source!r} is outside the marketplace; Copilot CLI does not install "
                             "the plugin")
            return
        if not os.path.isdir(folder):
            self.error(path, f"{label}.source {source!r} does not exist relative to {self._rel(root / plugin_root)}")
            return
        manifest = _plugin_file(folder)
        if manifest is None:
            self.warning(path, f"{label}.source {source!r} has no plugin.json; Copilot CLI installs the plugin all the "
                               "same, but --plugin-dir and the probe refuse the folder")
            self._check_components([folder / "skills"], [folder / "agents"])
            return
        self.validate_plugin(folder)
        plugin = self._manifests.get(manifest.resolve())  # missing when plugin.json is not a JSON object
        if plugin is not None:
            self._compare_entry(path, label, entry, plugin)

    def _compare_entry(self, path: Path, label: str, entry: Dict[str, Any], plugin: Dict[str, Any]) -> None:
        entry_name = entry.get("name")
        if isinstance(entry_name, str) and plugin.get("name") != entry_name:
            self.warning(path, f"{label}.name {entry_name!r} differs from plugin.json name "
                               f"{plugin.get('name')!r}")
        if "version" in entry and plugin.get("version") != entry.get("version"):
            self.warning(path, f"{label}.version {entry.get('version')!r} differs from "
                               f"plugin.json version {plugin.get('version')!r}")


def parse_version(text: str) -> Tuple[int, int]:
    """Parse a --python-min value such as "3.9" into (3, 9); versions before 3.7 are rejected."""
    match = re.match(r"^(\d+)\.(\d+)$", text)
    if not match or int(match.group(1)) != 3 or int(match.group(2)) < 7:
        raise argparse.ArgumentTypeError("use a Python 3 version of 3.7 or later, for example 3.9")
    return int(match.group(1)), int(match.group(2))


def main(argv: Optional[List[str]] = None) -> int:
    """Validate each path on the command line, print the findings, and return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", type=Path, help="files or directories to validate")
    parser.add_argument("--json", action="store_true", help="print findings as JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 on warnings as well")
    parser.add_argument("--python-min", type=parse_version, default=(3, 9),
                        help="minimum Python version for bundled scripts (default 3.9)")
    args = parser.parse_args(argv)
    validator = Validator(args.python_min)
    for path in args.paths:
        validator.base = (path if path.is_dir() else path.parent).resolve()
        validator.validate_path(path)
    validator.base = None
    validator.finish()
    errors = sum(f.level == "ERROR" for f in validator.findings)
    warns = sum(f.level == "WARNING" for f in validator.findings)
    infos = sum(f.level == "INFO" for f in validator.findings)
    if args.json:
        print(json.dumps({"findings": [asdict(f) for f in validator.findings],
                          "counts": validator.counts,
                          "summary": {"errors": errors, "warnings": warns, "info": infos}},
                         indent=2))
    else:
        for f in validator.findings:
            where = f"{f.path}:{f.line}" if f.line else f.path
            print(f"{f.level:<8}{where}  {f.message}")
        c = validator.counts
        print(f"Checked {c['plugins']} plugin(s), {c['marketplaces']} marketplace(s), "
              f"{c['skills']} skill(s), {c['agents']} agent(s): "
              f"{errors} error(s), {warns} warning(s), {infos} info.")
    return 1 if errors or (args.strict and warns) else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # names may have characters that the console lacks
    sys.exit(main())
