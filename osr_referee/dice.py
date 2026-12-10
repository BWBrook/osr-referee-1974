"""Deterministic domain-isolated PRNG streams and strict dice parsing."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Sequence, TypeVar

T = TypeVar("T")

_DICE_RE = re.compile(r"^\s*(?:(\d*)[dD](\d+)(?:\s*([+-])\s*(\d+))?|(-?\d+))\s*$")


@dataclass(frozen=True)
class DiceSpec:
    count: int
    sides: int
    modifier: int = 0
    raw: str = ""

    def min_possible(self) -> int:
        return self.count + self.modifier if self.sides > 0 else self.modifier

    def max_possible(self) -> int:
        return self.count * self.sides + self.modifier if self.sides > 0 else self.modifier


def parse_dice(spec: str | int) -> DiceSpec:
    """Parse strict NdX+M or integer specs; reject unresolved range strings."""
    if isinstance(spec, int) and not isinstance(spec, bool):
        return DiceSpec(count=0, sides=0, modifier=spec, raw=str(spec))
    raw = str(spec).strip()
    m = _DICE_RE.match(raw)
    if not m:
        raise ValueError(f"Invalid or unresolved dice expression: {spec!r}")
    if m.group(5) is not None:
        return DiceSpec(count=0, sides=0, modifier=int(m.group(5)), raw=raw)
    count = int(m.group(1)) if m.group(1) else 1
    sides = int(m.group(2))
    if count <= 0 or sides <= 0:
        raise ValueError(f"Dice count and sides must be positive: {spec!r}")
    mod = 0
    if m.group(3) and m.group(4):
        sign = 1 if m.group(3) == "+" else -1
        mod = sign * int(m.group(4))
    return DiceSpec(count=count, sides=sides, modifier=mod, raw=raw)


class DiceStream:
    """SHA-256 counter-mode deterministic random stream for a single rules domain."""

    def __init__(self, domain: str, master_seed: int | str) -> None:
        self.domain = domain
        self._key = hashlib.sha256(f"{master_seed}::{domain}".encode("utf-8")).digest()
        self.counter = 0

    def _next_uint64(self) -> int:
        block = hashlib.sha256(self._key + self.counter.to_bytes(8, "big")).digest()
        self.counter += 1
        return int.from_bytes(block[:8], "big")

    def randint(self, low: int, high: int) -> int:
        """Unbiased integer in [low, high] inclusive."""
        if high < low:
            raise ValueError(f"Invalid range [{low}, {high}]")
        span = high - low + 1
        if span == 1:
            return low
        limit = (1 << 64) - ((1 << 64) % span)
        while True:
            val = self._next_uint64()
            if val < limit:
                return low + (val % span)

    def roll(self, sides: int, count: int = 1) -> tuple[int, list[int]]:
        rolls = [self.randint(1, sides) for _ in range(count)]
        return sum(rolls), rolls

    def percent(self) -> int:
        return self.randint(1, 100)

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise ValueError("Cannot choose from empty sequence")
        return items[self.randint(0, len(items) - 1)]

    def weighted_choice(self, pairs: Sequence[tuple[T, float]]) -> T:
        if not pairs:
            raise ValueError("Cannot choose from empty weighted pairs")
        total = sum(w for _, w in pairs)
        if total <= 0:
            raise ValueError("Total weight must be positive")
        scale = 10_000
        pick = self.randint(1, round(total * scale))
        acc = 0
        for item, weight in pairs:
            acc += round(weight * scale)
            if pick <= acc:
                return item
        return pairs[-1][0]


class RngBank:
    """Registry of isolated named PRNG streams keyed from one master seed."""

    DOMAINS = ("combat", "dungeon", "oracle", "treasure", "world")

    def __init__(self, master_seed: int | str) -> None:
        self.master_seed = str(master_seed)
        self.streams: dict[str, DiceStream] = {
            name: DiceStream(name, self.master_seed) for name in self.DOMAINS
        }

    def stream(self, name: str) -> DiceStream:
        if name not in self.streams:
            self.streams[name] = DiceStream(name, self.master_seed)
        return self.streams[name]

    def derive_stream(self, label: str) -> DiceStream:
        """Create an independent deterministic one-off stream for a spatial coordinate or edge."""
        return DiceStream(label, self.master_seed)

    def counters(self) -> dict[str, int]:
        return {name: s.counter for name, s in self.streams.items()}

    def restore_counters(self, counters: dict[str, int]) -> None:
        for name in list(self.streams.keys()):
            if name not in counters:
                del self.streams[name]
        for name, val in counters.items():
            self.stream(name).counter = int(val)

    def snapshot(self) -> dict[str, int]:
        return self.counters()

    def restore(self, snap: dict[str, int]) -> None:
        self.restore_counters(snap)


def roll_dice(spec: str | DiceSpec, rng: DiceStream, min_total: int | None = None) -> tuple[int, list[int]]:
    parsed = spec if isinstance(spec, DiceSpec) else parse_dice(spec)
    rolls = [rng.randint(1, parsed.sides) for _ in range(parsed.count)] if parsed.count > 0 else []
    total = sum(rolls) + parsed.modifier
    if min_total is not None and total < min_total:
        total = min_total
    return total, rolls
