"""Cold reference construction on the original UK repair candidates."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter_ns


SLICE = Path("artifacts/blocksys-validation-v5/replay")
INDEX = Path("artifacts/blocksys-strong-evidence-v1/editions/inputs.json")
V3 = Path("artifacts/blocksys-verification-v3/experiment")
V4 = Path("artifacts/blocksys-matched-v4/experiment")
ROLES = {"current": "new", "original": "old"}
METHODS = ("full_replay", "edition_replay", "dependency_replay")
SCOPES = ("edited", "edited_years", "all_current_years", "all_current", "exhaustive")


def check(test, reason):
    if not test:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def emit_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def fields_for(source, prediction):
    from matched import make_scopes

    old = make_scopes(source, prediction["inventory"])
    current = [f for f in old["exhaustive"] if f[0] == "current"]
    return {**old, "all_current": current,
            "all_current_years": [f for f in current if f[1] in source.aggregates]}


def reference(method, source, model, scope):
    from actors import ReleaseBank
    from common import work_record
    from oracle import IndependentCalculation

    work = work_record()
    start = perf_counter_ns()
    answers = {}
    if scope and method == "integer":
        calculator = IndependentCalculation(source)
        answers = {"/".join(f): calculator.expected(*f, work) for f in scope}
    elif scope:
        bank = ReleaseBank(source, model)
        if method == "full_replay":
            bank.initialize(work)
            bank.publish("full_rebuild", work)
        else:
            wanted = {"current": set(), "original": set()}
            for role, key in scope:
                wanted[role].add(key)
            for role, version in ROLES.items():
                if not wanted[role]:
                    continue
                if method == "edition_replay":
                    store = bank.full(version, work)
                elif method == "dependency_replay":
                    years = {k for k in wanted[role] if k in source.aggregates}
                    quarters = wanted[role] - years
                    for year in years:
                        quarters.update(source.aggregates[year])
                    store = {q: bank.quarter(version, q, work) for q in sorted(quarters)}
                    for year in sorted(years):
                        store[year] = bank.annual(source.aggregates[year], store, work)
                else:
                    raise ValueError(f"Unknown method {method}")
                setattr(bank, role, store)
        answers = {"/".join(f): bank.query(*f, work) for f in scope}
    return answers, dict(work), perf_counter_ns() - start


def publication_ticks(raw, precision, method):
    from common import ticks

    if method == "integer":
        return raw
    return {field: None if v is None else ticks(v, precision, round_answer=True)
            for field, v in raw.items()}


def compare(candidate, expected, precision):
    from common import ticks, work_record

    start = perf_counter_ns()
    flags, missing, work = [], [], work_record()
    for field, target in expected.items():
        actual = candidate["answers"].get(field)
        work["committed_query_slots"] += 1
        if actual is not None:
            work["committed_answer_bytes"] += 8
        if actual is None or target is None:
            missing.append(field)
        elif ticks(actual, precision, round_answer=True) != target:
            flags.append(field)
    verdict = "reject" if flags else "abstain" if missing or not expected else "accept"
    return {"decision": verdict, "flagged": sorted(flags), "missing": sorted(missing)}, dict(work), perf_counter_ns()-start


def fixture(path, model):
    from common import Sources

    source = Sources(path, "fixture")
    scope = [["current", "2019-annual"], ["current", "2019-Q1"],
             ["original", "2019-Q2"], ["current", "2020-Q4"]]
    expected = [41, 13, 10, 30]
    for backend in (model, None):
        full, full_work, _ = reference("full_replay", source, backend, scope)
        limited, work, _ = reference("dependency_replay", source, backend, scope)
        check(full == limited, "Fixture raw reference mismatch")
        check(list(publication_ticks(limited, source.precision, "dependency_replay").values()) == expected,
              "Fixture edition or annual arithmetic mismatch")
        check((work["quarter_records_written"], work["annual_records_written"]) == (6, 1)
              and (full_work["quarter_records_written"], full_work["annual_records_written"]) == (16, 4),
              "Fixture dependency accounting mismatch")
        for method in (*METHODS, "integer"):
            empty, empty_work, _ = reference(method, source, backend, [])
            check(not empty and not any(empty_work.values()), "Nonempty work for empty fixture")


def prepare_episode(root, item):
    from common import Sources, canonical, digest as hash_bytes, load

    def pinned_path(key):
        record = item["files"][key]
        path = root / record["path"]
        check(path.stat().st_size == record["bytes"] and digest(path) == record["sha256"], f"Input mismatch: {key}")
        return path

    name = item["episode"]
    source = Sources(pinned_path("operands"), name)
    release, = load(pinned_path("predictions"))
    check(release["episode"] == name and source.sha256 == release["input_sha256"], "Prediction source mismatch")
    for c in release["candidates"]:
        check(c["answers_sha256"] == hash_bytes(canonical(c["answers"])), "Candidate digest mismatch")
    return source, release, pinned_path


def measure(root, inventory, model, destination):
    from common import save

    decisions, measures, clocks, reference_fields = [], [], [], {}
    for episode_no, item in enumerate(inventory):
        source, release, _ = prepare_episode(root, item)
        scopes = fields_for(source, release)
        episode_data = reference_fields[source.id] = {}
        for scope_no, scope_name in enumerate(SCOPES):
            scope = scopes[scope_name]
            fields = ["/".join(f) for f in scope]
            raw, targets, reference_times = {}, {}, {}
            jobs = [(backend, method) for backend in ("ream", "exact_bank") for method in METHODS]
            jobs.append(("integer", "integer"))
            rotation = (episode_no * len(SCOPES) + scope_no) % len(jobs)
            for backend, method in jobs[rotation:] + jobs[:rotation]:
                values, work, time_ns = reference(method, source, model if backend == "ream" else None, scope)
                start = perf_counter_ns()
                target = publication_ticks(values, source.precision, method)
                reference_times[backend, method] = time_ns + perf_counter_ns() - start
                raw[backend, method], targets[backend, method] = values, target
                check(list(target) == fields, "Reference request order mismatch")
                measures.append({"notice": source.id, "scope": scope_name, "backend": backend,
                                 "method": method, "questions": len(scope), **work})
            # Each indexed value follows the ordered question list. Raw outputs are
            # retained exactly as Python floats emitted by the original query path.
            episode_data[scope_name] = {"fields": fields, "raw": {
                f"{backend}/{method}": [values[k] for k in fields]
                for (backend, method), values in sorted(raw.items())}}
            for candidate in release["candidates"]:
                backend = "exact_bank" if candidate["seed"] is None else "ream"
                for method in (*METHODS, "integer"):
                    ref_key = ("integer", "integer") if method == "integer" else (backend, method)
                    verdict, work, elapsed = compare(candidate, targets[ref_key], source.precision)
                    key = {"notice": source.id, "policy": candidate["policy"], "scope": scope_name,
                           "backend": backend, "method": method}
                    decisions.append({**key, **verdict, "answers_sha256": candidate["answers_sha256"],
                                      "comparison_work": work})
                    ref_elapsed = reference_times[ref_key]
                    clocks.append({**key, "reference_ns": ref_elapsed, "comparison_ns": elapsed,
                                   "total_ns": ref_elapsed + elapsed})
            print(f"{source.id} {scope_name} complete", flush=True)
    save(destination / "reference-fields.json", reference_fields)
    save(destination / "decisions.json", decisions)
    emit_csv(destination / "work.csv", measures)
    emit_csv(destination / "timings.csv", clocks)
    save(destination / "commit.json", {name: digest(destination / name)
         for name in ("decisions.json", "reference-fields.json", "work.csv")})


def score(root, inventory, destination):
    from common import load, save, ticks

    commitment = load(destination / "commit.json")
    check(all(digest(destination / f) == sha for f, sha in commitment.items()), "Pre-score commitment differs")
    decisions = load(destination / "decisions.json")
    reference_fields = load(destination / "reference-fields.json")
    summaries, agreement, archived = [], [], []
    for item in inventory:
        source, release, pinned_path = prepare_episode(root, item)
        name = source.id
        published = load(pinned_path("publisher"))
        prior = load(pinned_path("references"))
        check(load(pinned_path("matched_commit"))["decisions_sha256"] == item["files"]["references"]["sha256"],
              "Earlier comparison has a different commit")
        prior_episode, = prior["episodes"]
        old_rows = {(r["policy"], r["scope"], r["reference"]): r for r in prior_episode["rows"]}
        wrong = {}
        for c in release["candidates"]:
            wrong[c["policy"]] = set()
            for role, key in release["inventory"]:
                ident = f"{role}/{key}"
                target = published[ROLES[role]][key]
                check(target is not None, "Publisher target unavailable")
                if ticks(c["answers"][ident], source.precision, round_answer=True) != ticks(target, source.precision):
                    wrong[c["policy"]].add(ident)
        for scope, packet in reference_fields[name].items():
            fields, values = packet["fields"], packet["raw"]
            for backend in ("ream", "exact_bank"):
                base = values[f"{backend}/full_replay"]
                for method in METHODS[1:]:
                    alternate = values[f"{backend}/{method}"]
                    different = [f for f, a, b in zip(fields, base, alternate, strict=True)
                                 if (None if a is None else float(a).hex()) != (None if b is None else float(b).hex())]
                    agreement.append({"notice": name, "scope": scope, "backend": backend,
                                      "method": method, "questions": len(fields), "different_fields": different})
        notice_checks = [r for r in decisions if r["notice"] == name]
        full = {(r["scope"], r["policy"]): r for r in notice_checks if r["method"] == "full_replay"}
        for r in notice_checks:
            key = (r["scope"], r["policy"])
            bad, flags = wrong[r["policy"]], set(r["flagged"])
            summaries.append({k: r[k] for k in ("notice", "policy", "scope", "backend", "method", "decision")} |
                             {"total_wrong": len(bad), "wrong_caught": len(bad & flags),
                              "wrong_missed": len(bad - flags), "correct_flagged": len(flags - bad),
                              "missing": len(r["missing"]), "same_flags_as_full": flags == set(full[key]["flagged"]),
                              "same_decision_as_full": r["decision"] == full[key]["decision"]})
            if r["scope"] in ("edited", "edited_years", "exhaustive") and r["method"] in ("full_replay", "integer"):
                baseline = old_rows[r["policy"], r["scope"], "replay" if r["method"] == "full_replay" else "integer"]
                packet = reference_fields[name][r["scope"]]
                series = "integer/integer" if r["method"] == "integer" else f"{r['backend']}/full_replay"
                values = publication_ticks(dict(zip(packet["fields"], packet["raw"][series], strict=True)),
                                           source.precision, r["method"])
                different = [f for f in packet["fields"] if values[f] != baseline["measured_ticks"][f][1]]
                archived.append({"notice": name, "scope": r["scope"], "policy": r["policy"], "method": r["method"],
                                 "different_expected_fields": different,
                                 "same_flags": flags == set(baseline["flagged_fields"]),
                                 "same_verdict": r["decision"] == baseline["decision"]})
    emit_csv(destination / "scores.csv", summaries)
    save(destination / "agreement.json", {"raw_replay": agreement, "overlap_with_original": archived})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    check(not any(args.out.iterdir()), "Choose a fresh output directory")
    sys.path[:0] = [str(root / V3), str(root / V4)]
    from actors import frozen_reader

    model = frozen_reader()
    fixture(root / SLICE / "fixture.json", model)
    inventory = json.loads((root / INDEX).read_bytes())["episodes"]
    check(len(inventory) == 4, "Unexpected archive episode count")
    measure(root, inventory, model, args.out)
    score(root, inventory, args.out)


if __name__ == "__main__":
    main()
