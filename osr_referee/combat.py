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
    active: bool = True

    def living_monsters(self) -> list[MonsterInstance]:
        return [
            m
            for m in self.monsters
            if m.is_alive and not m.turned and not m.asleep and not m.charmed and not m.paralyzed and not m.fled
        ]

    def observable_summary(self) -> dict[str, Any]:
        living = self.living_monsters()
        weapons = sorted({m.weapon_id for m in living if m.weapon_id})
        armors = sorted({m.armor_type for m in living if m.worn_armor})
        clues = sorted({m.observable_clue for m in living})
        return {
            "encounter_id": self.encounter_id,
            "distance_ft": self.distance_ft,
            "reaction": self.reaction,
            "round_num": self.round_num,
            "surprise_party": self.surprise_party,
            "surprise_monsters": self.surprise_monsters,
            "living_count": len(living),
            "kinds": sorted({m.name for m in living}),
            "visible_weapons": weapons,
            "visible_armor": armors,
            "clues": clues,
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
                mindless=bool(spec["mindless"]),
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
) -> dict[str, Any]:
    if not actor.is_alive or not target.is_alive:
        return {"hit": False, "damage": 0, "skipped": True}
    if actor.weapon_broken:
        return {"hit": False, "damage": 0, "skipped": "weapon_broken"}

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
    threshold = base_tn - int(wva["modifier"]) - extra_hit_mod - actor.weapon_magic_bonus - bless_mod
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
        elif not target.weapon_broken and target.weapon_id not in non_metal:
            target.weapon_broken = True
            effects.append({"kind": "rust_metal", "rusted": target.weapon_id, "weapon_broken": True})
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
) -> dict[str, Any]:
    if not monster.is_alive or not target.is_alive:
        return {"hit": False, "damage": 0, "skipped": True}

    target_ac = target.ac(ruleset)
    npc_spec = next((s for s in monster.special if s.startswith("npc_class:")), None)
    if npc_spec:
        _, cls_name, lvl_s = npc_spec.split(":")
        base_tn = ruleset.char_attack(cls_name, int(lvl_s), target_ac)
    else:
        base_tn = ruleset.monster_attack(monster.hd_dice, target_ac, pip=monster.hd_pip)

    wva_mod = 0
    if monster.weapon_id is not None:
        wva = ruleset.weapon_vs_armor(monster.weapon_id, target.armor_type, prone=prone_target, worn_armor=True)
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

    return {
        "hit": hit,
        "roll": roll,
        "threshold": threshold,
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
    threshold = base_tn - int(wva["modifier"]) - dex_mod - halfling_mod - extra_hit_mod - bless_mod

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
            encounter.slain_xp += mon.xp_value
            destroyed += 1
        else:
            mon.turned = True
            turned += 1
    if not encounter.living_monsters():
        encounter.active = False
    return {"outcome": outcome, "roll": roll_val, "turned_count": turned, "destroyed_count": destroyed}


def _check_morale_table213(encounter: Encounter, party: Party, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
    living = encounter.living_monsters()
    morale_events: list[dict[str, Any]] = []
    retainer_events: list[dict[str, Any]] = []
    if not living or encounter.morale_broken:
        return {"monster_morale": morale_events, "retainer_morale": retainer_events}

    dead_count = encounter.initial_count - len(living)
    leader_dead = bool(
        encounter.leader_instance_id
        and next((m for m in encounter.monsters if m.instance_id == encounter.leader_instance_id and not m.is_alive), None)
    )
    break_max = int(ruleset.combat["morale_2d6"]["break_max"])

    for trigger, flag, cond in (
        ("first_casualty", "morale_checked_first", dead_count >= 1),
        ("half_down", "morale_checked_half", dead_count * 2 >= encounter.initial_count),
        ("leader_falls", "morale_checked_leader", leader_dead),
    ):
        if getattr(encounter, flag) or not cond or encounter.morale_broken:
            continue
        setattr(encounter, flag, True)
        if living[0].mindless:
            morale_events.append({"trigger": trigger, "skipped": "mindless"})
            continue
        roll = rng.roll(6, 2)[0]
        holds = roll > break_max
        if not holds:
            encounter.morale_broken = True
            encounter.active = False
            for m in living:
                m.fled = True
        morale_events.append({"trigger": trigger, "roll": roll, "break_max": break_max, "holds": holds})

    # Check retainer morale when first party member drops
    if any(not a.is_alive for a in party.actors.values()):
        for actor in party.living_members():
            if not actor.is_retainer:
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
            roll = rng.roll(6, 2)[0] + mod
            holds = (not auto_desert) and (roll > break_max)
            retainer_events.append({"actor_id": actor.actor_id, "roll": roll, "holds": holds})

    return {"monster_morale": morale_events, "retainer_morale": retainer_events}


def _attempt_dungeon_evasion(
    party: Party,
    encounter: Encounter,
    dungeon: DungeonGraph,
    turn_state: TurnState,
    rng: DiceStream,
    ruleset: Ruleset,
    distraction_drop: bool,
) -> dict[str, Any]:
    cur = dungeon.current_node()
    escape_exit = next((ex for ex in cur.exits if ex.get("target_id") is not None), None)
    if escape_exit is None:
        return {"escaped": False, "reason": "no_known_escape_route"}

    party_speed = party.party_feet_per_turn(ruleset)
    mon_speed = min((m.move_in * 20 for m in encounter.living_monsters()), default=120)
    roll = rng.randint(1, 6)
    evade_max = int(ruleset.exploration["checks"]["pursuit_distraction_d6_max" if distraction_drop else "pursuit_evade_d6_max"])
    if party_speed > mon_speed:
        evade_max += 1
    escaped = roll <= evade_max
    if escaped:
        encounter.active = False
        if encounter.living_monsters():
            cur.lingering_encounter = encounter
        dungeon.enter_node(dungeon.nodes[escape_exit["target_id"]], deck=None)
        turn_state.depth = dungeon.current_node().depth
    return {"escaped": escaped, "roll": roll, "needed_max": evade_max, "escaped_to": dungeon.current_node_id if escaped else None}


def _actor_has_exposed_metal(actor: Actor, ruleset: Ruleset) -> bool:
    non_metal = {"club", "staff"}
    if actor.armor_type in ("plate_shield", "plate", "chain_shield", "chain", "leather_shield", "shield_only"):
        return True
    if not actor.weapon_broken and actor.weapon_id not in non_metal:
        return True
    melee_weapons = ruleset.combat["melee_weapons"]
    return any(it in melee_weapons and it not in non_metal for it in actor.items)


def resolve_combat_round(
    party: Party,
    encounter: Encounter,
    intents: list[dict[str, Any]],
    turn_state: TurnState,
    dungeon: DungeonGraph,
    rng_bank: RngBank,
    ruleset: Ruleset,
    sensed_nodes: set[str] | None = None,
) -> dict[str, Any]:
    """Resolve one complete 6-step combat round where every living side acts."""
    if not encounter.active:
        return {"error": "encounter_not_active"}
    if not party.living_members():
        encounter.active = False
        return {"error": "no_living_party_members"}

    combat_rng = rng_bank.stream("combat")
    by_actor_intent = {str(it["actor_id"]): it for it in intents}
    living_pcs = [
        a for a in party.living_members()
        if int(a.conditions.get("paralyzed_turns", 0)) == 0
    ]

    # Pre-check if entire party declares flee
    if living_pcs and all(by_actor_intent.get(a.actor_id, {}).get("action") == "flee" for a in living_pcs):
        distraction = any(bool(by_actor_intent.get(a.actor_id, {}).get("distraction_drop", False)) for a in living_pcs)
        evade = _attempt_dungeon_evasion(party, encounter, dungeon, turn_state, combat_rng, ruleset, distraction)
        if evade["escaped"]:
            return {"round_completed": encounter.round_num, "flee": evade, "encounter_active": False, "pursuit_exhaustion": True}
        # Failed retreat: monsters make parting strikes!
        parting = []
        for mon in list(encounter.living_monsters()):
            tgt = combat_rng.choice(party.living_members())
            for ai in range(mon.attacks):
                if not tgt.is_alive:
                    break
                parting.append({"monster_id": mon.instance_id, "target_id": tgt.actor_id, **resolve_monster_melee_attack(mon, tgt, combat_rng, ruleset, attack_idx=ai)})
        encounter.round_num += 1
        return {"round_completed": encounter.round_num - 1, "flee": evade, "parting_attacks": parting, "encounter_active": True}

    env_hit_mod = 0
    if turn_state.is_in_darkness() or encounter.darkness:
        env_hit_mod += int(ruleset.exploration["checks"]["darkness_attack_penalty"])
    if turn_state.is_fatigued(ruleset):
        env_hit_mod += int(ruleset.exploration["rest_rules"]["fatigue_attack_penalty"])

    init_party = combat_rng.randint(1, 6)
    init_mon = combat_rng.randint(1, 6)
    # Handle Round-1 Surprise
    if encounter.round_num == 1 and (encounter.surprise_monsters != encounter.surprise_party):
        if encounter.surprise_monsters:
            init_party, init_mon = 6, 0
        else:
            init_party, init_mon = 0, 6

    pc_results: list[dict[str, Any]] = []
    mon_results: list[dict[str, Any]] = []
    parry_map = {a.actor_id: True for a in living_pcs if by_actor_intent.get(a.actor_id, {}).get("action") == "parry"}
    cast_interrupted: set[str] = set()
    pc_took_damage: set[str] = set()

    def _run_pc_phase(sim_snap: dict[str, bool] | None = None) -> None:
        for actor in living_pcs:
            if not actor.is_alive and not (sim_snap and sim_snap.get(actor.actor_id)):
                continue
            intent = by_actor_intent.get(actor.actor_id, {"action": "melee"})
            act = str(intent.get("action", "melee"))
            if not encounter.living_monsters():
                break
            if act == "wait":
                pc_results.append({"actor_id": actor.actor_id, "action": "wait"})
                continue
            if act == "parry":
                pc_results.append({"actor_id": actor.actor_id, "action": "parry", "eligible": not actor.weapon_broken})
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
                if not actor.weapon_broken and actor.weapon_id:
                    actor.items.append(actor.weapon_id)
                actor.weapon_id = new_wep
                actor.weapon_broken = False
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
                living = encounter.living_monsters()
                target = next((m for m in living if m.instance_id == intent.get("target_id")), living[0])
                shots = 2 if (actor.missile_weapon_id in ("short_bow", "long_bow", "composite_bow") and actor.level >= 1) else 1
                shot_res = []
                for _ in range(shots):
                    if not target.is_alive:
                        cur_l = encounter.living_monsters()
                        if not cur_l:
                            break
                        target = cur_l[0]
                    sr = resolve_missile_attack(actor, target, encounter.distance_ft, combat_rng, ruleset, extra_hit_mod=env_hit_mod)
                    if sr.get("hit") and not sr.get("target_alive"):
                        encounter.slain_xp += target.xp_value
                    shot_res.append({"target_id": target.instance_id, **sr})
                pc_results.append({"actor_id": actor.actor_id, "action": "missile", "attacks": shot_res})
                continue

            # Default melee attack (with WC flurry + FM Level-1 sweep)
            living = encounter.living_monsters()
            target = next((m for m in living if m.instance_id == intent.get("target_id")), living[0])
            is_fm = actor.char_class in ("fighting_man", "dwarf", "halfling") or (
                actor.char_class == "elf" and actor.xp_target_class == "fighting_man"
            )
            sweep_count = actor.level if (is_fm and target.sweep_eligible and actor.level > 1) else 0
            wc_count, _, _, _ = _wc_pair_modifiers(actor.weapon_id, target.weapon_id, encounter.round_num, ruleset) if not actor.weapon_broken else (1, False, False, 0)
            attacks_allowed = max(sweep_count, wc_count)
            hits = []
            for idx in range(attacks_allowed):
                cur_living = encounter.living_monsters()
                if not cur_living:
                    break
                cur_t = target if (target in cur_living) else cur_living[0]
                if idx > 0 and sweep_count > wc_count and not cur_t.sweep_eligible:
                    break
                res = resolve_actor_melee_attack(
                    actor, cur_t, combat_rng, ruleset, extra_hit_mod=env_hit_mod, use_sweep_l1_row=(sweep_count > 1 and cur_t.sweep_eligible)
                )
                split = res.pop("split_spawn", None)
                if split is not None and len(encounter.monsters) < 8:
                    encounter.monsters.append(split)
                if res.get("hit") and not res.get("target_alive"):
                    encounter.slain_xp += cur_t.xp_value
                hits.append({"target_id": cur_t.instance_id, **res})
            pc_results.append({"actor_id": actor.actor_id, "action": "melee", "attacks": hits})

    def _run_monster_phase(sim_snap: dict[str, bool] | None = None, zombies_only: bool = False, non_zombies_only: bool = False) -> None:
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

            targets = [a for a in party.actors.values() if a.is_alive or (sim_snap and sim_snap.get(a.actor_id))]
            if not targets:
                break
            target = combat_rng.choice(targets)
            wc_count = 1
            if mon.weapon_id:
                wc_count, _, _, _ = _wc_pair_modifiers(mon.weapon_id, target.weapon_id, encounter.round_num, ruleset)
            atk_count = max(mon.attacks, wc_count)

            for ai in range(atk_count):
                if not target.is_alive and not (sim_snap and sim_snap.get(target.actor_id)):
                    avail = party.living_members()
                    if not avail:
                        break
                    target = combat_rng.choice(avail)

                parry_pen = 0
                can_parry = False
                delta = 0
                if parry_map.get(target.actor_id) and mon.weapon_id and not target.weapon_broken:
                    _, _, can_parry, delta = _wc_pair_modifiers(mon.weapon_id, target.weapon_id, encounter.round_num, ruleset)
                    if can_parry:
                        parry_pen = int(ruleset.combat["weapon_class_rules"]["parry_penalty"])

                res = resolve_monster_melee_attack(mon, target, combat_rng, ruleset, extra_hit_mod=parry_pen, attack_idx=ai)
                if res.get("hit"):
                    pc_took_damage.add(target.actor_id)
                    if parry_pen < 0 and delta >= int(ruleset.combat["weapon_class_rules"]["break_on_parry_hit_delta"]):
                        target.weapon_broken = True
                        res["defender_weapon_broken"] = True
                elif parry_pen < 0 and delta >= int(ruleset.combat["weapon_class_rules"]["parry_counter_delta"]) and res.get("roll") is not None:
                    # Parry-induced miss allows defender immediate counter-attack!
                    counter = resolve_actor_melee_attack(target, mon, combat_rng, ruleset, extra_hit_mod=env_hit_mod)
                    if counter.get("hit") and not counter.get("target_alive"):
                        encounter.slain_xp += mon.xp_value
                    res["counter_attack"] = counter
                mon_results.append({"monster_id": mon.instance_id, "target_id": target.actor_id, **res})

    # Round order: Surprise OR WC priority OR d6 initiative
    simultaneous = (init_party == init_mon) and init_party > 0 and init_mon > 0
    if encounter.round_num == 1 and (encounter.surprise_monsters != encounter.surprise_party):
        if encounter.surprise_monsters:
            _run_pc_phase()
        else:
            _run_monster_phase()
    elif simultaneous:
        pc_snap = {a.actor_id: a.is_alive for a in party.actors.values()}
        mon_snap = {m.instance_id: m.is_alive for m in encounter.monsters}
        _run_pc_phase(sim_snap=pc_snap)
        _run_monster_phase(sim_snap=mon_snap, non_zombies_only=True)
        _run_monster_phase(sim_snap=mon_snap, zombies_only=True)
    else:
        lead_pc = living_pcs[0] if living_pcs else None
        lead_mon = encounter.living_monsters()[0] if encounter.living_monsters() else None
        pc_first = init_party > init_mon
        if lead_pc and lead_mon and lead_mon.weapon_id and not lead_pc.weapon_broken:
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

    # End-of-round monster regeneration
    for mon in encounter.living_monsters():
        if "regenerates_1hp_round" in mon.special and mon.hp < mon.max_hp:
            mon.hp += 1

    if not any(_actor_has_exposed_metal(a, ruleset) for a in party.living_members()):
        for mon in encounter.living_monsters():
            if "satiates_without_metal" in mon.special:
                mon.fled = True
                encounter.satiated = True

    morale = _check_morale_table213(encounter, party, combat_rng, ruleset)
    if not encounter.living_monsters() or not party.living_members():
        encounter.active = False

    completed = encounter.round_num
    encounter.round_num += 1
    return {
        "round_completed": completed,
        "initiative": {"party": init_party, "monsters": init_mon, "simultaneous": simultaneous},
        "party_actions": pc_results,
        "monster_actions": mon_results,
        "morale_checks": morale,
        "satiated": encounter.satiated,
        "encounter_active": encounter.active,
        "living_monsters": len(encounter.living_monsters()),
        "slain_xp_total": encounter.slain_xp,
    }
