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

    def summary(self) -> dict[str, Any]:
        return {
            "container_id": self.container_id,
            "kind": self.kind,
            "capacity_cn": self.capacity_cn,
            "contents_cn": self.contents_cn(),
            "available_cn": self.available_cn(),
            "dropped": self.dropped,
            "coins": {
                "gp": self.coins_gp,
                "ep": self.coins_ep,
                "sp": self.coins_sp,
                "cp": self.coins_cp,
                "gems_count": self.gems_count,
                "gems_value_gp": self.gems_value_gp,
            },
        }


@dataclass
class Actor:
    actor_id: str
    name: str
    char_class: str
    abilities: dict[str, int]
    max_hp: int
    hp: int
    armor_type: str = "chain_shield"
    weapon_id: str | None = "sword"
    missile_weapon_id: str | None = None
    alignment: str = "law"
    is_retainer: bool = False
    xp_target_class: str | None = None
    class_levels: dict[str, int] = field(default_factory=dict)
    class_xp: dict[str, int] = field(default_factory=dict)
    weapon_broken: bool = False
    weapon_corroded: bool = False
    weapon_silver: bool = False
    posture: str = "front"
    posted_node_id: str | None = None
    encounter_withdrawn: bool = False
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
    misc_items: list[str] = field(default_factory=list)
    hp_rolls: list[int] = field(default_factory=list)
    has_lantern: bool = False
    monthly_wage_gp: int = 0
    treasure_share_ratio: float = 0.0
    days_since_paid: int = 0
    shaken_fled: bool = False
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

    def weapon_display(self) -> str:
        if self.weapon_corroded:
            return "unarmed (rusted)"
        if not self.weapon_id:
            return "unarmed"
        if self.weapon_broken:
            return f"{self.weapon_id} (broken)"
        return self.weapon_id

    def encumbrance_breakdown(self, ruleset: Ruleset) -> dict[str, Any]:
        armor_cn = int(ruleset.combat["armor_types"][self.armor_type]["weight_cn"])
        melee_cn = (
            0
            if (not self.weapon_id or self.weapon_corroded)
            else int(ruleset.combat["melee_weapons"][self.weapon_id]["weight_cn"])
        )
        missile_cn = (
            int(ruleset.combat["missile_weapons"][self.missile_weapon_id]["weight_cn"])
            if self.missile_weapon_id
            else 0
        )
        torches_cn = self.torches * 10
        oil_cn = self.oil_flasks * 30
        ammo_cn = self.ammo
        rations_cn = self.rations_days * 10
        lantern_cn = int(ruleset.exploration["gear_catalog"]["lantern"]["weight_cn"]) if self.has_lantern else 0
        spare_items_cn = 0
        melee_tbl = ruleset.combat["melee_weapons"]
        missile_tbl = ruleset.combat["missile_weapons"]
        gear_tbl = ruleset.exploration["gear_catalog"]
        item_weights = ruleset.exploration["item_weights_cn"]
        for it in [*self.items, *self.magic_items]:
            if it in melee_tbl:
                spare_items_cn += int(melee_tbl[it]["weight_cn"])
            elif it in missile_tbl:
                spare_items_cn += int(missile_tbl[it]["weight_cn"])
            elif it in gear_tbl and it != "lantern":
                spare_items_cn += int(gear_tbl[it]["weight_cn"])
            elif it == "potion" or it.startswith("potion"):
                spare_items_cn += int(item_weights["potion"])
            elif it == "scroll" or it.startswith("scroll"):
                spare_items_cn += int(item_weights["scroll"])
            elif it == "wand" or it.startswith("wand"):
                spare_items_cn += int(item_weights["wand"])
            elif it == "staff" or it.startswith("staff"):
                spare_items_cn += int(item_weights["staff"])
        containers_cn = sum(c.total_cn() for c in self.containers)
        loose_cn = self.loose_gp + self.loose_ep + self.loose_sp + self.loose_cp + self.loose_gems_count
        total_cn = (
            armor_cn
            + melee_cn
            + missile_cn
            + self.misc_gear_cn
            + torches_cn
            + oil_cn
            + ammo_cn
            + rations_cn
            + lantern_cn
            + spare_items_cn
            + containers_cn
            + loose_cn
        )
        band = ruleset.encumbrance_band(total_cn)
        return {
            "armor_cn": armor_cn,
            "melee_weapon_cn": melee_cn,
            "missile_weapon_cn": missile_cn,
            "misc_gear_cn": self.misc_gear_cn,
            "torches_cn": torches_cn,
            "oil_cn": oil_cn,
            "ammo_cn": ammo_cn,
            "rations_cn": rations_cn,
            "lantern_cn": lantern_cn,
            "spare_items_cn": spare_items_cn,
            "containers_cn": containers_cn,
            "loose_cn": loose_cn,
            "total_cn": total_cn,
            "movement_band": band["id"],
            "feet_per_turn": band["feet_per_turn"],
            "overloaded": band["overloaded"],
            "band_limits": [b["max_cn"] for b in ruleset.exploration["encumbrance_bands"]],
        }

    def total_encumbrance_cn(self, ruleset: Ruleset) -> int:
        return int(self.encumbrance_breakdown(ruleset)["total_cn"])

    def sheet(self, ruleset: Ruleset) -> dict[str, Any]:
        save_cats = tuple(ruleset.classes["saving_throws"]["categories"])
        saves = {
            cat: ruleset.save_target(
                self.char_class, self.level, cat, self.active_elf_class(), elf_levels=self.class_levels
            )
            for cat in save_cats
        }
        if self.weapon_corroded:
            wep_status = "corroded"
        elif not self.weapon_id:
            wep_status = "unarmed"
        elif self.weapon_broken:
            wep_status = "broken"
        else:
            wep_status = "usable"
        enc = self.encumbrance_breakdown(ruleset)
        return {
            "actor_id": self.actor_id,
            "name": self.name,
            "char_class": self.char_class,
            "xp_target_class": self.xp_target_class,
            "alignment": self.alignment,
            "level": self.level,
            "class_levels": dict(self.class_levels),
            "xp": self.xp,
            "next_level_xp": self.next_level_xp(ruleset),
            "class_xp": dict(self.class_xp),
            "abilities": dict(self.abilities),
            "hp": self.hp,
            "max_hp": self.max_hp,
            "hp_rolls": list(self.hp_rolls),
            "ac": self.ac(ruleset),
            "armor_type": self.armor_type,
            "weapon_id": self.weapon_id,
            "weapon_display": self.weapon_display(),
            "weapon_status": wep_status,
            "weapon_silver": self.weapon_silver,
            "missile_weapon_id": self.missile_weapon_id,
            "ammo": self.ammo,
            "saves": saves,
            "encumbrance": enc,
            "items": list(self.items),
            "misc_items": list(self.misc_items),
            "magic_items": list(self.magic_items),
            "containers": [c.summary() for c in self.containers],
            "coins": self.coins_summary(),
            "torches": self.torches,
            "oil_flasks": self.oil_flasks,
            "has_lantern": self.has_lantern,
            "rations_days": self.rations_days,
            "prepared_spells": list(self.prepared_spells),
            "conditions": dict(self.conditions),
            "active_effects": dict(self.active_effects),
            "posture": self.posture,
            "posted_node_id": self.posted_node_id,
            "encounter_withdrawn": self.encounter_withdrawn,
            "shaken_fled": self.shaken_fled,
            "is_alive": self.is_alive,
            "is_retainer": self.is_retainer,
            "public_hire_terms": {
                "monthly_wage_gp": self.monthly_wage_gp,
                "treasure_share_ratio": self.treasure_share_ratio,
            }
            if self.is_retainer
            else None,
        }

    def movement_band(self, ruleset: Ruleset) -> dict[str, Any]:
        return ruleset.encumbrance_band(self.total_encumbrance_cn(ruleset))

    def carried_treasure_value_gp(self) -> int:
        c = self.coins_summary()
        return ((c["cp"] + c["sp"] * 10 + c["ep"] * 50 + c["gp"] * 100) // 100) + c["gems_value_gp"]

    def coins_summary(self) -> dict[str, int]:
        return {
            "gp": self.loose_gp + sum(c.coins_gp for c in self.containers if not c.dropped),
            "ep": self.loose_ep + sum(c.coins_ep for c in self.containers if not c.dropped),
            "sp": self.loose_sp + sum(c.coins_sp for c in self.containers if not c.dropped),
            "cp": self.loose_cp + sum(c.coins_cp for c in self.containers if not c.dropped),
            "gems_count": self.loose_gems_count + sum(c.gems_count for c in self.containers if not c.dropped),
            "gems_value_gp": self.loose_gems_value_gp + sum(c.gems_value_gp for c in self.containers if not c.dropped),
        }

    def next_level_xp(self, ruleset: Ruleset) -> int | None:
        cap = ruleset.max_level(self.char_class, self.active_elf_class())
        if self.level >= cap:
            return None
        return int(ruleset.progression_row(self.char_class, self.level + 1, self.active_elf_class())["xp"])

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
            "next_level_xp": self.next_level_xp(ruleset),
            "class_xp": dict(self.class_xp),
            "abilities": dict(self.abilities),
            "hp": self.hp,
            "max_hp": self.max_hp,
            "hp_rolls": list(self.hp_rolls),
            "ac": self.ac(ruleset),
            "armor_type": self.armor_type,
            "weapon_id": self.weapon_id,
            "weapon_display": self.weapon_display(),
            "weapon_broken": self.weapon_broken,
            "weapon_corroded": self.weapon_corroded,
            "weapon_silver": self.weapon_silver,
            "posture": self.posture,
            "posted_node_id": self.posted_node_id,
            "encounter_withdrawn": self.encounter_withdrawn,
            "missile_weapon_id": self.missile_weapon_id,
            "ammo": self.ammo,
            "torches": self.torches,
            "oil_flasks": self.oil_flasks,
            "has_lantern": self.has_lantern,
            "is_retainer": self.is_retainer,
            "monthly_wage_gp": self.monthly_wage_gp,
            "treasure_share_ratio": self.treasure_share_ratio,
            "shaken_fled": self.shaken_fled,
            "is_alive": self.is_alive,
            "encumbrance_cn": self.total_encumbrance_cn(ruleset),
            "movement_band": band["id"],
            "feet_per_turn": band["feet_per_turn"],
            "overloaded": band["overloaded"],
            "coins": self.coins_summary(),
            "containers": [c.summary() for c in self.containers],
            "conditions": dict(self.conditions),
            "active_effects": dict(self.active_effects),
            "prepared_spells": list(self.prepared_spells),
            "magic_items": list(self.magic_items),
            "items": list(self.items),
            "misc_items": list(self.misc_items),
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
    has_lantern: bool | None = None,
    monthly_wage_gp: int = 0,
    treasure_share_ratio: float = 0.0,
    level: int = 1,
    xp: int = 0,
    hp: int | None = None,
    max_hp: int | None = None,
    posture: str = "front",
) -> Actor:
    spec = ruleset.class_spec(char_class)
    if xp_target_class is not None and char_class == "elf" and xp_target_class not in spec["dual_classes"]:
        raise ValueError(f"Invalid elf role: {xp_target_class!r}")
    if armor_type not in ruleset.combat["armor_types"]:
        raise ValueError(f"Unknown armor_type: {armor_type!r}")
    if weapon_id is not None and weapon_id not in ruleset.combat["melee_weapons"]:
        raise ValueError(f"Unknown weapon_id: {weapon_id!r}")
    if missile_weapon_id is not None and missile_weapon_id not in ruleset.combat["missile_weapons"]:
        raise ValueError(f"Unknown missile_weapon_id: {missile_weapon_id!r}")
    if posture not in ("front", "rear", "withdrawn", "guarding"):
        raise ValueError(f"Invalid posture: {posture!r}")

    scores = dict(abilities) if abilities is not None else roll_abilities(rng)
    if char_class == "magic_user":
        armor_type = "no_armor"
        if weapon_id not in ("dagger", "staff", None):
            weapon_id = "dagger"
        missile_weapon_id = None
    elif char_class == "cleric":
        if weapon_id is not None and weapon_id not in spec["allowed_weapons"]:
            weapon_id = "mace"
        missile_weapon_id = None

    con_mod = ruleset.con_hp_mod(scores["con"])
    row = ruleset.progression_row(char_class, max(1, int(level)), xp_target_class)
    if max_hp is not None:
        resolved_max_hp = max(1, int(max_hp))
        hp_rolls = [resolved_max_hp]
    else:
        raw_die = rng.randint(1, 6)
        hp_rolls = [raw_die]
        die_hp = max(1, raw_die + con_mod)
        extra_dice = 0
        for _ in range(max(0, int(row["hd_dice"]) - 1)):
            r = rng.randint(1, 6)
            hp_rolls.append(r)
            extra_dice += max(1, r + con_mod)
        resolved_max_hp = die_hp + extra_dice + int(row["hd_pip"])
    resolved_hp = max(1, min(resolved_max_hp, int(hp))) if hp is not None else resolved_max_hp
    pack = Container(container_id=f"{actor_id}_pack", kind="backpack", capacity_cn=300, base_weight_cn=80)

    levels = {"fighting_man": max(1, int(level)), "magic_user": max(1, int(level))} if char_class == "elf" else {char_class: max(1, int(level))}
    xps = {"fighting_man": max(0, int(xp)), "magic_user": max(0, int(xp))} if char_class == "elf" else {char_class: max(0, int(xp))}
    default_torches = (6 if not is_retainer else 0) if torches is None else int(torches)
    default_oil = 0 if oil_flasks is None else int(oil_flasks)
    default_rations = 7 if not is_retainer else 3
    default_ammo = 20 if missile_weapon_id else 0
    clean_items = list(items or [])
    lantern_owned = bool(has_lantern) if has_lantern is not None else (default_oil > 0 or ("lantern" in clean_items))
    misc_items = ["lantern"] if lantern_owned else []
    if "lantern" in clean_items:
        clean_items = [it for it in clean_items if it != "lantern"]

    return Actor(
        actor_id=actor_id,
        name=name,
        char_class=char_class,
        abilities=scores,
        max_hp=resolved_max_hp,
        hp=resolved_hp,
        hp_rolls=hp_rolls,
        armor_type=armor_type,
        weapon_id=weapon_id,
        missile_weapon_id=missile_weapon_id,
        alignment=alignment,
        is_retainer=is_retainer,
        monthly_wage_gp=int(monthly_wage_gp),
        treasure_share_ratio=float(treasure_share_ratio),
        posture=posture,
        xp_target_class=xp_target_class or ("fighting_man" if char_class == "elf" else None),
        class_levels=levels,
        class_xp=xps,
        ammo=default_ammo,
        torches=default_torches,
        oil_flasks=default_oil,
        has_lantern=lantern_owned,
        rations_days=default_rations,
        items=clean_items,
        misc_items=misc_items,
        containers=[pack],
        hidden_loyalty=max(3, min(18, 8 + ruleset.charisma_stats(scores["cha"])[1])),
    )


