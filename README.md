# Verifying Stored Answers After Source Corrections

This repository contains the code, data and results for studies of stored answers after a publisher corrects its figures. The UK study tests which current and historical trade balances a checker must inspect. The US study tests whether replaying an employment projection can reproduce the same error as the store it checks.

| Read or download | Contents |
|---|---|
| [UK trade revisions](studies/uk-trade-revisions/) | Protocol, input records and checker code for four Office for National Statistics corrections. |
| [US employment projections](studies/us-employment-projections/) | Protocol, input records, checker and scorer for the Bureau of Labor Statistics occupation study. |
| [Validation studies](studies/validation/) | Paired BLS hours-worked reads, dependency-limited replay and prespecified ONS release comparisons. [Download the validation ZIP](verification-studies.zip). |
| [Figures (PDF)](figures/study-figures.pdf) | All three figures on one page. The archive includes the plotting code and underlying values. |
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
