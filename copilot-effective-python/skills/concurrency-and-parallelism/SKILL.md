---
name: concurrency-and-parallelism
description: "Use when Python services block on I/O, fan-out overloads workers, shared state races, asyncio loops stall, subprocesses hang, or CPU work needs measured parallel execution."
---

# Concurrency and Parallelism

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 9, Items 67-79. Runtime qualifications below prevent historical advice from becoming an unconditional rule.

## Agent workflow

1. Identify blocking I/O, CPU work, shared state, existing event loops, interpreter build, and supported versions. Measure the bottleneck and define latency, throughput, ordering, and capacity requirements.
2. Draw the small work lifecycle: submission, execution, result collection, failure, cancellation, and shutdown. Bound queued work as well as active workers.
3. Add concurrency only where it addresses the request. Preserve existing contracts and propagate errors to the owner of the operation.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Test with controlled blocking points, injected failures, and load limits rather than timing-sensitive sleeps alone.

## Decision guidance

- **Item 67 — Processes:** Use `subprocess.run` for simple commands and `Popen` for managed streams or pipelines. Pass argument lists, inspect return codes, and set deadlines. Drain pipes safely; after a `Popen` timeout, terminate or kill as appropriate and reap the process. Child process trees may need separate management; on POSIX use `start_new_session=True` with `os.killpg`, since `Popen(process_group=)` needs Python 3.11+.
- **Item 68 — Threads:** On ordinary GIL-enabled CPython, threads suit blocking I/O; pure-Python CPU work usually needs another approach. Native extensions may release the GIL, and free-threaded builds (Python 3.13+) change the tradeoff. Inspect the actual runtime with `sysconfig.get_config_var('Py_GIL_DISABLED')`, which is safe on 3.9, and `sys._is_gil_enabled()` only on Python 3.13+, then measure.
- **Item 69 — Invariants:** Protect shared read-modify-write invariants with locks or avoid shared mutation. The GIL does not make a multi-step business operation atomic. Keep lock scope clear and avoid blocking I/O while holding unrelated locks.
- **Item 70 — Queues:** Use bounded `queue.Queue` for threaded pipelines with blocking coordination. Pair successful retrievals with task completion where required. Define shutdown and failure handling; use sentinels while Python 3.9-3.12 is supported, because `Queue.shutdown()` with `queue.ShutDown` (and `asyncio.Queue.shutdown()` with `asyncio.QueueShutDown`) needs Python 3.13+.
- **Item 71 — Need:** Introduce fan-out and fan-in when independent waiting or computation is the measured constraint. Preserve sequential execution when dependencies or overhead dominate.
- **Item 72 — Fan-out:** Reuse bounded workers rather than creating a thread per item. Raw threads need an explicit channel for results and failures.
- **Item 73 — Pipeline design:** A queue-based migration changes ownership and stage boundaries. Specify backpressure, completion, and how downstream failure unblocks upstream producers.
- **Item 74 — Executors:** Use `ThreadPoolExecutor` for bounded active blocking calls. Retrieve futures' results to observe failures. `max_workers` does not itself bound all pending submissions or retained results; bound the submission window too. `Executor.map` submits its entire input at once unless given `buffersize` (Python 3.14+); on earlier versions keep a bounded set of `submit` futures refilled via `concurrent.futures.wait(..., return_when=FIRST_COMPLETED)`.
- **Item 75 — Coroutines:** Use async-capable clients for high-concurrency I/O. Await or explicitly manage each task, constrain in-flight requests, and preserve cancellation. Create `asyncio.Semaphore`, `Lock`, `Event`, and `Queue` inside the running loop and do not reuse them across loops; on Python 3.9 one created outside the loop binds to the wrong loop and fails once contended. Prefer `TaskGroup` for structured ownership on Python 3.11+, where failures arrive wrapped in `ExceptionGroup`; on 3.9-3.10 use `asyncio.gather` and cancel and await the remaining tasks yourself, because `gather` does not cancel siblings when one fails.
- **Item 76 — Migration:** Replacing `def` with `async def` does not make I/O asynchronous. Convert clients, iterators, context managers, and cleanup consistently. Async generators are not closed when a consumer breaks; wrap them in `contextlib.aclosing` on Python 3.10+ or call `await agen.aclose()` in `finally` on 3.9, where the `aiter()` and `anext()` builtins are also unavailable.
- **Item 77 — Bridges:** Use `asyncio.to_thread` on Python 3.9+ or an executor for blocking calls. From another thread, submit coroutines with `asyncio.run_coroutine_threadsafe` and plain callbacks with `loop.call_soon_threadsafe`, both on a loop captured with `asyncio.get_running_loop()`; `asyncio.get_event_loop()` without a running loop raises in worker threads, warns in the main thread on Python 3.12-3.13, and raises there on Python 3.14+. Do not nest a new event loop inside a running one.
- **Item 78 — Responsiveness:** Inspect slow callbacks and offload unavoidable blocking work. Cancelling an await or timing out a thread-backed call does not stop the underlying thread or remote operation. Configure client deadlines and cooperative stopping where available. Use `asyncio.timeout()` on Python 3.11+ or `asyncio.wait_for` earlier; before Python 3.11 the builtin `TimeoutError` does not catch `asyncio.TimeoutError` or `concurrent.futures.TimeoutError` (nor `socket.timeout` on 3.9), so catch those names explicitly.
- **Item 79 — CPU parallelism:** Consider `ProcessPoolExecutor` for independent CPU-bound tasks. Account for serialization, process startup, import-safe entry points, memory, and platform start methods: POSIX systems other than macOS default to `fork` through Python 3.13 but `forkserver` from Python 3.14, so workers stop inheriting runtime-mutated state and process targets must be picklable. Pass `mp_context=multiprocessing.get_context(...)` when behavior depends on it, avoiding `fork` in multithreaded processes (a `DeprecationWarning` from Python 3.12). Benchmark end-to-end before claiming a speedup.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `asyncio.iscoroutinefunction` | Deprecated 3.14 | Use `inspect.iscoroutinefunction`. |
| `asyncio.wait_for` cancellation race | Fixed 3.12 | On 3.9-3.11 a cancellation arriving as the inner operation completes can be lost; do not rely on it alone to stop work. |

## Behavioral verification

- Worker failure reaches the caller; cleanup completes and shutdown does not hang.
- Pending work and active operations remain within declared limits under overload.
- A slow external call does not stall unrelated event-loop work.
- Timeout tests distinguish response cancellation from the underlying operation's lifecycle.
- Shared invariants and required result ordering hold under controlled interleavings.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report measured effects, capacity limits, exception and cancellation semantics, checks run, and unverified runtime assumptions.

## Example request

“Make this async endpoint call a blocking SDK without stalling other requests or leaving an unbounded backlog.”
