---
name: loops-and-iterators
description: "Use when Python loops lose records, consume iterators twice, silently truncate paired inputs, mutate collections during traversal, or need bounded-memory iteration and short-circuit evaluation."
---

# Loops and Iterators

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 3, Items 17-24. This skill is independent of the source book.

## Agent workflow

1. Trace each input to determine whether it is a reusable collection, a one-shot iterator, or a potentially unbounded stream. Identify who owns any underlying resources.
2. State the iteration contract: ordering, pass count, length matching, stopping condition, mutation, and acceptable memory use.
3. Reproduce the problem with a minimal input before changing loop structure. Prefer a direct loop or a small standard-library composition over an elaborate abstraction.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Verify output and consumption behavior. Preserve Python version support and use the repository's existing test tools.

## Decision guidance

- **Item 17 — Index and value:** Use `enumerate(values, start=...)` when both are needed. Iterate values directly when no index is needed. Keep `range` for a genuine count or index-domain operation.
- **Item 18 — Paired inputs:** Use `zip` when stopping at the shortest input is intentional. If lengths must match, use `zip(..., strict=True)` on Python 3.10+; on 3.9 compare `len()` of sized inputs or iterate `zip_longest` with a private sentinel and raise when it appears. For missing values that should be retained, use `zip_longest` with an unambiguous sentinel. Strict failure occurs during consumption, potentially after earlier side effects.
- **Item 19 — Loop completion:** When a loop's `else` obscures whether a search succeeded, use a helper return or explicit result state. Preserve the distinction between exhaustion and `break`, including zero iterations.
- **Item 20 — Loop variables:** Do not infer a result from the last loop variable; it can be unbound or stale when input is empty. Initialize an explicit result or return it at the point it is found. Review closures created inside loops for late-bound values.
- **Item 21 — Multiple passes:** A generator cannot be restarted by calling `iter` again. Choose a fresh iterator factory, a stable reopenable source, a single-pass algorithm, or bounded materialization. For mutable external sources, reopening may not produce the same snapshot. `tee` can retain an unbounded backlog when consumers diverge.
- **Item 22 — Mutation:** Avoid structural changes to the collection being traversed. Iterate an intentional snapshot, construct a replacement, or stage updates for later. A shallow snapshot stabilizes membership, not nested objects or concurrent access.
- **Item 23 — Short-circuiting:** Pass a generator expression to `any` or `all` when later checks need not execute. Account for `any([]) == False` and `all([]) == True`. Do not hide required side effects inside expressions that can stop early.
- **Item 24 — Iterator tools:** Consider `chain`, `islice`, `pairwise`, `groupby`, and related tools only when their consumption model fits. Adjacent grouping is not global grouping; shared iterators must be consumed in the right order. `pairwise` needs Python 3.10+ and `batched` 3.12+ (`strict=` 3.13+); on 3.9 use the `tee`-plus-`next` pairwise recipe or a `tuple(islice(it, n))` chunk loop.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `map(..., strict=True)` | 3.14+ | Use `zip(..., strict=True)` on 3.10+, or the `zip_longest` sentinel check on 3.9. |
| `copy`, `deepcopy`, or `pickle` of `itertools` iterators | Deprecated 3.12, `TypeError` 3.14+ | Re-create the iterator from its source, or use `tee`. |
| `break`, `continue`, or `return` inside `finally` (PEP 765) | `SyntaxWarning` 3.14+ | Move the control flow out of `finally`; on every version it discards an in-flight exception. |

## Behavioral verification

- Feed both a list and a generator; assert equivalent results where the contract supports both.
- Test empty inputs, unequal lengths, early matches, and exceptions partway through consumption.
- Instrument a producer to prove short-circuiting stops at the expected element and required work is not skipped.
- Check large-input memory behavior and resource closure when traversal ends early.
- Verify duplicate and reordered values are retained or rejected according to the contract.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the consumption contract, behavior corrected, validation performed, and any snapshot or memory limitation. Do not describe laziness alone as a guarantee of bounded memory.

## Example request

“Fix this two-pass normalization function so it works with a large CSV iterator and detects mismatched labels.”
