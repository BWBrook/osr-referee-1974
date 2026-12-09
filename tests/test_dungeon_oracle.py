"""Unit tests for SealedDeck cryptographic gate, DungeonGraph geometry, and Oracle anti-fudge."""

import unittest

from osr_referee.dice import RngBank
from osr_referee.dungeon import DungeonGraph, SealedDeck, render_ascii_map
from osr_referee.oracle import Oracle
from osr_referee.rules import Ruleset


class TestDungeonAndOracle(unittest.TestCase):
    def setUp(self) -> None:
        self.rs = Ruleset.load()

    def test_sealed_deck_commit_and_trigger_gate(self) -> None:
        deck = SealedDeck(self.rs.oracles["default_sealed_deck"])
        with self.assertRaises(PermissionError):
            deck.peek_unrevealed()
        with self.assertRaises(PermissionError):
            deck.reveal("manual_referee")

        card = deck.reveal("contents_18")
        self.assertTrue(deck.verify_reveal(card))
        self.assertEqual(deck.remaining_count(), len(self.rs.oracles["default_sealed_deck"]) - 1)

    def test_dungeon_starts_in_entrance_and_pregens_for_esp(self) -> None:
        dg = DungeonGraph()
        cur = dg.current_node()
        self.assertEqual(cur.node_id, "N000")
        self.assertEqual(cur.depth, 1)
        self.assertTrue(cur.visited)
        self.assertEqual(len(cur.exits), 2)

        rng_d = RngBank("dg-1").stream("dungeon")
        rng_t = RngBank("dg-1").stream("treasure")
        pre = dg.pregen_for_info_spell(rng_d, rng_t, self.rs)
        self.assertEqual(len(pre), 2)
        for nid in pre:
            self.assertFalse(dg.nodes[nid].visited)

        moved = dg.move_through_exit(0, rng_d, rng_t, self.rs)
        self.assertIn(moved.facing_deg, (0, 90, 180, 270))
        self.assertIn("[*]", render_ascii_map(dg))

    def test_oracle_anti_fudge_and_bias_warning(self) -> None:
        rng = RngBank("orc-1").stream("oracle")
        oracle = Oracle()
        first = oracle.ask_yes_no(
            question="Is the gate unlocked?",
            likelihood="unlikely",
            reason="Guardhouse appears abandoned",
            beneficiary="party",
            fact_key="gate_unlocked",
            rng=rng,
            ruleset=self.rs,
        )
        self.assertIn(first["outcome"], ("no", "no_but", "yes_but", "yes"))
        with self.assertRaises(ValueError):
            oracle.ask_yes_no(
                question="Re-check gate",
                likelihood="very_likely",
                reason="Retry",
                beneficiary="party",
                fact_key="gate_unlocked",
                rng=rng,
                ruleset=self.rs,
            )

        # Trigger bias skew warning on 5/5 favorable party queries
        for i in range(5):
            oracle.ask_yes_no(
                question=f"Convenient break {i}?",
                likelihood="very_likely",
                reason="Test skew",
                beneficiary="party",
                fact_key=f"skew_{i}",
                rng=rng,
                ruleset=self.rs,
            )
        hist = oracle.bias_histogram()
        self.assertTrue(hist["skew_warning"])


if __name__ == "__main__":
    unittest.main()
