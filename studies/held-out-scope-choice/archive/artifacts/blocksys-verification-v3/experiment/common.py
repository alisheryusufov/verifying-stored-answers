"""Versioned source records and portable numerical work accounting."""
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import struct


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def load(path):
    return json.loads(Path(path).read_bytes())


def save(path, value):
    with Path(path).open("xb") as handle:
        handle.write(canonical(value) + b"\n")


def ticks(value, precision, *, round_answer=False):
    raw = Decimal.from_float(value) if type(value) is float and round_answer else Decimal(str(value))
    ratio = raw / precision
    integer = int(ratio.to_integral_value(rounding=ROUND_HALF_UP))
    if not round_answer and ratio != integer:
        raise ValueError(f"Input {value} is not an exact multiple of {precision}")
    return integer


class Sources:
    def __init__(self, path, expected_id):
        self.sha256 = digest(path.read_bytes())
        doc = load(path)
        if doc["id"] != expected_id:
            raise ValueError("Wrong episode directory")
        self.id = expected_id
        self.unit = doc["unit"]
        self.precision = Decimal(str(doc["precision"]))
        self.scale = float(doc["scale"])
        if not self.precision.is_finite() or self.precision <= 0 or not 0 < self.scale < float("inf"):
            raise ValueError("Invalid normalization or publication resolution")
        self.qkeys = tuple(sorted(doc["periods"]))
        self.aggregates = {key: tuple(quarters) for key, quarters in sorted(doc["aggregates"].items())}
        self.edited = tuple(sorted(doc["edited"]))
        self.protected = tuple(sorted(doc["protected"]))
        self.versions = {"old": {}, "new": {}}
        for key in self.qkeys:
            for version in self.versions:
                raw = doc["periods"][key][version]
                if len(raw) != 2:
                    raise ValueError("Two source operands required")
                self.versions[version][key] = struct.pack("<qq", *(ticks(v, self.precision) for v in raw))
        changed = {key for key in self.qkeys if self.versions["old"][key] != self.versions["new"][key]}
        if (not self.qkeys or set(self.edited) != changed or len(changed) != len(self.edited)
                or changed.intersection(self.protected) or not set(self.protected) <= set(self.qkeys)):
            raise ValueError(f"Source or protected keys disagree for {self.id}")
        if any(not set(parents) <= set(self.qkeys) or len(parents) != len(set(parents))
               for parents in self.aggregates.values()):
            raise ValueError("Invalid quarter links")

    def pair(self, version, key, work):
        value = self.versions[version][key]
        work["source_record_reads"] += 1
        work["source_bytes_read"] += len(value)
        return struct.unpack("<qq", value)

    def display_units(self, integer):
        return float(integer * self.precision)


WORK_FIELDS = (
    "source_record_reads", "source_bytes_read", "state_reads", "state_bytes_read",
    "state_writes", "state_bytes_written", "quarter_records_written", "annual_records_written",
    "model_reads", "model_writes", "committed_query_slots", "committed_answer_bytes",
)


def work_record():
    return Counter(dict.fromkeys(WORK_FIELDS, 0))
