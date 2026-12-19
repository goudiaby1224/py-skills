---
name: classes-and-interfaces
description: "Use when shaping Python object interfaces, replacing type-switching logic, designing dataclasses or immutable values, composing behavior, implementing cooperative inheritance, or building custom containers."
---

# Classes and Interfaces

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 7, Items 48-57. This skill uses original instructions and requires no other skill.

## Agent workflow

1. Inspect actual callers and implementations. Identify what varies: data, operations, construction, or state. Record public attributes, serialization, equality, and subclassing expectations.
2. Choose the least complex interface that supports the requested extension. Preserve existing protocols and Python version support.
3. Implement a focused change and characterize callers before changing inheritance, comparison, or return types.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Test substitutability and state ownership, not just the new class in isolation.

## Decision guidance

- **Item 48 — Callables:** Accept a function for a single operation. Use a callable instance when explicit state or lifecycle warrants it. Do not require users to implement a class for a stateless callback.
- **Item 49 — Polymorphism:** Move repeated type-switching behavior into methods when the participating types are owned by the application and share a meaningful contract. Keep legitimate boundary validation; not every `isinstance` check implies a design defect. `match` class patterns and `isinstance(x, A | B)` need Python 3.10+; on 3.9 use `if`/`elif` with `isinstance(x, (A, B))`.
- **Item 50 — Single dispatch:** Consider `functools.singledispatch` when an operation should be extended for types without editing those types. Dispatch is on the first argument's runtime type, not its generic type parameters. Define a clear fallback and verify registration behavior. Registering a union (`int | str` or `Union[...]`) needs Python 3.11+; on 3.9 stack one `register(cls)` per type.
- **Item 51 — Data objects:** Use dataclasses for named data with useful generated methods. Configure equality, ordering, representation, and defaults deliberately. Use `field(default_factory=...)` for independent mutable fields, including non-frozen dataclass instances: Python 3.9-3.10 silently share such an unhashable default across instances, while 3.11+ reject it with `ValueError`. `slots=`, `kw_only=`, and `KW_ONLY` are Python 3.10+; on 3.9 order non-default fields first and omit generated slots. Conversion helpers such as `asdict` can recurse and copy; they are not automatically cheap serialization.
- **Item 52 — Construction:** Define alternative constructors with `@classmethod` and construct through `cls` so subclasses are honored. Annotate them `-> Self` only on Python 3.11+; on 3.9 use `typing_extensions.Self` or a bound `TypeVar`. Validate inputs at a clear boundary and retain constructor invariants.
- **Item 53 — Cooperative inheritance:** Use `super()` with compatible signatures and cooperative participation throughout the method resolution order. Do not assume it means “call one named parent.” Test diamonds and ensure common initialization happens once.
- **Item 54 — Composition:** Use narrow mixins for reusable behavior with documented host requirements. Prefer composed objects when separate mutable state, ownership, or lifecycle is involved. Avoid hidden constructor coupling across mixins.
- **Item 55 — Attributes:** Prefer an understandable public interface and a documented underscore convention for internals. Double-underscore name mangling avoids some subclass collisions; it is not access security. Keep existing API boundaries when making local changes.
- **Item 56 — Immutable values:** Use `dataclass(frozen=True)` and `dataclasses.replace` for value-style updates. Freezing prevents ordinary field assignment, not nested mutation. Normalize mutable inputs to appropriate immutable representations when needed. Hashing requires compatible equality and hashable, stable fields; do not force `unsafe_hash` to silence an ownership problem.
- **Item 57 — Containers:** Implement the appropriate `collections.abc` contract when creating a custom container; do not adopt `ByteString`, deprecated since Python 3.12, and use `Sequence` instead. Abstract methods and mixins help completeness but do not prove semantic correctness or efficient complexity. Test indexing, iteration, membership, length, and invalid inputs as applicable.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `bool(NotImplemented)`, as in `not self.__eq__(other)` | `DeprecationWarning` 3.9-3.13, `TypeError` 3.14+ | Return `NotImplemented` from comparison methods but never test or negate it; compare with the `==` and `!=` operators. |
| `copy.replace` | 3.13+ | Keep `dataclasses.replace`. |

## Behavioral verification

- Existing callers work with each supported implementation; new subclasses retain constructor and method contracts.
- Mutating one instance or the caller's original input cannot alter another instance unexpectedly.
- Equivalent value objects compare and hash consistently when hashing is promised.
- Diamond inheritance initializes shared state once, and mixin order has documented behavior.
- A custom container handles empty values, negative indexes or slices where supported, and appropriate exceptions.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the chosen interface, preserved caller contracts, state and inheritance decisions, and tests executed. Explain any required API migration.

## Example request

“Replace repeated export-type branches with an extensible interface and ensure frozen configuration objects cannot share mutable role lists.”
