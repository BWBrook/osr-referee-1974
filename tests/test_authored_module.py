"""Clean-room tests for JSON authored module loading, clues, locks, riddles, and corrosion."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from osr_referee import (
    RefereeSession,
    audit_session,
    canonical_module_hash,
    load_module_file,
    replay_from_ledger,
    validate_module_spec,
)
from osr_referee.__main__ import main as cli_main


def _sample_module() -> dict:
    return {
        "module_id": "clean_room_vault_v1",
        "title": "Sunlit Vault Test",
        "wandering_enabled": False,
        "start_node_id": "V1",
        "custom_monsters": {
            "amber_ooze": {
                "name": "Amber Ooze",
                "tier": 3,
                "hd_dice": 4,
                "hd_pip": 0,
                "min_hp": 12,
                "ac": 3,
                "move_in": 6,
                "attacks": 1,
                "damage": "0",
                "morale": 12,
                "alignment": "neutral",
                "dungeon_appearing": "1",
                "lair_pct": 100,
                "treasure": "none",
                "size_tier": "M",
                "sweep_eligible": False,
                "armor_type": "no_armor",
                "worn_armor": False,
                "mindless": True,
                "save_as": {"class": "fighting_man", "level": 4},
                "xp_value": 150,
                "observable_clue": "An iridescent ooze smelling of sharp vinegar.",
                "special": ["rust_metal_touch", "satiates_without_metal"],
            }
        },
        "nodes": {
            "V1": {
                "label": "Entry Rotunda",
                "description_brief": "Dry flagstone chamber with arched passages north and east.",
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 0,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "square",
                "surface_exit": True,
                "exits": [
                    {"exit_id": "V1_N", "wall": "north", "facing_deg": 0, "target_id": "V2", "distance_ft": 20},
                    {"exit_id": "V1_E", "wall": "east", "facing_deg": 90, "target_id": "V3", "distance_ft": 30, "is_door": True, "door_state": "closed"},
                    {"exit_id": "V1_W", "wall": "west", "facing_deg": 270, "target_id": "V5", "distance_ft": 20},
                    {"exit_id": "V1_S_BLOCKED", "wall": "south", "facing_deg": 180, "target_id": None, "blocked_reason": "Collapsed rubble seals the south tunnel."},
                ],
                "search_clues": [
                    {
                        "clue_id": "chalk_sign",
                        "text": "Chalk mark behind a loose brick warns of acidic slime ahead.",
                        "auto_find": True,
                        "grants_item": "copper_key",
                    }
                ],
                "listen_clues": {
                    "V1_E": {"text": "Soft chanting echoes behind the eastern door.", "d6_max": 6, "clue_id": "heard_chant"}
                },
            },
            "V2": {
                "label": "Slime Gallery",
                "description_brief": "Floor dusted with orange flakes; iron brazier sits cold.",
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 1,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "square",
                "exits": [
                    {"exit_id": "V2_BACK", "wall": "south", "facing_deg": 180, "target_id": "V1", "distance_ft": 20}
                ],
                "encounters": [
                    {
                        "wave_id": "ooze",
                        "trigger": "on_enter",
                        "monster_id": "amber_ooze",
                        "count": 1,
                        "fixed_hp": [16],
                        "reaction": "hostile",
                        "distance_ft": 20,
                        "required_clues": ["chalk_sign"],
                        "surprise_if_clues_present": [False, True],
                        "surprise_if_clues_missing": [True, False],
                    }
                ],
                "treasure": {"gems_count": 4, "gems_value_gp": 400},
                "alternate_treasure_on_satiate": {"gems_count": 2, "gems_value_gp": 200},
            },
            "V3": {
                "label": "Sphinx Niche",
                "description_brief": "Marble bust poses a carved numeral puzzle by a locked vault door.",
                "depth": 1,
                "kind": "chamber",
                "x": 1,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "shape": "square",
                "exits": [
                    {"exit_id": "V3_BACK", "wall": "west", "facing_deg": 270, "target_id": "V1", "distance_ft": 30},
                    {
                        "exit_id": "V3_E_LOCKED",
                        "wall": "east",
                        "facing_deg": 90,
                        "target_id": "V4",
                        "distance_ft": 20,
                        "is_door": True,
                        "door_state": "locked",
                        "requires_key": "copper_key",
                        "unbashable": True,
                    },
                ],
                "special_event": {
                    "kind": "riddle_gate",
                    "prompt": "What number follows 2, 4, 6?",
                    "accepted_answers": ["8", "eight"],
                    "blocks_exit_until_answered": True,
                    "on_correct": "double_carried_treasure",
                    "on_wrong": "vanish_carried_treasure",
                },
                "treasure": {"gp": 25},
                "encounters": [
                    {
                        "wave_id": "guards_1",
                        "trigger": "on_enter",
                        "monster_id": "goblin",
                        "count": 1,
                        "fixed_hp": [1],
                        "fixed_weapon": "sword",
                        "reaction": "hostile",
                        "distance_ft": 20,
                        "surprise_override": [False, True],
                    },
                    {
                        "wave_id": "guards_2",
                        "trigger": "after_previous_wave",
                        "monster_id": "goblin",
                        "count": 1,
                        "fixed_hp": [1],
                        "fixed_weapon": "sword",
                        "reaction": "hostile",
                        "distance_ft": 20,
                        "surprise_override": [False, False],
                    },
                ],
            },
            "V4": {
                "label": "Copper Coffer",
                "description_brief": "Small alcove holding a banded wooden strongbox.",
                "depth": 1,
                "kind": "chamber",
                "x": 2,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "shape": "square",
                "exits": [
                    {"exit_id": "V4_BACK", "wall": "west", "facing_deg": 270, "target_id": "V3", "distance_ft": 20},
                    {"exit_id": "V4_BARRED", "wall": "north", "facing_deg": 0, "target_id": None, "is_door": True, "door_state": "barred", "unbashable": True, "blocked_reason": "Barred from the far side."},
                ],
                "trap": {
                    "kind": "spring_blade_chest",
                    "hazard": "spring_blade",
                    "save_category": "wands_polymorph_paralysis",
                    "damage": "4",
                    "trigger_on": "take_treasure",
                },
                "treasure": {"cp": 500, "sp": 200, "ep": 100},
            },
            "V5": {
                "label": "Side Postern",
                "description_brief": "Breezy exit stair leading back to daylight.",
                "depth": 1,
                "kind": "chamber",
                "x": -1,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "shape": "square",
                "surface_exit": True,
                "exits": [
                    {"exit_id": "V5_BACK", "wall": "east", "facing_deg": 90, "target_id": "V1", "distance_ft": 20}
                ],
            },
        },
    }


def _hero_party() -> list[dict]:
    return [
        {
            "actor_id": "pc_1",
            "name": "Rowan",
            "char_class": "fighting_man",
            "armor_type": "plate_shield",
            "weapon_id": "sword",
            "alignment": "law",
            "abilities": {"str": 16, "int": 11, "wis": 10, "con": 15, "dex": 12, "cha": 12},
            "items": ["dagger", "potion_healing"],
            "oil_flasks": 2,
        }
    ]


class TestAuthoredModule(unittest.TestCase):
    def test_validation_rejects_bad_coords_and_missing_target(self) -> None:
        bad = _sample_module()
        bad["nodes"]["V2"]["x"] = 0
        bad["nodes"]["V2"]["y"] = 0
        with self.assertRaises(ValueError):
            validate_module_spec(bad)

        bad2 = _sample_module()
        bad2["nodes"]["V1"]["exits"][0]["target_id"] = "NO_SUCH_NODE"
        with self.assertRaises(ValueError):
            validate_module_spec(bad2)

    def test_clues_multiwave_riddle_unlock_trap_cp_ep_surface_and_replay(self) -> None:
        mod = _sample_module()
        sess = RefereeSession("mod-seed-1", party_spec=_hero_party(), module_spec=mod)
        sess.dispatch("c1", "enter_dungeon", {})

        # Blocked exit refuses traversal
        blk = sess.dispatch("c2", "move_to", {"exit_id": "V1_S_BLOCKED"})
        self.assertFalse(blk["ok"])

        # Listen & search room in V1 grant clue + copper_key
        ld = sess.dispatch("c3", "listen_door", {"exit_id": "V1_E"})
        self.assertTrue(ld["ok"])
        self.assertIn("chanting", ld["sound_clue"])
        self.assertEqual(ld["turn"]["wandering_rolls"], [])  # wandering_enabled=False

        sr = sess.dispatch("c4", "search_room", {})
        self.assertIn("copper_key", sr["granted_items"])
        self.assertEqual(sr["revealed_exits"], [])

        # Enter V3 -> Wave 1 spawns; killing Wave 1 immediately triggers Wave 2 reinforcements
        mv3 = sess.dispatch("c5", "move_to", {"exit_id": "V1_E"})
        self.assertEqual(mv3["encounter"]["living_count"], 1)

        r1 = sess.dispatch("c6", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "melee"}]})
        while r1["encounter_active"] and "reinforcements" not in r1:
            r1 = sess.dispatch(f"c6_{sess.ledger.events[-1].seq}", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "melee"}]})
        # Finish Wave 2 if active
        while sess.encounter and sess.encounter.active:
            r1 = sess.dispatch(f"c6w2_{sess.ledger.events[-1].seq}", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "melee"}]})
            if not sess.party.living_members():
                break
        self.assertTrue(sess.party.living_members())

        # Riddle blocks locked door exit even if unlocked until answered
        blk_riddle = sess.dispatch("c7", "move_to", {"exit_id": "V3_E_LOCKED"})
        self.assertFalse(blk_riddle["ok"])
        self.assertIn("riddle", blk_riddle["detail"].lower())

        # Collect V3 treasure through ledger command, then answer riddle to double it
        tak_v3 = sess.dispatch("c7b", "take_treasure", {})
        self.assertTrue(tak_v3["taken"])
        ans = sess.dispatch("c8", "answer_riddle", {"answer": "eight"})
        self.assertTrue(ans["correct"])
        self.assertEqual(ans["treasure_change"]["after_gp"], 50)

        # Locked door cannot be passed before unlock_door, nor forced because unbashable
        blk_lock = sess.dispatch("c9", "move_to", {"exit_id": "V3_E_LOCKED"})
        self.assertFalse(blk_lock["ok"])
        frc = sess.dispatch("c10", "force_door", {"exit_id": "V3_E_LOCKED"})
        self.assertTrue(frc["force_door"]["unbashable"])
        self.assertFalse(frc["force_door"]["opened"])

        unl = sess.dispatch("c11", "unlock_door", {"exit_id": "V3_E_LOCKED"})
        self.assertTrue(unl["unlocked"])

        mv4 = sess.dispatch("c12", "move_to", {"exit_id": "V3_E_LOCKED"})
        self.assertEqual(mv4["node_id"], "V4")

        # Barred door refuses force_door
        bar = sess.dispatch("c13", "force_door", {"exit_id": "V4_BARRED"})
        self.assertTrue(bar["force_door"]["unbashable"])

        # Disarm chest trap then take cp+sp+ep hoard (500 cp = 5 gp, 200 sp = 20 gp, 100 ep = 50 gp -> +75 gp)
        dis = sess.dispatch("c14", "disarm_trap", {})
        if not dis["disarmed"]:
            self.assertIn("triggered", dis)
        if sess.party.living_members():
            before_loot = sess.party.dungeon_loot_value_gp()
            tak = sess.dispatch("c15", "take_treasure", {})
            self.assertTrue(tak["taken"])
            self.assertEqual(tak["total_value_gp"], 75)
            self.assertEqual(sess.party.dungeon_loot_value_gp(), before_loot + 75)

            # Use healing potion if hurt
            heal = sess.dispatch("c16", "use_item", {"item_id": "potion_healing"})
            self.assertTrue(heal["ok"])
            self.assertEqual(heal["used"], "potion_healing")

            # Return to V1, then side exit V5 (multiple surface_exit nodes), and surface!
            sess.dispatch("c17", "move_to", {"exit_id": "V4_BACK"})
            sess.dispatch("c18", "move_to", {"exit_id": "V3_BACK"})
            sess.dispatch("c19", "move_to", {"exit_id": "V1_W"})
            surf = sess.dispatch("c20", "return_to_surface", {})
            self.assertTrue(surf["ok"])

        # Deterministic ledger replay + hash mismatch check
        replayed, _ = replay_from_ledger(sess.ledger.to_jsonl(), module_spec=mod)
        self.assertEqual(replayed.ledger.tail_hash(), sess.ledger.tail_hash())
        aud = audit_session(replayed.ledger, replayed.deck)
        self.assertTrue(aud["chain_valid"] and aud["has_genesis"])

        altered = copy.deepcopy(mod)
        altered["title"] = "Tampered Vault"
        with self.assertRaises(ValueError):
            replay_from_ledger(sess.ledger.to_jsonl(), module_spec=altered)

    def test_wrong_riddle_vanishes_treasure_and_corrosion_satiates(self) -> None:
        mod = _sample_module()
        # Give party plenty of metal + spare iron weapon, and test rust_metal_touch + equip_weapon
        sess = RefereeSession("corrode-seed-9", party_spec=_hero_party(), module_spec=mod)
        sess.dispatch("s1", "enter_dungeon", {})
        sess.dispatch("s2", "search_room", {})  # discovers chalk_sign clue -> surprise party in V2
        mv2 = sess.dispatch("s3", "move_to", {"exit_id": "V1_N"})
        self.assertTrue(mv2["encounter"]["surprise_monsters"])
        self.assertFalse(mv2["encounter"]["surprise_party"])

        # Fight ooze until either satiated (all metal rusted) or slain (0 dmg touch never kills)
        step = 0
        rusted_seen = []
        while sess.encounter and sess.encounter.active and step < 100:
            step += 1
            pc = sess.party.leader()
            if pc.weapon_broken and "dagger" in pc.items:
                act = {"actor_id": "pc_1", "action": "equip_weapon", "weapon_id": "dagger"}
            elif pc.weapon_broken:
                act = {"actor_id": "pc_1", "action": "wait"}
            else:
                act = {"actor_id": "pc_1", "action": "melee"}
            rnd = sess.dispatch(f"cr_{step}", "combat_round", {"intents": [act]})
            for ma in rnd.get("monster_actions", []):
                for sp in ma.get("special_effects", []):
                    if sp.get("kind") == "rust_metal":
                        rusted_seen.append(sp.get("rusted"))

        self.assertTrue(sess.party.living_members())
        self.assertFalse(sess.encounter.active)
        if sess.encounter.satiated:
            self.assertIn("shield", rusted_seen)
            tak = sess.dispatch("take_alt", "take_treasure", {})
            self.assertEqual(tak["gems_value_gp"], 200)
        else:
            tak = sess.dispatch("take_main", "take_treasure", {})
            self.assertEqual(tak["gems_value_gp"], 400)

        # Fleeing & lingering test not needed here if we clear V2; now verify wrong riddle vanishes gems!
        sess.dispatch("back1", "move_to", {"exit_id": "V2_BACK"})
        sess.dispatch("go_v3", "move_to", {"exit_id": "V1_E"})
        g = 0
        while sess.encounter and sess.encounter.active and g < 20:
            g += 1
            sess.dispatch(f"g_{g}", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "melee"}]})
        if sess.party.living_members():
            before_gp = sess.party.dungeon_loot_value_gp()
            self.assertGreater(before_gp, 0)
            wrong = sess.dispatch("bad_riddle", "answer_riddle", {"answer": "99"})
            self.assertFalse(wrong["correct"])
            self.assertEqual(wrong["treasure_change"]["after_gp"], 0)
            self.assertEqual(sess.party.dungeon_loot_value_gp(), 0)

    def test_flee_preserves_lingering_encounter_and_cli_module_roundtrip(self) -> None:
        mod = _sample_module()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mod_path = td_path / "vault.json"
            party_path = td_path / "party.json"
            ledger_path = td_path / "run.jsonl"
            mod_path.write_text(json.dumps(mod), encoding="utf-8")
            party_path.write_text(json.dumps(_hero_party()), encoding="utf-8")

            loaded = load_module_file(mod_path)
            self.assertEqual(canonical_module_hash(loaded), canonical_module_hash(mod))

            self.assertEqual(
                cli_main(["init", "--seed", "cli-mod", "--ledger", str(ledger_path), "--module", str(mod_path), "--party-json", str(party_path)]),
                0,
            )
            self.assertEqual(
                cli_main(["dispatch", "--ledger", str(ledger_path), "--module", str(mod_path), "--command-id", "c1", "--action", "enter_dungeon"]),
                0,
            )
            self.assertEqual(
                cli_main(["dispatch", "--ledger", str(ledger_path), "--module", str(mod_path), "--command-id", "c2", "--action", "move_to", "--params", '{"exit_id":"V1_N"}']),
                0,
            )
            # Flee until escaped back to V1, then verify re-entry re-engages the lingering Amber Ooze
            for step in range(10):
                rc = cli_main([
                    "dispatch", "--ledger", str(ledger_path), "--module", str(mod_path),
                    "--command-id", f"flee_{step}", "--action", "combat_round",
                    "--params", '{"intents":[{"actor_id":"pc_1","action":"flee"}]}',
                ])
                if rc != 0:
                    break
                # Check if back in V1
                replayed, _ = replay_from_ledger(ledger_path.read_text(encoding="utf-8"), module_spec=loaded)
                if replayed.dungeon.current_node_id == "V1":
                    reenter = replayed.dispatch("reenter", "move_to", {"exit_id": "V1_N"})
                    self.assertIsNotNone(reenter["encounter"])
                    self.assertEqual(reenter["encounter"]["kinds"], ["Amber Ooze"])
                    break


if __name__ == "__main__":
    unittest.main()
