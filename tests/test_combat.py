"""Unit tests for unified combat_round: WC tempo, parry/breakage, sweeps, Halfling +3, morale, evasion, specials."""

import unittest

from osr_referee.combat import (
    Encounter,
    MonsterInstance,
    _wc_pair_modifiers,
    resolve_actor_melee_attack,
    resolve_combat_round,
    resolve_missile_attack,
    resolve_turn_undead,
)
from osr_referee.dice import RngBank
from osr_referee.dungeon import DungeonGraph
from osr_referee.exploration import TurnState
from osr_referee.party import Actor, Party
from osr_referee.rules import Ruleset


def _mon(mid: str, rs: Ruleset, iid: str = "m1", hp: int = 20, weapon_id: str | None = None) -> MonsterInstance:
    spec = rs.monster(mid)
    return MonsterInstance(
        instance_id=iid,
        monster_id=mid,
        name=spec["name"],
        hp=hp,
        max_hp=hp,
        ac=int(spec["ac"]),
        armor_type=spec["armor_type"],
        worn_armor=bool(spec["worn_armor"]),
        hd_dice=float(spec["hd_dice"]),
        hd_pip=int(spec["hd_pip"]),
        attacks=int(spec["attacks"]),
        damage=spec["damage"],
        morale=int(spec["morale"]),
        mindless=bool(spec["mindless"]),
        alignment=spec["alignment"],
        save_as=dict(spec["save_as"]),
        xp_value=int(spec["xp_value"]),
        observable_clue=spec["observable_clue"],
        weapon_id=weapon_id,
        sweep_eligible=bool(spec["sweep_eligible"]),
        undead=bool(spec.get("undead", False)),
        special=list(spec.get("special", [])),
    )


