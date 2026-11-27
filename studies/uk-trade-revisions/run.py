"""Route archived service answers, commit checker decisions, then score both editions."""

import argparse
import csv
import hashlib
import json
import os
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


REFERENCES = ("replay", "integer")
ROUTES = {
    "correct": {"current": "current", "original": "original"},
    "revision_inactive": {"current": "original", "original": "original"},
    "history_to_current": {"current": "current", "original": "current"},
}
PREDICTIONS = {
    "ons-2019-us-services": (4, 1),
    "ons-2017-services": (130, 0),
    "ons-2024-breakdown": (3224, 811),
    "ons-2025-breakdown": (1922, 0),
}
POLICY = "graph_selective"


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def write_json(path, value):
    raw = canonical(value) + b"\n"
    with path.open("xb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    return digest(raw)


def read_pinned(root, spec):
    raw = (root / spec["path"]).read_bytes()
    require(len(raw) == spec["bytes"] and digest(raw) == spec["sha256"], "Changed input " + spec["path"])
    return json.loads(raw)


def ticks(value, precision, *, service=False):
    if value is None:
        return None
    raw = Decimal.from_float(value) if service and isinstance(value, float) else Decimal(str(value))
    scaled = raw / precision
    rounded = int(scaled.to_integral_value(rounding=ROUND_HALF_UP))
    require(service or scaled == rounded, "Publisher value not on its declared tick")
    return rounded


def select_one(items, conditions):
    found = [item for item in items if all(item.get(k) == v for k, v in conditions.items())]
    require(len(found) == 1, f"Expected one record for {conditions}")
    return found[0]


def scopes_and_fields(release, block, source):
    scopes = {}
    for key, record in block["scopes"].items():
        fields = record["fields"]
        require(digest(canonical(fields)) == record["sha256"], "Archived question digest changed")
        ids = ["/".join(pair) for pair in fields]
        require(len(ids) == len(set(ids)), "Duplicate question")
        scopes[key] = ids
    inv = scopes["exhaustive"]
    quarter = set(source["periods"])
    annual = set(source["aggregates"])
    require(annual.isdisjoint(quarter), "An ID has two field types")
    require(block["scopes"]["exhaustive"]["fields"] == release["inventory"], "Candidate inventory differs")
    require(set(inv) == {f"{role}/{key}" for role in ROUTES["correct"] for key in quarter | annual},
            "The editions do not share the complete declared inventory")
    edits = set(source["edited"])
    affected = {year for year, members in source["aggregates"].items() if edits.intersection(members)}
    require(set(scopes["edited"]) == {"current/" + key for key in edits}, "Edited scope differs")
    require(set(scopes["edited_years"]) == {"current/" + key for key in edits | affected}, "Extended scope differs")
    current = [field for field in inv if field.startswith("current/")]
    current_years = [field for field in current if field.split("/", 1)[1] in annual]
    return {"edited": scopes["edited"], "edited_years": scopes["edited_years"], "all_current_years": current_years,
            "all_current": current, "both_editions": inv}, sorted(annual)


def reference_answers(block, candidate, service_ticks, method):
    record = select_one(block["rows"], {"policy": POLICY, "scope": "exhaustive", "reference": method})
    require(record["episode"] == block["episode"] and record["answers_sha256"] == candidate["answers_sha256"]
            and record["scope_sha256"] == block["scopes"]["exhaustive"]["sha256"], "Reference binding differs")
    measured = record["measured_ticks"]
    require(set(measured) == set(service_ticks), "Reference inventory differs")
    require(all(len(pair) == 2 and pair[0] == service_ticks[field] for field, pair in measured.items()),
            "Archived reference used a different service answer")
    expected = {field: pair[1] for field, pair in measured.items()}
    require(all(value is None or type(value) is int for value in expected.values()), "Invalid reference tick")
    return expected


def check_fields(answers, expected, questions):
    flagged, missing = [], []
    for field in questions:
        observed, target = answers[field], expected[field]
        if observed is None or target is None:
            missing.append(field)
        elif observed != target:
            flagged.append(field)
    decision = "reject" if flagged else "abstain" if missing or not questions else "accept"
    return {"decision": decision, "flagged": flagged, "missing": missing}


def commit_episode(root, item):
    files = item["files"]
    name = item["episode"]
    old_commit = read_pinned(root, files["matched_commit"])
    require(old_commit["predictions_sha256"] == files["predictions"]["sha256"] and
            old_commit["decisions_sha256"] == files["references"]["sha256"], "Original commitment differs")
    release = select_one(read_pinned(root, files["predictions"]), {"episode": name})
    checks = read_pinned(root, files["references"])
    require(checks["predictions_sha256"] == old_commit["predictions_sha256"], "Reference candidate file differs")
    block = select_one(checks["episodes"], {"episode": name})
    source = read_pinned(root, files["operands"])
    require(source["id"] == name and release["input_sha256"] == block["operands_sha256"] == files["operands"]["sha256"],
            "Original source binding differs")
    candidate = select_one(release["candidates"], {"policy": POLICY, "seed": 11})
    require(digest(canonical(candidate["answers"])) == candidate["answers_sha256"], "Saved answer digest differs")
    precision = Decimal(str(source["precision"]))
    require(precision > 0 and precision == Decimal(str(release["precision"])), "Invalid precision")
    scopes, annual = scopes_and_fields(release, block, source)
    original = {field: ticks(v, precision, service=True) for field, v in candidate["answers"].items()}
    require(set(original) == set(scopes["both_editions"]), "Saved answer inventory differs")
    references = {ref: reference_answers(block, candidate, original, ref) for ref in REFERENCES}
    behaviors = {}
    for behavior, route in ROUTES.items():
        answers = {}
        for field in scopes["both_editions"]:
            requested_edition, key = field.split("/", 1)
            answers[field] = original[route[requested_edition] + "/" + key]
        rows = [{"scope": scope, "reference": ref, **check_fields(answers, references[ref], questions)}
                for scope, questions in scopes.items() for ref in REFERENCES]
        behaviors[behavior] = {"answers": answers, "checks": rows}
    return {"episode": name, "policy": POLICY, "seed": 11, "answers_sha256": candidate["answers_sha256"],
            "source_run": item["source_run"], "precision": str(precision), "annual_ids": annual,
            "scopes": scopes, "reference_ticks": references, "services": behaviors}


def score_episode(root, item, record):
    published = read_pinned(root, item["files"]["publisher"])
    require(published["id"] == record["episode"], "Publisher episode differs")
    precision = Decimal(record["precision"])
    targets = {}
    for field in record["scopes"]["both_editions"]:
        edition, key = field.split("/", 1)
        version = "new" if edition == "current" else "old"
        targets[field] = ticks(published[version].get(key), precision)
    annual = set(record["annual_ids"])
    unknown = {field for field, value in targets.items() if value is None}
    available = set(targets) - unknown
    changed = set()
    for field in record["scopes"]["all_current"]:
        key = field.split("/", 1)[1]
        old = "original/" + key
        if field in available and old in available and targets[field] != targets[old]:
            changed.add(key)
    wrong_results, rows = {}, []
    for behavior, service in record["services"].items():
        wrong = {f for f in available if service["answers"][f] != targets[f]}
        clean = available - wrong
        truth = "wrong" if wrong else "unassessed" if unknown else "clean"
        if behavior == "correct":
            predicted = set()
        else:
            wrong_role = "current" if behavior == "revision_inactive" else "original"
            predicted = {wrong_role + "/" + key for key in changed}
        by_type = Counter()
        for field in wrong:
            edition, key = field.split("/", 1)
            by_type[edition + ("/annual" if key in annual else "/quarter")] += 1
        wrong_results[behavior] = {"truth": truth, "wrong": sorted(wrong), "wrong_by_type_and_edition": dict(by_type),
                                   "unexpected_wrong": sorted(wrong - predicted),
                                   "predicted_wrong_but_absent": sorted(predicted - wrong)}
        for check in service["checks"]:
            queried = set(record["scopes"][check["scope"]])
            flagged = set(check["flagged"])
            rows.append({"episode": record["episode"], "behavior": behavior, "scope": check["scope"],
                         "reference": check["reference"], "decision": check["decision"], "truth": truth,
                         "total_wrong": len(wrong), "inspected": len(queried), "wrong_in_scope": len(wrong & queried),
                         "flagged": len(flagged), "wrong_flagged": len(wrong & flagged),
                         "wrong_missed": len(wrong - flagged), "correct_flagged": len(clean & flagged),
                         "unassessed_flagged": len(unknown & flagged), "unassessed": len(unknown),
                         "unassessed_in_scope": len(unknown & queried), "missing_checked": len(check["missing"]),
                         "false_accept": check["decision"] == "accept" and truth == "wrong",
                         "false_reject": check["decision"] == "reject" and truth == "clean"})
    quarters, years = PREDICTIONS[record["episode"]]
    actual = (len(changed - annual), len(changed & annual))
    return {"episode": record["episode"], "publisher_sha256": item["files"]["publisher"]["sha256"],
            "published_ticks": targets, "unassessed": sorted(unknown), "services": wrong_results,
            "predicted_changed_quarters_years": [quarters, years], "observed_changed_quarters_years": list(actual),
            "edition_difference_prediction_matched": actual == (quarters, years), "rows": rows}


def render_review(episodes):
    lines = ["# Edition-routing results", "",
             "These are post hoc faults introduced at the query path of four saved graph-selective repairs. "
             "Each reference retains the edition in the question. Table entries give both the decision and "
             "the number of wrong fields flagged out of all wrong fields.", "",
             "| Notice | Service behavior | Reference | Edited quarters | Edited + years | Current years | Current | Both editions |",
             "|---|---|---|---|---|---|---|---|"]
    for episode in episodes:
        for behavior in ROUTES:
            for ref in REFERENCES:
                group = [r for r in episode["rows"] if r["behavior"] == behavior and r["reference"] == ref]
                values = [f"{r['decision']} ({r['wrong_flagged']}/{r['total_wrong']})" for r in group]
                lines.append("| " + " | ".join([episode["episode"], behavior, ref, *values]) + " |")
    lines += ["", "For a correct service, 0/0 denotes zero wrong fields available to flag. Field identities "
              "and differences from the advance predictions are preserved in decisions.json and score.json.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    require(not any(args.out.iterdir()), "Output must be new or empty")
    inputs = Path(__file__).with_name("inputs.json").read_bytes()
    manifest = json.loads(inputs)
    require(manifest["schema"] == "ream-version-selection-inputs-v1", "Wrong input schema")
    items = manifest["episodes"]
    require([item["episode"] for item in items] == list(PREDICTIONS), "Unexpected notice roster or ordering")
    decisions = [commit_episode(args.root, item) for item in items]
    decisions_path = args.out / "decisions.json"
    commit = {"schema": "ream-edition-check-commit-v1", "inputs_sha256": digest(inputs),
              "decisions_sha256": write_json(decisions_path, decisions)}
    write_json(args.out / "commit.json", commit)
    sealed = decisions_path.read_bytes()
    require(digest(sealed) == json.loads((args.out / "commit.json").read_bytes())["decisions_sha256"],
            "New decisions changed before scoring")
    episodes = [score_episode(args.root, item, record) for item, record in zip(items, json.loads(sealed), strict=True)]
    write_json(args.out / "score.json", {"commit": commit, "episodes": episodes})
    rows = [row for episode in episodes for row in episode["rows"]]
    require(len(rows) == 120, "Incomplete panel")
    with (args.out / "summary.csv").open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with (args.out / "REVIEW.md").open("x", newline="\n", encoding="utf-8") as handle:
        handle.write(render_review(episodes))


if __name__ == "__main__":
    main()
