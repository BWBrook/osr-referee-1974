"""Level 1-3 Vancian spell preparation, slot accounting, and deterministic resolution."""

from __future__ import annotations

from typing import Any

from .dice import RngBank, roll_dice
from .dungeon import DungeonGraph
from .exploration import TurnState
from .party import Actor, Party
from .rules import Ruleset


def _spell_caster_profile(actor: Actor, ruleset: Ruleset) -> tuple[str | None, list[int]]:
    if actor.char_class == "cleric":
        row = ruleset.progression_row("cleric", actor.level)
        return "cleric", [int(x) for x in row.get("spells", [])]
    if actor.char_class == "magic_user":
        row = ruleset.progression_row("magic_user", actor.level)
        return "magic_user", [int(x) for x in row.get("spells", [])]
    if actor.char_class == "elf":
        mu_lvl = int(actor.class_levels.get("magic_user", 1))
        row = ruleset.progression_row("magic_user", mu_lvl)
        return "magic_user", [int(x) for x in row.get("spells", [])]
    return None, []


def prepare_spells(actor: Actor, spell_ids: list[str], ruleset: Ruleset) -> dict[str, Any]:
    if not actor.is_alive:
        raise ValueError(f"Dead actor {actor.actor_id!r} cannot prepare spells")
    caster_list_name, quotas = _spell_caster_profile(actor, ruleset)
    if caster_list_name is None:
        raise ValueError(f"Class {actor.char_class!r} cannot prepare or cast spells")

    class_lists = ruleset.spells["spell_lists"][caster_list_name]
    used_counts: dict[int, int] = {}
    validated: list[str] = []

    for sid in spell_ids:
        spec = ruleset.spell(sid)
        lvl = spec["classes"].get(caster_list_name)
        if lvl is None or sid not in class_lists.get(str(lvl), []):
            raise ValueError(f"Spell {sid!r} is not on the {caster_list_name} spell list")
        lvl_int = int(lvl)
        max_slots = quotas[lvl_int - 1] if (lvl_int - 1) < len(quotas) else 0
        used_counts[lvl_int] = used_counts.get(lvl_int, 0) + 1
        if used_counts[lvl_int] > max_slots:
            raise ValueError(
                f"Insufficient level-{lvl_int} spell slots for {actor.actor_id}: quota is {max_slots}"
            )
        validated.append(sid)

    actor.prepared_spells = validated
    return {"actor_id": actor.actor_id, "prepared_spells": list(validated), "slots_quota": quotas}


