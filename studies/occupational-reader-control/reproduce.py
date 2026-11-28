"""Rebuild and verify the 16-occupation before/after reader control offline."""
import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parents[1] / "ReAM-replication.zip"
ARCHIVE_SHA256 = "c19c2c742e8606f6dfc2918291918fdafc70f35bf759877cbc7f381bb6af3b2f"
CHECKPOINTS = tuple((method, stage) for method in ("pooled", "full_rank", "sqlite")
                    for stage in ("before", "after"))
FILES = ("fields.csv", "summary.json", *(f"checkpoints/{m}-{s}.json" for m, s in CHECKPOINTS))
RAW = {"current_before", "current_after", "reopened_current", "historical_after"}
BIT_FLAG = "original_current_bit_equal"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unpack(archive, target):
    require(sha256(archive.read_bytes()).hexdigest() == ARCHIVE_SHA256,
            "Original ReAM-replication.zip does not match its published SHA-256")
    with ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(set(names)), "Duplicate archive member")
        for member in z.infolist():
            name = member.filename
            require(not PurePosixPath(name).is_absolute() and ":" not in name and "\\" not in name
                    and all(part not in {"", ".", ".."} for part in name.split("/")), "Unsafe archive member")
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(member))


def read_fields(path):
    with path.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    indexed = {(row["method"], row["code"]): row for row in rows}
    require(len(rows) == len(indexed) == 48, "Expected one row per reader and occupation")
    return indexed


def compare(actual_dir, expected_dir):
    expected = json.loads((expected_dir / "summary.json").read_bytes())
    actual = json.loads((actual_dir / "summary.json").read_bytes())
    tolerance = Decimal(expected["absolute_tolerance"])
    require(tolerance == Decimal("0.000000001"), "Changed registered tolerance")
    expected_fields = read_fields(expected_dir / "fields.csv")
    actual_fields = read_fields(actual_dir / "fields.csv")
    require(expected_fields.keys() == actual_fields.keys(), "Changed method or occupation identifiers")
    bit_changes = 0
    for key, reference in expected_fields.items():
        row = actual_fields[key]
        require(row.keys() == reference.keys(), f"Changed field columns for {key}")
        require(Decimal(row["current_after"]) == Decimal(row["reopened_current"]),
                f"Post-revision value changed across reopen for {key}")
        actual_original_bits = float(row["reopened_current"]).hex() == float(row["original_current"]).hex()
        require(row[BIT_FLAG] == str(actual_original_bits), f"Recorded original bit agreement differs for {key}")
        for raw_col, target_col, prefix in (("current_before","published_opening","before"),
                                            ("current_after","published_revised","after"),
                                            ("historical_after","published_opening","historical")):
            read, target = Decimal(row[raw_col]), Decimal(row[target_col])
            require(read.is_finite() and target.is_finite(), f"Non-finite value for {key}")
            display = read.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            target_display = target.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            require(row[prefix+"_display_correct"] == str(display == target_display)
                    and row[prefix+"_tolerance_correct"] == str(abs(read-target) <= tolerance),
                    f"Recorded correctness differs from the numerical reading for {key}")
            if prefix != "historical":
                require(Decimal(row[prefix+"_display"]) == display, f"Incorrect display value for {key}")
        for column, value in reference.items():
            if column in RAW:
                a, b = Decimal(row[column]), Decimal(value)
                require(a.is_finite() and b.is_finite() and abs(a-b) <= tolerance,
                        f"Raw numerical mismatch for {key} in {column}")
            elif column == BIT_FLAG:
                require(row[column] in {"True", "False"}, f"Invalid bit-agreement flag for {key}")
                bit_changes += row[column] != value
            else:
                require(row[column] == value, f"Mismatch for {key} in {column}")
    for summary, rows in ((actual, actual_fields), (expected, expected_fields)):
        for method, counts in summary["correct_counts"].items():
            observed = sum(row[BIT_FLAG] == "True" for (reader, _), row in rows.items() if reader == method)
            require(counts.pop(BIT_FLAG) == observed, f"Inconsistent bit-agreement count for {method}")
    require(actual == expected, "Summary data or scientific decisions differ")
    for method, stage in CHECKPOINTS:
        name = f"checkpoints/{method}-{stage}.json"
        for base, rows in ((actual_dir, actual_fields), (expected_dir, expected_fields)):
            trace = json.loads((base/name).read_bytes(), parse_float=Decimal, parse_int=Decimal)
            corresponding = {code:Decimal(row["current_"+stage]) for (m, code), row in rows.items() if m == method}
            require(trace == corresponding, f"Raw checkpoint differs from the field table: {name}")
    return {"verified_field_records":len(actual_fields), "scientific_agreement":True,
            "changed_bit_agreement_indicators":bit_changes,
            "byte_identical":{n:(actual_dir/n).read_bytes() == (expected_dir/n).read_bytes() for n in FILES}}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out", type=Path, required=True, help="New output directory, or existing when comparing")
    args.add_argument("--archive", type=Path, default=ARCHIVE, help="Original ReAM-replication.zip")
    args.add_argument("--compare-only", action="store_true", help="Check an existing output directory")
    args.add_argument("--exact", action="store_true", help="Also require all eight recorded output files byte-identical")
    options = args.parse_args()
    out = options.out.resolve()
    if not options.compare_only:
        require(not out.exists(), "Choose a new output directory")
        with tempfile.TemporaryDirectory() as directory:
            extract = Path(directory)
            unpack(options.archive, extract)
            subprocess.run([sys.executable, "-I", "-B", str(HERE/"run.py"),
                            "--root", str(extract), "--out", str(out)], check=True)
    report = compare(out, HERE/"recorded")
    print(json.dumps(report, sort_keys=True, indent=2))
    if options.exact:
        require(all(report["byte_identical"].values()), "Scientific comparison passed; raw output bytes differ")


if __name__ == "__main__":
    main()
