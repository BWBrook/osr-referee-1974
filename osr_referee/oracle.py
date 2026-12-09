"""Likelihood-committed Yes/No Oracle, complication twists, and open prompt sparks."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .dice import DiceStream
from .rules import Ruleset


class Oracle:
    """Anti-fudge Yes/No oracle enforcing pre-committed likelihood and stable fact keys."""

    def __init__(self) -> None:
        self.facts: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []

    def ask_yes_no(
        self,
        question: str,
        likelihood: str,
        reason: str,
        beneficiary: str,
        fact_key: str,
        rng: DiceStream,
        ruleset: Ruleset,
    ) -> dict[str, Any]:
        if likelihood not in ruleset.oracles["yes_no_d20"]:
            raise ValueError(f"Unknown oracle likelihood tier: {likelihood!r}")
        if not reason or not reason.strip():
            raise ValueError("Oracle query requires a non-empty reason")
        if beneficiary not in ("party", "foe", "neutral"):
            raise ValueError("Oracle beneficiary must be 'party', 'foe', or 'neutral'")
        if not fact_key or not fact_key.strip():
            raise ValueError("Oracle query requires a stable fact_key")
        if fact_key in self.facts:
            raise ValueError(f"Duplicate oracle query refused for already settled fact_key {fact_key!r}")

        roll = rng.randint(1, 20)
        bounds = ruleset.oracles["yes_no_d20"][likelihood]
        outcome = "no"
        for key in ("no", "no_but", "yes_but", "yes"):
            lo, hi = bounds[key]
            if int(lo) <= roll <= int(hi):
                outcome = key
                break

        complication = None
        if outcome in ("no_but", "yes_but"):
            twists = ruleset.oracles["complication_twists_d20"]
            twist_roll = rng.randint(1, len(twists))
            complication = {"roll": twist_roll, "text": twists[twist_roll - 1]}

        record = {
            "fact_key": fact_key,
            "question": question,
            "likelihood": likelihood,
            "reason": reason,
            "beneficiary": beneficiary,
            "roll": roll,
            "outcome": outcome,
            "complication": complication,
        }
        self.facts[fact_key] = record
        self.history.append(record)
        return record

    def spark(self, rng: DiceStream, ruleset: Ruleset) -> dict[str, str]:
        verb = rng.choice(ruleset.oracles["spark_verbs"])
        aspect = rng.choice(ruleset.oracles["spark_aspects"])
        return {"verb": verb, "aspect": aspect, "prompt": f"{verb} {aspect}"}

    def bias_histogram(self) -> dict[str, Any]:
        counts = Counter(row["likelihood"] for row in self.history)
        favorable = {"likely", "very_likely", "practically_certain"}
        party_rows = [row for row in self.history if row["beneficiary"] == "party"]
        party_fav = sum(1 for row in party_rows if row["likelihood"] in favorable)
        skew_ratio = (party_fav / len(party_rows)) if party_rows else 0.0
        return {
            "total_queries": len(self.history),
            "likelihood_counts": dict(counts),
            "party_beneficial_count": len(party_rows),
            "party_favorable_ratio": round(skew_ratio, 3),
            "skew_warning": len(party_rows) >= 5 and skew_ratio > 0.75,
        }
