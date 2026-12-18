# Dataset Summary

## Overview
| Metric | Value |
| --- | --- |
| Observation window | 2025-09-01 to 2026-04-30 |
| Enumerated repositories (union) | 367 |
| Embedded commit records | 146,940 |
| Unique commits (per developer, by SHA) | 146,587 |
| Peak aggregate day | 2026-03-22 (3,073 commits) |
| Commits with >=1 harness signal | 70,977 / 146,587 (48.4%) |
| Distinct harness labels | 11 |
| Most frequent harness | claude_code (67,358 commits) |

## Developer Coverage
| Developer | Month span | Tracked repos | Commits | Active days | Peak day | Agent commits | Agent % | Top agent |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Dicklesworthstone | 2025-09..2026-04 | 100 | 71,312 | 188 | 2,702 | 53,554 | 75.1% | claude_code |
| clubanderson | 2025-09..2026-04 | 100 | 8,625 | 157 | 402 | 2,540 | 29.4% | claude_code |
| mavam | 2025-09..2026-04 | 21 | 3,231 | 202 | 88 | 1,290 | 39.9% | claude_code |
| obra | 2025-09..2026-04 | 36 | 4,803 | 171 | 202 | 2,264 | 47.1% | claude_code |
| philipp-spiess | 2025-09..2026-04 | 15 | 914 | 89 | 43 | 38 | 4.2% | codex |
| ruvnet | 2025-09..2026-04 | 9 | 5,942 | 169 | 350 | 5,197 | 87.5% | claude_code |
| steipete | 2025-09..2026-04 | 71 | 35,192 | 190 | 840 | 998 | 2.8% | codex |
| steveyegge | 2025-09..2026-04 | 7 | 9,364 | 142 | 390 | 5,048 | 53.9% | claude_code |
| teamchong | 2025-09..2026-04 | 10 | 7,204 | 141 | 295 | 48 | 0.7% | claude_code |

## Harness Signals
| Label | Commits | Share of commits | Developers with signal |
| --- | --- | --- | --- |
| claude_code | 67,358 | 46.0% | 9 |
| multi_agent | 1,762 | 1.2% | 8 |
| codex | 1,086 | 0.7% | 8 |
| copilot | 352 | 0.2% | 2 |
| amp | 209 | 0.1% | 6 |
| gastown | 97 | 0.1% | 1 |
| pi | 35 | 0.0% | 1 |
| opencode | 32 | 0.0% | 4 |
| gemini | 22 | 0.0% | 3 |
| cursor | 12 | 0.0% | 3 |
| qwen_code | 11 | 0.0% | 1 |
| windsurf | 1 | 0.0% | 1 |

## Notes
- `Embedded commit records` counts the commit objects stored in the monthly snapshot files; a commit that appears in several repositories (forks) is one record per repository. All other counts use unique commits, each SHA counted once per developer.
- Harness signals come from the Scala pipeline's attribution (`figures/agent-harness-usage/csv/agent-harness-distribution.csv`), which applies the `agent-mining` descriptors plus the custom heuristics in `HeuristicMatcher.scala`. `multi_agent` marks commits with signals of more than one harness.
- `Tracked repos` is the enumeration in `developers.json`; for developers with an empty entry (clubanderson, steveyegge) it is the union of the `repos` key of their monthly files.
- The local dataset contains monthly snapshots for 9 of the 9 developers listed in `developers.json`.
