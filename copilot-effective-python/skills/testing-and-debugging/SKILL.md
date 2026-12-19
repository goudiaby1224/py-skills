---
name: testing-and-debugging
description: "Use when adding meaningful Python regression or integration tests, fixing flaky fixtures, isolating dependencies, choosing numeric tolerances, debugging runtime failures, or investigating retained memory."
---

# Testing and Debugging

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 13, Items 108-115. This original synthesis focuses on observable behavior.

## Agent workflow

1. Reproduce the reported issue using the existing test environment. Identify a concrete behavior and the production defect that should make its test fail.
2. Observe the failure before correcting the defect. Distinguish the intended failure from broken setup, missing dependencies, or an unrelated environmental problem.
3. Make the focused correction, run the affected tests, and extend validation to connected behavior when justified.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Report what was executed and what remains unverified. Test counts, coverage percentages, and mock calls alone do not establish correctness.

## Decision guidance

- **Item 108 — Test organization:** In a `unittest` project, group related behavior in `TestCase` classes, use discoverable `test_` methods and assertion helpers, and use `subTest` for meaningful cases. Use current assertion names: aliases such as `assertEquals`, `failUnless`, and `assertRegexpMatches` were removed in Python 3.12, and `unittest.makeSuite`/`findTestCases` in 3.13 (use `TestLoader`). Put `async def` tests in `IsolatedAsyncioTestCase`; in a plain `TestCase` their body never runs and the test passes. In a project using another framework, retain its conventions. Give each test a clear behavioral purpose and useful failure message.
- **Item 109 — Integration:** Exercise real component boundaries to catch wiring, serialization, and runtime contract errors. Keep focused unit tests for dense edge cases. Choose the smallest scope that exposes the risk; do not replace every unit test with an expensive end-to-end test or depend on live production services.
- **Item 110 — Isolation:** Use fixtures, setup/teardown, cleanup registration, and temporary resources to restore state even after failures. `TestCase.enterContext` and `contextlib.chdir` are Python 3.11+ and `TemporaryDirectory(ignore_cleanup_errors=)` is 3.10+; on 3.9 enter context managers directly and register their exit, or an `os.chdir` back to the saved directory, with `addCleanup`. Isolate environment variables, files, the working directory, clocks, global registries, and database state. Shared module fixtures need explicit ownership and must not make results depend on test order.
- **Item 111 — Mocks:** Mock boundaries that are impractical or inappropriate to exercise directly. Patch the name where the code under test looks it up. Prefer a suitable spec or autospec to reduce interface drift and catch misspelled assertions; without one, a typo such as `called_once_with` silently passes on Python 3.9-3.11 and raises only from 3.12. Verify returned results or state changes as well as interactions that are themselves part of the contract; a mock configured to return a value does not prove the program uses it correctly.
- **Item 112 — Dependency seams:** Introduce a small injected function or collaborator when a real dependency prevents reliable testing. Keep the public design coherent; do not add test-only branches or layers solely to make implementation details mockable. Exercise the real adapter in a suitable integration test.
- **Item 113 — Numeric tolerance:** For approximate floating-point results, choose an explicit absolute tolerance or justified relative comparison such as `math.isclose`. With `assertAlmostEqual`, use `delta` or `places` deliberately. Test near zero and relevant magnitudes. Keep exact assertions for integer units and exact-decimal contracts.
- **Item 114 — Debugging:** Use `breakpoint` or `pdb` locally to inspect the failing execution and validate a hypothesis. Prefer reproducible noninteractive diagnostics in unattended runs. Remove accidental breakpoints and avoid exposing secrets in captured locals or logs.
- **Item 115 — Memory:** Start `tracemalloc` before the allocations of interest and compare snapshots around a repeated workload. Separate intended caches from continuing retention. Traced Python allocations do not describe all native allocations or total process RSS; use complementary process metrics when the discrepancy matters.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `TemporaryDirectory(delete=)` and `NamedTemporaryFile(delete_on_close=)` | 3.12+ | For a directory, use `mkdtemp()` with `addCleanup(shutil.rmtree, path, ignore_errors=True)`; for a file reopened by name, use `NamedTemporaryFile(delete=False)`, close it, and register `addCleanup(os.unlink, name)`. |
| `assertNoLogs` | 3.10+ | Attach a collecting `logging.Handler` and assert it stays empty. |
| `unittest.mock.ThreadingMock` | 3.13+ | Set a `threading.Event` in `side_effect` and wait with a timeout. |
| `python -m unittest` with no tests collected | Exit status 5 from 3.12 | Exits 0 on 3.9-3.11; check the reported test count before claiming a pass. |

## Behavioral verification

- A regression test fails on the faulty behavior and passes after the correction.
- Repeating tests in different orders does not leak shared state or external resources.
- Time-based behavior uses an injected clock or controlled synchronization where practical, not arbitrary sleeps.
- Failure, timeout, cancellation, and malformed-input cases produce observable expected outcomes.
- Memory investigation repeats enough workload to distinguish stabilization from ongoing growth.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the reproduced failure, root cause, relevant test results, and remaining gaps. State clearly if a service-dependent test could not run.

## Example request

“Replace this flaky retry test with a deterministic regression test that proves successful persistence and correct timeout behavior.”
