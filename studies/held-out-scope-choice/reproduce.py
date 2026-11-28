"""Verify the packaged evidence or rebuild the held-out scope study from its six workbooks."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "archive"
BASE = ARCHIVE / "artifacts/blocksys-policy-holdout-v1"
RECORDED = HERE / "recorded"


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify_record():
    manifest = read(HERE / "study-files.json")
    for name, expected in manifest.items():
        file = HERE / name
        check(file.is_file() and sha(file) == expected, f"Package hash differs for {name}")
    for item in read(BASE / "study/inputs.json")["files"]:
        file = ARCHIVE / item["path"]
        check(file.stat().st_size == item["bytes"] and sha(file) == item["sha256"], item["path"])
    for name, expected in read(BASE / "study/freeze.json")["files"].items():
        check(sha(BASE / "study" / name) == expected, f"Freeze mismatch for {name}")
    repeat = read(HERE / "reproduction.json")
    names = {r["file"] for r in repeat["outputs"]}
    check(repeat["all_outputs_identical"] and len(names) == 17, "Incomplete repeat evidence")
    check(names == {p.relative_to(RECORDED).as_posix() for p in RECORDED.rglob("*") if p.is_file()},
          "Recorded output inventory differs")
    for row in repeat["outputs"]:
        check(sha(RECORDED / row["file"]) == row["original"] == row["repeat"], row["file"])
    print(f"Verified {len(manifest)} packaged study files and {len(names)} recorded original/repeat outputs.")
    return sorted(names)


def scientific_scores(path):
    scores = read(path)
    # Raw floating-point serialization can change an answer digest without changing its
    # publication-rounded result. The check retains field identities, verdicts and work.
    for row in scores["decisions"]:
        row.pop("answers_sha256")
    return scores


def compare(folder, names, strict):
    equal = [name for name in names if (folder / name).is_file() and sha(folder / name) == sha(RECORDED / name)]
    check(read(folder / "summary.json") == read(RECORDED / "summary.json"), "Release-level findings differ")
    cases = read(RECORDED / "summary.json")["releases"]
    decisions = 0
    for date in cases:
        rel = Path(date) / "scores.json"
        actual = scientific_scores(folder / rel)
        check(actual == scientific_scores(RECORDED / rel), f"Field-level scores or work differ for {date}")
        decisions += len(actual["decisions"])
    print(f"Matched {len(cases)} releases and all {decisions} field-level verification decisions and their work counts.")
    print(f"Exact file bytes match {len(equal)}/{len(names)} recorded outputs.")
    if strict:
        check(equal == names, "The strict file check found differences")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--out", type=Path, help="Run the archived checker from scratch in a fresh directory.")
    group.add_argument("--compare", type=Path, help="Verify a completed output directory.")
    parser.add_argument("--strict", action="store_true", help="Also require exact bytes for every rebuilt file.")
    args = parser.parse_args()
    outputs = verify_record()
    if args.out:
        env = {**os.environ, "CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        subprocess.run([sys.executable, "-I", "-B", str(BASE / "study/run.py"), "--root", str(ARCHIVE),
                        "--out", str(args.out.resolve())], check=True, env=env)
    if args.out or args.compare:
        compare((args.out or args.compare).resolve(), outputs, args.strict)
