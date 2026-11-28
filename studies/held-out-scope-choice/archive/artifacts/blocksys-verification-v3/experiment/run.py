"""Commit releases and checker decisions, or score them using withheld publications."""
import argparse
from pathlib import Path
from time import perf_counter_ns

from common import Sources, canonical, digest, load, save, ticks, work_record
from oracle import IndependentCalculation, inventory

CHECKERS = ("edited_only", "full_agreement", "independent_source")


def query_id(role, key):
    return f"{role}/{key}"


def make_candidates(sources, model, timings):
    from actors import METHODS, ReleaseBank, SEED
    query_set = inventory(sources)
    rows = []
    for policy in METHODS:
        bank = ReleaseBank(sources, None if policy == "exact_incremental" else model)
        initial_work, repair_work, export_work = work_record(), work_record(), work_record()
        bank.initialize(initial_work)
        start = perf_counter_ns()
        rebuilt = bank.publish(policy, repair_work)
        timings.append({"episode": sources.id, "policy": policy, "operation": "repair",
                        "ns": perf_counter_ns() - start})
        answers = {query_id(role, key): bank.query(role, key, export_work) for role, key in query_set}
        rows.append({"policy": policy, "seed": None if policy == "exact_incremental" else SEED,
                     "rebuilt": rebuilt, "answers": answers, "answers_sha256": digest(canonical(answers)),
                     "initial_work": initial_work, "repair_work": repair_work, "export_work": export_work})
    return {"episode": sources.id, "input_sha256": sources.sha256, "unit": sources.unit,
            "precision": str(sources.precision), "edited": list(sources.edited),
            "protected": list(sources.protected), "inventory": query_set, "candidates": rows}


def check(sources, candidate, checker, model, query_set):
    from actors import ReleaseBank
    work = work_record()
    start = perf_counter_ns()
    oracle, reference = None, None
    if checker == "full_agreement":
        reference = ReleaseBank(sources, model)
        reference.initialize(work)
        reference.publish("full_rebuild", work)
    elif checker == "independent_source":
        oracle = IndependentCalculation(sources)
    scope = query_set[:len(sources.edited)] if checker == "edited_only" else query_set
    steps, rejected, missing = [], False, False
    for role, key in scope:
        field = query_id(role, key)
        raw = candidate["answers"].get(field)
        work["committed_query_slots"] += 1
        work["committed_answer_bytes"] += 0 if raw is None else 8
        if checker == "full_agreement":
            projected = reference.query(role, key, work)
            expected = None if projected is None else ticks(projected, sources.precision, round_answer=True)
        elif checker == "independent_source":
            expected = oracle.expected(role, key, work)
        else:
            first, second = sources.pair("new", key, work)
            expected = first - second
        answer = None if raw is None else ticks(raw, sources.precision, round_answer=True)
        absent = answer is None or expected is None
        missing = missing or absent
        disagrees = not absent and expected != answer
        rejected = rejected or disagrees
        steps.append({"field": field, "expected_ticks": expected, "actual_ticks": answer,
                      "mismatch": disagrees, "missing": absent,
                      "disposition": "reject" if rejected else "abstain" if missing else "accept"})
    elapsed = perf_counter_ns() - start
    return {"policy": candidate["policy"], "checker": checker, "answers_sha256": candidate["answers_sha256"],
            "decision": steps[-1]["disposition"] if steps else "abstain", "work": work, "steps": steps}, elapsed


def predict(directory, episodes, out):
    from actors import frozen_reader
    out.mkdir(parents=True, exist_ok=True)
    if any((out / name).exists() for name in ("predictions.json", "decisions.json", "timings.json",
                                               "commit.json", "score.json")):
        raise FileExistsError("Fresh result directory required")
    model = frozen_reader()
    sources = {name: Sources(directory / name / "operands.json", name) for name in episodes}
    timings = []
    save(out / "predictions.json", [make_candidates(sources[name], model, timings) for name in episodes])
    # All checkers read the identical committed output for each policy.
    predictions_hash = digest((out / "predictions.json").read_bytes())
    all_checks = []
    for release in load(out / "predictions.json"):
        source = sources[release["episode"]]
        decisions = []
        for candidate in release["candidates"]:
            if digest(canonical(candidate["answers"])) != candidate["answers_sha256"]:
                raise ValueError("Committed answer identity changed")
            for name in CHECKERS:
                row, elapsed = check(source, candidate, name, None if candidate["seed"] is None else model,
                                     release["inventory"])
                decisions.append(row)
                timings.append({"episode": source.id, "policy": candidate["policy"],
                                "operation": name, "ns": elapsed})
        all_checks.append({"episode": source.id, "rows": decisions})
    save(out / "decisions.json", {"predictions_sha256": predictions_hash, "episodes": all_checks})
    save(out / "timings.json", timings)
    save(out / "commit.json", {"predictions_sha256": predictions_hash,
                               "decisions_sha256": digest((out / "decisions.json").read_bytes())})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("predict", "score"))
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--episodes", nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if len(set(args.episodes)) != len(args.episodes):
        raise ValueError("Duplicate episode")
    if args.mode == "predict":
        predict(args.sources, args.episodes, args.out)
    else:
        from score import score
        score(args.sources, args.episodes, args.out)
