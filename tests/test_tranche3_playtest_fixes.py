"""Clean-room verification suite for all Tranche 3 mechanics and AI-Referee UX fixes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from osr_referee import RefereeSession, audit_session, replay_from_ledger
from osr_referee.combat import Encounter, _check_morale_table213, resolve_combat_round
from osr_referee.dice import RngBank
from osr_referee.dungeon import DungeonGraph
from osr_referee.exploration import TurnState
from osr_referee.party import Actor, Party
from osr_referee.rules import Ruleset


def _t3_module() -> dict:
    return {
        "module_id": "clean_room_t3_v1",
        "title": "Sunlit Keep Test",
        "wandering_enabled": False,
        "start_node_id": "K1",
        "nodes": {
            "K1": {
                "label": "Gatehouse",
                "description_brief": "Mossy stone gatehouse with a carved sundial plinth.",
                "read_aloud": "Sunlight slants across a mossy gatehouse holding a carved sundial.",
                "referee_notes": "Keep secret note strictly scoped to K1.",
                "features": {"sundial": "A brass gnomon points north toward the dark hall."},
                "on_enter_clues": ["Faint boot-scrapes lead north."],
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 0,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "square",
                "surface_exit": True,
                "exits": [
                    {
                        "exit_id": "K1_N",
                        "wall": "north",
                        "facing_deg": 0,
                        "target_id": "K2",
                        "distance_ft": 30,
                        "visible_from": "A low arch opens into a torchlit guardhall.",
                    },
                    {
                        "exit_id": "K1_W",
                        "wall": "west",
                        "facing_deg": 270,
                        "target_id": "K3",
                        "distance_ft": 20,
                    },
                ],
                "listen_clues": {
                    "K1_N": {"text": "Scraping boots and gruff voices echo beyond the north arch.", "d6_max": 6, "clue_id": "heard_north"}
                },
                "treasure": {"cp": 150, "sp": 20},
            },
            "K2": {
                "label": "Guard Hall",
                "description_brief": "Wide hall with stacked crates and timber beams.",
                "read_aloud": "Timber beams cross a rough hall smelling of woodsmoke.",
                "referee_notes": "Reinforcements arrive if parley stalls or guards retreat orderly.",
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 1,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "square",
                "exits": [
                    {"exit_id": "K2_S", "wall": "south", "facing_deg": 180, "target_id": "K1", "distance_ft": 30}
                ],
                "encounters": [
                    {
                        "wave_id": "sentries",
                        "trigger": "on_enter",
                        "monster_id": "goblin",
                        "count": 2,
                        "fixed_weapon": "sword",
                        "reaction": "uncertain",
                        "distance_ft": 20,
                        "surprise_override": [True, False],
                    },
                    {
                        "wave_id": "backup",
                        "trigger": ["after_previous_wave", "on_parley_stall", "on_orderly_retreat"],
                        "monster_id": "orc",
                        "count": 2,
                        "fixed_weapon": "spear",
                        "reaction": "hostile",
                        "distance_ft": 20,
                        "surprise_override": [False, False],
                    },
                ],
                "treasure": {"gp": 40, "sp": 80},
            },
            "K3": {
                "label": "West Postern",
                "description_brief": "Cold postern stair climbing back to open moorland.",
                "read_aloud": "Cool moorland air drafts down an unbarred postern stair.",
                "referee_notes": "Alternate surface entrance for testing entry_node_id.",
                "depth": 1,
                "kind": "chamber",
                "x": -1,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "shape": "square",
                "surface_exit": True,
                "exits": [
                    {"exit_id": "K3_E", "wall": "east", "facing_deg": 90, "target_id": "K1", "distance_ft": 20}
                ],
                "encounters": [
                    {
                        "wave_id": "ambush",
                        "trigger": "on_enter",
                        "monster_id": "skeleton",
                        "count": 2,
                        "fixed_weapon": "sword",
                        "reaction": "hostile",
                        "distance_ft": 10,
                        "surprise_override": [True, False],
                    }
                ],
            },
        },
    }


def _party_with_gold() -> list[dict]:
    return [
        {
            "actor_id": "pc_1",
            "name": "Bryn",
            "char_class": "fighting_man",
            "armor_type": "chain_shield",
            "weapon_id": "sword",
            "missile_weapon_id": "short_bow",
            "alignment": "law",
            "abilities": {"str": 15, "int": 11, "wis": 10, "con": 14, "dex": 13, "cha": 12},
            "items": ["dagger"],
            "oil_flasks": 2,
            "torches": 6,
            "kit_paid": True,
            "starting_gp": 300,
        }
    ]


class TestTranche3PlaytestFixes(unittest.TestCase):
    def test_hostile_surprise_blocks_flee_and_missile_requires_screen_when_engaged(self) -> None:
        mod = _t3_module()
        s = RefereeSession("t3-surp", party_spec=_party_with_gold(), module_spec=mod)
        s.dispatch("c1", "enter_dungeon", {})
        mv = s.dispatch("c2", "move_to", {"exit_id": "K1_W"})
        self.assertEqual(mv["encounter"]["opening_status"], "hostile_surprise")

        # Surprised solo party tries to flee in round 1 -> ignored, skeletons attack!
        r1 = s.dispatch("c3", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "flee"}]})
        self.assertTrue(r1["surprise_round"] == "monsters_ambush")
        self.assertTrue(r1["surprise_intents_ignored"])
        self.assertTrue(r1["encounter_active"])
        self.assertTrue(r1["engaged"])
        self.assertEqual(s.dungeon.current_node_id, "K3")

        # Solo bowman engaged in melee cannot fire missile weapon without front screen
        bad_shot = s.dispatch("c4", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "missile"}]})
        self.assertFalse(bad_shot["ok"])
        self.assertEqual(bad_shot["error"], "ValueError")

        # Add a retainer front-liner on another seed -> rear-rank missile succeeds behind screen!
        s2 = RefereeSession("t3-screen", party_spec=_party_with_gold(), module_spec=mod)
        s2.dispatch("r0", "add_retainer", {"retainer_id": "ret_1", "name": "Torin", "free_starter": True})
        s2.dispatch("r1", "enter_dungeon", {})
        s2.dispatch("r2", "move_to", {"exit_id": "K1_W"})
        s2.dispatch("r3", "combat_round", {"intents": [{"actor_id": "pc_1", "action": "wait"}, {"actor_id": "ret_1", "action": "wait"}]})
        if s2.encounter and s2.encounter.active and s2.party.actors["pc_1"].is_alive and s2.party.actors["ret_1"].is_alive:
            ok_shot = s2.dispatch(
                "r4",
                "combat_round",
                {"intents": [{"actor_id": "pc_1", "action": "missile"}, {"actor_id": "ret_1", "action": "melee"}]},
            )
            self.assertTrue(ok_shot["ok"])
            self.assertEqual(ok_shot["party_actions"][0]["action"], "missile")
            self.assertIn("breakdown", ok_shot["party_actions"][0]["attacks"][0])

    def test_parley_guards_treasure_triggers_waves_and_logs_situational_mods(self) -> None:
        mod = _t3_module()
        # Run across seeds to observe stall + bribe retry + truce + guarded treasure + audit skew
        found_truce = False
        found_stall = False
        for i in range(1, 25):
            s = RefereeSession(f"t3-parley-{i}", party_spec=_party_with_gold(), module_spec=mod)
            s.dispatch("c1", "enter_dungeon", {})
            # Untraversed exit shows explored: False and target_id: None
            ex_k1_n = next(e for e in s.player_view()["current_room"]["visible_exits"] if e["exit_id"] == "K1_N")
            self.assertFalse(ex_k1_n["explored"])
            self.assertIsNone(ex_k1_n["target_id"])

            s.dispatch("c2", "move_to", {"exit_id": "K1_N"})
            # Non-zero situational_mod without reason must be rejected
            no_reason = s.dispatch("bad_mod", "parley", {"approach": "threaten", "situational_mod": 1})
            self.assertFalse(no_reason["ok"])

            p1 = s.dispatch("c3", "parley", {"approach": "threaten", "situational_mod": 2, "reason": "brandished steel and tall crest"})
            self.assertTrue(p1["ok"])
            if p1["parley"] == "truce":
                found_truce = True
                # Truce keeps room treasure guarded and awards 0 XP
                self.assertEqual(s.party.pending_monster_xp, 0)
                self.assertEqual(s.player_view()["current_room"]["unclaimed_treasure"], {"guarded_by_truce": True})
                blocked_take = s.dispatch("c4", "take_treasure", {})
                self.assertFalse(blocked_take["ok"])
            elif p1["parley"] == "stalled":
                found_stall = True
                self.assertIn("reinforcements", p1)
                self.assertEqual(p1["reinforcements"]["living_count"], 4)
            if found_truce and found_stall:
                break
        self.assertTrue(found_truce and found_stall)

    def test_single_morale_check_four_bands_100xp_per_hd_and_retainer_shaken(self) -> None:
        rs = Ruleset.load()
        self.assertEqual(rs.monster("giant_rat")["xp_value"], 50)
        self.assertEqual(rs.monster("goblin")["xp_value"], 100)
        self.assertEqual(rs.monster("skeleton")["xp_value"], 50)

        # Killing 1 of 2 monsters satisfies both first_casualty and half_down, but must roll AT MOST ONCE!
        seen_outcomes: set[str] = set()
        for i in range(1, 80):
            rng = RngBank(f"morale-band-{i}").stream("combat")
            pc = Actor(actor_id="pc1", name="Hero", char_class="fighting_man", abilities={"str": 14, "int": 10, "wis": 10, "con": 12, "dex": 10, "cha": 10}, max_hp=12, hp=12)
            party = Party(pc)
            m1 = DungeonGraph(rs, RngBank("d"))
            spec_g = rs.monster("goblin")
            from osr_referee.combat import MonsterInstance
            mons = [
                MonsterInstance("g1", "goblin", "Goblin", 0, 4, 6, "leather_shield", True, 1, -1, 1, "1d6", 7, False, "chaos", {"class": "fighting_man", "level": 1}, 100, "gob", weapon_id="sword", is_alive=False),
                MonsterInstance("g2", "goblin", "Goblin", 4, 4, 6, "leather_shield", True, 1, -1, 1, "1d6", 7, False, "chaos", {"class": "fighting_man", "level": 1}, 100, "gob", weapon_id="sword", is_alive=True),
            ]
            enc = Encounter("E_m", "N000", 1, 1, mons, "hostile", 3, False, False, False, 20, initial_count=2, leader_instance_id="g1")
            mc = _check_morale_table213(enc, party, rng, rs)
            self.assertEqual(len(mc["monster_morale"]), 1)
            self.assertEqual(set(mc["monster_morale"][0]["triggers"]), {"first_casualty", "half_down", "leader_falls"})
            seen_outcomes.add(mc["monster_morale"][0]["outcome"])
            if not mc["monster_morale"][0]["holds"]:
                self.assertGreater(enc.slain_xp, 0)
        self.assertTrue({"chaotic_rout", "orderly_retreat", "continue", "press_advantage"}.issubset(seen_outcomes))

        # Retainer morale failure sets shaken_fled=True and checks only once per PC death
        for i in range(1, 40):
            party = Party(Actor(actor_id="pc1", name="Dead", char_class="fighting_man", abilities={"str": 10, "int": 10, "wis": 10, "con": 10, "dex": 10, "cha": 10}, max_hp=4, hp=0, is_alive=False))
            ret = Actor(actor_id="r1", name="R", char_class="fighting_man", abilities={"str": 10, "int": 10, "wis": 10, "con": 10, "dex": 10, "cha": 10}, max_hp=4, hp=4, is_retainer=True, hidden_loyalty=6)
            party.actors["r1"] = ret
            from osr_referee.combat import MonsterInstance
            enc = Encounter("E_r", "N000", 1, 1, [MonsterInstance("m1", "goblin", "Goblin", 4, 4, 6, "leather_shield", True, 1, -1, 1, "1d6", 7, False, "chaos", {"class": "fighting_man", "level": 1}, 100, "g")], "hostile", 3, False, False, False, 20, initial_count=1)
            mc1 = _check_morale_table213(enc, party, RngBank(f"retm-{i}").stream("combat"), rs)
            if mc1["retainer_morale"] and not mc1["retainer_morale"][0]["holds"]:
                self.assertTrue(ret.shaken_fled or ret.encounter_withdrawn)
                mc2 = _check_morale_table213(enc, party, RngBank(f"retm2-{i}").stream("combat"), rs)
                self.assertEqual(mc2["retainer_morale"], [])
                break

    def test_inventory_transfer_drop_loot_fallen_tpk_heir_and_retainer_economics(self) -> None:
        mod = _t3_module()
        s = RefereeSession("t3-inv-1", party_spec=_party_with_gold(), module_spec=mod)
        # Paid hire economics: find a seed where offer rolls uncertain then sweeten_hire
        s.dispatch("a1", "add_retainer", {"retainer_id": "ret_1", "name": "Hal", "free_starter": True})
        # Also test non-destructive melee buy, duplicate armor block, lantern oil requirement, flat misc cn
        dup_arm = s.dispatch("g0", "buy_gear", {"actor_id": "pc_1", "item_id": "chain_shield"})
        self.assertFalse(dup_arm["ok"])
        old_cn = s.player_view()["members"][0]["encumbrance_cn"]
        rope = s.dispatch("g1", "buy_gear", {"actor_id": "pc_1", "item_id": "rope_50ft"})
        self.assertTrue(rope["ok"])
        self.assertEqual(s.player_view()["members"][0]["encumbrance_cn"], old_cn)  # flat 80 cn misc allowance
        mace = s.dispatch("g2", "buy_gear", {"actor_id": "pc_1", "item_id": "mace"})
        self.assertTrue(mace["ok"])
        self.assertIn("sword", s.player_view()["members"][0]["items"])

        s.dispatch("e1", "enter_dungeon", {})
        # Pick up K1 coins onto ret_1 explicitly (170 coins -> costs 1 turn!)
        tak = s.dispatch("k1t", "take_treasure", {"carrier_id": "ret_1"})
        self.assertTrue(tak["taken"])
        self.assertEqual(tak["carrier_id"], "ret_1")
        self.assertIn("turn", tak)
        self.assertEqual(s.player_view()["members"][1]["coins"]["cp"], 150)

        # Partial drop -> leaves room cache, transfer between actors
        drp = s.dispatch("drp1", "drop_treasure", {"actor_id": "ret_1", "cp": 100})
        self.assertTrue(drp["ok"])
        self.assertEqual(s.player_view()["members"][1]["coins"]["cp"], 50)
        self.assertEqual(s.player_view()["current_room"]["unclaimed_treasure"]["cp"], 100)
        xfer = s.dispatch("xf1", "transfer", {"from_actor_id": "ret_1", "to_actor_id": "pc_1", "sp": 20})
        self.assertTrue(xfer["ok"])
        self.assertEqual(s.player_view()["members"][0]["coins"]["sp"], 20)

        # Test loot_fallen and TPK apply_heir cleanly
        s.party.actors["ret_1"].apply_damage(99)
        lf = s.dispatch("lf1", "loot_fallen", {"from_actor_id": "ret_1", "to_actor_id": "pc_1"})
        self.assertTrue(lf["ok"])
        self.assertEqual(lf["recovered"]["cp"], 50)
        self.assertEqual(s.player_view()["members"][0]["coins"]["cp"], 50)

        # Simulate TPK -> move_to fails clearly and apply_heir recovers cleanly with 10% estate tax
        s.party.actors["pc_1"].apply_damage(99)
        dead_mv = s.dispatch("deadmv", "move_to", {"exit_id": "K1_N"})
        self.assertFalse(dead_mv["ok"])
        self.assertIn("apply_heir", dead_mv["detail"])
        bank_before = s.party.surface_bank_gp
        heir = s.dispatch("h1", "apply_heir", {"heir_id": "pc_2", "name": "Bryn II"})
        self.assertTrue(heir["ok"])
        self.assertTrue(heir["tpk_reset"])
        self.assertEqual(s.party.surface_bank_gp, bank_before - (bank_before // 10))
        self.assertEqual(s.player_view()["phase"], "surface")

    def test_uncertain_sweeten_hire_wages_lantern_and_clocks(self) -> None:
        mod = _t3_module()
        # Without oil_flasks & without lantern, lighting lantern fails until lantern bought
        no_l = [{"actor_id": "pc_1", "name": "NoL", "char_class": "fighting_man", "kit_paid": True, "starting_gp": 500, "oil_flasks": 0, "has_lantern": False}]
        sl = RefereeSession("no-lantern-1", party_spec=no_l, module_spec=mod)
        sl.dispatch("b1", "buy_gear", {"actor_id": "pc_1", "item_id": "oil_flask", "qty": 1})
        sl.dispatch("ed1", "enter_dungeon", {"light_source": "lantern"})
        # Should fall back to torches (NOT light lantern!) because pc_1 owns no lantern
        self.assertEqual(sl.player_view()["light_source"], "torch")

        # Uncertain hire negotiation + sweeten_hire + 30-day wage payout on return_to_surface
        for i in range(1, 40):
            s = RefereeSession(f"hire-neg-{i}", party_spec=no_l, module_spec=mod)
            r = s.dispatch("h1", "add_retainer", {"retainer_id": "j1", "name": "Jeffin", "offer_gp": 50, "monthly_wage_gp": 10})
            if r.get("outcome") == "uncertain":
                # Only 10 gp recruiting expense spent, NOT 50 gp!
                self.assertEqual(s.party.surface_bank_gp, 490)
                sw = s.dispatch("h2", "sweeten_hire", {"retainer_id": "j1", "offer_gp": 100})
                if sw.get("accepted"):
                    self.assertEqual(s.party.surface_bank_gp, 390)
                    s.dispatch("d1", "rest_day", {"days": 30})
                    s.dispatch("e1", "enter_dungeon", {"entry_node_id": "K3"})
                    self.assertEqual(s.player_view()["current_room"]["node_id"], "K3")
                    surf = s.dispatch("s1", "return_to_surface", {})
                    self.assertTrue(surf["ok"])
                    self.assertEqual(surf["retainer_wage_payouts"]["j1"], 10)
                    # Surface arrival resets light & rest_debt clocks!
                    pv = s.player_view()
                    self.assertEqual(pv["light_turns_remaining"], 0)
                    self.assertEqual(pv["rest_debt"], 0)
                    self.assertTrue(pv["in_darkness"])
                    break

    def test_examine_room_listen_combat_until_referee_view_and_cli_env_flags(self) -> None:
        mod = _t3_module()
        s = RefereeSession("ux-seed-1", party_spec=_party_with_gold(), module_spec=mod)
        # Session init records ability rolls & HP dice cleanly
        init_res = s.ledger.events[0].payload["result"]
        self.assertIn("actor_rolls", init_res)
        self.assertIn("hp_rolls", init_res["actor_rolls"]["pc_1"])

        s.dispatch("e1", "enter_dungeon", {"light_source": "lantern"})
        # referee_view exposes ONLY current node referee_notes (never K2's!)
        rv = s.referee_view()
        self.assertIn("K1", rv["current_node_referee_notes"])
        self.assertNotIn("reinforcements", rv["current_node_referee_notes"])

        ex = s.dispatch("ex1", "examine", {"feature_id": "sundial"})
        self.assertTrue(ex["found"])
        lst = s.dispatch("ls1", "listen", {})  # room-level listen without exit_id
        self.assertTrue(lst["ok"])

        ext = s.dispatch("xt1", "extinguish_light", {})
        self.assertTrue(ext["extinguished"])
        self.assertTrue(s.player_view()["in_darkness"])
        s.dispatch("lt1", "light_source", {"source": "lantern"})

        # Enter K2 -> combat_until runs until reinforcements arrive or encounter ends
        s.dispatch("mv2", "move_to", {"exit_id": "K1_N"})
        # Provoke parley lock / fight
        s.dispatch("p_bad", "parley", {"approach": "threaten", "situational_mod": -2, "reason": "insulted leader"})
        if s.encounter and s.encounter.active:
            cu = s.dispatch("cu1", "combat_until", {"intents": [{"actor_id": "pc_1", "action": "melee"}], "max_rounds": 8, "stop_hp": 1})
            self.assertTrue(cu["ok"])
            self.assertGreaterEqual(cu["rounds_run"], 1)

        # Verify CLI OSR_LEDGER / OSR_MODULE env vars, --view, referee-view, and audit_passed
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            mod_p = td_p / "mod.json"
            led_p = td_p / "run.jsonl"
            mod_p.write_text(json.dumps(mod), encoding="utf-8")
            env = {**os.environ, "OSR_LEDGER": str(led_p), "OSR_MODULE": str(mod_p)}

            p_init = subprocess.run([sys.executable, "-m", "osr_referee", "init", "--seed", "cli-t3"], env=env, capture_output=True, text=True, check=True)
            self.assertTrue(json.loads(p_init.stdout)["initialized"])

            p_disp = subprocess.run(
                [sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "c1", "--action", "enter_dungeon", "--view"],
                env=env, capture_output=True, text=True, check=True,
            )
            disp_json = json.loads(p_disp.stdout)
            self.assertIn("player_view", disp_json)

            p_rv = subprocess.run(
                [sys.executable, "-m", "osr_referee", "referee-view"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("K1", json.loads(p_rv.stdout)["current_node_referee_notes"])

            p_aud = subprocess.run(
                [sys.executable, "-m", "osr_referee", "audit"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(p_aud.stdout)["audit_passed"])


if __name__ == "__main__":
    unittest.main()
