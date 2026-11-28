# Hours-worked readings before and after correction

The Bureau of Labor Statistics corrected 17 of the 20 quarterly hours-worked cells in the nonfarm-business table originally released on March 7, 2024. Each changed quarter has readings for five initialization seeds (11, 23, 37, 53 and 71). The 85 pairs come from one correction notice. [BLS source](https://www.bls.gov/bls/errata/corrected-hours-worked-and-labor-productivity-for-labor-productivity-and-costs.htm)

## Reproduce the comparison

Run from the root of the public repository with Python 3.11 or later. The script uses the standard library and reads two pinned inputs directly from the original study ZIP. The two output filenames below keep regenerated results separate from the distributed records. [Replication repository](https://github.com/alisheryusufov/verifying-stored-answers)

```sh
python studies/validation/hours-worked-transitions/hours_agreement.py --root ReAM-replication.zip --out hours-pairs.csv --summary hours-summary.json
```

From this directory in the editable manuscript source, run the equivalent command below. Replace ARCHIVE_PATH with the path to ReAM-replication.zip or its extracted directory.

```sh
python hours_agreement.py --root ARCHIVE_PATH --out hours-pairs.csv --summary hours-summary.json
```

## How the two editions are scored

The script verifies the SHA-256 digests of the archived BLS table and score records. The table supplies the original and corrected percentages. For each of the eight methods the score file supplies the after-correction prediction and the signed change, defined as after minus before. Subtracting that change from the saved prediction reconstructs the earlier read. Multiplying the encoded values by 100,000 restores percentage units.

Each read is rounded to the nearest tenth of a percentage point, with ties away from zero, and compared with the published value for its own edition. The reconstruction and rounding use exact rational arithmetic on the archived binary values. Separate columns record the agreement of selective repair and full reconstruction before rounding at each boundary.

The 85 rows of [pairs.csv](pairs.csv) retain the original after-correction columns. Columns containing `_before_` describe the earlier edition. [summary.json](summary.json) gives the four possible correctness transitions for each method. The summary and CSV describe a retrospective analysis of saved records.
