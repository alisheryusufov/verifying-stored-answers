"""Read the original active occupation stores immediately before and after revisions."""
import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch


TRANSFER = "artifacts/blocksys-strong-evidence-v1/transfer"
METHODS = ("pooled", "full_rank", "sqlite")
TOLERANCE = Decimal("0.000000001")
DISPLAY = Decimal("0.1")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def seal(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as target:
        json.dump(data, target, indent=2, sort_keys=True, allow_nan=False)
        target.write("\n")
        target.flush()
        os.fsync(target.fileno())


def authenticate(root):
    pins = json.loads(Path(__file__).with_name("pinned-inputs.json").read_bytes())
    payloads = {}
    for row in pins["files"]:
        name = row["archive"]
        path = root / name
        if not path.is_file():
            path = root / row["workspace"]
        data = path.read_bytes()
        require(len(data) == row["bytes"] and hashlib.sha256(data).hexdigest() == row["sha256"], name)
        payloads[name] = path
    return payloads


def module_at(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BoundaryReader:
    """Forward original calls to one store and record additional read-only checkpoints."""

    def __init__(self, store, rows, revision_type, method, out):
        self.store = store
        self.rows = rows
        self.revision_type = revision_type
        self.method = method
        self.out = out
        self.observations = 0
        self.revisions = 0
        self.checkpoints = {}

    def capture(self, stage):
        require(stage not in self.checkpoints, f"Repeated read boundary: {stage}")
        result = {}
        for index, row in enumerate(self.rows):
            # Match the normal transfer's public current query, including its None selector.
            reply = self.store.recall(index // 8, (row["id"],), None)
            require(reply.value is not None, f"Missing current read: {row['id']}")
            result[row["id"]] = reply.value
        seal(self.out / "checkpoints" / f"{self.method}-{stage}.json", result)
        self.checkpoints[stage] = result

    def update(self, shard, event, topology):
        if isinstance(event, self.revision_type):
            require(self.observations == len(self.rows), "Revision before opening edition complete")
            if not self.revisions:
                self.capture("before")
            self.revisions += 1
        else:
            require(not self.revisions, "Observation after revision")
            self.observations += 1
        return self.store.update(shard, event, topology)

    def reopen(self):
        require(self.revisions == sum(r["current"] != r["opening"] for r in self.rows),
                "Revision count differs from workbook")
        self.capture("after")
        return self.store.reopen()

    def recall(self, *args):
        return self.store.recall(*args)

    def close(self):
        self.store.close()


def read_method(original, original_store, revision_type, rows, method, out):
    wrappers = []
    def instrument(*args):
        require(not wrappers, "Unexpected second candidate store")
        recorder = BoundaryReader(original_store(*args), rows, revision_type, method, out)
        wrappers.append(recorder)
        return recorder

    # store_answers imports stage8_store.open_store on entry. The original writer,
    # physical publication, key assignment, reopen and query loops all run unchanged.
    with patch("stage8_store.open_store", new=instrument):
        routed, writes = original.store_answers(out / "stores" / method, method, rows)
    recorder, = wrappers
    require(len(writes) == recorder.observations + recorder.revisions and
            all(w[1] == "published" for w in writes), "Unpublished event")
    return recorder.checkpoints, routed["normal"]


def tick(value):
    return Decimal(str(value)).quantize(DISPLAY, rounding=ROUND_HALF_UP)


def field_results(method, rows, checkpoints, reopened, archived):
    records = []
    for index, row in enumerate(rows):
        code = row["id"]
        before, after = (checkpoints[s][code] for s in ("before", "after"))
        current = reopened["current/" + code]
        historical = reopened["opening/" + code]
        previous = archived["current/" + code]
        historical_previous = archived["opening/" + code]
        require(after == current, "Current read changed across reopen: " + code)
        require(abs(Decimal(str(current)) - Decimal(str(previous))) <= TOLERANCE and
                tick(current) == tick(previous), "Published run's current read differs: " + code)
        require(abs(Decimal(str(historical)) - Decimal(str(historical_previous))) <= TOLERANCE and
                tick(historical) == tick(historical_previous), "Published run's historical read differs: " + code)
        records.append(dict(method=method, pair=index // 2 + 1, workbook_row=row["row"],
            code=code, occupation=row["title"], published_opening=row["opening"], published_revised=row["current"],
            current_before=before, current_after=after, reopened_current=current, historical_after=historical,
            original_current=previous, before_display=str(tick(before)), after_display=str(tick(after)),
            before_display_correct=tick(before) == tick(row["opening"]),
            after_display_correct=tick(after) == tick(row["current"]),
            before_tolerance_correct=abs(Decimal(str(before)) - Decimal(row["opening"])) <= TOLERANCE,
            after_tolerance_correct=abs(Decimal(str(after)) - Decimal(row["current"])) <= TOLERANCE,
            historical_tolerance_correct=abs(Decimal(str(historical)) - Decimal(row["opening"])) <= TOLERANCE,
            historical_display_correct=tick(historical) == tick(row["opening"]),
            original_current_bit_equal=previous.hex() == current.hex()))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Extracted original ReAM replication archive")
    parser.add_argument("--out", type=Path, required=True, help="New, previously absent directory")
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    pins = authenticate(root)
    sys.path[:0] = [str(root / "src"), str(root / "artifacts/standalone-allocation-v1")]
    import torch
    from stage8_store import open_store
    from rtm._standalone_history import Revision
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    original = module_at("original_bls_transfer", pins[TRANSFER + "/run.py"])
    scorer = module_at("original_bls_scorer", pins[TRANSFER + "/score.py"])
    book = pins[TRANSFER + "/bls-employment-correction.xlsx"]
    observations = original.source_view(book)
    require(len(observations) == 16, "Different frozen cohort")
    archived = json.loads(pins["recorded/transfer/candidates.json"].read_bytes())
    out.mkdir(parents=True, exist_ok=False)
    (out / "checkpoints").mkdir()
    (out / "stores").mkdir()
    outputs = {}
    for method in METHODS:
        outputs[method] = read_method(original, open_store, Revision, observations, method, out)
    official = scorer.official_rows(book)
    require([r["id"] for r in observations] == [r["id"] for r in official], "Parser inventories differ")
    fields = []
    table = {}
    for method in METHODS:
        checkpoints, reopened = outputs[method]
        records = field_results(method, official, checkpoints, reopened, archived[method + "/normal"])
        fields.extend(records)
        table[method] = {key: sum(r[key] for r in records) for key in (
            "before_tolerance_correct", "before_display_correct", "after_tolerance_correct",
            "after_display_correct", "historical_tolerance_correct", "historical_display_correct",
            "original_current_bit_equal")}
    with (out / "fields.csv").open("x", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=list(fields[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(fields)
    seal(out / "summary.json", {"units": "thousand jobs", "occupation_count": len(official),
         "revised_occupation_count": sum(r["opening"] != r["current"] for r in observations),
         "absolute_tolerance": str(TOLERANCE), "publication_tick": str(DISPLAY),
         "event_count": 1, "correct_counts": table})


if __name__ == "__main__":
    main()
