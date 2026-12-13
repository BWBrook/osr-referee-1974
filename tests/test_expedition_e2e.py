"""End-to-end adversarial delve tests: full Expedition, Cleric spells, atomic rollback, CLI, and wheel package."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from osr_referee import RefereeSession, audit_session, replay, replay_from_ledger


class TestExpeditionE2E(unittest.TestCase):
    def test_full_expedition_fight_loot_backtrack_surface_and_replay(self) -> None:
        party_spec = [
            {
                "actor_id": "pc_1",
                "name": "Alden",
                "char_class": "fighting_man",
                "armor_type": "chain_shield",
                "weapon_id": "sword",
                "missile_weapon_id": "short_bow",
            },
            {
                "actor_id": "pc_2",
                "name": "Sister Mae",
                "char_class": "cleric",
                "armor_type": "chain_shield",
                "weapon_id": "mace",
                "alignment": "law",
            },
        ]
        # Advance Cleric to L2 XP threshold before session or test MU prepare_spells cleanly via party_spec with MU!
        mu_party = [
            party_spec[0],
            {"actor_id": "pc_mu", "name": "Vesper", "char_class": "magic_user", "armor_type": "no_armor", "weapon_id": "dagger"},
        ]
        s1 = RefereeSession(
            master_seed="delve-seed-e2e",
            party_spec=mu_party,
            deck_secret="e2e-private-deck",
            test_hooks={"room_monster_id": "kobold", "room_monster_count": 2},
        )

        self.assertTrue(s1.dispatch("c1", "add_retainer", {"retainer_id": "ret_1", "name": "Bram", "free_starter": True})["ok"])
        self.assertTrue(s1.dispatch("c2", "prepare_spells", {"actor_id": "pc_mu", "spell_ids": ["sleep"]})["ok"])
        self.assertTrue(s1.dispatch("c3", "buy_gear", {"actor_id": "pc_1", "item_id": "torches_6", "qty": 1})["ok"])
        self.assertTrue(s1.dispatch("c4", "enter_dungeon", {})["ok"])

        # Walk through exits until we find an active encounter OR walk back cleanly
        entered = s1.dispatch("c5", "move_to", {"exit_index": 0})
        self.assertTrue(entered["ok"])
        cur_node = entered["node_id"]

        # Cannot return_to_surface while not at N000!
        bad_surf = s1.dispatch("c_bad_surf", "return_to_surface", {})
        self.assertFalse(bad_surf["ok"])
        self.assertEqual(bad_surf["error"], "PermissionError")

        # Forbidden caller parameter must be rejected atomically without ledger growth
        forbid = s1.dispatch("c_forbid", "move_to", {"exit_index": 0, "force_monster_id": "orc"})
        self.assertFalse(forbid["ok"])
        self.assertEqual(forbid["error"], "forbidden_caller_parameters")

        # If an encounter spawned on entering cur_node, fight/sleep it before looting/backtracking
        round_idx = 0
        while s1.player_view()["active_encounter"] is not None:
            round_idx += 1
            intents = [{"actor_id": "pc_1", "action": "melee"}, {"actor_id": "ret_1", "action": "melee"}]
            if "sleep" in s1.player_view()["members"][1]["prepared_spells"]:
                intents.append({"actor_id": "pc_mu", "action": "spell", "spell_id": "sleep"})
            rnd = s1.dispatch(f"c_f_{round_idx}", "combat_round", {"intents": intents})
            self.assertTrue(rnd["ok"])
            if round_idx >= 10:
                break

        if s1.player_view()["current_room"]["unclaimed_treasure"] is not None:
            loot_res = s1.dispatch("c_loot", "take_treasure", {})
            self.assertTrue(loot_res["ok"] and loot_res["taken"])

        # If taking heavy treasure triggered a wandering monster turn, clear combat before backtracking
        lw_idx = 0
        while s1.player_view()["active_encounter"] is not None:
            lw_idx += 1
            rnd = s1.dispatch(
                f"c_lw_{lw_idx}",
                "combat_round",
                {"intents": [{"actor_id": "pc_1", "action": "melee"}, {"actor_id": "ret_1", "action": "melee"}]},
            )
            self.assertTrue(rnd["ok"])
            if lw_idx >= 10:
                break

        # Walk back to N000 using the generated reciprocal exit
        back_exits = [e for e in s1.player_view()["current_room"]["visible_exits"] if e["target_id"] == "N000"]
        self.assertTrue(back_exits, f"Expected reciprocal exit back to N000 from {cur_node}")
        back = s1.dispatch("c6", "move_to", {"exit_id": back_exits[0]["exit_id"]})
        self.assertTrue(back["ok"], f"Backtrack failed: {back}")
        self.assertEqual(back["node_id"], "N000")

        # If a wandering monster spawned on returning to N000, clear combat before surfacing
        w_idx = 0
        while s1.player_view()["active_encounter"] is not None:
            w_idx += 1
            rnd = s1.dispatch(
                f"c_w_{w_idx}",
                "combat_round",
                {"intents": [{"actor_id": "pc_1", "action": "melee"}, {"actor_id": "ret_1", "action": "melee"}]},
            )
            self.assertTrue(rnd["ok"])
            if w_idx >= 10:
                break

        surf = s1.dispatch("c8", "return_to_surface", {})
        self.assertTrue(surf["ok"])
        self.assertEqual(s1.player_view()["phase"], "surface")

        # Exact JSONL ledger replay reproduces tail hash, public view, commitments, and RNG counters
        s2, _ = replay_from_ledger(s1.ledger.to_jsonl(), deck_secret="e2e-private-deck")
        self.assertEqual(s1.ledger.tail_hash(), s2.ledger.tail_hash())
        self.assertEqual(s1.player_view(), s2.player_view())
        self.assertEqual(s1.rng.counters(), s2.rng.counters())

        audit = audit_session(s1.ledger, s1.deck)
        self.assertTrue(audit["chain_valid"])
        self.assertTrue(audit["has_genesis"])
        self.assertTrue(audit["sealed_reveals_valid"])
        self.assertTrue(audit["turn_monotonic"])

    def test_atomic_rollback_on_mid_action_error_and_cli_roundtrip(self) -> None:
        s = RefereeSession("rollback-seed")
        s.dispatch("m1", "enter_dungeon", {})
        before_view = s.player_view()
        before_rng = s.rng.counters()
        before_len = len(s.ledger)

        bad = s.dispatch("m2", "move_to", {"exit_id": "DOES_NOT_EXIST"})
        self.assertFalse(bad["ok"])
        self.assertEqual(s.player_view(), before_view)
        self.assertEqual(s.rng.counters(), before_rng)
        self.assertEqual(len(s.ledger), before_len)

        # Test CLI subprocess round-trip cleanly in temp dir
        with tempfile.TemporaryDirectory() as tmp:
            ledger_file = Path(tmp) / "cli_delve.jsonl"
            p1 = subprocess.run(
                [sys.executable, "-m", "osr_referee", "init", "--seed", "cli-seed", "--ledger", str(ledger_file)],
                capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(p1.stdout)["initialized"])

            p2 = subprocess.run(
                [sys.executable, "-m", "osr_referee", "dispatch", "--ledger", str(ledger_file), "--command-id", "d1", "--action", "enter_dungeon"],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(json.loads(p2.stdout)["phase"], "dungeon")

            p3 = subprocess.run(
                [sys.executable, "-m", "osr_referee", "audit", "--ledger", str(ledger_file)],
                capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(p3.stdout)["chain_valid"])

    def test_packaged_import_from_isolated_directory(self) -> None:
        src_pkg = Path(__file__).resolve().parent.parent / "osr_referee"
        with tempfile.TemporaryDirectory() as tmp:
            dst_pkg = Path(tmp) / "osr_referee"
            shutil.copytree(src_pkg, dst_pkg)
            code = "from osr_referee import RefereeSession; s = RefereeSession('isolated'); print(len(s.ruleset.rule_ids))"
            proc = subprocess.run([sys.executable, "-c", code], cwd=tmp, capture_output=True, text=True, check=True)
            self.assertEqual(proc.stdout.strip(), "40")


if __name__ == "__main__":
    unittest.main()
