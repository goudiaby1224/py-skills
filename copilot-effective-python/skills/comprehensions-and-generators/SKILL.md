---
name: comprehensions-and-generators
description: "Use when Python comprehensions become hard to follow, a data pipeline materializes large intermediates, generators have surprising consumption or cleanup behavior, or send and throw protocols obscure state transitions."
---

# Comprehensions and Generators

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 6, Items 40-47. This original synthesis is self-contained.

## Agent workflow

1. Trace the producer, transformations, and consumers. Identify whether the result must support indexing, repeated traversal, immediate errors, or unbounded inputs.
2. Establish the memory, ordering, and resource-lifetime contract before replacing a list with an iterator. Record a representative failure or costly case.
3. Choose the clearest comprehension, loop, or generator for the task. Preserve the timing of side effects and exceptions where callers depend on them.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Validate behavior under partial consumption as well as full consumption. Measure memory if bounded space is part of the requested outcome.

## Decision guidance

- **Item 40 — Comprehensions:** Prefer a direct comprehension for a simple transform or filter when a materialized list, set, or dictionary is wanted. Keeping `map` with an existing named function can be reasonable. Consider duplicate keys and set deduplication; changing container type changes behavior.
- **Item 41 — Complexity:** When nested loops and conditions make a comprehension difficult to read, extract a helper or use explicit statements. Two control clauses are a useful readability checkpoint, not a reason to mechanically rewrite clear code. Give intermediate values meaningful names.
- **Item 42 — Assignment expressions:** Use `:=` to calculate an expensive value once in a comprehensible condition, then reuse it. Assignment-expression names can bind in the containing scope. Check evaluation order, empty input, and falsey results; do not rely on a name assigned by a comprehension after it finishes. Requires Python 3.8+; parenthesize `:=` inside subscripts (`a[(i := n)]`), since the unparenthesized form is Python 3.10+.
- **Item 43 — Generator functions:** Yield values when incremental production suits the API. A generator defers its body until consumption, is exhausted after traversal, and shifts failures to iteration time. A generator function can still retain large state; inspect what remains live between yields.
- **Item 44 — Generator expressions:** Avoid materializing an intermediate solely to feed another iterator-aware operation. End consumers such as `list` and `sorted` still materialize results. The outermost iterable expression is evaluated when the generator expression is created; do not assume every operation is deferred.
- **Item 45 — Composition:** Use `yield from` when delegating iteration to a subgenerator expresses the intended protocol. It also delegates aspects of `send`, `throw`, and `close`; this can matter beyond a simple nested loop. Confirm ordering and cleanup semantics before replacing manual delegation.
- **Item 46 — Inputs:** Prefer passing an input iterable into a generator to an implicit `send` handshake for ordinary pipelines. Document any retained bidirectional protocol, including priming, yielded acknowledgments, and exhaustion. Do not reinterpret an established protocol without migrating its callers.
- **Item 47 — State transitions:** Prefer a small iterator or state-machine class with named transition methods when reset, cancellation, or reconfiguration would otherwise be hidden in generator `throw` calls. Keep state changes explicit and test illegal transitions. Where `throw` remains, pass an exception instance (`gen.throw(exc)`); the multi-argument `throw(type, value[, traceback])` signature is deprecated since Python 3.12.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `generator.close()` returns the generator's return value | 3.13+ | Returns `None` on 3.9-3.12; read results from `StopIteration.value` or `yield from`. |

## Behavioral verification

- Empty and finite inputs produce the expected values in order; repeated traversal behavior is intentional.
- A bounded consumer of a large or infinite producer performs only the necessary work.
- Test failure timing, early exit, and closure. Have callers own files and locks through context managers; do not rely on garbage collection to release a partially consumed generator's resources.
- A stateful iterator follows the specified transition sequence and handles exhaustion predictably.
- Compare peak memory under a representative workload when eliminating materialization is the goal.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the iterator contract, memory evidence if measured, resource ownership, and executed checks. State any caller-visible change in laziness or failure timing.

## Example request

“Stream this log transformation without loading the whole file, while ensuring the file closes when the consumer stops early.”
