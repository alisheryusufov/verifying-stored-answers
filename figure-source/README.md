# Manuscript figures

| Figure | Vector PDF | Plotted data |
|---|---|---|
| 1. Quarterly and annual UK balances | [Quarterly revisions](../figures/quarterly-revisions.pdf) | [Published cells from four ONS editions](quarterly-revisions.json) |
| 2. US occupational projections | [Occupational replay](../figures/occupational-replay.pdf) | [Projection pairs](occupational-replay.csv) and [before-and-after counts](occupational-current-control.csv) |
| 3. Verification costs | [Logical bytes read](../figures/verification-coverage.pdf) | [Field and byte counts](verification-coverage.json) |

To regenerate the PDF and SVG figures, run these commands from the repository root with Python 3.11, Matplotlib 3.11.2 and DejaVu Sans available.

```sh
python figure-source/quarterly_revisions.py --out rebuilt-figures
python figure-source/occupational_replay.py --figures rebuilt-figures
python figure-source/verification_coverage.py --out rebuilt-figures
```

Figure 3 counts the logical reads needed to verify candidate answers that have already been retrieved. On the March 2026 integer comparison, the targeted scope reads 4,464 bytes for 30 answers and the full scope reads 3,120 bytes for 150. If live retrieval adds the same cost per answer, both scopes break even at 11.2 additional bytes per answer. Above that threshold the targeted scope reads fewer bytes.
