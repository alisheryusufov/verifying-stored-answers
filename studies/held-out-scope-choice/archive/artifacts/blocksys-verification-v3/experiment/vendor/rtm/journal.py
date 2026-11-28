"""Append-only SQLite evidence and lineage-specific applied-status records."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .schema import Event, Partition, Role, SealedPartitionError


class JournalConflict(ValueError):
    pass


@dataclass(frozen=True)
class AppendReceipt:
    arrival_seq: int
    duplicate: bool
    payload_hash: str


@dataclass(frozen=True)
class SourceHeader:
    """Public replay metadata; target, mask and payload identity are absent."""

    identity: tuple[str, int]
    role: Role
    partition: Partition
    arrival_seq: int
    available_at: int
    cue: tuple[float, ...]


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path)
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=FULL")
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS payloads (
                hash TEXT PRIMARY KEY, body BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT NOT NULL, version INTEGER NOT NULL,
                arrival_seq INTEGER NOT NULL UNIQUE, record_json TEXT NOT NULL,
                payload_hash TEXT NOT NULL REFERENCES payloads(hash),
                PRIMARY KEY(event_id, version));
            CREATE TABLE IF NOT EXISTS applied (
                lineage TEXT NOT NULL, event_id TEXT NOT NULL, version INTEGER NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY(lineage,event_id,version),
                FOREIGN KEY(event_id,version) REFERENCES events(event_id,version));
        """)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self._connection.close()

    def append(self, event: Event, payload: bytes | None = None) -> AppendReceipt:
        if not isinstance(event, Event):
            raise TypeError("only validated Event records can be appended")
        if event.partition == Partition.FINAL:
            raise SealedPartitionError("FINAL ingestion is sealed")
        record = event.to_json()
        payload = record.encode("utf-8") if payload is None else payload
        if not isinstance(payload, bytes):
            raise TypeError("raw payload must be bytes")
        digest = hashlib.sha256(payload).hexdigest()
        with self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            previous = self._connection.execute(
                "SELECT arrival_seq,record_json,payload_hash FROM events "
                "WHERE event_id=? AND version=?",
                event.identity,
            ).fetchone()
            if previous:
                if previous[1:] != (record, digest):
                    raise JournalConflict("immutable event/version payload conflict")
                return AppendReceipt(previous[0], True, digest)
            watermark = self._connection.execute(
                "SELECT COALESCE(MAX(arrival_seq),0) FROM events"
            ).fetchone()[0]
            if event.arrival_seq <= watermark:
                raise JournalConflict("arrival sequence must increase")
            self._connection.execute(
                "INSERT OR IGNORE INTO payloads VALUES (?,?)", (digest, payload)
            )
            self._connection.execute(
                "INSERT INTO events VALUES (?,?,?,?,?)",
                (*event.identity, event.arrival_seq, record, digest),
            )
        return AppendReceipt(event.arrival_seq, False, digest)

    def get_payload(self, digest: str) -> bytes:
        row = self._connection.execute(
            "SELECT body FROM payloads WHERE hash=?", (digest,)
        ).fetchone()
        if row is None:
            raise KeyError(digest)
        body = bytes(row[0])
        if hashlib.sha256(body).hexdigest() != digest:
            raise JournalConflict("corrupt content-addressed payload")
        return body

    def get(self, identity: tuple[str, int]) -> Event:
        row = self._connection.execute(
            "SELECT record_json FROM events WHERE event_id=? AND version=?", identity
        ).fetchone()
        if row is None:
            raise KeyError(identity)
        return Event.from_json(row[0])

    @staticmethod
    def _source_partition(partition):
        if not isinstance(partition, Partition):
            raise ValueError("source partition must be an explicit Partition")
        if partition == Partition.FINAL:
            raise SealedPartitionError("FINAL source lookup is sealed")

    @staticmethod
    def _source_record(row, partition):
        event_id, version, arrival_seq, record_json = row
        event = Event.from_json(record_json)
        if (
            event.identity != (event_id, version)
            or event.arrival_seq != arrival_seq
            or event.role != Role.SOURCE_WRITE
            or event.partition != partition
        ):
            raise JournalConflict("source record differs from its indexed journal identity")
        return event

    def get_source(self, identity: tuple[str, int], *, partition: Partition) -> Event:
        """Hydrate only a strictly keyed, same-partition SOURCE_WRITE record.

        SQL metadata gates excluded roles/partitions before Event parsing can
        inspect their targets. The archive-oriented ``get`` API is unchanged.
        """
        if (
            type(identity) is not tuple or len(identity) != 2
            or type(identity[0]) is not str or not identity[0].strip()
            or type(identity[1]) is not int or identity[1] < 1
        ):
            raise ValueError("source identity requires a nonempty string and positive integer version")
        self._source_partition(partition)
        row = self._connection.execute(
            "SELECT event_id,version,arrival_seq,record_json FROM events "
            "WHERE event_id=? AND version=? "
            "AND json_extract(record_json,'$.role')=? "
            "AND json_extract(record_json,'$.partition')=?",
            (*identity, Role.SOURCE_WRITE.value, partition.value),
        ).fetchone()
        if row is None:
            raise KeyError(identity)
        return self._source_record(row, partition)

    def get_source_header(self, identity: tuple[str, int], *, partition: Partition) -> SourceHeader:
        """Select only source metadata, including for a not-yet-revealed source.

        JSON types are checked before conversion so SQL's bool/integer or
        real/integer aliases cannot impersonate an indexed source identity.
        No complete record, target, mask or target-derived hash is selected.
        """
        if (
            type(identity) is not tuple or len(identity) != 2
            or type(identity[0]) is not str or not identity[0].strip()
            or type(identity[1]) is not int or identity[1] < 1
        ):
            raise ValueError("source identity requires a nonempty string and positive integer version")
        self._source_partition(partition)
        row = self._connection.execute(
            "SELECT event_id,version,arrival_seq,"
            "json_type(record_json,'$.event_id'),json_extract(record_json,'$.event_id'),"
            "json_type(record_json,'$.version'),json_extract(record_json,'$.version'),"
            "json_type(record_json,'$.arrival_seq'),json_extract(record_json,'$.arrival_seq'),"
            "json_type(record_json,'$.available_at'),json_extract(record_json,'$.available_at'),"
            "json_type(record_json,'$.cue'),json_extract(record_json,'$.cue'),"
            "json_type(record_json,'$.role'),json_type(record_json,'$.partition') "
            "FROM events WHERE event_id=? AND version=? "
            "AND json_extract(record_json,'$.role')=? "
            "AND json_extract(record_json,'$.partition')=?",
            (*identity, Role.SOURCE_WRITE.value, partition.value),
        ).fetchone()
        if row is None:
            raise KeyError(identity)
        (event_id, version, arrival_seq, id_type, public_id, version_type, public_version,
         arrival_type, public_arrival, available_type, available_at, cue_type, cue_json,
         role_type, partition_type) = row
        if (
            id_type != "text" or type(public_id) is not str or not public_id.strip()
            or version_type != "integer" or type(public_version) is not int or public_version < 1
            or arrival_type != "integer" or type(public_arrival) is not int or public_arrival < 1
            or available_type != "integer" or type(available_at) is not int or available_at < 0
            or cue_type != "array" or role_type != "text" or partition_type != "text"
        ):
            raise ValueError("Malformed public source header JSON types")
        if (public_id, public_version, public_arrival) != (event_id, version, arrival_seq):
            raise JournalConflict("source header differs from its indexed journal identity")
        cue = json.loads(cue_json)
        if not cue or any(type(value) not in (int, float) for value in cue):
            raise ValueError("Public source cue requires finite numeric coordinates")
        try:
            finite = all(math.isfinite(value) for value in cue)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError("Public source cue requires finite numeric coordinates")
        return SourceHeader((public_id, public_version), Role.SOURCE_WRITE, partition,
                            public_arrival, available_at, tuple(float(value) for value in cue))

    def source_events_after(
        self, sequence: int, *, through: int | None = None, partition: Partition
    ) -> tuple[Event, ...]:
        """Read an ordered source prefix without hydrating excluded records."""
        if type(sequence) is not int or sequence < 0:
            raise ValueError("source watermark must be a nonnegative integer")
        if through is not None and (type(through) is not int or through < sequence):
            raise ValueError("source through watermark must follow sequence")
        self._source_partition(partition)
        rows = self._connection.execute(
            "SELECT event_id,version,arrival_seq,record_json FROM events "
            "WHERE arrival_seq>? AND (? IS NULL OR arrival_seq<=?) "
            "AND json_extract(record_json,'$.role')=? "
            "AND json_extract(record_json,'$.partition')=? ORDER BY arrival_seq",
            (sequence, through, through, Role.SOURCE_WRITE.value, partition.value),
        )
        return tuple(self._source_record(row, partition) for row in rows)

    def events_after(self, sequence: int, through: int | None = None) -> tuple[Event, ...]:
        if type(sequence) is not int or sequence < 0:
            raise ValueError("watermark must be a nonnegative integer")
        if through is not None and (type(through) is not int or through < sequence):
            raise ValueError("through watermark must follow sequence")
        rows = self._connection.execute(
            "SELECT record_json FROM events WHERE arrival_seq>? "
            "AND (? IS NULL OR arrival_seq<=?) ORDER BY arrival_seq",
            (sequence, through, through),
        )
        return tuple(Event.from_json(row[0]) for row in rows)

    def mark_applied(self, lineage: str, identity: tuple[str, int], status: str = "applied"):
        if not isinstance(lineage, str) or not lineage.strip():
            raise ValueError("lineage must be nonempty")
        if status not in {"applied", "deferred", "skipped"}:
            raise ValueError("unknown write status")
        if self.get(identity).role != Role.SOURCE_WRITE:
            raise ValueError("only SOURCE_WRITE can have a fast-write status")
        with self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                "SELECT status FROM applied WHERE lineage=? AND event_id=? AND version=?",
                (lineage, *identity),
            ).fetchone()
            if row and row[0] != status:
                raise JournalConflict("write disposition cannot change within lineage")
            self._connection.execute(
                "INSERT OR IGNORE INTO applied VALUES (?,?,?,?)", (lineage, *identity, status)
            )

    def applied(self, lineage: str) -> dict[tuple[str, int], str]:
        rows = self._connection.execute(
            "SELECT event_id,version,status FROM applied WHERE lineage=?", (lineage,)
        )
        return {(event_id, version): status for event_id, version, status in rows}
