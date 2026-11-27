# Verifying Stored Answers After Source Corrections

When a publisher corrects a number, a system that stores answers can still return an old value. This study uses UK trade statistics and US employment projections to ask which fields a checker needs to inspect and where its expected answers should come from.

| Read or download | Contents |
|---|---|
| [Paper (PDF)](paper/Verifying-Stored-Answers.pdf) | The 13-page manuscript, including the three figures and three tables. |
| [Figures (PDF)](paper/Figures.pdf) | All three figures on one page. |
| [Editable manuscript (ZIP)](paper/Manuscript-source.zip) | LaTeX, bibliography, editable figures, plot data and build instructions. |
| [Results tables](tables/) | Six CSV exports with a guide to the fields, units and examples. |
| [ONS experiment](artifacts/blocksys-strong-evidence-v1/editions/) · [BLS experiment](artifacts/blocksys-strong-evidence-v1/transfer/) | Browse the study protocols, runners and BLS scoring code. The ZIP includes their pinned inputs. |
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
