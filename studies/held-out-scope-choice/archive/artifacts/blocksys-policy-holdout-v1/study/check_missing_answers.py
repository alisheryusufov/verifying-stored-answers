"""Rescore the recorded panel and exercise missing answers against known and missing targets."""

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score import score


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def read(path):
    return json.loads(path.read_bytes())


def check_archive(recorded, picks):
    counts = [0, 0]
    commitments = read(recorded / "pre-score.json")["commitments"]
    for pick in picks:
        folder = recorded / pick["release"]
        lock = folder / "locked.json"
        check(hashlib.sha256(lock.read_bytes()).hexdigest() == commitments[pick["release"]],
              f"Original lock differs for {pick['release']}")
        forecast = {name: pick[name] for name in ("integer", "dependency_replay")}
        actual = score(lock, read(folder / "publisher.json"), forecast)
        check(actual == read(folder / "scores.json"), f"Recorded scores or work differ for {pick['release']}")
        for candidate in read(lock)["predictions"]["candidates"]:
            answers = candidate["answers"]
            check(len(answers) == 300 and None not in answers.values(), "Archived answers are incomplete")
        counts[0] += len(actual["truth"])
        counts[1] += len(actual["decisions"])
    check(counts == [12, 48], "Unexpected number of recorded candidates or decisions")
    print("All 12 original candidates have 300 answers. All 48 scored decisions and work counts match.")


def remove_answer(lock, field, omit_key):
    candidate = next(c for c in lock["predictions"]["candidates"] if c["policy"] == "quarter_only")
    if omit_key:
        del candidate["answers"][field]
    else:
        candidate["answers"][field] = None
    encoded = json.dumps(candidate["answers"], sort_keys=True, separators=(",", ":"), allow_nan=False)
    candidate["answers_sha256"] = hashlib.sha256(encoded.encode()).hexdigest()
    for row in lock["decisions"]:
        if row["policy"] != candidate["policy"]:
            continue
        row["answers_sha256"] = candidate["answers_sha256"]
        if field in row["checked"]:
            # This clean March 2024 service now returns no payload on one requested field.
            row["missing"] = [field]
            row["decision"] = "abstain"
            row["answer_bytes"] -= 8
            row["total_bytes"] -= 8
            row["comparison_work"]["committed_answer_bytes"] -= 8


def check_missing_cases(recorded, pick):
    folder = recorded / pick["release"]
    original = read(folder / "locked.json")
    targets = read(folder / "publisher.json")
    forecast = {name: pick[name] for name in ("integer", "dependency_replay")}
    key = "CP-L86I-2018-Q1"
    with TemporaryDirectory() as temp:
        locked_path = Path(temp) / "locked.json"
        for edition, version in (("original", "old"), ("current", "new")):
            field = f"{edition}/{key}"
            check(targets[version][key] == -20_535, "Fixture requires a known publisher value")
            for omit_key in (False, True):
                lock = deepcopy(original)
                remove_answer(lock, field, omit_key)
                locked_path.write_text(json.dumps(lock), encoding="utf-8")
                result = score(locked_path, targets, forecast)
                truth = result["truth"]["quarter_only"]
                check(truth["scored"] == 300 and truth["missing"] == [] and truth["wrong"] == [field],
                      f"{field}: missing service answer with known target must be assessed as wrong")
                check(truth[f"wrong_{edition}"] == [field], f"Wrong edition assigned for {field}")
                for row in result["decisions"]:
                    if row["policy"] == "quarter_only":
                        check(row["missed"] == [field] and row["coverage_complete"] and not row["exact_set"],
                              f"Candidate error disappeared from the field audit for {field}")
                unknown = deepcopy(targets)
                if omit_key:
                    del unknown[version][key]
                else:
                    unknown[version][key] = None
                unknown["missing"][version].append(key)
                truth = score(locked_path, unknown, forecast)["truth"]["quarter_only"]
                check(truth["scored"] == 299 and truth["wrong"] == [] and truth["missing"] == [field],
                      f"{field}: absent publisher target must stay unassessed")
                known_answer = score(folder / "locked.json", unknown, forecast)["truth"]["quarter_only"]
                check(known_answer == truth, "An absent publisher target is unassessed for any service answer")
    print("Missing service answer and known target: 300 assessed, 1 wrong. Missing target: 299 assessed, 0 wrong.")
    print("Checked original and current editions, with both JSON null and omitted fields.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recorded", type=Path, help="Directory containing the three releases' recorded output")
    args = parser.parse_args()
    study = Path(__file__).resolve().parent
    picks = read(study / "predictions-before-acquisition.json")
    check_archive(args.recorded, picks)
    check_missing_cases(args.recorded, next(p for p in picks if p["release"] == "2024-03-28"))
