---
name: metaclasses-and-attributes
description: "Use when Python attribute validation, descriptors, lazy access, subclass registration, declarative field order, or metaclass conflicts require controlled customization of classes and instances."
---

# Metaclasses and Attributes

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 8, Items 58-66. This is an original synthesis for development agents.

## Agent workflow

1. Inspect attribute reads and writes, instance storage, inheritance, and class creation. Distinguish instance-time behavior from class-definition-time behavior.
2. Establish the public attribute contract and the smallest mechanism that can satisfy it: plain attribute, property, descriptor, subclass hook, decorator, then metaclass if necessary.
3. Implement only the requested customization, retaining framework hooks and supported runtime versions.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Exercise multiple instances, multiple fields, subclasses, and introspection. Dynamic machinery that works on one instance may still corrupt shared state.

## Decision guidance

- **Item 58 — Plain access:** Use ordinary attributes for straightforward state. Keep attribute access fast and unsurprising. Prefer an explicit method for expensive I/O or an operation with substantial side effects.
- **Item 59 — Properties:** Introduce `@property` to preserve an existing attribute interface while adding validation or a derived value. Preserve assignment behavior and documented exceptions. Do not stack `@classmethod` on `@property`: it works on Python 3.9-3.12 but silently returns a bound method on 3.13+; use a small descriptor whose `__get__` reads `owner` for class-level values. Property proliferation can signal a model that needs a broader redesign; do not perform that redesign without scope.
- **Item 60 — Descriptors:** Use a descriptor to share attribute behavior across fields or classes. Store each value on the owning instance, with a distinct storage name for each field; storing one value on the descriptor shares it across instances. Handle `instance is None` for class access. Respect slots and weak-reference constraints when choosing storage.
- **Item 61 — Lazy access:** `__getattr__` handles missing attributes; `__getattribute__` intercepts ordinary attribute lookup. Use `object.__getattribute__` or a valid superclass implementation to avoid recursive lookup, and `object.__setattr__` or its superclass equivalent for assignment. Raise `AttributeError` for missing names and consider how `hasattr` and introspection can trigger lazy work. `functools.cached_property` suits a single lazy value but needs an instance `__dict__`; on Python 3.12+ it no longer locks, so concurrent first access can compute more than once.
- **Item 62 — Subclass checks:** Use `__init_subclass__` to validate a subclass when its definition executes. Consume only owned keyword arguments and call `super().__init_subclass__(**kwargs)` cooperatively. Account for abstract or intermediate classes that need different validation.
- **Item 63 — Registration:** Register concrete subclasses through a clear hook when automatic discovery is part of the design. Define duplicate-name handling, abstract-class exclusions, and import/discovery requirements. Registration cannot discover a module that was never loaded; on Python 3.15+ `lazy import`, `__lazy_modules__`, or global lazy-import mode (`-X lazy_imports=all`) defer that load, so import plugin modules with `importlib.import_module` during discovery.
- **Item 64 — Field names:** Use `__set_name__(owner, name)` to capture a descriptor's declared name during class creation. Reusing the same descriptor under multiple names can overwrite that metadata. Descriptors attached later do not automatically receive this callback; handle that case explicitly if supported. An exception raised in `__set_name__` surfaces as `RuntimeError` on Python 3.9-3.11 but unwrapped on 3.12+; cross-version tests must accept both.
- **Item 65 — Definition order:** Use class-body order for declarative fields only when that order is an intentional contract. Distinguish directly defined attributes from inherited ones, and specify override and merge order explicitly. Read a class's own annotated fields after class creation with `inspect.get_annotations(cls)` on Python 3.10+ and `cls.__dict__.get('__annotations__', {})` on 3.9, where `cls.__annotations__` can return a base class's. On Python 3.14+, also pass `format=annotationlib.Format.FORWARDREF`: without it, an unquoted field type that is not defined yet raises `NameError`. Do not read `__annotations__` from a metaclass namespace or `cls.__dict__` on 3.10+: Python 3.14+ omits it there unless `from __future__ import annotations` is active, so fields silently disappear.
- **Item 66 — Class decorators:** Prefer a focused class decorator for opt-in extensions when hooks and ordinary composition suffice. Check decorator order, identity, wrapped methods, and subclass behavior. Keep a metaclass when the framework or class-creation requirement actually needs it.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `importlib.metadata.entry_points(group=...)` and `.select()` | 3.10+ | The 3.9 dict API, `entry_points().get(group, ())`, raises `AttributeError` from 3.12; branch on `hasattr(eps, "select")` or use the `importlib_metadata` backport. |
| `AttributeError(msg, name=..., obj=...)` keywords | 3.10+ | Raise `AttributeError(msg)` on 3.9. |
| `__firstlineno__` and `__static_attributes__` in a class `__dict__` | 3.13+ | Select declarative fields by descriptor or field type, not by excluding known dunder names. |

## Behavioral verification

- Assign distinct values to two instances and two descriptor-backed fields; each remains independent.
- Invalid writes leave prior valid state intact; missing reads raise the expected exception without recursion.
- Class-level lookup, `hasattr`, inheritance, and introspection have intentional behavior.
- Subclass creation accepts valid definitions, rejects invalid ones clearly, and preserves cooperative hooks.
- Declarative field ordering remains stable across inheritance and overrides.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the customization mechanism, storage ownership, inheritance behavior, and executed checks. Call out any changed import-time or introspection behavior.

## Example request

“Fix a validation descriptor whose values leak between instances, without changing the public attribute API.”
