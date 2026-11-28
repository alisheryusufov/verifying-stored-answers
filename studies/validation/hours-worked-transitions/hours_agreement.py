"""Score saved BLS readings before and after correction against each published edition."""

import argparse
import csv
import hashlib
import json
import re
import struct
from collections import Counter
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from zipfile import ZipFile


PINS = {
    "public-data/bls-hours-tables.json": "8214a12e9ea2113b3a13986e32be67459b830feb07b1f8333c9941206ad85911",
    "artifacts/fresh-recall-comparison-v1/summary_v1.json": "a893af291b1672b122daece2571a7c1ad575dfea7aff2067c75e886c1fb156f3",
}
SCALE = 100_000
METHODS = ("native_local_selective", "native_local_full", "repaired_local_selective",
           "repaired_local_full", "versioned_sqlite", "canonical_min_norm",
           "matched_cue_min_norm", "original_global_full")
SEEDS = (11, 23, 37, 53, 71)


def pinned(root, name):
    if root.is_dir():
        data = (root / name).read_bytes()
    else:
        with ZipFile(root) as archive:
            data = archive.read(name)
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise ValueError(f"Source identity mismatch: {name}")
    return json.loads(data)


def tick(physical):
    """Return the nearest tenth as an integer, using exact ties away from zero."""
    numerator, denominator = (10 * physical).as_integer_ratio()
    magnitude = (2 * abs(numerator) + denominator) // (2 * denominator)
    return -magnitude if numerator < 0 else magnitude


def published(tables):
    table, = [t for t in tables if t["index"] == 0]
    if " ".join(table["lead_text"][0].split()) != "Nonfarm business data originally published on March 7, 2024":
        raise ValueError("Unexpected BLS table heading")
    header, subheader, *body = table["grid"]
    if [(header[i]["text"], subheader[i]["text"]) for i in (2, 4)] != [
            ("Published", "Hours Worked"), ("Corrected", "Hours Worked")]:
        raise ValueError("Unexpected BLS column headings")
    series = {}
    for row in body:
        period = row[0]["text"]
        if re.fullmatch(r"(2019|202[0-3]) Q[1-4]", period):
            if period in series:
                raise ValueError("Duplicate quarter in the publisher's table")
            series[period] = (row[2]["text"], row[4]["text"])
    if len(series) != 20:
        raise ValueError("Expected all 20 quarterly cells in the 2019-2023 interval")
    return {period: pair for period, pair in series.items() if Fraction(pair[0]) != Fraction(pair[1])}


def analyze(root):
    source = published(pinned(root, "public-data/bls-hours-tables.json"))
    saved = pinned(root, "artifacts/fresh-recall-comparison-v1/summary_v1.json")["scores"]
    predictions = {}
    before_predictions = {}
    for row in saved:
        period = row["history_id"].removeprefix("bls-hours-").upper().replace("Q", " Q")
        key = (period, row["seed"], row["method"])
        if period not in source or key in predictions or (
            row["episode_id"], row["agency"], row["fact"], row["stage"], row["repetition"]
        ) != ("bls-productivity-2024", "BLS", "A", "after", 0):
            raise ValueError(f"Unexpected or duplicate score record {key}")
        target = Fraction(source[period][1])
        encoded_target, = struct.unpack("!f", struct.pack("!f", float(target / SCALE)))
        if Fraction(row["published_or_constructed_target_fraction"]) != target or row["target"] != encoded_target:
            raise ValueError(f"Stored target does not encode the published corrected cell: {period}")
        predictions[key] = float(row["prediction"])
        # The archive defines drift as the signed difference after minus before.
        before_predictions[key] = Fraction(row["prediction"]) - Fraction(row["drift_from_before"])
    expected = {(period, seed, method) for period in source for seed in SEEDS for method in METHODS}
    if len(source) != 17 or set(predictions) != expected:
        raise ValueError("Incomplete cross-product of changed quarters, five seeds and eight methods")
    result = []
    for period, (old, corrected) in sorted(source.items()):
        for seed in SEEDS:
            row = {"quarter": period, "seed": seed, "original_percent": old, "corrected_percent": corrected}
            for method in METHODS:
                value = predictions[period, seed, method]
                rational = Fraction.from_float(value) * SCALE
                with localcontext() as ctx:
                    ctx.prec = 100
                    row[method + "_percent"] = format(Decimal.from_float(value) * SCALE, "f")
                current_tick = tick(rational)
                row[method + "_display_percent"] = format(Decimal(current_tick).scaleb(-1), ".1f")
                row[method + "_wrong"] = int(current_tick != tick(Fraction(corrected)))
            row["native_pair_equal"] = int(predictions[period, seed, METHODS[0]].hex()
                                           == predictions[period, seed, METHODS[1]].hex())
            for method in METHODS:
                before = before_predictions[period, seed, method] * SCALE
                before_tick = tick(before)
                with localcontext() as ctx:
                    ctx.prec = 100
                    percent = Decimal(before.numerator) / Decimal(before.denominator)
                row[method + "_before_percent"] = format(percent, "f")
                row[method + "_before_display_percent"] = format(Decimal(before_tick).scaleb(-1), ".1f")
                row[method + "_before_wrong"] = int(before_tick != tick(Fraction(old)))
            row["native_before_pair_equal"] = int(before_predictions[period, seed, METHODS[0]]
                                                  == before_predictions[period, seed, METHODS[1]])
            result.append(row)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="original replication ZIP or its extracted directory")
    parser.add_argument("--out", required=True, type=Path, help="destination CSV")
    parser.add_argument("--summary", type=Path, help="optional descriptive summary JSON")
    args = parser.parse_args()
    rows = analyze(args.root)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    jointly_wrong = [r for r in rows if r["native_pair_equal"] and r["native_local_selective_wrong"]]
    transitions = {}
    for method in METHODS:
        counts = Counter((r[method + "_before_wrong"], r[method + "_wrong"]) for r in rows)
        transitions[method] = {
            "correct_to_correct": counts[0, 0], "correct_to_wrong": counts[0, 1],
            "wrong_to_correct": counts[1, 0], "wrong_to_wrong": counts[1, 1],
        }
    report = {
        "quarter_seed_pairs": len(rows), "quarters": len(set(r["quarter"] for r in rows)),
        "seeds": list(SEEDS), "native_pair_equal": sum(r["native_pair_equal"] for r in rows),
        "native_equal_wrong": len(jointly_wrong),
        "wrong_by_method": {m: sum(r[m + "_wrong"] for r in rows) for m in METHODS},
        "native_equal_wrong_by_seed": dict(sorted(Counter(r["seed"] for r in jointly_wrong).items())),
        "native_equal_wrong_by_quarter": {q: sum(r["quarter"] == q for r in jointly_wrong)
                                         for q in sorted(set(r["quarter"] for r in rows))},
        "native_before_pair_equal": sum(r["native_before_pair_equal"] for r in rows),
        "transitions_by_method": transitions,
    }
    encoded = json.dumps(report, indent=2) + "\n"
    if args.summary:
        args.summary.write_bytes(encoded.encode("utf-8"))
    print(encoded, end="")


if __name__ == "__main__":
    main()
