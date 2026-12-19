---
name: collaboration
description: "Use when maintaining Python package APIs, reproducible environments, dependency choices, docstrings, deployment configuration, exception hierarchies, import cycles, deprecations, type checking, or distributable applications."
---

# Collaboration

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 14, Items 116-125. This original synthesis supports maintainable changes across callers and environments.

## Agent workflow

1. Inspect project instructions, package metadata, supported interpreters, dependency files, CI configuration, and real consumer imports. Separate an internal refactor from a public API migration.
2. Define the requested compatibility outcome and identify affected callers, deployment entry points, and documentation.
3. Make the smallest coherent change using the existing packaging and test workflow. Do not install globally, publish, upgrade unrelated packages, or change deployment merely because a skill is active.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Validate a clean consumer path, not only execution from a source checkout with incidental imports and dependencies.

## Decision guidance

- **Item 116 — Dependencies:** Before adding a package, evaluate the standard library and existing dependencies, confirming each module exists across the supported versions: `tomllib` is Python 3.11+ (on 3.9 add `tomli` with a `python_version < "3.11"` marker), and `distutils`, `imp`, `asyncore` (removed 3.12) and `cgi`, `imghdr`, `telnetlib`, `pipes` (removed 3.13) need maintained replacements. Verify the exact package identity, maintenance, runtime compatibility, license, and distribution source relevant to the project. An installable package name is not evidence of suitability or trust.
- **Item 117 — Environments:** Use the project's isolated environment and interpreter-associated package commands. Preserve its lockfile or reproducibility method. A virtual environment isolates packages but does not pin transitive dependencies or reproduce system libraries by itself. `python -m venv` on Python 3.12+ no longer installs `setuptools`, so declare build requirements in `pyproject.toml` `[build-system]` and never rely on an implicit `setuptools` or `pkg_resources`. Validate a clean setup rather than relying on globally installed modules.
- **Item 118 — Documentation:** Update docstrings for changed modules, classes, and callables. Describe arguments, returned meaning, exceptions, mutation, ownership, and relevant subclass contracts. Avoid merely repeating annotations or implementation steps. Keep examples aligned with the actual API.
- **Item 119 — Packages:** Organize cohesive modules behind intentional public imports. Use explicit exports where useful, while recognizing that `__all__` controls wildcard imports rather than access protection. Preserve supported import paths; do not add an `__init__.py` that disrupts an intentional namespace package.
- **Item 120 — Configuration:** Keep environment-dependent behavior explicit and testable. Module-level constants can fit stable, side-effect-free configuration, but imports should not unexpectedly open sockets or fetch secrets. Prefer explicit startup or configuration factories for runtime resources; define required settings and failure behavior.
- **Item 121 — Exceptions:** Provide a package-specific root exception with useful subclasses for expected API failures. Translate dependency errors at the boundary with preserved causes. Do not wrap every programmer bug into the public hierarchy or make callers catch all `Exception` instances to use the API.
- **Item 122 — Imports:** Break cycles by moving shared abstractions to a lower-level module or passing dependencies explicitly. A local import can be a small tactical solution; check delayed failures and partially initialized modules. `lazy import` is Python 3.15+ syntax and a `SyntaxError` earlier; on 3.9 use a function-local import. On 3.9-3.13, quote annotation-only imports under `TYPE_CHECKING` or use `from __future__ import annotations`; Python 3.14+ defers annotation evaluation, so testing only there hides the definition-time `NameError`. Runtime introspection such as `typing.get_type_hints` still fails on these names in every version.
- **Item 123 — Deprecation:** Use a meaningful warning category, message, and caller-oriented `stacklevel`; keep old behavior during the promised transition. `@warnings.deprecated` is Python 3.13+ (use `typing_extensions.deprecated` on 3.9), and `warn(skip_file_prefixes=)` is 3.12+. Test the warning and replacement path with `assertWarns` or `catch_warnings(record=True)` plus `simplefilter("always")`; the `action=` argument to `catch_warnings` is Python 3.11+. Enable appropriate warning checks in CI without blindly promoting unrelated third-party warnings across the project.
- **Item 124 — Types:** Use the configured checker and incrementally precise annotations at important boundaries. Set the checker's target to the minimum supported version (`python_version`/`pythonVersion`); mypy 2.x cannot target 3.9 (a config-file target only prints an error and checks as 3.10), so pin mypy 1.x for that check. When supporting 3.9, import newer names such as `ParamSpec`, `TypeAlias`, `Self`, `override`, and `TypeIs` from `typing_extensions`, avoid PEP 695 `type`/`def f[T]` syntax (Python 3.12+), and use `X | Y` (Python 3.10+) only in annotations under `from __future__ import annotations`, never in runtime expressions or hints evaluated by `typing.get_type_hints`. Static typing complements execution tests and input validation; it does not enforce types at runtime. Avoid silencing a discovered defect with broad `Any` or ignores.
- **Item 125 — Distribution:** Test the actual wheel, executable, container, or bundled application with package data and native dependencies present. Load package data with `importlib.resources.files("pkg")` and `as_file`, not `__file__` paths or `pkg_resources`; the no-argument `files()` form is Python 3.12+, and the anchor should be a regular package (namespace-package anchors fail on 3.9, and inside ZIP files before 3.13). Select maintained packaging tools to fit the target environment. A simple zipapp can fit a compatible pure-Python application; do not assume all dependencies load directly from ZIP files.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `BaseException.add_note`, `ExceptionGroup`, and `except*` | 3.11+ | Translate with `raise PackageError(...) from error` and put the context in the message. |
| `importlib.metadata.entry_points(group=...)` and `.select()` | 3.10+ | The 3.9 dict API, `entry_points().get(group, ())`, raises `AttributeError` from 3.12; branch on `hasattr(eps, "select")` or use the `importlib_metadata` backport. |

## Behavioral verification

- A clean environment installs and imports the public package without undocumented dependencies or external side effects.
- Supported old imports and call forms still work or emit the intended migration warning.
- Type checks against the minimum target and relevant integration tests pass where available.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.
- The built distribution finds its resources and executes its real entry point outside the source tree.

## Completion

Report API and dependency changes, consumer validation, migration notes, and any untested platform or interpreter. Publishing remains a separate user-authorized action.

## Example request

“Refactor this library's circular imports while preserving public imports, Python 3.9 support, and a side-effect-free import path.”
