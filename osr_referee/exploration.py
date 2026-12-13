"""Subterranean turn clock, carried light fuel, rest debt, noise checks, and healing."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .dice import DiceStream
from .party import Actor, Party
from .rules import Ruleset


@dataclass
class TurnState:
    turn_num: int = 0
    campaign_turns_total: int = 0
    minutes_elapsed: int = 0
    depth: int = 1
    rest_debt: int = 0
    light_source: str = "torch"  # "torch", "lantern", "magic", "none"
    light_turns_remaining: int = 0
    magic_light_turns: int = 0
    permanent_light: bool = False
    light_carrier_id: str | None = None
    wandering_checks_total: int = 0
    combat_rounds_accumulated: int = 0
    turn_feet_used: int = 0
    light_dropped_node_id: str | None = None

    def sync_light_carrier_death(self, party: Party, current_node_id: str | None) -> bool:
        """Preserve a lit lantern on the floor if its carrier dies; extinguish dead torches."""
        if not self.light_carrier_id or self.permanent_light or self.magic_light_turns > 0:
            return False
        carrier = party.actors.get(self.light_carrier_id)
        if carrier is None or carrier.is_alive:
            return False
        if self.light_source == "lantern" and self.light_turns_remaining > 0 and current_node_id:
            self.light_dropped_node_id = current_node_id
            self.light_carrier_id = None
        else:
            self.light_turns_remaining = 0
            self.light_carrier_id = None
            self.light_dropped_node_id = None
        return True

    def is_fatigued(self, ruleset: Ruleset) -> bool:
        return self.rest_debt > int(ruleset.exploration["rest_rules"]["max_debt_before_fatigue"])

    def has_light(self) -> bool:
        return self.permanent_light or self.magic_light_turns > 0 or self.light_turns_remaining > 0

    def is_in_darkness(self) -> bool:
        return not self.has_light()

    def _consume_party_fuel(self, party: Party, preferred: str, ruleset: Ruleset) -> bool:
        living = party.living_members()
        order = [preferred, "lantern" if preferred == "torch" else "torch"]
        for src in order:
            for actor in living:
                if src == "torch" and actor.torches > 0:
                    actor.torches -= 1
                    self.light_source = "torch"
                    self.light_turns_remaining = int(ruleset.exploration["light_sources"]["torch"]["turns"])
                    self.light_carrier_id = actor.actor_id
                    self.light_dropped_node_id = None
                    return True
                if src == "lantern" and actor.has_lantern and actor.oil_flasks > 0:
                    actor.oil_flasks -= 1
                    self.light_source = "lantern"
                    self.light_turns_remaining = int(ruleset.exploration["light_sources"]["lantern"]["turns"])
                    self.light_carrier_id = actor.actor_id
                    self.light_dropped_node_id = None
                    return True
        self.light_carrier_id = None
        return False

    def light_new_source(self, party: Party, source: str, ruleset: Ruleset) -> bool:
        return self._consume_party_fuel(party, source, ruleset)

    def extinguish_light(self) -> dict[str, Any]:
        prev = self.light_source
        self.light_source = "none"
        self.light_turns_remaining = 0
        self.magic_light_turns = 0
        self.permanent_light = False
        self.light_carrier_id = None
        self.light_dropped_node_id = None
        return {"extinguished": True, "previous_source": prev, "in_darkness": True}

    def reset_surface_clocks(self) -> None:
        self.extinguish_light()
        self.rest_debt = 0
        self.combat_rounds_accumulated = 0
        self.turn_feet_used = 0

    def effective_feet_per_turn(self, party: Party, ruleset: Ruleset) -> int:
        if not party.living_members():
            return 0
        base_speed = party.party_feet_per_turn(ruleset)
        if base_speed <= 0:
            return 0
        if self.is_fatigued(ruleset):
            mult = float(ruleset.exploration["rest_rules"]["fatigue_speed_multiplier"])
            return max(10, int(base_speed * mult))
        return base_speed

    def move_turn_cost(self, distance_ft: int, party: Party, ruleset: Ruleset) -> int:
        if not party.living_members():
            raise ValueError("All party members are dead; use apply_heir to continue")
        base_speed = self.effective_feet_per_turn(party, ruleset)
        if base_speed <= 0:
            raise ValueError("Party is overloaded above 3,000 cn and cannot move until weight is dropped")
        return max(1, math.ceil(max(10, distance_ft) / base_speed))

    def preview_move(self, distance_ft: int, party: Party, ruleset: Ruleset) -> dict[str, int]:
        if not party.living_members():
            raise ValueError("All party members are dead; use apply_heir to continue")
        base_speed = self.effective_feet_per_turn(party, ruleset)
        if base_speed <= 0:
            raise ValueError("Party is overloaded above 3,000 cn and cannot move until weight is dropped")
        dist = max(10, int(distance_ft))
        projected = self.turn_feet_used + dist
        return {
            "distance_ft": dist,
            "effective_feet_per_turn": base_speed,
            "turn_feet_before": self.turn_feet_used,
            "turn_feet_after": projected % base_speed,
            "turns_ticked": projected // base_speed,
        }

    def advance_move(
        self,
        distance_ft: int,
        party: Party,
        rng: DiceStream,
        ruleset: Ruleset,
        wandering_enabled: bool = True,
    ) -> dict[str, Any]:
        """Accumulate sub-turn walking distance and tick full 10-minute exploration turns as crossed."""
        pm = self.preview_move(distance_ft, party, ruleset)
        self.turn_feet_used = pm["turn_feet_after"]
        if pm["turns_ticked"] > 0:
            res = self.advance_turns(
                party,
                rng,
                ruleset,
                count=pm["turns_ticked"],
                action="explore",
                wandering_enabled=wandering_enabled,
                reset_movement_feet=False,
            )
            res["turn_feet_used"] = self.turn_feet_used
            res["effective_feet_per_turn"] = pm["effective_feet_per_turn"]
            res["distance_ft"] = pm["distance_ft"]
            return res
        return {
            "turn_num": self.turn_num,
            "campaign_turns_total": self.campaign_turns_total,
            "minutes_elapsed": self.minutes_elapsed,
            "turns_elapsed": 0,
            "turn_feet_used": self.turn_feet_used,
            "effective_feet_per_turn": pm["effective_feet_per_turn"],
            "distance_ft": pm["distance_ft"],
            "rest_debt": self.rest_debt,
            "fatigued": self.is_fatigued(ruleset),
            "light_source": "magic" if (self.permanent_light or self.magic_light_turns > 0) else self.light_source,
            "light_turns_remaining": self.light_turns_remaining,
            "light_carrier_id": self.light_carrier_id,
            "magic_light_turns": self.magic_light_turns,
            "in_darkness": self.is_in_darkness(),
            "relight_failed": False,
            "light_event": None,
            "wandering_rolls": [],
            "wandering_triggered": False,
        }

    def advance_turns(
        self,
        party: Party,
        rng: DiceStream,
        ruleset: Ruleset,
        count: int = 1,
        action: str = "explore",
        loud_noise: bool = False,
        pursuit_exhaustion: bool = False,
        auto_relight: bool = True,
        wandering_enabled: bool = True,
        add_minutes: bool = True,
        reset_movement_feet: bool = True,
    ) -> dict[str, Any]:
        if reset_movement_feet:
            self.turn_feet_used = 0
        wandering_target = int(ruleset.exploration["checks"]["wandering_d6_target"])
        rolls: list[int] = []
        triggered = False
        relight_failed = False
        light_event: dict[str, Any] | None = None

        for _ in range(max(1, count)):
            self.turn_num += 1
            self.campaign_turns_total += 1
            if add_minutes:
                self.minutes_elapsed += int(ruleset.exploration["turn_minutes"])

            if self.light_carrier_id and not self.permanent_light and self.magic_light_turns == 0:
                carrier = party.actors.get(self.light_carrier_id)
                if carrier is not None and not carrier.is_alive:
                    self.light_turns_remaining = 0
                    self.light_carrier_id = None
                    self.light_dropped_node_id = None

            if self.magic_light_turns > 0:
                self.magic_light_turns -= 1
            elif self.light_turns_remaining > 0:
                self.light_turns_remaining -= 1

            if self.is_in_darkness() and auto_relight:
                pref = self.light_source if self.light_source in ("torch", "lantern") else "torch"
                if self._consume_party_fuel(party, pref, ruleset):
                    light_event = {"kind": "refueled", "source": self.light_source, "carrier_id": self.light_carrier_id}
                else:
                    self.light_source = "none"
                    relight_failed = True
                    light_event = {"kind": "extinguished", "source": pref, "carrier_id": None}

            # Tick spell & paralysis durations
            for actor in party.living_members():
                if int(actor.conditions.get("paralyzed_turns", 0)) > 0:
                    actor.conditions["paralyzed_turns"] = max(0, int(actor.conditions["paralyzed_turns"]) - 1)
                for eff in ("ward_turns", "bless_turns", "haste_turns", "slow_turns"):
                    if int(actor.active_effects.get(eff, 0)) > 0:
                        actor.active_effects[eff] = int(actor.active_effects[eff]) - 1

            if action == "rest":
                self.rest_debt = 0
            else:
                self.rest_debt += 1

            if wandering_enabled:
                r = rng.randint(1, 6)
                rolls.append(r)
                self.wandering_checks_total += 1
                if r >= wandering_target:
                    triggered = True

        if pursuit_exhaustion:
            self.rest_debt += int(ruleset.exploration["rest_rules"]["pursuit_rest_debt"])

        if wandering_enabled and loud_noise and ruleset.exploration["checks"]["loud_noise_triggers_extra_check"]:
            extra = rng.randint(1, 6)
            rolls.append(extra)
            self.wandering_checks_total += 1
            if extra >= wandering_target:
                triggered = True

        return {
            "turn_num": self.turn_num,
            "campaign_turns_total": self.campaign_turns_total,
            "minutes_elapsed": self.minutes_elapsed,
            "turns_elapsed": count,
            "rest_debt": self.rest_debt,
            "fatigued": self.is_fatigued(ruleset),
            "light_source": "magic" if (self.permanent_light or self.magic_light_turns > 0) else self.light_source,
            "light_turns_remaining": self.light_turns_remaining,
            "light_carrier_id": self.light_carrier_id,
            "magic_light_turns": self.magic_light_turns,
            "in_darkness": self.is_in_darkness(),
            "relight_failed": relight_failed,
            "light_event": light_event,
            "wandering_rolls": rolls,
            "wandering_triggered": triggered,
        }

    def record_combat_round(
        self,
        party: Party,
        rng: DiceStream,
        ruleset: Ruleset,
        *,
        round_num: int,
        wandering_enabled: bool = True,
    ) -> dict[str, Any]:
        """Advance 1 combat minute, roll periodic noise checks without burning oil, and tick 1 turn per 10 rounds."""
        self.minutes_elapsed += 1
        self.combat_rounds_accumulated += 1
        noise_interval = int(ruleset.exploration["checks"]["extended_melee_noise_round"])
        wandering_target = int(ruleset.exploration["checks"]["wandering_d6_target"])
        noise_roll: int | None = None
        noise_triggered = False
        if wandering_enabled and noise_interval > 0 and round_num % noise_interval == 0:
            noise_roll = rng.randint(1, 6)
            self.wandering_checks_total += 1
            noise_triggered = noise_roll >= wandering_target

        turn_res: dict[str, Any] | None = None
        if self.combat_rounds_accumulated >= 10:
            self.combat_rounds_accumulated -= 10
            turn_res = self.advance_turns(
                party,
                rng,
                ruleset,
                count=1,
                action="combat",
                loud_noise=False,
                auto_relight=True,
                wandering_enabled=wandering_enabled,
                add_minutes=False,
            )

        wandering_triggered = noise_triggered or bool(turn_res and turn_res.get("wandering_triggered"))
        return {
            "minutes_added": 1,
            "minutes_elapsed": self.minutes_elapsed,
            "combat_rounds_accumulated": self.combat_rounds_accumulated,
            "noise_check_roll": noise_roll,
            "wandering_triggered": wandering_triggered,
            "exploration_turn_ticked": turn_res is not None,
            "turn": turn_res,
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

    def natural_heal_day(self, party: Party, days: int, ruleset: Ruleset) -> dict[str, Any]:
        if party.phase != "surface":
            raise PermissionError("Natural multi-day rest healing occurs safely on the surface")
        if days <= 0:
            raise ValueError("Days must be positive")
        delay = int(ruleset.exploration["checks"]["natural_heal_delay_days"])
        rate = int(ruleset.exploration["checks"]["natural_heal_hp_per_day"])
        healed: dict[str, int] = {a.actor_id: 0 for a in party.living_members()}
        for _ in range(days):
            party.days_rested_consecutive += 1
            party.campaign_day += 1
            for actor in party.living_members():
                if actor.is_retainer:
                    actor.days_since_paid += 1
            if party.days_rested_consecutive > delay:
                for actor in party.living_members():
                    healed[actor.actor_id] += actor.apply_heal(rate)
        return {"days": days, "consecutive_rest_days": party.days_rested_consecutive, "healed": healed}