def starter_kit_cost_gp(actor: Actor, ruleset: Ruleset) -> int:
    """Compute canonical gp cost of an actor's starting armor, weapons, light, and pack."""
    cost = int(ruleset.combat["armor_types"][actor.armor_type]["cost_gp"])
    if actor.weapon_id and not actor.weapon_corroded:
        cost += int(ruleset.combat["melee_weapons"][actor.weapon_id]["cost_gp"])
    for it in actor.items:
        if it in ruleset.combat["melee_weapons"]:
            cost += int(ruleset.combat["melee_weapons"][it]["cost_gp"])
    if actor.missile_weapon_id:
        cost += int(ruleset.combat["missile_weapons"][actor.missile_weapon_id]["cost_gp"])
        if actor.ammo > 0:
            pack_key = "quarrels_30" if "crossbow" in actor.missile_weapon_id else "arrows_20"
            pack = ruleset.exploration["gear_catalog"][pack_key]
            cost += math.ceil(actor.ammo / int(pack["ammo"])) * int(pack["cost_gp"])
    catalog = ruleset.exploration["gear_catalog"]
    if actor.has_lantern:
        cost += int(catalog["lantern"]["cost_gp"])
    cost += actor.oil_flasks * int(catalog["oil_flask"]["cost_gp"])
    if actor.torches > 0:
        cost += math.ceil(actor.torches / 6) * int(catalog["torches_6"]["cost_gp"])
    cost += len(actor.containers) * int(catalog["backpack"]["cost_gp"])
    return cost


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
        self.pending_hires: dict[str, dict[str, Any]] = {}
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

    def _extract_physical(
        self,
        actor: Actor,
        gp: int = 0,
        ep: int = 0,
        sp: int = 0,
        cp: int = 0,
        gems_count: int = 0,
    ) -> int:
        """Remove exact coins and gems from actor (non-dropped containers then loose); return gems_value removed."""
        if min(gp, ep, sp, cp, gems_count) < 0:
            raise ValueError("Quantities must be non-negative")
        avail = actor.coins_summary()
        for k, req in (("gp", gp), ("ep", ep), ("sp", sp), ("cp", cp), ("gems_count", gems_count)):
            if req > avail[k]:
                raise ValueError(f"Actor {actor.actor_id!r} holds only {avail[k]} {k}, cannot remove {req}")

        def _take_field(field_loose: str, field_box: str, needed: int) -> None:
            rem = needed
            cur_loose = getattr(actor, field_loose)
            take_l = min(rem, cur_loose)
            setattr(actor, field_loose, cur_loose - take_l)
            rem -= take_l
            for box in actor.containers:
                if rem == 0:
                    break
                if box.dropped:
                    continue
                cur_b = getattr(box, field_box)
                take_b = min(rem, cur_b)
                setattr(box, field_box, cur_b - take_b)
                rem -= take_b

        _take_field("loose_gp", "coins_gp", gp)
        _take_field("loose_ep", "coins_ep", ep)
        _take_field("loose_sp", "coins_sp", sp)
        _take_field("loose_cp", "coins_cp", cp)

        gems_val_taken = 0
        rem_g = gems_count
        if rem_g > 0 and actor.loose_gems_count > 0:
            take_l = min(rem_g, actor.loose_gems_count)
            part_v = (actor.loose_gems_value_gp * take_l) // actor.loose_gems_count
            actor.loose_gems_count -= take_l
            actor.loose_gems_value_gp -= part_v
            gems_val_taken += part_v
            rem_g -= take_l
        for box in actor.containers:
            if rem_g == 0:
                break
            if box.dropped or box.gems_count == 0:
                continue
            take_b = min(rem_g, box.gems_count)
            part_v = (box.gems_value_gp * take_b) // box.gems_count
            box.gems_count -= take_b
            box.gems_value_gp -= part_v
            gems_val_taken += part_v
            rem_g -= take_b
        return gems_val_taken

    def _deposit_physical(
        self,
        order: list[Actor],
        gp: int = 0,
        ep: int = 0,
        sp: int = 0,
        cp: int = 0,
        gems_count: int = 0,
        gems_value_gp: int = 0,
        magic_items: list[str] | None = None,
        key_items: list[str] | None = None,
    ) -> None:
        rem_gp, rem_ep, rem_sp, rem_cp, rem_gems, rem_gems_val = gp, ep, sp, cp, gems_count, gems_value_gp
        for actor in order:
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
        carrier = order[0]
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
        carrier_id: str | None = None,
    ) -> dict[str, Any]:
        """Distribute physical coins and gems into living backpacks/sacks; overflow into loose carry."""
        living = self.living_members()
        if not living:
            raise ValueError("Cannot collect treasure with no living members")
        if carrier_id is not None:
            pref = self.actors.get(carrier_id)
            if pref is None or not pref.is_alive:
                raise ValueError(f"Carrier {carrier_id!r} must be a living party member")
            order = [pref] + [a for a in living if a.actor_id != carrier_id]
        else:
            order = living
        self._deposit_physical(
            order, gp=gp, ep=ep, sp=sp, cp=cp, gems_count=gems_count, gems_value_gp=gems_value_gp,
            magic_items=magic_items, key_items=key_items,
        )
        return {
            "carrier_id": order[0].actor_id,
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

    def transfer_assets(
        self,
        from_actor_id: str,
        to_actor_id: str,
        gp: int = 0,
        ep: int = 0,
        sp: int = 0,
        cp: int = 0,
        gems_count: int = 0,
        item_id: str | None = None,
        oil_flasks: int = 0,
        torches: int = 0,
    ) -> dict[str, Any]:
        """Transfer coins, gems, oil, torches, lantern, or items between two living actors."""
        if from_actor_id == to_actor_id:
            raise ValueError("Source and destination actors must differ")
        src = self.actors[from_actor_id]
        dst = self.actors[to_actor_id]
        if not src.is_alive or not dst.is_alive:
            raise ValueError("Both actors must be living for transfer")
        if oil_flasks < 0 or torches < 0:
            raise ValueError("Quantities must be non-negative")
        if oil_flasks > src.oil_flasks:
            raise ValueError(f"{from_actor_id} has only {src.oil_flasks} oil flasks")
        if torches > src.torches:
            raise ValueError(f"{from_actor_id} has only {src.torches} torches")

        gems_val = self._extract_physical(src, gp=gp, ep=ep, sp=sp, cp=cp, gems_count=gems_count)
        self._deposit_physical([dst], gp=gp, ep=ep, sp=sp, cp=cp, gems_count=gems_count, gems_value_gp=gems_val)
        src.oil_flasks -= oil_flasks
        dst.oil_flasks += oil_flasks
        src.torches -= torches
        dst.torches += torches

        if item_id is not None:
            if item_id == "lantern":
                if not src.has_lantern:
                    raise ValueError(f"{from_actor_id} does not own a lantern")
                src.has_lantern = False
                dst.has_lantern = True
                if "lantern" in src.misc_items:
                    src.misc_items.remove("lantern")
                if "lantern" not in dst.misc_items:
                    dst.misc_items.append("lantern")
            elif src.weapon_id == item_id and not src.weapon_broken and not src.weapon_corroded:
                src.weapon_id = None
                src.weapon_silver = False
                dst.items.append(item_id)
            elif src.missile_weapon_id == item_id:
                src.missile_weapon_id = None
                dst.items.append(item_id)
            elif item_id in src.items:
                src.items.remove(item_id)
                dst.items.append(item_id)
            elif item_id in src.magic_items:
                src.magic_items.remove(item_id)
                dst.magic_items.append(item_id)
            elif item_id in src.misc_items:
                src.misc_items.remove(item_id)
                dst.misc_items.append(item_id)
            else:
                raise ValueError(f"{from_actor_id} does not carry item {item_id!r}")

        return {
            "from_actor_id": from_actor_id,
            "to_actor_id": to_actor_id,
            "gp": gp,
            "ep": ep,
            "sp": sp,
            "cp": cp,
            "gems_count": gems_count,
            "gems_value_gp": gems_val,
            "item_id": item_id,
            "oil_flasks": oil_flasks,
            "torches": torches,
        }

    def drop_treasure(
        self,
        actor_id: str,
        gp: int = 0,
        ep: int = 0,
        sp: int = 0,
        cp: int = 0,
        gems_count: int = 0,
        item_id: str | None = None,
    ) -> dict[str, Any]:
        """Drop selected coins, gems, or an item into a room cache."""
        actor = self.actors[actor_id]
        if not actor.is_alive:
            raise ValueError(f"Dead actor {actor_id!r} cannot drop treasure")
        gems_val = self._extract_physical(actor, gp=gp, ep=ep, sp=sp, cp=cp, gems_count=gems_count)
        dropped_magic: list[str] = []
        dropped_keys: list[str] = []
        dropped_lantern = False
        if item_id is not None:
            if item_id == "lantern":
                if not actor.has_lantern:
                    raise ValueError(f"{actor_id} does not carry item 'lantern'")
                actor.has_lantern = False
                if "lantern" in actor.misc_items:
                    actor.misc_items.remove("lantern")
                dropped_keys.append("lantern")
                dropped_lantern = True
            elif actor.weapon_id == item_id and not actor.weapon_broken and not actor.weapon_corroded:
                actor.weapon_id = None
                actor.weapon_silver = False
                dropped_keys.append(item_id)
            elif actor.missile_weapon_id == item_id:
                actor.missile_weapon_id = None
                dropped_keys.append(item_id)
            elif item_id in actor.items:
                actor.items.remove(item_id)
                dropped_keys.append(item_id)
            elif item_id in actor.magic_items:
                actor.magic_items.remove(item_id)
                dropped_magic.append(item_id)
            elif item_id in actor.misc_items:
                actor.misc_items.remove(item_id)
                dropped_keys.append(item_id)
            else:
                raise ValueError(f"{actor_id} does not carry item {item_id!r}")
        return {
            "gp": gp,
            "ep": ep,
            "sp": sp,
            "cp": cp,
            "gems_count": gems_count,
            "gems_value_gp": gems_val,
            "magic_items": dropped_magic,
            "key_items": dropped_keys,
            "dropped_lantern": dropped_lantern,
        }

    def consume_distraction(
        self,
        actor_id: str,
        *,
        item_id: str | None = None,
        rations: int = 0,
        coins_gp: int = 0,
    ) -> dict[str, Any]:
        """Debit an owned item, rations, or coins sacrificed as pursuit distraction before fleeing."""
        actor = self.actors[actor_id]
        if not actor.is_alive:
            raise ValueError(f"Dead actor {actor_id!r} cannot drop a distraction")
        if item_id is not None:
            if item_id == "torch":
                if actor.torches <= 0:
                    raise ValueError(f"{actor_id} carries no torches to drop")
                actor.torches -= 1
                return {"actor_id": actor_id, "kind": "torch", "item_id": "torch", "dropped_to_room": None}
            if item_id == "oil_flask":
                if actor.oil_flasks <= 0:
                    raise ValueError(f"{actor_id} carries no oil flasks to drop")
                actor.oil_flasks -= 1
                return {"actor_id": actor_id, "kind": "oil_flask", "item_id": "oil_flask", "dropped_to_room": None}
            if item_id in ("rations", "rations_standard_week", "rations_iron_week"):
                if actor.rations_days <= 0:
                    raise ValueError(f"{actor_id} has no rations to drop")
                actor.rations_days -= 1
                return {"actor_id": actor_id, "kind": "rations", "rations": 1, "dropped_to_room": None}
            dropped = self.drop_treasure(actor_id=actor_id, item_id=item_id)
            return {"actor_id": actor_id, "kind": "item", "item_id": item_id, "dropped_to_room": dropped}
        if rations > 0:
            if actor.rations_days < rations:
                raise ValueError(f"{actor_id} has only {actor.rations_days} days of rations")
            actor.rations_days -= rations
            return {"actor_id": actor_id, "kind": "rations", "rations": rations, "dropped_to_room": None}
        if coins_gp > 0:
            dropped = self.drop_treasure(actor_id=actor_id, gp=coins_gp)
            return {"actor_id": actor_id, "kind": "coins", "gp": coins_gp, "dropped_to_room": dropped}
        if actor.rations_days >= 1:
            actor.rations_days -= 1
            return {"actor_id": actor_id, "kind": "rations", "rations": 1, "dropped_to_room": None}
        raise ValueError(
            "distraction_drop requires owning food rations or specifying an owned distraction_item / distraction_coins_gp"
        )

    def set_formation(
        self,
        *,
        order: list[str] | None = None,
        postures: dict[str, str] | None = None,
        current_node_id: str | None = None,
    ) -> dict[str, Any]:
        """Update marching order and per-actor tactical posture ('front', 'rear', 'guarding')."""
        if order is not None:
            if set(order) != set(self.actors.keys()) or len(order) != len(self.actors):
                raise ValueError("Formation 'order' must list each party actor_id exactly once")
            self.actors = {aid: self.actors[aid] for aid in order}
        if postures is not None:
            for aid, pos in postures.items():
                if aid not in self.actors:
                    raise ValueError(f"Unknown actor_id in postures: {aid!r}")
                clean_pos = str(pos).strip().lower()
                if clean_pos not in ("front", "rear", "guarding"):
                    raise ValueError(f"Invalid formation posture {pos!r}; expected 'front', 'rear', or 'guarding'")
                actor = self.actors[aid]
                actor.posture = clean_pos
                actor.posted_node_id = current_node_id if clean_pos == "guarding" else None
        return {
            "order": list(self.actors.keys()),
            "postures": {aid: a.posture for aid, a in self.actors.items()},
            "posted_nodes": {aid: a.posted_node_id for aid, a in self.actors.items() if a.posted_node_id},
        }

    def loot_fallen(self, from_actor_id: str, to_actor_id: str) -> dict[str, Any]:
        """Recover all coins, gems, light supplies, and carried items from a fallen member."""
        corpse = self.actors[from_actor_id]
        looter = self.actors[to_actor_id]
        if corpse.is_alive:
            raise ValueError(f"Actor {from_actor_id!r} is still alive")
        if not looter.is_alive:
            raise ValueError(f"Dead actor {to_actor_id!r} cannot loot")
        c = corpse.coins_summary()
        gems_val = self._extract_physical(corpse, gp=c["gp"], ep=c["ep"], sp=c["sp"], cp=c["cp"], gems_count=c["gems_count"])
        recovered_keys = list(corpse.items)
        recovered_magic = list(corpse.magic_items)
        corpse.items.clear()
        corpse.magic_items.clear()
        if not corpse.weapon_broken and not corpse.weapon_corroded and corpse.weapon_id:
            recovered_keys.append(corpse.weapon_id)
            corpse.weapon_id = None
            corpse.weapon_broken = False
            corpse.weapon_silver = False
            corpse.weapon_magic_bonus = 0
        oil = corpse.oil_flasks
        torches = corpse.torches
        corpse.oil_flasks = 0
        corpse.torches = 0
        looter.oil_flasks += oil
        looter.torches += torches
        took_lantern = corpse.has_lantern
        if corpse.has_lantern:
            corpse.has_lantern = False
            if "lantern" in corpse.misc_items:
                corpse.misc_items.remove("lantern")
            looter.has_lantern = True
            if "lantern" not in looter.misc_items:
                looter.misc_items.append("lantern")
        self._deposit_physical(
            [looter], gp=c["gp"], ep=c["ep"], sp=c["sp"], cp=c["cp"],
            gems_count=c["gems_count"], gems_value_gp=gems_val,
            magic_items=recovered_magic, key_items=recovered_keys,
        )
        return {
            "from_actor_id": from_actor_id,
            "to_actor_id": to_actor_id,
            **c,
            "key_items": recovered_keys,
            "magic_items": recovered_magic,
            "oil_flasks": oil,
            "torches": torches,
            "took_lantern": took_lantern,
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
            if actor.armor_type == item_id:
                raise ValueError(f"{actor_id} already wears {item_id}")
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
            if not actor.weapon_broken and not actor.weapon_corroded and actor.weapon_id and actor.weapon_id != item_id:
                actor.items.append(actor.weapon_id)
            actor.weapon_id = item_id
            actor.weapon_broken = False
            actor.weapon_corroded = False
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
            if not actor.weapon_broken and not actor.weapon_corroded and actor.weapon_id and actor.weapon_id != "dagger":
                actor.items.append(actor.weapon_id)
            actor.weapon_id = "dagger"
            actor.weapon_broken = False
            actor.weapon_corroded = False
            actor.weapon_silver = True
        elif item_id == "lantern":
            actor.has_lantern = True
            for _ in range(qty):
                actor.misc_items.append("lantern")
        elif item_id in ("rations_standard_week", "rations_iron_week"):
            actor.rations_days += 7 * qty
        elif item_id in ("backpack", "large_sack", "small_sack"):
            for _ in range(qty):
                cid = f"{actor_id}_{item_id}_{len(actor.containers) + 1}"
                actor.containers.append(
                    Container(cid, item_id, capacity_cn=int(entry["capacity_cn"]), base_weight_cn=int(entry["weight_cn"]))
                )
        else:
            for _ in range(qty):
                actor.misc_items.append(item_id)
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
        offer_gp: int | None = None,
        monthly_wage_gp: int | None = None,
        treasure_share_ratio: float | None = None,
        situational_mod: int = 0,
        reason: str = "",
    ) -> dict[str, Any]:
        if self.phase != "surface":
            raise PermissionError("Retainers can only be recruited at the surface")
        if retainer_id in self.actors:
            raise ValueError(f"Duplicate actor_id {retainer_id!r}")
        if retainer_id in self.attempted_hires or retainer_id in self.pending_hires:
            raise ValueError(f"Hiring already attempted for candidate {retainer_id!r}")
        if situational_mod < -2 or situational_mod > 2:
            raise ValueError("situational_mod must be within [-2, +2]")
        if situational_mod != 0 and not reason.strip():
            raise ValueError("Non-zero situational_mod requires a logged reason")

        leader = self.leader()
        max_retainers, cha_loyalty = ruleset.charisma_stats(leader.abilities["cha"])
        current_retainers = sum(1 for a in self.living_members() if a.is_retainer)
        if current_retainers >= max_retainers:
            return {"accepted": False, "reason": "charisma_cap_reached", "cap": max_retainers}

        ret_rules = ruleset.classes["retainers"]
        share_ratio = float(ret_rules["retainer_treasure_share_ratio"] if treasure_share_ratio is None else treasure_share_ratio)
        if free_starter:
            cap = int(ret_rules["starter_free_retainer_cap"])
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
                monthly_wage_gp=0,
                treasure_share_ratio=share_ratio,
            )
            self.free_starter_hires_used += 1
            self.attempted_hires.add(retainer_id)
            retainer.hidden_loyalty = max(3, min(18, rng.roll(6, 3)[0] + cha_loyalty))
            self.actors[retainer_id] = retainer
            return {
                "accepted": True,
                "free_starter": True,
                "actor_id": retainer_id,
                "abilities": dict(retainer.abilities),
                "hp": retainer.hp,
                "hp_rolls": list(retainer.hp_rolls),
                "treasure_share_ratio": retainer.treasure_share_ratio,
            }

        expense = int(ret_rules["recruiting_expense_gp"])
        offer = int(ret_rules["default_signing_offer_gp"] if offer_gp is None else offer_gp)
        wage = int(ret_rules["monthly_wage_gp_default"] if monthly_wage_gp is None else monthly_wage_gp)
        if offer < 0 or wage < 0:
            raise ValueError("Offer and wage must be non-negative")
        if self.surface_bank_gp < expense + offer:
            return {"accepted": False, "reason": "insufficient_bank_gp", "required_gp": expense + offer, "bank_gp": self.surface_bank_gp}

        self.surface_bank_gp -= expense
        offer_mod = 2 if offer >= 200 else (1 if offer >= 100 else 0)
        raw_2d6 = rng.roll(6, 2)[0]
        total_2d6 = max(2, min(12, raw_2d6 + cha_loyalty + offer_mod + situational_mod))
        outcome = "uncertain"
        bonus = 0
        for row in ret_rules["hiring_reaction_2d6"]:
            if row["min"] <= total_2d6 <= row["max"]:
                outcome = row["outcome"]
                bonus = int(row.get("loyalty_bonus", 0))
                break

        if outcome == "uncertain":
            self.pending_hires[retainer_id] = {
                "retainer_id": retainer_id,
                "name": name,
                "char_class": char_class,
                "armor_type": armor_type,
                "weapon_id": weapon_id,
                "missile_weapon_id": missile_weapon_id,
                "prior_offer_gp": offer,
                "monthly_wage_gp": wage,
                "treasure_share_ratio": share_ratio,
                "sweetened": False,
            }
            return {
                "accepted": False,
                "roll": total_2d6,
                "raw_2d6": raw_2d6,
                "outcome": "uncertain",
                "recruiting_expense_gp": expense,
                "offer_not_charged_gp": offer,
                "can_sweeten": True,
                "bank_gp": self.surface_bank_gp,
            }

        self.attempted_hires.add(retainer_id)
        if outcome not in ("accept", "enthusiastic"):
            return {
                "accepted": False,
                "roll": total_2d6,
                "raw_2d6": raw_2d6,
                "outcome": outcome,
                "recruiting_expense_gp": expense,
                "offer_not_charged_gp": offer,
                "can_sweeten": False,
                "bank_gp": self.surface_bank_gp,
            }

        self.surface_bank_gp -= offer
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
            monthly_wage_gp=wage,
            treasure_share_ratio=share_ratio,
        )
        retainer.hidden_loyalty = max(3, min(18, rng.roll(6, 3)[0] + cha_loyalty + bonus + offer_mod))
        self.actors[retainer_id] = retainer
        return {
            "accepted": True,
            "roll": total_2d6,
            "raw_2d6": raw_2d6,
            "outcome": outcome,
            "recruiting_expense_gp": expense,
            "signing_offer_paid_gp": offer,
            "monthly_wage_gp": wage,
            "treasure_share_ratio": share_ratio,
            "actor_id": retainer_id,
            "abilities": dict(retainer.abilities),
            "hp": retainer.hp,
            "hp_rolls": list(retainer.hp_rolls),
            "bank_gp": self.surface_bank_gp,
        }

    def sweeten_hire(
        self,
        retainer_id: str,
        offer_gp: int,
        rng: DiceStream,
        ruleset: Ruleset,
        situational_mod: int = 0,
        reason: str = "",
    ) -> dict[str, Any]:
        if self.phase != "surface":
            raise PermissionError("Retainers can only be recruited at the surface")
        cand = self.pending_hires.get(retainer_id)
        if cand is None or cand.get("sweetened"):
            raise ValueError(f"No open Uncertain hiring negotiation for {retainer_id!r}")
        if situational_mod < -2 or situational_mod > 2:
            raise ValueError("situational_mod must be within [-2, +2]")
        if situational_mod != 0 and not reason.strip():
            raise ValueError("Non-zero situational_mod requires a logged reason")

        ret_rules = ruleset.classes["retainers"]
        min_inc = int(ret_rules["sweeten_offer_min_increment_gp"])
        prior = int(cand["prior_offer_gp"])
        if offer_gp < prior + min_inc:
            raise ValueError(f"Sweetened offer must exceed prior {prior} gp by at least {min_inc} gp")
        if self.surface_bank_gp < offer_gp:
            return {"accepted": False, "reason": "insufficient_bank_gp", "required_gp": offer_gp, "bank_gp": self.surface_bank_gp}

        cand["sweetened"] = True
        self.pending_hires.pop(retainer_id, None)
        self.attempted_hires.add(retainer_id)

        leader = self.leader()
        _, cha_loyalty = ruleset.charisma_stats(leader.abilities["cha"])
        sweet_bonus = 2 if (offer_gp - prior) >= 50 else 1
        raw_2d6 = rng.roll(6, 2)[0]
        total_2d6 = max(2, min(12, raw_2d6 + cha_loyalty + sweet_bonus + situational_mod))
        outcome = "uncertain"
        bonus = 0
        for row in ret_rules["hiring_reaction_2d6"]:
            if row["min"] <= total_2d6 <= row["max"]:
                outcome = row["outcome"]
                bonus = int(row.get("loyalty_bonus", 0))
                break
        if outcome not in ("accept", "enthusiastic"):
            return {"accepted": False, "roll": total_2d6, "raw_2d6": raw_2d6, "outcome": outcome, "offer_not_charged_gp": offer_gp, "bank_gp": self.surface_bank_gp}

        self.surface_bank_gp -= offer_gp
        retainer = build_starter_actor(
            actor_id=retainer_id,
            name=cand["name"],
            char_class=cand["char_class"],
            rng=rng,
            ruleset=ruleset,
            armor_type=cand["armor_type"],
            weapon_id=cand["weapon_id"],
            missile_weapon_id=cand["missile_weapon_id"],
            is_retainer=True,
            monthly_wage_gp=int(cand["monthly_wage_gp"]),
            treasure_share_ratio=float(cand["treasure_share_ratio"]),
        )
        retainer.hidden_loyalty = max(3, min(18, rng.roll(6, 3)[0] + cha_loyalty + bonus + sweet_bonus))
        self.actors[retainer_id] = retainer
        return {
            "accepted": True,
            "sweetened": True,
            "roll": total_2d6,
            "raw_2d6": raw_2d6,
            "outcome": outcome,
            "signing_offer_paid_gp": offer_gp,
            "monthly_wage_gp": retainer.monthly_wage_gp,
            "treasure_share_ratio": retainer.treasure_share_ratio,
            "actor_id": retainer_id,
            "abilities": dict(retainer.abilities),
            "hp": retainer.hp,
            "hp_rolls": list(retainer.hp_rolls),
            "bank_gp": self.surface_bank_gp,
        }

    def return_to_surface(self, ruleset: Ruleset) -> dict[str, Any]:
        """Bank carried dungeon wealth, settle retainer shares/wages, and award treasure + monster XP."""
        living = self.living_members()
        if not living:
            raise ValueError("No living party members remain to return treasure")
        treasure_gp = self.dungeon_loot_value_gp()
        monster_xp = self.pending_monster_xp
        total_xp_pool = treasure_gp + monster_xp
        default_ratio = float(ruleset.classes["retainers"]["retainer_xp_share_ratio"])
        shares_map = {
            a.actor_id: ((a.treasure_share_ratio if a.treasure_share_ratio > 0 else default_ratio) if a.is_retainer else 1.0)
            for a in living
        }
        total_shares = sum(shares_map.values())
        unit_xp = total_xp_pool / max(0.5, total_shares)
        unit_treasure = treasure_gp / max(0.5, total_shares)

        awarded: dict[str, int] = {}
        xp_breakdown: dict[str, dict[str, Any]] = {}
        treasure_payouts: dict[str, int] = {}
        wage_payouts: dict[str, int] = {}
        deserters: list[str] = []

        for actor in living:
            share_weight = shares_map[actor.actor_id]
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
            xp_breakdown[actor.actor_id] = {
                "share_weight": share_weight,
                "prime_req_pct": pct,
                "raw_share_xp": round(unit_xp * share_weight, 2),
                "awarded_xp": gain,
            }
            actor.shaken_fled = False
            actor.encounter_withdrawn = False
            actor.posture = "front"
            actor.posted_node_id = None
            if actor.is_retainer:
                payout = round(unit_treasure * share_weight)
                treasure_payouts[actor.actor_id] = payout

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

        gross_deposit = treasure_gp - sum(treasure_payouts.values())
        self.surface_bank_gp += gross_deposit
        for actor in list(living):
            if not actor.is_retainer:
                continue
            actor.days_since_paid += 1
            months_due = actor.days_since_paid // 30
            due = months_due * actor.monthly_wage_gp
            if due > 0:
                if self.surface_bank_gp >= due:
                    self.surface_bank_gp -= due
                    wage_payouts[actor.actor_id] = due
                    actor.days_since_paid %= 30
                    actor.hidden_loyalty = min(18, actor.hidden_loyalty + 1)
                else:
                    wage_payouts[actor.actor_id] = 0
                    actor.hidden_loyalty = max(3, actor.hidden_loyalty - 2)
            elif treasure_payouts.get(actor.actor_id, 0) > 0:
                actor.hidden_loyalty = min(18, actor.hidden_loyalty + 1)
            if actor.conditions.pop("desert_at_surface", False):
                deserters.append(actor.actor_id)
                del self.actors[actor.actor_id]

        self.pending_monster_xp = 0
        self.phase = "surface"
        self.days_rested_consecutive = 0
        return {
            "returned_gp": treasure_gp,
            "net_bank_deposit_gp": gross_deposit - sum(wage_payouts.values()),
            "retainer_treasure_payouts": treasure_payouts,
            "retainer_wage_payouts": wage_payouts,
            "deserters": deserters,
            "monster_xp_pool": monster_xp,
            "total_xp_pool": total_xp_pool,
            "total_shares": total_shares,
            "awarded": awarded,
            "xp_breakdown": xp_breakdown,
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
        is_tpk = not self.living_members()
        if self.phase != "surface" and not is_tpk:
            raise PermissionError("Heir succession must be settled at the surface unless the party suffered a TPK")
        if self.leader().is_alive:
            raise ValueError("Cannot invoke heir succession while leader is alive")
        if new_id in self.actors:
            raise ValueError(f"Duplicate actor_id {new_id!r}")
        tax_pct = int(ruleset.classes["retainers"]["heir_estate_tax_pct"])
        tax = (self.surface_bank_gp * tax_pct) // 100
        self.surface_bank_gp -= tax
        if is_tpk:
            self.pending_monster_xp = 0
            self.phase = "surface"
            self.days_rested_consecutive = 0
        heir = build_starter_actor(new_id, name, char_class, rng, ruleset)
        self.actors[new_id] = heir
        self.leader_id = new_id
        return {
            "heir_id": new_id,
            "tpk_reset": is_tpk,
            "tax_paid_gp": tax,
            "remaining_estate_gp": self.surface_bank_gp,
            "abilities": dict(heir.abilities),
            "hp": heir.hp,
            "hp_rolls": list(heir.hp_rolls),
        }
