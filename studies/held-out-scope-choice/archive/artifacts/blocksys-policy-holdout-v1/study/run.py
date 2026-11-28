"""Build the blind check records, commit the whole panel, then open the published targets."""

import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import run_pair
from layout import SchemaError, make_layout
from score import score


BASE = Path("artifacts/blocksys-policy-holdout-v1")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, item):
    encoded = (json.dumps(item, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()
    with path.open("xb") as file:
        file.write(encoded)
    return digest(path)


def run(root, out):
    base = root / BASE
    study = base / "study"
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Expected empty output directory")
    for name, expected in read(study / "freeze.json")["files"].items():
        if digest(study / name) != expected:
            raise ValueError("Pre-acquisition freeze differs: " + name)
    picks = read(study / "predictions-before-acquisition.json")
    selection = read(base / "selection.json")
    cases = [(p["release"], p["old"], p["new"]) for p in picks]
    recorded = [(r["date"], r["old_version"], r["new_version"]) for r in selection["frame"]
                if r["disposition"] == "selected"]
    if cases != recorded:
        raise ValueError("The frozen case list and the catalogue census differ")
    sources = read(base / "sources.json")
    if sources["selection_sha256"] != digest(base / "selection.json"):
        raise ValueError("Acquired sources belong to another selection")
    extract_path = root / "artifacts/blocksys-matched-v4/fresh/catalogue_extract.py"
    extract = runpy.run_path(str(extract_path))["extract_cells"]
    dispositions = {}
    locks = {}
    for pick in picks:
        date = pick["release"]
        case = out / date
        case.mkdir()
        absent = [str(pick[k]) for k in ("old", "new") if str(pick[k]) not in sources["editions"]]
        if absent:
            dispositions[date] = {"status": "source unavailable", "editions": absent}
            continue
        try:
            layout = make_layout(base / "raw", sources["editions"], pick)
        except SchemaError as error:
            dispositions[date] = {"status": "incompatible labels", "reason": str(error)}
            continue
        save(case / "layout.json", layout)
        operands = extract(layout, date, base / "raw", "operands")
        save(case / "operands.json", operands)
        if operands["exclusions"] or operands["incomplete_years"]:
            dispositions[date] = {"status": "incomplete operands", "missing": operands["exclusions"],
                                  "incomplete_years": operands["incomplete_years"]}
            continue
        locks[date] = save(case / "locked.json", run_pair(root, case / "operands.json", date))
        dispositions[date] = {"status": "executed", "years": layout["notices"][date]["windows"]["CP"],
                              "series_years": len(operands["aggregates"]), "edited_quarters": len(operands["edited"])}
    save(out / "pre-score.json", {"commitments": locks, "dispositions": dispositions})

    # Scoring reopens only the committed records after every eligible release has finished checking.
    summary = []
    for pick in picks:
        date = pick["release"]
        if date not in locks:
            continue
        case = out / date
        if digest(case / "locked.json") != read(out / "pre-score.json")["commitments"][date]:
            raise ValueError("Committed checks changed before scoring")
        targets = extract(read(case / "layout.json"), date, base / "raw", "publisher")
        save(case / "publisher.json", targets)
        forecast = {m: pick[m] for m in ("integer", "dependency_replay")}
        scored = score(case / "locked.json", targets, forecast)
        save(case / "scores.json", scored)
        truth = scored["truth"]["quarter_only"]
        current = set(scored["inventory"]["current"])
        for method, choice in forecast.items():
            row = next(r for r in scored["decisions"] if r["policy"] == "quarter_only"
                       and r["reference"] == method and r["scope"] == choice)
            actual = scored["primary"][method]
            valid_current = (not current.intersection(truth["missing"]) and not row["missing"]
                             and not truth["unpromised_publisher"]
                             and set(row["flagged"]) == set(truth["wrong_current"]))
            summary.append({"release": date, "reference": method, **actual,
                            "scope": choice, "current_fields": len(current), "checked": row["requested"],
                            "wrong_current": len(truth["wrong_current"]), "wrong_original": len(truth["wrong_original"]),
                            "caught_current": len(current.intersection(row["caught"])),
                            "missed_current": len(current.intersection(row["missed"])),
                            "false_flags": len(row["false_flags"]), "verdict": row["decision"],
                            "strict_faulty_current_success": bool(truth["wrong_current"] and valid_current
                                                                  and actual["strictly_cheaper"]),
                            "saved_vs_full": actual["full_bytes"] - actual["chosen_bytes"]})
    save(out / "summary.json", {"releases": dispositions, "primary": summary})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    run(args.root.resolve(), args.out.resolve())
