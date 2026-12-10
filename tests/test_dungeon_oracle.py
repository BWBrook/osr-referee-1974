"""Unit tests for bidirectional DungeonGraph, collision avoidance, stairs cap, SealedDeck, and Oracle."""

import unittest

from osr_referee.dice import RngBank
from osr_referee.dungeon import DungeonGraph, SealedDeck, render_ascii_map
from osr_referee.oracle import DuplicateFactKeyError, Oracle
from osr_referee.rules import Ruleset


class TestDungeonAndOracle(unittest.TestCase):
    def setUp(self) -> None:
        self.rs = Ruleset.load()

    def test_sealed_deck_deterministic_salts_and_trigger_proof(self) -> None:
        d1 = SealedDeck(self.rs.oracles["demo_sealed_deck"], deck_secret="table-secret")
        d2 = SealedDeck(self.rs.oracles["demo_sealed_deck"], deck_secret="table-secret")
        self.assertEqual(d1.commitments, d2.commitments)

        with self.assertRaises(PermissionError):
            d1.peek_unrevealed()
        with self.assertRaises(PermissionError):
            d1.reveal("manual_referee", node_id="N001")

        card = d1.reveal("contents_18", node_id="N002")
        self.assertTrue(d1.verify_reveal(card))
        bad = dict(card, trigger="forged")
        self.assertFalse(d1.verify_reveal(bad))

    def test_bidirectional_graph_collision_safety_and_deferred_sealed_reveal(self) -> None:
        for seed in (1, 33, 52, 68, 783):
            bank = RngBank(seed)
            dg = DungeonGraph(self.rs, bank)
            deck = SealedDeck(self.rs.oracles["demo_sealed_deck"], deck_secret=f"sec-{seed}")
            prev = dg.current_node_id
            for _ in range(15):
                cur = dg.current_node()
                # Every node must stay inside depth 1..4 and have unique (depth, x, y)
                self.assertTrue(1 <= cur.depth <= 4)
                ex_to_take = next((e for e in cur.exits if (not e["is_secret"]) or e["secret_found"]), cur.exits[0])
                nxt, _ = dg.move_through_exit(bank, self.rs, deck=deck, exit_id=ex_to_take["exit_id"])
                # Reciprocal link back to previous node must exist
                self.assertTrue(any(e["target_id"] == cur.node_id for e in nxt.exits))
                prev = nxt.node_id
            # Depth-indexed coords must be unique across all generated nodes
            coords_seen = [(n.depth, n.x, n.y) for n in dg.nodes.values()]
            self.assertEqual(len(coords_seen), len(set(coords_seen)))
            self.assertIn("[*]", render_ascii_map(dg))

        # Specifically test seed 33 ESP pregen: SealedDeck MUST NOT reveal while nodes remain unvisited!
        b33 = RngBank(33)
        dg33 = DungeonGraph(self.rs, b33)
        deck33 = SealedDeck(self.rs.oracles["demo_sealed_deck"], deck_secret="sec-33")
        created = dg33.pregen_for_info_spell(b33, self.rs)
        self.assertTrue(len(created) >= 2)
        self.assertEqual(len(deck33.revealed), 0)

    def test_oracle_canonical_key_ability_shift_and_skew(self) -> None:
        rng = RngBank("orc-1").stream("oracle")
        oracle = Oracle()
        first = oracle.ask_yes_no(
            question="Is the gate unlocked?",
            likelihood="unlikely",
            reason="Guardhouse appears abandoned",
            beneficiary="party",
            fact_key="Gate_Unlocked",
            rng=rng,
            ruleset=self.rs,
            ability_shift=1,
        )
        self.assertEqual(first["likelihood"], "middling")
        with self.assertRaises(DuplicateFactKeyError):
            oracle.ask_yes_no(
                question="Re-check gate",
                likelihood="very_likely",
                reason="Retry",
                beneficiary="party",
                fact_key=" gate_unlocked ",
                rng=rng,
                ruleset=self.rs,
            )

        for i in range(5):
            oracle.ask_yes_no(
                question=f"Break {i}?",
                likelihood="very_likely",
                reason="Test skew",
                beneficiary="party",
                fact_key=f"skew_{i}",
                rng=rng,
                ruleset=self.rs,
            )
        self.assertTrue(oracle.bias_histogram()["skew_warning"])


if __name__ == "__main__":
    unittest.main()
