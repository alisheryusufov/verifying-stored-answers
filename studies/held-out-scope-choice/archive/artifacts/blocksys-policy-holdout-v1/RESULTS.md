# Choosing a verification scope before a trade release

The rule chose full integer verification and targeted neural replay before downloading the workbooks. Both scopes saw the same stored answers. Each reference paid its own logical read costs, including the scan needed to discover edits for the targeted check. The primary service refreshed only quarters. ONS supplied the releases and the published balances used for scoring.

| Scheduled release | Reference | Predicted scope | Cheaper scope | Current fields checked | Targeted bytes | Full bytes | Current errors found / wrong | False flags | Chosen verdict |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| 2024-03-28 | Integer | full | full | 150 / 150 | 3,840 | 3,120 | 0 / 0 | 0 | accept |
| 2024-03-28 | Neural replay | targeted | targeted | 0 / 150 | 3,840 | 68,400 | 0 / 0 | 0 | abstain |
| 2025-03-28 | Integer | full | full | 150 / 150 | 4,464 | 3,120 | 6 / 6 | 0 | reject |
| 2025-03-28 | Neural replay | targeted | targeted | 30 / 150 | 17,520 | 68,400 | 6 / 6 | 0 | reject |
| 2026-09-30 | Integer | full | full | 150 / 150 | 6,960 | 3,120 | 30 / 30 | 0 | reject |
| 2026-09-30 | Neural replay | targeted | full | 150 / 150 | 72,240 | 68,400 | 30 / 30 | 0 | reject |

## Independent publisher scoring of every repair

Each entry counts wrong answers in the original and current editions. The four services share the same source release. The quarter-only service is the prespecified primary case.

| Release | Period | Repair | Wrong original | Wrong current | Unassessed fields |
|---|---|---|---:|---:|---:|
| 2024-03-28 | 2018–2022 | quarter only | 0 | 0 | 0 |
| 2024-03-28 | 2018–2022 | graph selective | 0 | 0 | 0 |
| 2024-03-28 | 2018–2022 | full rebuild | 0 | 0 | 0 |
| 2024-03-28 | 2018–2022 | exact incremental | 0 | 0 | 0 |
| 2025-03-28 | 2019–2023 | quarter only | 0 | 6 | 0 |
| 2025-03-28 | 2019–2023 | graph selective | 0 | 0 | 0 |
| 2025-03-28 | 2019–2023 | full rebuild | 0 | 0 | 0 |
| 2025-03-28 | 2019–2023 | exact incremental | 0 | 0 | 0 |
| 2026-09-30 | 2021–2025 | quarter only | 0 | 30 | 0 |
| 2026-09-30 | 2021–2025 | graph selective | 0 | 0 | 0 |
| 2026-09-30 | 2021–2025 | full rebuild | 0 | 0 | 0 |
| 2026-09-30 | 2021–2025 | exact incremental | 0 | 0 | 0 |

## What the test establishes

- **Integer.** The forecast chose the strictly cheaper scope on 3 of 3 assessed releases. It both chose the cheaper scope and caught every current error on 2 of 2 faulty releases. There were 0 false flags on the primary service.
- **Neural replay.** The forecast chose the strictly cheaper scope on 2 of 3 assessed releases. It both chose the cheaper scope and caught every current error on 1 of 2 faulty releases. There were 0 false flags on the primary service.
- On 2024-03-28, neural replay spent 3,840 bytes discovering edits, selected zero fields, and abstained. Only the exhaustive evaluation establishes that the stored answers were correct.
- On 2026-09-30, the neural replay choice cost 3,840 extra bytes (5.6%). It checked 150 of 150 fields and found 30 of 30 current errors.

The three scheduled revisions belong to one trade dataset. They constitute three paired cases. The integer result follows from the cost of scanning the two editions. The neural policy minimizes worst-case excess bytes given unknown edit density. Dense revisions can still make it lose. A clean release supplies no evidence about error detection. Work is measured in logical bytes. The stale annual balances arise from the service's quarter-only repair.

[Frozen protocol](study/PROTOCOL.md) · [Choices locked before acquisition](study/predictions-before-acquisition.json) · [ONS version history](https://www.ons.gov.uk/economy/grossdomesticproductgdp/datasets/breakdownoftrade/current)
