---
name: strings-and-slicing
description: "Use when fixing Python text and binary boundaries, string formatting, object representations, sequence slicing, or unpacking bugs involving Unicode, missing separators, or unexpected copies."
---

# Strings and Slicing

Practical development guidance adapted from Brett Slatkin, *Effective Python*, third edition, Chapter 2, Items 10-16. This self-contained synthesis uses original wording.

## Agent workflow

1. Identify where data enters and leaves the affected code: files, network responses, serialization, logs, and user interfaces. Record expected types, encoding, and sequence ownership.
2. Inspect caller expectations and supported Python versions before changing formatting or slicing. Capture a representative failure with non-ASCII or boundary data.
3. Make the narrow change, retaining public types, mutation behavior, and error handling unless the request changes that contract.
4. Shape the code you add or rewrite: each public function has a docstring and type hints valid on the oldest supported Python (`Optional[int]`, not `int | None`, on a 3.9 floor); results and records with several fields are `NamedTuple`s or dataclasses; a command-line module has a module docstring with its command line, `main(argv=None) -> int` with `argparse` help, errors on stderr, and `sys.exit(main())`.
5. Validate actual bytes, characters, sequence contents, and side effects; a visually plausible printed value is insufficient evidence.

## Decision guidance

- **Item 10 — Text boundaries:** Use `str` for Unicode text and `bytes` for encoded data. Encode or decode at an explicit boundary with an agreed codec and error policy. Open text files with an explicit encoding and binary files in binary mode; the implicit default is the locale encoding on 3.9-3.14 but UTF-8 on Python 3.15+ (PEP 686), so omitting it changes behavior across versions. Do not use `str(binary)` as decoding. Equality between `bytes` and `str` is allowed but normally false; it does not normalize their contents. Character indexing counts code points, not necessarily visible graphemes.
- **Item 11 — Formatting:** Prefer readable f-strings for ordinary presentation, keeping complicated calculations outside them. Reusing the enclosing quote, backslashes, or comments inside f-string expressions needs Python 3.12+; for 3.9-3.11 hoist such expressions into a variable. Preserve deferred logging interpolation when useful. SQL values require driver parameter binding; shell arguments require an argument list, not interpolation. Formatting preferences never replace escaping or protocol-specific construction.
- **Item 12 — Representation:** Use `str` for the public display contract and `repr` or `!r` to expose delimiters and types during debugging. Enum display changed in Python 3.11: `str()` of `IntEnum` members and f-strings of `(str, Enum)` members differ from 3.9-3.10, so emit `member.value` or `member.name` explicitly. Keep credentials and private values out of both representations. A representation is not a trusted serialization format and must not be evaluated to reconstruct input.
- **Item 13 — Literal boundaries:** Inspect adjacent string literals in collections and multi-argument calls for missing commas. When joining literal fragments is intentional but ambiguous, make the concatenation explicit. Use `join` for assembling a sequence of dynamic fragments. Write regex and Windows-path literals as raw strings: invalid escapes such as `"\d"` are a hidden `DeprecationWarning` on 3.9-3.11 but a visible `SyntaxWarning` on Python 3.12+.
- **Item 14 — Slices:** Rely on exclusive stop indexes and omitted endpoints where clear. Ordinary list slices create shallow copies; nested objects remain shared. Slice assignment changes the original list and can change its length. Negative-zero bounds need care: `items[-0:]` selects everything.
- **Item 15 — Strides:** Separate complicated filtering, striding, and slicing into named operations or use `itertools.islice` for forward iterators. Check equivalence: changing operation order changes selected indexes, and `islice` does not support negative indexes or steps. Reversal with `[::-1]` is reasonable when its intent is clear.
- **Item 16 — Catch-all unpacking:** Use `first, *rest` or `first, *middle, last` to express record boundaries. Starred output is a materialized list; it is unsuitable for an unbounded stream. Validate the minimum required number of elements.

## Version notes

Guidance targets Python 3.9 through 3.15. Read the project's minimum from `requires-python`, classifiers, or the CI matrix; below a labeled version, use the stated fallback instead of raising the minimum. Further version-sensitive behavior in this chapter's scope:

| Feature or behavior | Python | Portable approach |
|---|---|---|
| `enum.StrEnum` | 3.11+ | Subclass `(str, Enum)` and format `.value` explicitly. |
| `encoding="locale"` and `EncodingWarning` | 3.10+ | Name the codec explicitly; `"locale"` raises `LookupError` on 3.9. |
| Template strings `t"..."` (PEP 750) | 3.14+ | `SyntaxError` earlier; never a substitute for driver parameter binding. |

## Behavioral verification

- Round-trip representative Unicode through the chosen codec; malformed encoded input follows the explicit failure policy.
- Check empty, singleton, short, and oversized sequences, including negative bounds and step direction.
- Confirm aliases observe only intended mutations; inspect nested identity when shallow copies matter.
- For a missing-comma fix, assert the exact number and values of collection elements.
- Confirm logs preserve the intended display without revealing sensitive inputs.
- Run the focused checks on the oldest supported interpreter (3.9 when supported) and the newest one tested; passing only on a newer interpreter does not show 3.9 compatibility. Report versions that were reviewed but not executed.

## Completion

Report the boundary or indexing defect, resulting data contract, and checks run. State encoding assumptions and any intentionally retained copy or mutation behavior.

## Example request

“Fix a CSV export that prints byte prefixes and loses one column after a string-formatting cleanup.”
