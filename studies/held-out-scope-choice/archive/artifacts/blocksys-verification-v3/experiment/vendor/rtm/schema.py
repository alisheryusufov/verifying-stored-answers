"""Immutable observation records; timestamps are integer UTC nanoseconds.

Small fixtures use logical integer nanoseconds, never wall-clock claims. Validity
and availability are independent; intervals use an exclusive valid_until.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, fields
from enum import StrEnum
from numbers import Real


class Role(StrEnum):
    SOURCE_WRITE = "SOURCE_WRITE"
    QUERY_LABEL = "QUERY_LABEL"
    UNVERIFIED = "UNVERIFIED"


class Partition(StrEnum):
    TRAIN = "TRAIN"
    DEV = "DEV"
    GUARD = "GUARD"
    FINAL = "FINAL"


class EventType(StrEnum):
    OBSERVATION = "observation"
    CORRECTION = "correction"
    WORLD_CHANGE = "world_change"
    RETRACTION = "retraction"


class SealedPartitionError(ValueError):
    """Final evaluation records cannot enter the implementation's live APIs."""


def canonical_json(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _integer(name: str, value: int, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def _metadata(value, name):
    items = tuple(value.items()) if isinstance(value, dict) else tuple(value)
    if any(
        not isinstance(item, (tuple, list))
        or len(item) != 2
        or not all(isinstance(x, str) for x in item)
        for item in items
    ):
        raise ValueError(f"{name} must contain string key/value pairs")
    if len({item[0] for item in items}) != len(items):
        raise ValueError(f"{name} has duplicate keys")
    return tuple(sorted(tuple(item) for item in items))


@dataclass(frozen=True)
class Event:
    event_id: str
    version: int
    arrival_seq: int
    available_at: int
    valid_from: int
    role: Role
    partition: Partition
    cue: tuple[float, ...]
    target: tuple[float, ...]
    mask: tuple[bool, ...]
    evidence_id: str
    reliability: float = 1.0
    context: tuple[tuple[str, str], ...] = ()
    provenance: tuple[tuple[str, str], ...] = ()
    valid_until: int | None = None
    event_type: EventType = EventType.OBSERVATION

    def __post_init__(self):
        for name in ("event_id", "evidence_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a nonempty string")
        for name in ("version", "arrival_seq"):
            _integer(name, getattr(self, name), 1)
        for name in ("available_at", "valid_from"):
            _integer(name, getattr(self, name))
        if self.valid_until is not None:
            _integer("valid_until", self.valid_until)
            if self.valid_until <= self.valid_from:
                raise ValueError("valid_until must follow valid_from")
        for name, kind in (("role", Role), ("partition", Partition), ("event_type", EventType)):
            if not isinstance(getattr(self, name), kind):
                raise TypeError(f"{name} must be {kind.__name__}")
        cue, target, mask = tuple(self.cue), tuple(self.target), tuple(self.mask)
        if not cue or not target or len(target) != len(mask):
            raise ValueError("nonempty cue and equal nonempty target/mask dimensions required")
        if any(type(x) is not bool for x in mask):
            raise TypeError("mask entries must be booleans")
        if any(not isinstance(x, Real) or isinstance(x, bool) or not math.isfinite(x) for x in cue):
            raise ValueError("cue must contain finite numbers")
        if any(not isinstance(x, Real) or isinstance(x, bool) for x in target):
            raise TypeError("target storage must contain numbers")
        if any(observed and not math.isfinite(x) for x, observed in zip(target, mask, strict=True)):
            raise ValueError("observed target must be finite")
        if (
            not isinstance(self.reliability, Real)
            or isinstance(self.reliability, bool)
            or not math.isfinite(self.reliability)
            or not 0 <= self.reliability <= 1
        ):
            raise ValueError("reliability must be finite in [0, 1]")
        object.__setattr__(self, "cue", tuple(float(x) for x in cue))
        object.__setattr__(self, "target", tuple(float(x) for x in target))
        object.__setattr__(self, "mask", mask)
        object.__setattr__(self, "reliability", float(self.reliability))
        object.__setattr__(self, "context", _metadata(self.context, "context"))
        object.__setattr__(self, "provenance", _metadata(self.provenance, "provenance"))

    @property
    def identity(self) -> tuple[str, int]:
        return self.event_id, self.version

    def to_dict(self) -> dict:
        record = {field.name: getattr(self, field.name) for field in fields(self)}
        record.update(
            role=self.role.value,
            partition=self.partition.value,
            event_type=self.event_type.value,
            cue=list(self.cue),
            mask=list(self.mask),
            target=[
                x if observed else None for x, observed in zip(self.target, self.mask, strict=True)
            ],
            context=dict(self.context),
            provenance=dict(self.provenance),
        )
        return record

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    @property
    def payload_hash(self) -> str:
        """Hash of canonical structured evidence, distinct from an optional raw payload."""
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(cls, record: dict) -> Event:
        if not isinstance(record, dict) or set(record) - {f.name for f in fields(cls)}:
            raise ValueError("unrecognized event fields")
        values = dict(record)
        try:
            values["role"] = Role(values["role"])
            values["partition"] = Partition(values["partition"])
            values["event_type"] = EventType(values.get("event_type", "observation"))
            target, mask = values["target"], values["mask"]
            if len(target) != len(mask) or any(
                x is None and observed for x, observed in zip(target, mask, strict=True)
            ):
                raise ValueError("observed targets cannot be null")
            values["target"] = tuple(float("nan") if x is None else x for x in target)
            return cls(**values)
        except (KeyError, TypeError) as exc:
            raise ValueError("incomplete or malformed event record") from exc

    @classmethod
    def from_json(cls, value: str) -> Event:
        def no_constant(token):
            raise ValueError(f"nonstandard JSON constant {token}")

        return cls.from_dict(json.loads(value, parse_constant=no_constant))
