"""Unit tests for Weapon Class tempo, WvA modifiers, FM sweeps, morale, and turning."""

import unittest

from osr_referee.combat import (
    Encounter,
    MonsterInstance,
    _wc_pair_modifiers,
    resolve_actor_melee_attack,
    resolve_melee_exchange,
    resolve_missile_attack,
    resolve_turn_undead,
)
from osr_referee.dice import RngBank
from osr_referee.party import Actor, Party
from osr_referee.rules import Ruleset


class TestCombat(unittest.TestCase):
    def setUp(self) -> None:
        self.rs = Ruleset.load()

    def test_weapon_class_tempo_and_flurry(self) -> None:
        # Dagger (WC 1) vs Two-Handed Sword (WC 10): delta = -9
        atks, r1_first, can_parry = _wc_pair_modifiers("dagger", "two_handed_sword", 1, self.rs)
        self.assertEqual(atks, 3)
        self.assertFalse(r1_first)
        self.assertFalse(can_parry)

        atks_r2, r2_first, _ = _wc_pair_modifiers("dagger", "two_handed_sword", 2, self.rs)
        self.assertEqual(atks_r2, 3)
        self.assertTrue(r2_first)

        # Two-Handed Sword gets Round 1 first strike vs Dagger
        _, ths_r1_first, _ = _wc_pair_modifiers("two_handed_sword", "dagger", 1, self.rs)
        self.assertTrue(ths_r1_first)

    def test_wva_modifiers_prone_and_halfling_missile(self) -> None:
        dagger_plate = self.rs.weapon_vs_armor("dagger", "plate_shield", prone=False)
        self.assertEqual(dagger_plate["modifier"], -5)
        dagger_prone = self.rs.weapon_vs_armor("dagger", "plate_shield", prone=True)
        self.assertEqual(dagger_prone["modifier"], 0)

        blocked_shot = self.rs.weapon_vs_armor("short_bow", "plate_shield", range_band="medium")
        self.assertTrue(blocked_shot["blocked"])

        halfling = Actor(
            actor_id="h1", name="Pip", char_class="halfling", level=1, xp=0,
            abilities={"str": 10, "int": 10, "wis": 10, "con": 12, "dex": 12, "cha": 10},
            max_hp=6, hp=6, armor_type="leather", weapon_id="dagger", missile_weapon_id="short_bow",
        )
        orc = MonsterInstance(
            instance_id="m1", monster_id="orc", name="Orc", hp=6, max_hp=6, ac=6,
            armor_type="leather_shield", hd_dice=1, hd_pip=0, attacks=1, damage="1d6",
            morale=8, alignment="chaos", weapon_id="spear", sweep_eligible=True,
        )
        res = resolve_missile_attack(halfling, orc, 40, RngBank("miss1").stream("combat"), self.rs)
        self.assertEqual(res["halfling_bonus"], 2)
        # Base AC6 L1 TN = 13, WvA short_bow vs leather_shield short = 0, DEX=0, Halfling=+2 -> 11
        self.assertEqual(res["threshold"], 11)

    def test_fighting_man_sweep_only_on_eligible_foes(self) -> None:
        fm = Actor(
            actor_id="fm3", name="Conan", char_class="fighting_man", level=3, xp=5000,
            abilities={"str": 15, "int": 10, "wis": 10, "con": 14, "dex": 12, "cha": 10},
            max_hp=15, hp=15, armor_type="plate_shield", weapon_id="sword",
        )
        party = Party(fm)
        kobolds = [
            MonsterInstance(
                instance_id=f"k{i}", monster_id="kobold", name="Kobold", hp=20, max_hp=20, ac=7,
                armor_type="leather", hd_dice=0.5, hd_pip=0, attacks=1, damage="1d4",
                morale=12, alignment="chaos", weapon_id="spear", sweep_eligible=True,
            )
            for i in range(3)
        ]
        enc = Encounter("E1", 1, 1, kobolds, "hostile", 4, False, False, 30, initial_count=3)
        res = resolve_melee_exchange(party, enc, RngBank("sweep1").stream("combat"), self.rs)
        self.assertEqual(len(res["party_actions"][0]["attacks"]), 3)

        ogre = [
            MonsterInstance(
                instance_id="o1", monster_id="ogre", name="Ogre", hp=30, max_hp=30, ac=5,
                armor_type="chain", hd_dice=4, hd_pip=1, attacks=1, damage="1d6+2",
                morale=10, alignment="chaos", weapon_id="club", sweep_eligible=False,
            )
        ]
        enc2 = Encounter("E2", 4, 4, ogre, "hostile", 4, False, False, 30, initial_count=1)
        res2 = resolve_melee_exchange(party, enc2, RngBank("sweep2").stream("combat"), self.rs)
        self.assertEqual(len(res2["party_actions"][0]["attacks"]), 1)

    def test_turning_undead_alignment_and_levels(self) -> None:
        lawful = Actor(
            actor_id="c1", name="Brother Marc", char_class="cleric", level=1, xp=0,
            abilities={"str": 10, "int": 10, "wis": 15, "con": 12, "dex": 10, "cha": 12},
            max_hp=5, hp=5, alignment="law", weapon_id="mace",
        )
        neutral = Actor(
            actor_id="c2", name="Friar Grey", char_class="cleric", level=5, xp=15000,
            abilities={"str": 10, "int": 10, "wis": 15, "con": 12, "dex": 10, "cha": 12},
            max_hp=18, hp=18, alignment="neutral", weapon_id="mace",
        )
        skels = [
            MonsterInstance(
                instance_id=f"s{i}", monster_id="skeleton", name="Skeleton", hp=4, max_hp=4, ac=7,
                armor_type="leather", hd_dice=0.5, hd_pip=0, attacks=1, damage="1d6",
                morale=12, alignment="neutral", undead=True,
            )
            for i in range(4)
        ]
        enc = Encounter("E_und", 1, 1, skels, "attack_immediate", 2, False, False, 20, initial_count=4)
        neutral_res = resolve_turn_undead(neutral, enc, RngBank("t0").stream("combat"), self.rs)
        self.assertEqual(neutral_res["outcome"], "no_effect")

        # High-level lawful cleric auto-destroys skeletons
        lawful.level = 4
        disp_res = resolve_turn_undead(lawful, enc, RngBank("t1").stream("combat"), self.rs)
        self.assertEqual(disp_res["outcome"], "dispel_auto")
        self.assertGreaterEqual(disp_res["destroyed_count"], 2)


if __name__ == "__main__":
    unittest.main()
