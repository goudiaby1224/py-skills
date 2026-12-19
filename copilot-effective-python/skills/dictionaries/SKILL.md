---
name: dictionaries
description: "Use when Python mapping code has missing-key bugs, eagerly computed cache defaults, accidental insertion, ordering assumptions, or deeply nested dictionary state that obscures ownership and invariants."
---

# Dictionaries

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 4, Items 25-29. This is an original, self-contained synthesis.

## Agent workflow

1. Inspect the mapping's construction, callers, and lifetime. Determine whether it is a real `dict`, another mapping implementation, externally supplied state, or an internal cache.
2. Define the meaning of absence, valid falsey values, insertion order, and default creation. Identify resource ownership and concurrency constraints before selecting an idiom.
3. Fix the specific behavior while preserving the existing public representation. Introduce a class only when named state or invariants improve the requested change.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Test observable reads, insertions, default-factory calls, and failures. Reuse existing tooling rather than introducing a cache framework for a local issue.

## Decision guidance

- **Item 25 — Ordering:** Built-in dictionaries preserve insertion order on Python 3.7+, but the general mapping interface does not promise the same behavior. Decide whether order belongs to the contract. Sort explicitly for canonical output; preserve original order where it carries meaning. Replacing a value retains its position, while deleting and reinserting a key can move it.
- **Item 26 — Missing keys:** Use `get` for a cheap default when absence is ordinary. Distinguish absence from cached `None`, zero, or an empty collection with a unique sentinel or explicit membership check. Arguments are evaluated eagerly: `cache.get(key, fetch(key))` calls `fetch` even on hits. Use a miss branch for costly, fallible, or resource-creating defaults.
- **Item 27 — Internal accumulators:** Use `defaultdict(list)`, `defaultdict(set)`, or another factory when this code owns the state and missing access should insert a fresh value. `mapping[key]` invokes the factory; `get` and membership checks do not. For caller-owned mappings, avoid surprising insertions. `setdefault` may be appropriate for a cheap default, but its argument is eager and the inserted mutable value can remain aliased.
- **Item 28 — Key-aware creation:** A `defaultdict` factory receives no key. Prefer an explicit lookup helper for key-dependent creation, or a `dict` subclass with `__missing__` when implicit lookup semantics are part of the API. `__missing__` is called by subscription, not automatically by `get`; store the generated result if caching is intended. Define who closes resource-valued entries and whether failures are cached.
- **Item 29 — Structured state:** Replace deeply nested positional containers with small composed classes or dataclasses when field names and validation clarify the model. Keep dictionaries where dynamic keys are meaningful. Preserve serialization and caller contracts during migration, and use `field(default_factory=...)` for every mutable default, including nested dataclass instances (silently shared on 3.9-3.10, `ValueError` on 3.11+). `slots=` and `kw_only=` need Python 3.10+, as do `X | None` field annotations unless `from __future__ import annotations` is active and nothing evaluates the hints (such as `typing.get_type_hints`); on 3.9 omit those options and prefer `Optional[X]`. Quote forward references; unquoted ones fail before 3.14 without `from __future__ import annotations`. Do not assume dataclasses are immutable unless configured, nor that frozen fields recursively freeze their contents.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `dict` merge and update operators (PEP 584) | 3.9+ | Available at the 3.9 floor. |
| `copy.replace` | 3.13+ | Use `dataclasses.replace`, which works on every version. |

## Behavioral verification

- A cache hit performs no creation; a miss creates and inserts only according to the stated contract.
- Cached `None`, zero, and empty values are returned unchanged, not mistaken for absence.
- Two accumulator keys receive independent mutable objects.
- Default creation failures do not leave misleading partial entries or leaked resources.
- Test ordering with the accepted mapping types and round-trip any changed external representation.
- If concurrent callers can race, verify the required invariant under synchronization; check-then-create is not automatically atomic.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report absence and insertion semantics, ownership decisions, checks run, and any remaining concurrency limitation.

## Example request

“Repair a document cache that opens files on every lookup and sometimes treats a cached empty result as missing.”
