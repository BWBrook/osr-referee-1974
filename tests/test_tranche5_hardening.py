"""Regression and integration tests for Tranche 5 playtest-hardening fixes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from osr_referee import (
    Actor,
    Party,
    RefereeSession,
    audit_session,
    build_session_summary,
    format_dispatch_channels,
    render_ascii_map,
    render_summary_markdown,
    render_svg_map,
    replay_from_ledger,
)
from osr_referee.combat import Encounter, MonsterInstance


def _t5_party() -> list[dict[str, object]]:
    return [
        {
            "actor_id": "pc_1",
            "name": "Arnax",
            "char_class": "fighting_man",
            "abilities": {"str": 16, "int": 11, "wis": 10, "con": 14, "dex": 12, "cha": 12},
            "hp": 6,
            "max_hp": 6,
            "armor_type": "plate_shield",
            "weapon_id": "sword",
            "items": ["dagger", "potion_healing"],
            "oil_flasks": 2,
            "torches": 4,
            "has_lantern": True,
            "kit_paid": True,
            "starting_gp": 100,
        },
        {
            "actor_id": "gyson",
            "name": "Gyson",
            "char_class": "magic_user",
            "abilities": {"str": 9, "int": 16, "wis": 10, "con": 10, "dex": 11, "cha": 11},
            "hp": 3,
            "max_hp": 3,
            "armor_type": "no_armor",
            "weapon_id": "dagger",
            "oil_flasks": 1,
            "torches": 0,
            "has_lantern": True,
            "is_retainer": True,
            "posture": "rear",
            "kit_paid": True,
        },
        {
            "actor_id": "jeffin",
            "name": "Jeffin",
            "char_class": "fighting_man",
            "abilities": {"str": 13, "int": 10, "wis": 10, "con": 12, "dex": 11, "cha": 10},
            "hp": 5,
            "max_hp": 5,
            "armor_type": "chain_shield",
            "weapon_id": "mace",
            "is_retainer": True,
            "posture": "front",
            "kit_paid": True,
        },
    ]


def _t5_module() -> dict[str, object]:
    return {
        "module_id": "t5_hardening_mod",
        "title": "Hardening Vault",
        "start_node_id": "A1",
        "wandering_enabled": False,
        "nodes": {
            "A1": {
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 0,
                "width_ft": 30,
                "height_ft": 30,
                "distance_ft": 30,
                "label": "Gatehouse Entry",
                "public_label": "Flagstone Entry",
                "surface_exit": True,
                "description_brief": "Mossy archway into stone halls.",
                "features": {"pillar": "Chalk tally marks on limestone."},
                "exits": [
                    {"exit_id": "A1_N", "wall": "north", "facing_deg": 0, "target_id": "A2", "distance_ft": 30, "is_door": True, "door_state": "closed"},
                    {"exit_id": "A1_E", "wall": "east", "facing_deg": 90, "target_id": "A3", "distance_ft": 30, "is_door": True, "door_state": "locked", "requires_key": "iron_key", "unbashable": True},
                    {"exit_id": "A1_S_UNVISITED", "wall": "south", "facing_deg": 180, "target_id": None, "distance_ft": 30, "is_door": False, "door_state": "open"},
                ],
            },
            "A2": {
                "depth": 1,
                "kind": "corridor",
                "x": 0,
                "y": 1,
                "width_ft": 10,
                "height_ft": 60,
                "distance_ft": 60,
                "label": "Secret Guard Cache",
                "public_label": "Damp Corridor",
                "description_brief": "Narrow gallery with flagstones.",
                "features": {"loose_stone": "Scraped mortar around a recessed catch."},
                "search_clues": [
                    {"clue_id": "key_found", "auto_find": False, "text": "Behind the block sits a heavy iron key.", "grants_item": "iron_key"}
                ],
                "exits": [
                    {"exit_id": "A2_BACK", "wall": "south", "facing_deg": 180, "target_id": "A1", "distance_ft": 30},
                    {"exit_id": "A2_N", "wall": "north", "facing_deg": 0, "target_id": "A4", "distance_ft": 30},
                ],
            },
            "A3": {
                "depth": 1,
                "kind": "chamber",
                "x": 1,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "distance_ft": 30,
                "label": "Hidden Treasury",
                "public_label": "Vaulted Chamber",
                "description_brief": "An ironbound coffer sits near the far wall.",
                "features": {"iron_chest": "A copper wire runs into the latch plate."},
                "trap": {
                    "kind": "spring_blade",
                    "hazard": "spring_blade",
                    "save_category": "wands_polymorph_paralysis",
                    "damage": "12",
                    "trigger_on": "take_treasure",
                },
                "treasure": {"gp": 100, "sp": 200, "sealed_container": True},
                "exits": [
                    {"exit_id": "A3_W", "wall": "west", "facing_deg": 270, "target_id": "A1", "distance_ft": 30},
                ],
            },
            "A4": {
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 2,
                "width_ft": 30,
                "height_ft": 30,
                "distance_ft": 30,
                "label": "Crypt Alcove",
                "description_brief": "Dusty stone shelves line the crypt.",
                "encounters": [
                    {"wave_id": "w_skel", "trigger": "on_enter", "monster_id": "skeleton", "count": 1, "reaction": "hostile", "distance_ft": 20, "fixed_weapon": "sword", "fixed_hp": [4], "surprise_override": [False, False]}
                ],
                "exits": [
                    {"exit_id": "A4_S", "wall": "south", "facing_deg": 180, "target_id": "A2", "distance_ft": 30},
                ],
            },
        },
    }


class TestTranche5Hardening(unittest.TestCase):
    def test_fork_1a_subturn_movement_and_disarm_cost(self) -> None:
        s = RefereeSession("t5-move-1", party_spec=_t5_party(), module_spec=_t5_module())
        s.dispatch("c1", "enter_dungeon", {"light_source": "lantern"})
        # Arnax has plate_shield + sword + spare dagger(20) + potion(30) + lantern(80) -> heavy (120'/turn)
        self.assertEqual(s.player_view()["effective_feet_per_turn"], 120)

        d1 = s.preview_dispatch("move_to", {"exit_id": "A1_N"})
        self.assertTrue(d1["ok"])
        self.assertEqual(d1["estimated_turns"], 0)
        self.assertEqual(d1["turn_feet_after"], 30)

        m1 = s.dispatch("m1", "move_to", {"exit_id": "A1_N"})
        self.assertTrue(m1["ok"])
        self.assertEqual(m1["turn"]["turns_elapsed"], 0)
        self.assertEqual(m1["turn"]["turn_feet_used"], 30)
        self.assertEqual(s.turns.turn_num, 0)

        m2 = s.dispatch("m2", "move_to", {"exit_id": "A2_N"})  # +30 = 60' total -> still 0 turns
        self.assertEqual(m2["turn"]["turns_elapsed"], 0)
        self.assertEqual(m2["turn"]["turn_feet_used"], 60)

        # Clear skeleton quickly via sleep/melee or just disengage via adjudicate so we can test 120' tick & reset
        s.dispatch("adj0", "adjudicate", {"ruling": "Slip past dormant bones", "reason": "Test movement", "on_success": {"disengage_encounter": True}})
        m3 = s.dispatch("m3", "move_to", {"exit_id": "A4_S"})  # +30 = 90'
        self.assertEqual(m3["turn"]["turns_elapsed"], 0)
        m4 = s.dispatch("m4", "move_to", {"exit_id": "A2_BACK"})  # +30 = 120' -> ticks 1 turn!
        self.assertEqual(m4["turn"]["turns_elapsed"], 1)
        self.assertEqual(m4["turn"]["turn_feet_used"], 0)
        self.assertEqual(s.turns.turn_num, 1)

        # Partial move reset by full-turn action (rest_turn)
        m5 = s.dispatch("m5", "move_to", {"exit_id": "A1_N"})
        self.assertEqual(m5["turn"]["turn_feet_used"], 30)
        rst = s.dispatch("r1", "rest_turn", {})
        self.assertTrue(rst["ok"])
        self.assertEqual(s.turns.turn_feet_used, 0)

    def test_fork_2a_spare_weapon_potion_and_lantern_weights(self) -> None:
        s = RefereeSession("t5-wt-1", party_spec=_t5_party(), module_spec=_t5_module())
        bd = s.party.actors["pc_1"].encumbrance_breakdown(s.ruleset)
        self.assertEqual(bd["lantern_cn"], 80)
        # spare items: dagger (20) + potion_healing (30) = 50 cn
        self.assertEqual(bd["spare_items_cn"], 50)
        # plate_shield(900) + sword(50) + misc(80) + torches(40) + oil(60) + rations(70) + lantern(80) + spare(50) + pack(80) = 1410 cn
        self.assertEqual(bd["total_cn"], 1410)

    def test_fork_3a_skeleton_natural_armor(self) -> None:
        s = RefereeSession("t5-skel-1", party_spec=_t5_party(), module_spec=_t5_module())
        skel = s.ruleset.monster("skeleton")
        self.assertFalse(skel["worn_armor"])
        self.assertEqual(skel["armor_type"], "no_armor")
        self.assertEqual(skel["ac"], 7)
        for wep in ("sword", "mace", "dagger"):
            self.assertEqual(s.ruleset.weapon_vs_armor(wep, skel["armor_type"], worn_armor=skel["worn_armor"])["modifier"], 0)

    def test_p1_1_and_fork_1a_targeted_traps_and_player_view_masking(self) -> None:
        s = RefereeSession("t5-trap-1", party_spec=_t5_party(), module_spec=_t5_module())
        s.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})

        # Untried locked exit A1_E must show 'closed' in player_view and public_label masks secret 'Gatehouse Entry'
        pv0 = s.player_view()
        self.assertEqual(pv0["current_room"]["label"], "Flagstone Entry")
        ex_e = next(e for e in pv0["current_room"]["visible_exits"] if e["exit_id"] == "A1_E")
        self.assertEqual(ex_e["door_state"], "closed")

        # Give pc_1 key and unlock A1_E -> enter A3
        s.party.actors["pc_1"].items.append("iron_key")
        s.dispatch("u1", "unlock_door", {"exit_id": "A1_E"})
        s.dispatch("m1", "move_to", {"exit_id": "A1_E"})
        pv_a3 = s.player_view()
        self.assertEqual(pv_a3["current_room"]["label"], "Vaulted Chamber")
        self.assertNotIn("disarm_trap", pv_a3["legal_actions"])
        self.assertEqual(pv_a3["current_room"]["unclaimed_treasure"], {"present": True, "sealed_container": True})

        # Examining iron_chest discovers trap -> legal_actions exposes disarm_trap
        s.dispatch("ex1", "examine", {"feature_id": "iron_chest"})
        self.assertIn("disarm_trap", s.player_view()["legal_actions"])

        # Force disarm failure (roll=6) & save failure (roll=1) -> must target specified actor_id 'jeffin', never rear 'gyson'
        with patch("osr_referee.dice.DiceStream.randint", side_effect=[6, 1, 2]):
            dis = s.dispatch("d1", "disarm_trap", {"actor_id": "jeffin"})
        self.assertTrue(dis["ok"])
        self.assertFalse(dis["disarmed"])
        self.assertEqual(dis["actor_id"], "jeffin")
        self.assertEqual(dis["triggered"]["victim_id"], "jeffin")
        self.assertFalse(s.party.actors["jeffin"].is_alive)
        self.assertTrue(s.party.actors["gyson"].is_alive)
        self.assertIn("turn", dis)
        self.assertEqual(dis["turn"]["turns_elapsed"], 1)

        # Clean unpatched session verifies deterministic ledger replay through disarm_trap + turn
        s_clean = RefereeSession("t5-trap-clean", party_spec=_t5_party(), module_spec=_t5_module())
        s_clean.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})
        s_clean.dispatch("m1", "move_to", {"exit_id": "A1_N"})
        s_clean.dispatch("sr1", "search_room", {"actor_id": "pc_1"})
        replayed, _ = replay_from_ledger(s_clean.ledger.to_jsonl(), module_spec=_t5_module())
        self.assertEqual(replayed.ledger.tail_hash(), s_clean.ledger.tail_hash())

    def test_p1_1_take_treasure_trap_targets_carrier_and_leaves_unclaimed(self) -> None:
        s = RefereeSession("t5-trap-2", party_spec=_t5_party(), module_spec=_t5_module())
        s.party.actors["pc_1"].items.append("iron_key")
        s.dispatch("e1", "enter_dungeon", {})
        s.dispatch("u1", "unlock_door", {"exit_id": "A1_E"})
        s.dispatch("m1", "move_to", {"exit_id": "A1_E"})
        with patch("osr_referee.dice.DiceStream.randint", side_effect=[1]):  # fail save vs 12 dmg
            tak = s.dispatch("tk1", "take_treasure", {"carrier_id": "jeffin"})
        self.assertTrue(tak["ok"])
        self.assertFalse(tak["taken"])
        self.assertEqual(tak["reason"], "carrier_killed_by_trap")
        self.assertEqual(tak["trap_outcome"]["victim_id"], "jeffin")
        self.assertFalse(s.party.actors["jeffin"].is_alive)
        self.assertIsNotNone(s.player_view()["current_room"]["unclaimed_treasure"])

    def test_p1_3_and_p1_6_dead_light_carrier_loot_fallen_and_move_away(self) -> None:
        s = RefereeSession("t5-light-1", party_spec=_t5_party(), module_spec=_t5_module())
        s.party.actors["pc_1"].oil_flasks = 0
        s.party.actors["pc_1"].has_lantern = False
        s.party.actors["pc_1"].torches = 0
        # Put light carrier directly on Gyson (the only member with oil & lantern)
        s.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})
        self.assertEqual(s.turns.light_carrier_id, "gyson")
        self.assertEqual(s.turns.light_turns_remaining, 24)
        oil_before = s.party.actors["gyson"].oil_flasks

        # Gyson falls in A1: lantern stays lit on the ground at A1 with 24 turns intact
        s.party.actors["gyson"].apply_damage(99)
        pv = s.player_view()
        self.assertEqual(pv["light_source"], "lantern")
        self.assertEqual(pv["light_turns_remaining"], 24)
        self.assertEqual(pv["light_dropped_node_id"], "A1")
        self.assertFalse(pv["in_darkness"])

        # Looting Gyson transfers remaining lantern turns cleanly WITHOUT wasting extra oil, and clears corpse weapon
        lf = s.dispatch("lf1", "loot_fallen", {"from_actor_id": "gyson", "to_actor_id": "pc_1"})
        self.assertTrue(lf["ok"])
        self.assertEqual(lf["recovered"]["light_carrier_updated_to"], "pc_1")
        self.assertEqual(s.turns.light_carrier_id, "pc_1")
        self.assertEqual(s.turns.light_turns_remaining, 23)
        self.assertEqual(s.party.actors["pc_1"].oil_flasks, oil_before)
        self.assertIsNone(s.party.actors["gyson"].weapon_id)
        self.assertFalse(s.party.actors["gyson"].weapon_broken)

        # Fresh session: if party moves away without recovering dropped lantern, it extinguishes cleanly
        s2 = RefereeSession("t5-light-2", party_spec=_t5_party(), module_spec=_t5_module())
        s2.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})
        s2.party.actors["pc_1"].apply_damage(99)
        self.assertEqual(s2.player_view()["light_dropped_node_id"], "A1")
        s2.dispatch("m1", "move_to", {"exit_id": "A1_N"})
        self.assertTrue(s2.player_view()["in_darkness"])

    def test_p1_2_dry_run_never_rolls_or_leaks_and_validates_strictly(self) -> None:
        s = RefereeSession("t5-dry-1", party_spec=_t5_party(), module_spec=_t5_module())
        s.dispatch("e1", "enter_dungeon", {})
        s.dispatch("m1", "move_to", {"exit_id": "A1_N"})
        snap_before = s.rng.snapshot()
        clues_before = set(s.discovered_clues)

        # party_turn --dry-run must NOT advance RNG or leak search_roll / found clues
        dry_pt = s.preview_dispatch(
            "party_turn",
            {
                "declarations": [
                    {"actor_id": "pc_1", "task": "examine", "feature_id": "loose_stone"},
                    {"actor_id": "jeffin", "task": "search_room"},
                ]
            },
        )
        self.assertTrue(dry_pt["ok"])
        self.assertEqual(dry_pt["estimated_turns"], 1)
        self.assertNotIn("search_roll", json.dumps(dry_pt))
        self.assertNotIn("iron_key", json.dumps(dry_pt))
        self.assertEqual(s.rng.snapshot(), snap_before)
        self.assertEqual(s.discovered_clues, clues_before)

        # adjudicate --dry-run rejects malformed on_success (list instead of dict) or unknown effect keys
        bad_adj = s.preview_dispatch(
            "adjudicate",
            {"ruling": "Test", "reason": "Test", "on_success": ["advance_turns"]},
        )
        self.assertFalse(bad_adj["ok"])
        bad_eff = s.preview_dispatch(
            "adjudicate",
            {"ruling": "Test", "reason": "Test", "on_failure": {"unknown_effect": 1}},
        )
        self.assertFalse(bad_eff["ok"])

        # Valid adjudicate --dry-run leaves RNG untouched
        good_adj = s.preview_dispatch(
            "adjudicate",
            {"ruling": "Test", "reason": "Test", "resolution": {"kind": "d6", "target_max": 3}, "on_success": {"advance_turns": 1}},
        )
        self.assertTrue(good_adj["ok"])
        self.assertEqual(s.rng.snapshot(), snap_before)

    def test_p1_4_simultaneous_tied_initiative_resolves_mutual_blows(self) -> None:
        s = RefereeSession("t5-sim-11", party_spec=_t5_party(), module_spec=_t5_module())
        s.dispatch("e1", "enter_dungeon", {})
        mon = MonsterInstance(
            "m_sim_1", "goblin", "Goblin", 1, 1, 6, "leather", True, 1, -1, 1, "1d6", 7, False, "chaos",
            {"class": "fighting_man", "level": 1}, 50, "goblin", weapon_id="sword",
        )
        s.encounter = Encounter("E_SIM", "A1", 1, 1, [mon], "hostile", 3, False, False, False, 0, initial_count=1, engaged=True)
        cr = s.dispatch(
            "cr1",
            "combat_round",
            {
                "intents": [
                    {"actor_id": "pc_1", "action": "melee"},
                    {"actor_id": "jeffin", "action": "wait"},
                    {"actor_id": "gyson", "action": "wait"},
                ]
            },
        )
        self.assertTrue(cr["ok"])
        self.assertTrue(cr["initiative"]["simultaneous"])
        self.assertFalse(cr["party_actions"][0]["attacks"][0]["target_alive"])
        self.assertEqual(len(cr["monster_actions"]), 1)
        self.assertFalse(cr["monster_actions"][0].get("skipped", False))
        self.assertIn("roll", cr["monster_actions"][0])

    def test_p1_5_p2_1_channels_markdown_audit_and_combat_pickup_adjudicate(self) -> None:
        s = RefereeSession("t5-ergo-1", party_spec=_t5_party(), module_spec=_t5_module())
        s.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})
        before = s.player_view()
        fd = s.dispatch("fd1", "force_door", {"exit_id": "A1_N"})
        after = s.player_view()
        ch_fd = format_dispatch_channels("force_door", fd, before, after)
        self.assertIn("force_door", ch_fd["observed"])
        self.assertNotIn("roll", ch_fd["observed"])
        self.assertIn("force_door", ch_fd["referee_mechanics"])

        # Move to A4 (skeleton encounter) and test visible_weapons, adjudicate prone + mod, and combat pickup
        s.dispatch("m1", "move_to", {"exit_id": "A1_N"})
        bv = s.player_view()
        m2 = s.dispatch("m2", "move_to", {"exit_id": "A2_N"})
        av = s.player_view()
        ch_m2 = format_dispatch_channels("move_to", m2, bv, av)
        self.assertIsNotNone(ch_m2["observed"]["encounter"]["visible_weapons"])
        self.assertIn("sword", ch_m2["observed"]["encounter"]["visible_weapons"])

        # Adjudicate: trip skeleton prone (2 rounds), advance 1 combat minute, and log public note
        tid = av["active_encounter"]["monsters"][0]["id"]
        adj = s.dispatch(
            "adj1",
            "adjudicate",
            {
                "ruling": "Sweep legs with 10ft pole",
                "reason": "Tactical trip",
                "on_success": {
                    "set_monster_prone": {"target_id": tid, "rounds": 2},
                    "set_next_attack_mod": {"actor_id": "pc_1", "mod": 2},
                    "advance_combat_round": True,
                    "record_note": {"scope": "session", "visibility": "public", "text": "Skeleton tripped to the flagstones."},
                },
            },
        )
        self.assertTrue(adj["ok"])
        self.assertEqual(adj["applied_effects"]["monster_prone"]["rounds"], 2)

        # Simulate Gyson dead and Arnax's weapon broken, then recover Gyson's dagger mid-combat via pickup!
        s.party.actors["gyson"].apply_damage(99)
        s.party.actors["pc_1"].weapon_broken = True
        s.party.actors["pc_1"].prepared_spells = []
        s.party.actors["gyson"].prepared_spells = ["sleep"]
        b_c = s.player_view()
        cr = s.dispatch(
            "cr_pk",
            "combat_round",
            {
                "intents": [
                    {"actor_id": "pc_1", "action": "pickup", "from_actor_id": "gyson", "item_id": "dagger"},
                    {"actor_id": "jeffin", "action": "melee"},
                ]
            },
        )
        a_c = s.player_view()
        self.assertTrue(cr["ok"])
        pk = cr["party_actions"][0]
        self.assertTrue(pk["picked_up"])
        self.assertTrue(pk["equipped"])
        self.assertEqual(s.party.actors["pc_1"].weapon_id, "dagger")
        ch_c = format_dispatch_channels("combat_round", cr, b_c, a_c)
        self.assertIn("combat", ch_c["observed"])
        self.assertEqual(ch_c["observed"]["combat"]["party_actions"][0]["action"], "pickup")

        # Summary markdown must keep 10 table columns cleanly (no '| spells:') and omit spells on dead Gyson
        md = render_summary_markdown(build_session_summary(s, scope="player"))
        party_rows = [ln for ln in md.splitlines() if ln.startswith("| `")]
        self.assertEqual(len(party_rows), 3)
        for row in party_rows:
            self.assertEqual(row.count("|"), 11)
        gyson_row = [r for r in party_rows if "`gyson`" in r][0]
        self.assertNotIn("sleep", gyson_row)

        # Audit notes_count matches adjudicated note
        aud = audit_session(s.ledger, s.deck)
        self.assertTrue(aud["audit_passed"])
        self.assertEqual(aud["notes_count"], 1)

    def test_fork_4a_labeled_ascii_svg_maps_and_cli_flags(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            camp = Path(tmp) / "camp_t5"
            camp.mkdir(parents=True, exist_ok=True)
            mod_path = camp / "mod.json"
            mod_path.write_text(json.dumps(_t5_module()), encoding="utf-8")
            party_path = camp / "party.json"
            party_path.write_text(json.dumps(_t5_party()), encoding="utf-8")

            env = dict(os.environ)
            env["PYTHONPATH"] = str(repo_root)
            env["OSR_CAMPAIGN"] = str(camp)
            env["OSR_MODULE"] = str(mod_path)

            subprocess.run([sys.executable, "-m", "osr_referee", "init", "--seed", "cli-t5"], env=env, check=True, capture_output=True)
            out_ed = json.loads(
                subprocess.run(
                    [
                        sys.executable, "-m", "osr_referee", "dispatch",
                        "--command-id", "c1", "--action", "enter_dungeon", "--concise", "--view", "--referee-view",
                    ],
                    env=env, check=True, capture_output=True, text=True,
                ).stdout
            )
            self.assertIn("referee_view", out_ed)
            self.assertIn("player_view", out_ed)
            self.assertEqual(out_ed["referee_view"]["current_node_label"], "Gatehouse Entry")
            self.assertEqual(out_ed["player_view"]["current_room"]["label"], "Flagstone Entry")

            subprocess.run(
                [sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "c2", "--action", "move_to", "--params", '{"exit_id":"A1_N"}'],
                env=env, check=True, capture_output=True,
            )

            ascii_out = subprocess.run(
                [sys.executable, "-m", "osr_referee", "map", "--format", "ascii"],
                env=env, check=True, capture_output=True, text=True,
            ).stdout
            self.assertIn("[*]", ascii_out)
            self.assertIn("A2", ascii_out)
            self.assertIn("A1", ascii_out)
            self.assertIn("Damp Corridor", ascii_out)
            # Unvisited rooms must never appear in fog-of-war map!
            self.assertNotIn("A3", ascii_out)
            self.assertNotIn("A4", ascii_out)
            self.assertNotIn("Hidden Treasury", ascii_out)

            svg_file = camp / "explored.svg"
            svg_meta = json.loads(
                subprocess.run(
                    [sys.executable, "-m", "osr_referee", "map", "--format", "svg", "--out", str(svg_file)],
                    env=env, check=True, capture_output=True, text=True,
                ).stdout
            )
            self.assertEqual(svg_meta["format"], "svg")
            self.assertEqual(svg_meta["visited_nodes"], 2)
            svg_txt = svg_file.read_text(encoding="utf-8")
            self.assertIn("<svg", svg_txt)
            self.assertIn("Flagstone Entry", svg_txt)
            self.assertNotIn("Hidden Treasury", svg_txt)

        # Direct function check
        s = RefereeSession("t5-map-fn", party_spec=_t5_party(), module_spec=_t5_module())
        self.assertIn("[*]", render_ascii_map(s.dungeon))
        self.assertIn("</svg>", render_svg_map(s.dungeon))


if __name__ == "__main__":
    unittest.main()
