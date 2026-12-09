"""Deterministic end-to-end expedition test, visibility boundary check, and replay check."""

import unittest

from osr_referee import RefereeSession, audit_session, replay


class TestExpeditionE2E(unittest.TestCase):
    def test_seeded_expedition_visibility_audit_and_replay(self) -> None:
        commands = [
            {"command_id": "c1", "action": "add_retainer", "params": {"retainer_id": "ret_1", "name": "Bram", "free_starter": True}},
            {"command_id": "c2", "action": "add_retainer", "params": {"retainer_id": "ret_2", "name": "Sister Mae", "char_class": "cleric", "armor_type": "chain_shield", "weapon_id": "mace", "free_starter": True}},
            {"command_id": "c3", "action": "move_step", "params": {"exit_index": 0, "force_monster_id": "kobold", "force_count": 2}},
            {"command_id": "c4", "action": "oracle_yes_no", "params": {"question": "Are torches lit in wall sconces?", "likelihood": "middling", "reason": "Guard post may be active", "beneficiary": "neutral", "fact_key": "room_sconces"}},
            {"command_id": "c5", "action": "melee_exchange", "params": {}},
            {"command_id": "c6", "action": "melee_exchange", "params": {}},
            {"command_id": "c7", "action": "cast_spell", "params": {"actor_id": "ret_2", "spell_id": "cure_light_wounds", "target_actor_id": "pc_1"}},
            {"command_id": "c8", "action": "listen_door", "params": {"actor_id": "pc_1"}},
            {"command_id": "c9", "action": "force_door", "params": {"actor_id": "pc_1"}},
            {"command_id": "c10", "action": "hazard_check", "params": {"actor_id": "pc_1", "hazard_id": "poison_needle", "damage": "1d4"}},
            {"command_id": "c11", "action": "return_to_surface", "params": {}},
        ]

        s1 = RefereeSession(master_seed="demo-expedition-01")
        out1 = [s1.dispatch(c["command_id"], c["action"], c["params"]) for c in commands]
        # Verify idempotent re-dispatch does not change tail hash
        dup = s1.dispatch("c4", "oracle_yes_no", commands[3]["params"])
        self.assertTrue(dup["idempotent_replay"])

        s2, out2 = replay("demo-expedition-01", commands)
        self.assertEqual(s1.ledger.tail_hash(), s2.ledger.tail_hash())
        self.assertEqual([o["outcome"] if "outcome" in o else o.get("node_id") for o in out1],
                         [o["outcome"] if "outcome" in o else o.get("node_id") for o in out2])

        # Visibility boundary: hidden_loyalty must not leak in player_view()
        pv = s1.player_view()
        for member in pv["members"]:
            self.assertNotIn("hidden_loyalty", member)

        audit = audit_session(s1.ledger)
        self.assertTrue(audit["chain_valid"])
        self.assertTrue(audit["turn_monotonic"])
        self.assertEqual(audit["events_count"], len(commands))
        self.assertFalse(audit["oracle_skew_warning"])


if __name__ == "__main__":
    unittest.main()
