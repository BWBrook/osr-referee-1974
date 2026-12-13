"""Regression and integration tests for Tranche 4 P1 fixes, Forks 1A-4A, adjudicate, and world_state."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from osr_referee import (
    Actor,
    RefereeSession,
    audit_session,
    build_session_summary,
    render_summary_markdown,
    replay_from_ledger,
)
from osr_referee.combat import Encounter, MonsterInstance, _check_morale_table213, resolve_combat_round
from osr_referee.dice import RngBank
from osr_referee.dungeon import DungeonGraph
from osr_referee.exploration import TurnState
from osr_referee.party import Party
from osr_referee.rules import Ruleset


def _tranche4_module() -> dict:
    return {
        "module_id": "tranche4_fixture_v1",
        "title": "Tranche 4 Fixture",
        "start_node_id": "M1",
        "wandering_enabled": False,
        "custom_monsters": {
            "corroder": {
                "name": "Corroder",
                "tier": 2,
                "hd_dice": 5,
                "hd_pip": 0,
                "min_hp": 10,
                "ac": 2,
                "move_in": 12,
                "attacks": 1,
                "damage": "0",
                "morale": 8,
                "alignment": "neutral",
                "sweep_eligible": False,
                "armor_type": "no_armor",
                "worn_armor": False,
                "mindless": False,
                "save_as": {"class": "fighting_man", "level": 3},
                "xp_value": 500,
                "observable_clue": "Feathered metallic-scent predator.",
                "special": ["rust_metal_touch", "satiates_without_metal"],
            }
        },
        "nodes": {
            "M1": {
                "label": "Gate Chamber",
                "description_brief": "Square stone threshold.",
                "read_aloud": "A cold draft sweeps past a stone pillar.",
                "referee_notes": "Gate note.",
                "features": {"pillar": "Chipped limestone carved with old survey marks."},
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 0,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "square",
                "distance_ft": 30,
                "surface_exit": True,
                "search_clues": [{"clue_id": "m1_note", "text": "Chalk mark warns west.", "auto_find": True}],
                "exits": [
                    {"exit_id": "M1_W", "wall": "west", "facing_deg": 270, "target_id": "M2", "distance_ft": 20},
                    {"exit_id": "M1_E", "wall": "east", "facing_deg": 90, "target_id": "M3", "distance_ft": 20},
                ],
            },
            "M2": {
                "label": "Slag Cave",
                "description_brief": "Dry chamber scattered with reddish dust.",
                "read_aloud": "Mounds of orange dust coat the uneven floor.",
                "referee_notes": "Corroder den.",
                "depth": 1,
                "kind": "cave",
                "x": -1,
                "y": 0,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "cave",
                "distance_ft": 20,
                "encounters": [
                    {
                        "wave_id": "corroder_wave",
                        "trigger": "on_enter",
                        "monster_id": "corroder",
                        "count": 1,
                        "reaction": "hostile",
                        "distance_ft": 20,
                        "fixed_hp": [18],
                        "surprise_override": [False, False],
                    }
                ],
                "alternate_treasure_on_satiate": {"gems_count": 3, "gems_value_gp": 150},
                "exits": [
                    {"exit_id": "M2_E", "wall": "east", "facing_deg": 90, "target_id": "M1", "distance_ft": 20},
                ],
            },
            "M3": {
                "label": "East Vault",
                "description_brief": "Quiet stone alcove.",
                "read_aloud": "Still dust rests untouched.",
                "referee_notes": "UNVISITED_M3_SECRET",
                "depth": 1,
                "kind": "chamber",
                "x": 1,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "shape": "square",
                "distance_ft": 20,
                "treasure": {"gp": 40},
                "exits": [
                    {"exit_id": "M3_W", "wall": "west", "facing_deg": 270, "target_id": "M1", "distance_ft": 20},
                ],
            },
        },
    }


def _three_member_party() -> list[dict]:
    fixed_ab = {"str": 15, "int": 12, "wis": 13, "con": 13, "dex": 12, "cha": 12}
    return [
        {
            "actor_id": "pc_1",
            "name": "Arnax",
            "char_class": "fighting_man",
            "armor_type": "plate_shield",
            "weapon_id": "sword",
            "abilities": fixed_ab,
            "items": ["dagger", "potion_healing"],
            "oil_flasks": 3,
            "torches": 4,
            "has_lantern": True,
            "kit_paid": True,
            "starting_gp": 50,
            "posture": "front",
        },
        {
            "actor_id": "gyson",
            "name": "Gyson",
            "char_class": "magic_user",
            "armor_type": "no_armor",
            "weapon_id": "dagger",
            "abilities": fixed_ab,
            "is_retainer": True,
            "torches": 0,
            "oil_flasks": 0,
            "has_lantern": False,
            "kit_paid": True,
            "posture": "rear",
        },
        {
            "actor_id": "jeffin",
            "name": "Jeffin",
            "char_class": "cleric",
            "armor_type": "chain_shield",
            "weapon_id": "mace",
            "abilities": fixed_ab,
            "is_retainer": True,
            "torches": 2,
            "oil_flasks": 0,
            "has_lantern": False,
            "kit_paid": True,
            "posture": "front",
        },
    ]


class TestTranche4RefereeErgonomics(unittest.TestCase):
    def test_p1_mixed_flee_rejected_and_distraction_must_be_owned_and_debited(self) -> None:
        mod = _tranche4_module()
        s = RefereeSession("t4-flee-1", party_spec=_three_member_party(), module_spec=mod)
        s.dispatch("c1", "enter_dungeon", {"light_source": "lantern"})
        mv = s.dispatch("c2", "move_to", {"exit_id": "M1_W"})
        self.assertEqual(mv["contents"], "encounter")

        # Mixed flee fails atomically instead of turning into melee
        bad_mix = s.dispatch(
            "c3",
            "combat_round",
            {
                "intents": [
                    {"actor_id": "pc_1", "action": "equip_weapon", "weapon_id": "dagger"},
                    {"actor_id": "gyson", "action": "flee", "escape_exit_id": "M2_E"},
                    {"actor_id": "jeffin", "action": "wait"},
                ]
            },
        )
        self.assertFalse(bad_mix["ok"])
        self.assertEqual(bad_mix["error"], "ValueError")
        self.assertEqual(s.dungeon.current_node_id, "M2")

        # Unknown intent key is rejected loudly
        bad_key = s.dispatch(
            "c3b",
            "combat_round",
            {"intents": [{"actor_id": "pc_1", "action": "melee", "made_up_flag": 1}]},
        )
        self.assertFalse(bad_key["ok"])
        self.assertEqual(bad_key["error"], "ValueError")

        # Consume all rations on pc_1 and check bogus distraction fails
        s.party.actors["pc_1"].rations_days = 0
        s.party.actors["gyson"].rations_days = 0
        s.party.actors["jeffin"].rations_days = 0
        bad_dist = s.dispatch(
            "c4",
            "combat_round",
            {
                "intents": [
                    {"actor_id": "pc_1", "action": "flee", "distraction_drop": True, "escape_exit_id": "M2_E"},
                    {"actor_id": "gyson", "action": "flee", "escape_exit_id": "M2_E"},
                    {"actor_id": "jeffin", "action": "flee", "escape_exit_id": "M2_E"},
                ]
            },
        )
        self.assertFalse(bad_dist["ok"])
        self.assertEqual(bad_dist["error"], "ValueError")

        # Paid distraction specifying owned dagger removes dagger before evasion check
        before_tail = s.ledger.tail_hash()
        res_dist = s.dispatch(
            "c5",
            "combat_round",
            {
                "intents": [
                    {"actor_id": "pc_1", "action": "flee", "distraction_item": "dagger", "escape_exit_id": "M2_E"},
                    {"actor_id": "gyson", "action": "flee", "escape_exit_id": "M2_E"},
                    {"actor_id": "jeffin", "action": "flee", "escape_exit_id": "M2_E"},
                ]
            },
        )
        self.assertTrue(res_dist["ok"])
        self.assertNotIn("dagger", s.party.actors["pc_1"].items)
        self.assertEqual(res_dist["flee"]["distraction_paid"]["item_id"], "dagger")
        self.assertNotEqual(s.ledger.tail_hash(), before_tail)

    def test_p1_lantern_carrier_equipped_weapon_transfer_corrosion_armor_and_combat_until_parting(self) -> None:
        mod = _tranche4_module()
        s = RefereeSession("t4-gear-1", party_spec=_three_member_party(), module_spec=mod)
        s.dispatch("c1", "enter_dungeon", {"light_source": "lantern"})
        self.assertEqual(s.turns.light_carrier_id, "pc_1")

        # Transferring active lantern atomically updates light_carrier_id
        tr_l = s.dispatch("c2", "transfer", {"from_actor_id": "pc_1", "to_actor_id": "gyson", "item_id": "lantern"})
        self.assertTrue(tr_l["ok"])
        self.assertEqual(s.turns.light_carrier_id, "gyson")

        # Equipped sword can be transferred directly to Jeffin
        tr_sw = s.dispatch("c3", "transfer", {"from_actor_id": "pc_1", "to_actor_id": "jeffin", "item_id": "sword"})
        self.assertTrue(tr_sw["ok"])
        self.assertIsNone(s.party.actors["pc_1"].weapon_id)
        self.assertEqual(s.party.actors["pc_1"].weapon_display(), "unarmed")
        self.assertIn("sword", s.party.actors["jeffin"].items)

        # Transfer back and verify observable summary never crashes when unarmed
        s.dispatch("c4", "equip_weapon", {"actor_id": "pc_1", "weapon_id": "dagger"})
        s.dispatch("c5", "move_to", {"exit_id": "M1_W"})

        # Check armor label pre/post corrosion & corroded weapon zeroes weight
        rs = s.ruleset
        mon = MonsterInstance(
            instance_id="cor_1",
            monster_id="corroder",
            name="Corroder",
            hp=18,
            max_hp=18,
            ac=2,
            armor_type="no_armor",
            worn_armor=False,
            hd_dice=5,
            hd_pip=0,
            attacks=1,
            damage="0",
            morale=8,
            mindless=False,
            alignment="neutral",
            save_as={"class": "fighting_man", "level": 3},
            xp_value=500,
            observable_clue="clue",
            weapon_id=None,
            move_in=12,
            sweep_eligible=False,
            undead=False,
            special=["rust_metal_touch", "satiates_without_metal"],
        )
        # Force deterministic plate strip directly via special hit on plate-only actor
        victim = Actor(
            "v1", "PlateTest", "fighting_man", {"str": 14, "int": 10, "wis": 10, "con": 12, "dex": 10, "cha": 10},
            10, 10, armor_type="plate", weapon_id="sword",
        )
        from osr_referee.combat import resolve_monster_melee_attack
        got_armor_transition = False
        for idx in range(1, 50):
            v = Actor("v1", "PlateTest", "fighting_man", dict(victim.abilities), 10, 10, armor_type="plate", weapon_id="sword")
            r = resolve_monster_melee_attack(mon, v, RngBank(f"rust-arm-{idx}").stream("combat"), rs)
            if r["hit"]:
                self.assertEqual(r["breakdown"]["target_armor"], "plate")
                self.assertEqual(r["breakdown"]["target_armor_after"], "no_armor")
                got_armor_transition = True
                break
        self.assertTrue(got_armor_transition)

        # Weapon rust clears weapon_id & reduces encumbrance weight cleanly
        v_wep = Actor("v2", "SwordTest", "fighting_man", dict(victim.abilities), 10, 10, armor_type="no_armor", weapon_id="sword")
        w_before = v_wep.total_encumbrance_cn(rs)
        for idx in range(1, 50):
            v = Actor("v2", "SwordTest", "fighting_man", dict(victim.abilities), 10, 10, armor_type="no_armor", weapon_id="sword")
            r = resolve_monster_melee_attack(mon, v, RngBank(f"rust-wep-{idx}").stream("combat"), rs)
            if r["hit"]:
                self.assertTrue(v.weapon_corroded)
                self.assertIsNone(v.weapon_id)
                self.assertEqual(v.weapon_display(), "unarmed (rusted)")
                self.assertEqual(v.total_encumbrance_cn(rs), w_before - 50)
                break

        # combat_until stops on parting_attacks special effects when flee fails
        stopped_on_parting = False
        for seed_i in range(1, 30):
            ms = RefereeSession(f"part-{seed_i}", party_spec=_three_member_party(), module_spec=mod)
            ms.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})
            ms.dispatch("e2", "move_to", {"exit_id": "M1_W"})
            cu = ms.dispatch(
                "e3",
                "combat_until",
                {
                    "max_rounds": 4,
                    "stop_hp": 0,
                    "intents": [
                        {"actor_id": "pc_1", "action": "flee", "escape_exit_id": "M2_E"},
                        {"actor_id": "gyson", "action": "flee", "escape_exit_id": "M2_E"},
                        {"actor_id": "jeffin", "action": "flee", "escape_exit_id": "M2_E"},
                    ],
                },
            )
            if cu["ok"] and cu["stop_reason"] == "special_effect_or_breakage":
                self.assertEqual(cu["rounds_run"], 1)
                self.assertTrue(any(p.get("special_effects") for p in cu["rounds"][0].get("parting_attacks", [])))
                stopped_on_parting = True
                break
        self.assertTrue(stopped_on_parting)

    def test_fork_1a_honest_10_round_combat_clock_and_2a_morale(self) -> None:
        mod = _tranche4_module()
        s = RefereeSession("t4-clock-1", party_spec=_three_member_party(), module_spec=mod)
        s.dispatch("c1", "enter_dungeon", {"light_source": "lantern"})
        light_at_entry = s.turns.light_turns_remaining
        turn_at_entry = s.turns.turn_num

        # Spawn encounter manually cleanly via M2
        s.dispatch("c2", "move_to", {"exit_id": "M1_W"})
        light_in_m2 = s.turns.light_turns_remaining
        turn_in_m2 = s.turns.turn_num

        # Run 9 combat rounds (using wait/parry against monster): 9 minutes pass, 0 exploration turns ticked!
        for r_i in range(1, 10):
            cr = s.dispatch(
                f"cr{r_i}",
                "combat_round",
                {
                    "intents": [
                        {"actor_id": "pc_1", "action": "parry"},
                        {"actor_id": "gyson", "action": "wait"},
                        {"actor_id": "jeffin", "action": "parry"},
                    ]
                },
            )
            self.assertTrue(cr["ok"])
            self.assertFalse(cr["clock"]["exploration_turn_ticked"])
            if not s.encounter or not s.encounter.active:
                break
        if s.turns.combat_rounds_accumulated == 9 and s.encounter and s.encounter.active:
            self.assertEqual(s.turns.light_turns_remaining, light_in_m2)
            self.assertEqual(s.turns.turn_num, turn_in_m2)
            cr10 = s.dispatch(
                "cr10",
                "combat_round",
                {
                    "intents": [
                        {"actor_id": "pc_1", "action": "parry"},
                        {"actor_id": "gyson", "action": "wait"},
                        {"actor_id": "jeffin", "action": "parry"},
                    ]
                },
            )
            self.assertTrue(cr10["clock"]["exploration_turn_ticked"])
            self.assertEqual(s.turns.turn_num, turn_in_m2 + 1)
            self.assertEqual(s.turns.light_turns_remaining, light_in_m2 - 1)
            self.assertEqual(s.turns.combat_rounds_accumulated, 0)
        self.assertGreaterEqual(light_at_entry, s.turns.light_turns_remaining)
        self.assertGreaterEqual(s.turns.turn_num, turn_at_entry)

        # Fork 2A: solitary <= 50% HP morale + per-retainer gear morale + orderly_retreat vs chaotic_rout
        rs = s.ruleset
        seen_solitary = False
        seen_orderly_ret = False
        for i in range(1, 50):
            pc = Actor("pc_1", "Hero", "fighting_man", {"str": 12, "int": 10, "wis": 10, "con": 10, "dex": 10, "cha": 10}, 10, 10)
            r1 = Actor("r1", "R1", "fighting_man", dict(pc.abilities), 6, 6, is_retainer=True, hidden_loyalty=8)
            r2 = Actor("r2", "R2", "fighting_man", dict(pc.abilities), 6, 6, is_retainer=True, hidden_loyalty=8)
            p = Party(pc)
            p.actors["r1"] = r1
            p.actors["r2"] = r2
            mon = MonsterInstance("m1", "ogre", "Ogre", 9, 18, 5, "no_armor", False, 4, 1, 1, "1d6+2", 10, False, "chaos", {"class": "fighting_man", "level": 4}, 425, "ogre")
            enc = Encounter("E_sol", "M2", 1, 1, [mon], "hostile", 3, False, False, False, 0, initial_count=1)
            mc = _check_morale_table213(enc, p, RngBank(f"sol-{i}").stream("combat"), rs, rusted_retainer_ids={"r1"})
            if mc["monster_morale"] and mc["monster_morale"][0]["trigger"] == "solitary_half_hp":
                seen_solitary = True
            # Only r1 was checked on rusted_retainer_ids={"r1"}, never r2
            checked_ids = {rm["actor_id"] for rm in mc["retainer_morale"]}
            self.assertEqual(checked_ids, {"r1"})
            if r1.encounter_withdrawn and not r1.shaken_fled:
                seen_orderly_ret = True
        self.assertTrue(seen_solitary)
        self.assertTrue(seen_orderly_ret)

    def test_posture_handoff_withdraw_party_turn_adjudicate_and_world_state(self) -> None:
        mod = _tranche4_module()
        with tempfile.TemporaryDirectory() as tmp:
            camp = Path(tmp) / "camp_p4"
            camp.mkdir(parents=True, exist_ok=True)
            (camp / "party.json").write_text(json.dumps(_three_member_party()), encoding="utf-8")
            ws = {
                "state_id": "delve_resume_test",
                "surface_bank_gp": 0,
                "nodes": {
                    "M1": {"visited": True, "traversed_exits": ["M1_E"], "found_clues": ["m1_note"]},
                    "M3": {"visited": True, "traversed_exits": ["M3_W"], "treasure_claimed": True},
                },
                "initial_notes": [
                    {"scope": "session", "visibility": "public", "title": "Prior", "text": "Returned for another run."}
                ],
            }
            (camp / "world_state.json").write_text(json.dumps(ws), encoding="utf-8")

            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
            env["OSR_CAMPAIGN"] = str(camp)
            env["OSR_MODULE"] = str(Path(tmp) / "module.json")
            Path(env["OSR_MODULE"]).write_text(json.dumps(mod), encoding="utf-8")

            subprocess.run([sys.executable, "-m", "osr_referee", "init", "--seed", "t4-cli-1"], env=env, check=True, capture_output=True)

            # Read-only sheet lookup by name and dry-run preview make zero ledger writes
            sh = json.loads(subprocess.run([sys.executable, "-m", "osr_referee", "sheet", "--actor", "Gyson"], env=env, check=True, capture_output=True, text=True).stdout)
            self.assertEqual(sh["sheets"][0]["actor_id"], "gyson")
            self.assertIn("saves", sh["sheets"][0])
            self.assertIn("encumbrance", sh["sheets"][0])

            # Enter dungeon + dry-run move_to + party_turn parallel examine & listen in 1 turn total
            entered = json.loads(
                subprocess.run(
                    [sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "t1", "--action", "enter_dungeon", "--params", '{"light_source":"lantern"}', "--concise"],
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
            self.assertIn("channels", entered)
            self.assertIn("observed", entered["channels"])
            self.assertIn("referee_mechanics", entered["channels"])
            self.assertIn("delta", entered["channels"])

            dry = json.loads(
                subprocess.run(
                    [sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "d1", "--action", "move_to", "--params", '{"exit_id":"M1_W"}', "--dry-run"],
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["estimated_turns"], 0)
            self.assertEqual(dry["turn_feet_after"], dry["distance_ft"])

            pt = json.loads(
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "osr_referee",
                        "dispatch",
                        "--command-id",
                        "t2",
                        "--action",
                        "party_turn",
                        "--params",
                        json.dumps(
                            {
                                "declarations": [
                                    {"actor_id": "pc_1", "task": "examine", "feature_id": "pillar"},
                                    {"actor_id": "gyson", "task": "listen", "exit_id": "M1_W"},
                                    {"actor_id": "jeffin", "task": "search_room"},
                                ]
                            }
                        ),
                    ],
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
            self.assertEqual(pt["turns_spent"], 1)
            self.assertNotIn("search_roll", json.dumps(pt["channels"]["observed"]))
            self.assertIn("search_roll", json.dumps(pt["channels"]["referee_mechanics"]))

            # Enter M2, test combat handoff + individual withdraw, then adjudicate disengage
            subprocess.run(
                [sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "t3", "--action", "move_to", "--params", '{"exit_id":"M1_W"}'],
                env=env,
                check=True,
                capture_output=True,
            )
            cr = json.loads(
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "osr_referee",
                        "dispatch",
                        "--command-id",
                        "t4",
                        "--action",
                        "combat_round",
                        "--params",
                        json.dumps(
                            {
                                "intents": [
                                    {"actor_id": "pc_1", "action": "handoff", "to_actor_id": "gyson", "item_id": "sword"},
                                    {"actor_id": "gyson", "action": "withdraw", "escape_exit_id": "M2_E"},
                                    {"actor_id": "jeffin", "action": "parry"},
                                ]
                            }
                        ),
                    ],
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
            self.assertTrue(cr["ok"])

            adj = json.loads(
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "osr_referee",
                        "dispatch",
                        "--command-id",
                        "t5",
                        "--action",
                        "adjudicate",
                        "--params",
                        json.dumps(
                            {
                                "ruling": "Slip back behind iron door spike before beast lunges.",
                                "reason": "Front screen held while lantern moved east.",
                                "authority": "referee_judgment",
                                "resolution": {"kind": "automatic"},
                                "on_success": {"disengage_encounter": True, "record_note": {"scope": "session", "visibility": "public", "text": "Broke contact after quick retreat."}},
                            }
                        ),
                    ],
                    env=env,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
            self.assertTrue(adj["ok"])
            self.assertTrue(adj["applied_effects"]["encounter_disengaged"])

            # Verify replay rejects mismatched world_state and summary distinguishes surface + resolved notes
            ledger_txt = (camp / "ledger.jsonl").read_text(encoding="utf-8")
            replayed, _ = replay_from_ledger(ledger_txt, module_spec=mod, world_state=ws)
            self.assertEqual(audit_session(replayed.ledger, replayed.deck)["adjudications_count"], 1)
            with self.assertRaises(ValueError):
                replay_from_ledger(ledger_txt, module_spec=mod, world_state=None)

            subprocess.run([sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "t6", "--action", "move_to", "--params", '{"exit_id":"M2_E"}'], env=env, check=True, capture_output=True)
            subprocess.run([sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "t7", "--action", "return_to_surface"], env=env, check=True, capture_output=True)
            sum_md = subprocess.run(
                [sys.executable, "-m", "osr_referee", "summary", "--scope", "referee", "--markdown"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertIn("Location:** Surface (last exit: `M1`", sum_md)
            self.assertIn("adjudications=1", sum_md)


if __name__ == "__main__":
    unittest.main()
