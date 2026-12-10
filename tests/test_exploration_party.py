"""Unit tests for exploration clock, darkness/fatigue, physical coin weight, Elf duality, Method II, retainers, and heirs."""

import unittest

from osr_referee.dice import RngBank
from osr_referee.exploration import TurnState
from osr_referee.party import Actor, Container, Party
from osr_referee.rules import Ruleset


class TestExplorationAndParty(unittest.TestCase):
    def setUp(self) -> None:
        self.rs = Ruleset.load()

    def test_carried_fuel_darkness_fatigue_and_loud_noise(self) -> None:
        rng = RngBank("exp-1").stream("dungeon")
        pc = Actor(
            actor_id="p1", name="Tor", char_class="fighting_man",
            abilities={"str": 12, "int": 10, "wis": 10, "con": 12, "dex": 10, "cha": 10},
            max_hp=8, hp=8, torches=1,
        )
        party = Party(pc)
        party.phase = "dungeon"
        ts = TurnState()
        self.assertTrue(ts.light_new_source(party, "torch", self.rs))
        self.assertEqual(pc.torches, 0)

        for _ in range(5):
            r = ts.advance_turns(party, rng, self.rs, action="explore")
            self.assertFalse(r["fatigued"])
            self.assertFalse(r["in_darkness"])

        # Turn 6 exhausts the single carried torch -> enters darkness + fatigue
        r6 = ts.advance_turns(party, rng, self.rs, action="explore", loud_noise=True)
        self.assertTrue(r6["fatigued"])
        self.assertTrue(r6["in_darkness"])
        self.assertTrue(r6["relight_failed"])
        self.assertEqual(len(r6["wandering_rolls"]), 2)
        self.assertEqual(ts.move_turn_cost(150, party, self.rs), 2)  # fatigue halves 240->120 ft/turn so 150 ft costs 2 turns

    def test_physical_coin_weights_overload_and_drop(self) -> None:
        pc = Actor(
            actor_id="p1", name="Gavin", char_class="fighting_man",
            abilities={"str": 13, "int": 10, "wis": 10, "con": 12, "dex": 10, "cha": 12},
            max_hp=6, hp=6, armor_type="chain", weapon_id="sword", misc_gear_cn=80,
        )
        pc.containers.append(Container("pack1", "backpack", capacity_cn=300, base_weight_cn=80))
        party = Party(pc)
        # 50 gp + 400 sp = 90 gp value, but 450 coins physical weight!
        party.add_treasure_hoard(gp=50, sp=400)
        self.assertEqual(pc.carried_treasure_value_gp(), 90)
        # Total weight = chain(500) + sword(50) + misc(80) + pack(80) + 450 = 1160 cn -> 120 ft (heavy)
        self.assertEqual(pc.total_encumbrance_cn(self.rs), 1160)
        self.assertEqual(pc.movement_band(self.rs)["feet_per_turn"], 120)

        # Exceeding 3,000 cn immobilizes movement
        party.add_treasure_hoard(sp=2500)
        self.assertTrue(pc.movement_band(self.rs)["overloaded"])
        self.assertEqual(pc.movement_band(self.rs)["feet_per_turn"], 0)

    def test_elf_dual_tracks_method_ii_caps_heirs_and_rest_days(self) -> None:
        elf = Actor(
            actor_id="e1", name="Lyra", char_class="elf",
            abilities={"str": 14, "int": 15, "wis": 10, "con": 12, "dex": 13, "cha": 14},
            max_hp=10, hp=4, xp_target_class="magic_user",
        )
        # Elf L1 FM / L1 MU -> advances MU to L3 on 5500 XP while FM remains L1!
        elf.xp = 5500
        party = Party(elf, starting_gp=500)
        lvl = party.level_up("e1", RngBank("lvl").stream("world"), self.rs)
        self.assertTrue(lvl["leveled_up"])
        self.assertEqual(elf.class_levels, {"fighting_man": 1, "magic_user": 2})
        # Method II keeps at least previous max HP AND preserves damage (max-hp=6)
        self.assertEqual(elf.max_hp - elf.hp, 6)

        # Level cap cannot be exceeded (Dwarf capped at L6)
        dwarf = Actor(
            actor_id="d1", name="Dain", char_class="dwarf",
            abilities={"str": 15, "int": 10, "wis": 10, "con": 14, "dex": 10, "cha": 10},
            max_hp=25, hp=25,
        )
        dwarf.class_levels["dwarf"] = 6
        dwarf.class_xp["dwarf"] = 999999
        p_d = Party(dwarf, starting_gp=100)
        capped = p_d.level_up("d1", RngBank("dw").stream("world"), self.rs)
        self.assertFalse(capped["leveled_up"])
        self.assertEqual(capped["reason"], "level_cap_reached")

        # Natural surface healing: Day 1 = 0 HP, Day 2 = +1 HP
        ts = TurnState()
        h1 = ts.natural_heal_day(party, 1, self.rs)
        h2 = ts.natural_heal_day(party, 1, self.rs)
        self.assertEqual(h1["healed"]["e1"], 0)
        self.assertEqual(h2["healed"]["e1"], 1)

        # Starter free cap + duplicate hiring attempt rejection + 10% estate heir tax
        r1 = party.hire_retainer("ret1", "H1", "fighting_man", RngBank("r1").stream("world"), self.rs, free_starter=True)
        self.assertTrue(r1["accepted"])
        with self.assertRaises(ValueError):
            party.hire_retainer("ret1", "H1", "fighting_man", RngBank("r2").stream("world"), self.rs, free_starter=True)

        elf.apply_damage(elf.hp)
        heir = party.apply_heir("heir1", "Lyra II", RngBank("hr").stream("world"), self.rs)
        self.assertEqual(heir["tax_paid_gp"], 50)
        self.assertEqual(heir["remaining_estate_gp"], 450)


if __name__ == "__main__":
    unittest.main()
