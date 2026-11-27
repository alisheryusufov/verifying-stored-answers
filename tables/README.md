# Data tables for *Verifying Stored Answers After Source Corrections*

These six CSVs are exports from the replication supplement. Each Office for National Statistics (ONS) notice is one correction event. The US Bureau of Labor Statistics (BLS) occupational-projections study adds one event. Repeated checks on the same event share its data.

| CSV | What one row represents | What to look for |
|---|---|---|
| [ONS question coverage](ons-coverage.csv) | One of four notices, with four repair policies per notice | The extended check adds affected years to edited quarters. In both notices with wrong repairs, its question count equaled the entire current edition. |
| [ONS verification work](ons-work.csv) | One notice, question set and reference on a saved quarter-only repair (24 rows) | In October 2024, adding affected years cost the integer reference no extra source reads. Checking both editions raised its reads from 51,968 to 103,936 bytes. `elapsed_ns` records one archived launch per notice. |
| [ONS edition-routing checks](ons-edition-faults.csv) | One routing condition, question set and reference for a notice (120 rows) | Under `history_to_current` in October 2024, `all_current` accepted despite 4,035 wrong opening-edition answers. `correct` is the ordinary routing control. |
| [BLS occupational checker decisions](bls-occupation-checks.csv) | One candidate, question set and reference (72 rows) | For `pooled/normal` and `both` editions, replay accepted with 16 missed fields. The direct reference flagged all 16. |
| [BLS occupational field values](bls-occupation-fields.csv) | One of 32 field values for one of nine candidates (288 rows) | `actual`, `publisher` and `signed_error` are in thousands of projected jobs. `wrong` applies the absolute tolerance of 10⁻⁹ in those units. `display_wrong` compares at the workbook’s one-decimal precision. |
| [BLS hours-worked example](bls-hours-worked.csv) | One method for the same retrospectively selected 2020 Q2 field and seed (eight rows) | The two `native_local` methods produced the same prediction, 0.4623 percentage points above the revised −44.0%. `prediction` is encoded. The error relative to the published figure is in `total_physical_error_vs_exact_source_or_conversion`. |

To reproduce the CSVs, extract the replication supplement and run these commands from its top-level directory with Python 3.11.

```sh
python verify.py
python tables_from_records.py --out tables
python verify.py --tables tables
```
