# Choosing a verification scope on held-out trade releases

The forecasts were fixed before downloading the three pairs of ONS workbooks. The primary service updated quarters only. The two verification references were integer arithmetic and dependency-limited neural replay. Each release used 150 current fields. The [results](archive/artifacts/blocksys-policy-holdout-v1/RESULTS.md) include costs, omissions, and the September 2026 cost prediction that failed.

From the top level of the extracted supplement, verify the packaged inputs and all 17 saved outputs using Python's standard library.

```sh
python studies/held-out-scope-choice/reproduce.py
```

To rebuild from the native workbooks, use a CPU installation of Python 3.11. The original environment used Python 3.11.16, PyTorch 2.8.0+cpu, NumPy 2.4.6 and openpyxl 3.1.5. Once the dependencies are installed the analysis runs entirely offline.

```sh
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install numpy==2.4.6 openpyxl==3.1.5
python studies/held-out-scope-choice/reproduce.py --out rebuilt-scope-choice
```

The worker takes a fresh output directory. It commits the candidate answers and checker decisions for the entire panel before scoring against the published balances. The wrapper compares the release summaries, field-level decisions and logical read counts with the saved results. To compare an existing rerun and additionally require identical file bytes, run the following command.

```sh
python studies/held-out-scope-choice/reproduce.py --compare rebuilt-scope-choice --strict
```

The [protocol](archive/artifacts/blocksys-policy-holdout-v1/study/PROTOCOL.md), [advance choices](archive/artifacts/blocksys-policy-holdout-v1/study/predictions-before-acquisition.json), [frozen input hashes](archive/artifacts/blocksys-policy-holdout-v1/study/freeze.json), [edition receipts](archive/artifacts/blocksys-policy-holdout-v1/sources.json), [recorded results](recorded/summary.json) and [repeat comparison](reproduction.json) document the test. The repeat ran on a separate copy of the same inputs and produced 17 byte-identical files.

## Scoring missing answers

The scorer uses the published target to decide whether a field can be assessed. An omitted or null service answer counts as wrong when the requested edition has a known target. A field without a publisher target stays unassessed. This corrects the earlier scorer, which excluded null service answers. All 12 archived candidates returned all 300 promised answers. Rescoring preserves all 48 recorded verification decisions and their work counts.

From the repository root, this standard-library check rescores the three releases and tests both editions. Replacing the historical answer for the field whose published value is −20,535 with a null yields 300 assessed and one wrong. Removing the publisher target instead yields 299 assessed and zero wrong on that candidate.

```sh
python -I -B studies/held-out-scope-choice/archive/artifacts/blocksys-policy-holdout-v1/study/check_missing_answers.py studies/held-out-scope-choice/recorded
```

The six ONS workbooks are public sector information made available under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The [publisher's version history](https://www.ons.gov.uk/economy/grossdomesticproductgdp/datasets/breakdownoftrade/current) identifies each edition.