def resolve_spell_cast(
    actor: Actor,
    spell_id: str,
    target_ids: list[str],
    encounter: Any | None,
    party: Party,
    turn_state: TurnState,
    dungeon: DungeonGraph,
    rng_bank: RngBank,
    ruleset: Ruleset,
    reversed_mode: bool = False,
    sensed_nodes: set[str] | None = None,
) -> dict[str, Any]:
    if not actor.is_alive:
        raise ValueError(f"Dead actor {actor.actor_id!r} cannot cast spells")
    if int(actor.conditions.get("paralyzed_turns", 0)) > 0:
        raise ValueError(f"Paralyzed actor {actor.actor_id!r} cannot cast spells")
    spec = ruleset.spell(spell_id)
    if spell_id not in actor.prepared_spells:
        raise ValueError(f"Spell {spell_id!r} is not prepared by {actor.actor_id!r}")
    if reversed_mode and not spec.get("reversible", False):
        raise ValueError(f"Spell {spell_id!r} is not reversible")

    actor.prepared_spells.remove(spell_id)
    combat_rng = rng_bank.stream("combat")
    effect_kind = spec["effect_kind"]
    caster_list_name, _ = _spell_caster_profile(actor, ruleset)
    caster_lvl = int(actor.class_levels.get(caster_list_name or actor.char_class, 1))

    result: dict[str, Any] = {
        "cast": spell_id,
        "actor_id": actor.actor_id,
        "effect_kind": effect_kind,
        "reversed": reversed_mode,
        "remaining_prepared": list(actor.prepared_spells),
    }

    if effect_kind == "heal":
        amt = roll_dice(spec["heal_dice"], combat_rng)[0]
        if reversed_mode:
            if encounter is None or not encounter.active or not encounter.living_monsters():
                result["effect"] = "no_hostile_target"
                return result
            foe = encounter.living_monsters()[0]
            foe.hp = max(0, foe.hp - amt)
            if foe.hp == 0:
                foe.is_alive = False
                encounter.slain_xp += foe.xp_value
            result.update({"target_id": foe.instance_id, "damage": amt, "target_alive": foe.is_alive})
            return result
        target_id = target_ids[0] if target_ids else actor.actor_id
        patient = party.actors[target_id]
        if not patient.is_alive:
            result.update({"target_id": target_id, "healed": 0, "reason": "target_dead"})
            return result
        healed = patient.apply_heal(amt)
        result.update({"target_id": target_id, "healed": healed, "target_hp": patient.hp})
        return result

    if effect_kind == "light":
        if reversed_mode:
            turn_state.magic_light_turns = 0
            turn_state.permanent_light = False
            if encounter is not None and encounter.active:
                encounter.darkness = True
            result["darkness_created"] = True
            return result
        if "continual" in spell_id:
            turn_state.permanent_light = True
            result["permanent_light"] = True
        else:
            turns = 12 if "cleric" in spell_id else (6 + caster_lvl)
            turn_state.magic_light_turns = max(turn_state.magic_light_turns, turns)
            result["magic_light_turns"] = turn_state.magic_light_turns
        return result

    if effect_kind == "ward":
        turns = int(spec["duration"].get("turns", 6))
        for tid in (target_ids or [actor.actor_id]):
            t_actor = party.actors.get(tid)
            if t_actor and t_actor.is_alive:
                t_actor.active_effects["ward_turns"] = max(int(t_actor.active_effects.get("ward_turns", 0)), turns)
        result["ward_turns"] = turns
        return result

    if effect_kind == "buff":
        dur = spec["duration"]
        turns = int(dur.get("turns", 6)) if isinstance(dur, dict) else 6
        if spell_id == "bless":
            for m in party.living_members():
                m.active_effects["bless_turns"] = max(int(m.active_effects.get("bless_turns", 0)), turns)
            result["blessed_members"] = [m.actor_id for m in party.living_members()]
        elif spell_id in ("invisibility", "invisibility_10_radius"):
            actor.active_effects["invisible"] = True
            result["invisible"] = True
        else:
            eff_key = f"{spell_id}_turns"
            actor.active_effects[eff_key] = turns
            result["turns"] = turns
        return result

    if effect_kind in ("sleep", "charm", "hold", "damage_aoe", "illusion"):
        if encounter is None or not encounter.active or not encounter.living_monsters():
            result["affected"] = []
            return result

        living = encounter.living_monsters()
        affected: list[str] = []

        if effect_kind == "sleep":
            eligible = [m for m in living if (m.hd_dice + max(0, m.hd_pip) * 0.25) <= 4.25 and not m.undead]
            max_hd = max((m.hd_dice for m in eligible), default=0.0)
            dice_expr = "2d8" if max_hd <= 1 else ("2d6" if max_hd <= 2 else ("1d6" if max_hd <= 3 else "1"))
            cap = roll_dice(dice_expr, combat_rng)[0]
            eligible.sort(key=lambda m: (m.hd_dice, m.hd_pip))
            for m in eligible[:cap]:
                m.asleep = True
                affected.append(m.instance_id)
            if not encounter.living_monsters():
                encounter.active = False
            result["affected"] = affected
            return result

        if effect_kind == "charm":
            target = next((m for m in living if m.instance_id in target_ids), living[0])
            if target.undead or target.mindless:
                result.update({"affected": [], "reason": "immune_to_charm"})
                return result
            save_tn = ruleset.monster_save_target(ruleset.monster(target.monster_id), "staves_spells")
            roll = combat_rng.randint(1, 20)
            if roll < save_tn:
                target.charmed = True
                affected.append(target.instance_id)
                if not encounter.living_monsters():
                    encounter.active = False
            result.update({"save_roll": roll, "save_target": save_tn, "affected": affected})
            return result

        if effect_kind == "hold":
            max_targets = combat_rng.randint(1, 4)
            chosen = [m for m in living if (not target_ids or m.instance_id in target_ids)][:max_targets]
            penalty = -2 if len(chosen) == 1 else 0
            for m in chosen:
                save_tn = ruleset.monster_save_target(ruleset.monster(m.monster_id), "staves_spells")
                roll = combat_rng.randint(1, 20) + penalty
                if roll < save_tn:
                    m.paralyzed = True
                    affected.append(m.instance_id)
            if not encounter.living_monsters():
                encounter.active = False
            result["affected"] = affected
            return result

        if effect_kind == "damage_aoe":
            raw_dmg = roll_dice(f"{caster_lvl}d6", combat_rng)[0]
            killed: list[str] = []
            for m in list(living):
                save_tn = ruleset.monster_save_target(ruleset.monster(m.monster_id), "staves_spells")
                roll = combat_rng.randint(1, 20)
                dmg = (raw_dmg // 2) if roll >= save_tn else raw_dmg
                m.hp = max(0, m.hp - max(1, dmg))
                affected.append(m.instance_id)
                if m.hp == 0:
                    m.is_alive = False
                    encounter.slain_xp += m.xp_value
                    killed.append(m.instance_id)
            if not encounter.living_monsters():
                encounter.active = False
            result.update({"base_damage": raw_dmg, "affected": affected, "killed": killed})
            return result

        # Phantasmal Forces illusion bounded check
        illusion_hp = max(2, caster_lvl * 3)
        saved_count = 0
        for m in living:
            save_tn = ruleset.monster_save_target(ruleset.monster(m.monster_id), "staves_spells")
            if combat_rng.randint(1, 20) >= save_tn:
                saved_count += 1
        result.update({"illusion_bounded_hp": illusion_hp, "disbelievers": saved_count})
        return result

    if effect_kind == "divination_adjacent":
        created = dungeon.pregen_for_info_spell(rng_bank, ruleset)
        cur = dungeon.current_node()
        adj_ids = [ex["target_id"] for ex in cur.exits if ex.get("target_id")]
        if sensed_nodes is not None:
            sensed_nodes.update(adj_ids)
        result.update({"pregen_nodes": created, "sensed_node_ids": adj_ids})
        return result

    if effect_kind == "divination_local":
        cur = dungeon.current_node()
        if spell_id == "find_traps":
            has_trap = cur.trap is not None and not cur.trap.get("disarmed", False)
            result["trap_detected"] = has_trap
            result["trap_kind"] = cur.trap["kind"] if has_trap and cur.trap else None
        elif spell_id in ("detect_evil", "detect_evil_cleric"):
            evil_present = bool(
                encounter
                and encounter.active
                and any(m.alignment == "chaos" for m in encounter.living_monsters())
            )
            result["evil_detected"] = evil_present
            result["poison_excluded"] = True
        elif spell_id == "detect_magic":
            magic_in_room = bool(cur.treasure and cur.treasure.get("magic_items") and not cur.treasure.get("claimed"))
            result["magic_detected"] = magic_in_room
        else:
            result["active_turns"] = int(spec["duration"].get("turns", 6))
        return result

    if effect_kind == "door_magic":
        cur = dungeon.current_node()
        opened = []
        for ex in cur.exits:
            if ex["is_door"] and ex.get("door_state") in ("closed", "stuck", "locked"):
                ex["door_state"] = "open"
                opened.append(ex["exit_id"])
                break
        result["opened_doors"] = opened
        return result

    if effect_kind == "dispel":
        for m in party.living_members():
            for eff in list(m.active_effects.keys()):
                if eff.endswith("_turns"):
                    m.active_effects[eff] = 0
        result["dispelled_temporary_effects"] = True
        result["permanent_items_unaffected"] = True
        return result

    return result
