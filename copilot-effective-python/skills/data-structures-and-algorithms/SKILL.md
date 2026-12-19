---
name: data-structures-and-algorithms
description: "Use when choosing Python sorting, search, FIFO or priority-queue structures, representing timestamps or exact decimals, or maintaining trusted serialized objects across schema changes."
---

# Data Structures and Algorithms

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 12, Items 100-107. This skill is an original, self-contained synthesis.

## Agent workflow

1. Identify the dominant operations, expected data volume, ordering, mutation ownership, precision, and trust boundaries.
2. State correctness invariants before changing representations. Preserve public formats, timezone assumptions, and rounding rules unless the user requests a migration.
3. Select the simplest fitting structure and implement a narrow change. Use the repository's supported Python features and existing dependency choices.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Test edge cases and compare representative complexity or timings where performance motivates the change.

## Decision guidance

- **Item 100 — Sort keys:** Express ordering with `key` functions, often returning tuples. Handle mixed ascending and descending criteria with appropriate keys or stable passes from least to most significant. Define behavior for missing, incomparable, or NaN values rather than accepting accidental ordering.
- **Item 101 — Ownership:** Use `list.sort` when mutation of the owned list is intended; it returns `None`. Use `sorted` to produce a new list from an iterable. Sorting materializes data and may need substantial temporary memory; do not assume an in-place operation has no additional memory cost.
- **Item 102 — Search:** Use `bisect_left` or `bisect_right` only while the sorted invariant holds. The result is an insertion position, not proof of membership; check bounds and equality when searching for an exact value. The `key=` parameter is Python 3.10+, and `bisect_*` applies it to list items but not to the search value; on 3.9 search a parallel list of precomputed keys. Search is logarithmic, but inserting into a list still shifts elements and is linear.
- **Item 103 — FIFO:** Use `collections.deque` with `append` and `popleft` for efficient queue ends. A bounded deque discards items at the opposite end when full, which is inappropriate for lossless work queues. Use `queue.Queue` when blocking coordination, task completion, or producer backpressure is required.
- **Item 104 — Priorities:** Use `heapq` with an explicit comparable key. Add a unique monotonic sequence counter, such as `(priority, sequence, task)`, when equal priorities should not compare arbitrary task objects. For highest-first order, negate a numeric priority; the `heapq.*_max` functions are Python 3.14+ only. Define stable ties and cancellation or updates; do not mutate a queued priority in place. A heap is not a fully sorted list.
- **Item 105 — Time:** Use timezone-aware `datetime` values and `zoneinfo` for calendar conversion. Store unambiguous instants in UTC when appropriate, created with `datetime.now(timezone.utc)`; `datetime.UTC` is Python 3.11+, and `utcnow()`/`utcfromtimestamp()` return naive values and are deprecated since 3.12. `fromisoformat` accepts a trailing `Z` only on Python 3.11+; before that, replace it with `+00:00`. Retain zone and local recurrence rules for scheduled civil-time events, and include a year in any `strptime` format that uses `%d` (yearless `%d` parsing warns in 3.13 and raises `ValueError` in 3.15). Define daylight-saving ambiguity (`fold`) and nonexistent-time behavior. Use a monotonic clock for elapsed-time deadlines, not wall-clock timestamps.
- **Item 106 — Exact values:** Construct `Decimal` from authoritative decimal strings or integers and specify precision and rounding at the correct boundary: set `prec`/`rounding` on the context returned by `decimal.localcontext()` (keyword arguments to `localcontext` are Python 3.11+) and pass `rounding=` to `quantize`. Decimal arithmetic can still round under its context. Preserve an existing integer-minor-unit money contract; do not introduce floats or silently change units. Test quantization and aggregate rounding explicitly.
- **Item 107 — Serialization:** Only deserialize pickle from trusted, controlled sources; it can execute code. `copyreg` can define stable reconstruction and migration defaults for compatible object evolution, but it does not make pickle safe. Test historical payloads and fail unsupported versions clearly. A pickle written by a newer interpreter may not load on an older one (Python 3.13 `pathlib` pickles fail on 3.9-3.12), so test the oldest reader when writers and readers run different versions. Prefer a validated data format for external interchange.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `queue.Queue.shutdown()` and `queue.ShutDown` | 3.13+ | Send one sentinel per consumer and use `task_done()` with `join()`. |
| `object.__getstate__`, as used by `super().__getstate__()` | 3.11+ | Build state from `self.__dict__` or the slots on 3.9-3.10. |
| `Decimal.from_number` | 3.14+ | Construct with `Decimal(str_or_int)`. |
| `zoneinfo` time-zone data | 3.9+ | Platforms without system time-zone data, such as Windows or slim containers, need the `tzdata` package. |

## Behavioral verification

- Ordering tests cover ties, missing values, and preservation of the caller's original data.
- Search handles before-first, after-last, duplicates, and absent values correctly.
- Queue tests preserve intended order and never silently discard required work.
- Test daylight-saving boundaries and exact numeric rounding with explicit expected results.
- Trusted serialization fixtures from supported versions reconstruct equivalent current objects.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the chosen structure, invariants, complexity tradeoffs, executed checks, and any format migration.

## Example request

“Fix a priority scheduler that crashes on tied priorities and mishandles local timestamps at daylight-saving transitions.”
