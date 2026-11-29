# Verification studies

The [before-and-after hours-worked analysis](hours-worked-transitions/) scores the archived predictions against the original and corrected BLS cells at each edition's published precision. It includes the paired readings, scoring script and transition counts for the native reader and its controls.

[Download the replication ZIP](../../verification-studies.zip) to inspect the individual predictions, original publisher cells, scope definitions, source code, frozen reader and recorded outcomes. It contains the materials required to rerun each study. The commands below run from the extracted folder.

```sh
python reproduce.py verify
python reproduce.py bls --out rebuilt-hours
```

## Comparing reruns across machines

Download the [original study ZIP](../../verification-studies.zip) and the [portable verifier update](../../portable-verifier.zip). Extract the update next to the original ZIP. From the directory containing `apply_update.py`, run the following command with paths to the original and new ZIPs.

```sh
python apply_update.py --base verification-studies.zip --out verification-studies-portable.zip
```

Extract the new ZIP. Use `python reproduce.py compare fresh --out rerun-fresh --report fresh-check.json` to check existing study outputs. The normal study command runs this check after rebuilding. Publication values, field identities, scopes, flags, decisions and work counts must agree. The diagnostic report records permitted raw numerical differences. Add `--exact` for a byte-for-byte test. The reconstructed ZIP includes the tolerance specification and tests.

[Manuscript Figure 3, verification costs](../../figures/verification-coverage.pdf) · [Figure data](../../figure-source/verification-coverage.json) · [Plotting script](../../figure-source/verification_coverage.py)

| Evidence | What it measures |
|---|---|
| [BLS hours-worked pairs](bls-hours-worked-pairs.csv) | In one correction, selective and full replay agreed on all 85 quarter–seed pairs. Both differed from the published one-decimal value on 48. |
| [Replay work](replay-work.csv) and [decisions](replay-decisions.csv) | Matched full, whole-edition, dependency-limited and integer references across four UK correction notices. The same 16 saved repair candidates appear across scopes. |
| [Scheduled trade revision](scheduled-trade-audit.json) | Checking 30 of 150 current fields found six stale annuals. The audit reports the cost of discovering edits and independently checks both editions' publisher cells. |
| [Scheduled GDP revisions](scheduled-gdp-audit.json) | All three adjacent pairs of 2024 quarterly national accounts releases for YBHA, including the no-change pair. |
| [Historical national accounts correction frame](historical-correction-frame.json) and [independently checked outcomes](historical-correction-audit.json) | Six publisher-labelled corrections. In July 2016, four corrected quarters passed while a stored annual value was £840 million high. Five queries found the sole wrong answer among 3,600 eligible fields across two editions. The other five notices changed no eligible quarters in their registered windows. |

UK results use ONS data licensed under the Open Government Licence v3.0. US results use public BLS tables. The errors reported here are errors in the tested stores. [ONS terms](https://www.ons.gov.uk/help/terms-conditions) · [BLS correction notice](https://www.bls.gov/bls/errata/corrected-hours-worked-and-labor-productivity-for-labor-productivity-and-costs.htm)
