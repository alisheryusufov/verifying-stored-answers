# Verifying Stored Answers After Source Corrections

## Replication supplement

From the repository root, use Python 3.11 or later to score the archived hours-worked predictions against each edition of the publisher's table:

```sh
python studies/validation/hours-worked-transitions/hours_agreement.py --root ReAM-replication.zip --out hours-pairs.csv --summary hours-summary.json
```

The [hours-worked study](studies/validation/hours-worked-transitions/) includes the recorded CSV, transition counts and scoring convention.

Browse the [UK trade revisions](studies/uk-trade-revisions/) and [US employment projections](studies/us-employment-projections/) here. The commands below run from the extracted ZIP. They use the original experiment paths recorded in that archive.

The [occupational reader control](studies/occupational-reader-control/) runs from the repository root with `python studies/occupational-reader-control/reproduce.py --out rebuilt-reader-control`. To compare a rerun of the original occupational experiment, run `python studies/us-employment-projections/compare_transfer.py --out rebuilt-transfer` from the repository root. Supply the path to the directory produced by the original transfer command.

The original-study comparator checks the 72 saved decisions and 288 field classifications against the published archive. It also reports file-hash agreement, the number of numerical differences, and the largest raw difference in thousands of jobs. Identical decisions can occur with different raw predictions on another machine. Add `--exact` to require all 20 files to match byte for byte.

This package reproduces the six numerical tables and three figures and provides the code and evidence for the four-notice ONS edition experiment and the BLS occupational-projections experiment. The two experiments use public corrected values in constructed services. The reported errors are errors in those services.

### Inspect the published results

Extract the ZIP and run the following commands from its root with Python 3.11 or later. These commands use only the Python standard library.

```sh
python verify.py
python tables_from_records.py --out tables
python verify.py --tables tables
```

The six CSVs cover ONS query coverage (4 notices), verification work (24 rows), and edition faults (120 rows), plus BLS occupational decisions (72 rows), individual fields (288 rows), and the hours-worked example (8 rows). The earlier BLS hours-worked comparison includes the recorded after-correction A-field scores for all 17 quarters, five seeds and eight methods. The example in the paper uses 2020 Q2 and seed 11. Multiply its encoded predictions by 100,000 for percentage points.

### Repeat the two experiments

Run the ONS edition-selection experiment directly with Python. The BLS transfer also uses NumPy, PyTorch CPU and openpyxl. The reference environment used CPython 3.11.16 and SQLite 3.53.1. Install the following versions in a fresh environment for the transfer and figures.

```sh
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0
python -m pip install -r requirements.txt
python -I -B artifacts/blocksys-strong-evidence-v1/editions/run.py --root . --out rebuilt-editions
python -I -B artifacts/blocksys-strong-evidence-v1/transfer/run.py --root . --out rebuilt-transfer
python verify.py --editions rebuilt-editions --transfer rebuilt-transfer
```

Use fresh output directories for each run. The ONS comparison starts from the archived answers, source operands, publisher fields and committed reference decisions. It varies the edition selected at serving time. The BLS comparison writes and reopens the actual stores, records both references, and commits their decisions before a separate XML reader scores the publisher worksheet. The original two runs of each experiment produced identical hashes for all 5 ONS and 20 BLS output files, including the SQLite and matrix snapshots. Exact binary agreement for numerical libraries, SQLite files and figure rendering can depend on the local versions.

### Regenerate the figures

For the manuscript graphics, use the [plotting code and input data](figure-source/). The following commands reproduce the earlier three figures distributed in the original study ZIP.

```sh
python figure-source/verification_coverage.py --root . --out figures
python figure-source/quarterly_revisions.py --out figures
python figure-source/occupational_replay.py --records recorded/transfer --figures figures
```

These commands write all three figures as PDF and SVG files in `figures/`. Figure 1 reads the actual matched decisions. Figure 2 reads the checked 2017 and 2019 source cells. Figure 3 reads the saved BLS occupation fields and references. To repeat the native-XLS extraction for Figure 2, fetch the four original publisher editions, then run the two commands below. Every download must match the official file's archived byte count and SHA-256.

```sh
python fetch_ons.py --figure-only
python figure-source/quarterly_revisions.py --extract . --out figures
```

### Locate the evidence

- `artifacts/blocksys-strong-evidence-v1/{editions,transfer}` holds each protocol, input pin list and executable.
- `recorded/{editions,transfer}` holds the study outputs. `expected.json` gives their independently reproduced SHA-256 values and the expected six table digests.
- `public-data/` contains publisher data, the source inventory and the exact URLs of the original editions. See [data sources and attribution](DATA.md).
- `artifacts/blocksys-matched-v4/runs/` contains the original matched records used as inputs. Previously recorded elapsed times are retained in their original units. A fresh rerun of the edition experiment measures no new historical timings.
- `MANIFEST.json` covers each distributed file except the manifest itself. The repository checksum covers the ZIP and its manifest together.
