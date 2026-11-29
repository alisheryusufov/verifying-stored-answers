# Verifying Stored Answers After Source Corrections

This repository contains the code, data and results for studies of stored answers after a publisher corrects its figures. The UK study tests which current and historical trade balances a checker must inspect. The US study tests whether replaying an employment projection can reproduce the same error as the store it checks.

## Start here

For the three held-out ONS releases, the [study guide](studies/held-out-scope-choice/) links the [protocol](studies/held-out-scope-choice/archive/artifacts/blocksys-policy-holdout-v1/study/PROTOCOL.md), [recorded scope choices](studies/held-out-scope-choice/archive/artifacts/blocksys-policy-holdout-v1/study/predictions-before-acquisition.json), and [dated hash record](studies/held-out-scope-choice/archive/artifacts/blocksys-policy-holdout-v1/study/freeze.json). The guide includes the verification and reproduction commands.

To repeat the occupational reader control, download or clone this repository, install the [study dependencies](studies/occupational-reader-control/README.md), and run this command from the repository root:

```sh
python studies/occupational-reader-control/reproduce.py --out rebuilt-reader-control
```

The command uses the original BLS workbook and memory implementation in the [replication archive](ReAM-replication.zip). It checks the archive hash, runs the control locally, and compares the resulting field records with the saved outcomes. The original archive is byte-identical to the one at [revision 8b686a2](https://github.com/alisheryusufov/verifying-stored-answers/tree/8b686a266c8d8f8d8cd843a6bbfa8c54c768c73c). The new study includes its [protocol, code and results](studies/occupational-reader-control/) and [archived control diagram](figures/occupational-reader-control.pdf).

To check an existing rerun of the original occupational experiment, run `python studies/us-employment-projections/compare_transfer.py --out rebuilt-transfer` from the repository root. It checks the original 72 decisions and 288 field classifications and reports byte agreement separately.

| Read or download | Contents |
|---|---|
| [UK trade revisions](studies/uk-trade-revisions/) | Protocol, input records and checker code for four Office for National Statistics corrections. |
| [US employment projections](studies/us-employment-projections/) | Protocol, input records, checker and scorer for the Bureau of Labor Statistics occupation study. |
| [US hours worked before and after correction](studies/validation/hours-worked-transitions/) | Paired original and corrected answers for 17 revised quarters and five seeds. Of 85 native-reader pairs, 35 stayed correct, two became correct and 48 stayed wrong. |
| [Validation studies](studies/validation/) | Paired BLS hours-worked reads, dependency-limited replay and prespecified ONS release comparisons. [Study ZIP](verification-studies.zip) and [portable verifier update](portable-verifier.zip). |
| [ONS publication incident](studies/publication-incident/) | Archived faulty publication, earlier cross-publication reference, later fix and field-level scoring. [Download the incident ZIP](publication-incident.zip). |
| [Manuscript figures and plotting code](figure-source/) | [Quarterly revisions](figures/quarterly-revisions.pdf), [occupational projections](figures/occupational-replay.pdf) and [verification costs](figures/verification-coverage.pdf), with their plotted input data. |
| [Results tables](tables/) | Six CSV exports with a guide to the fields, units and examples. |
| [Replication package (ZIP)](ReAM-replication.zip) | Experimental code, publisher data, recorded field-level decisions, and figure and table scripts. |
| [Data sources](SOURCES.md) | The original correction notices and version histories from ONS and BLS. |

## Reproduce the tables

Download and extract the replication ZIP, then run these commands in the extracted directory with Python 3.11 or later. Rebuilding the six CSVs uses only the Python standard library.

```sh
python verify.py
python tables_from_records.py --out tables
python verify.py --tables tables
```

The first command checks the packaged files. The last compares all six regenerated CSVs with the recorded SHA-256 hashes. The archive README also gives the dependencies and commands for rerunning the ONS edition-selection experiment, the BLS occupation experiment and the figure scripts. [Full instructions](REPRODUCE.md) · [Download checksum](SHA256SUMS)
