"""Unified combat state machine: Weapon Class, parry/breakage, sweeps, morale, evasion, specials."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from .dice import DiceStream, RngBank, roll_dice
from .dungeon import DungeonGraph
from .exploration import TurnState
from .party import Actor, Party
from .rules import Ruleset
from .spells import resolve_spell_cast


@dataclass
class MonsterInstance:
    instance_id: str
    monster_id: str
    name: str
    hp: int
    max_hp: int
    ac: int
    armor_type: str
    worn_armor: bool
    hd_dice: float
    hd_pip: int
    attacks: int
    damage: str
    morale: int
    mindless: bool
    alignment: str
    save_as: dict[str, Any]
    xp_value: int
    observable_clue: str
    weapon_id: str | None = None
    move_in: int = 6
    sweep_eligible: bool = False
    undead: bool = False
    special: list[str] = field(default_factory=list)
    is_alive: bool = True
    turned: bool = False
    asleep: bool = False
    charmed: bool = False
    paralyzed: bool = False
    fled: bool = False
    xp_awarded: bool = False
    prone_rounds: int = 0
    next_attack_mod: int = 0


def _award_defeated_xp(encounter: "Encounter", mon: MonsterInstance) -> None:
    if not mon.xp_awarded:
        mon.xp_awarded = True
        encounter.slain_xp += mon.xp_value


@dataclass
class Encounter:
    encounter_id: str
    node_id: str
    depth: int
    tier: int
    monsters: list[MonsterInstance]
    reaction: str
    reaction_roll: int
    is_npc_group: bool
    surprise_party: bool
    surprise_monsters: bool
    distance_ft: int
    round_num: int = 1
    initial_count: int = 0
    leader_instance_id: str | None = None
    morale_checked_first: bool = False
    morale_checked_half: bool = False
    morale_checked_leader: bool = False
    morale_broken: bool = False
    turn_lockout_until_turn: int | None = None
    slain_xp: int = 0
    darkness: bool = False
    satiated: bool = False
    engaged: bool = False
    parley_attempts: int = 0
    parley_locked: bool = False
    truce: bool = False
    morale_bonus_next_round: int = 0
    last_party_casualty_count: int = 0
    retainer_gear_crisis_checked: bool = False
    retainer_gear_checked_ids: set[str] = field(default_factory=set)
    morale_checked_solitary: bool = False
    last_morale_outcome: str | None = None
    active: bool = True

    def living_monsters(self) -> list[MonsterInstance]:
        return [
            m
            for m in self.monsters
            if m.is_alive and not m.turned and not m.asleep and not m.charmed and not m.paralyzed and not m.fled
        ]

    def opening_status(self) -> str:
        if self.round_num == 1 and self.surprise_party and not self.surprise_monsters and self.reaction in ("hostile", "attack_immediate"):
            return "hostile_surprise"
        if self.round_num == 1 and self.surprise_monsters and not self.surprise_party:
            return "party_surprise"
        if not self.parley_locked and self.reaction not in ("hostile", "attack_immediate"):
            return "parley_open"
        return "engaged_melee" if self.engaged else "open_skirmish"

    def legal_actions(self) -> list[str]:
        if not self.active:
            return []
        st = self.opening_status()
        if st == "hostile_surprise":
            return ["combat_round (wait only; surprised in round 1)"]
        acts = ["combat_round", "combat_until"]
        if not self.parley_locked and self.reaction not in ("hostile", "attack_immediate"):
            acts.append("parley")
        return acts

    def observable_summary(self, party: Party | None = None, ruleset: Ruleset | None = None) -> dict[str, Any]:
        living = self.living_monsters()
        weapons = sorted({m.weapon_id for m in living if m.weapon_id})
        armors = sorted({m.armor_type for m in living if m.worn_armor})
        clues = sorted({m.observable_clue for m in living})
        monsters_pub = [
            {
                "id": m.instance_id,
                "label": f"{m.name} #{idx + 1}",
                "name": m.name,
                "status": "unhurt" if m.hp == m.max_hp else ("badly_wounded" if m.hp * 2 <= m.max_hp else "wounded"),
                "weapon": m.weapon_id,
                "armor": m.armor_type if m.worn_armor else "natural",
            }
            for idx, m in enumerate(living)
        ]
        threat_readout = None
        if party is not None and ruleset is not None and living and party.living_members():
            leader = party.living_members()[0]
            lead_mon = living[0]
            lead_ac = leader.ac(ruleset)
            mon_tn = ruleset.monster_attack(lead_mon.hd_dice, lead_ac, pip=lead_mon.hd_pip)
            if lead_mon.weapon_id:
                mon_tn -= int(ruleset.weapon_vs_armor(lead_mon.weapon_id, leader.armor_type, worn_armor=True)["modifier"])
            pc_tn: int | None = None
            if leader.weapon_id and not leader.weapon_broken and not leader.weapon_corroded:
                pc_tn = ruleset.char_attack(leader.char_class, leader.level, lead_mon.ac, leader.active_elf_class(), elf_levels=leader.class_levels)
                pc_tn -= int(ruleset.weapon_vs_armor(leader.weapon_id, lead_mon.armor_type, worn_armor=lead_mon.worn_armor)["modifier"])
            tier_label = "extreme_threat" if mon_tn <= 11 else ("heavy_threat" if mon_tn <= 14 else ("even_match" if mon_tn <= 17 else "low_threat"))
            threat_readout = {
                "enemy_hit_tier": tier_label,
                "foe_needs_to_hit_leader": mon_tn,
                "leader_needs_to_hit_foe": pc_tn,
            }
        return {
            "encounter_id": self.encounter_id,
            "distance_ft": self.distance_ft,
            "engaged": self.engaged,
            "reaction": self.reaction,
            "opening_status": self.opening_status(),
            "legal_actions": self.legal_actions(),
            "parley_open": not self.parley_locked and self.reaction not in ("hostile", "attack_immediate"),
            "round_num": self.round_num,
            "surprise_party": self.surprise_party,
            "surprise_monsters": self.surprise_monsters,
            "living_count": len(living),
            "kinds": sorted({m.name for m in living}),
            "monsters": monsters_pub,
            "visible_weapons": weapons,
            "visible_armor": armors,
            "clues": clues,
            "threat_readout": threat_readout,
        }


def _pick_tier_for_depth(depth: int, rng: DiceStream, ruleset: Ruleset) -> int:
    key = str(max(1, min(4, depth)))
    row = ruleset.monsters["depth_to_tier_d6"][key]
    return int(row[rng.randint(1, 6) - 1])


def spawn_encounter(
    encounter_id: str,
    depth: int,
    rng: DiceStream,
    ruleset: Ruleset,
    node_id: str = "N000",
    monster_id: str | None = None,
    count: int | None = None,
    speaker_cha: int = 10,
    party_has_light: bool = True,
    custom_monsters: dict[str, dict[str, Any]] | None = None,
    fixed_weapon: str | None = None,
    fixed_hp: list[int] | None = None,
    reaction_override: str | None = None,
    distance_ft_override: int | None = None,
    surprise_override: tuple[bool, bool] | None = None,
    mindless_override: bool | None = None,
) -> Encounter:
    if custom_monsters and monster_id and monster_id in custom_monsters:
        spec = custom_monsters[monster_id]
        tier = int(spec["tier"])
    else:
        tier = _pick_tier_for_depth(depth, rng, ruleset) if monster_id is None else int(ruleset.monster(monster_id)["tier"])
        if monster_id is None:
            pool = ruleset.monsters["tier_tables"][str(tier)]
            monster_id = rng.choice(pool)
        spec = ruleset.monster(monster_id)
    if count is None:
        count = max(1, roll_dice(spec["dungeon_appearing"], rng, min_total=1)[0])

    instances: list[MonsterInstance] = []
    for i in range(count):
        if fixed_hp is not None and i < len(fixed_hp):
            max_hp = max(1, int(fixed_hp[i]))
        else:
            dice_cnt = max(1, round(spec["hd_dice"]))
            die_sides = 3 if float(spec["hd_dice"]) < 1 else 6
            hp_roll = rng.roll(die_sides, dice_cnt)[0] + int(spec["hd_pip"])
            max_hp = max(int(spec["min_hp"]), hp_roll)
        weapon = fixed_weapon
        if weapon is None and spec.get("weapon_loadout"):
            weapon = rng.weighted_choice([(w, float(prob)) for w, prob in spec["weapon_loadout"]])
        instances.append(
            MonsterInstance(
                instance_id=f"{encounter_id}_m{i + 1}",
                monster_id=monster_id,
                name=spec["name"],
                hp=max_hp,
                max_hp=max_hp,
                ac=int(spec["ac"]),
                armor_type=spec["armor_type"],
                worn_armor=bool(spec["worn_armor"]),
                hd_dice=float(spec["hd_dice"]),
                hd_pip=int(spec["hd_pip"]),
                attacks=int(spec["attacks"]),
                damage=spec["damage"],
                morale=int(spec["morale"]),
                mindless=bool(spec["mindless"]) if mindless_override is None else bool(mindless_override),
                alignment=spec["alignment"],
                save_as=dict(spec["save_as"]),
                xp_value=int(spec["xp_value"]),
                observable_clue=spec["observable_clue"],
                weapon_id=weapon,
                move_in=int(spec.get("move_in", 6)),
                sweep_eligible=bool(spec["sweep_eligible"]),
                undead=bool(spec.get("undead", False)),
                special=list(spec.get("special", [])),
            )
        )

    if surprise_override is not None:
        surprise_party, surprise_monsters = bool(surprise_override[0]), bool(surprise_override[1])
    else:
        surprise_party = rng.randint(1, 6) <= 2
        # Lit parties cannot surprise dark-adapted dungeon monsters (R-038)
        surprise_monsters = False if party_has_light else (rng.randint(1, 6) <= 2)

    if distance_ft_override is not None:
        distance_ft = int(distance_ft_override)
    else:
        distance_units = rng.randint(1, 3) if (surprise_party or surprise_monsters) else rng.roll(4, 2)[0]
        distance_ft = distance_units * 10

    is_npc = spec.get("origin") == "core_classed_npc" or monster_id in ("bandit", "berserker")
    _, cha_mod = ruleset.charisma_stats(speaker_cha)
    rx_roll = max(2, min(12, rng.roll(6, 2)[0] + cha_mod))
    if reaction_override is not None:
        reaction = reaction_override
    else:
        rx_rows = ruleset.combat["npc_reaction_2d6"] if is_npc else ruleset.combat["monster_reaction_2d6"]
        reaction = "uncertain"
        for row in rx_rows:
            if row["min"] <= rx_roll <= row["max"]:
                reaction = row["outcome"]
                break

    return Encounter(
        encounter_id=encounter_id,
        node_id=node_id,
        depth=depth,
        tier=tier,
        monsters=instances,
        reaction=reaction,
        reaction_roll=rx_roll,
        is_npc_group=is_npc,
        surprise_party=surprise_party,
        surprise_monsters=surprise_monsters,
        distance_ft=distance_ft,
        initial_count=count,
        leader_instance_id=instances[0].instance_id if instances else None,
        engaged=(distance_ft <= 10),
    )


def _attack_hits(roll: int, threshold: int) -> bool:
    if roll == 20:
        return True
    if roll == 1:
        return False
    return roll >= threshold


def _wc_pair_modifiers(attacker_weapon: str | None, defender_weapon: str | None, round_num: int, ruleset: Ruleset) -> tuple[int, bool, bool, int]:
    """Return (attack_count, goes_first, defender_can_parry, delta) for armed pair."""
    if not attacker_weapon or not defender_weapon:
        return 1, False, False, 0
    wc_a = int(ruleset.combat["melee_weapons"][attacker_weapon]["weapon_class"])
    wc_d = int(ruleset.combat["melee_weapons"][defender_weapon]["weapon_class"])
    delta = wc_a - wc_d
    attacks = 1
    if delta <= -8:
        attacks = 3
    elif delta <= -4:
        attacks = 2
    goes_first = (round_num == 1 and delta >= 2) or (round_num >= 2 and delta <= -2)
    # Defender with WC <= attacker WC + 1 may parry
    can_parry = wc_d <= wc_a + 1
    return attacks, goes_first, can_parry, delta


def _weapon_damage_multiplier(actor: Actor, monster: MonsterInstance) -> float:
    has_magic = actor.weapon_magic_bonus > 0
    has_silver = actor.weapon_silver
    specs = monster.special
    if "magic_weapon_only" in specs and not has_magic:
        return 0.0
    if "silver_or_magic_only" in specs and not (has_magic or has_silver):
        return 0.0
    if "silver_half_damage_magic_full" in specs:
        if has_magic:
            return 1.0
        if has_silver:
            return 0.5
        return 0.0
    return 1.0


def resolve_actor_melee_attack(
    actor: Actor,
    target: MonsterInstance,
    rng: DiceStream,
    ruleset: Ruleset,
    extra_hit_mod: int = 0,
    prone_target: bool = False,
    use_sweep_l1_row: bool = False,
    allow_dead_attacker: bool = False,
    allow_dead_target: bool = False,
) -> dict[str, Any]:
    if (not actor.is_alive and not allow_dead_attacker) or (not target.is_alive and not allow_dead_target):
        return {"hit": False, "damage": 0, "skipped": True}
    if actor.weapon_corroded:
        return {"hit": False, "damage": 0, "skipped": "weapon_corroded"}
    if actor.weapon_broken:
        return {"hit": False, "damage": 0, "skipped": "weapon_broken"}
    if not actor.weapon_id:
        return {"hit": False, "damage": 0, "skipped": "unarmed"}

    if use_sweep_l1_row:
        base_tn = ruleset.char_attack("fighting_man", 1, target.ac)
    else:
        base_tn = ruleset.char_attack(
            actor.char_class, actor.level, target.ac, actor.active_elf_class(), elf_levels=actor.class_levels
        )
    wva = ruleset.weapon_vs_armor(
        actor.weapon_id, target.armor_type, prone=prone_target, worn_armor=target.worn_armor
    )
    if wva["blocked"]:
        return {"hit": False, "damage": 0, "blocked": True, "roll": None, "threshold": None}

    bless_mod = 1 if int(actor.active_effects.get("bless_turns", 0)) > 0 else 0
    wva_mod = int(wva["modifier"])
    threshold = base_tn - wva_mod - extra_hit_mod - actor.weapon_magic_bonus - bless_mod
    roll = rng.randint(1, 20)
    hit = _attack_hits(roll, threshold)
    actor.active_effects["invisible"] = False

    dmg = 0
    split_spawn = None
    immune_blocked = False
    if hit:
        mult = _weapon_damage_multiplier(actor, target)
        if mult == 0.0:
            immune_blocked = True
        else:
            raw_dmg = roll_dice(ruleset.combat["melee_weapons"][actor.weapon_id]["damage"], rng, min_total=1)[0] + actor.weapon_magic_bonus
            dmg = max(1, int(raw_dmg * mult))
            if "splits_on_weapon_or_lightning" in target.special and target.hp > 2:
                # Ochre Jelly splits on normal blade blow instead of clean death
                half_hp = max(1, target.hp // 2)
                target.hp = half_hp
                split_spawn = MonsterInstance(
                    instance_id=f"{target.instance_id}_s",
                    monster_id=target.monster_id,
                    name=target.name,
                    hp=half_hp,
                    max_hp=half_hp,
                    ac=target.ac,
                    armor_type=target.armor_type,
                    worn_armor=target.worn_armor,
                    hd_dice=target.hd_dice,
                    hd_pip=target.hd_pip,
                    attacks=target.attacks,
                    damage=target.damage,
                    morale=target.morale,
                    mindless=target.mindless,
                    alignment=target.alignment,
                    save_as=dict(target.save_as),
                    xp_value=0,
                    observable_clue=target.observable_clue,
                    weapon_id=None,
                    sweep_eligible=False,
                    undead=False,
                    special=list(target.special),
                )
            else:
                target.hp = max(0, target.hp - dmg)
                if target.hp == 0:
                    target.is_alive = False
    return {
        "hit": hit,
        "roll": roll,
        "threshold": threshold,
        "breakdown": {
            "base_tn": base_tn,
            "wva_mod": wva_mod,
            "target_armor": target.armor_type if target.worn_armor else "natural",
            "magic_mod": actor.weapon_magic_bonus,
            "bless_mod": bless_mod,
            "extra_mod": extra_hit_mod,
            "final_tn": threshold,
        },
        "damage": dmg,
        "immune_blocked": immune_blocked,
        "split_spawn": split_spawn,
        "target_alive": target.is_alive,
    }


def _apply_monster_special_on_hit(
    monster: MonsterInstance,
    target: Actor,
    rng: DiceStream,
    ruleset: Ruleset,
    attack_idx: int,
) -> list[dict[str, Any]]:
    effects: list[dict[str, Any]] = []
    if not target.is_alive:
        return effects

    if "paralysis_touch_except_elves" in monster.special and target.char_class != "elf":
        save_tn = ruleset.save_target(target.char_class, target.level, "wands_polymorph_paralysis", target.active_elf_class(), elf_levels=target.class_levels)
        roll = rng.randint(1, 20)
        if roll < save_tn:
            dur = rng.roll(4, 2)[0]
            target.conditions["paralyzed_turns"] = max(int(target.conditions.get("paralyzed_turns", 0)), dur)
            effects.append({"kind": "paralysis", "roll": roll, "target": save_tn, "turns": dur})

    if "paralysis_touch" in monster.special:
        save_tn = ruleset.save_target(target.char_class, target.level, "wands_polymorph_paralysis", target.active_elf_class(), elf_levels=target.class_levels)
        roll = rng.randint(1, 20)
        if roll < save_tn:
            dur = rng.roll(4, 2)[0]
            target.conditions["paralyzed_turns"] = max(int(target.conditions.get("paralyzed_turns", 0)), dur)
            effects.append({"kind": "paralysis", "roll": roll, "target": save_tn, "turns": dur})

    if "energy_drain_1_level" in monster.special:
        cur_lvl = target.level
        if cur_lvl <= 1:
            target.apply_damage(target.hp)
            effects.append({"kind": "energy_drain", "levels": 1, "fatal": True})
        else:
            target.level = cur_lvl - 1
            lost_hp = max(1, target.max_hp // cur_lvl)
            target.max_hp = max(1, target.max_hp - lost_hp)
            target.hp = min(target.hp, target.max_hp)
            effects.append({"kind": "energy_drain", "new_level": target.level, "max_hp": target.max_hp})

    poison_trigger = (
        "poison_save" in monster.special
        or "poison_save_plus_4" in monster.special
        or ("poison_sting_on_third_attack" in monster.special and attack_idx == 2)
    )
    if poison_trigger:
        bonus = 4 if "poison_save_plus_4" in monster.special else 0
        save_tn = ruleset.save_target(target.char_class, target.level, "death_poison", target.active_elf_class(), elf_levels=target.class_levels)
        roll = rng.randint(1, 20) + bonus
        if roll < save_tn:
            dmg = target.hp
            target.apply_damage(dmg)
            effects.append({"kind": "poison", "roll": roll, "target": save_tn, "fatal": True})
        else:
            effects.append({"kind": "poison", "roll": roll, "target": save_tn, "saved": True})

    if "disease_5pct_on_hit" in monster.special and rng.randint(1, 20) == 1:
        target.conditions["diseased"] = True
        effects.append({"kind": "disease"})

    if "rust_metal_touch" in monster.special:
        non_metal = {"club", "staff"}
        shield_strip = {
            "plate_shield": "plate",
            "chain_shield": "chain",
            "leather_shield": "leather",
            "shield_only": "no_armor",
        }
        if target.armor_type in shield_strip:
            target.armor_type = shield_strip[target.armor_type]
            effects.append({"kind": "rust_metal", "rusted": "shield", "new_armor_type": target.armor_type})
        elif target.armor_type in ("plate", "chain"):
            old_armor = target.armor_type
            target.armor_type = "no_armor"
            effects.append({"kind": "rust_metal", "rusted": old_armor, "new_armor_type": "no_armor"})
        elif not target.weapon_broken and not target.weapon_corroded and target.weapon_id and target.weapon_id not in non_metal:
            rusted_wep = target.weapon_id
            target.weapon_broken = True
            target.weapon_corroded = True
            target.weapon_silver = False
            target.weapon_id = None
            effects.append({"kind": "rust_metal", "rusted": rusted_wep, "weapon_broken": True, "weapon_corroded": True})
        else:
            melee_weapons = ruleset.combat["melee_weapons"]
            spare = next((it for it in target.items if it in melee_weapons and it not in non_metal), None)
            if spare is not None:
                target.items.remove(spare)
                effects.append({"kind": "rust_metal", "rusted": spare})
            else:
                effects.append({"kind": "rust_metal", "no_metal_remaining": True})

    return effects


def resolve_monster_melee_attack(
    monster: MonsterInstance,
    target: Actor,
    rng: DiceStream,
    ruleset: Ruleset,
    extra_hit_mod: int = 0,
    prone_target: bool = False,
    attack_idx: int = 0,
    allow_dead_attacker: bool = False,
    allow_dead_target: bool = False,
) -> dict[str, Any]:
    if (not monster.is_alive and not allow_dead_attacker) or (not target.is_alive and not allow_dead_target):
        return {"hit": False, "damage": 0, "skipped": True}

    target_armor_before = target.armor_type
    target_ac = target.ac(ruleset)
    npc_spec = next((s for s in monster.special if s.startswith("npc_class:")), None)
    if npc_spec:
        _, cls_name, lvl_s = npc_spec.split(":")
        base_tn = ruleset.char_attack(cls_name, int(lvl_s), target_ac)
    else:
        base_tn = ruleset.monster_attack(monster.hd_dice, target_ac, pip=monster.hd_pip)

    wva_mod = 0
    if monster.weapon_id is not None:
        wva = ruleset.weapon_vs_armor(monster.weapon_id, target_armor_before, prone=prone_target, worn_armor=True)
        if wva["blocked"]:
            return {"hit": False, "damage": 0, "blocked": True, "roll": None, "threshold": None}
        wva_mod = int(wva["modifier"])

    ward_pen = -1 if int(target.active_effects.get("ward_turns", 0)) > 0 else 0
    threshold = base_tn - wva_mod - extra_hit_mod - ward_pen
    roll = rng.randint(1, 20)
    hit = _attack_hits(roll, threshold)
    dmg = 0
    specials: list[dict[str, Any]] = []
    if hit:
        if str(monster.damage).strip() != "0":
            dmg = max(1, roll_dice(monster.damage, rng, min_total=1)[0])
            target.apply_damage(dmg)
        specials = _apply_monster_special_on_hit(monster, target, rng, ruleset, attack_idx)

    breakdown: dict[str, Any] = {
        "base_tn": base_tn,
        "wva_mod": wva_mod,
        "target_armor": target_armor_before,
        "ward_mod": ward_pen,
        "extra_mod": extra_hit_mod,
        "final_tn": threshold,
    }
    if target.armor_type != target_armor_before:
        breakdown["target_armor_after"] = target.armor_type

    return {
        "hit": hit,
        "roll": roll,
        "threshold": threshold,
        "breakdown": breakdown,
        "damage": dmg,
        "special_effects": specials,
        "target_alive": target.is_alive,
    }


def resolve_missile_attack(
    actor: Actor,
    target: MonsterInstance,
    range_ft: int,
    rng: DiceStream,
    ruleset: Ruleset,
    extra_hit_mod: int = 0,
) -> dict[str, Any]:
    if not actor.is_alive:
        raise ValueError(f"Dead actor {actor.actor_id!r} cannot shoot")
    if not actor.missile_weapon_id:
        raise ValueError(f"Actor {actor.actor_id} has no missile weapon equipped")
    if actor.ammo <= 0:
        return {"hit": False, "damage": 0, "out_of_ammo": True}

    weapon = ruleset.combat["missile_weapons"][actor.missile_weapon_id]
    ranges = weapon["ranges_ft"]
    if range_ft <= ranges["short"]:
        band = "short"
    elif range_ft <= ranges["medium"]:
        band = "medium"
    elif range_ft <= ranges["long"]:
        band = "long"
    else:
        return {"hit": False, "damage": 0, "out_of_range": True}

    if actor.missile_weapon_id == "heavy_crossbow" and int(actor.active_effects.get("reload_cooldown", 0)) > 0:
        actor.active_effects["reload_cooldown"] = 0
        return {"hit": False, "damage": 0, "reloading": True}

    wva = ruleset.weapon_vs_armor(
        actor.missile_weapon_id, target.armor_type, range_band=band, worn_armor=target.worn_armor
    )
    if wva["blocked"]:
        return {"hit": False, "damage": 0, "blocked": True, "range_band": band}

    actor.ammo -= 1
    if actor.missile_weapon_id == "heavy_crossbow":
        actor.active_effects["reload_cooldown"] = 1

    base_tn = ruleset.char_attack(
        actor.char_class, actor.level, target.ac, actor.active_elf_class(), elf_levels=actor.class_levels
    )
    dex_mod = ruleset.dex_missile_mod(actor.abilities["dex"])
    halfling_mod = int(ruleset.class_spec("halfling").get("missile_bonus", 0)) if actor.char_class == "halfling" else 0
    bless_mod = 1 if int(actor.active_effects.get("bless_turns", 0)) > 0 else 0
    wva_mod = int(wva["modifier"])
    threshold = base_tn - wva_mod - dex_mod - halfling_mod - extra_hit_mod - bless_mod

    roll = rng.randint(1, 20)
    hit = _attack_hits(roll, threshold)
    actor.active_effects["invisible"] = False
    dmg = 0
    if hit:
        mult = 1.0 if actor.weapon_magic_bonus > 0 else (0.0 if ("magic_weapon_only" in target.special or "silver_or_magic_only" in target.special or "silver_half_damage_magic_full" in target.special) else 1.0)
        if mult > 0.0:
            dmg = max(1, roll_dice(weapon["damage"], rng, min_total=1)[0])
            target.hp = max(0, target.hp - dmg)
            if target.hp == 0:
                target.is_alive = False
    return {
        "hit": hit,
        "roll": roll,
        "threshold": threshold,
        "breakdown": {
            "base_tn": base_tn,
            "wva_mod": wva_mod,
            "dex_mod": dex_mod,
            "halfling_mod": halfling_mod,
            "bless_mod": bless_mod,
            "extra_mod": extra_hit_mod,
            "final_tn": threshold,
        },
        "range_band": band,
        "halfling_bonus": halfling_mod,
        "damage": dmg,
        "ammo_remaining": actor.ammo,
        "target_alive": target.is_alive,
    }


def resolve_turn_undead(
    cleric: Actor,
    encounter: Encounter,
    rng: DiceStream,
    ruleset: Ruleset,
    current_turn: int = 0,
) -> dict[str, Any]:
    if not cleric.is_alive:
        raise ValueError(f"Dead cleric {cleric.actor_id!r} cannot turn undead")
    if cleric.char_class != "cleric":
        return {"turned_count": 0, "destroyed_count": 0, "outcome": "not_a_cleric"}
    if encounter.turn_lockout_until_turn is not None and current_turn < encounter.turn_lockout_until_turn:
        return {"turned_count": 0, "destroyed_count": 0, "outcome": "locked_out_24h", "unlock_turn": encounter.turn_lockout_until_turn}

    undead = [m for m in encounter.living_monsters() if m.undead]
    if not undead:
        return {"turned_count": 0, "destroyed_count": 0, "outcome": "no_undead"}

    target_spec = ruleset.turning_target(undead[0].monster_id, cleric.level, cleric.alignment)
    outcome = target_spec["outcome"]
    if outcome == "no_effect":
        return {"turned_count": 0, "destroyed_count": 0, **target_spec}

    roll_val = None
    if outcome == "roll":
        roll_val = rng.roll(6, 2)[0]
        if roll_val < int(target_spec["min_2d6"]):
            lockout = current_turn + int(ruleset.combat.get("turn_undead_lockout_turns", 144))
            encounter.turn_lockout_until_turn = lockout
            return {
                "turned_count": 0,
                "destroyed_count": 0,
                "outcome": "failed",
                "roll": roll_val,
                "target": target_spec["min_2d6"],
                "locked_until_turn": lockout,
            }

    affected_cnt = rng.roll(6, 2)[0] if outcome in ("turn_auto", "dispel_auto") else rng.roll(6, 1)[0]
    turned = 0
    destroyed = 0
    for mon in undead[:affected_cnt]:
        if outcome == "dispel_auto":
            mon.hp = 0
            mon.is_alive = False
            _award_defeated_xp(encounter, mon)
            destroyed += 1
        else:
            mon.turned = True
            _award_defeated_xp(encounter, mon)
            turned += 1
    if not encounter.living_monsters():
        encounter.active = False
    return {"outcome": outcome, "roll": roll_val, "turned_count": turned, "destroyed_count": destroyed}


def _lookup_morale_band(roll: int, ruleset: Ruleset) -> dict[str, Any]:
    bands = ruleset.combat["morale_2d6"]["bands"]
    for row in bands:
        if int(row["min"]) <= roll <= int(row["max"]):
            return row
    return bands[-1] if roll >= 8 else bands[0]


def _check_morale_table213(
    encounter: Encounter,
    party: Party,
    rng: DiceStream,
    ruleset: Ruleset,
    situational_mod: int = 0,
    retainer_rusted: bool = False,
    rusted_retainer_ids: set[str] | None = None,
) -> dict[str, Any]:
    living = encounter.living_monsters()
    morale_events: list[dict[str, Any]] = []
    retainer_events: list[dict[str, Any]] = []

    if living and not encounter.morale_broken:
        dead_count = encounter.initial_count - len(living)
        leader_dead = bool(
            encounter.leader_instance_id
            and next((m for m in encounter.monsters if m.instance_id == encounter.leader_instance_id and not m.is_alive), None)
        )
        solitary_half_hp = encounter.initial_count == 1 and len(living) == 1 and (living[0].hp * 2 <= living[0].max_hp)
        fired: list[str] = []
        for trigger, flag, cond in (
            ("first_casualty", "morale_checked_first", dead_count >= 1),
            ("half_down", "morale_checked_half", dead_count * 2 >= encounter.initial_count),
            ("leader_falls", "morale_checked_leader", leader_dead),
            ("solitary_half_hp", "morale_checked_solitary", solitary_half_hp),
        ):
            if not getattr(encounter, flag) and cond:
                setattr(encounter, flag, True)
                fired.append(trigger)

        if fired:
            primary_trigger = fired[0]
            if living[0].mindless or living[0].morale >= 12:
                morale_events.append({"trigger": primary_trigger, "triggers": fired, "skipped": "mindless_or_fearless"})
            else:
                raw_roll = rng.roll(6, 2)[0]
                roll = max(2, min(12, raw_roll + situational_mod))
                band = _lookup_morale_band(roll, ruleset)
                outcome = str(band["outcome"])
                holds = not bool(band["breaks"])
                if not holds:
                    encounter.morale_broken = True
                    encounter.active = False
                    encounter.last_morale_outcome = outcome
                    for m in living:
                        m.fled = True
                        _award_defeated_xp(encounter, m)
                elif int(band.get("next_round_hit_bonus", 0)) > 0:
                    encounter.morale_bonus_next_round = int(band["next_round_hit_bonus"])
                morale_events.append(
                    {
                        "trigger": primary_trigger,
                        "triggers": fired,
                        "raw_roll": raw_roll,
                        "situational_mod": situational_mod,
                        "roll": roll,
                        "outcome": outcome,
                        "holds": holds,
                    }
                )

    rusted_ids = set(rusted_retainer_ids or set())
    if retainer_rusted and not rusted_ids:
        for actor in party.living_members():
            if actor.is_retainer:
                rusted_ids.add(actor.actor_id)
                break

    dead_party_cnt = sum(1 for a in party.actors.values() if not a.is_alive)
    group_casualty_crisis = dead_party_cnt > encounter.last_party_casualty_count
    if group_casualty_crisis:
        encounter.last_party_casualty_count = dead_party_cnt

    new_rusted = {rid for rid in rusted_ids if rid not in encounter.retainer_gear_checked_ids}
    if new_rusted:
        encounter.retainer_gear_checked_ids.update(new_rusted)
        encounter.retainer_gear_crisis_checked = True

    if group_casualty_crisis or new_rusted:
        for actor in party.living_members():
            if not actor.is_retainer or actor.shaken_fled or actor.encounter_withdrawn:
                continue
            if not group_casualty_crisis and actor.actor_id not in new_rusted:
                continue
            mod = 0
            auto_desert = False
            never = False
            for row in ruleset.classes["retainers"]["loyalty_morale_mods"]:
                if row["min"] <= actor.hidden_loyalty <= row["max"]:
                    mod = int(row["mod"])
                    auto_desert = bool(row.get("auto_desert", False))
                    never = bool(row.get("never_check", False))
                    break
            if never:
                continue
            raw_roll = rng.roll(6, 2)[0]
            roll = max(2, min(12, raw_roll + mod))
            band = _lookup_morale_band(roll, ruleset)
            outcome = "deserted" if auto_desert else str(band["outcome"])
            holds = (not auto_desert) and (not bool(band["breaks"]))
            if not holds:
                actor.posture = "withdrawn"
                if auto_desert or outcome == "chaotic_rout":
                    actor.shaken_fled = True
                    if auto_desert:
                        actor.conditions["desert_at_surface"] = True
                else:
                    actor.encounter_withdrawn = True
            retainer_events.append(
                {
                    "actor_id": actor.actor_id,
                    "trigger": "party_casualty" if group_casualty_crisis else "gear_corroded",
                    "raw_roll": raw_roll,
                    "loyalty_mod": mod,
                    "roll": roll,
                    "outcome": outcome,
                    "holds": holds,
                    "encounter_withdrawn": actor.encounter_withdrawn,
                    "shaken_fled": actor.shaken_fled,
                }
            )

    return {"monster_morale": morale_events, "retainer_morale": retainer_events}


def resolve_parley(
    party: Party,
    encounter: Encounter,
    rng: DiceStream,
    ruleset: Ruleset,
    approach: str = "friendly",
    offer_gp: int = 0,
    situational_mod: int = 0,
    reason: str = "",
) -> dict[str, Any]:
    """Resolve one pre-combat or mid-stalemate negotiation using 1974 2d6 reaction rules."""
    if not encounter.active:
        raise ValueError("No active encounter to parley with")
    if situational_mod < -2 or situational_mod > 2:
        raise ValueError("situational_mod must be within [-2, +2]")
    if situational_mod != 0 and not reason.strip():
        raise ValueError("Non-zero situational_mod requires a logged reason")
    if offer_gp < 0:
        raise ValueError("offer_gp must be non-negative")
    if encounter.parley_locked or encounter.reaction in ("hostile", "attack_immediate"):
        return {
            "parley": "refused_hostile",
            "reaction": encounter.reaction,
            "encounter_active": encounter.active,
        }
    if encounter.parley_attempts >= 2 or (
        encounter.parley_attempts == 1 and (encounter.reaction != "uncertain" or offer_gp <= 0)
    ):
        encounter.parley_locked = True
        return {
            "parley": "refused_no_retry",
            "reaction": encounter.reaction,
            "reason": "Retry after uncertain parley requires a positive bribe offer on second attempt only",
            "encounter_active": encounter.active,
        }
    if offer_gp > 0:
        avail_gp = sum(a.coins_summary()["gp"] for a in party.living_members())
        if avail_gp < offer_gp:
            raise ValueError(f"Party carries only {avail_gp} gp in coins, cannot offer {offer_gp} gp")

    encounter.parley_attempts += 1
    _, cha_mod = ruleset.charisma_stats(party.leader().abilities["cha"])
    bribe_mod = 2 if offer_gp >= 50 else (1 if offer_gp >= 10 else 0)
    raw_2d6 = rng.roll(6, 2)[0]
    total_2d6 = max(2, min(12, raw_2d6 + cha_mod + bribe_mod + situational_mod))
    rx_rows = ruleset.combat["npc_reaction_2d6"] if encounter.is_npc_group else ruleset.combat["monster_reaction_2d6"]
    rx_outcome = "uncertain"
    for row in rx_rows:
        if row["min"] <= total_2d6 <= row["max"]:
            rx_outcome = row["outcome"]
            break

    encounter.reaction = rx_outcome
    paid_gp = 0
    if rx_outcome in ("positive", "agreeable", "enthusiastic"):
        encounter.active = False
        encounter.truce = True
        parley_state = "truce"
        rem = offer_gp
        for actor in party.living_members():
            if rem <= 0:
                break
            held = actor.coins_summary()["gp"]
            take = min(rem, held)
            if take > 0:
                party._extract_physical(actor, gp=take)
                paid_gp += take
                rem -= take
    elif rx_outcome in ("hostile", "attack_immediate"):
        encounter.parley_locked = True
        parley_state = "refused_hostile"
    else:
        if encounter.parley_attempts >= 2:
            encounter.parley_locked = True
        parley_state = "stalled"

    return {
        "parley": parley_state,
        "approach": approach,
        "raw_roll": raw_2d6,
        "cha_mod": cha_mod,
        "bribe_mod": bribe_mod,
        "situational_mod": situational_mod,
        "reason": reason,
        "total_roll": total_2d6,
        "reaction": encounter.reaction,
        "bribe_paid_gp": paid_gp,
        "encounter_active": encounter.active,
        "truce": encounter.truce,
    }


def _attempt_dungeon_evasion(
    party: Party,
    encounter: Encounter,
    dungeon: DungeonGraph,
    turn_state: TurnState,
    rng: DiceStream,
    ruleset: Ruleset,
    distraction_drop: bool,
    escape_exit_id: str | None = None,
) -> dict[str, Any]:
    cur = dungeon.current_node()
    known_exits = [
        ex for ex in cur.exits
        if ex.get("target_id") is not None
        and (not ex.get("is_secret") or ex.get("secret_found"))
        and ex.get("door_state", "open") not in ("locked", "barred", "stuck")
    ]
    if escape_exit_id is not None:
        escape_exit = next((ex for ex in known_exits if ex["exit_id"] == escape_exit_id), None)
        if escape_exit is None:
            raise ValueError(f"Exit {escape_exit_id!r} is not an open explored escape route from {cur.node_id}")
    else:
        escape_exit = next((ex for ex in known_exits if ex.get("traversed")), known_exits[0] if known_exits else None)
    if escape_exit is None:
        return {"escaped": False, "reason": "no_known_escape_route"}

    party_speed = turn_state.effective_feet_per_turn(party, ruleset)
    mon_speed = min((m.move_in * 20 for m in encounter.living_monsters()), default=120)
    roll = rng.randint(1, 6)
    evade_max = int(ruleset.exploration["checks"]["pursuit_distraction_d6_max" if distraction_drop else "pursuit_evade_d6_max"])
    if party_speed > mon_speed:
        evade_max = min(5, evade_max + 1)
    escaped = roll <= evade_max
    if escaped:
        encounter.active = False
        encounter.surprise_party = False
        encounter.surprise_monsters = False
        if encounter.living_monsters():
            cur.lingering_encounter = encounter
        dungeon.enter_node(dungeon.nodes[escape_exit["target_id"]], deck=None)
        turn_state.depth = dungeon.current_node().depth
    return {"escaped": escaped, "roll": roll, "needed_max": evade_max, "escaped_to": dungeon.current_node_id if escaped else None}


def _actor_has_exposed_metal(actor: Actor, ruleset: Ruleset) -> bool:
    non_metal = {"club", "staff"}
    if actor.armor_type in ("plate_shield", "plate", "chain_shield", "chain", "leather_shield", "shield_only"):
        return True
    if not actor.weapon_broken and not actor.weapon_corroded and actor.weapon_id and actor.weapon_id not in non_metal:
        return True
    melee_weapons = ruleset.combat["melee_weapons"]
    return any(it in melee_weapons and it not in non_metal for it in actor.items)


_ALLOWED_COMBAT_ACTIONS = {
    "melee",
    "missile",
    "parry",
    "turn",
    "use_item",
    "equip_weapon",
    "pickup",
    "spell",
    "wait",
    "flee",
    "withdraw",
    "handoff",
}
_ALLOWED_INTENT_KEYS = {
    "actor_id",
    "action",
    "target_id",
    "item_id",
    "weapon_id",
    "spell_id",
    "reversed",
    "distraction_drop",
    "distraction_item",
    "distraction_rations",
    "distraction_coins_gp",
    "escape_exit_id",
    "to",
    "to_actor_id",
    "from_actor_id",
}


def resolve_combat_round(
    party: Party,
    encounter: Encounter,
    intents: list[dict[str, Any]],
    turn_state: TurnState,
    dungeon: DungeonGraph,
    rng_bank: RngBank,
    ruleset: Ruleset,
    sensed_nodes: set[str] | None = None,
    situational_mod: int = 0,
) -> dict[str, Any]:
    """Resolve one complete 6-step combat round where every living side acts."""
    if not encounter.active:
        return {"error": "encounter_not_active"}
    if not party.living_members():
        encounter.active = False
        return {"error": "no_living_party_members"}

    combat_rng = rng_bank.stream("combat")
    by_actor_intent: dict[str, dict[str, Any]] = {}
    for raw_it in intents:
        if not isinstance(raw_it, dict) or "actor_id" not in raw_it:
            raise ValueError("Each combat intent must be an object with 'actor_id'")
        aid = str(raw_it["actor_id"])
        if aid not in party.actors:
            raise ValueError(f"Unknown actor_id in combat intent: {aid!r}")
        bad_keys = sorted(set(raw_it.keys()) - _ALLOWED_INTENT_KEYS)
        if bad_keys:
            raise ValueError(f"Unknown combat intent key(s) for {aid}: {bad_keys}")
        act_name = str(raw_it.get("action", "melee"))
        if act_name not in _ALLOWED_COMBAT_ACTIONS:
            raise ValueError(f"Unknown combat action {act_name!r} for {aid}")
        if act_name == "handoff":
            to_id = str(raw_it.get("to_actor_id", ""))
            if not to_id or to_id not in party.actors or to_id == aid or not party.actors[to_id].is_alive:
                raise ValueError(f"handoff for {aid} requires a valid living 'to_actor_id'")
            if not str(raw_it.get("item_id", "")).strip():
                raise ValueError(f"handoff for {aid} requires 'item_id'")
        if act_name == "pickup":
            if not str(raw_it.get("item_id", "")).strip():
                raise ValueError(f"pickup for {aid} requires 'item_id'")
            from_id = raw_it.get("from_actor_id")
            if from_id is not None:
                fid = str(from_id)
                if fid not in party.actors:
                    raise ValueError(f"Unknown from_actor_id in pickup intent: {fid!r}")
                if party.actors[fid].is_alive:
                    raise ValueError(f"pickup from living ally {fid!r} requires handoff instead")
        by_actor_intent[aid] = raw_it

    living_pcs = [
        a for a in party.living_members()
        if int(a.conditions.get("paralyzed_turns", 0)) == 0
        and not a.shaken_fled
        and not a.encounter_withdrawn
        and a.posture != "withdrawn"
    ]

    hostile_surprise = (
        encounter.round_num == 1
        and encounter.surprise_party
        and not encounter.surprise_monsters
        and encounter.reaction in ("hostile", "attack_immediate")
    )

    flee_ids = [a.actor_id for a in living_pcs if by_actor_intent.get(a.actor_id, {}).get("action") == "flee"]
    if not hostile_surprise and flee_ids and len(flee_ids) < len(living_pcs):
        raise ValueError(
            "Mixed 'flee' is not allowed: declare action='flee' for all active combatants to flee together, or action='withdraw' for individual disengagement"
        )

    # Full-party flight (forbidden during hostile surprise round!)
    if not hostile_surprise and living_pcs and len(flee_ids) == len(living_pcs):
        distraction_paid: dict[str, Any] | None = None
        for a in living_pcs:
            it = by_actor_intent.get(a.actor_id, {})
            if (
                it.get("distraction_drop")
                or it.get("distraction_item") is not None
                or int(it.get("distraction_rations", 0)) > 0
                or int(it.get("distraction_coins_gp", 0)) > 0
            ):
                distraction_paid = party.consume_distraction(
                    a.actor_id,
                    item_id=it.get("distraction_item"),
                    rations=int(it.get("distraction_rations", 0)),
                    coins_gp=int(it.get("distraction_coins_gp", 0)),
                )
                dropped = distraction_paid.get("dropped_to_room")
                if dropped:
                    cur = dungeon.current_node()
                    if dropped.get("dropped_lantern") and turn_state.light_source == "lantern" and turn_state.light_carrier_id == a.actor_id:
                        turn_state.extinguish_light()
                    if cur.treasure is None or cur.treasure.get("claimed"):
                        cur.treasure = {
                            "gp": dropped["gp"], "ep": dropped["ep"], "sp": dropped["sp"], "cp": dropped["cp"],
                            "gems_count": dropped["gems_count"], "gems_value_gp": dropped["gems_value_gp"],
                            "magic_items": list(dropped["magic_items"]), "key_items": list(dropped["key_items"]),
                            "claimed": False,
                        }
                    else:
                        for k in ("gp", "ep", "sp", "cp", "gems_count", "gems_value_gp"):
                            cur.treasure[k] = int(cur.treasure.get(k, 0)) + int(dropped[k])
                        cur.treasure.setdefault("magic_items", []).extend(dropped["magic_items"])
                        cur.treasure.setdefault("key_items", []).extend(dropped["key_items"])
                break

        escape_exit_id = next((it.get("escape_exit_id") for it in intents if it.get("escape_exit_id")), None)
        evade = _attempt_dungeon_evasion(
            party, encounter, dungeon, turn_state, combat_rng, ruleset, distraction_paid is not None, escape_exit_id=escape_exit_id
        )
        if distraction_paid is not None:
            evade["distraction_paid"] = distraction_paid
        if evade["escaped"]:
            for actor in party.living_members():
                actor.encounter_withdrawn = False
                if actor.posture == "withdrawn" and not actor.shaken_fled:
                    actor.posture = "rear"
            return {"round_completed": encounter.round_num, "flee": evade, "encounter_active": False, "pursuit_exhaustion": True}

        # Failed retreat: monsters make parting strikes against active present combatants!
        encounter.engaged = True
        encounter.distance_ft = 0
        parting = []
        rusted_retainers: set[str] = set()
        for mon in list(encounter.living_monsters()):
            avail_targets = [
                a for a in party.living_members()
                if not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn"
            ]
            if not avail_targets:
                break
            front_targets = [a for a in avail_targets if a.posture == "front"]
            tgt = combat_rng.choice(front_targets or avail_targets)
            for ai in range(mon.attacks):
                if not tgt.is_alive:
                    break
                res_m = resolve_monster_melee_attack(mon, tgt, combat_rng, ruleset, attack_idx=ai)
                if res_m.get("hit") and tgt.is_retainer and any(
                    sp.get("kind") == "rust_metal" and not sp.get("no_metal_remaining")
                    for sp in res_m.get("special_effects", [])
                ):
                    rusted_retainers.add(tgt.actor_id)
                parting.append({"monster_id": mon.instance_id, "target_id": tgt.actor_id, **res_m})

        active_present = [
            a for a in party.living_members()
            if not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn"
        ]
        if not any(_actor_has_exposed_metal(a, ruleset) for a in active_present):
            for mon in encounter.living_monsters():
                if "satiates_without_metal" in mon.special:
                    mon.fled = True
                    encounter.satiated = True
        morale = _check_morale_table213(
            encounter, party, combat_rng, ruleset, situational_mod=situational_mod, rusted_retainer_ids=rusted_retainers
        )
        active_after = [
            a for a in party.living_members()
            if not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn"
        ]
        if not encounter.living_monsters() or not active_after:
            encounter.active = False
            for a in party.living_members():
                a.encounter_withdrawn = False
                if a.posture == "withdrawn" and not a.shaken_fled:
                    a.posture = "rear"
        encounter.round_num += 1
        return {
            "round_completed": encounter.round_num - 1,
            "flee": evade,
            "parting_attacks": parting,
            "morale_checks": morale,
            "satiated": encounter.satiated,
            "encounter_active": encounter.active,
        }

    env_hit_mod = 0
    if turn_state.is_in_darkness() or encounter.darkness:
        env_hit_mod += int(ruleset.exploration["checks"]["darkness_attack_penalty"])
    if turn_state.is_fatigued(ruleset):
        env_hit_mod += int(ruleset.exploration["rest_rules"]["fatigue_attack_penalty"])

    init_party = combat_rng.randint(1, 6)
    init_mon = combat_rng.randint(1, 6)
    surprise_intents_ignored = False
    if hostile_surprise:
        init_party, init_mon = 0, 6
        surprise_intents_ignored = any(
            by_actor_intent.get(a.actor_id, {}).get("action", "wait") != "wait" for a in living_pcs
        )
    elif encounter.round_num == 1 and encounter.surprise_monsters and not encounter.surprise_party:
        init_party, init_mon = 6, 0

    pc_results: list[dict[str, Any]] = []
    mon_results: list[dict[str, Any]] = []
    parry_map = (
        {} if hostile_surprise
        else {a.actor_id: True for a in living_pcs if by_actor_intent.get(a.actor_id, {}).get("action") == "parry"}
    )
    cast_interrupted: set[str] = set()
    pc_took_damage: set[str] = set()
    rusted_retainer_ids: set[str] = set()

    def _run_pc_phase(sim_snap: dict[str, bool] | None = None, mon_sim_snap: dict[str, bool] | None = None) -> None:
        for actor in living_pcs:
            if not actor.is_alive and not (sim_snap and sim_snap.get(actor.actor_id)):
                continue
            intent = by_actor_intent.get(actor.actor_id, {"action": "melee"})
            act = str(intent.get("action", "melee"))
            if act == "handoff":
                to_id = str(intent["to_actor_id"])
                item_id = str(intent["item_id"])
                try:
                    party.transfer_assets(from_actor_id=actor.actor_id, to_actor_id=to_id, item_id=item_id)
                    if item_id == "lantern" and turn_state.light_source == "lantern" and turn_state.light_carrier_id == actor.actor_id:
                        turn_state.light_carrier_id = to_id
                    pc_results.append({"actor_id": actor.actor_id, "action": "handoff", "to_actor_id": to_id, "item_id": item_id})
                except ValueError:
                    pc_results.append({"actor_id": actor.actor_id, "action": "handoff", "failed": "item_no_longer_held", "to_actor_id": to_id, "item_id": item_id})
                continue
            if act == "pickup":
                item_id = str(intent["item_id"])
                req_from = intent.get("from_actor_id")
                corpses = (
                    [party.actors[str(req_from)]]
                    if req_from is not None
                    else [a for a in party.actors.values() if not a.is_alive]
                )
                picked_source: str | None = None
                equipped = False

                def _receive_combat_item(iid: str) -> bool:
                    needs_wep = not actor.weapon_id or actor.weapon_broken or actor.weapon_corroded
                    allowed_wep = ruleset.class_spec(actor.char_class)["allowed_weapons"]
                    can_wield = iid in ruleset.combat["melee_weapons"] and (
                        not isinstance(allowed_wep, list) or iid in allowed_wep
                    )
                    if needs_wep and can_wield:
                        actor.weapon_id = iid
                        actor.weapon_broken = False
                        actor.weapon_corroded = False
                        actor.weapon_silver = False
                        return True
                    actor.items.append(iid)
                    return False

                for corpse in corpses:
                    if item_id == "lantern" and corpse.has_lantern:
                        corpse.has_lantern = False
                        if "lantern" in corpse.misc_items:
                            corpse.misc_items.remove("lantern")
                        actor.has_lantern = True
                        if "lantern" not in actor.misc_items:
                            actor.misc_items.append("lantern")
                        if (
                            turn_state.light_source == "lantern"
                            and turn_state.light_turns_remaining > 0
                            and (
                                turn_state.light_carrier_id == corpse.actor_id
                                or (turn_state.light_carrier_id is None and turn_state.light_dropped_node_id == dungeon.current_node_id)
                            )
                        ):
                            turn_state.light_carrier_id = actor.actor_id
                            turn_state.light_dropped_node_id = None
                        picked_source = corpse.actor_id
                        break
                    if item_id == corpse.weapon_id and not corpse.weapon_broken and not corpse.weapon_corroded:
                        corpse.weapon_id = None
                        corpse.weapon_silver = False
                        corpse.weapon_magic_bonus = 0
                        equipped = _receive_combat_item(item_id)
                        picked_source = corpse.actor_id
                        break
                    if item_id in corpse.items:
                        corpse.items.remove(item_id)
                        equipped = _receive_combat_item(item_id)
                        picked_source = corpse.actor_id
                        break
                    if item_id in corpse.magic_items:
                        corpse.magic_items.remove(item_id)
                        actor.magic_items.append(item_id)
                        picked_source = corpse.actor_id
                        break

                if picked_source is None and req_from is None:
                    cur = dungeon.current_node()
                    if cur.treasure and not cur.treasure.get("claimed"):
                        keys = cur.treasure.get("key_items", [])
                        mag = cur.treasure.get("magic_items", [])
                        if item_id in keys:
                            keys.remove(item_id)
                            equipped = _receive_combat_item(item_id)
                            picked_source = cur.node_id
                        elif item_id in mag:
                            mag.remove(item_id)
                            actor.magic_items.append(item_id)
                            picked_source = cur.node_id

                if picked_source is not None:
                    pc_results.append({
                        "actor_id": actor.actor_id,
                        "action": "pickup",
                        "picked_up": True,
                        "item_id": item_id,
                        "source": picked_source,
                        "equipped": equipped,
                    })
                else:
                    pc_results.append({
                        "actor_id": actor.actor_id,
                        "action": "pickup",
                        "picked_up": False,
                        "failed": "item_not_found",
                        "item_id": item_id,
                    })
                continue
            if act == "withdraw":
                to_target = str(intent.get("to", "")).strip().lower()
                if to_target == "rear":
                    actor.posture = "rear"
                    pc_results.append({"actor_id": actor.actor_id, "action": "withdraw", "to": "rear"})
                    continue
                cur = dungeon.current_node()
                known_exits = [
                    ex for ex in cur.exits
                    if ex.get("target_id") is not None
                    and (not ex.get("is_secret") or ex.get("secret_found"))
                    and ex.get("door_state", "open") not in ("locked", "barred", "stuck")
                ]
                req_ex_id = intent.get("escape_exit_id")
                if req_ex_id is not None:
                    ex_obj = next((ex for ex in known_exits if ex["exit_id"] == req_ex_id), None)
                    if ex_obj is None:
                        raise ValueError(f"Exit {req_ex_id!r} is not an open explored withdrawal route from {cur.node_id}")
                else:
                    ex_obj = next((ex for ex in known_exits if ex.get("traversed")), known_exits[0] if known_exits else None)
                if ex_obj is None:
                    raise ValueError(f"No open withdrawal exit available from {cur.node_id}")
                has_screen = any(
                    other.actor_id != actor.actor_id
                    and other.is_alive
                    and not other.encounter_withdrawn
                    and other.posture == "front"
                    and by_actor_intent.get(other.actor_id, {}).get("action", "melee") in ("melee", "parry")
                    for other in living_pcs
                )
                parting_hit = None
                if encounter.engaged and not has_screen and encounter.living_monsters():
                    pursuer = encounter.living_monsters()[0]
                    parting_hit = {
                        "monster_id": pursuer.instance_id,
                        **resolve_monster_melee_attack(pursuer, actor, combat_rng, ruleset, attack_idx=0),
                    }
                    if parting_hit.get("hit") and actor.is_retainer and any(
                        sp.get("kind") == "rust_metal" and not sp.get("no_metal_remaining")
                        for sp in parting_hit.get("special_effects", [])
                    ):
                        rusted_retainer_ids.add(actor.actor_id)
                if actor.is_alive:
                    actor.encounter_withdrawn = True
                    actor.posture = "withdrawn"
                    actor.posted_node_id = str(ex_obj["target_id"])
                pc_results.append(
                    {
                        "actor_id": actor.actor_id,
                        "action": "withdraw",
                        "screened": has_screen,
                        "withdrew_to": ex_obj["target_id"] if actor.is_alive else None,
                        "light_withdrew": bool(actor.is_alive and turn_state.light_carrier_id == actor.actor_id),
                        "parting_attack": parting_hit,
                    }
                )
                continue
            if not encounter.living_monsters():
                break
            if act == "wait":
                pc_results.append({"actor_id": actor.actor_id, "action": "wait"})
                continue
            if act == "parry":
                actor.posture = "front"
                pc_results.append({"actor_id": actor.actor_id, "action": "parry", "eligible": bool(actor.weapon_id and not actor.weapon_broken and not actor.weapon_corroded)})
                continue
            if act == "turn":
                tres = resolve_turn_undead(actor, encounter, combat_rng, ruleset, current_turn=turn_state.campaign_turns_total)
                pc_results.append({"actor_id": actor.actor_id, "action": "turn", **tres})
                continue
            if act == "use_item":
                item_id = str(intent.get("item_id", "potion_healing"))
                if item_id != "potion_healing":
                    raise ValueError(f"Unsupported combat item: {item_id!r}")
                if item_id in actor.items:
                    actor.items.remove(item_id)
                elif item_id in actor.magic_items:
                    actor.magic_items.remove(item_id)
                else:
                    raise ValueError(f"Actor {actor.actor_id!r} lacks {item_id!r}")
                amt = roll_dice("1d6+1", combat_rng)[0]
                healed = actor.apply_heal(amt)
                pc_results.append({"actor_id": actor.actor_id, "action": "use_item", "item_id": item_id, "roll": amt, "healed": healed, "hp": actor.hp})
                continue
            if act == "equip_weapon":
                new_wep = str(intent["weapon_id"])
                if new_wep not in actor.items:
                    raise ValueError(f"Actor {actor.actor_id!r} does not carry {new_wep!r}")
                if new_wep not in ruleset.combat["melee_weapons"]:
                    raise ValueError(f"Unknown melee weapon: {new_wep!r}")
                allowed_wep = ruleset.class_spec(actor.char_class)["allowed_weapons"]
                if isinstance(allowed_wep, list) and new_wep not in allowed_wep:
                    raise ValueError(f"{actor.char_class} cannot wield {new_wep}")
                actor.items.remove(new_wep)
                if not actor.weapon_broken and not actor.weapon_corroded and actor.weapon_id:
                    actor.items.append(actor.weapon_id)
                actor.weapon_id = new_wep
                actor.weapon_broken = False
                actor.weapon_corroded = False
                actor.weapon_silver = False
                pc_results.append({"actor_id": actor.actor_id, "action": "equip_weapon", "weapon_id": new_wep})
                continue
            if act == "spell":
                if actor.actor_id in cast_interrupted or actor.actor_id in pc_took_damage:
                    sid = str(intent.get("spell_id", ""))
                    if sid in actor.prepared_spells:
                        actor.prepared_spells.remove(sid)
                    pc_results.append({"actor_id": actor.actor_id, "action": "spell", "interrupted": True, "spell_id": sid})
                    continue
                tids = [str(intent["target_id"])] if intent.get("target_id") else []
                sres = resolve_spell_cast(
                    actor, str(intent["spell_id"]), tids, encounter, party, turn_state, dungeon,
                    rng_bank, ruleset, reversed_mode=bool(intent.get("reversed", False)), sensed_nodes=sensed_nodes,
                )
                pc_results.append({"actor_id": actor.actor_id, "action": "spell", **sres})
                continue
            if act == "missile":
                if encounter.engaged:
                    has_screen = any(
                        other.actor_id != actor.actor_id
                        and not other.encounter_withdrawn
                        and other.posture != "withdrawn"
                        and by_actor_intent.get(other.actor_id, {}).get("action", "melee") in ("melee", "parry")
                        for other in living_pcs
                    )
                    if not has_screen:
                        raise ValueError(
                            f"Actor {actor.actor_id!r} cannot fire missile weapon while directly engaged without a melee screen"
                        )
                living = encounter.living_monsters()
                target = next((m for m in living if m.instance_id == intent.get("target_id")), living[0])
                shots = 2 if (actor.missile_weapon_id in ("short_bow", "long_bow", "composite_bow") and actor.level >= 1) else 1
                next_mod = int(actor.active_effects.pop("next_attack_mod", 0))
                shot_res = []
                for idx in range(shots):
                    if not target.is_alive:
                        cur_l = encounter.living_monsters()
                        if not cur_l:
                            break
                        target = cur_l[0]
                    sr = resolve_missile_attack(
                        actor, target, encounter.distance_ft, combat_rng, ruleset,
                        extra_hit_mod=env_hit_mod + (next_mod if idx == 0 else 0),
                    )
                    if sr.get("hit") and not sr.get("target_alive"):
                        _award_defeated_xp(encounter, target)
                    shot_res.append({"target_id": target.instance_id, **sr})
                pc_results.append({"actor_id": actor.actor_id, "action": "missile", "attacks": shot_res})
                continue

            # Default melee attack (with WC flurry + FM Level-1 sweep)
            actor.posture = "front"
            encounter.engaged = True
            encounter.distance_ft = 0
            living = encounter.living_monsters()
            target = next((m for m in living if m.instance_id == intent.get("target_id")), living[0])
            is_fm = actor.char_class in ("fighting_man", "dwarf", "halfling") or (
                actor.char_class == "elf" and actor.xp_target_class == "fighting_man"
            )
            sweep_count = actor.level if (is_fm and target.sweep_eligible and actor.level > 1) else 0
            has_usable_wep = bool(actor.weapon_id and not actor.weapon_broken and not actor.weapon_corroded)
            wc_count, _, _, _ = _wc_pair_modifiers(actor.weapon_id, None if target.weapon_id is None else target.weapon_id, encounter.round_num, ruleset) if has_usable_wep else (1, False, False, 0)
            attacks_allowed = max(sweep_count, wc_count)
            next_mod = int(actor.active_effects.pop("next_attack_mod", 0))
            hits = []
            for idx in range(attacks_allowed):
                cur_living = encounter.living_monsters()
                if not cur_living:
                    break
                cur_t = target if (target in cur_living) else cur_living[0]
                if idx > 0 and sweep_count > wc_count and not cur_t.sweep_eligible:
                    break
                res = resolve_actor_melee_attack(
                    actor,
                    cur_t,
                    combat_rng,
                    ruleset,
                    extra_hit_mod=env_hit_mod + (next_mod if idx == 0 else 0),
                    prone_target=(cur_t.prone_rounds > 0),
                    use_sweep_l1_row=(sweep_count > 1 and cur_t.sweep_eligible),
                    allow_dead_attacker=bool(sim_snap and sim_snap.get(actor.actor_id)),
                    allow_dead_target=bool(mon_sim_snap and mon_sim_snap.get(cur_t.instance_id)),
                )
                split = res.pop("split_spawn", None)
                if split is not None and len(encounter.monsters) < 8:
                    encounter.monsters.append(split)
                if res.get("hit") and not res.get("target_alive"):
                    _award_defeated_xp(encounter, cur_t)
                hits.append({"target_id": cur_t.instance_id, "wc_attacks": attacks_allowed, **res})
            pc_results.append({"actor_id": actor.actor_id, "action": "melee", "attacks": hits})

    def _run_monster_phase(
        sim_snap: dict[str, bool] | None = None,
        pc_sim_snap: dict[str, bool] | None = None,
        zombies_only: bool = False,
        non_zombies_only: bool = False,
    ) -> None:
        mon_morale_bonus = encounter.morale_bonus_next_round
        for mon in list(encounter.monsters):
            if not mon.is_alive and not (sim_snap and sim_snap.get(mon.instance_id)):
                continue
            if mon.turned or mon.asleep or mon.charmed or mon.paralyzed or mon.fled:
                continue
            is_slow = "strikes_last" in mon.special
            if zombies_only and not is_slow:
                continue
            if non_zombies_only and is_slow:
                continue

            encounter.engaged = True
            encounter.distance_ft = 0
            all_present = [
                a for a in party.actors.values()
                if (a.is_alive and not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn")
                or (pc_sim_snap and pc_sim_snap.get(a.actor_id))
            ]
            if not all_present:
                break
            front_screen = [
                a for a in all_present
                if a.posture == "front" or by_actor_intent.get(a.actor_id, {}).get("action") in ("melee", "parry")
            ]
            targets = front_screen or all_present
            target = combat_rng.choice(targets)
            wc_count = 1
            if mon.weapon_id:
                def_wep = None if (target.weapon_broken or target.weapon_corroded or not target.weapon_id) else target.weapon_id
                wc_count, _, _, _ = _wc_pair_modifiers(mon.weapon_id, def_wep, encounter.round_num, ruleset)
            atk_count = max(mon.attacks, wc_count)
            mon_prone_pen = -2 if mon.prone_rounds > 0 else 0
            mon_next_mod = mon.next_attack_mod
            mon.next_attack_mod = 0

            for ai in range(atk_count):
                if not target.is_alive and not (pc_sim_snap and pc_sim_snap.get(target.actor_id)):
                    avail = [
                        a for a in party.living_members()
                        if not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn"
                    ]
                    if not avail:
                        break
                    avail_front = [a for a in avail if a.posture == "front"]
                    target = combat_rng.choice(avail_front or avail)

                parry_pen = 0
                can_parry = False
                delta = 0
                if parry_map.get(target.actor_id) and mon.weapon_id and target.weapon_id and not target.weapon_broken and not target.weapon_corroded:
                    _, _, can_parry, delta = _wc_pair_modifiers(mon.weapon_id, target.weapon_id, encounter.round_num, ruleset)
                    if can_parry:
                        parry_pen = int(ruleset.combat["weapon_class_rules"]["parry_penalty"])

                round_mod = parry_pen + mon_morale_bonus + mon_prone_pen + (mon_next_mod if ai == 0 else 0)
                res = resolve_monster_melee_attack(
                    mon,
                    target,
                    combat_rng,
                    ruleset,
                    extra_hit_mod=round_mod,
                    attack_idx=ai,
                    allow_dead_attacker=bool(sim_snap and sim_snap.get(mon.instance_id)),
                    allow_dead_target=bool(pc_sim_snap and pc_sim_snap.get(target.actor_id)),
                )
                if res.get("hit"):
                    pc_took_damage.add(target.actor_id)
                    if target.is_retainer and any(sp.get("kind") == "rust_metal" and not sp.get("no_metal_remaining") for sp in res.get("special_effects", [])):
                        rusted_retainer_ids.add(target.actor_id)
                    if parry_pen < 0 and delta >= int(ruleset.combat["weapon_class_rules"]["break_on_parry_hit_delta"]):
                        target.weapon_broken = True
                        res["defender_weapon_broken"] = True
                elif parry_pen < 0 and delta >= int(ruleset.combat["weapon_class_rules"]["parry_counter_delta"]) and res.get("roll") is not None:
                    counter = resolve_actor_melee_attack(
                        target,
                        mon,
                        combat_rng,
                        ruleset,
                        extra_hit_mod=env_hit_mod,
                        prone_target=(mon.prone_rounds > 0),
                        allow_dead_target=bool(sim_snap and sim_snap.get(mon.instance_id)),
                    )
                    if counter.get("hit") and not counter.get("target_alive"):
                        _award_defeated_xp(encounter, mon)
                    res["counter_attack"] = counter
                mon_results.append({"monster_id": mon.instance_id, "target_id": target.actor_id, "wc_attacks": atk_count, **res})

    # Round order: Surprise OR WC priority OR d6 initiative
    simultaneous = (init_party == init_mon) and init_party > 0 and init_mon > 0
    if hostile_surprise:
        _run_monster_phase()
    elif encounter.round_num == 1 and encounter.surprise_monsters and not encounter.surprise_party:
        _run_pc_phase()
    elif simultaneous:
        pc_snap = {a.actor_id: (a.is_alive and not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn") for a in party.actors.values()}
        mon_snap = {m.instance_id: (m.is_alive and not m.turned and not m.asleep and not m.charmed and not m.paralyzed and not m.fled) for m in encounter.monsters}
        _run_pc_phase(sim_snap=pc_snap, mon_sim_snap=mon_snap)
        _run_monster_phase(sim_snap=mon_snap, pc_sim_snap=pc_snap, non_zombies_only=True)
        _run_monster_phase(sim_snap=mon_snap, pc_sim_snap=pc_snap, zombies_only=True)
    else:
        lead_pc = next((a for a in living_pcs if a.posture == "front"), living_pcs[0] if living_pcs else None)
        lead_mon = encounter.living_monsters()[0] if encounter.living_monsters() else None
        pc_first = init_party > init_mon
        if lead_pc and lead_mon and lead_mon.weapon_id and lead_pc.weapon_id and not lead_pc.weapon_broken and not lead_pc.weapon_corroded:
            _, pwf, _, _ = _wc_pair_modifiers(lead_pc.weapon_id, lead_mon.weapon_id, encounter.round_num, ruleset)
            _, mwf, _, _ = _wc_pair_modifiers(lead_mon.weapon_id, lead_pc.weapon_id, encounter.round_num, ruleset)
            if pwf and not mwf:
                pc_first = True
            elif mwf and not pwf:
                pc_first = False

        if pc_first:
            _run_pc_phase()
            _run_monster_phase(non_zombies_only=True)
        else:
            _run_monster_phase(non_zombies_only=True)
            _run_pc_phase()
        _run_monster_phase(zombies_only=True)

    # Clear one-round press_advantage bonus before checking morale for next round
    encounter.morale_bonus_next_round = 0

    # End-of-round monster regeneration & prone recovery
    for mon in encounter.monsters:
        if mon.prone_rounds > 0:
            mon.prone_rounds = max(0, mon.prone_rounds - 1)
    for mon in encounter.living_monsters():
        if "regenerates_1hp_round" in mon.special and mon.hp < mon.max_hp:
            mon.hp += 1

    active_present_pcs = [
        a for a in party.living_members()
        if not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn"
    ]
    if not any(_actor_has_exposed_metal(a, ruleset) for a in active_present_pcs):
        for mon in encounter.living_monsters():
            if "satiates_without_metal" in mon.special:
                mon.fled = True
                encounter.satiated = True

    morale = _check_morale_table213(
        encounter, party, combat_rng, ruleset, situational_mod=situational_mod, rusted_retainer_ids=rusted_retainer_ids
    )
    active_after_morale = [
        a for a in party.living_members()
        if not a.shaken_fled and not a.encounter_withdrawn and a.posture != "withdrawn"
    ]
    if not encounter.living_monsters() or not active_after_morale:
        encounter.active = False
        for a in party.living_members():
            a.encounter_withdrawn = False
            if a.posture == "withdrawn" and not a.shaken_fled:
                a.posture = "rear"

    completed = encounter.round_num
    encounter.round_num += 1
    return {
        "round_completed": completed,
        "initiative": {"party": init_party, "monsters": init_mon, "simultaneous": simultaneous},
        "surprise_round": "monsters_ambush" if hostile_surprise else ("party_ambush" if (completed == 1 and encounter.surprise_monsters and not encounter.surprise_party) else None),
        "surprise_intents_ignored": surprise_intents_ignored,
        "engaged": encounter.engaged,
        "distance_ft": encounter.distance_ft,
        "party_actions": pc_results,
        "monster_actions": mon_results,
        "morale_checks": morale,
        "satiated": encounter.satiated,
        "encounter_active": encounter.active,
        "living_monsters": len(encounter.living_monsters()),
        "slain_xp_total": encounter.slain_xp,
    }
