"""Materialized release policies using archived ReAM primitives or integer deltas."""
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "vendor"))
import torch
from rtm.bounded_memory import _Meter, f32
from rtm.partner_trade_memory import PartnerTradeMemory, UPDATE_READ_LIMIT
from rtm.reader_only_memory import load_reader_bytes

SEED = 11
METHODS = ("quarter_only", "graph_selective", "full_rebuild", "exact_incremental")


def frozen_reader():
    torch.set_num_threads(1)
    weights = HERE / "weights"
    return load_reader_bytes(
        manifest=(weights / "reader-s11-f1.json").read_bytes(),
        payload=(weights / "reader-s11-f1.bin").read_bytes(),
        expected_manifest_sha256="d6a2e22e350a76f87f7029f7f77c142bd94583eddc78dd43dc5c2cb65022cdae",
        expected_payload_sha256="be81fe387e4f83b90e2d656a48eae6669d81df1e170e8cac7aad848d39019ede",
    )


class Codec:
    def __init__(self, sources, model):
        self.sources = sources
        self.exact = model is None
        self.fields = None if self.exact else PartnerTradeMemory(
            partner="versioned trade", exports_series="EXP1", imports_series="IMP1", model=model)

    def get(self, state, cue, work):
        work["state_reads"] += 1
        work["state_bytes_read"] += len(state)
        if self.exact:
            return struct.unpack("<q", state)[0]
        work["model_reads"] += 1
        return self.fields._read_state(state, cue, _Meter(UPDATE_READ_LIMIT))

    def put(self, value, cue, work):
        if self.exact:
            state = struct.pack("<q", value)
        else:
            state, _ = self.fields._write(cue, f32(value), "observation", _Meter(UPDATE_READ_LIMIT))
            work["model_writes"] += 1
        work["state_writes"] += 1
        work["state_bytes_written"] += len(state)
        return state

    def source_value(self, ticks):
        if self.exact:
            return ticks
        return f32(self.sources.display_units(ticks) / self.sources.scale)

    def add(self, first, second):
        return first + second if self.exact else f32(first + second)

    def response(self, value):
        if self.exact:
            return self.sources.display_units(value)
        return value * self.sources.scale


class ReleaseBank:
    def __init__(self, sources, model):
        self.sources = sources
        self.codec = Codec(sources, model)
        self.reverse = {q: [] for q in sources.qkeys}
        for year, quarters in sources.aggregates.items():
            for q in quarters:
                self.reverse[q].append(year)
        self.current, self.original = {}, {}
        self.version = None

    def quarter(self, version, q, work):
        operands = self.sources.pair(version, q, work)
        raw = tuple(self.codec.put(self.codec.source_value(value), cue, work)
                    for cue, value in enumerate(operands))
        value = self.codec.add(self.codec.get(raw[0], 0, work), -self.codec.get(raw[1], 1, work))
        work["quarter_records_written"] += 1
        return (*raw, self.codec.put(value, 2, work))

    def annual(self, quarters, candidate, work):
        total = 0
        for q in quarters:
            total = self.codec.add(total, self.codec.get(candidate[q][-1], 2, work))
        work["annual_records_written"] += 1
        return (self.codec.put(total, 2, work),)

    def full(self, version, work):
        candidate = {q: self.quarter(version, q, work) for q in self.sources.qkeys}
        for year, quarters in self.sources.aggregates.items():
            candidate[year] = self.annual(quarters, candidate, work)
        return candidate

    def initialize(self, work):
        self.original = self.full("old", work)
        self.current = self.original.copy()
        self.version = "old"

    def publish(self, method, work):
        if self.version != "old":
            raise ValueError("An atomic old-to-new release is required")
        if method == "full_rebuild":
            candidate = self.full("new", work)
            rebuilt = list(candidate)
        else:
            candidate = self.current.copy()
            rebuilt = list(self.sources.edited)
            for q in self.sources.edited:
                candidate[q] = self.quarter("new", q, work)
            if method != "quarter_only":
                affected = sorted({year for q in self.sources.edited for year in self.reverse[q]})
                for year in affected:
                    if method == "exact_incremental":
                        # Update the previously stored integer aggregate by changed contributions.
                        total = self.codec.get(self.current[year][-1], 2, work)
                        for q in self.sources.aggregates[year]:
                            if q in self.sources.edited:
                                total += (self.codec.get(candidate[q][-1], 2, work)
                                          - self.codec.get(self.current[q][-1], 2, work))
                        candidate[year] = (self.codec.put(total, 2, work),)
                        work["annual_records_written"] += 1
                    else:
                        candidate[year] = self.annual(self.sources.aggregates[year], candidate, work)
                rebuilt.extend(affected)
        self.current, self.version = candidate, "new"
        return rebuilt

    def query(self, role, key, work):
        store = self.current if role == "current" else self.original
        if key not in store:
            return None
        return self.codec.response(self.codec.get(store[key][-1], 2, work))
