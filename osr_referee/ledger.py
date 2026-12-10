"""Append-only SHA-256 hash-chained audit ledger with detached deep-copied payloads."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

GENESIS_HASH = "0" * 64


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


@dataclass(frozen=True)
class Event:
    seq: int
    command_id: str
    kind: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str

    @classmethod
    def build(cls, seq: int, command_id: str, kind: str, payload: dict[str, Any], prev_hash: str) -> "Event":
        detached = copy.deepcopy(payload)
        body = _canonical_json(
            {"seq": seq, "command_id": command_id, "kind": kind, "payload": detached, "prev_hash": prev_hash}
        )
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        return cls(seq=seq, command_id=command_id, kind=kind, payload=detached, prev_hash=prev_hash, hash=digest)


class Ledger:
    """In-memory and JSONL-serializable append-only event log."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self._by_command_id: dict[str, Event] = {}

    def __len__(self) -> int:
        return len(self.events)

    def tail_hash(self) -> str:
        return self.events[-1].hash if self.events else GENESIS_HASH

    def get_by_command_id(self, command_id: str) -> Event | None:
        ev = self._by_command_id.get(command_id)
        if ev is None:
            return None
        return Event(
            seq=ev.seq,
            command_id=ev.command_id,
            kind=ev.kind,
            payload=copy.deepcopy(ev.payload),
            prev_hash=ev.prev_hash,
            hash=ev.hash,
        )

    def append(self, command_id: str, kind: str, payload: dict[str, Any]) -> Event:
        existing = self._by_command_id.get(command_id)
        if existing is not None:
            if existing.kind != kind or existing.payload.get("params") != payload.get("params"):
                raise ValueError(
                    f"command_id conflict: {command_id!r} already committed for {existing.kind!r} with different parameters"
                )
            return self.get_by_command_id(command_id)  # type: ignore[return-value]
        seq = len(self.events)
        ev = Event.build(seq=seq, command_id=command_id, kind=kind, payload=payload, prev_hash=self.tail_hash())
        self.events.append(ev)
        self._by_command_id[command_id] = ev
        return self.get_by_command_id(command_id)  # type: ignore[return-value]

    def verify_chain(self) -> list[str]:
        errors: list[str] = []
        expected_prev = GENESIS_HASH
        seen_cmds: set[str] = set()
        for idx, ev in enumerate(self.events):
            if ev.seq != idx:
                errors.append(f"seq {idx}: expected {idx}, got {ev.seq}")
            if ev.prev_hash != expected_prev:
                errors.append(f"seq {idx}: broken prev_hash link")
            if ev.command_id in seen_cmds:
                errors.append(f"seq {idx}: duplicate command_id {ev.command_id!r}")
            seen_cmds.add(ev.command_id)
            rebuilt = Event.build(ev.seq, ev.command_id, ev.kind, ev.payload, ev.prev_hash)
            if rebuilt.hash != ev.hash:
                errors.append(f"seq {idx}: payload/hash mismatch")
            expected_prev = ev.hash
        return errors

    def to_jsonl(self) -> str:
        return "\n".join(_canonical_json(asdict(ev)) for ev in self.events) + ("\n" if self.events else "")

    @classmethod
    def from_jsonl(cls, text: str, verify: bool = True) -> "Ledger":
        ledger = cls()
        for line in text.splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            ev = Event(
                seq=int(raw["seq"]),
                command_id=str(raw["command_id"]),
                kind=str(raw["kind"]),
                payload=copy.deepcopy(dict(raw["payload"])),
                prev_hash=str(raw["prev_hash"]),
                hash=str(raw["hash"]),
            )
            if ev.command_id in ledger._by_command_id:
                raise ValueError(f"Duplicate command_id in imported ledger: {ev.command_id!r}")
            ledger.events.append(ev)
            ledger._by_command_id[ev.command_id] = ev
        if verify:
            errors = ledger.verify_chain()
            if errors:
                raise ValueError(f"Imported ledger failed verification: {'; '.join(errors)}")
        return ledger
