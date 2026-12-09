"""Combat resolution: encounter spawning, Weapon Class tempo, sweeps, WvA, morale, and turning."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .dice import DiceStream, roll_dice
from .party import Actor, Party
from .rules import Ruleset


@dataclass
class MonsterInstance:
    instance_id: str
    monster_id: str
    name: str
    hp: int
    max_hp: int
    ac: int
    armor_type: str
    hd_dice: float
    hd_pip: int
    attacks: int
    damage: str
    morale: int
    alignment: str
    weapon_id: str | None = None
    sweep_eligible: bool = False
    undead: bool = False
    special: list[str] = field(default_factory=list)
    is_alive: bool = True
    turned: bool = False


@dataclass
class Encounter:
    encounter_id: str
    depth: int
    tier: int
    monsters: list[MonsterInstance]
    reaction: str
    reaction_roll: int
    surprise_party: bool
    surprise_monsters: bool
    distance_ft: int
    round_num: int = 1
    initial_count: int = 0
    morale_checked_first: bool = False
    morale_checked_half: bool = False
    morale_broken: bool = False
    active: bool = True

    def living_monsters(self) -> list[MonsterInstance]:
        return [m for m in self.monsters if m.is_alive and not m.turned]


def _pick_tier_for_depth(depth: int, rng: DiceStream, ruleset: Ruleset) -> int:
    key = str(max(1, min(4, depth)))
    row = ruleset.monsters["depth_to_tier_d6"][key]
    return int(row[rng.randint(1, 6) - 1])


def spawn_encounter(
    encounter_id: str,
    depth: int,
    rng: DiceStream,
    ruleset: Ruleset,
    monster_id: str | None = None,
    count: int | None = None,
    speaker_cha: int = 10,
) -> Encounter:
    tier = _pick_tier_for_depth(depth, rng, ruleset) if monster_id is None else int(ruleset.monster(monster_id)["tier"])
    if monster_id is None:
        pool = ruleset.monsters["tier_tables"][str(tier)]
        monster_id = rng.choice(pool)
    spec = ruleset.monster(monster_id)
    if count is None:
        count = max(1, roll_dice(spec["dungeon_appearing"], rng, min_total=1)[0])

    instances: list[MonsterInstance] = []
    for i in range(count):
        dice_cnt = max(1, round(spec["hd_dice"]))
        die_sides = 3 if spec["hd_dice"] < 1 else 6
        hp_roll = rng.roll(die_sides, dice_cnt)[0] + int(spec["hd_pip"])
        max_hp = max(int(spec["min_hp"]), hp_roll)
        weapon = None
        if spec.get("weapon_loadout"):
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
                hd_dice=float(spec["hd_dice"]),
                hd_pip=int(spec["hd_pip"]),
                attacks=int(spec["attacks"]),
                damage=spec["damage"],
                morale=int(spec["morale"]),
                alignment=spec["alignment"],
                weapon_id=weapon,
                sweep_eligible=bool(spec["sweep_eligible"]),
                undead=bool(spec.get("undead", False)),
                special=list(spec.get("special", [])),
            )
        )

    surprise_party = rng.randint(1, 6) <= 2
    surprise_monsters = rng.randint(1, 6) <= 2
    distance_units = rng.roll(4, 1 if (surprise_party or surprise_monsters) else 2)[0]
    _, cha_mod = ruleset.charisma_stats(speaker_cha)
    rx_roll = max(2, min(12, rng.roll(6, 2)[0] + cha_mod))
    reaction = "uncertain"
    for row in ruleset.combat["reaction_2d6"]:
        if row["min"] <= rx_roll <= row["max"]:
            reaction = row["outcome"]
            break

    return Encounter(
        encounter_id=encounter_id,
        depth=depth,
        tier=tier,
        monsters=instances,
        reaction=reaction,
        reaction_roll=rx_roll,
        surprise_party=surprise_party,
        surprise_monsters=surprise_monsters,
        distance_ft=distance_units * 10,
        initial_count=count,
    )


def _attack_hits(roll: int, threshold: int) -> bool:
    if roll == 20:
        return True
    if roll == 1:
        return False
    return roll >= threshold


def resolve_actor_melee_attack(
    actor: Actor,
    target: MonsterInstance,
    rng: DiceStream,
    ruleset: Ruleset,
    extra_hit_mod: int = 0,
    prone_target: bool = False,
) -> dict[str, Any]:
    base_tn = ruleset.char_attack(actor.char_class, actor.level, target.ac, actor.active_elf_class())
    wva = ruleset.weapon_vs_armor(actor.weapon_id, target.armor_type, prone=prone_target)
    if wva["blocked"]:
        return {"hit": False, "damage": 0, "blocked": True, "roll": None, "threshold": None}
    threshold = base_tn - int(wva["modifier"]) - extra_hit_mod
    roll = rng.randint(1, 20)
    hit = _attack_hits(roll, threshold)
    dmg = 0
    if hit:
        dmg = max(1, roll_dice(ruleset.combat["melee_weapons"][actor.weapon_id]["damage"], rng, min_total=1)[0])
        target.hp = max(0, target.hp - dmg)
        if target.hp == 0:
            target.is_alive = False
    return {"hit": hit, "roll": roll, "threshold": threshold, "damage": dmg, "target_alive": target.is_alive}


def resolve_monster_melee_attack(
    monster: MonsterInstance,
    target: Actor,
    rng: DiceStream,
    ruleset: Ruleset,
    extra_hit_mod: int = 0,
    prone_target: bool = False,
) -> dict[str, Any]:
    target_ac = target.ac(ruleset)
    base_tn = ruleset.monster_attack(monster.hd_dice, target_ac, pip=monster.hd_pip)
    wva_mod = 0
    if monster.weapon_id is not None:
        wva = ruleset.weapon_vs_armor(monster.weapon_id, target.armor_type, prone=prone_target)
        if wva["blocked"]:
            return {"hit": False, "damage": 0, "blocked": True, "roll": None, "threshold": None}
        wva_mod = int(wva["modifier"])
    threshold = base_tn - wva_mod - extra_hit_mod
    roll = rng.randint(1, 20)
    hit = _attack_hits(roll, threshold)
    dmg = 0
    if hit:
        dmg = max(1, roll_dice(monster.damage, rng, min_total=1)[0])
        target.hp = max(0, target.hp - dmg)
        if target.hp == 0:
            target.is_alive = False
    return {"hit": hit, "roll": roll, "threshold": threshold, "damage": dmg, "target_alive": target.is_alive}


def resolve_missile_attack(
    actor: Actor,
    target: MonsterInstance,
    range_ft: int,
    rng: DiceStream,
    ruleset: Ruleset,
) -> dict[str, Any]:
    if not actor.missile_weapon_id:
        raise ValueError(f"Actor {actor.actor_id} has no missile weapon equipped")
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

    wva = ruleset.weapon_vs_armor(actor.missile_weapon_id, target.armor_type, range_band=band)
    if wva["blocked"]:
        return {"hit": False, "damage": 0, "blocked": True, "range_band": band}

    base_tn = ruleset.char_attack(actor.char_class, actor.level, target.ac, actor.active_elf_class())
    dex_mod = ruleset.dex_missile_mod(actor.abilities["dex"])
    halfling_mod = int(ruleset.class_spec("halfling").get("missile_bonus", 0)) if actor.char_class == "halfling" else 0
    threshold = base_tn - int(wva["modifier"]) - dex_mod - halfling_mod
    roll = rng.randint(1, 20)
    hit = _attack_hits(roll, threshold)
    dmg = 0
    if hit:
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
        "target_alive": target.is_alive,
    }


def _wc_pair_modifiers(attacker_weapon: str | None, defender_weapon: str | None, round_num: int, ruleset: Ruleset) -> tuple[int, bool, bool]:
    """Return (attack_count, goes_first, defender_can_parry) for armed humanoids."""
    if not attacker_weapon or not defender_weapon:
        return 1, False, False
    wc_a = int(ruleset.combat["melee_weapons"][attacker_weapon]["weapon_class"])
    wc_d = int(ruleset.combat["melee_weapons"][defender_weapon]["weapon_class"])
    delta = wc_a - wc_d
    attacks = 1
    if delta <= -8:
        attacks = 3
    elif delta <= -4:
        attacks = 2
    goes_first = (round_num == 1 and delta >= 2) or (round_num >= 2 and delta <= -2)
    can_parry = -3 <= delta <= 1
    return attacks, goes_first, can_parry


def _check_morale(encounter: Encounter, rng: DiceStream) -> list[dict[str, Any]]:
    living = encounter.living_monsters()
    if not living or encounter.morale_broken:
        return []
    dead = encounter.initial_count - len(living)
    events: list[dict[str, Any]] = []
    # Mindless foes (morale == 12) never break morale on standard checks
    for trigger, flag in (("first_casualty", "morale_checked_first"), ("half_down", "morale_checked_half")):
        if getattr(encounter, flag):
            continue
        cond = (dead >= 1) if trigger == "first_casualty" else (dead * 2 >= encounter.initial_count)
        if cond:
            setattr(encounter, flag, True)
            if living[0].morale >= 12:
                events.append({"trigger": trigger, "skipped": "mindless_morale_12"})
                continue
            roll = rng.roll(6, 2)[0]
            holds = roll <= living[0].morale
            if not holds:
                encounter.morale_broken = True
                encounter.active = False
            events.append({"trigger": trigger, "roll": roll, "morale": living[0].morale, "holds": holds})
    return events


def resolve_melee_exchange(
    party: Party,
    encounter: Encounter,
    rng: DiceStream,
    ruleset: Ruleset,
    parry_actors: set[str] | None = None,
) -> dict[str, Any]:
    """Execute one melee round with WC tempo, FM sweep rule, WvA modifiers, and morale."""
    parry_set = parry_actors or set()
    pc_events: list[dict[str, Any]] = []
    mon_events: list[dict[str, Any]] = []
    init_party = rng.randint(1, 6)
    init_mon = rng.randint(1, 6)

    living_pcs = [a for a in party.living_members() if int(a.conditions.get("paralyzed_turns", 0)) == 0]
    living_mons = encounter.living_monsters()

    def _run_pc_phase() -> None:
        for actor in living_pcs:
            if not encounter.living_monsters():
                break
            if actor.actor_id in parry_set:
                pc_events.append({"actor_id": actor.actor_id, "stance": "parry", "attacks": []})
                continue
            target = encounter.living_monsters()[0]
            is_fm = actor.char_class == "fighting_man" or (
                actor.char_class == "elf" and actor.xp_target_class == "fighting_man"
            )
            sweep_count = actor.level if (is_fm and target.sweep_eligible and actor.level > 1) else 0
            wc_count, _, _ = _wc_pair_modifiers(actor.weapon_id, target.weapon_id, encounter.round_num, ruleset)
            num_attacks = max(sweep_count, wc_count)
            hits = []
            for _ in range(num_attacks):
                cur_targets = encounter.living_monsters()
                if not cur_targets:
                    break
                cur = cur_targets[0]
                if sweep_count > 0 and not cur.sweep_eligible and len(hits) >= wc_count:
                    break
                res = resolve_actor_melee_attack(actor, cur, rng, ruleset)
                hits.append({"target_id": cur.instance_id, **res})
            pc_events.append({"actor_id": actor.actor_id, "stance": "attack", "attacks": hits})

    def _run_monster_phase() -> None:
        for mon in list(encounter.living_monsters()):
            targets = party.living_members()
            if not targets:
                break
            target = targets[0]
            parry_mod = -2 if target.actor_id in parry_set else 0
            for _ in range(mon.attacks):
                targets = party.living_members()
                if not targets:
                    break
                res = resolve_monster_melee_attack(mon, target, rng, ruleset, extra_hit_mod=parry_mod)
                mon_events.append({"monster_id": mon.instance_id, "target_id": target.actor_id, **res})

    # Check Weapon Class Round 1 / Round 2+ first strike if both sides use melee weapons
    lead_pc = living_pcs[0] if living_pcs else None
    lead_mon = living_mons[0] if living_mons else None
    pc_wc_first = False
    mon_wc_first = False
    if lead_pc and lead_mon and lead_mon.weapon_id:
        _, pc_wc_first, _ = _wc_pair_modifiers(lead_pc.weapon_id, lead_mon.weapon_id, encounter.round_num, ruleset)
        _, mon_wc_first, _ = _wc_pair_modifiers(lead_mon.weapon_id, lead_pc.weapon_id, encounter.round_num, ruleset)

    if pc_wc_first and not mon_wc_first:
        _run_pc_phase()
        _run_monster_phase()
    elif mon_wc_first and not pc_wc_first:
        _run_monster_phase()
        _run_pc_phase()
    elif init_party >= init_mon:
        _run_pc_phase()
        _run_monster_phase()
    else:
        _run_monster_phase()
        _run_pc_phase()

    morale_checks = _check_morale(encounter, rng)
    if not encounter.living_monsters():
        encounter.active = False
    encounter.round_num += 1
    return {
        "round_completed": encounter.round_num - 1,
        "initiative": {"party": init_party, "monsters": init_mon},
        "party_actions": pc_events,
        "monster_actions": mon_events,
        "morale_checks": morale_checks,
        "encounter_active": encounter.active,
        "living_monsters": len(encounter.living_monsters()),
    }


def resolve_turn_undead(
    cleric: Actor,
    encounter: Encounter,
    rng: DiceStream,
    ruleset: Ruleset,
) -> dict[str, Any]:
    if cleric.char_class != "cleric":
        return {"turned_count": 0, "destroyed_count": 0, "reason": "not_a_cleric"}
    undead = [m for m in encounter.living_monsters() if m.undead]
    if not undead:
        return {"turned_count": 0, "destroyed_count": 0, "reason": "no_undead"}

    target_spec = ruleset.turning_target(undead[0].monster_id, cleric.level, cleric.alignment)
    outcome = target_spec["outcome"]
    if outcome == "no_effect":
        return {"turned_count": 0, "destroyed_count": 0, **target_spec}

    roll_val = None
    if outcome == "roll":
        roll_val = rng.roll(6, 2)[0]
        if roll_val < int(target_spec["min_2d6"]):
            return {"turned_count": 0, "destroyed_count": 0, "outcome": "failed", "roll": roll_val, "target": target_spec["min_2d6"]}

    affected_dice = rng.roll(6, 2)[0] if outcome in ("turn_auto", "dispel_auto") else rng.roll(6, 1)[0]
    turned = 0
    destroyed = 0
    for mon in undead[:affected_dice]:
        if outcome == "dispel_auto":
            mon.hp = 0
            mon.is_alive = False
            destroyed += 1
        else:
            mon.turned = True
            turned += 1
    if not encounter.living_monsters():
        encounter.active = False
    return {"outcome": outcome, "roll": roll_val, "turned_count": turned, "destroyed_count": destroyed}
