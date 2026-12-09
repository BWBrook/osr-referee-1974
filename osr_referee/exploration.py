"""Subterranean turn clock, light tracking, rest debt, noise checks, and doors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .dice import DiceStream
from .party import Party
from .rules import Ruleset


@dataclass
class TurnState:
    turn_num: int = 0
    minutes_elapsed: int = 0
    depth: int = 1
    rest_debt: int = 0
    light_source: str = "torch"
    light_turns_remaining: int = 6
    torches_spare: int = 5
    oil_flasks_spare: int = 2
    wandering_checks_total: int = 0

    def is_fatigued(self, ruleset: Ruleset) -> bool:
        return self.rest_debt > int(ruleset.exploration["rest_rules"]["max_debt_before_fatigue"])

    def is_in_darkness(self) -> bool:
        return self.light_turns_remaining <= 0

    def light_new_source(self, source: str, ruleset: Ruleset) -> bool:
        if source == "torch" and self.torches_spare > 0:
            self.torches_spare -= 1
            self.light_source = "torch"
            self.light_turns_remaining = int(ruleset.exploration["light_sources"]["torch"]["turns"])
            return True
        if source == "lantern" and self.oil_flasks_spare > 0:
            self.oil_flasks_spare -= 1
            self.light_source = "lantern"
            self.light_turns_remaining = int(ruleset.exploration["light_sources"]["lantern"]["turns"])
            return True
        return False

    def advance_turn(
        self,
        rng: DiceStream,
        ruleset: Ruleset,
        action: str = "explore",
        loud_noise: bool = False,
        pursuit_exhaustion: bool = False,
        auto_relight: bool = True,
    ) -> dict[str, Any]:
        self.turn_num += 1
        self.minutes_elapsed += int(ruleset.exploration["turn_minutes"])

        if self.light_turns_remaining > 0:
            self.light_turns_remaining -= 1
        if self.light_turns_remaining == 0 and auto_relight:
            if not self.light_new_source(self.light_source, ruleset):
                other = "lantern" if self.light_source == "torch" else "torch"
                self.light_new_source(other, ruleset)

        if action == "rest":
            self.rest_debt = 0
        else:
            self.rest_debt += 1
        if pursuit_exhaustion:
            self.rest_debt += int(ruleset.exploration["rest_rules"]["pursuit_rest_debt"])

        target = int(ruleset.exploration["checks"]["wandering_d6_target"])
        checks = [rng.randint(1, 6)]
        self.wandering_checks_total += 1
        if loud_noise and ruleset.exploration["checks"]["loud_noise_triggers_extra_check"]:
            checks.append(rng.randint(1, 6))
            self.wandering_checks_total += 1

        return {
            "turn_num": self.turn_num,
            "minutes_elapsed": self.minutes_elapsed,
            "rest_debt": self.rest_debt,
            "fatigued": self.is_fatigued(ruleset),
            "light_source": self.light_source,
            "light_turns_remaining": self.light_turns_remaining,
            "in_darkness": self.is_in_darkness(),
            "wandering_rolls": checks,
            "wandering_triggered": any(r >= target for r in checks),
        }

    def check_door_force(self, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        roll = rng.randint(1, 6)
        ok = roll <= int(ruleset.exploration["checks"]["force_door_d6_max"])
        return {"roll": roll, "opened": ok, "loud_noise": True}

    def check_listen(self, is_demihuman: bool, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        roll = rng.randint(1, 6)
        max_r = int(
            ruleset.exploration["checks"]["listen_door_d6_max_demihuman" if is_demihuman else "listen_door_d6_max_human"]
        )
        return {"roll": roll, "heard": roll <= max_r}

    def check_search_secret(self, is_elf: bool, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        roll = rng.randint(1, 6)
        max_r = int(
            ruleset.exploration["checks"]["search_secret_d6_max_elf" if is_elf else "search_secret_d6_max_default"]
        )
        return {"roll": roll, "found": roll <= max_r}

    def natural_heal_days(self, party: Party, days: int, ruleset: Ruleset) -> dict[str, int]:
        delay = int(ruleset.exploration["checks"]["natural_heal_delay_days"])
        rate = int(ruleset.exploration["checks"]["natural_heal_hp_per_day"])
        heal_days = max(0, days - delay)
        healed = heal_days * rate
        totals: dict[str, int] = {}
        for actor in party.living_members():
            before = actor.hp
            actor.hp = min(actor.max_hp, actor.hp + healed)
            totals[actor.actor_id] = actor.hp - before
        return totals
