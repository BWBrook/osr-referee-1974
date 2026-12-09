"""Unit tests for dice parsing, PRNG isolation, hash-chained ledger, and rules loader."""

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

    def test_rng_stream_isolation(self) -> None:
        bank1 = RngBank("seed-alpha")
        bank2 = RngBank("seed-alpha")
        for _ in range(15):
            bank1.stream("oracle").randint(1, 20)
        seq1 = [bank1.stream("combat").randint(1, 20) for _ in range(10)]
        seq2 = [bank2.stream("combat").randint(1, 20) for _ in range(10)]
        self.assertEqual(seq1, seq2)

    def test_ledger_idempotence_and_tamper_detection(self) -> None:
        ledger = Ledger()
        ev1 = ledger.append("cmd_1", "move", {"room": 1})
        ev1_dup = ledger.append("cmd_1", "move", {"room": 999})
        self.assertEqual(ev1.hash, ev1_dup.hash)
        self.assertEqual(len(ledger), 1)
        ledger.append("cmd_2", "rest", {"turns": 1})
        self.assertEqual(ledger.verify_chain(), [])

        roundtrip = Ledger.from_jsonl(ledger.to_jsonl())
        self.assertEqual(roundtrip.verify_chain(), [])
        self.assertEqual(roundtrip.tail_hash(), ledger.tail_hash())

        roundtrip.events[0].payload["room"] = 42
        self.assertTrue(len(roundtrip.verify_chain()) > 0)

    def test_ruleset_integrity_and_hd_bands(self) -> None:
        rs = Ruleset.load()
        self.assertEqual(len(rs.rule_ids), 40)
        cl7 = rs.progression_row("cleric", 7)["spells"]
        self.assertEqual(cl7[:2], [2, 2])
        self.assertEqual(rs.monster_attack("1/2", 9), 10)
        self.assertEqual(rs.monster_attack("1+1", 9), 9)
        self.assertEqual(rs.monster_attack("3", 9), 8)
        self.assertEqual(rs.monster_attack("3+1", 9), 6)
        self.assertEqual(rs.monster_attack("6", 9), 5)
        self.assertEqual(rs.monster_attack("7", 9), 4)
        for bad_hd in ("7-9", "See below", "0"):
            with self.assertRaises(ValueError):
                parse_hd(bad_hd)

        # Deterministic roll_dice sanity
        total, rolls = roll_dice("3d6+2", RngBank("x").stream("combat"))
        self.assertEqual(len(rolls), 3)
        self.assertTrue(5 <= total <= 20)


if __name__ == "__main__":
    unittest.main()
