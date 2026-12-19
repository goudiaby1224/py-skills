---
name: functions
description: "Use when designing or changing Python function contracts, mutable defaults, return objects, exceptions, closures, positional and keyword parameters, decorators, or partially applied callbacks."
---

# Functions

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 5, Items 30-39. The skill uses original instructions and needs no companion files.

## Agent workflow

1. Inspect definitions and real callers, including callbacks and decorated functions. Record argument ownership, return values, exceptions, and minimum Python version.
2. Characterize a bug or compatibility boundary with a focused test. Treat a signature or exception change as a caller-visible change, not merely a cleanup.
3. Make the narrowest correction and update affected callers, annotations, and docstrings together when the request permits a contract change.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Validate repeated calls, falsey values, introspection, and error paths using the existing test framework.

## Decision guidance

- **Item 30 — Mutation:** Python passes object references by assignment: rebinding a parameter does not rebind the caller's variable, but mutating a shared object is visible. Document intentional mutation. Copy only the level of structure needed to preserve the ownership contract; shallow copies retain nested aliases.
- **Item 31 — Results:** Prefer a named result class or dataclass when a return tuple has enough fields to invite positional mistakes. Preserve an established tuple interface unless migration is authorized; adding field names alone should not silently break unpacking callers.
- **Item 32 — Failures:** Raise specific, documented exceptions for operational failure. `None` remains appropriate for a legitimate absent result. Never use truthiness to distinguish failure when zero or empty values are valid. Update callers and return annotations consistently; annotate `Optional[T]` on a Python 3.9 floor, because runtime `T | None` needs Python 3.10+ and `from __future__ import annotations` only defers the failure to `typing.get_type_hints`.
- **Item 33 — Closures:** Assignment makes a name local unless declared otherwise. Use `nonlocal` for a small, clear enclosing-state update; prefer an explicit object for complex state. Bind loop values deliberately when creating deferred callbacks.
- **Item 34 — Variable arguments:** Use `*args` for naturally variable positional inputs. Expanding an iterator into arguments materializes it before the call. Do not add positional parameters ahead of existing `*args` without checking binding at every caller.
- **Item 35 — Options:** Prefer keyword arguments for optional behavior whose purpose would otherwise be ambiguous. Retain existing defaults when extending a compatible API. Distinguish an omitted option from an explicitly supplied value.
- **Item 36 — Defaults:** Defaults are evaluated once when the definition executes. Create mutable containers, timestamps, or per-call state inside the function using `None` or a unique sentinel; for UTC timestamps call `datetime.now(timezone.utc)`, since `datetime.UTC` is Python 3.11+ and `utcnow()` is deprecated since 3.12. If `None` is itself meaningful, use a module-level sentinel such as `_MISSING = object()`; the builtin `sentinel()` is Python 3.15+ only. Test omission with identity checks (`is None`, `is _MISSING`), not `value or default`.
- **Item 37 — Parameter kinds:** Use `*` to make new options keyword-only; use `/` for positional-only parameters when names should not become API commitments. The latter requires Python 3.8+. Changing existing parameter kinds can break callers.
- **Item 38 — Decorators:** Apply `functools.wraps` to preserve metadata and the `__wrapped__` introspection chain. Preserve sync versus async behavior, return values, exceptions, and the calling convention; metadata alone does not make an incorrect wrapper compatible. Wrap coroutine functions in an `async def` wrapper and detect them with `inspect.iscoroutinefunction`, not `asyncio.iscoroutinefunction` (deprecated in Python 3.14). `typing.ParamSpec` is Python 3.10+; use `typing_extensions.ParamSpec` on 3.9.
- **Item 39 — Adaptation:** Use `functools.partial` for binding existing arguments. Use a small function or lambda when reordering or transforming arguments is actually needed; `functools.Placeholder` is Python 3.14+ only. Bound mutable objects remain shared references. A `partial` stored as a class attribute binds `self` on Python 3.14+ but not on 3.9-3.13; wrap it in `staticmethod()` for identical behavior.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| Generic `NamedTuple` (`class R(NamedTuple, Generic[T])`) | 3.11+ | Use a non-generic `NamedTuple` or a generic dataclass. |
| `inspect.markcoroutinefunction` | 3.12+ | Make the wrapper itself `async def`. |
| `inspect.iscoroutinefunction` recognizing an `AsyncMock` | 3.10+ | Returns `False` on 3.9; use real `async def` test doubles, or on 3.9 also check `asyncio.iscoroutinefunction`. |

## Behavioral verification

- Repeated calls do not share accidental mutable defaults; deliberately shared state still behaves as documented.
- Test omitted arguments separately from explicit `None`, zero, and empty values.
- Exercise old positional and keyword call forms and ensure invalid forms fail clearly.
- Verify decorated names, signatures where supported, results, and raised exceptions; async wrappers remain awaitable.
- Deferred callbacks use the intended captured values rather than the final loop value.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the resulting function contract, affected callers, executed checks, and any migration requirement.

## Example request

“Fix this callback API's shared default state while preserving legitimate missing results and existing keyword calls.”
