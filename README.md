# Verifying Stored Answers After Source Corrections

This repository contains the code, data and results for studies of stored answers after a publisher corrects its figures. The UK study tests which current and historical trade balances a checker must inspect. The US study tests whether replaying an employment projection can reproduce the same error as the store it checks.

| Read or download | Contents |
|---|---|
| [UK trade revisions](studies/uk-trade-revisions/) | Protocol, input records and checker code for four Office for National Statistics corrections. |
| [US employment projections](studies/us-employment-projections/) | Protocol, input records, checker and scorer for the Bureau of Labor Statistics occupation study. |
| [Validation studies](studies/validation/) | Paired BLS hours-worked reads, dependency-limited replay and prespecified ONS release comparisons. [Study ZIP](verification-studies.zip) and [portable verifier update](portable-verifier.zip). |
| [ONS publication incident](studies/publication-incident/) | Archived faulty publication, earlier cross-publication reference, later fix and field-level scoring. [Download the incident ZIP](publication-incident.zip). |
| [Verification cost (PDF)](figures/verification-cost.pdf) | Current Figure 1: how many answers were inspected and how much work those checks required. [Earlier three-figure sheet](figures/study-figures.pdf). |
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
