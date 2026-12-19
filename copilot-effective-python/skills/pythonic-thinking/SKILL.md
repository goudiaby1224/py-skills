---
name: pythonic-thinking
description: "Use when implementing or reviewing Python control flow, unpacking, conditional expressions, assignment expressions, structural matching, or readability changes that must preserve runtime compatibility."
---

# Pythonic Thinking

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 1, Items 1-9. The instructions are an original synthesis; the book is not needed at runtime.

## Agent workflow

1. Inspect the affected code, callers, project instructions, supported Python versions, and configured formatter, linter, and test runner. Determine the observable behavior to preserve.
2. Select the smallest readability or correctness change that addresses the request. Record a failing example for a bug; characterize ambiguous behavior before refactoring.
3. Apply the relevant decisions below. Keep unrelated formatting and public API changes outside the patch.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Run the focused behavior tests and existing configured checks. A successful import or compilation is only one part of validation.

## Decision guidance

- **Item 1 — Runtime:** Verify the interpreter actually used by the project and its minimum supported version. Assignment expressions require Python 3.8; structural matching requires 3.10. Do not silently raise the minimum version to simplify a patch.
- **Item 2 — Style:** Follow the repository's established formatting and naming rules, using PEP 8 as the fallback. Reuse installed tooling and existing configuration instead of introducing a new formatter or rewriting an entire file. Confirm linters and autofixers target the minimum supported version (`requires-python` or the tool's target setting); when neither is set, ruff may assume 3.10+ and its `UP` autofix rewrites `Optional[X]` to `X | None`, which fails on 3.9.
- **Item 3 — Execution:** Compilation catches syntax errors only for the interpreter that compiles: `match` (3.10+), `except*` (3.11+), and `type` aliases (3.12+) pass on newer interpreters but fail on 3.9, so compile with the minimum supported version. Many name, type, and branch errors emerge only during execution; `int | None` compiles on 3.9 but raises `TypeError` when evaluated, as in an eager annotation or `isinstance` call. Exercise changed branches; use configured static analysis as complementary evidence.
- **Item 4 — Helpers:** Extract an expression when its conditions, defaults, or conversions obscure its purpose. Give the helper a domain-relevant name and retain the original evaluation order and exception behavior.
- **Item 5 — Unpacking:** Name the parts of a known record through unpacking rather than repeated numeric indexing. Verify the shape contract and behavior for missing or extra fields. Do not force unpacking when indexes convey a real positional operation.
- **Item 6 — Tuples:** Write a singleton explicitly as `(value,)`. Inspect accidental trailing commas in assignments and return statements; a truthy tuple can hide a false contained value.
- **Item 7 — Conditionals:** Use `a if condition else b` for a simple choice. Keep multi-step decisions in statements or helpers. Avoid nested conditionals whose branches or precedence are hard to inspect.
- **Item 8 — Assignment expressions:** Reuse an expensive result through a clearly scoped `:=` expression when it removes duplication. Distinguish a missing result from valid zero or empty values. Check parentheses and the name's surrounding scope.
- **Item 9 — Matching:** On Python 3.10+, choose `match` for structural alternatives, not just to replace equality checks; on 3.9 keep `if`/`elif` chains with `isinstance`, length, and key checks. Bare names capture values; qualified names represent constants. Check guards, unmatched shapes, sequence/string distinctions, and mapping patterns that permit extra keys.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `:=` inside a subscript without parentheses (`a[i := 0]`) | 3.10+ | Parenthesize it: `a[(i := 0)]`. |
| `except A, B:` without parentheses (PEP 758) | 3.14+ | Always write `except (A, B):`. |

## Behavioral verification

- Run the refactor on valid, empty, malformed, and boundary inputs; results and documented failures remain equivalent.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.
- Use a counting dependency to verify extraction or assignment expressions have not duplicated or suppressed required calls.
- For matching changes, test near-miss shapes and default branches, not only successful examples.

## Completion

Report the behavior changed or preserved, affected files, checks actually run, and any remaining compatibility uncertainty. Do not claim runtime coverage from linting alone.

## Example request

“Simplify this Python 3.9 request parser without changing accepted inputs, errors, or the number of database lookups.”
