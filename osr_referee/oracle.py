"""Likelihood-committed Yes/No Oracle, ability shifts, complication twists, and prompt sparks."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .dice import DiceStream
from .rules import Ruleset

_TIERS = (
    "practically_impossible",
    "very_unlikely",
    "unlikely",
    "middling",
    "likely",
    "very_likely",
    "practically_certain",
)


class DuplicateFactKeyError(ValueError):
    """Raised when an oracle query attempts to re-roll an already settled fact_key."""


class Oracle:
    """Anti-fudge Yes/No oracle enforcing pre-committed likelihood, ability shifts, and stable fact keys."""

    def __init__(self) -> None:
        self.facts: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []
        self.sparks: list[dict[str, str]] = []
        self.duplicate_attempts: list[dict[str, Any]] = []

    def ask_yes_no(
        self,
        question: str,
        likelihood: str,
        reason: str,
        beneficiary: str,
        fact_key: str,
        rng: DiceStream,
        ruleset: Ruleset,
        ability_shift: int = 0,
    ) -> dict[str, Any]:
        if likelihood not in ruleset.oracles["yes_no_d20"]:
            raise ValueError(f"Unknown oracle likelihood tier: {likelihood!r}")
        if not reason or not reason.strip():
            raise ValueError("Oracle query requires a non-empty reason")
        if beneficiary not in ("party", "foe", "neutral"):
            raise ValueError("Oracle beneficiary must be 'party', 'foe', or 'neutral'")
        canon_key = str(fact_key).strip().lower()
        if not canon_key:
            raise ValueError("Oracle query requires a stable fact_key")
        if canon_key in self.facts:
            self.duplicate_attempts.append({"fact_key": canon_key, "question": question, "likelihood": likelihood})
            raise DuplicateFactKeyError(f"Duplicate oracle query refused for settled fact_key {canon_key!r}")

        shift = max(-1, min(1, int(ability_shift)))
        base_idx = _TIERS.index(likelihood)
        effective_tier = _TIERS[max(0, min(len(_TIERS) - 1, base_idx + shift))]

        roll = rng.randint(1, 20)
        bounds = ruleset.oracles["yes_no_d20"][effective_tier]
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
            twist_obj = twists[twist_roll - 1]
            complication = {"roll": twist_roll, "text": twist_obj["text"], "effect": twist_obj["effect"]}

        record = {
            "fact_key": canon_key,
            "question": question,
            "declared_likelihood": likelihood,
            "ability_shift": shift,
            "likelihood": effective_tier,
            "reason": reason,
            "beneficiary": beneficiary,
            "roll": roll,
            "outcome": outcome,
            "complication": complication,
        }
        self.facts[canon_key] = record
        self.history.append(record)
        return record

    def spark(self, rng: DiceStream, ruleset: Ruleset) -> dict[str, str]:
        verb = rng.choice(ruleset.oracles["spark_verbs"])
        aspect = rng.choice(ruleset.oracles["spark_aspects"])
        record = {"verb": verb, "aspect": aspect, "prompt": f"{verb} {aspect}"}
        self.sparks.append(dict(record))
        return record

    def bias_histogram(self) -> dict[str, Any]:
        counts = Counter(row["likelihood"] for row in self.history)
        favorable = {"likely", "very_likely", "practically_certain"}
        party_rows = [row for row in self.history if row["beneficiary"] == "party"]
        party_fav = sum(1 for row in party_rows if row["likelihood"] in favorable)
        party_ratio = (party_fav / len(party_rows)) if party_rows else 0.0
        yes_total = sum(1 for row in self.history if row["outcome"] in ("yes", "yes_but"))
        overall_yes_ratio = (yes_total / len(self.history)) if self.history else 0.0
        skew_warning = (len(party_rows) >= 5 and party_ratio > 0.75) or (
            len(self.history) >= 8 and overall_yes_ratio > 0.8
        )
        return {
            "total_queries": len(self.history),
            "likelihood_counts": dict(counts),
            "party_beneficial_count": len(party_rows),
            "party_favorable_ratio": round(party_ratio, 3),
            "overall_yes_ratio": round(overall_yes_ratio, 3),
            "duplicate_attempts": len(self.duplicate_attempts),
            "skew_warning": skew_warning,
        }
