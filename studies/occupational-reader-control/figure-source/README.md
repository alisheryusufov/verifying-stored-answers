# Revised occupations and matched current reads

Panel A plots the original and replayed pooled-store answers against the revised BLS employment projections for all eight occupation pairs. The two printed occupation labels run from the lower published projection to the higher. The horizontal position uses a base-10 log scale in thousands of jobs. Panel B compares the same current-query path immediately before and after the correction. Each entry counts wrong reads among the 16 occupations using the BLS one-decimal display. The small absolute tolerance of 1e-9 thousand jobs gave the same classifications. These are paired measurements of one correction event.

The [occupation projections](occupational-replay.csv) give the 16 official revised values, raw current and replay values, codes, workbook rows and full job titles. The [current-path counts](occupational-current-control.csv) give the denominator and both error counts for each store. Two separately staged control runs produced identical source tables. The plotting script authenticates the field table before deriving the counts from the original and revised targets and the raw readings. It checks its classifications against the two saved scoring rules.

## Render

Python 3.11 and Matplotlib 3.11.2 with DejaVu Sans reproduce the 122 by 92 mm vector PDF and editable SVG. From the folder containing the script and two CSVs, run:

```sh
python occupational_replay.py --figures OUTPUT_DIRECTORY
```

To regenerate both CSVs from the experiment records, replace the example paths with the extracted original replication archive and the directory containing the matched control output:

```sh
python occupational_replay.py --records ORIGINAL/recorded/transfer --control-fields CONTROL/fields.csv --figures OUTPUT_DIRECTORY
```

The control table is a SHA-256-pinned input (`db29949c3d230552d202b267768efb31f1aeb98b7129d947d10e7cfdeeb5ceae`). The other two pins are in the script. The published plot has PDF SHA-256 `a93d7ec0abef826ca9e3a41bab73deaec710fccbe72591219a8278a96044aab0`.
