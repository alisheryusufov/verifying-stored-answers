"""Bounded controlled-language scheduling memory, distinct from FactLocalMemory.

The caller supplies an already authenticated, frozen CPU model. This module does
not load checkpoints, fit parameters, access an archive, or infer arbitrary text.
Current neural answers always read the two actual fast states. Historical answers
are explicitly retrieved observations from the current admission episode.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from dataclasses import asdict, dataclass, replace

from .scheduling_language import (LanguageRefusal, frontend_rule_bytes,
                                  parse_note, resolve_question)

SCHEMA = "rtm-bounded-scheduling-memory-v1"
MAX_CAPSULES = 64
MAX_OPERATIONS = 256
QUERY_READ_CAP = 262144
UPDATE_READ_CAP = 33554432
WORKSPACE_BYTES = 4096
TRANSPORT_BYTES = 2048
HEADER_BYTES = 4096
CONTROL_READ_RESERVE = 8192
REGISTRY_ENTRY_READ_RESERVE = 128
CANDIDATE_METADATA_GROWTH_BOUND = 1536
MODEL_PARAMETER_COUNT = 22104
MODEL_PARAMETER_BYTES = 88416
NORMALIZER = 1440
PROGRAM = "preparation_start = f32(read(current_start) - f32(offset_minutes / 1440))"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def f32(value):
    try:
        result = struct.unpack("<f", struct.pack("<f", float(value)))[0]
    except (ValueError, TypeError, OverflowError, struct.error) as error:
        raise MemoryRefusal("nonfinite_value") from error
    if not math.isfinite(result):
        raise MemoryRefusal("nonfinite_value")
    return result


def bits(value):
    return struct.pack("<f", f32(value)).hex()


def from_bits(value):
    return struct.unpack("<f", bytes.fromhex(value))[0]


class MemoryRefusal(ValueError):
    def __init__(self, code):
        self.code = str(code)
        super().__init__(self.code)


class _Meter:
    def __init__(self, limit):
        self.limit, self.used = limit, 0
        self.parts = {}
        self.calls = {"model_verifications": 0, "model_reads": 0,
                      "model_writes": 0, "minimum_norm_writes": 0,
                      "exact_reads": 0, "exact_writes": 0,
                      "writer_attempts": 0, "writer_accepted": 0,
                      "writer_noops": 0, "replayed_capsules": 0}

    def charge(self, count, reason):
        if type(count) is not int or count < 0:
            raise MemoryRefusal("invalid_read_charge")
        if self.used + count > self.limit:
            raise MemoryRefusal("read_budget")
        self.used += count
        self.parts[reason] = self.parts.get(reason, 0) + count


@dataclass(frozen=True)
class _Capsule:
    key: str
    display_name: str
    original_start: int
    latest_start: int
    offset: int
    original_seq: int
    latest_seq: int
    version: int
    inserted: int
    touched: int
    original_digest: str
    latest_digest: str
    original_text: str | None
    latest_text: str | None
    states: tuple[bytes, bytes]
    derivation: dict
    writes: tuple[dict, dict]

    def record(self):
        result = asdict(self)
        result["states"] = [state.hex() for state in self.states]
        return result


class BoundedMemory:
    """Single-threaded bounded capsule store with a shared restricted frontend.

    ``model`` is the full frozen FactLocalMemory parent, retained and charged once.
    ``exact`` needs no model and uses two binary32 scalar states. It is a compact
    exact control, not SQLite. ``full`` independently reconstructs all retained
    capsules on a correction; unaffected reconstructions must match bit for bit.
    """

    def __init__(self, *, backend, max_bytes, model=None, replay="selective",
                 max_capsules=MAX_CAPSULES, query_read_limit=QUERY_READ_CAP,
                 update_read_limit=UPDATE_READ_CAP):
        if backend not in ("learned", "min_norm", "exact"):
            raise ValueError("unknown backend")
        if replay not in ("selective", "full"):
            raise ValueError("unknown replay strategy")
        for number in (max_bytes, max_capsules, query_read_limit, update_read_limit):
            if type(number) is not int or number < 1:
                raise ValueError("positive integer limits required")
        if max_bytes > 262144:
            raise ValueError("total-byte ceiling exceeded")
        if max_capsules > MAX_CAPSULES:
            raise ValueError("capsule ceiling exceeded")
        if query_read_limit > QUERY_READ_CAP or update_read_limit > UPDATE_READ_CAP:
            raise ValueError("read ceiling exceeded")
        if min(query_read_limit, update_read_limit) < CONTROL_READ_RESERVE:
            raise ValueError("read limit cannot cover bounded transport finalization")
        if (backend == "exact") != (model is None):
            raise ValueError("exact has no model; neural backends require a model")
        self.backend, self.replay, self.max_bytes = backend, replay, max_bytes
        self.max_capsules = max_capsules
        self.query_read_limit, self.update_read_limit = query_read_limit, update_read_limit
        self._model = model
        self._rules = frontend_rule_bytes()
        self._model_record = self._parameter_record() if model is not None else {
            "parameter_count": 0, "parameter_bytes": 0, "buffer_bytes": 0,
            "sha256": None, "profile": "exact-binary32"}
        self._capsules = {}
        self._last_seq = -1
        self._operations = 0
        self._last_digest = None
        self._last_receipt = None
        self._totals = {"accepted": 0, "refused": 0, "invalidated": 0,
                        "answered": 0, "evicted": 0, "read_bytes": 0}
        self._configuration_digest = hashlib.sha256(canonical(
            [self.backend, self.replay, self._configuration()])).hexdigest()
        self._budgeted_size = self._size(self._image(), self._capsules)
        if self._budgeted_size > max_bytes:
            raise MemoryRefusal("infeasible_fixed_overhead")

    def _parameter_record(self):
        import torch
        from torch import nn
        from .fact_local_memory import FactLocalMemory, RelationReader
        from .neural import NeuralMemory
        model = self._model
        if (type(model) is not FactLocalMemory or type(model.writer) is not NeuralMemory
                or type(model.combiner) is not RelationReader):
            raise MemoryRefusal("unsupported_model")
        writer = model.writer
        if (writer.capacity != 4 or writer.feature_dim != 64 or writer.output_dim != 8
                or writer.writer_mode != "rank_one"
                or writer.reader_feature_mode != "cue_only64"):
            raise MemoryRefusal("unsupported_model_profile")
        for network in (writer.reader, writer.writer):
            if (type(network) is not nn.Sequential or len(network) != 3
                    or tuple(type(layer) for layer in network) != (nn.Linear, nn.ReLU, nn.Linear)):
                raise MemoryRefusal("unsupported_network")
        if any(module.training or module._forward_hooks or module._forward_pre_hooks
               or module._backward_hooks for module in model.modules()):
            raise MemoryRefusal("model_not_frozen")
        digest = hashlib.sha256()
        count = size = 0
        for name, tensor in sorted(model.named_parameters()):
            if (tensor.requires_grad or tensor.grad is not None or tensor.device.type != "cpu"
                    or tensor.dtype != torch.float32 or not bool(torch.isfinite(tensor).all())):
                raise MemoryRefusal("model_not_frozen")
            raw = tensor.detach().contiguous().numpy().tobytes()
            digest.update(canonical([name, list(tensor.shape), str(tensor.dtype)]))
            digest.update(raw)
            count += tensor.numel()
            size += len(raw)
        buffer_bytes = sum(t.numel() * t.element_size() for t in model.buffers())
        if count != MODEL_PARAMETER_COUNT or size != MODEL_PARAMETER_BYTES or buffer_bytes:
            raise MemoryRefusal("unsupported_parameter_scope")
        digest.update(canonical({name: getattr(writer, name) for name in
            ("reader_feature_mode", "reader_squared_norm_min", "direction_cap", "epsilon",
             "writer_mode", "matrix_update_cap")}))
        return {"parameter_count": count, "parameter_bytes": size, "buffer_bytes": 0,
                "sha256": digest.hexdigest(), "profile": "cue_only64"}

    def _verify(self, meter):
        if self._model is not None:
            meter.charge(self._model_record["parameter_bytes"], "parameter_verification")
            meter.calls["model_verifications"] += 1
            if self._parameter_record() != self._model_record:
                raise MemoryRefusal("model_changed")

    @staticmethod
    def _features(fact, after=False):
        import torch
        result = torch.zeros(64, dtype=torch.float32)
        result[fact] = 1
        if after:
            result[32 + fact] = 1
        return result

    def _write(self, fact, value, event_type, meter):
        meter.calls["writer_attempts"] += 1
        if self.backend == "exact":
            meter.calls["exact_writes"] += 1
            state = struct.pack("<f", f32(value))
            accepted = value != 0
            prediction = 0.0
        else:
            import torch
            meter.charge(self._model_record["parameter_bytes"], "model_invocation")
            meter.charge(128, "fast_state_write")
            with torch.inference_mode():
                state = torch.zeros(4, 8, dtype=torch.float32)
                features = self._features(fact)
                target = torch.full((8,), float("nan"), dtype=torch.float32)
                target[0] = value
                mask = torch.tensor([True] + [False] * 7)
                if self.backend == "learned":
                    meter.calls["model_writes"] += 1
                    result = self._model.writer.write(state, features, target, mask,
                        reliability=1.0, event_type=event_type, writer_features=features)
                    if not result.accepted and result.reason != "zero_innovation":
                        raise MemoryRefusal("writer_" + result.reason)
                    prediction = float(result.prediction[0]) if result.prediction is not None else 0.0
                    accepted, state = result.accepted, result.state
                else:
                    meter.calls["minimum_norm_writes"] += 1
                    address = self._model.writer.address(features)
                    norm = address.square().sum()
                    if not bool(torch.isfinite(norm)) or not bool(norm > 0):
                        raise MemoryRefusal("invalid_reader")
                    prediction_vector = address @ state
                    innovation = torch.zeros(8, dtype=torch.float32)
                    innovation[0] = target[0] - prediction_vector[0]
                    accepted = bool(innovation[0] != 0)
                    state = state + torch.outer(address, innovation) / norm
                    prediction = float(prediction_vector[0])
                if not bool(torch.isfinite(state).all()):
                    raise MemoryRefusal("nonfinite_state")
                state = state.detach().contiguous().numpy().tobytes()
        meter.calls["writer_accepted" if accepted else "writer_noops"] += 1
        return state, {"fact": "A" if fact == 0 else "B", "accepted": bool(accepted),
                       "reason": "accepted" if accepted else "zero_innovation",
                       "prediction_bits": bits(prediction), "target_bits": bits(value),
                       "mask": [True] + [False] * 7,
                       "missing_targets": [None] * 7,
                       "prediction_before_target_consumption": True}

    def _read_state(self, state, fact, meter):
        meter.charge(len(state), "fast_state_read")
        if self.backend == "exact":
            meter.calls["exact_reads"] += 1
            return struct.unpack("<f", state)[0]
        import torch
        meter.charge(self._model_record["parameter_bytes"], "model_invocation")
        meter.calls["model_reads"] += 1
        with torch.inference_mode():
            tensor = torch.tensor(struct.unpack("<32f", state), dtype=torch.float32).reshape(4, 8)
            value = float(self._model.writer.read(tensor, self._features(fact, after=True))[0])
        return f32(value)

    def _reconstruct(self, source, meter):
        """Reconstruct one capsule from its observed support, with a traced read."""
        meter.charge(WORKSPACE_BYTES, "replay_support_reservation")
        a, wa = self._write(0, f32(source.latest_start / NORMALIZER), "observation", meter)
        actual_a = self._read_state(a, 0, meter)
        target_b = f32(actual_a - f32(source.offset / NORMALIZER))
        b, wb = self._write(1, target_b, "observation", meter)
        meter.calls["replayed_capsules"] += 1
        return replace(source, states=(a, b), writes=(wa, wb), derivation={
            "program": PROGRAM, "reads": [{"fact": "A", "source_version": source.version,
                "source_arrival_seq": source.latest_seq, "value_bits": bits(actual_a)}],
            "offset_observed_minutes": source.offset, "target_bits": bits(target_b)})

    def _full_reference(self, proposed, meter):
        """Independent all-capsule reconstruction, no selective-update dispatch.

        Unchanged results are checked then discarded one at a time. The existing
        live bank remains immutable; only the requested capsule is published.
        """
        for key in sorted(self._capsules, key=lambda k: (self._capsules[k].inserted, k)):
            if key == proposed.key:
                continue
            old = self._capsules[key]
            rebuilt = self._reconstruct(old, meter)
            if (rebuilt.states != old.states or rebuilt.derivation != old.derivation
                    or rebuilt.writes != old.writes):
                raise MemoryRefusal("full_rebuild_mismatch")
            del rebuilt
        return self._reconstruct(proposed, meter)

    def _configuration(self):
        return {"max_bytes": self.max_bytes, "max_capsules": self.max_capsules,
                "max_operations": MAX_OPERATIONS, "query_read_limit": self.query_read_limit,
                "update_read_limit": self.update_read_limit, "normalizer": NORMALIZER,
                "candidate_workspace_reserved_bytes": WORKSPACE_BYTES,
                "transport_receipt_reserved_bytes": TRANSPORT_BYTES,
                "header_reserved_bytes": HEADER_BYTES,
                "control_read_reservation": CONTROL_READ_RESERVE,
                "registry_entry_read_reservation": REGISTRY_ENTRY_READ_RESERVE,
                "candidate_metadata_growth_bound": CANDIDATE_METADATA_GROWTH_BOUND,
                "eviction": "LRU(touched,inserted,normalized_name)",
                "history": "first retained observation of current admission episode",
                "features": "e0/e1 plus prior same-fact cue mean; singleton replay has zero prior",
                "accounting": "capsule-list JSON + fast-state bytes + rules + parameters + 4096 header + 4096 workspace"}

    def _image(self, *, capsules=None, receipt=None, seq=None, digest=None, operations=None, totals=None,
               meter=None):
        capsules = self._capsules if capsules is None else capsules
        records = []
        for key in sorted(capsules):
            if meter is not None:
                meter.charge(WORKSPACE_BYTES, "image_record_scan_reservation")
            record = capsules[key].record()
            records.append(record)
        return {"schema_id": SCHEMA, "backend": self.backend, "replay": self.replay,
                "configuration": self._configuration(), "model": self._model_record,
                "configuration_sha256": self._configuration_digest,
                "frontend_rule_sha256": hashlib.sha256(self._rules).hexdigest(),
                "last_arrival_seq": self._last_seq if seq is None else seq,
                "operations": self._operations if operations is None else operations,
                "last_operation_digest": self._last_digest if digest is None else digest,
                "last_receipt": self._last_receipt if receipt is None else receipt,
                "totals": self._totals if totals is None else totals,
                "capsules": records}

    def _size(self, image, capsules):
        header = {**image, "capsules": []}
        if len(canonical(header)) > HEADER_BYTES:
            raise MemoryRefusal("header_budget")
        return (len(canonical(image["capsules"])) + len(self._rules) + self._model_record["parameter_bytes"]
                + sum(sum(map(len, capsule.states)) for capsule in capsules.values()) + WORKSPACE_BYTES
                + HEADER_BYTES)

    def state_bytes(self):
        """Conservative charged envelope, including the explicit workspace reserve."""
        return self._budgeted_size

    def save_image(self):
        """Export only currently retained state; no history or evicted sidecar."""
        return canonical(self._image())

    def snapshot(self):
        image = self._image()
        raw = canonical(image)
        return json.loads(canonical({**image, "budgeted_bytes": self._size(image, self._capsules),
                "retained_bytes_excluding_workspace": self._size(image, self._capsules) - WORKSPACE_BYTES,
                "canonical_image_bytes": len(raw), "frontend_rule_bytes": len(self._rules),
                "fast_state_bytes": sum(sum(map(len, c.states)) for c in self._capsules.values()),
                "image_sha256": hashlib.sha256(raw).hexdigest()}))

    @classmethod
    def _restore_checked(cls, image, *, expected_sha256, model=None):
        """Restore a pinned current image; no archive or replay/model fitting.

        The caller authenticates the image digest, as it authenticates a frozen
        checkpoint. Restoration checks the frontend, configuration, model, byte
        envelope and finite state representation before returning the controller.
        """
        if (type(image) is not bytes or len(image) > 262144
                or hashlib.sha256(image).hexdigest() != expected_sha256):
            raise MemoryRefusal("image_digest")
        data = json.loads(image)
        if data.get("schema_id") != SCHEMA or canonical(data) != image:
            raise MemoryRefusal("image_schema")
        if (type(data["operations"]) is not int or not 0 <= data["operations"] <= MAX_OPERATIONS
                or type(data["last_arrival_seq"]) is not int
                or not -1 <= data["last_arrival_seq"] < 2**63
                or (data["operations"] == 0) != (data["last_arrival_seq"] == -1)
                or type(data["capsules"]) is not list):
            raise MemoryRefusal("image_transport")
        config = data["configuration"]
        restored = cls(backend=data["backend"], max_bytes=config["max_bytes"], model=model,
            replay=data["replay"], max_capsules=config["max_capsules"],
            query_read_limit=config["query_read_limit"], update_read_limit=config["update_read_limit"])
        if (config != restored._configuration() or data["model"] != restored._model_record
                or data["configuration_sha256"] != restored._configuration_digest
                or data["frontend_rule_sha256"] != hashlib.sha256(restored._rules).hexdigest()):
            raise MemoryRefusal("image_identity")
        from .scheduling_language import normalize_name
        capsules = {}
        for record in data["capsules"]:
            values = dict(record)
            values["states"] = tuple(bytes.fromhex(state) for state in values["states"])
            values["writes"] = tuple(values["writes"])
            capsule = _Capsule(**values)
            expected_state_bytes = 4 if restored.backend == "exact" else 128
            integers = (capsule.original_start, capsule.latest_start, capsule.offset, capsule.original_seq,
                        capsule.latest_seq, capsule.version, capsule.inserted, capsule.touched)
            if (capsule.key in capsules or normalize_name(capsule.display_name) != capsule.key
                    or any(type(number) is not int for number in integers)
                    or len(capsule.states) != 2 or any(len(s) != expected_state_bytes for s in capsule.states)
                    or not 0 <= capsule.original_start <= 1439 or not 0 <= capsule.latest_start <= 1439
                    or not 0 <= capsule.offset <= 180 or capsule.latest_start < capsule.offset
                    or not 1 <= capsule.version <= data["operations"]
                    or capsule.inserted != capsule.original_seq
                    or not 0 <= capsule.inserted <= capsule.latest_seq <= capsule.touched <= data["last_arrival_seq"]):
                raise MemoryRefusal("image_capsule")
            if capsule.version == 1 and (capsule.latest_start != capsule.original_start
                    or capsule.latest_seq != capsule.original_seq or capsule.latest_digest != capsule.original_digest
                    or capsule.latest_text is not None):
                raise MemoryRefusal("image_source_version")
            if capsule.version > 1 and capsule.latest_seq <= capsule.original_seq:
                raise MemoryRefusal("image_source_version")
            for digest in (capsule.original_digest, capsule.latest_digest):
                if type(digest) is not str or len(digest) != 64 or len(bytes.fromhex(digest)) != 32:
                    raise MemoryRefusal("image_source_digest")
            for state in capsule.states:
                if not all(math.isfinite(x) for x in struct.unpack("<" + "f" * (len(state) // 4), state)):
                    raise MemoryRefusal("image_state")
            if restored.backend == "exact":
                if capsule.original_text is not None or capsule.latest_text is not None:
                    raise MemoryRefusal("image_exact_support")
            else:
                if capsule.version > 1 and capsule.latest_text is None:
                    raise MemoryRefusal("image_latest_support")
                original = parse_note(capsule.original_text)
                if (original.kind != "observation" or original.entity_key != capsule.key
                        or original.start != capsule.original_start
                        or original.preparation_minutes != capsule.offset
                        or hashlib.sha256(capsule.original_text.encode("ascii")).hexdigest() != capsule.original_digest):
                    raise MemoryRefusal("image_original_support")
                if capsule.latest_text is not None:
                    latest = parse_note(capsule.latest_text)
                    if (latest.kind != "correction" or latest.entity_key != capsule.key
                            or latest.start != capsule.latest_start
                            or hashlib.sha256(capsule.latest_text.encode("ascii")).hexdigest() != capsule.latest_digest):
                        raise MemoryRefusal("image_latest_support")
            capsules[capsule.key] = capsule
        if len(capsules) > restored.max_capsules or not 0 <= data["operations"] <= MAX_OPERATIONS:
            raise MemoryRefusal("image_limits")
        restored._capsules = capsules
        restored._last_seq, restored._operations = data["last_arrival_seq"], data["operations"]
        restored._last_digest, restored._last_receipt = data["last_operation_digest"], data["last_receipt"]
        restored._totals = data["totals"]
        if len(canonical(restored._last_receipt)) > TRANSPORT_BYTES:
            raise MemoryRefusal("image_receipt")
        restored._budgeted_size = restored._size(restored._image(), capsules)
        if restored._budgeted_size > restored.max_bytes or restored.save_image() != image:
            raise MemoryRefusal("image_budget")
        return restored

    @classmethod
    def restore(cls, image, *, expected_sha256, model=None):
        """Restore only an authenticated image with strict bounded representation."""
        try:
            return cls._restore_checked(image, expected_sha256=expected_sha256, model=model)
        except MemoryRefusal:
            raise
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, struct.error) as error:
            raise MemoryRefusal("image_schema") from error

    from_image = restore

    def _begin(self, text, arrival_seq, kind, meter):
        if type(arrival_seq) is not int or not 0 <= arrival_seq < 2**63:
            raise MemoryRefusal("invalid_arrival_sequence")
        if type(text) is not str:
            raise MemoryRefusal("invalid_text")
        if len(text) > (384 if kind == "observe" else 192):
            raise MemoryRefusal("text_too_long")
        digest = hashlib.sha256(canonical([kind, text, arrival_seq])).hexdigest()
        if arrival_seq == self._last_seq and digest == self._last_digest:
            meter.charge(TRANSPORT_BYTES, "duplicate_receipt_reservation")
            return digest, json.loads(canonical(self._last_receipt))
        if arrival_seq <= self._last_seq:
            raise MemoryRefusal("nonmonotone_arrival")
        if self._operations >= MAX_OPERATIONS:
            raise MemoryRefusal("operation_limit")
        # Conservative fixed charge covers bounded transport finalization and
        # (only on invalidation) one already-validated capsule deletion. It is a
        # logical-read reservation, not a measured hardware-memory-traffic claim.
        meter.charge(CONTROL_READ_RESERVE, "transport_finalization_reservation")
        if hashlib.sha256(canonical([self.backend, self.replay, self._configuration()])).hexdigest() != self._configuration_digest:
            raise MemoryRefusal("configuration_changed")
        meter.charge(len(self._rules), "frontend_rules")
        meter.charge(self.max_capsules * REGISTRY_ENTRY_READ_RESERVE, "name_registry_reservation")
        self._verify(meter)
        return digest, None

    def _receipt(self, status, reason, seq, meter, *, key=None, evicted=(), **extra):
        return {"status": status, "reason": reason, "arrival_seq": seq, "entity_key": key,
                "evicted": list(evicted), "dropped": [key] if status == "INVALIDATED" else [],
                "read_bytes": meter.used if meter is not None else 0,
                "read_breakdown": dict(meter.parts) if meter is not None else {},
                "calls": dict(meter.calls) if meter is not None else {},
                "peak_candidate_bytes": WORKSPACE_BYTES, **extra}

    def _publish(self, capsules, receipt, seq, digest, meter=None, single_key=None):
        """Publish metadata and capsule changes together after all caps pass."""
        totals = dict(self._totals)
        counter = {"ACCEPTED": "accepted", "ANSWERED": "answered", "REFUSED": "refused",
                   "INVALIDATED": "invalidated"}[receipt["status"]]
        totals[counter] += 1
        totals["evicted"] += len(receipt["evicted"])
        totals["read_bytes"] += receipt["read_bytes"]
        # A bounded transport receipt remembers only the latest operation, never
        # a set of evicted names. Public eviction details are output-only.
        stored_receipt = json.loads(canonical(receipt))
        stored_receipt["evicted_count"] = len(stored_receipt.pop("evicted"))
        stored_receipt["dropped_count"] = len(stored_receipt.pop("dropped"))
        if stored_receipt["status"] == "INVALIDATED":
            stored_receipt["entity_key"] = None
        if len(canonical(stored_receipt)) > TRANSPORT_BYTES:
            raise MemoryRefusal("transport_receipt_budget")
        if meter is None:
            # Refusal/fail-closed finalization never rescans the retained bank.
            # Header reads and one deleted record fit the precharged reservation.
            image = self._image(capsules={}, receipt=stored_receipt, seq=seq, digest=digest,
                                operations=self._operations + 1, totals=totals)
            if len(canonical(image)) > HEADER_BYTES:
                raise MemoryRefusal("header_budget")
            removed = set(self._capsules) - set(capsules)
            if len(removed) > 1 or set(capsules) - set(self._capsules):
                raise MemoryRefusal("unsupported_control_commit")
            size = self._budgeted_size
            if removed:
                old = self._capsules[next(iter(removed))]
                size -= (len(canonical(old.record())) + sum(map(len, old.states))
                         + (1 if len(self._capsules) > 1 else 0))
        elif single_key is not None:
            # A query changes only its selected capsule's LRU tick. Updating a
            # cached byte bill must not read or copy unrelated retained facts.
            meter.charge(2 * WORKSPACE_BYTES, "query_commit_record_reservation")
            old, new = self._capsules[single_key], capsules[single_key]
            size = self._budgeted_size + len(canonical(new.record())) - len(canonical(old.record()))
            size += sum(map(len, new.states)) - sum(map(len, old.states))
            image = self._image(capsules={}, receipt=stored_receipt, seq=seq, digest=digest,
                                operations=self._operations + 1, totals=totals)
        else:
            image = self._image(capsules=capsules, receipt=stored_receipt, seq=seq, digest=digest,
                                operations=self._operations + 1, totals=totals, meter=meter)
        if meter is not None:
            # Retained records were scanned above; the image is now transient.
            # Every capsule in the image was already copied under its 4096-byte
            # reservation. Precharge the subsequent serialization before access.
            meter.charge(HEADER_BYTES + WORKSPACE_BYTES * len(image["capsules"]),
                         "candidate_image_copy_reservation")
            receipt["read_bytes"], receipt["read_breakdown"] = meter.used, dict(meter.parts)
            stored_receipt["read_bytes"], stored_receipt["read_breakdown"] = meter.used, dict(meter.parts)
            totals["read_bytes"] = self._totals["read_bytes"] + meter.used
            image["last_receipt"], image["totals"] = stored_receipt, totals
            if len(canonical(stored_receipt)) > TRANSPORT_BYTES:
                raise MemoryRefusal("transport_receipt_budget")
            if single_key is None:
                size = self._size(image, capsules)
            elif len(canonical(image)) > HEADER_BYTES:
                raise MemoryRefusal("header_budget")
        if size > self.max_bytes:
            raise MemoryRefusal("retained_budget")
        self._capsules, self._last_receipt = capsules, stored_receipt
        self._last_seq, self._last_digest = seq, digest
        self._operations += 1
        self._totals = totals
        self._budgeted_size = size
        return json.loads(canonical({**receipt, "retained_bytes": size, "live_capsules": len(capsules)}))

    def _refuse(self, code, seq, meter, key=None, digest=None):
        # Invalid inputs update only bounded transport metadata, never facts/LRU.
        receipt = self._receipt("REFUSED", code, seq, meter, key=key)
        if (digest is not None and type(seq) is int and seq > self._last_seq
                and 0 <= seq < 2**63 and self._operations < MAX_OPERATIONS
                and meter.used >= CONTROL_READ_RESERVE):
            # Refusal consumes a transport sequence but does not touch facts/LRU.
            return self._publish(self._capsules, receipt, seq, digest)
        return {**receipt,
                "retained_bytes": self.state_bytes(), "live_capsules": len(self._capsules)}

    def observe(self, text, arrival_seq):
        meter = _Meter(self.update_read_limit)
        trusted = False
        note = None
        digest = None
        try:
            if type(text) is str and len(text) <= 384 and type(arrival_seq) is int:
                digest = hashlib.sha256(canonical(["observe", text, arrival_seq])).hexdigest()
            digest, duplicate = self._begin(text, arrival_seq, "observe", meter)
            if duplicate is not None:
                return {**duplicate, "duplicate": True, "read_bytes": meter.used,
                        "read_breakdown": dict(meter.parts), "calls": dict(meter.calls),
                        "evicted": [], "dropped": [], "retained_bytes": self.state_bytes(),
                        "live_capsules": len(self._capsules)}
            note = parse_note(text)
            old = self._capsules.get(note.entity_key)
            if note.kind == "correction":
                if old is None:
                    raise MemoryRefusal("missing_correction_support")
                meter.charge(WORKSPACE_BYTES, "correction_support_reservation")
                if note.expected_old != old.latest_start:
                    raise MemoryRefusal("correction_old_mismatch")
                trusted = True
                if note.start < old.offset:
                    raise MemoryRefusal("negative_preparation_start")
                prior_prediction = bits(self._read_state(old.states[0], 0, meter))
                source = replace(old, latest_start=note.start, latest_seq=arrival_seq,
                    latest_digest=hashlib.sha256(text.encode("ascii")).hexdigest(),
                    latest_text=text if self.backend != "exact" else None,
                    version=old.version + 1, touched=arrival_seq)
            else:
                prior_prediction = None
                if old is not None:
                    raise MemoryRefusal("observation_already_retained")
                source_digest = hashlib.sha256(text.encode("ascii")).hexdigest()
                state_size = 4 if self.backend == "exact" else 128
                source = _Capsule(note.entity_key, note.display_name, note.start, note.start,
                    note.preparation_minutes, arrival_seq, arrival_seq, 1, arrival_seq, arrival_seq,
                    source_digest, source_digest, text if self.backend != "exact" else None,
                    None, (bytes(state_size), bytes(state_size)), {}, ({}, {}))
            # Bound candidate representation before model work, independently of outputs.
            meter.charge(WORKSPACE_BYTES, "candidate_copy_reservation")
            prototype = source.record()
            prototype["derivation"], prototype["writes"] = {}, [{}, {}]
            candidate_bound = (len(canonical(prototype)) + CANDIDATE_METADATA_GROWTH_BOUND
                               + sum(map(len, source.states)))
            del prototype
            if candidate_bound > WORKSPACE_BYTES:
                raise MemoryRefusal("candidate_workspace")
            candidate = (self._full_reference(source, meter)
                         if self.replay == "full" and trusted else self._reconstruct(source, meter))
            if len(canonical(candidate.record())) + sum(map(len, candidate.states)) > WORKSPACE_BYTES:
                raise MemoryRefusal("candidate_workspace")
            proposed = dict(self._capsules)
            proposed[candidate.key] = candidate
            evicted = []
            victims = sorted((c for c in proposed.values() if c.key != candidate.key),
                             key=lambda c: (c.touched, c.inserted, c.key))
            meter.charge(WORKSPACE_BYTES * len(self._capsules), "retention_accounting_scan_reservation")
            while True:
                receipt = self._receipt("ACCEPTED", "correction" if trusted else "observation",
                                       arrival_seq, meter, key=candidate.key, evicted=evicted,
                                       source_version=candidate.version,
                                       live_prediction_bits=prior_prediction,
                                       live_prediction_role="pre_update_backend" if trusted else "not_yet_stored",
                                       prediction_before_fast_write=True)
                # Include the prospective receipt/counters before deciding eviction.
                totals = dict(self._totals)
                totals["accepted"] += 1
                totals["evicted"] += len(evicted)
                totals["read_bytes"] += meter.used
                image = self._image(capsules=proposed, receipt=receipt, seq=arrival_seq,
                    digest=digest, operations=self._operations + 1, totals=totals, meter=meter)
                if len(proposed) <= self.max_capsules and self._size(image, proposed) <= self.max_bytes:
                    break
                if not victims:
                    raise MemoryRefusal("retained_budget")
                victim = victims.pop(0)
                del proposed[victim.key]
                evicted.append(victim.key)
            return self._publish(proposed, receipt, arrival_seq, digest, meter)
        except (MemoryRefusal, LanguageRefusal, ValueError, RuntimeError) as error:
            code = getattr(error, "code", "numerical_failure")
            if trusted and note is not None:
                proposed = dict(self._capsules)
                proposed.pop(note.entity_key, None)
                receipt = self._receipt("INVALIDATED", code, arrival_seq, meter, key=note.entity_key)
                return self._publish(proposed, receipt, arrival_seq, digest)
            return self._refuse(code, arrival_seq, meter,
                                None if note is None else note.entity_key, digest)

    def ask(self, text, arrival_seq):
        meter = _Meter(self.query_read_limit)
        digest = None
        try:
            if type(text) is str and len(text) <= 192 and type(arrival_seq) is int:
                digest = hashlib.sha256(canonical(["ask", text, arrival_seq])).hexdigest()
            digest, duplicate = self._begin(text, arrival_seq, "ask", meter)
            if duplicate is not None:
                return {**duplicate, "duplicate": True, "read_bytes": meter.used,
                        "read_breakdown": dict(meter.parts), "calls": dict(meter.calls),
                        "evicted": [], "dropped": [], "retained_bytes": self.state_bytes(),
                        "live_capsules": len(self._capsules)}
            query = resolve_question(text, tuple(self._capsules))
            capsule = self._capsules[query.entity_key]
            meter.charge(WORKSPACE_BYTES, "query_capsule_reservation")
            if query.field == "original_start":
                minutes = float(capsule.original_start)
                role = "historical_source_current_admission"
                encoded_bits = None
                version = 1
            else:
                fact = 0 if query.field == "current_start" else 1
                value = self._read_state(capsule.states[fact], fact, meter)
                minutes = value * NORMALIZER
                encoded_bits, version = bits(value), capsule.version
                role = "backend_current"
            rounded = int(math.floor(minutes + 0.5))
            if not 0 <= rounded <= 1439:
                raise MemoryRefusal("invalid_time_readout")
            receipt = self._receipt("ANSWERED", "available", arrival_seq, meter,
                key=capsule.key, field=query.field, value_minutes=minutes,
                rendered_time=f"{rounded // 60:02d}:{rounded % 60:02d}",
                encoded_bits=encoded_bits, evidence_role=role, source_version=version)
            proposed = dict(self._capsules)
            proposed[capsule.key] = replace(capsule, touched=arrival_seq)
            return self._publish(proposed, receipt, arrival_seq, digest, meter, single_key=capsule.key)
        except (MemoryRefusal, LanguageRefusal, ValueError, RuntimeError) as error:
            return self._refuse(getattr(error, "code", "numerical_failure"), arrival_seq, meter, digest=digest)

