"""Compare an original occupational rerun with the published decisions and field scores."""
import argparse
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile


ARCHIVE = Path(__file__).resolve().parents[2] / "ReAM-replication.zip"
ARCHIVE_SHA = "c19c2c742e8606f6dfc2918291918fdafc70f35bf759877cbc7f381bb6af3b2f"
TOL = Decimal("1e-9")
TICK = Decimal("0.1")


def index(rows, keys):
    result = {}
    for row in rows:
        key = tuple(row[k] for k in keys)
        if key in result:
            raise ValueError(f"Duplicate result identity {key}")
        result[key] = row
    return result


def agree_decision(first, second):
    # Lists in these records contain field identities. Their order has no bearing on a verdict.
    def normalized(record):
        return json.dumps({k: sorted(v) if isinstance(v, list) else v for k, v in record.items()},
                          sort_keys=True)
    return normalized(first) == normalized(second)


def compare(out):
    if sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Baseline archive does not match the published original")
    with ZipFile(ARCHIVE) as z:
        expected = json.loads(z.read("expected.json"))["transfer"]
        baseline = json.loads(z.read("recorded/transfer/scores.json"))
        original_checks = json.loads(z.read("recorded/transfer/decisions.json"))
    identical = []
    different = []
    missing = []
    for name, record in sorted(expected.items()):
        path = out / name
        if not path.is_file():
            missing.append(name)
            continue
        data = path.read_bytes()
        matches = len(data) == record["bytes"] and sha256(data).hexdigest() == record["sha256"]
        (identical if matches else different).append(name)
    actual = json.loads((out / "scores.json").read_bytes())
    candidates = json.loads((out / "candidates.json").read_bytes())
    checks = json.loads((out / "decisions.json").read_bytes())
    if index(baseline["official_rows"], ("id",)) != index(actual["official_rows"], ("id",)):
        raise ValueError("Publisher row, occupation, or edition value differs")

    keys = ("candidate", "scope", "reference")
    base_verdicts, verdicts = (index(s["decisions"], keys) for s in (baseline, actual))
    base_checks, recent_checks = (index(rows, keys) for rows in (original_checks, checks))
    if base_verdicts.keys() != verdicts.keys() or base_checks.keys() != recent_checks.keys():
        raise ValueError("Decision identities differ")
    bad_verdicts = [k for k in sorted(base_verdicts)
                    if not (agree_decision(base_verdicts[k], verdicts[k])
                            and agree_decision(base_checks[k], recent_checks[k]))]
    keys = ("candidate", "field")
    base_fields, fields = (index(s["field_scores"], keys) for s in (baseline, actual))
    candidate_keys = {(c, f) for c, values in candidates.items() for f in values}
    if base_fields.keys() != fields.keys() or candidate_keys != fields.keys():
        raise ValueError("Candidate or field identities differ")
    bad_fields = []
    raw_differences = []
    for key, original in sorted(base_fields.items()):
        row = fields[key]
        candidate = candidates[key[0]][key[1]]
        x = Decimal(str(row["actual"]))
        target = Decimal(row["publisher"])
        if not x.is_finite() or not target.is_finite():
            raise ValueError(f"Nonfinite field value at {key}")
        error = x - target
        displayed = x.quantize(TICK, rounding=ROUND_HALF_UP)
        display_wrong = displayed != target.quantize(TICK, rounding=ROUND_HALF_UP)
        if (x != Decimal(str(candidate)) or row["publisher"] != original["publisher"]
                or Decimal(row["signed_error"]) != error or row["wrong"] is not (abs(error) > TOL)
                or row["display_wrong"] is not display_wrong or row["wrong"] is not original["wrong"]
                or row["display_wrong"] is not original["display_wrong"]):
            bad_fields.append(key)
        delta = abs(x - Decimal(str(original["actual"])))
        if delta:
            raw_differences.append((key, delta))
    return {"decisions": len(verdicts), "differing_decisions": bad_verdicts,
            "field_classifications": len(fields), "differing_classifications": bad_fields,
            "changed_raw_values": len(raw_differences),
            "max_raw_difference_thousand_jobs": str(max((v for _, v in raw_differences), default=0)),
            "identical_files": identical, "different_files": different, "missing_files": missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="Original study's rebuilt transfer directory")
    parser.add_argument("--exact", action="store_true", help="Also require all 20 recorded file hashes")
    args = parser.parse_args()
    report = compare(args.out)
    print(json.dumps(report, indent=2))
    return int(bool(report["differing_decisions"] or report["differing_classifications"]
                    or report["missing_files"] or (args.exact and report["different_files"])))


if __name__ == "__main__":
    raise SystemExit(main())
