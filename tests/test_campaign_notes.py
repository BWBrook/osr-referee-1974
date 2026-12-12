"""Tests for canonical campaign notes, surfaced oracle state, sealed deck loading, and summary briefings."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from osr_referee import (
    RefereeSession,
    audit_session,
    build_session_summary,
    load_sealed_deck_file,
    render_summary_markdown,
    replay_from_ledger,
)


def _sample_two_room_module() -> dict:
    return {
        "module_id": "crypt_fixture_v1",
        "title": "Crypt Fixture",
        "start_node_id": "C1",
        "wandering_enabled": False,
        "nodes": {
            "C1": {
                "label": "Entry Hall",
                "description_brief": "Flagstone foyer with an iron sconce.",
                "read_aloud": "Torchlight flickers over damp flagstones.",
                "referee_notes": "Entry hall keeper note.",
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 0,
                "width_ft": 20,
                "height_ft": 20,
                "shape": "square",
                "distance_ft": 20,
                "surface_exit": True,
                "exits": [
                    {"exit_id": "C1_N", "wall": "north", "facing_deg": 0, "target_id": "C2", "distance_ft": 20}
                ],
            },
            "C2": {
                "label": "Hidden Sanctum",
                "description_brief": "Basalt chamber sealed behind heavy stone.",
                "read_aloud": "Cool air drifts from an altar recess.",
                "referee_notes": "SECRET_SANCTUM_MARKER never shown before visit.",
                "depth": 1,
                "kind": "chamber",
                "x": 0,
                "y": 1,
                "width_ft": 30,
                "height_ft": 30,
                "shape": "square",
                "distance_ft": 20,
                "exits": [
                    {"exit_id": "C2_S", "wall": "south", "facing_deg": 180, "target_id": "C1", "distance_ft": 20}
                ],
            },
        },
    }


class CampaignNotesTests(unittest.TestCase):
    def test_record_note_validation_rollback_and_supersedes(self) -> None:
        session = RefereeSession("notes-seed-1", module_spec=_sample_two_room_module())
        self.assertEqual(session.turns.campaign_turns_total, 0)

        # Public note attached to unvisited room fails and rolls back cleanly
        bad_unvisited = session.dispatch(
            "n1",
            "record_note",
            {"scope": "room", "visibility": "public", "node_id": "C2", "text": "Unvisited public leak"},
        )
        self.assertFalse(bad_unvisited["ok"])
        self.assertEqual(bad_unvisited["error"], "PermissionError")
        self.assertEqual(len(session.notes), 0)

        # Empty text or bad scope rolls back without ledger entry
        bad_empty = session.dispatch("n2", "record_note", {"text": "   "})
        self.assertFalse(bad_empty["ok"])
        self.assertEqual(len(session.notes), 0)

        bad_scope = session.dispatch("n3", "record_note", {"scope": "bogus", "text": "Invalid scope"})
        self.assertFalse(bad_scope["ok"])
        self.assertEqual(len(session.notes), 0)

        # Referee enters dungeon and records valid public room note (defaults node_id to current room)
        enter = session.dispatch("n4", "enter_dungeon", {})
        self.assertTrue(enter["ok"])
        r_pub = session.dispatch(
            "n5",
            "record_note",
            {
                "scope": "room",
                "visibility": "public",
                "title": "Sconce Scratch",
                "text": "Chalk tally marks six days of watch.",
                "tags": ["Clue", "clue", "Entry"],
            },
        )
        self.assertTrue(r_pub["ok"])
        note1 = r_pub["note"]
        self.assertEqual(note1["note_id"], "N001")
        self.assertEqual(note1["node_id"], "C1")
        self.assertEqual(note1["tags"], ["clue", "entry"])
        self.assertEqual(session.turns.campaign_turns_total, 0)

        # Supersede N001 with an updated resolved note
        r_sup = session.dispatch(
            "n6",
            "record_note",
            {
                "scope": "room",
                "visibility": "public",
                "status": "resolved",
                "title": "Sconce Decoded",
                "text": "Chalk tally marked guard rotation before collapse.",
                "supersedes": "N001",
            },
        )
        self.assertTrue(r_sup["ok"])
        self.assertEqual(r_sup["note"]["note_id"], "N002")

        pview = session.player_view()
        self.assertIn("record_note", pview["legal_actions"])
        self.assertEqual(len(pview["current_room"]["public_notes"]), 1)
        self.assertEqual(pview["current_room"]["public_notes"][0]["note_id"], "N002")
        self.assertEqual(session.referee_view()["superseded_notes_count"], 1)

    def test_referee_note_isolation_in_player_view_and_summary(self) -> None:
        session = RefereeSession("notes-seed-2", module_spec=_sample_two_room_module())
        session.dispatch("n1", "enter_dungeon", {})
        session.dispatch(
            "n2",
            "record_note",
            {"scope": "faction", "visibility": "referee", "title": "Cult Pact", "text": "SECRET_REFEREE_AGENDA_99"},
        )
        session.dispatch(
            "n3",
            "record_note",
            {"scope": "rumor", "visibility": "public", "title": "Market Talk", "text": "Caravans avoid north road."},
        )

        pview_json = json.dumps(session.player_view())
        self.assertNotIn("SECRET_REFEREE_AGENDA_99", pview_json)
        self.assertIn("Caravans avoid north road.", pview_json)

        psum = build_session_summary(session, scope="player")
        psum_md = render_summary_markdown(psum)
        self.assertNotIn("SECRET_REFEREE_AGENDA_99", json.dumps(psum))
        self.assertNotIn("SECRET_REFEREE_AGENDA_99", psum_md)
        self.assertIn("Caravans avoid north road.", psum_md)

        rsum = build_session_summary(session, scope="referee")
        rsum_md = render_summary_markdown(rsum)
        self.assertIn("SECRET_REFEREE_AGENDA_99", rsum_md)
        self.assertIn("Scope: `faction`", rsum_md)

    def test_referee_view_surfaces_notes_oracle_facts_sparks_and_replays(self) -> None:
        session = RefereeSession("notes-seed-3")
        session.dispatch("c1", "enter_dungeon", {})
        session.dispatch(
            "c2",
            "oracle_yes_no",
            {
                "question": "Does the masonry hold fresh chisel marks?",
                "likelihood": "likely",
                "reason": "Dungeon upper tier remains patrolled",
                "beneficiary": "neutral",
                "fact_key": "door_marks",
            },
        )
        spark_res = session.dispatch("c3", "oracle_spark", {})
        self.assertTrue(spark_res["ok"])
        session.dispatch(
            "c4",
            "record_note",
            {
                "scope": "spark",
                "visibility": "referee",
                "title": "Spark Gloss",
                "text": f"Interpreted '{spark_res['prompt']}' as toll seal.",
            },
        )
        session.dispatch(
            "c5",
            "record_note",
            {"scope": "room", "visibility": "referee", "text": "Current chamber smells of lantern soot."},
        )

        rview = session.referee_view()
        self.assertEqual(len(rview["current_node_notes"]), 1)
        self.assertEqual(len(rview["campaign_notes"]), 1)
        self.assertEqual([f["fact_key"] for f in rview["settled_oracle_facts"]], ["door_marks"])
        self.assertEqual(len(rview["oracle_sparks"]), 1)
        self.assertEqual(rview["oracle_sparks"][0]["prompt"], spark_res["prompt"])

        replayed, _ = replay_from_ledger(session.ledger.to_jsonl())
        self.assertEqual(replayed.ledger.tail_hash(), session.ledger.tail_hash())
        self.assertEqual(replayed.referee_view(), rview)
        self.assertEqual(audit_session(replayed.ledger, replayed.deck)["notes_count"], 2)

    def test_custom_sealed_deck_validation_and_commitment_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            deck_path = Path(tmp) / "sealed_deck.json"
            custom_deck = {
                "deck_id": "custom_vault_deck",
                "deck_secret": "vault-secret-alpha",
                "cards": [
                    {"id": "k1", "kind": "revelation", "title": "HIDDEN_CARD_ALPHA", "payload": {"bonus_gp": 40}},
                    {"id": "k2", "kind": "hazard", "title": "HIDDEN_CARD_BETA", "payload": {"trap": "darts"}},
                ],
            }
            deck_path.write_text(json.dumps(custom_deck), encoding="utf-8")
            loaded = load_sealed_deck_file(deck_path)
            s1 = RefereeSession(
                "deck-seed-1",
                sealed_cards=loaded["cards"],
                sealed_salts=loaded["salts"],
                deck_secret=loaded["deck_secret"],
            )

            # Unrevealed card titles must never leak into player_view, referee_view, or summary
            self.assertNotIn("HIDDEN_CARD_ALPHA", json.dumps(s1.player_view()))
            self.assertNotIn("HIDDEN_CARD_ALPHA", json.dumps(s1.referee_view()))
            self.assertNotIn("HIDDEN_CARD_ALPHA", render_summary_markdown(build_session_summary(s1, scope="referee")))

            # Replay with matching deck succeeds; replay with wrong secret fails loudly
            replayed, _ = replay_from_ledger(
                s1.ledger.to_jsonl(),
                sealed_cards=loaded["cards"],
                sealed_salts=loaded["salts"],
                deck_secret=loaded["deck_secret"],
            )
            self.assertEqual(replayed.ledger.tail_hash(), s1.ledger.tail_hash())

            with self.assertRaises(ValueError):
                replay_from_ledger(
                    s1.ledger.to_jsonl(),
                    sealed_cards=loaded["cards"],
                    sealed_salts=loaded["salts"],
                    deck_secret="wrong-secret",
                )

    def test_blind_module_summary_excludes_unvisited_nodes(self) -> None:
        session = RefereeSession("blind-sum-1", module_spec=_sample_two_room_module())
        session.dispatch("b1", "enter_dungeon", {})

        ref_sum = build_session_summary(session, scope="referee")
        ref_md = render_summary_markdown(ref_sum)
        self.assertEqual([r["node_id"] for r in ref_sum["visited_rooms"]], ["C1"])
        self.assertNotIn("Hidden Sanctum", ref_md)
        self.assertNotIn("SECRET_SANCTUM_MARKER", ref_md)
        self.assertIn("Entry hall keeper note.", ref_md)

    def test_cli_campaign_directory_end_to_end_workflow(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            camp = Path(tmp) / "campaign_alpha"
            camp.mkdir(parents=True, exist_ok=True)
            (camp / "party.json").write_text(
                json.dumps(
                    [
                        {
                            "actor_id": "pc_1",
                            "name": "Bram",
                            "char_class": "fighting_man",
                            "armor_type": "plate_shield",
                            "weapon_id": "sword",
                            "oil_flasks": 2,
                            "torches": 4,
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (camp / "sealed_deck.json").write_text(
                json.dumps(
                    {
                        "deck_id": "camp_deck",
                        "deck_secret": "camp-secret-7",
                        "cards": [{"id": "c1", "kind": "revelation", "title": "Cistern Map", "payload": {"bonus_gp": 30}}],
                    }
                ),
                encoding="utf-8",
            )

            env = dict(os.environ)
            env["PYTHONPATH"] = str(repo_root)
            env["OSR_CAMPAIGN"] = str(camp)

            # Init creates ledger.jsonl from party.json + sealed_deck.json
            p_init = subprocess.run(
                [sys.executable, "-m", "osr_referee", "init", "--seed", "cli-camp-1", "--pretty"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertTrue(json.loads(p_init.stdout)["initialized"])
            self.assertTrue((camp / "ledger.jsonl").exists())

            # Second init without --force refuses overwrite
            p_dup = subprocess.run(
                [sys.executable, "-m", "osr_referee", "init", "--seed", "cli-camp-2"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dup.returncode, 1)
            self.assertEqual(json.loads(p_dup.stdout)["error"], "ledger_exists")

            # Dispatch enter, oracle, note, and check referee-view & summary --out
            subprocess.run(
                [sys.executable, "-m", "osr_referee", "dispatch", "--command-id", "t1", "--action", "enter_dungeon"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "osr_referee",
                    "dispatch",
                    "--command-id",
                    "t2",
                    "--action",
                    "record_note",
                    "--params",
                    json.dumps({"scope": "npc", "visibility": "referee", "title": "Steward", "text": "Owes salt tax."}),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            p_sum_ref = subprocess.run(
                [sys.executable, "-m", "osr_referee", "summary", "--scope", "referee", "--markdown"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Owes salt tax.", p_sum_ref.stdout)
            self.assertIn("# Referee Resume Briefing", p_sum_ref.stdout)

            chronicle_path = camp / "chronicle.md"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "osr_referee",
                    "summary",
                    "--scope",
                    "player",
                    "--markdown",
                    "--out",
                    str(chronicle_path),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            chronicle_text = chronicle_path.read_text(encoding="utf-8")
            self.assertIn("# Campaign Summary", chronicle_text)
            self.assertNotIn("Owes salt tax.", chronicle_text)

            p_aud = subprocess.run(
                [sys.executable, "-m", "osr_referee", "audit", "--pretty"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            aud = json.loads(p_aud.stdout)
            self.assertTrue(aud["audit_passed"])
            self.assertEqual(aud["notes_count"], 1)


if __name__ == "__main__":
    unittest.main()
