# Chapter coverage

Source: Brett Slatkin, *Effective Python*, third edition, user-supplied ebook. All 14 chapters and 125 numbered items are represented. The item references are traceability aids, not a claim that these short skills reproduce every detail or example. Every skill targets Python 3.9 through 3.15; version-gated advice names its minimum version and a 3.9 fallback.

| Chapter | Title | Items | Skill |
|---|---|---|---|
| 1 | Pythonic Thinking | 1-9 | [skills/pythonic-thinking/SKILL.md](skills/pythonic-thinking/SKILL.md) |
| 2 | Strings and Slicing | 10-16 | [skills/strings-and-slicing/SKILL.md](skills/strings-and-slicing/SKILL.md) |
| 3 | Loops and Iterators | 17-24 | [skills/loops-and-iterators/SKILL.md](skills/loops-and-iterators/SKILL.md) |
| 4 | Dictionaries | 25-29 | [skills/dictionaries/SKILL.md](skills/dictionaries/SKILL.md) |
| 5 | Functions | 30-39 | [skills/functions/SKILL.md](skills/functions/SKILL.md) |
| 6 | Comprehensions and Generators | 40-47 | [skills/comprehensions-and-generators/SKILL.md](skills/comprehensions-and-generators/SKILL.md) |
| 7 | Classes and Interfaces | 48-57 | [skills/classes-and-interfaces/SKILL.md](skills/classes-and-interfaces/SKILL.md) |
| 8 | Metaclasses and Attributes | 58-66 | [skills/metaclasses-and-attributes/SKILL.md](skills/metaclasses-and-attributes/SKILL.md) |
| 9 | Concurrency and Parallelism | 67-79 | [skills/concurrency-and-parallelism/SKILL.md](skills/concurrency-and-parallelism/SKILL.md) |
| 10 | Robustness | 80-91 | [skills/robustness/SKILL.md](skills/robustness/SKILL.md) |
| 11 | Performance | 92-99 | [skills/performance/SKILL.md](skills/performance/SKILL.md) |
| 12 | Data Structures and Algorithms | 100-107 | [skills/data-structures-and-algorithms/SKILL.md](skills/data-structures-and-algorithms/SKILL.md) |
| 13 | Testing and Debugging | 108-115 | [skills/testing-and-debugging/SKILL.md](skills/testing-and-debugging/SKILL.md) |
| 14 | Collaboration | 116-125 | [skills/collaboration/SKILL.md](skills/collaboration/SKILL.md) |

## Outside the chapter map

These two components do not correspond to a book chapter:

| Component | Path | Purpose |
|---|---|---|
| Authoring agent | [com.github.copilot/agents/copilot-agent-skill-author.agent.md](com.github.copilot/agents/copilot-agent-skill-author.agent.md) | Writes, packages, and verifies in-house Copilot agents and skills |
| Authoring skill | [skills/authoring-copilot-agents-and-skills/SKILL.md](skills/authoring-copilot-agents-and-skills/SKILL.md) | Placement and frontmatter rules, a reference, a validator, and an offline Copilot CLI probe |

Each skill folder is self-contained. The chapter skills contain only `SKILL.md`. The authoring skill also carries a `references/` file and a `scripts/` folder.
