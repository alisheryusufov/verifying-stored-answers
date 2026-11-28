"""Post-commit scoring from publisher balances and an independent itemized cost audit."""

from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rounded_ticks(value, precision):
    number = Decimal.from_float(value) if isinstance(value, float) else Decimal(value)
    return int((number / precision).to_integral_value(rounding=ROUND_HALF_UP))


def check_cost(row, checked, answers, all_years, affected, edits):
    full = row["scope"] == "full"
    years = len(all_years if full else affected)
    quarters = 4 * years
    fields = quarters + years if full else len(edits) + years
    require(len(checked) == fields == row["requested"], "Checked inventory and workload disagree")
    width = {None: 0, "ream": 128, "exact_bank": 8}[row["replay_backend"]]
    expected = {
        # Targeting reads both versions of two int64 operands for all four quarters per year.
        "discovery_bytes": 0 if full else 128 * len(all_years),
        # Checking a year brings all four of its quarter dependencies into the reference.
        "source_bytes": 16 * quarters,
        # Replay decodes two operands per quarter, four balances per year, then each requested answer.
        "state_bytes": width * (2 * quarters + 4 * years + fields),
        "answer_bytes": 8 * sum(answers.get(field) is not None for field in checked),
        "state_write_bytes": width * (3 * quarters + years),
    }
    expected["total_bytes"] = sum(expected[k] for k in ("discovery_bytes", "source_bytes", "state_bytes", "answer_bytes"))
    for key, value in expected.items():
        require(row[key] == value, f"Instrumented {key} differs from structural prediction on {row['policy']}/{row['reference']}/{row['scope']}")


