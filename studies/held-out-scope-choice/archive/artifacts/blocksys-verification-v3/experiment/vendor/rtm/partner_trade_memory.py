"""Contract88 partner-bound ONS trade adapter; no publisher targets or free archive.

This standalone controller reuses frozen numerical primitives, never the
scheduling parser, schema, range checks or restore implementation.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from datetime import date

from .bounded_memory import BoundedMemory, MemoryRefusal, _Meter, bits, canonical, f32

PROFILE = "partner-trade-reader-minnorm-v1"
SCHEMA = "rtm-partner-trade-image-v1"
NORMALIZER = 65536
MAX_SOURCE = 65535
MAX_CALLS = 64
HEADER_BYTES = 4096
RECEIPT_BYTES = 4096
WORKSPACE_BYTES = 32768
RECORD_BYTES = 8192
INPUT_BYTES = 4096
SOURCE_BYTES = 1024
MAX_IMAGE_BYTES = 262144
QUERY_READ_LIMIT = 1048576
UPDATE_READ_LIMIT = 33554432
CONTROL_RESERVE = 16384
SCAN_PASSES = 8
PRICE_BASIS = "publication_native"
SOURCE_KEYS = frozenset(("series", "period", "value", "unit", "price_basis", "adjustment",
                         "release_date", "available_date", "version", "source_sha256", "locator"))
PROGRAM = canonical({"profile": PROFILE, "normalizer": NORMALIZER, "unit": "GBP_million",
    "price_basis": PRICE_BASIS, "adjustment": "NSA", "partner": "bound_at_construction",
    "source_series": "authenticated_native_CDIDs_bound_at_construction", "fields": ["exports", "imports", "balance", "original_exports"],
    "operation": "B=f32(actual_backend_read(A)-actual_backend_read(M))", "features": "e0/e1/e2",
    "source_range": [0, MAX_SOURCE], "balance_range": [-MAX_SOURCE, MAX_SOURCE],
    "rounding": "nearest_integer_ties_away_from_zero", "retention": "whole_capsule_LRU",
    "history": "first observation of current retained admission episode"})
PROGRAM_SHA256 = hashlib.sha256(PROGRAM).hexdigest()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _reader_record(model):
    # Exact storage does not import Torch or construct a neural model.
    from .reader_only_memory import reader_parameter_record
    return reader_parameter_record(model)


def _hash(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _period(value):
    if type(value) is not str or re.fullmatch(r"(?:19|20)[0-9]{2}(?:-Q[1-4])?", value) is None:
        raise MemoryRefusal("invalid_period")
    return value


def _record(value, *, series=None, range_check=True):
    if type(value) is not dict or set(value) != SOURCE_KEYS:
        raise MemoryRefusal("source_schema")
    try:
        raw = canonical(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise MemoryRefusal("source_schema") from error
    if len(raw) > SOURCE_BYTES or (type(value["series"]) is not str or re.fullmatch(r"[A-Z0-9]{4}", value["series"]) is None):
        raise MemoryRefusal("source_schema")
    if series is not None and value["series"] != series:
        raise MemoryRefusal("source_series")
    _period(value["period"])
    if (value["unit"] != "GBP_million" or value["price_basis"] != PRICE_BASIS
            or value["adjustment"] != "NSA" or type(value["value"]) is not int
            or type(value["version"]) is not str or re.fullmatch(r"v[1-9][0-9]{0,3}", value["version"]) is None
            or not _hash(value["source_sha256"])):
        raise MemoryRefusal("source_schema")
    for name in ("release_date", "available_date"):
        try:
            if (type(value[name]) is not str or date.fromisoformat(value[name]).isoformat() != value[name]
                    or not 1900 <= date.fromisoformat(value[name]).year <= 2099):
                raise ValueError("invalid date")
        except (TypeError, ValueError) as error:
            raise MemoryRefusal("source_date") from error
    if value["available_date"] < value["release_date"]:
        raise MemoryRefusal("source_date")
    location = value["locator"]
    if type(location) is not str or not 1 <= len(location) <= 256 or any(not 32 <= ord(c) <= 126 for c in location):
        raise MemoryRefusal("source_locator")
    if range_check and not 0 <= value["value"] <= MAX_SOURCE:
        raise MemoryRefusal("source_range")
    return copy.deepcopy(value)


def _round(value):
    if not math.isfinite(value):
        raise MemoryRefusal("nonfinite_answer")
    return int(math.copysign(math.floor(abs(value) + 0.5), value))


class PartnerTradeMemory:
    """Bounded single-threaded structured-source controller; not a text parser."""

    _features = staticmethod(BoundedMemory._features)
    _read_state = BoundedMemory._read_state

    def __init__(self, *, partner, exports_series, imports_series, backend="min_norm", model=None, replay="selective", max_bytes=131072,
                 max_capsules=8, query_read_limit=QUERY_READ_LIMIT, update_read_limit=UPDATE_READ_LIMIT):
        if (type(partner) is not str or not 1 <= len(partner) <= 96
                or any(not 32 <= ord(c) <= 126 for c in partner)
                or any(type(s) is not str or re.fullmatch(r"[A-Z0-9]{4}", s) is None
                       for s in (exports_series, imports_series))
                or exports_series == imports_series):
            raise ValueError("authenticated partner and distinct native CDIDs required")
        self.partner = partner
        self._exports_series, self._imports_series = exports_series, imports_series
        self._program = canonical({**json.loads(PROGRAM), "partner": partner,
                                   "source_series": [exports_series, imports_series]})
        self._program_sha256 = sha(self._program)
        self._program_length = len(self._program)
        if backend not in ("min_norm", "exact") or replay not in ("selective", "full"):
            raise ValueError("unsupported backend/replay")
        if (backend == "exact") != (model is None):
            raise ValueError("minimal neural model or exact no-model required")
        for number in (max_bytes, max_capsules, query_read_limit, update_read_limit):
            if type(number) is not int or number < 1:
                raise ValueError("positive integer limits required")
        if (max_bytes > 131072 or max_capsules > 8 or query_read_limit > QUERY_READ_LIMIT
                or update_read_limit > UPDATE_READ_LIMIT or min(query_read_limit, update_read_limit) < CONTROL_RESERVE):
            raise ValueError("operating ceiling exceeded")
        self.backend, self.replay, self._model = backend, replay, model
        self.max_bytes, self.max_capsules = max_bytes, max_capsules
        self.query_read_limit, self.update_read_limit = query_read_limit, update_read_limit
        self._model_record = _reader_record(model) if model is not None else {
            "profile": "exact-binary32-trade-v1", "parameter_bytes": 0, "parameter_count": 0, "sha256": None}
        self._manifest_size = len(model._manifest_bytes) if model is not None else 0
        self._capsules = {}
        self._capsule_bills = {}
        self._admin_restore = None
        self._last_seq, self._last_digest, self._last_receipt, self._operations = -1, None, None, 0
        self._totals = {"accepted": 0, "answered": 0, "refused": 0, "invalidated": 0, "evicted": 0, "read_bytes": 0}
        self._config = {"partner": partner, "exports_series": exports_series,
            "imports_series": imports_series, "profile": PROFILE, "program_sha256": self._program_sha256,
            "backend": backend, "replay": replay, "max_bytes": max_bytes, "max_capsules": max_capsules,
            "query_read_limit": query_read_limit, "update_read_limit": update_read_limit,
            "header_bytes": HEADER_BYTES, "receipt_bytes": RECEIPT_BYTES, "workspace_bytes": WORKSPACE_BYTES,
            "record_bytes": RECORD_BYTES, "max_calls": MAX_CALLS,
            "control_read_reserve": CONTROL_RESERVE, "scan_passes": SCAN_PASSES}
        if self.state_bytes() > max_bytes:
            raise MemoryRefusal("infeasible_fixed_overhead")

    def _verify(self, meter):
        meter.charge(self._program_length, "program_read")
        if (type(self._program) is not bytes or len(self._program) != self._program_length
                or self.partner != self._config["partner"]
                or self._exports_series != self._config["exports_series"]
                or self._imports_series != self._config["imports_series"]
                or sha(self._program) != self._program_sha256
                or self._program_sha256 != self._config["program_sha256"]):
            raise MemoryRefusal("identity_changed")
        if self._model is not None:
            meter.charge(self._model_record["parameter_bytes"], "parameter_verification")
            meter.charge(self._manifest_size, "manifest_verification")
            meter.calls["model_verifications"] += 1
            manifest = getattr(self._model, "_manifest_bytes", None)
            if type(manifest) is not bytes or len(manifest) != self._manifest_size:
                raise MemoryRefusal("model_changed")
            if _reader_record(self._model) != self._model_record:
                raise MemoryRefusal("model_changed")

    def _write(self, fact, value, event_type, meter):
        state, receipt = BoundedMemory._write(self, fact, value, event_type, meter)
        receipt["fact"] = ("A", "M", "B")[fact]
        return state, receipt

    def _reconstruct(self, original, meter):
        meter.charge(WORKSPACE_BYTES, "reconstruction_workspace")
        cap = copy.deepcopy(original)
        a, wa = self._write(0, f32(cap["exports_latest"]["value"] / NORMALIZER), "observation", meter)
        states, writes = [a.hex()], [wa]
        trace = {"program_sha256": self._program_sha256, "reads": [], "target_bits": None}
        if cap["imports"] is not None:
            m, wm = self._write(1, f32(cap["imports"]["value"] / NORMALIZER), "observation", meter)
            actual_a, actual_m = self._read_state(a, 0, meter), self._read_state(m, 1, meter)
            target = f32(actual_a - actual_m)
            b, wb = self._write(2, target, "observation", meter)
            states.extend((m.hex(), b.hex()))
            writes.extend((wm, wb))
            for role, record, seq, value in (("A", cap["exports_latest"], cap["exports_seq"], actual_a),
                                             ("M", cap["imports"], cap["imports_seq"], actual_m)):
                trace["reads"].append({"fact": role, "series": record["series"], "period": record["period"],
                    "source_version": record["version"], "source_sha256": record["source_sha256"],
                    "source_arrival_seq": seq, "value_bits": bits(value)})
            trace["target_bits"] = bits(target)
        cap.update(states=states, writes=writes, derivation=trace)
        if len(canonical(cap)) > RECORD_BYTES:
            raise MemoryRefusal("capsule_record_limit")
        meter.calls["replayed_capsules"] += 1
        return cap

    def _all_reference(self, proposed, meter):
        # This loop does not dispatch to selective repair or reuse current states.
        result = {}
        for key in sorted(self._capsules, key=lambda x: (self._capsules[x]["inserted"], x)):
            if key == proposed["period"]:
                continue
            fresh = self._reconstruct(self._capsules[key], meter)
            for field in ("states", "writes", "derivation"):
                if fresh[field] != self._capsules[key][field]:
                    raise MemoryRefusal("unrelated_rebuild_mismatch")
            result[key] = self._capsules[key]
            del fresh
        # The changed candidate is materialized only after all other checks.
        result[proposed["period"]] = self._reconstruct(proposed, meter)
        return result

    def _image(self, *, capsules=None):
        return {"schema_id": SCHEMA, "configuration": copy.deepcopy(self._config),
            "model": copy.deepcopy(self._model_record),
            "capsules": copy.deepcopy(self._capsules if capsules is None else capsules),
            "bill_cache": dict(self._capsule_bills),
            "last_seq": self._last_seq, "last_digest": self._last_digest,
            "last_receipt": copy.deepcopy(self._last_receipt), "operations": self._operations,
            "totals": copy.deepcopy(self._totals)}

    def _bill(self, capsules):
        return self._bill_from_costs({key: self._cap_cost(key, cap) for key, cap in capsules.items()})

    @staticmethod
    def _cap_cost(key, cap):
        return (len(canonical(key)) + 1 + len(canonical(cap))
                + sum(len(bytes.fromhex(state)) for state in cap["states"]))

    def _bill_from_costs(self, costs):
        # The small derived cache belongs to the bounded header. Refusal cleanup
        # never scans source/state payloads after a read reservation fails.
        return (HEADER_BYTES + RECEIPT_BYTES + WORKSPACE_BYTES + self._program_length
                + 2 + max(0, len(costs) - 1) + sum(costs.values())
                + self._model_record["parameter_bytes"] + self._manifest_size)

    @staticmethod
    def _capsule_bytes(capsules):
        # Same length as canonical(capsules), without a whole-bank staging copy.
        total = 2 + max(0, len(capsules) - 1)
        for key, cap in capsules.items():
            total += len(canonical(key)) + 1 + len(canonical(cap))
        return total

    def state_bytes(self):
        return self._bill_from_costs(self._capsule_bills)

    def save_image(self):
        raw = canonical(self._image())
        if len(raw) > MAX_IMAGE_BYTES:
            raise MemoryRefusal("image_limit")
        return raw

    def snapshot(self):
        return {**self._image(), "retained_bytes": self.state_bytes(), "image_sha256": sha(self.save_image())}

    @property
    def restore_receipt(self):
        """Latest bounded administrative restore work, outside transport calls."""
        return copy.deepcopy(self._admin_restore)

    def _begin(self, value, seq, kind):
        if type(seq) is not int or not 0 <= seq <= 2**63 - 1:
            return None, {"status": "REFUSED", "reason": "arrival_sequence", "arrival_seq": None}, None
        def malformed(reason):
            if seq <= self._last_seq or self._operations >= MAX_CALLS:
                code = "arrival_sequence" if seq <= self._last_seq else "operation_limit"
                return None, {"status": "REFUSED", "reason": code, "arrival_seq": seq}, None
            # Unsupported framing has no admitted canonical payload identity.
            # It still consumes every fresh valid-sequence transport attempt.
            marker = sha(canonical(["unsupported_transport", kind, seq, reason]))
            failed_meter = _Meter(self.query_read_limit if kind == "ask" else self.update_read_limit)
            failed_meter.charge(CONTROL_RESERVE, "transport_and_finalization_reservation")
            return None, self._finish(self._capsules, "REFUSED", reason, seq, marker, failed_meter,
                                      allow_eviction=False), marker
        def bounded(value, depth=0, budget=None):
            budget = [0, 0] if budget is None else budget
            budget[0] += 1
            if depth > 6 or budget[0] > 100:
                raise ValueError("input shape")
            if type(value) is str:
                budget[1] += len(value)
                if budget[1] > INPUT_BYTES or not value.isascii():
                    raise ValueError("input text")
            elif type(value) is dict:
                if len(value) > 16:
                    raise ValueError("input shape")
                for k, item in value.items():
                    if type(k) is not str:
                        raise ValueError("input keys")
                    bounded(k, depth + 1, budget)
                    bounded(item, depth + 1, budget)
            elif type(value) in (list, tuple):
                if len(value) > 8:
                    raise ValueError("input shape")
                for item in value:
                    bounded(item, depth + 1, budget)
            elif value is not None and type(value) not in (int, bool, float):
                raise ValueError("input type")
            elif type(value) is int and not -(2**63) <= value <= 2**63 - 1:
                raise ValueError("input integer")
        try:
            bounded(value)
            raw = canonical([kind, value])
        except (TypeError, ValueError, OverflowError):
            return malformed("input_schema")
        if len(raw) > INPUT_BYTES:
            return malformed("input_limit")
        digest = sha(raw)
        if seq == self._last_seq and digest == self._last_digest:
            return None, copy.deepcopy(self._last_receipt), digest
        if seq <= self._last_seq or self._operations >= MAX_CALLS:
            code = "arrival_sequence" if seq <= self._last_seq else "operation_limit"
            return None, {"status": "REFUSED", "reason": code, "arrival_seq": seq}, digest
        meter = _Meter(self.query_read_limit if kind == "ask" else self.update_read_limit)
        meter.charge(CONTROL_RESERVE, "transport_and_finalization_reservation")
        try:
            meter.charge(len(raw), "input_read")
            # Prepay a conservative bound before touching source/fast-state
            # payloads: lookup, reconstruction, validation and publication scans.
            meter.charge(SCAN_PASSES * (len(self._capsules) + 1) * (RECORD_BYTES + 384),
                         "bounded_state_scan_reservation")
        except MemoryRefusal as error:
            return None, self._failed(error, seq, digest, meter), digest
        return meter, None, digest

    def _finish(self, capsules, status, reason, seq, digest, meter, *, protect=None, extra=None, allow_eviction=True):
        candidate = dict(capsules)
        evicted = []
        if status in ("REFUSED", "INVALIDATED"):
            costs = {key: self._capsule_bills[key] for key in candidate}
        else:
            costs = {key: self._cap_cost(key, cap) for key, cap in candidate.items()}
            meter.charge(sum(costs.values()), "candidate_read")
        while len(candidate) > self.max_capsules or self._bill_from_costs(costs) > self.max_bytes:
            choices = [key for key in candidate if key != protect]
            if not allow_eviction or not choices:
                raise MemoryRefusal("retained_budget")
            key = min(choices, key=lambda k: (candidate[k]["touched"], candidate[k]["inserted"], k))
            del candidate[key]
            del costs[key]
            evicted.append(key)
        receipt = {"status": status, "reason": reason, "arrival_seq": seq,
            "read_bytes": meter.used, "read_parts": dict(meter.parts), "calls": dict(meter.calls),
            "retained_bytes": self._bill_from_costs(costs), "evicted": evicted, **(extra or {})}
        if len(canonical(receipt)) > RECEIPT_BYTES:
            raise MemoryRefusal("receipt_limit")
        totals = dict(self._totals)
        totals[{"ACCEPTED": "accepted", "ANSWERED": "answered", "REFUSED": "refused", "INVALIDATED": "invalidated"}[status]] += 1
        totals["evicted"] += len(evicted)
        totals["read_bytes"] += meter.used
        header = {"schema_id": SCHEMA, "configuration": self._config, "model": self._model_record,
                  "last_seq": seq, "last_digest": digest, "operations": self._operations + 1, "totals": totals,
                  "bill_cache": costs, "administrative_restore": self._admin_restore}
        if len(canonical(header)) > HEADER_BYTES:
            raise MemoryRefusal("header_limit")
        # No mutation precedes these completed candidate/receipt/budget checks.
        self._capsules, self._last_receipt = candidate, receipt
        self._capsule_bills = costs
        self._last_seq, self._last_digest = seq, digest
        self._operations += 1
        self._totals = totals
        return copy.deepcopy(receipt)

    def _failed(self, error, seq, digest, meter, trusted=None):
        capsules = dict(self._capsules)
        status = "REFUSED"
        if trusted is not None:
            capsules.pop(trusted, None)
            status = "INVALIDATED"
        return self._finish(capsules, status, getattr(error, "code", "numerical_failure"), seq, digest, meter,
                            extra={"period": trusted} if trusted else None, allow_eviction=False)

    def observe(self, exports, imports=None, arrival_seq=0):
        meter, prior, digest = self._begin([exports, imports], arrival_seq, "observe")
        if prior is not None:
            return prior
        try:
            a = _record(exports, series=self._exports_series)
            m = None if imports is None else _record(imports, series=self._imports_series)
            if m is not None and any(a[k] != m[k] for k in ("period", "unit", "price_basis", "adjustment", "release_date", "available_date")):
                raise MemoryRefusal("mixed_source_identity")
            if a["period"] in self._capsules:
                raise MemoryRefusal("already_retained")
            self._verify(meter)
            cap = {"period": a["period"], "exports_original": a, "exports_latest": a,
                "imports": m, "exports_seq": arrival_seq, "imports_seq": arrival_seq if m is not None else None,
                "inserted": arrival_seq, "touched": arrival_seq, "corrections": 0,
                "states": [], "writes": [], "derivation": {}, "latest_notice_sha256": None}
            if self.replay == "full":
                candidate = self._all_reference(cap, meter)
            else:
                candidate = dict(self._capsules)
                candidate[a["period"]] = self._reconstruct(cap, meter)
            return self._finish(candidate, "ACCEPTED", "observed", arrival_seq, digest, meter,
                                protect=a["period"], extra={"period": a["period"]})
        except (MemoryRefusal, ValueError, RuntimeError, OverflowError) as error:
            return self._failed(error, arrival_seq, digest, meter)

    def correct(self, replacement, *, expected_old, expected_version, expected_source_sha256,
                notice_sha256, arrival_seq):
        payload = [replacement, expected_old, expected_version, expected_source_sha256, notice_sha256]
        meter, prior, digest = self._begin(payload, arrival_seq, "correct")
        if prior is not None:
            return prior
        trusted = None
        try:
            a = _record(replacement, series=self._exports_series, range_check=False)
            if type(expected_old) is not int or not _hash(expected_source_sha256) or not _hash(notice_sha256):
                raise MemoryRefusal("correction_schema")
            key = a["period"]
            if key not in self._capsules:
                raise MemoryRefusal("missing_support")
            old = self._capsules[key]
            latest = old["exports_latest"]
            if (expected_old != latest["value"] or expected_version != latest["version"]
                    or expected_source_sha256 != latest["source_sha256"]):
                raise MemoryRefusal("expected_old_mismatch")
            if (any(a[k] != latest[k] for k in ("series", "period", "unit", "price_basis", "adjustment", "release_date"))
                    or int(a["version"][1:]) <= int(latest["version"][1:])
                    or a["available_date"] < latest["available_date"]):
                raise MemoryRefusal("correction_chronology")
            trusted = key
            if not 0 <= a["value"] <= MAX_SOURCE:
                raise MemoryRefusal("source_range")
            self._verify(meter)
            proposed = copy.deepcopy(old)
            proposed.update(exports_latest=a, exports_seq=arrival_seq, touched=arrival_seq,
                            corrections=old["corrections"] + 1, latest_notice_sha256=notice_sha256)
            if self.replay == "full":
                candidate = self._all_reference(proposed, meter)
            else:
                candidate = dict(self._capsules)
                candidate[key] = self._reconstruct(proposed, meter)
            return self._finish(candidate, "ACCEPTED", "corrected", arrival_seq, digest, meter, protect=key,
                                extra={"period": key, "notice_sha256": notice_sha256})
        except (MemoryRefusal, ValueError, RuntimeError, OverflowError) as error:
            return self._failed(error, arrival_seq, digest, meter, trusted)

    def ask(self, period, field, arrival_seq):
        meter, prior, digest = self._begin([period, field], arrival_seq, "ask")
        if prior is not None:
            return prior
        try:
            key = _period(period)
            if field not in ("exports", "imports", "balance", "original_exports"):
                raise MemoryRefusal("unsupported_query")
            if key not in self._capsules:
                raise MemoryRefusal("missing_support")
            cap = self._capsules[key]
            if field in ("imports", "balance") and cap["imports"] is None:
                raise MemoryRefusal("missing_operand")
            self._verify(meter)
            if field == "original_exports":
                raw_value = float(cap["exports_original"]["value"])
                kind = "historical_source"
            else:
                index = ("exports", "imports", "balance").index(field)
                raw_value = f32(self._read_state(bytes.fromhex(cap["states"][index]), index, meter) * NORMALIZER)
                kind = "backend_read"
            value = _round(raw_value)
            if not (-MAX_SOURCE if field == "balance" else 0) <= value <= MAX_SOURCE:
                raise MemoryRefusal("answer_range")
            candidate = dict(self._capsules)
            candidate[key] = {**cap, "touched": arrival_seq}
            return self._finish(candidate, "ANSWERED", "known", arrival_seq, digest, meter, protect=key,
                extra={"period": key, "field": field, "value": value, "raw_value": raw_value,
                       "value_bits": bits(raw_value), "answer_kind": kind})
        except (MemoryRefusal, ValueError, RuntimeError, OverflowError) as error:
            return self._failed(error, arrival_seq, digest, meter)

    @classmethod
    def restore(cls, image, *, expected_sha256, model=None):
        if type(image) is not bytes or len(image) > MAX_IMAGE_BYTES or not _hash(expected_sha256):
            raise MemoryRefusal("image_authentication")
        admin_meter = _Meter(UPDATE_READ_LIMIT)
        admin_meter.charge(len(image) * 2, "image_authentication_and_decode")
        admin_meter.charge(SCAN_PASSES * 8 * (RECORD_BYTES + 384), "restore_state_scan_reservation")
        if sha(image) != expected_sha256:
            raise MemoryRefusal("image_authentication")
        try:
            value = json.loads(image)
            expected_keys = {"schema_id", "configuration", "model", "capsules", "bill_cache", "last_seq", "last_digest",
                             "last_receipt", "operations", "totals"}
            if type(value) is not dict or set(value) != expected_keys or canonical(value) != image or value["schema_id"] != SCHEMA:
                raise MemoryRefusal("image_schema")
            config = value["configuration"]
            if config["backend"] == "min_norm":
                manifest = getattr(model, "_manifest_bytes", None)
                if type(manifest) is not bytes or not 1 <= len(manifest) <= 2048:
                    raise MemoryRefusal("image_model_manifest")
                admin_meter.charge(35344, "constructor_parameter_authentication")
                admin_meter.charge(len(manifest), "constructor_manifest_authentication")
                admin_meter.calls["model_verifications"] += 1
            result = cls(partner=config["partner"], exports_series=config["exports_series"],
                imports_series=config["imports_series"], backend=config["backend"], replay=config["replay"], model=model,
                max_bytes=config["max_bytes"], max_capsules=config["max_capsules"],
                query_read_limit=config["query_read_limit"], update_read_limit=config["update_read_limit"])
            if config != result._config or value["model"] != result._model_record:
                raise MemoryRefusal("image_profile")
            if (type(value["totals"]) is not dict or set(value["totals"]) != set(result._totals)
                    or any(type(x) is not int or x < 0 for x in value["totals"].values())):
                raise MemoryRefusal("image_totals")
            if (type(value["operations"]) is not int or not 0 <= value["operations"] <= MAX_CALLS
                    or type(value["last_seq"]) is not int or not -1 <= value["last_seq"] <= 2**63 - 1
                    or (value["last_digest"] is not None and not _hash(value["last_digest"]))
                    or type(value["capsules"]) is not dict or len(value["capsules"]) > result.max_capsules):
                raise MemoryRefusal("image_transport")
            cap_keys = {"period", "exports_original", "exports_latest", "imports", "exports_seq", "imports_seq",
                        "inserted", "touched", "corrections", "states", "writes", "derivation", "latest_notice_sha256"}
            for key, cap in value["capsules"].items():
                if type(cap) is not dict or set(cap) != cap_keys or key != cap["period"]:
                    raise MemoryRefusal("image_capsule")
                state_bytes = 4 if result.backend == "exact" else 128
                if (len(canonical(cap)) > RECORD_BYTES or type(cap["states"]) is not list
                        or len(cap["states"]) != (1 if cap["imports"] is None else 3)
                        or any(type(s) is not str or re.fullmatch(r"[0-9a-f]{" + str(state_bytes * 2) + r"}", s) is None
                               for s in cap["states"])):
                    raise MemoryRefusal("image_capsule")
                original, latest = _record(cap["exports_original"], series=result._exports_series), _record(cap["exports_latest"], series=result._exports_series)
                imports = None if cap["imports"] is None else _record(cap["imports"], series=result._imports_series)
                if (original["period"] != key or latest["period"] != key
                        or any(original[k] != latest[k] for k in ("unit", "price_basis", "adjustment", "release_date"))
                        or int(latest["version"][1:]) < int(original["version"][1:])
                        or latest["available_date"] < original["available_date"]):
                    raise MemoryRefusal("image_provenance")
                if imports is not None and any(original[k] != imports[k] for k in ("period", "unit", "price_basis", "adjustment", "release_date", "available_date")):
                    raise MemoryRefusal("image_provenance")
                if any(type(cap[k]) is not int or not 0 <= cap[k] <= value["last_seq"] for k in ("exports_seq", "inserted", "touched")):
                    raise MemoryRefusal("image_sequence")
                if (cap["inserted"] > cap["exports_seq"] or cap["exports_seq"] > cap["touched"]
                        or type(cap["corrections"]) is not int or not 0 <= cap["corrections"] < MAX_CALLS
                        or cap["imports_seq"] != (cap["inserted"] if imports is not None else None)
                        or (imports is not None and type(cap["imports_seq"]) is not int)
                        or cap["corrections"] + 1 > value["totals"].get("accepted", -1)):
                    raise MemoryRefusal("image_sequence")
                if ((cap["corrections"] == 0 and (original != latest or cap["exports_seq"] != cap["inserted"]
                                                  or cap["latest_notice_sha256"] is not None))
                        or (cap["corrections"] > 0 and (not _hash(cap["latest_notice_sha256"])
                            or int(latest["version"][1:]) <= int(original["version"][1:])
                            or cap["exports_seq"] <= cap["inserted"]))):
                    raise MemoryRefusal("image_provenance")
                result._verify(admin_meter)
                rebuilt = result._reconstruct(cap, admin_meter)
                if any(rebuilt[k] != cap[k] for k in ("states", "writes", "derivation")):
                    raise MemoryRefusal("image_reconstruction")
            if value["last_receipt"] is not None and len(canonical(value["last_receipt"])) > RECEIPT_BYTES:
                raise MemoryRefusal("image_receipt")
            if set(value["totals"]) != set(result._totals) or any(type(x) is not int or x < 0 for x in value["totals"].values()):
                raise MemoryRefusal("image_totals")
            if sum(value["totals"][name] for name in ("accepted", "answered", "refused", "invalidated")) != value["operations"]:
                raise MemoryRefusal("image_totals")
            receipt = value["last_receipt"]
            if value["operations"] == 0:
                if value["last_seq"] != -1 or value["last_digest"] is not None or receipt is not None or value["capsules"]:
                    raise MemoryRefusal("image_transport")
            elif (not _hash(value["last_digest"]) or type(receipt) is not dict
                    or receipt.get("status") not in ("ACCEPTED", "ANSWERED", "REFUSED", "INVALIDATED")
                    or receipt.get("arrival_seq") != value["last_seq"]
                    or type(receipt.get("read_bytes")) is not int or receipt["read_bytes"] < CONTROL_RESERVE
                    or type(receipt.get("read_parts")) is not dict
                    or any(type(x) is not int or x < 0 for x in receipt["read_parts"].values())
                    or sum(receipt["read_parts"].values()) != receipt["read_bytes"]
                    or receipt.get("retained_bytes") != result._bill(value["capsules"])):
                raise MemoryRefusal("image_receipt")
            if receipt is not None and receipt["status"] == "ANSWERED":
                if (type(receipt.get("raw_value")) not in (int, float) or not math.isfinite(receipt["raw_value"])
                        or type(receipt.get("value")) is not int or _round(receipt["raw_value"]) != receipt["value"]
                        or receipt.get("value_bits") != bits(receipt["raw_value"])
                        or receipt.get("answer_kind") not in ("backend_read", "historical_source")):
                    raise MemoryRefusal("image_receipt")
                key, field = receipt.get("period"), receipt.get("field")
                if key not in value["capsules"] or field not in ("exports", "imports", "balance", "original_exports"):
                    raise MemoryRefusal("image_receipt")
                if value["last_digest"] != sha(canonical(["ask", [key, field]])):
                    raise MemoryRefusal("image_receipt")
                cap = value["capsules"][key]
                if cap["touched"] != value["last_seq"]:
                    raise MemoryRefusal("image_receipt")
                if field == "original_exports":
                    expected_value = float(cap["exports_original"]["value"])
                    expected_kind = "historical_source"
                else:
                    if field in ("imports", "balance") and cap["imports"] is None:
                        raise MemoryRefusal("image_receipt")
                    index = ("exports", "imports", "balance").index(field)
                    expected_value = f32(result._read_state(bytes.fromhex(cap["states"][index]), index, admin_meter) * NORMALIZER)
                    expected_kind = "backend_read"
                if bits(expected_value) != receipt["value_bits"] or receipt["answer_kind"] != expected_kind:
                    raise MemoryRefusal("image_receipt")
            result._capsules = copy.deepcopy(value["capsules"])
            costs = {key: result._cap_cost(key, cap) for key, cap in value["capsules"].items()}
            if value["bill_cache"] != costs:
                raise MemoryRefusal("image_bill_cache")
            result._capsule_bills = costs
            result._last_seq, result._last_digest = value["last_seq"], value["last_digest"]
            result._last_receipt, result._operations, result._totals = value["last_receipt"], value["operations"], value["totals"]
            if result.state_bytes() > result.max_bytes or result.save_image() != image:
                raise MemoryRefusal("image_budget")
            result._admin_restore = {"read_bytes": admin_meter.used, "read_parts": dict(admin_meter.parts),
                "calls": dict(admin_meter.calls), "image_bytes": len(image),
                "scope": "administrative restore; not a transport call or an inaccessible free checkpoint"}
            if len(canonical(result._admin_restore)) > HEADER_BYTES // 2:
                raise MemoryRefusal("restore_receipt_limit")
            return result
        except (KeyError, TypeError, ValueError, RuntimeError, OverflowError) as error:
            if isinstance(error, MemoryRefusal):
                raise
            raise MemoryRefusal("invalid_image") from error
