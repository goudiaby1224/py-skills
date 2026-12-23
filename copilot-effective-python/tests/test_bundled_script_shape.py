"""The plugin's own helper scripts follow the helper-script contract the authoring skill teaches (Python 3.9+).

The contract is in skills/authoring-copilot-agents-and-skills/SKILL.md ("Bundled Python"). Length and nesting are
counted as the 2026-12-17 review's code_metrics.py counted them: a function's length leaves out its docstring, an
"elif" sits at its parent's level, and nested functions and classes are measured on their own.
"""
from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path
from typing import Iterator, List, Tuple, Union

sys.dont_write_bytecode = True  # keep __pycache__ out of the shipped skill folder
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted(PLUGIN_ROOT.glob("skills/*/scripts/*.py"))
MAX_LINES = 40
MAX_NESTING = 3
MAIN_SIGNATURE = "main(argv: Optional[List[str]]=None) -> int"
Function = Union[ast.FunctionDef, ast.AsyncFunctionDef]
BLOCKS = tuple(getattr(ast, name) for name in ("If", "For", "AsyncFor", "While", "With", "AsyncWith", "Try",
                                                "TryStar", "Match") if hasattr(ast, name))
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def parse(path: Path) -> ast.Module:
    """Return the module's syntax tree."""
    return ast.parse(path.read_text(encoding="utf-8"), str(path))


def functions(tree: ast.Module) -> Iterator[Function]:
    """Yield every function and method in the module, nested ones included."""
    return (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))


def length(function: Function) -> int:
    """Lines from `def` to the end of the body, without the docstring."""
    lines = function.end_lineno - function.lineno + 1
    if ast.get_docstring(function) is not None:
        docstring = function.body[0]
        lines -= docstring.end_lineno - docstring.lineno + 1
    return lines


def nesting(node: ast.AST, depth: int = 0) -> int:
    """Deepest block nesting below node; an elif counts at its parent's level."""
    deepest = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, SCOPES):
            continue
        child_depth = depth + 1 if isinstance(child, BLOCKS) else depth
        if isinstance(node, ast.If) and isinstance(child, ast.If) and node.orelse == [child]:
            child_depth = depth
        deepest = max(deepest, nesting(child, child_depth))
    return deepest


def fully_annotated(function: Function) -> bool:
    """True when the return and every parameter except self and cls have annotations."""
    args = function.args
    params = [p for p in [*args.posonlyargs, *args.args, *args.kwonlyargs] if p.arg not in ("self", "cls")]
    params += [p for p in (args.vararg, args.kwarg) if p is not None]
    return function.returns is not None and all(p.annotation is not None for p in params)


def offenders(check) -> List[str]:
    """`file:line name detail` for every function in every script that the check rejects."""
    found = []
    for path in SCRIPTS:
        for function in functions(parse(path)):
            problem = check(function)
            if problem:
                found.append(f"{path.name}:{function.lineno} {function.name} {problem}")
    return found


def entry_point(tree: ast.Module) -> Tuple[str, bool]:
    """The top-level main's signature, and whether `sys.exit(main())` runs under the __main__ guard."""
    signature = next((f"main({ast.unparse(n.args)}) -> {ast.unparse(n.returns) if n.returns else None}"
                      for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"), "")
    guarded = any(isinstance(n, ast.If) and ast.unparse(n.test) in ("__name__ == '__main__'", '__name__ == "__main__"')
                  and any(ast.unparse(s) == "sys.exit(main())" for s in n.body) for n in tree.body)
    return signature, guarded


class BundledScriptShape(unittest.TestCase):
    def test_scripts_are_found(self) -> None:
        self.assertEqual([p.name for p in SCRIPTS], ["probe_copilot_cli.py", "validate_copilot_customizations.py"])

    def test_functions_are_at_most_40_lines(self) -> None:
        found = offenders(lambda f: f"is {length(f)} lines" if length(f) > MAX_LINES else "")
        self.assertEqual(found, [], "\n".join(found))

    def test_nesting_is_at_most_three_deep(self) -> None:
        found = offenders(lambda f: f"nests {nesting(f)} deep" if nesting(f) > MAX_NESTING else "")
        self.assertEqual(found, [], "\n".join(found))

    def test_public_functions_have_docstrings_and_type_hints(self) -> None:
        def problem(function: Function) -> str:
            if function.name.startswith("_"):
                return ""
            missing = [label for label, ok in (("docstring", ast.get_docstring(function) is not None),
                                               ("type hints", fully_annotated(function))) if not ok]
            return "lacks " + " and ".join(missing) if missing else ""
        found = offenders(problem)
        self.assertEqual(found, [], "\n".join(found))

    def test_module_docstring_gives_the_command_line(self) -> None:
        for path in SCRIPTS:
            with self.subTest(script=path.name):
                self.assertIn(f"python3 {path.name}", ast.get_docstring(parse(path)) or "")

    def test_main_and_entry_point(self) -> None:
        for path in SCRIPTS:
            with self.subTest(script=path.name):
                self.assertEqual(entry_point(parse(path)), (MAIN_SIGNATURE, True))


if __name__ == "__main__":
    unittest.main()