def score(locked_path, publisher_dict, forecast):
    locked = json.loads(Path(locked_path).read_bytes())
    prediction = locked["predictions"]
    episode = prediction["episode"]
    require(publisher_dict["id"] == episode, "Publisher and candidate episode identities differ")
    require(set(forecast) == {"integer", "dependency_replay"} and set(forecast.values()) <= {"targeted", "full"},
            "Invalid frozen forecast keys or scope")
    precision = Decimal(prediction["precision"])
    inventory = {role: [f"{role}/{key}" for r, key in prediction["inventory"] if r == role]
                 for role in ("original", "current")}
    promised = set(inventory["original"] + inventory["current"])
    require(len(promised) == len(prediction["inventory"]), "Duplicate or invalid candidate inventory")
    current = set(inventory["current"])
    all_years = {field for field in current if field.endswith("-annual")}
    current_quarters = {f"{year[:-7]}-Q{i}" for year in all_years for i in range(1, 5)}
    require(current == all_years | current_quarters and
            set(inventory["original"]) == {f"original/{x.split('/', 1)[1]}" for x in current},
            "Promised editions or quarterly calendar differ")
    edits = {f"current/{key}" for key in prediction["edited"]}
    require(edits <= current_quarters, "Edited quarter outside the current inventory")
    affected = {field.rsplit("-Q", 1)[0] + "-annual" for field in edits}
    scope_sets = {"full": current, "targeted": edits | affected}
    published, explicitly_missing = {}, set()
    for role, version in (("original", "old"), ("current", "new")):
        published.update({f"{role}/{key}": v for key, v in publisher_dict[version].items() if v is not None})
        explicitly_missing.update(f"{role}/{key}" for key in publisher_dict.get("missing", {}).get(version, []))
    require(not explicitly_missing.intersection(published), "Publisher marks a known balance missing")
    require(all(type(value) is int for value in published.values()), "Publisher targets must be integer ticks")
    unexpected = set(published) - promised
    truth, rows, candidates = {}, [], {}
    for candidate in prediction["candidates"]:
        policy = candidate["policy"]
        require(policy not in candidates, "Duplicate repair policy")
        candidates[policy] = candidate
        answers = candidate["answers"]
        wire = json.dumps(answers, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        require(hashlib.sha256(wire).hexdigest() == candidate["answers_sha256"], "Candidate hash changed")
        require(set(answers) == promised, "Candidate fields differ from promised inventory")
        missing = {field for field in promised if field not in published or answers[field] is None}
        assessed = promised - missing
        wrong = {field for field in assessed if rounded_ticks(answers[field], precision) != published[field]}
        truth[policy] = {"wrong": sorted(wrong), "wrong_current": sorted(wrong & current),
                         "wrong_original": sorted(wrong - current), "missing": sorted(missing),
                         "scored": len(assessed), "unpromised_publisher": sorted(unexpected | (explicitly_missing - promised))}
    expected_policies = {"quarter_only", "graph_selective", "full_rebuild", "exact_incremental"}
    require(set(candidates) == expected_policies, "Repair policy set differs from registration")
    seen = set()
    for record in locked["decisions"]:
        policy, reference, scope = record["policy"], record["reference"], record["scope"]
        ident = (policy, reference, scope)
        require(ident not in seen, "Repeated checker decision")
        seen.add(ident)
        candidate, result = candidates[policy], truth[policy]
        expected_backend = None if reference == "integer" else ("exact_bank" if candidate["seed"] is None else "ream")
        require(record["replay_backend"] == expected_backend and record["seed"] == candidate["seed"]
                and record["answers_sha256"] == candidate["answers_sha256"], "Mismatched checker or committed store")
        checked, flags, unavailable = (set(record[key]) for key in ("checked", "flagged", "missing"))
        require(checked == scope_sets[scope] and len(checked) == len(record["checked"])
                and flags | unavailable <= checked and not flags.intersection(unavailable),
                "Checked fields, flags or abstentions disagree with declared scope")
        check_cost(record, checked, candidate["answers"], all_years, affected, edits)
        disposition = "reject" if flags else "abstain" if unavailable or not checked else "accept"
        require(record["decision"] == disposition, "Stored decision disagrees with stored flags")
        wrong, missing = set(result["wrong"]), set(result["missing"])
        coverage_complete = not missing and not result["unpromised_publisher"]
        exact = coverage_complete and not unavailable and flags == wrong
        truth_decision = "reject" if wrong else "accept" if coverage_complete else None
        rows.append({**record, "caught": sorted(wrong & flags), "missed": sorted(wrong - flags),
                     "false_flags": sorted(flags - wrong - missing), "unassessed_flags": sorted(flags & missing),
                     "coverage_complete": coverage_complete, "exact_set": exact,
                     "correct_verdict": disposition == truth_decision if truth_decision else None})
    require(seen == {(p, r, s) for p in expected_policies for r in forecast for s in scope_sets},
            "Expected paired checks for every repair and reference")
    primary = {}
    for reference, predicted in forecast.items():
        options = {r["scope"]: r for r in rows if r["policy"] == "quarter_only" and r["reference"] == reference}
        require(options["full"]["seed"] == 11, "Primary repair must use the frozen seed-11 reader")
        targeted, full = (options[key]["total_bytes"] for key in ("targeted", "full"))
        winner = "tie" if targeted == full else "targeted" if targeted < full else "full"
        chosen = options[predicted]
        other = options["full" if predicted == "targeted" else "targeted"]
        exact, verdict = chosen["exact_set"], chosen["correct_verdict"]
        primary[reference] = {"predicted": predicted, "measured_cheaper": winner,
                              "targeted_bytes": targeted, "full_bytes": full, "chosen_bytes": chosen["total_bytes"],
                              "other_bytes": other["total_bytes"], "regret_bytes": chosen["total_bytes"] - min(targeted, full),
                              "strictly_cheaper": predicted == winner, "exact_set": exact, "correct_verdict": verdict,
                              "both_editions_exact": exact,
                              "faulty_current": bool(truth["quarter_only"]["wrong_current"])}
    return {"episode": episode, "inventory": inventory, "truth": truth, "decisions": rows, "primary": primary}
