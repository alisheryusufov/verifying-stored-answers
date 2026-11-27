"""Build persisted stores, freeze answers and decisions, then score from official cells."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys


def seal(path, value):
    with path.open("x", encoding="ascii", newline="\n") as dst:
        json.dump(value, dst, ensure_ascii=True, sort_keys=True, indent=1, allow_nan=False)
        dst.write("\n")
        dst.flush()
        os.fsync(dst.fileno())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_view(path):
    from openpyxl import load_workbook
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["Occupations"]
        assert (sheet["D2"].value, sheet["D3"].value, sheet["E3"].value) == (
            "2026 Employment", "Original", "Revised")
        read = []
        seen = set()
        for row in sheet.iter_rows(min_row=4, min_col=1, max_col=5):
            title, code, level, old, new = [c.value for c in row]
            if level != "Line item" or not isinstance(code, str) or code.strip() in seen:
                continue
            if not code.strip() or not all(type(v) in (int, float) and math.isfinite(v) for v in (old, new)):
                continue
            seen.add(code.strip())
            read.append(dict(id=code.strip(), title=title, row=row[0].row,
                             opening=float(old), current=float(new)))
            if len(read) == 16:
                break
        if not read:
            raise ValueError("No structurally eligible projection rows")
        return read
    finally:
        workbook.close()


def store_answers(path, method, rows):
    from rtm._standalone_history import AsOf, Observation, Revision
    from stage8_store import open_store
    shard_count = (len(rows) + 7) // 8
    slots = [r["id"] for r in rows] + [f"unobserved-{i}" for i in range(len(rows), 8 * shard_count)]
    layouts = []
    for start in range(0, len(slots), 8):
        group = slots[start:start + 8]
        layouts.append(((group[:2], group[2:4]), (group[4:6], group[6:])))
    kind = "sqlite_exact" if method == "sqlite" else "snapshot_matrix"
    width = 8 if method == "full_rank" else 2
    store = open_store(kind, path, layouts, width, 32 * 1024 * 1024)
    writes = []
    try:
        for i, row in enumerate(rows):
            slot = i % 8
            pos = slot if width == 8 else int(slot % 4 >= 2)
            key = tuple(float(j == pos) for j in range(width))
            code = row["id"]
            event = Observation("original-" + code, code, (1, slot + 1), 1, None,
                                (code,), key, row["opening"])
            published = store.update(i // 8, event, "U")
            writes.append([event.event_id, published.status, published.reason])
        for i, row in enumerate(rows):
            if row["opening"] == row["current"]:
                continue
            code = row["id"]
            event = Revision("revision-" + code, code, (2, i % 8 + 1), 1, "correction",
                             1, None, row["opening"], row["current"])
            published = store.update(i // 8, event, "U")
            writes.append([event.event_id, published.status, published.reason])
        store.reopen()
        routes = {"normal": {}, "current_from_opening": {}, "opening_from_current": {}}
        for i, row in enumerate(rows):
            for mode, values in routes.items():
                for edition in ("current", "opening"):
                    use_opening = mode == "current_from_opening" or (
                        mode == "normal" and edition == "opening")
                    selector = AsOf(1, 1) if use_opening else None
                    returned = store.recall(i // 8, (row["id"],), selector)
                    values[edition + "/" + row["id"]] = returned.value
        return routes, writes
    finally:
        store.close()


def compare(values, reference, scope):
    flagged = []
    missing = []
    for field in scope:
        actual, expected = values[field], reference[field]
        if actual is None or expected is None:
            missing.append(field)
            flagged.append(field)
        elif abs(actual - expected) > 1e-9:
            flagged.append(field)
    status = "incomplete" if not scope or missing else ("reject" if flagged else "accept")
    return {"flagged": flagged, "missing": missing, "queried": len(scope),
            "queried_fields": scope, "status": status, "accept": status == "accept"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    script_dir = root / "artifacts/blocksys-strong-evidence-v1/transfer"
    for lib in (root / "src", root / "artifacts/standalone-allocation-v1", script_dir):
        sys.path.insert(0, str(lib))
    import torch
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    workbook = script_dir / "bls-employment-correction.xlsx"
    if hashlib.sha256(workbook.read_bytes()).hexdigest() != "a754458ce1abfe169d4bb728e69832d7beaae275fc5fc68bea9cf6d8312a9138":
        raise ValueError("Workbook pin changed")
    rows = source_view(workbook)
    methods = ("sqlite", "pooled", "full_rank")
    answers, updates = {}, {}
    for method in methods:
        routed, updates[method] = store_answers(out / ("candidate-" + method), method, rows)
        answers.update({method + "/" + route: values for route, values in routed.items()})
    receipts = {"candidates.json": seal(out / "candidates.json", answers),
                "writes.json": seal(out / "writes.json", updates)}

    # Read the committed candidate values before running either checker.
    answers = json.loads((out / "candidates.json").read_text("ascii"))
    direct_rows = source_view(workbook)
    source = {e + "/" + r["id"]: r[e] for r in direct_rows for e in ("current", "opening")}
    current = ["current/" + r["id"] for r in direct_rows]
    opening = ["opening/" + r["id"] for r in direct_rows]
    scopes = {"changed_current": ["current/" + r["id"] for r in direct_rows if r["current"] != r["opening"]],
              "current": current, "opening": opening, "both": current + opening}
    decisions, replays = [], {}
    for method in methods:
        reproduction, _ = store_answers(out / ("replay-" + method), method, direct_rows)
        replays[method] = reproduction["normal"]
        for name, values in answers.items():
            if name.split("/")[0] != method:
                continue
            for ref_id, ref in (("replay", replays[method]), ("direct", source)):
                for scope_id, scope in scopes.items():
                    decisions.append({"candidate": name, "reference": ref_id, "scope": scope_id,
                                      **compare(values, ref, scope)})
    receipts["references.json"] = seal(out / "references.json", {"direct": source, "replay": replays})
    receipts["decisions.json"] = seal(out / "decisions.json", decisions)
    seal(out / "pre-score.json", receipts)

    # Separate ZIP/XML implementation reads official target cells after both durable commitments.
    from score import evaluate
    decisions = json.loads((out / "decisions.json").read_text("ascii"))
    scored = evaluate(workbook, answers, decisions)
    seal(out / "scores.json", scored)
    print(f"Scored {len(rows)} occupations, {len(answers)} candidates and {len(decisions)} checks.")


if __name__ == "__main__":
    main()
