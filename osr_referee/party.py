"""Characters, dual-class Elves, containers, encumbrance, retainers, and heirs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .dice import DiceStream, roll_dice
from .rules import Ruleset

DEFAULT_ARMOR_AC = {
    "no_armor": 9,
    "shield_only": 8,
    "leather": 7,
    "leather_shield": 6,
    "chain": 5,
    "chain_shield": 4,
    "plate": 3,
    "plate_shield": 2,
}


@dataclass
class Container:
    container_id: str
    kind: str  # "backpack", "large_sack", "small_sack"
    capacity_cn: int
    base_weight_cn: int
    coins: int = 0
    items_cn: int = 0
    item_names: list[str] = field(default_factory=list)
    dropped: bool = False

    def contents_cn(self) -> int:
        return self.coins + self.items_cn

    def total_cn(self) -> int:
        return 0 if self.dropped else self.base_weight_cn + self.contents_cn()

    def can_fit(self, add_cn: int) -> bool:
        return not self.dropped and (self.contents_cn() + add_cn) <= self.capacity_cn

    def add_coins(self, amount: int) -> int:
        """Fit as many coins as capacity permits and return how many fit."""
        if self.dropped or amount <= 0:
            return 0
        room = max(0, self.capacity_cn - self.contents_cn())
        added = min(amount, room)
        self.coins += added
        return added


@dataclass
class Actor:
    actor_id: str
    name: str
    char_class: str
    level: int
    xp: int
    abilities: dict[str, int]
    max_hp: int
    hp: int
    armor_type: str = "chain_shield"
    weapon_id: str = "sword"
    missile_weapon_id: str | None = None
    alignment: str = "law"
    is_retainer: bool = False
    xp_target_class: str | None = None
    loose_coins: int = 0
    misc_gear_cn: int = 120
    containers: list[Container] = field(default_factory=list)
    prepared_spells: list[str] = field(default_factory=list)
    conditions: dict[str, Any] = field(default_factory=dict)
    hidden_loyalty: int = 8
    is_alive: bool = True

    def ac(self, ruleset: Ruleset) -> int:
        return int(ruleset.combat["armor_types"][self.armor_type]["base_ac"])

    def total_encumbrance_cn(self, ruleset: Ruleset) -> int:
        armor_cn = int(ruleset.combat["armor_types"][self.armor_type]["weight_cn"])
        melee_cn = int(ruleset.combat["melee_weapons"][self.weapon_id]["weight_cn"])
        missile_cn = (
            int(ruleset.combat["missile_weapons"][self.missile_weapon_id]["weight_cn"])
            if self.missile_weapon_id
            else 0
        )
        containers_cn = sum(c.total_cn() for c in self.containers)
        return armor_cn + melee_cn + missile_cn + self.misc_gear_cn + self.loose_coins + containers_cn

    def movement_band(self, ruleset: Ruleset) -> dict[str, Any]:
        return ruleset.encumbrance_band(self.total_encumbrance_cn(ruleset))

    def active_elf_class(self) -> str | None:
        return self.xp_target_class if self.char_class == "elf" else None

    def public_summary(self, ruleset: Ruleset) -> dict[str, Any]:
        band = self.movement_band(ruleset)
        return {
            "actor_id": self.actor_id,
            "name": self.name,
            "char_class": self.char_class,
            "xp_target_class": self.xp_target_class,
            "level": self.level,
            "xp": self.xp,
            "hp": self.hp,
            "max_hp": self.max_hp,
            "ac": self.ac(ruleset),
            "armor_type": self.armor_type,
            "weapon_id": self.weapon_id,
            "missile_weapon_id": self.missile_weapon_id,
            "is_retainer": self.is_retainer,
            "is_alive": self.is_alive,
            "encumbrance_cn": self.total_encumbrance_cn(ruleset),
            "movement_band": band["id"],
            "feet_per_turn": band["feet_per_turn"],
            "conditions": dict(self.conditions),
            "prepared_spells": list(self.prepared_spells),
        }


def roll_abilities(rng: DiceStream) -> dict[str, int]:
    return {stat: rng.roll(6, 3)[0] for stat in ("str", "int", "wis", "con", "dex", "cha")}


def build_starter_actor(
    actor_id: str,
    name: str,
    char_class: str,
    rng: DiceStream,
    ruleset: Ruleset,
    armor_type: str = "plate_shield",
    weapon_id: str = "sword",
    missile_weapon_id: str | None = None,
    alignment: str = "law",
    xp_target_class: str | None = None,
    abilities: dict[str, int] | None = None,
) -> Actor:
    scores = dict(abilities) if abilities is not None else roll_abilities(rng)
    if char_class == "magic_user":
        armor_type = "no_armor"
        if weapon_id not in ("dagger", "staff"):
            weapon_id = "dagger"
    con_mod = ruleset.con_hp_mod(scores["con"])
    row = ruleset.progression_row(char_class, 1, xp_target_class)
    hd_roll = rng.roll(6, row["hd_dice"])[0] + int(row["hd_pip"]) + con_mod
    max_hp = max(1, hd_roll)
    pack = Container(container_id=f"{actor_id}_pack", kind="backpack", capacity_cn=300, base_weight_cn=80)
    return Actor(
        actor_id=actor_id,
        name=name,
        char_class=char_class,
        level=1,
        xp=0,
        abilities=scores,
        max_hp=max_hp,
        hp=max_hp,
        armor_type=armor_type,
        weapon_id=weapon_id,
        missile_weapon_id=missile_weapon_id,
        alignment=alignment,
        xp_target_class=xp_target_class or ("fighting_man" if char_class == "elf" else None),
        containers=[pack],
        hidden_loyalty=max(3, min(18, 8 + ruleset.charisma_stats(scores["cha"])[1])),
    )


class Party:
    """Active troupe container tracking party gold, starter troupe hiring, XP, and heirs."""

    def __init__(self, leader: Actor) -> None:
        self.actors: dict[str, Actor] = {leader.actor_id: leader}
        self.leader_id = leader.actor_id
        self.surface_bank_gp: int = 100
        self.dungeon_loot_gp: int = 0
        self.free_starter_hires_used: int = 0

    def leader(self) -> Actor:
        return self.actors[self.leader_id]

    def living_members(self) -> list[Actor]:
        return [a for a in self.actors.values() if a.is_alive]

    def party_feet_per_turn(self, ruleset: Ruleset) -> int:
        living = self.living_members()
        if not living:
            return 0
        return min(int(a.movement_band(ruleset)["feet_per_turn"]) for a in living)

    def add_dungeon_loot(self, gp: int) -> int:
        """Store dungeon coin inside living party containers; overflow becomes loose coin."""
        remaining = gp
        for actor in self.living_members():
            for box in actor.containers:
                if remaining <= 0:
                    break
                fit = box.add_coins(remaining)
                remaining -= fit
        if remaining > 0 and self.living_members():
            self.living_members()[0].loose_coins += remaining
        self.dungeon_loot_gp += gp
        return gp

    def drop_containers(self, actor_id: str) -> int:
        actor = self.actors[actor_id]
        dropped_cn = 0
        for box in actor.containers:
            if not box.dropped:
                dropped_cn += box.total_cn()
                self.dungeon_loot_gp = max(0, self.dungeon_loot_gp - box.coins)
                box.dropped = True
        return dropped_cn

    def hire_retainer(
        self,
        retainer_id: str,
        name: str,
        char_class: str,
        rng: DiceStream,
        ruleset: Ruleset,
        free_starter: bool = False,
        armor_type: str = "chain_shield",
        weapon_id: str = "spear",
    ) -> dict[str, Any]:
        leader = self.leader()
        max_retainers, cha_loyalty = ruleset.charisma_stats(leader.abilities["cha"])
        current_retainers = sum(1 for a in self.living_members() if a.is_retainer)
        if current_retainers >= max_retainers:
            return {"accepted": False, "reason": "charisma_cap_reached", "cap": max_retainers}

        if free_starter:
            cap = int(ruleset.classes["retainers"]["starter_free_retainer_cap"])
            if self.free_starter_hires_used >= cap:
                return {"accepted": False, "reason": "starter_free_cap_reached", "cap": cap}
            self.free_starter_hires_used += 1
            retainer = build_starter_actor(
                actor_id=retainer_id,
                name=name,
                char_class=char_class,
                rng=rng,
                ruleset=ruleset,
                armor_type=armor_type,
                weapon_id=weapon_id,
            )
            retainer.is_retainer = True
            retainer.hidden_loyalty = max(3, min(18, 9 + cha_loyalty))
            self.actors[retainer_id] = retainer
            return {"accepted": True, "free_starter": True, "actor_id": retainer_id}

        total_2d6 = rng.roll(6, 2)[0] + cha_loyalty
        outcome = "uncertain"
        bonus = 0
        for row in ruleset.classes["retainers"]["hiring_reaction_2d6"]:
            if row["min"] <= total_2d6 <= row["max"]:
                outcome = row["outcome"]
                bonus = int(row.get("loyalty_bonus", 0))
                break
        if outcome not in ("accept", "enthusiastic"):
            return {"accepted": False, "roll": total_2d6, "outcome": outcome}
        retainer = build_starter_actor(
            actor_id=retainer_id,
            name=name,
            char_class=char_class,
            rng=rng,
            ruleset=ruleset,
            armor_type=armor_type,
            weapon_id=weapon_id,
        )
        retainer.is_retainer = True
        retainer.hidden_loyalty = max(3, min(18, 8 + cha_loyalty + bonus))
        self.actors[retainer_id] = retainer
        return {"accepted": True, "roll": total_2d6, "outcome": outcome, "actor_id": retainer_id}

    def return_to_surface(self, ruleset: Ruleset) -> dict[str, int]:
        """Bank recovered dungeon loot and grant XP (1 gp = 1 XP scaled by prime req)."""
        loot = self.dungeon_loot_gp
        if loot <= 0:
            return {"returned_gp": 0, "xp_per_share": 0}
        living = self.living_members()
        shares = max(1, len(living))
        base_xp = loot // shares
        awarded: dict[str, int] = {}
        for actor in living:
            spec = ruleset.class_spec(actor.char_class)
            pr_key = spec["prime_requisite"]
            if pr_key == "str_or_int":
                pr_score = actor.abilities["int"] if actor.xp_target_class == "magic_user" else actor.abilities["str"]
            else:
                pr_score = actor.abilities[pr_key]
            pct = ruleset.prime_req_xp_pct(pr_score)
            gain = max(0, round(base_xp * (100 + pct) / 100))
            actor.xp += gain
            awarded[actor.actor_id] = gain
        self.surface_bank_gp += loot
        self.dungeon_loot_gp = 0
        for actor in living:
            actor.loose_coins = 0
            for box in actor.containers:
                box.coins = 0
        return {"returned_gp": loot, "xp_per_share": base_xp, "awarded": awarded}

    def level_up(self, actor_id: str, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        """Level up actor using Method II max-preserving reroll while retaining current damage."""
        actor = self.actors[actor_id]
        next_level = actor.level + 1
        row = ruleset.progression_row(actor.char_class, next_level, actor.xp_target_class)
        if actor.xp < int(row["xp"]):
            return {"leveled_up": False, "reason": "insufficient_xp", "xp_needed": int(row["xp"])}
        damage_taken = max(0, actor.max_hp - actor.hp)
        con_mod = ruleset.con_hp_mod(actor.abilities["con"])
        reroll = sum(max(1, rng.randint(1, 6) + con_mod) for _ in range(row["hd_dice"])) + int(row["hd_pip"])
        new_max = max(actor.max_hp + 1, reroll)
        actor.level = next_level
        actor.max_hp = new_max
        actor.hp = max(1, new_max - damage_taken)
        return {"leveled_up": True, "level": actor.level, "max_hp": actor.max_hp, "hp": actor.hp}

    def promote_retainer(self, retainer_id: str) -> dict[str, Any]:
        retainer = self.actors[retainer_id]
        if not retainer.is_alive:
            return {"promoted": False, "reason": "retainer_dead"}
        retainer.is_retainer = False
        self.leader_id = retainer_id
        return {"promoted": True, "new_leader_id": retainer_id}

    def apply_heir(self, new_id: str, name: str, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        tax_pct = int(ruleset.classes["retainers"]["heir_estate_tax_pct"])
        tax = (self.surface_bank_gp * tax_pct) // 100
        self.surface_bank_gp -= tax
        heir = build_starter_actor(new_id, name, "fighting_man", rng, ruleset)
        self.actors[new_id] = heir
        self.leader_id = new_id
        return {"heir_id": new_id, "tax_paid_gp": tax, "remaining_estate_gp": self.surface_bank_gp}
