---
name: performance
description: "Use when diagnosing Python CPU or startup bottlenecks, evaluating micro-optimizations, deciding whether native code is justified, or reducing byte-buffer copies with measured evidence."
---

# Performance

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 11, Items 92-99. This original synthesis requires measurements rather than assumed speedups.

## Agent workflow

1. Define the target metric and workload: latency distribution, throughput, startup time, allocation volume, or peak memory. Record interpreter, platform, data size, and operational constraints.
2. Before changing code, time the current code on the workload you were given (on a smaller one if it takes more than a minute), and report before and after on the same workload. Then profile the relevant path. Separate CPU time, waiting, imports, allocation, and external-service delays.
3. Change one justified bottleneck at a time while retaining behavioral tests. Compare equivalent workloads and include newly introduced initialization or conversion costs.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Report measured tradeoffs and uncertainty. Do not change dependencies, native build requirements, or deployment architecture merely to chase an unmeasured gain.

## Decision guidance

- **Item 92 — Profiling:** Use `cProfile` and `pstats` for appropriate Python call-level diagnosis, not the pure-Python `profile` module (deprecated in Python 3.15). Distinguish cumulative from self time and check whether instrumentation changes the workload; from Python 3.12 enabling a second `cProfile.Profile` while one is active raises `ValueError`. Use more appropriate existing tooling when asynchronous waits or native work dominate; a call-count report is not a complete performance model.
- **Item 93 — Microbenchmarks:** Use `timeit` for isolated candidate operations after locating a bottleneck. Compare identical outputs, normalize per operation, reset mutated inputs, and account for garbage collection and warmup. Exclude setup only when it is outside the real metric. Repeat measurements and confirm the gain in the full workload.
- **Item 94 — Language boundaries:** First investigate algorithms, data structures, redundant work, and suitable existing libraries. Move only a demonstrated hotspot to native code when the gain justifies deployment, debugging, and maintenance cost. Preserve a reference implementation for correctness comparison where useful.
- **Item 95 — Foreign libraries:** For `ctypes`, explicitly declare argument and result types and follow the library's ABI, ownership, lifetime, and error conventions. A pointer is not automatically a Python-owned value. Validate inputs before crossing the boundary; native errors may crash the process rather than raise Python exceptions. A `Structure` using `_pack_` should also set `_layout_ = 'ms'` to keep its current layout; omitting it is deprecated from Python 3.14, and older versions ignore the attribute.
- **Item 96 — Extensions:** Use extension modules when Python protocol integration and measured performance justify them. Review reference ownership, exception propagation, allocation failure, GIL or free-threaded compatibility, and supported platforms. Declare free-threading support with the `Py_mod_gil` slot only after review; it exists only in Python 3.13+ headers, so guard it with `#ifdef Py_mod_gil` to keep 3.9 builds compiling. Benchmark conversion and call overhead, not only the native loop.
- **Item 97 — Startup caches:** Distinguish parsing/compilation, filesystem reads, and module execution. Valid bytecode caches can avoid compilation; they do not skip module-level work. Compare cold and warm startup separately, and use the project's packaging process for precompilation if beneficial. Do not promise an operating-system cache state at deployment.
- **Item 98 — Lazy imports:** Diagnose import costs with `-X importtime` (available on 3.9). Move optional imports into the operation that needs them when startup improves. The `lazy import` statement needs Python 3.15+ and is a `SyntaxError` earlier; while older versions are supported, use function-local imports or a module-level `__lazy_modules__` list, which Python 3.15+ honors and earlier versions ignore. Check delayed errors, registration side effects, first-call latency, and concurrent access. A dynamic import is not a universal cure for architectural dependency cycles.
- **Item 99 — Buffers:** Use `memoryview` for compatible zero-copy views and `bytearray` for mutable storage when the consumer accepts the buffer protocol; annotate such consumers with `collections.abc.Buffer` on Python 3.12+ or `typing_extensions.Buffer` on 3.9, not the deprecated `ByteString`, which excludes `memoryview`. Track aliasing, lifetime, read-only versus writable access, contiguity, and resize restrictions while views exist. A view can keep a much larger backing allocation alive; conversion to `bytes` copies again.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `bytearray.resize()` | 3.14+ | Use slice deletion or `extend`; resizing while a `memoryview` exists raises `BufferError` on every version. |
| Bytecode caches | Per minor version | Tags differ (`cpython-39` to `cpython-315`); precompile with each target interpreter. |

## Behavioral verification

- Baseline and candidate produce equivalent results and failures across representative inputs.
- Report workload, repetitions, environment, and variability rather than a single best timing.
- Startup tests include a real fresh process and the first use of any deferred feature.
- Buffer tests check aliasing, partial writes, bounds, and source lifetime.
- Native-boundary tests include error returns and cleanup on supported platforms.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the bottleneck, before and after measurements on the same workload, correctness checks, and operational costs. Label unexecuted platform checks and inconclusive speed differences honestly.

## Example request

“Reduce this CLI's cold-start time and demonstrate the improvement without making its first real command unexpectedly slow.”
