"""Characters, dual-career Elves, physical coin encumbrance, supplies, retainers, and heirs."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .dice import DiceStream
from .rules import Ruleset


@dataclass
class Container:
    container_id: str
    kind: str  # "backpack", "large_sack", "small_sack"
    capacity_cn: int
    base_weight_cn: int
    coins_gp: int = 0
    coins_ep: int = 0
    coins_sp: int = 0
    coins_cp: int = 0
    gems_count: int = 0
    gems_value_gp: int = 0
    items_cn: int = 0
    item_names: list[str] = field(default_factory=list)
    dropped: bool = False

    def contents_cn(self) -> int:
        return self.coins_gp + self.coins_ep + self.coins_sp + self.coins_cp + self.gems_count + self.items_cn

    def total_cn(self) -> int:
        return 0 if self.dropped else self.base_weight_cn + self.contents_cn()

    def available_cn(self) -> int:
        return 0 if self.dropped else max(0, self.capacity_cn - self.contents_cn())

    def add_physical_coins(
        self,
        gp: int = 0,
        sp: int = 0,
        gems_count: int = 0,
        gems_value_gp: int = 0,
        ep: int = 0,
        cp: int = 0,
    ) -> tuple[int, int, int, int, int]:
        """Store highest value-per-coin treasure first; return (fit_gp, fit_ep, fit_sp, fit_cp, fit_gems)."""
        if self.dropped:
            return 0, 0, 0, 0, 0
        room = self.available_cn()
        fit_gems = min(gems_count, room)
        room -= fit_gems
        fit_gp = min(gp, room)
        room -= fit_gp
        fit_ep = min(ep, room)
        room -= fit_ep
        fit_sp = min(sp, room)
        room -= fit_sp
        fit_cp = min(cp, room)
        self.gems_count += fit_gems
        if gems_count > 0 and fit_gems > 0:
            portion = (gems_value_gp * fit_gems) // gems_count
            self.gems_value_gp += portion
        self.coins_gp += fit_gp
        self.coins_ep += fit_ep
        self.coins_sp += fit_sp
        self.coins_cp += fit_cp
        return fit_gp, fit_ep, fit_sp, fit_cp, fit_gems

    def add_physical(self, gp: int = 0, sp: int = 0, gems_count: int = 0, gems_value_gp: int = 0) -> tuple[int, int, int]:
        """Store as many coins/gems as fit by physical coin-weight; return (fit_gp, fit_sp, fit_gems)."""
        fit_gp, _, fit_sp, _, fit_gems = self.add_physical_coins(
            gp=gp, sp=sp, gems_count=gems_count, gems_value_gp=gems_value_gp
        )
        return fit_gp, fit_sp, fit_gems


@dataclass
class Actor:
    actor_id: str
    name: str
    char_class: str
    abilities: dict[str, int]
    max_hp: int
    hp: int
    armor_type: str = "chain_shield"
    weapon_id: str = "sword"
    missile_weapon_id: str | None = None
    alignment: str = "law"
    is_retainer: bool = False
    xp_target_class: str | None = None
    class_levels: dict[str, int] = field(default_factory=dict)
    class_xp: dict[str, int] = field(default_factory=dict)
    weapon_broken: bool = False
    weapon_silver: bool = False
    weapon_magic_bonus: int = 0
    ammo: int = 0
    torches: int = 0
    oil_flasks: int = 0
    rations_days: int = 0
    loose_gp: int = 0
    loose_ep: int = 0
    loose_sp: int = 0
    loose_cp: int = 0
    loose_gems_count: int = 0
    loose_gems_value_gp: int = 0
    magic_items: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    misc_gear_cn: int = 80
    containers: list[Container] = field(default_factory=list)
    prepared_spells: list[str] = field(default_factory=list)
    active_effects: dict[str, Any] = field(default_factory=dict)
    conditions: dict[str, Any] = field(default_factory=dict)
    hidden_loyalty: int = 8
    is_alive: bool = True

    def __post_init__(self) -> None:
        if self.char_class == "elf":
            if self.xp_target_class not in ("fighting_man", "magic_user"):
                self.xp_target_class = "fighting_man"
            self.class_levels.setdefault("fighting_man", 1)
            self.class_levels.setdefault("magic_user", 1)
            self.class_xp.setdefault("fighting_man", 0)
            self.class_xp.setdefault("magic_user", 0)
        else:
            self.class_levels.setdefault(self.char_class, 1)
            self.class_xp.setdefault(self.char_class, 0)

    def _active_career_key(self) -> str:
        return self.xp_target_class or self.char_class if self.char_class == "elf" else self.char_class

    @property
    def level(self) -> int:
        return int(self.class_levels[self._active_career_key()])

    @level.setter
    def level(self, value: int) -> None:
        self.class_levels[self._active_career_key()] = int(value)

    @property
    def xp(self) -> int:
        return int(self.class_xp[self._active_career_key()])

    @xp.setter
    def xp(self, value: int) -> None:
        self.class_xp[self._active_career_key()] = int(value)

    def active_elf_class(self) -> str | None:
        return self.xp_target_class if self.char_class == "elf" else None

    def ac(self, ruleset: Ruleset) -> int:
        base = int(ruleset.combat["armor_types"][self.armor_type]["base_ac"])
        if "ring_protection_1" in self.magic_items:
            base -= 1
        return base

    def apply_damage(self, amount: int) -> int:
        if amount <= 0 or not self.is_alive:
            return 0
        before = self.hp
        self.hp = max(0, self.hp - int(amount))
        if self.hp == 0:
            self.is_alive = False
        return before - self.hp

    def apply_heal(self, amount: int) -> int:
        if amount <= 0 or not self.is_alive:
            return 0
        before = self.hp
        self.hp = min(self.max_hp, self.hp + int(amount))
        return self.hp - before

    def total_encumbrance_cn(self, ruleset: Ruleset) -> int:
        armor_cn = int(ruleset.combat["armor_types"][self.armor_type]["weight_cn"])
        melee_cn = int(ruleset.combat["melee_weapons"][self.weapon_id]["weight_cn"])
        missile_cn = (
            int(ruleset.combat["missile_weapons"][self.missile_weapon_id]["weight_cn"])
            if self.missile_weapon_id
            else 0
        )
        supplies_cn = (self.torches * 10) + (self.oil_flasks * 30) + self.ammo + (self.rations_days * 10)
        containers_cn = sum(c.total_cn() for c in self.containers)
        loose_cn = self.loose_gp + self.loose_ep + self.loose_sp + self.loose_cp + self.loose_gems_count
        return armor_cn + melee_cn + missile_cn + self.misc_gear_cn + supplies_cn + containers_cn + loose_cn

    def movement_band(self, ruleset: Ruleset) -> dict[str, Any]:
        return ruleset.encumbrance_band(self.total_encumbrance_cn(ruleset))

    def carried_treasure_value_gp(self) -> int:
        gp = self.loose_gp + sum(c.coins_gp for c in self.containers if not c.dropped)
        ep = self.loose_ep + sum(c.coins_ep for c in self.containers if not c.dropped)
        sp = self.loose_sp + sum(c.coins_sp for c in self.containers if not c.dropped)
        cp = self.loose_cp + sum(c.coins_cp for c in self.containers if not c.dropped)
        gems = self.loose_gems_value_gp + sum(c.gems_value_gp for c in self.containers if not c.dropped)
        return ((cp + sp * 10 + ep * 50 + gp * 100) // 100) + gems

    def public_summary(self, ruleset: Ruleset) -> dict[str, Any]:
        band = self.movement_band(ruleset)
        return {
            "actor_id": self.actor_id,
            "name": self.name,
            "char_class": self.char_class,
            "xp_target_class": self.xp_target_class,
            "level": self.level,
            "class_levels": dict(self.class_levels),
            "xp": self.xp,
            "class_xp": dict(self.class_xp),
            "hp": self.hp,
            "max_hp": self.max_hp,
            "ac": self.ac(ruleset),
            "armor_type": self.armor_type,
            "weapon_id": self.weapon_id,
            "weapon_broken": self.weapon_broken,
            "weapon_silver": self.weapon_silver,
            "missile_weapon_id": self.missile_weapon_id,
            "ammo": self.ammo,
            "torches": self.torches,
            "oil_flasks": self.oil_flasks,
            "is_retainer": self.is_retainer,
            "is_alive": self.is_alive,
            "encumbrance_cn": self.total_encumbrance_cn(ruleset),
            "movement_band": band["id"],
            "feet_per_turn": band["feet_per_turn"],
            "overloaded": band["overloaded"],
            "conditions": dict(self.conditions),
            "active_effects": dict(self.active_effects),
            "prepared_spells": list(self.prepared_spells),
            "magic_items": list(self.magic_items),
            "items": list(self.items),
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
    is_retainer: bool = False,
    items: list[str] | None = None,
    oil_flasks: int | None = None,
    torches: int | None = None,
) -> Actor:
    spec = ruleset.class_spec(char_class)
    if xp_target_class is not None and char_class == "elf" and xp_target_class not in spec["dual_classes"]:
        raise ValueError(f"Invalid elf role: {xp_target_class!r}")
    if armor_type not in ruleset.combat["armor_types"]:
        raise ValueError(f"Unknown armor_type: {armor_type!r}")
    if weapon_id not in ruleset.combat["melee_weapons"]:
        raise ValueError(f"Unknown weapon_id: {weapon_id!r}")
    if missile_weapon_id is not None and missile_weapon_id not in ruleset.combat["missile_weapons"]:
        raise ValueError(f"Unknown missile_weapon_id: {missile_weapon_id!r}")

    scores = dict(abilities) if abilities is not None else roll_abilities(rng)
    if char_class == "magic_user":
        armor_type = "no_armor"
        if weapon_id not in ("dagger", "staff"):
            weapon_id = "dagger"
        missile_weapon_id = None
    elif char_class == "cleric":
        if weapon_id not in spec["allowed_weapons"]:
            weapon_id = "mace"
        missile_weapon_id = None

    con_mod = ruleset.con_hp_mod(scores["con"])
    row = ruleset.progression_row(char_class, 1, xp_target_class)
    die_hp = max(1, rng.randint(1, 6) + con_mod)
    extra_dice = sum(max(1, rng.randint(1, 6) + con_mod) for _ in range(max(0, int(row["hd_dice"]) - 1)))
    max_hp = die_hp + extra_dice + int(row["hd_pip"])
    pack = Container(container_id=f"{actor_id}_pack", kind="backpack", capacity_cn=300, base_weight_cn=80)

    levels = {"fighting_man": 1, "magic_user": 1} if char_class == "elf" else {char_class: 1}
    xps = {"fighting_man": 0, "magic_user": 0} if char_class == "elf" else {char_class: 0}
    default_torches = (6 if not is_retainer else 0) if torches is None else int(torches)
    default_oil = 0 if oil_flasks is None else int(oil_flasks)
    default_rations = 7 if not is_retainer else 3
    default_ammo = 20 if missile_weapon_id else 0

    return Actor(
        actor_id=actor_id,
        name=name,
        char_class=char_class,
        abilities=scores,
        max_hp=max_hp,
        hp=max_hp,
        armor_type=armor_type,
        weapon_id=weapon_id,
        missile_weapon_id=missile_weapon_id,
        alignment=alignment,
        is_retainer=is_retainer,
        xp_target_class=xp_target_class or ("fighting_man" if char_class == "elf" else None),
        class_levels=levels,
        class_xp=xps,
        ammo=default_ammo,
        torches=default_torches,
        oil_flasks=default_oil,
        rations_days=default_rations,
        items=list(items or []),
        containers=[pack],
        hidden_loyalty=max(3, min(18, 8 + ruleset.charisma_stats(scores["cha"])[1])),
    )


class Party:
    """Active troupe container tracking phase, banked/dungeon treasure, supplies, XP, and heirs."""

    def __init__(self, leader: Actor, starting_gp: int = 100) -> None:
        self.actors: dict[str, Actor] = {leader.actor_id: leader}
        self.leader_id = leader.actor_id
        self.surface_bank_gp: int = int(starting_gp)
        self.pending_monster_xp: int = 0
        self.free_starter_hires_used: int = 0
        self.phase: str = "surface"  # "surface" or "dungeon"
        self.attempted_hires: set[str] = set()
        self.days_rested_consecutive: int = 0
        self.campaign_day: int = 1

    def leader(self) -> Actor:
        return self.actors[self.leader_id]

    def living_members(self) -> list[Actor]:
        return [a for a in self.actors.values() if a.is_alive]

    def dungeon_loot_value_gp(self) -> int:
        return sum(a.carried_treasure_value_gp() for a in self.living_members())

    def party_feet_per_turn(self, ruleset: Ruleset) -> int:
        living = self.living_members()
        if not living:
            return 0
        return min(int(a.movement_band(ruleset)["feet_per_turn"]) for a in living)

    def add_treasure_hoard(
        self,
        gp: int = 0,
        sp: int = 0,
        gems_count: int = 0,
        gems_value_gp: int = 0,
        magic_items: list[str] | None = None,
        ep: int = 0,
        cp: int = 0,
        key_items: list[str] | None = None,
    ) -> dict[str, Any]:
        """Distribute physical coins and gems into living backpacks/sacks; overflow into loose carry."""
        living = self.living_members()
        if not living:
            raise ValueError("Cannot collect treasure with no living members")
        rem_gp, rem_ep, rem_sp, rem_cp, rem_gems, rem_gems_val = gp, ep, sp, cp, gems_count, gems_value_gp
        for actor in living:
            for box in actor.containers:
                if rem_gp == 0 and rem_ep == 0 and rem_sp == 0 and rem_cp == 0 and rem_gems == 0:
                    break
                fgp, fep, fsp, fcp, fgems = box.add_physical_coins(
                    gp=rem_gp, ep=rem_ep, sp=rem_sp, cp=rem_cp, gems_count=rem_gems, gems_value_gp=rem_gems_val
                )
                if rem_gems > 0 and fgems > 0:
                    took_val = (rem_gems_val * fgems) // rem_gems
                    rem_gems_val -= took_val
                rem_gp -= fgp
                rem_ep -= fep
                rem_sp -= fsp
                rem_cp -= fcp
                rem_gems -= fgems
        carrier = living[0]
        carrier.loose_gp += rem_gp
        carrier.loose_ep += rem_ep
        carrier.loose_sp += rem_sp
        carrier.loose_cp += rem_cp
        carrier.loose_gems_count += rem_gems
        carrier.loose_gems_value_gp += rem_gems_val
        for item in magic_items or []:
            carrier.magic_items.append(item)
        for kitem in key_items or []:
            carrier.items.append(kitem)
        return {
            "gp": gp,
            "ep": ep,
            "sp": sp,
            "cp": cp,
            "gems_count": gems_count,
            "gems_value_gp": gems_value_gp,
            "magic_items": list(magic_items or []),
            "key_items": list(key_items or []),
            "total_value_gp": ((cp + sp * 10 + ep * 50 + gp * 100) // 100) + gems_value_gp,
        }

    def double_carried_treasure(self) -> dict[str, int]:
        """Double coins and gems currently carried by living party members."""
        before_gp = self.dungeon_loot_value_gp()
        for actor in self.living_members():
            actor.loose_gp *= 2
            actor.loose_ep *= 2
            actor.loose_sp *= 2
            actor.loose_cp *= 2
            actor.loose_gems_count *= 2
            actor.loose_gems_value_gp *= 2
            for box in actor.containers:
                if not box.dropped:
                    box.coins_gp *= 2
                    box.coins_ep *= 2
                    box.coins_sp *= 2
                    box.coins_cp *= 2
                    box.gems_count *= 2
                    box.gems_value_gp *= 2
        return {"before_gp": before_gp, "after_gp": self.dungeon_loot_value_gp()}

    def vanish_carried_treasure(self) -> dict[str, int]:
        """Remove all coins and gems currently carried by living party members."""
        before_gp = self.dungeon_loot_value_gp()
        for actor in self.living_members():
            actor.loose_gp = 0
            actor.loose_ep = 0
            actor.loose_sp = 0
            actor.loose_cp = 0
            actor.loose_gems_count = 0
            actor.loose_gems_value_gp = 0
            for box in actor.containers:
                if not box.dropped:
                    box.coins_gp = 0
                    box.coins_ep = 0
                    box.coins_sp = 0
                    box.coins_cp = 0
                    box.gems_count = 0
                    box.gems_value_gp = 0
        return {"lost_gp": before_gp, "after_gp": 0}

    def drop_containers(self, actor_id: str) -> int:
        actor = self.actors[actor_id]
        if not actor.is_alive:
            raise ValueError(f"Dead actor {actor_id!r} cannot act")
        dropped_cn = 0
        for box in actor.containers:
            if not box.dropped:
                dropped_cn += box.total_cn()
                box.dropped = True
        return dropped_cn

    def set_elf_role(self, actor_id: str, role: str) -> dict[str, Any]:
        if self.phase != "surface":
            raise PermissionError("Elf career role can only be changed on the surface between expeditions")
        actor = self.actors[actor_id]
        if not actor.is_alive:
            raise ValueError("Dead actor cannot change role")
        if actor.char_class != "elf":
            raise ValueError("Only Elf actors switch active career role")
        if role not in ("fighting_man", "magic_user"):
            raise ValueError(f"Invalid elf role: {role!r}")
        actor.xp_target_class = role
        return {"actor_id": actor_id, "xp_target_class": role, "level": actor.level, "xp": actor.xp}

    def buy_gear(self, actor_id: str, item_id: str, qty: int, ruleset: Ruleset) -> dict[str, Any]:
        if self.phase != "surface":
            raise PermissionError("Gear can only be purchased at the surface")
        if qty <= 0:
            raise ValueError("Quantity must be positive")
        actor = self.actors[actor_id]
        if not actor.is_alive:
            raise ValueError("Dead actor cannot buy gear")

        if item_id in ruleset.combat["armor_types"]:
            if qty != 1:
                raise ValueError("Buy armor one set at a time")
            armor = ruleset.combat["armor_types"][item_id]
            cost = int(armor["cost_gp"])
            allowed = ruleset.class_spec(actor.char_class)["allowed_armor"]
            base_kind = item_id.split("_")[0] if item_id != "no_armor" else "none"
            if base_kind == "shield":
                base_kind = "shield"
            if base_kind not in allowed and item_id != "no_armor":
                raise ValueError(f"{actor.char_class} cannot wear {item_id}")
            if self.surface_bank_gp < cost:
                raise ValueError("Insufficient banked gold")
            self.surface_bank_gp -= cost
            actor.armor_type = item_id
            return {"bought": item_id, "cost_gp": cost, "bank_gp": self.surface_bank_gp}

        if item_id in ruleset.combat["melee_weapons"]:
            if qty != 1:
                raise ValueError("Buy melee weapons one at a time")
            wep = ruleset.combat["melee_weapons"][item_id]
            cost = int(wep["cost_gp"])
            if self.surface_bank_gp < cost:
                raise ValueError("Insufficient banked gold")
            allowed_wep = ruleset.class_spec(actor.char_class)["allowed_weapons"]
            if isinstance(allowed_wep, list) and item_id not in allowed_wep:
                raise ValueError(f"{actor.char_class} cannot wield {item_id}")
            self.surface_bank_gp -= cost
            actor.weapon_id = item_id
            actor.weapon_broken = False
            actor.weapon_silver = False
            return {"bought": item_id, "cost_gp": cost, "bank_gp": self.surface_bank_gp}

        if item_id in ruleset.combat["missile_weapons"]:
            if qty != 1:
                raise ValueError("Buy missile weapons one at a time")
            if actor.char_class in ("magic_user", "cleric"):
                raise ValueError(f"{actor.char_class} cannot wield missile bows/crossbows")
            mep = ruleset.combat["missile_weapons"][item_id]
            cost = int(mep["cost_gp"])
            if self.surface_bank_gp < cost:
                raise ValueError("Insufficient banked gold")
            self.surface_bank_gp -= cost
            actor.missile_weapon_id = item_id
            return {"bought": item_id, "cost_gp": cost, "bank_gp": self.surface_bank_gp}

        catalog = ruleset.exploration["gear_catalog"]
        if item_id not in catalog:
            raise ValueError(f"Unknown item_id: {item_id!r}")
        entry = catalog[item_id]
        total_cost = int(entry["cost_gp"]) * qty
        if self.surface_bank_gp < total_cost:
            raise ValueError("Insufficient banked gold")
        self.surface_bank_gp -= total_cost
        if item_id == "torches_6":
            actor.torches += 6 * qty
        elif item_id == "oil_flask":
            actor.oil_flasks += qty
        elif item_id in ("arrows_20", "quarrels_30"):
            actor.ammo += int(entry["ammo"]) * qty
        elif item_id == "silver_dagger":
            actor.weapon_id = "dagger"
            actor.weapon_broken = False
            actor.weapon_silver = True
        elif item_id in ("rations_standard_week", "rations_iron_week"):
            actor.rations_days += 7 * qty
        elif item_id in ("backpack", "large_sack", "small_sack"):
            for i in range(qty):
                cid = f"{actor_id}_{item_id}_{len(actor.containers) + 1}"
                actor.containers.append(
                    Container(cid, item_id, capacity_cn=int(entry["capacity_cn"]), base_weight_cn=int(entry["weight_cn"]))
                )
        else:
            actor.misc_gear_cn += int(entry["weight_cn"]) * qty
        return {"bought": item_id, "qty": qty, "cost_gp": total_cost, "bank_gp": self.surface_bank_gp}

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
        missile_weapon_id: str | None = None,
    ) -> dict[str, Any]:
        if self.phase != "surface":
            raise PermissionError("Retainers can only be recruited at the surface")
        if retainer_id in self.actors:
            raise ValueError(f"Duplicate actor_id {retainer_id!r}")
        if retainer_id in self.attempted_hires:
            raise ValueError(f"Hiring already attempted for candidate {retainer_id!r}")

        leader = self.leader()
        max_retainers, cha_loyalty = ruleset.charisma_stats(leader.abilities["cha"])
        current_retainers = sum(1 for a in self.living_members() if a.is_retainer)
        if current_retainers >= max_retainers:
            return {"accepted": False, "reason": "charisma_cap_reached", "cap": max_retainers}

        if free_starter:
            cap = int(ruleset.classes["retainers"]["starter_free_retainer_cap"])
            if self.free_starter_hires_used >= cap:
                return {"accepted": False, "reason": "starter_free_cap_reached", "cap": cap}
            retainer = build_starter_actor(
                actor_id=retainer_id,
                name=name,
                char_class=char_class,
                rng=rng,
                ruleset=ruleset,
                armor_type=armor_type,
                weapon_id=weapon_id,
                missile_weapon_id=missile_weapon_id,
                is_retainer=True,
            )
            self.free_starter_hires_used += 1
            self.attempted_hires.add(retainer_id)
            retainer.hidden_loyalty = max(3, min(18, rng.roll(6, 3)[0] + cha_loyalty))
            self.actors[retainer_id] = retainer
            return {"accepted": True, "free_starter": True, "actor_id": retainer_id}

        fee = int(ruleset.classes["retainers"]["retainer_hire_fee_gp"])
        if self.surface_bank_gp < fee:
            return {"accepted": False, "reason": "insufficient_bank_gp", "fee_gp": fee}

        self.attempted_hires.add(retainer_id)
        self.surface_bank_gp -= fee
        total_2d6 = max(2, min(12, rng.roll(6, 2)[0] + cha_loyalty))
        outcome = "uncertain"
        bonus = 0
        for row in ruleset.classes["retainers"]["hiring_reaction_2d6"]:
            if row["min"] <= total_2d6 <= row["max"]:
                outcome = row["outcome"]
                bonus = int(row.get("loyalty_bonus", 0))
                break
        if outcome not in ("accept", "enthusiastic"):
            return {"accepted": False, "roll": total_2d6, "outcome": outcome, "fee_spent_gp": fee}

        retainer = build_starter_actor(
            actor_id=retainer_id,
            name=name,
            char_class=char_class,
            rng=rng,
            ruleset=ruleset,
            armor_type=armor_type,
            weapon_id=weapon_id,
            missile_weapon_id=missile_weapon_id,
            is_retainer=True,
        )
        retainer.hidden_loyalty = max(3, min(18, rng.roll(6, 3)[0] + cha_loyalty + bonus))
        self.actors[retainer_id] = retainer
        return {"accepted": True, "roll": total_2d6, "outcome": outcome, "fee_spent_gp": fee, "actor_id": retainer_id}

    def return_to_surface(self, ruleset: Ruleset) -> dict[str, Any]:
        """Bank carried dungeon wealth and award treasure + slain-monster XP (1.0 PC / 0.5 retainer)."""
        living = self.living_members()
        if not living:
            raise ValueError("No living party members remain to return treasure")
        treasure_gp = self.dungeon_loot_value_gp()
        monster_xp = self.pending_monster_xp
        total_xp_pool = treasure_gp + monster_xp
        ratio = float(ruleset.classes["retainers"]["retainer_xp_share_ratio"])
        total_shares = sum(ratio if a.is_retainer else 1.0 for a in living)
        unit_xp = total_xp_pool / max(0.5, total_shares)

        awarded: dict[str, int] = {}
        for actor in living:
            share_weight = ratio if actor.is_retainer else 1.0
            spec = ruleset.class_spec(actor.char_class)
            pr_key = spec["prime_requisite"]
            if pr_key == "str_or_int":
                pr_score = actor.abilities["int"] if actor.xp_target_class == "magic_user" else actor.abilities["str"]
            else:
                pr_score = actor.abilities[pr_key]
            pct = ruleset.prime_req_xp_pct(pr_score)
            gain = max(0, round(unit_xp * share_weight * (100 + pct) / 100.0))
            actor.xp += gain
            awarded[actor.actor_id] = gain

        for actor in living:
            actor.loose_gp = 0
            actor.loose_ep = 0
            actor.loose_sp = 0
            actor.loose_cp = 0
            actor.loose_gems_count = 0
            actor.loose_gems_value_gp = 0
            for box in actor.containers:
                box.coins_gp = 0
                box.coins_ep = 0
                box.coins_sp = 0
                box.coins_cp = 0
                box.gems_count = 0
                box.gems_value_gp = 0

        self.surface_bank_gp += treasure_gp
        self.pending_monster_xp = 0
        self.phase = "surface"
        self.days_rested_consecutive = 0
        return {
            "returned_gp": treasure_gp,
            "monster_xp_pool": monster_xp,
            "total_xp_pool": total_xp_pool,
            "awarded": awarded,
            "surface_bank_gp": self.surface_bank_gp,
        }

    def level_up(self, actor_id: str, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        """Method II level-up: surface-only, capped per class, keep-if-higher HP preserving wounds."""
        if self.phase != "surface":
            raise PermissionError("Level advancement requires safe return to the surface")
        actor = self.actors[actor_id]
        if not actor.is_alive:
            raise ValueError(f"Dead actor {actor_id!r} cannot advance")
        cap = ruleset.max_level(actor.char_class, actor.active_elf_class())
        if actor.level >= cap:
            return {"leveled_up": False, "reason": "level_cap_reached", "cap": cap}

        next_level = actor.level + 1
        row = ruleset.progression_row(actor.char_class, next_level, actor.active_elf_class())
        if actor.xp < int(row["xp"]):
            return {"leveled_up": False, "reason": "insufficient_xp", "xp_needed": int(row["xp"])}

        damage_taken = max(0, actor.max_hp - actor.hp)
        con_mod = ruleset.con_hp_mod(actor.abilities["con"])
        reroll = sum(max(1, rng.randint(1, 6) + con_mod) for _ in range(int(row["hd_dice"]))) + int(row["hd_pip"])
        new_max = max(actor.max_hp, reroll)
        actor.level = next_level
        actor.max_hp = new_max
        actor.hp = max(1, new_max - damage_taken)
        return {"leveled_up": True, "level": actor.level, "reroll": reroll, "max_hp": actor.max_hp, "hp": actor.hp}

    def promote_retainer(self, retainer_id: str) -> dict[str, Any]:
        if self.leader().is_alive and self.phase != "surface":
            raise PermissionError("Living leader cannot abdicate mid-dungeon")
        retainer = self.actors[retainer_id]
        if not retainer.is_alive or retainer_id == self.leader_id:
            return {"promoted": False, "reason": "invalid_retainer_promotion"}
        retainer.is_retainer = False
        self.leader_id = retainer_id
        return {"promoted": True, "new_leader_id": retainer_id}

    def apply_heir(
        self,
        new_id: str,
        name: str,
        rng: DiceStream,
        ruleset: Ruleset,
        char_class: str = "fighting_man",
    ) -> dict[str, Any]:
        if self.phase != "surface":
            raise PermissionError("Heir succession must be settled at the surface")
        if self.leader().is_alive:
            raise ValueError("Cannot invoke heir succession while leader is alive")
        if new_id in self.actors:
            raise ValueError(f"Duplicate actor_id {new_id!r}")
        tax_pct = int(ruleset.classes["retainers"]["heir_estate_tax_pct"])
        tax = (self.surface_bank_gp * tax_pct) // 100
        self.surface_bank_gp -= tax
        heir = build_starter_actor(new_id, name, char_class, rng, ruleset)
        self.actors[new_id] = heir
        self.leader_id = new_id
        return {"heir_id": new_id, "tax_paid_gp": tax, "remaining_estate_gp": self.surface_bank_gp}
