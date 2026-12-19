---
name: robustness
description: "Use when Python failures are swallowed, cleanup is unreliable, exceptions lose context, assertions validate external input, generator resources remain open, or dynamic execution crosses a trust boundary."
---

# Robustness

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 10, Items 80-91. The skill is an original synthesis with explicit failure and cleanup contracts.

## Agent workflow

1. Reproduce the failure and trace ownership of files, locks, transactions, and tasks. Identify the caller's documented failure contract and the exceptions actually raised.
2. Define what must remain true after success, failure, interruption, and partial consumption. Fix the smallest boundary responsible for the defect.
3. Keep diagnostic context while preserving control-flow exceptions and resource cleanup. Update public error documentation when behavior changes.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Execute representative error paths and verify resulting state, not merely the existence of an exception handler.

## Decision guidance

- **Item 80 — Exception blocks:** Put the operation that can fail in `try`, handling in `except`, success-only work in `else`, and unconditional cleanup in `finally`. Never `return`, `break`, or `continue` out of `finally`: it silently discards the in-flight exception and is a `SyntaxWarning` from Python 3.14 (an error under `-W error` when the module compiles). Avoid new failures in cleanup that mask the primary outcome; define cleanup-error handling when necessary.
- **Item 81 — Validation:** Use explicit checks and specific exceptions for user input, external state, and expected operational failures. Reserve `assert` for internal assumptions. A condition whose check is removed by optimization must not protect correctness or access control.
- **Item 82 — Context managers:** Use `with` and `contextlib` for ownership that follows lexical scope. A generator-based context manager yields once and cleans up in `finally`. Use `ExitStack` for variable resource sets and `AsyncExitStack` or `asynccontextmanager` (both on 3.9) for async resources; `contextlib.aclosing` and `async with nullcontext()` need Python 3.10+, so on 3.9 call `await agen.aclose()` in `finally` and use an empty `AsyncExitStack` as the no-op.
- **Item 83 — Narrow scope:** Keep `try` blocks short enough that the handler cannot accidentally catch a similarly named exception from unrelated work. Scope handlers around the operation whose failure they understand.
- **Item 84 — Exception bindings:** The name in `except ... as error` is cleared after its handler. Store a needed summary or exception under a distinct initialized name; retained exception objects and tracebacks can also retain large object graphs.
- **Item 85 — Broad handling:** Catch specific expected types in ordinary logic. At an isolation boundary, a broad `Exception` handler must expose the failure through an error result, logging, or propagation. Do not turn an unknown bug into apparent success. Task-group failures arrive as `ExceptionGroup` (Python 3.11+), which specific `except` clauses miss; `except*` is a `SyntaxError` before Python 3.11 even behind a version check, so use the `exceptiongroup` backport's `catch()` or inspect `.exceptions` when 3.9 is supported.
- **Item 86 — Control exceptions:** Avoid swallowing `BaseException` subclasses such as `KeyboardInterrupt`, `SystemExit`, and `GeneratorExit`. Async cancellation also needs propagation. Cleanup generally belongs in `finally` or context managers; a broad catch needed for bookkeeping should normally re-raise.
- **Item 87 — Diagnostics:** Preserve traceback information with exception-aware logging or `traceback`; the single-argument `traceback.format_exception(error)` and `print_exception(error)` need Python 3.10+, so pass `type(error), error, error.__traceback__` on 3.9. Include useful operation context without leaking secrets, using `error.add_note()` only on Python 3.11+ and the log message or a chained exception otherwise, and avoid duplicate logging at every layer.
- **Item 88 — Chaining:** Translate boundary errors with `raise DomainError(...) from error` when the cause helps diagnosis. Use bare `raise` for unchanged propagation. Suppress visible chaining with `from None` only when the public abstraction warrants it.
- **Item 89 — Generator ownership:** Prefer callers to acquire resources and pass them to generators within a context manager. Generator cleanup runs on exhaustion or explicit closure, not simply when a consumer breaks. Do not depend on garbage-collection timing.
- **Item 90 — Optimization:** `-O` disables assertions and changes `__debug__`; `__debug__` cannot be assigned directly in code. Do not introduce optimization flags as a casual speed fix. Verify external validation still works when assertions are unavailable.
- **Item 91 — Dynamic execution:** Prefer explicit parsing, dispatch, or a data format to `eval` and `exec`. They are not safe evaluators for untrusted input. Developer-tool use still needs a deliberate trust and isolation model; restricted globals alone are not a sandbox. Pass an explicit namespace dict positionally, as in `exec(code, namespace)`: keyword `globals=` and `locals=` need Python 3.13+, and from Python 3.13 names that `exec` assigns inside a function no longer appear in `locals()`.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `contextlib.chdir` | 3.11+ | Save `os.getcwd()` and restore it in `finally`. |
| `sys.exception()` | 3.11+ | Use `sys.exc_info()[1]`. |
| `contextlib.suppress` with an `ExceptionGroup` | Changed 3.12 | From 3.12 it suppresses matching exceptions inside a group; on 3.11 the group escapes. |
| `except A, B:` without parentheses (PEP 758) | 3.14+ | Always write `except (A, B):`. |

## Behavioral verification

- Invalid external input fails explicitly with and without optimization.
- A failed operation closes resources and leaves state consistent; primary failure context remains inspectable.
- Interruption and cancellation propagate after cleanup.
- Stopping a generator early releases caller-owned resources promptly.
- A boundary translation preserves its cause and does not swallow unrelated errors.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the error and ownership contracts, failure cases exercised, and any untested cleanup path.

## Example request

“Fix this importer so malformed records are reported accurately and a cancelled import always closes its files.”
