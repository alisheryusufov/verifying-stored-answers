"""Check committed release candidates, then score them in a separate invocation."""
import argparse
from pathlib import Path
import sys
from time import perf_counter_ns

V3 = Path(__file__).resolve().parents[2] / "blocksys-verification-v3" / "experiment"
sys.path.insert(0, str(V3))

from common import Sources, canonical, digest, load, save, ticks, work_record
from oracle import IndependentCalculation, calendar, inventory

SCOPES = ("edited", "edited_years", "exhaustive")
REFERENCES = ("replay", "integer")
POLICIES = ("quarter_only", "graph_selective", "full_rebuild", "exact_incremental")
SIZES = {"ons-2019-us-services": (4, 5, 10), "ons-2017-services": (130, 163, 384)}


def require(test, message):
    if not test:
        raise ValueError(message)


def sha_file(path):
    return digest(path.read_bytes())


def ident(field):
    return "/".join(field)


def make_scopes(source, published_inventory):
    all_years = calendar(source)
    edits = set(source.edited)
    affected = []
    for year, linked in source.aggregates.items():
        require(year in all_years and set(linked) == set(all_years[year]),
                f"Invalid declared calendar edges for {year}")
        if edits.intersection(linked):
            affected.append(year)
    edited = [[ "current", key] for key in source.edited]
    extended = edited + [["current", key] for key in sorted(affected)]
    all_fields = inventory(source)
    require(all_fields == published_inventory, "Candidate and independently enumerated inventory differ")
    scopes = dict(zip(SCOPES, (edited, extended, all_fields), strict=True))
    for name, scope in scopes.items():
        require(len({ident(field) for field in scope}) == len(scope), f"Repeated {name} question")
    require({ident(field) for field in extended} <= {ident(field) for field in all_fields},
            "A requested field is absent from the complete inventory")
    if source.id in SIZES:
        require(tuple(map(len, scopes.values())) == SIZES[source.id], "Previously specified scope size changed")
    return scopes


def reference_values(source, model, method, scope, work):
    if not scope:
        return {}
    if method == "replay":
        from actors import ReleaseBank
        bank = ReleaseBank(source, model)
        bank.initialize(work)
        bank.publish("full_rebuild", work)
        values = {}
        for role, key in scope:
            value = bank.query(role, key, work)
            values[ident((role, key))] = None if value is None else ticks(value, source.precision, round_answer=True)
        return values
    require(method == "integer", "Unknown reference")
    calc = IndependentCalculation(source)
    return {ident((role, key)): calc.expected(role, key, work) for role, key in scope}


def run_check(source, candidate, model, method, scope):
    start = perf_counter_ns()
    construct, compare = work_record(), work_record()
    expected = reference_values(source, model, method, scope, construct)
    reference_ready = perf_counter_ns()
    per_field, mismatches, missing = {}, [], []
    for pos, field in enumerate(scope, 1):
        key = ident(field)
        raw = candidate["answers"].get(key)
        compare["committed_query_slots"] += 1
        compare["committed_answer_bytes"] += 0 if raw is None else 8
        answer = None if raw is None else ticks(raw, source.precision, round_answer=True)
        target = expected[key]
        per_field[key] = [answer, target]
        if answer is None or target is None:
            missing.append(key)
        elif answer != target:
            mismatches.append((key, pos))
    decision = "reject" if mismatches else "abstain" if missing or not scope else "accept"
    finish = perf_counter_ns()
    first = {"field": mismatches[0][0], "position": mismatches[0][1]} if mismatches else None
    fields = {"measured_ticks": per_field, "missing_fields": sorted(missing),
              "flagged_fields": sorted(key for key, _ in mismatches), "decision": decision}
    costs = {"reference": dict(construct), "comparison": dict(compare),
             "total": {key: construct[key] + compare[key] for key in construct}}
    clock = {"reference_ns": reference_ready-start, "comparison_ns": finish-reference_ready,
             "elapsed_ns": finish-start}
    return fields, first, costs, clock


def check(directory, predictions, out, launch):
    from actors import frozen_reader
    require(not any(directory.glob("*/publisher.json")), "Publisher outcomes already exposed")
    out.mkdir(parents=True, exist_ok=True)
    require(not any(out.glob("matched-*")), "A fresh matched output directory is required")
    snapshots = load(predictions)
    names = [r["episode"] for r in snapshots]
    require(names and len(set(names)) == len(names), "Missing or duplicated notice")
    records, times = [], []
    model = frozen_reader()
    for release in snapshots:
        name = release["episode"]
        source = Sources(directory / name / "operands.json", name)
        require(source.sha256 == release["input_sha256"], "Operand snapshot differs")
        start = perf_counter_ns()
        scopes = make_scopes(source, release["inventory"])
        scopes_elapsed = perf_counter_ns()-start
        scope_meta = {scope: {"fields": fields, "sha256": digest(canonical(fields))}
                      for scope, fields in scopes.items()}
        require(tuple(c["policy"] for c in release["candidates"]) == POLICIES, "Incomplete candidate set")
        checks = []
        for c in release["candidates"]:
            require(digest(canonical(c["answers"])) == c["answers_sha256"], "Candidate digest differs")
            require((c["seed"] is None) == (c["policy"] == "exact_incremental"), "Candidate representation differs")
            representation = None if c["seed"] is None else model
            for scope_name, fields in scopes.items():
                for method in REFERENCES:
                    facts, first, work, clock = run_check(source, c, representation, method, fields)
                    rev, rev_first, _, _ = run_check(source, c, representation, method, list(reversed(fields)))
                    require(facts == rev, "A decision or field comparison depends on query order")
                    key = {"episode": name, "policy": c["policy"], "scope": scope_name, "reference": method}
                    checks.append({**key, **facts, "answers_sha256": c["answers_sha256"],
                                   "scope_sha256": scope_meta[scope_name]["sha256"], "first": first,
                                   "reverse_first": rev_first, "reverse_order_verified": True, "work": work})
                    times.append({**key, **clock, "shared_scopes_ns": scopes_elapsed})
        records.append({"episode": name, "operands_sha256": source.sha256, "scopes": scope_meta, "rows": checks})
    prediction_hash = sha_file(predictions)
    save(out / "matched-decisions.json", {"predictions_sha256": prediction_hash, "episodes": records})
    commit = {"predictions_sha256": prediction_hash, "decisions_sha256": sha_file(out / "matched-decisions.json")}
    save(out / "matched-timings.json", {"commit": commit, "launch_id": launch, "rows": times})
    save(out / "matched-commit.json", commit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "score"))
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--launch-id", required=True)
    args = parser.parse_args()
    if args.mode == "check":
        fn = check
    else:
        from matched_score import score
        fn = score
    fn(args.sources, args.predictions, args.out, args.launch_id)


if __name__ == "__main__":
    main()