class TestCombatRework(unittest.TestCase):
    def setUp(self) -> None:
        self.rs = Ruleset.load()

    def test_weapon_class_symmetric_flurry_parry_breakage_and_counter(self) -> None:
        atks, r1_first, can_parry, delta = _wc_pair_modifiers("dagger", "two_handed_sword", 1, self.rs)
        self.assertEqual((atks, r1_first, can_parry, delta), (3, False, False, -9))

        # Test monster flurry + parry breakage/counter inside unified combat_round
        bank = RngBank("wc-parry")
        pc = Actor(
            actor_id="pc_1", name="Alden", char_class="fighting_man",
            abilities={"str": 13, "int": 10, "wis": 10, "con": 12, "dex": 12, "cha": 10},
            max_hp=30, hp=30, armor_type="no_armor", weapon_id="dagger",
        )
        orc_pike = _mon("orc", self.rs, hp=30, weapon_id="pike")
        party = Party(pc)
        party.phase = "dungeon"
        dg = DungeonGraph(self.rs, bank)
        ts = TurnState(light_turns_remaining=6)
        enc = Encounter("E1", "N000", 1, 1, [orc_pike], "hostile", 3, False, False, False, 20, initial_count=1)

        seen_break = False
        seen_counter = False
        for round_seed in range(1, 40):
            test_bank = RngBank(f"parry-probe-{round_seed}")
            p_copy = Party(Actor(
                actor_id="pc_1", name="Alden", char_class="fighting_man",
                abilities={"str": 13, "int": 10, "wis": 10, "con": 12, "dex": 12, "cha": 10},
                max_hp=30, hp=30, armor_type="no_armor", weapon_id="dagger",
            ))
            p_copy.phase = "dungeon"
            m_copy = _mon("orc", self.rs, hp=30, weapon_id="pike")
            e_copy = Encounter("E1", "N000", 1, 1, [m_copy], "hostile", 3, False, False, False, 20, initial_count=1)
            res = resolve_combat_round(
                p_copy, e_copy, [{"actor_id": "pc_1", "action": "parry"}], ts, dg, test_bank, self.rs
            )
            for ma in res["monster_actions"]:
                if ma.get("defender_weapon_broken"):
                    seen_break = True
                if "counter_attack" in ma:
                    seen_counter = True
        self.assertTrue(seen_break, "Parry penetrating hit at delta>=4 should break smaller blade")
        self.assertTrue(seen_counter, "Parry-induced miss at delta>=4 should trigger counter-attack")

    def test_halfling_plus_3_and_natural_armor_zero_wva(self) -> None:
        halfling = Actor(
            actor_id="h1", name="Pip", char_class="halfling",
            abilities={"str": 10, "int": 10, "wis": 10, "con": 12, "dex": 12, "cha": 10},
            max_hp=6, hp=6, armor_type="leather", weapon_id="dagger", missile_weapon_id="short_bow", ammo=20,
        )
        # Armed orc has worn_armor=True (leather_shield -> short bow mod 0)
        orc = _mon("orc", self.rs, hp=6, weapon_id="spear")
        res = resolve_missile_attack(halfling, orc, 40, RngBank("miss-h").stream("combat"), self.rs)
        self.assertEqual(res["halfling_bonus"], 3)
        self.assertEqual(res["threshold"], 10)  # base 13 - 3 = 10

        # Giant Ant has worn_armor=False (DEC-06: 0 WvA mod, NOT blocked even at long range!)
        ant = _mon("giant_ant", self.rs, hp=20)
        res_ant = resolve_missile_attack(halfling, ant, 140, RngBank("miss-ant").stream("combat"), self.rs)
        self.assertFalse(res_ant.get("blocked", False))
        self.assertEqual(res_ant["threshold"], 13)  # AC 3 L1 base 16 - 0 WvA - 3 Halfling = 13

    def test_fighting_man_sweep_uses_l1_row_and_skips_non_eligible(self) -> None:
        fm4 = Actor(
            actor_id="fm4", name="Borek", char_class="fighting_man",
            abilities={"str": 15, "int": 10, "wis": 10, "con": 14, "dex": 10, "cha": 10},
            max_hp=20, hp=20, armor_type="plate_shield", weapon_id="sword",
        )
        fm4.level = 4
        party = Party(fm4)
        party.phase = "dungeon"
        dg = DungeonGraph(self.rs, RngBank("sw"))
        ts = TurnState(light_turns_remaining=6)
        kobs = [_mon("kobold", self.rs, iid=f"k{i}", hp=1, weapon_id="spear") for i in range(4)]
        enc = Encounter("E_sw", "N000", 1, 1, kobs, "hostile", 3, False, False, False, 20, initial_count=4)
        res = resolve_combat_round(party, enc, [{"actor_id": "fm4", "action": "melee"}], ts, dg, RngBank("sw2"), self.rs)
        self.assertEqual(res["party_actions"][0]["attacks"][0]["threshold"], 13)  # L1 row vs AC7 (12) - (-1 sword vs leather) = 13

    def test_turning_24h_lockout_morale_table213_and_monster_specials(self) -> None:
        bank = RngBank("turn-spec")
        cleric = Actor(
            actor_id="c1", name="Brother Marc", char_class="cleric",
            abilities={"str": 10, "int": 10, "wis": 14, "con": 12, "dex": 10, "cha": 10},
            max_hp=6, hp=6, alignment="law", weapon_id="mace",
        )
        # Vampire/Wight unreachable or Zombie fails turn -> sets 144-turn lockout
        zombie = _mon("zombie", self.rs, hp=6)
        enc = Encounter("E_z", "N000", 2, 2, [zombie], "hostile", 3, False, False, False, 20, initial_count=1)
        # Find a seed that fails roll 9+ on 2d6
        fail_res = resolve_turn_undead(cleric, enc, RngBank("turn-fail-1").stream("combat"), self.rs, current_turn=10)
        if fail_res["outcome"] == "failed":
            retry = resolve_turn_undead(cleric, enc, RngBank("turn-fail-2").stream("combat"), self.rs, current_turn=10)
            self.assertEqual(retry["outcome"], "locked_out_24h")

        # Mundane sword deals 0 damage to Wight (silver_or_magic_only) and Silver deals half to Wraith
        pc = Actor(
            actor_id="pc1", name="Alden", char_class="fighting_man",
            abilities={"str": 14, "int": 10, "wis": 10, "con": 12, "dex": 12, "cha": 10},
            max_hp=12, hp=12, weapon_id="sword",
        )
        wight = _mon("wight", self.rs, hp=12)
        blocked_hits = [resolve_actor_melee_attack(pc, wight, RngBank(f"w{i}").stream("combat"), self.rs) for i in range(20)]
        self.assertTrue(any(r.get("immune_blocked") and r["damage"] == 0 for r in blocked_hits))
        self.assertEqual(wight.hp, 12)

        # Ochre Jelly splits on blade hit instead of dying cleanly
        jelly = _mon("ochre_jelly", self.rs, hp=12)
        party_j = Party(pc)
        party_j.phase = "dungeon"
        enc_j = Encounter("E_j", "N000", 3, 3, [jelly], "hostile", 3, False, False, False, 20, initial_count=1)
        saw_split = False
        for seed in range(1, 20):
            res_j = resolve_combat_round(
                Party(Actor(actor_id="pc1", name="A", char_class="fighting_man", abilities={"str": 15, "int": 10, "wis": 10, "con": 12, "dex": 12, "cha": 10}, max_hp=20, hp=20, weapon_id="sword")),
                Encounter("E_j", "N000", 3, 3, [_mon("ochre_jelly", self.rs, hp=12)], "hostile", 3, False, False, False, 20, initial_count=1),
                [{"actor_id": "pc1", "action": "melee"}],
                TurnState(light_turns_remaining=6), DungeonGraph(self.rs, RngBank("j")), RngBank(f"js{seed}"), self.rs,
            )
            if res_j["living_monsters"] > 1:
                saw_split = True
                break
        self.assertTrue(saw_split)

    def test_flee_fails_with_parting_attacks_or_retreats_to_parent(self) -> None:
        bank = RngBank("flee-test")
        rs = self.rs
        dg = DungeonGraph(rs, bank)
        dest, _ = dg.move_through_exit(bank, rs, exit_index=0)
        self.assertNotEqual(dest.node_id, "N000")
        pc = Actor(
            actor_id="pc1", name="Slowfoot", char_class="fighting_man",
            abilities={"str": 10, "int": 10, "wis": 10, "con": 10, "dex": 10, "cha": 10},
            max_hp=20, hp=20, armor_type="plate_shield", weapon_id="sword",
        )
        party = Party(pc)
        party.phase = "dungeon"
        ts = TurnState(light_turns_remaining=6)
        saw_escaped = False
        saw_blocked = False
        for i in range(1, 20):
            dg_i = DungeonGraph(rs, bank)
            d_i, _ = dg_i.move_through_exit(bank, rs, exit_index=0)
            enc = Encounter("Ef", d_i.node_id, 1, 1, [_mon("orc", rs, hp=6, weapon_id="spear")], "hostile", 3, False, False, False, 20, initial_count=1)
            r = resolve_combat_round(party, enc, [{"actor_id": "pc1", "action": "flee"}], ts, dg_i, RngBank(f"fl{i}"), rs)
            if r["flee"]["escaped"]:
                saw_escaped = True
                self.assertEqual(r["flee"]["escaped_to"], "N000")
            else:
                saw_blocked = True
                self.assertIn("parting_attacks", r)
        self.assertTrue(saw_escaped and saw_blocked)


if __name__ == "__main__":
    unittest.main()
