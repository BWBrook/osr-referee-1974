"""Unit tests for dice parsing, HD band boundaries, rules integrity, PRNG isolation, and Ledger."""

import math
import unittest

from osr_referee.dice import RngBank, parse_dice, roll_dice
from osr_referee.ledger import Ledger
from osr_referee.rules import Ruleset, parse_hd


class TestDiceLedgerRules(unittest.TestCase):
    def test_parse_dice_and_rejects_ranges(self) -> None:
        spec = parse_dice("2d6+1")
        self.assertEqual((spec.count, spec.sides, spec.modifier), (2, 6, 1))
        for bad in ("7-9", "See below", "1d0", "2-12"):
            with self.assertRaises(ValueError):
                parse_dice(bad)

    def test_rng_stream_isolation_and_derive_stream(self) -> None:
        bank1 = RngBank("seed-alpha")
        bank2 = RngBank("seed-alpha")
        for _ in range(15):
            bank1.stream("oracle").randint(1, 20)
        seq1 = [bank1.stream("combat").randint(1, 20) for _ in range(10)]
        seq2 = [bank2.stream("combat").randint(1, 20) for _ in range(10)]
        self.assertEqual(seq1, seq2)
        self.assertEqual(
            bank1.derive_stream("map::N000::N000_E0").randint(1, 20),
            bank2.derive_stream("map::N000::N000_E0").randint(1, 20),
        )

    def test_ledger_idempotence_conflict_immutability_and_tamper(self) -> None:
        ledger = Ledger()
        ev1 = ledger.append("cmd_1", "move_to", {"params": {"exit_index": 0}, "result": {"node_id": "N001"}})
        ev1_dup = ledger.append("cmd_1", "move_to", {"params": {"exit_index": 0}, "result": {"node_id": "N001"}})
        self.assertEqual(ev1.hash, ev1_dup.hash)
        # Mutating caller copy does not mutate stored ledger event
        ev1_dup.payload["result"]["node_id"] = "TAMPERED"
        self.assertEqual(ledger.events[0].payload["result"]["node_id"], "N001")

        # Reusing command_id with different params raises conflict
        with self.assertRaises(ValueError):
            ledger.append("cmd_1", "rest_turn", {"params": {}, "result": {}})

        roundtrip = Ledger.from_jsonl(ledger.to_jsonl(), verify=True)
        self.assertEqual(roundtrip.tail_hash(), ledger.tail_hash())

        bad_jsonl = ledger.to_jsonl().replace("N001", "N999")
        with self.assertRaises(ValueError):
            Ledger.from_jsonl(bad_jsonl, verify=True)

    def test_ruleset_integrity_hd_boundaries_and_high_level_rows(self) -> None:
        rs = Ruleset.load()
        self.assertEqual(len(rs.rule_ids), 40)
        self.assertEqual(rs.progression_row("cleric", 7)["spells"], [2, 2, 2, 1, 1])
        self.assertEqual(rs.progression_row("magic_user", 12)["spells"], [4, 4, 4, 4, 4, 1])
        self.assertEqual(rs.char_attack("cleric", 21, 2), 5)
        self.assertEqual(rs.char_attack("magic_user", 22, 2), 8)
        self.assertEqual(rs.char_attack("magic_user", 26, 2), 5)

        # Ordered monster HD band boundary checks (fixing 1+2, 8+1, 10+1)
        self.assertEqual(rs.monster_attack("1/2", 2), 17)
        self.assertEqual(rs.monster_attack("1+1", 2), 16)
        self.assertEqual(rs.monster_attack("1+2", 2), 15)
        self.assertEqual(rs.monster_attack("3", 2), 15)
        self.assertEqual(rs.monster_attack("3+1", 2), 13)
        self.assertEqual(rs.monster_attack("8", 2), 11)
        self.assertEqual(rs.monster_attack("8+1", 2), 9)
        self.assertEqual(rs.monster_attack("10+1", 2), 7)

        for bad_hd in ("7-9", "See below", "0", 1.5, math.nan, math.inf, True):
            with self.assertRaises(ValueError):
                parse_hd(bad_hd)

        total, rolls = roll_dice("3d6+2", RngBank("x").stream("combat"))
        self.assertEqual(len(rolls), 3)
        self.assertTrue(5 <= total <= 20)


if __name__ == "__main__":
    unittest.main()
