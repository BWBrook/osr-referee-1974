"""Unit tests for exploration clock, light, rest debt, containers, dual-level Elf, and heirs."""

import unittest

from osr_referee.dice import RngBank
from osr_referee.exploration import TurnState
from osr_referee.party import Actor, Party
from osr_referee.rules import Ruleset


class TestExplorationAndParty(unittest.TestCase):
    def setUp(self) -> None:
        self.rs = Ruleset.load()

    def test_turn_clock_rest_debt_light_and_loud_noise(self) -> None:
        rng = RngBank("exp-1").stream("dungeon")
        ts = TurnState(light_source="torch", light_turns_remaining=2, torches_spare=0, oil_flasks_spare=0)
        for _ in range(5):
            r = ts.advance_turn(rng, self.rs, action="explore")
            self.assertFalse(r["fatigued"])
        self.assertTrue(ts.is_in_darkness())

        # 6th consecutive non-rest turn enters fatigue
        r6 = ts.advance_turn(rng, self.rs, action="explore", loud_noise=True)
        self.assertTrue(r6["fatigued"])
        self.assertEqual(len(r6["wandering_rolls"]), 2)

        # Resting clears rest debt
        r7 = ts.advance_turn(rng, self.rs, action="rest")
        self.assertEqual(r7["rest_debt"], 0)
        self.assertFalse(r7["fatigued"])

    def test_encumbrance_containers_and_drop(self) -> None:
        pc = Actor(
            actor_id="p1", name="Gavin", char_class="fighting_man", level=1, xp=0,
            abilities={"str": 13, "int": 10, "wis": 10, "con": 12, "dex": 10, "cha": 12},
            max_hp=6, hp=6, armor_type="chain", weapon_id="sword", misc_gear_cn=80,
        )
        from osr_referee.party import Container
        pc.containers.append(Container("pack1", "backpack", capacity_cn=300, base_weight_cn=80))
        party = Party(pc)
        party.add_dungeon_loot(250)  # 250 fits in 300-cn backpack -> 500+50+80+80+250 = 960 cn
        self.assertEqual(pc.containers[0].coins, 250)
        self.assertEqual(pc.loose_coins, 0)
        self.assertEqual(pc.movement_band(self.rs)["feet_per_turn"], 180)

        party.add_dungeon_loot(100)  # +50 fills backpack to 300, 50 overflows loose -> 1060 cn
        self.assertEqual(pc.containers[0].coins, 300)
        self.assertEqual(pc.loose_coins, 50)
        self.assertEqual(pc.movement_band(self.rs)["feet_per_turn"], 120)

        dropped = party.drop_containers("p1")
        self.assertEqual(dropped, 380)
        self.assertEqual(pc.movement_band(self.rs)["feet_per_turn"], 240)

    def test_elf_saves_damage_preserving_levelup_and_heir_tax(self) -> None:
        elf = Actor(
            actor_id="e1", name="Lyra", char_class="elf", level=2, xp=5500,
            abilities={"str": 14, "int": 15, "wis": 10, "con": 12, "dex": 13, "cha": 14},
            max_hp=10, hp=4, xp_target_class="magic_user",
        )
        # Elf L2 spell save uses best of FM(13+) or MU(15) -> 16? Wait FM L1-3 staves_spells=16, MU L1-5=15 -> min=15
        self.assertEqual(self.rs.save_target("elf", 2, "staves_spells"), 15)
        self.assertEqual(self.rs.save_target("elf", 2, "death_poison"), 12)

        party = Party(elf)
        party.surface_bank_gp = 1000
        # Starter free retainer cap == 2
        r1 = party.hire_retainer("ret1", "H1", "fighting_man", RngBank("h1").stream("world"), self.rs, free_starter=True)
        r2 = party.hire_retainer("ret2", "H2", "cleric", RngBank("h2").stream("world"), self.rs, free_starter=True)
        r3 = party.hire_retainer("ret3", "H3", "fighting_man", RngBank("h3").stream("world"), self.rs, free_starter=True)
        self.assertTrue(r1["accepted"] and r2["accepted"])
        self.assertFalse(r3["accepted"])

        # Damage taken (10 - 4 = 6) must be preserved after level-up
        lvl = party.level_up("e1", RngBank("lvl").stream("world"), self.rs)
        self.assertTrue(lvl["leveled_up"])
        self.assertEqual(elf.max_hp - elf.hp, 6)

        heir = party.apply_heir("heir1", "Lyra II", RngBank("heir").stream("world"), self.rs)
        self.assertEqual(heir["tax_paid_gp"], 100)
        self.assertEqual(heir["remaining_estate_gp"], 900)


if __name__ == "__main__":
    unittest.main()
