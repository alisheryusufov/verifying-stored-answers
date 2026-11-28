"""Run the archived repair actors and two metered checks on the same committed answers."""

from functools import lru_cache
import json
from pathlib import Path
import runpy
import sys


@lru_cache(maxsize=1)
def _components(root):
    archive = root / "artifacts"
    v3 = archive / "blocksys-verification-v3" / "experiment"
    v4 = archive / "blocksys-matched-v4" / "experiment"
    sys.path[:0] = [str(v3), str(v4)]
    from actors import frozen_reader
    from common import Sources, canonical, digest, work_record

    candidates = runpy.run_path(str(v3 / "run.py"))["make_candidates"]
    replay = runpy.run_path(str(archive / "blocksys-validation-v5" / "replay" / "run.py"))
    return Sources, canonical, digest, work_record, candidates, replay, frozen_reader()


def run_pair(root, operands_path, episode):
    """Use complete quarterly operand pairs only. Publisher values enter the later scorer."""
    source_type, canonical, digest, work_record, candidates, replay, model = _components(Path(root).resolve())
    path = Path(operands_path)
    raw = json.loads(path.read_bytes())
    if raw.get("exclusions") or raw.get("incomplete_years"):
        raise ValueError("Incomplete quarterly operands: classify this episode separately")
    source = source_type(path, episode)
    linked = [q for quarters in source.aggregates.values() for q in quarters]
    if sorted(linked) != sorted(source.qkeys) or any(len(q) != 4 for q in source.aggregates.values()):
        raise ValueError("Expected exactly four unique quarters per complete series-year")

    # Serialize and reopen each candidate's served values before constructing any reference.
    predictions = json.loads(canonical(candidates(source, model, [])))
    for candidate in predictions["candidates"]:
        if digest(canonical(candidate["answers"])) != candidate["answers_sha256"]:
            raise ValueError("Candidate changed across serialization")

    # Discover changed source inputs independently of the repair actor's edit list.
    # Each pair() call increments the recorded reads by its physical int64 payload width.
    discovery = work_record()
    edited = []
    for quarter in source.qkeys:
        before = source.pair("old", quarter, discovery)
        after = source.pair("new", quarter, discovery)
        if before != after:
            edited.append(quarter)
    if tuple(edited) != source.edited:
        raise ValueError("Discovered and archived edits differ")
    old_scopes = replay["fields_for"](source, predictions)
    scopes = {"targeted": old_scopes["edited_years"], "full": old_scopes["all_current"]}
    decisions = []
    expected = {}
    for scope_name, scope in scopes.items():
        checked = ["/".join(field) for field in scope]
        discovery_bytes = discovery["source_bytes_read"] if scope_name == "targeted" else 0
        for method, backend, representation in (
            ("integer", None, None),
            ("dependency_replay", "ream", model),
            ("dependency_replay", "exact_bank", None),
        ):
            # Each reference() constructs a cold memoized integer calculator or a fresh replay bank.
            values, work, _ = replay["reference"](method, source, representation, scope)
            targets = replay["publication_ticks"](values, source.precision, method)
            expected[f"{scope_name}/{backend or 'integer'}"] = targets
            for candidate in predictions["candidates"]:
                exact = candidate["seed"] is None
                if backend is not None and (backend == "exact_bank") != exact:
                    continue
                decision, compared, _ = replay["compare"](candidate, targets, source.precision)
                source_bytes = work["source_bytes_read"]
                state_bytes = work["state_bytes_read"]
                answer_bytes = compared["committed_answer_bytes"]
                decisions.append({
                    "policy": candidate["policy"], "seed": candidate["seed"],
                    "answers_sha256": candidate["answers_sha256"],
                    "scope": scope_name, "reference": method, "replay_backend": backend,
                    "checked": checked, "requested": len(scope), **decision,
                    "discovery_bytes": discovery_bytes, "source_bytes": source_bytes,
                    "state_bytes": state_bytes, "answer_bytes": answer_bytes,
                    "total_bytes": discovery_bytes + source_bytes + state_bytes + answer_bytes,
                    "state_write_bytes": work["state_bytes_written"],
                    "reference_work": work, "comparison_work": compared,
                })
    return {"predictions": predictions, "scopes": scopes, "decisions": decisions,
            "expected": expected, "discovery": dict(discovery)}
