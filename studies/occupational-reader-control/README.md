# Occupational reader control

This control uses the 16 occupations, official U.S. Bureau of Labor Statistics workbook and memory implementation from the [original occupational study](../us-employment-projections/). The [protocol](PROTOCOL.md) specifies the readers, correction targets and scoring criteria. [Original replication archive at revision 8b686a2](https://github.com/alisheryusufov/verifying-stored-answers/tree/8b686a266c8d8f8d8cd843a6bbfa8c54c768c73c)

Immediately before the first revision, the pooled reader returned **0 of 16** current values correctly. After all 15 changed occupations had been updated, the same reader again returned **0 of 16** correctly. The full-rank matrix and SQLite returned **16 of 16** correctly at both boundaries. After reopening, all three stores returned the 16 original values on historical requests. These results establish that the imposed pooling already caused current-read errors before the correction. [Field records](recorded/fields.csv) · [Summary](recorded/summary.json) · [Figure](../../figures/occupational-reader-control.pdf)

Two runs from separate copies of the pinned inputs produced identical files. All 48 reopened current readings, all 48 historical readings and all seven final store files also matched their counterparts from the original transfer. The [plotting script and data](figure-source/) reproduce the figure.

## Reproduce from the repository root

The reference environment used CPython 3.11.16, CPU PyTorch 2.8.0, NumPy 2.4.6 and openpyxl 3.1.5. Install these packages into your Python environment:

```sh
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0
python -m pip install numpy==2.4.6 openpyxl==3.1.5
```

Run the following command from the repository root with the shipped `ReAM-replication.zip` present. Choose a new output directory. The original data and code are read from a temporary extraction. Running the study and comparing its outputs needs no network access.

```sh
python studies/occupational-reader-control/reproduce.py --out rebuilt-reader-control
```

The command checks all 48 reader/occupation records, including the published targets, one-decimal results and correctness decisions. Raw numerical values may differ by up to the registered absolute tolerance of 0.000000001 thousand jobs. The checker verifies the six before/after checkpoint files against their corresponding field records. It reports byte identity separately for those checkpoints, the field table and the summary. The per-field bit-agreement indicator compares each current read with the original archive. To require byte identity across all eight files, add `--exact`. To verify an existing output directory, add `--compare-only`.
