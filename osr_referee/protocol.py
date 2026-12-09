"""RefereeSession dispatch boundary, visibility filter, session audit, and replay."""

from __future__ import annotations

from typing import Any

from . import combat as combat_mod
from .dice import RngBank, roll_dice
from .dungeon import DungeonGraph, SealedDeck, render_ascii_map
from .exploration import TurnState
from .ledger import Ledger
from .oracle import Oracle
from .party import Actor, Party, build_starter_actor
from .rules import Ruleset


class RefereeSession:
    """Single source of truth for game state, PRNG isolation, and audited tool dispatch."""

    def __init__(
        self,
        master_seed: int | str,
        ruleset: Ruleset | None = None,
        leader: Actor | None = None,
        sealed_cards: list[dict[str, Any]] | None = None,
    ) -> None:
        self.ruleset = ruleset or Ruleset.load()
        self.rng = RngBank(master_seed)
        self.ledger = Ledger()
        if leader is None:
            leader = build_starter_actor(
                actor_id="pc_1",
                name="Alden",
                char_class="fighting_man",
                rng=self.rng.stream("world"),
                ruleset=self.ruleset,
            )
        self.party = Party(leader)
        self.turns = TurnState(depth=1)
        self.dungeon = DungeonGraph()
        cards = sealed_cards if sealed_cards is not None else self.ruleset.oracles["default_sealed_deck"]
        self.deck = SealedDeck(cards)
        self.oracle = Oracle()
        self.encounter: combat_mod.Encounter | None = None
        self.history_log: list[dict[str, Any]] = []

    def dispatch(self, command_id: str, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        cached = self.ledger.get_by_command_id(command_id)
        if cached is not None:
            return {"command_id": command_id, "idempotent_replay": True, **cached.payload["result"]}

        args = dict(params or {})
        result = self._execute(action, args)
        ev = self.ledger.append(command_id, action, {"params": args, "result": result})
        return {"command_id": command_id, "event_seq": ev.seq, "event_hash": ev.hash, "idempotent_replay": False, **result}

    def _execute(self, action: str, args: dict[str, Any]) -> dict[str, Any]:
        if action == "add_retainer":
            return self.party.hire_retainer(
                retainer_id=str(args["retainer_id"]),
                name=str(args["name"]),
                char_class=str(args.get("char_class", "fighting_man")),
                rng=self.rng.stream("world"),
                ruleset=self.ruleset,
                free_starter=bool(args.get("free_starter", False)),
                armor_type=str(args.get("armor_type", "chain_shield")),
                weapon_id=str(args.get("weapon_id", "spear")),
            )

        if action == "move_step":
            exit_idx = int(args.get("exit_index", 0))
            loud = bool(args.get("loud_noise", False))
            node = self.dungeon.move_through_exit(
                exit_idx, self.rng.stream("dungeon"), self.rng.stream("treasure"), self.ruleset, self.deck
            )
            self.turns.depth = node.depth
            if node.treasure_gp > 0:
                self.party.add_dungeon_loot(node.treasure_gp)
            turn_res = self.turns.advance_turn(self.rng.stream("dungeon"), self.ruleset, action="explore", loud_noise=loud)
            spawned = None
            if node.contents_kind in ("monster_only", "monster_and_treasure") or turn_res["wandering_triggered"]:
                enc_id = f"E_{self.turns.turn_num}_{node.node_id}"
                self.encounter = combat_mod.spawn_encounter(
                    enc_id,
                    node.depth,
                    self.rng.stream("combat"),
                    self.ruleset,
                    monster_id=args.get("force_monster_id"),
                    count=args.get("force_count"),
                    speaker_cha=self.party.leader().abilities["cha"],
                )
                spawned = {"encounter_id": self.encounter.encounter_id, "count": len(self.encounter.monsters), "kind": self.encounter.monsters[0].monster_id, "reaction": self.encounter.reaction}
            return {
                "node_id": node.node_id,
                "depth": node.depth,
                "kind": node.kind,
                "contents": node.contents_kind,
                "treasure_gp": node.treasure_gp,
                "trap": node.trap,
                "sealed_card_revealed": node.sealed_card is not None,
                "turn": turn_res,
                "encounter": spawned,
            }

        if action == "search_secret":
            actor = self.party.actors[args.get("actor_id", self.party.leader_id)]
            res = self.turns.check_search_secret(actor.char_class == "elf", self.rng.stream("dungeon"), self.ruleset)
            turn_res = self.turns.advance_turn(self.rng.stream("dungeon"), self.ruleset, action="search")
            revealed = []
            if res["found"]:
                for ex in self.dungeon.current_node().exits:
                    if ex["is_secret"] and not ex["secret_found"]:
                        ex["secret_found"] = True
                        revealed.append(ex["exit_id"])
            return {"search": res, "revealed_exits": revealed, "turn": turn_res}

        if action == "listen_door":
            actor = self.party.actors[args.get("actor_id", self.party.leader_id)]
            is_demi = actor.char_class in ("elf", "dwarf", "halfling")
            res = self.turns.check_listen(is_demi, self.rng.stream("dungeon"), self.ruleset)
            turn_res = self.turns.advance_turn(self.rng.stream("dungeon"), self.ruleset, action="listen")
            return {"listen": res, "turn": turn_res}

        if action == "force_door":
            res = self.turns.check_door_force(self.rng.stream("dungeon"), self.ruleset)
            turn_res = self.turns.advance_turn(self.rng.stream("dungeon"), self.ruleset, action="force", loud_noise=True)
            return {"force_door": res, "turn": turn_res}

        if action == "rest_turn":
            turn_res = self.turns.advance_turn(self.rng.stream("dungeon"), self.ruleset, action="rest")
            return {"turn": turn_res}

        if action == "drop_containers":
            actor_id = str(args.get("actor_id", self.party.leader_id))
            dropped_cn = self.party.drop_containers(actor_id)
            return {"actor_id": actor_id, "dropped_cn": dropped_cn, "dungeon_loot_gp": self.party.dungeon_loot_gp}

        if action == "flee":
            if self.encounter is not None:
                self.encounter.active = False
            turn_res = self.turns.advance_turn(
                self.rng.stream("dungeon"), self.ruleset, action="flee", pursuit_exhaustion=True
            )
            return {"fled": True, "turn": turn_res}

        if action == "melee_exchange":
            if self.encounter is None or not self.encounter.active:
                return {"error": "no_active_encounter"}
            parry = set(args.get("parry_actor_ids", []))
            return combat_mod.resolve_melee_exchange(self.party, self.encounter, self.rng.stream("combat"), self.ruleset, parry_actors=parry)

        if action == "missile_attack":
            if self.encounter is None or not self.encounter.active:
                return {"error": "no_active_encounter"}
            actor = self.party.actors[args.get("actor_id", self.party.leader_id)]
            targets = self.encounter.living_monsters()
            if not targets:
                return {"error": "no_living_monsters"}
            return combat_mod.resolve_missile_attack(actor, targets[0], int(args.get("range_ft", 40)), self.rng.stream("combat"), self.ruleset)

        if action == "turn_undead":
            if self.encounter is None or not self.encounter.active:
                return {"error": "no_active_encounter"}
            cleric = self.party.actors[str(args["actor_id"])]
            return combat_mod.resolve_turn_undead(cleric, self.encounter, self.rng.stream("combat"), self.ruleset)

        if action == "cast_spell":
            actor = self.party.actors[str(args["actor_id"])]
            spell_id = str(args["spell_id"])
            spec = self.ruleset.spell(spell_id)
            if spell_id in ("esp", "clairvoyance", "clairaudience", "locate_object"):
                pre = self.dungeon.pregen_for_info_spell(self.rng.stream("dungeon"), self.rng.stream("treasure"), self.ruleset, self.deck)
                return {"cast": spell_id, "actor_id": actor.actor_id, "pregen_nodes": pre}
            if spell_id == "cure_light_wounds":
                patient = self.party.actors[str(args.get("target_actor_id", actor.actor_id))]
                amt = roll_dice(spec["heal_dice"], self.rng.stream("combat"))[0]
                before = patient.hp
                patient.hp = min(patient.max_hp, patient.hp + amt)
                return {"cast": spell_id, "healed": patient.hp - before, "target_hp": patient.hp}
            return {"cast": spell_id, "actor_id": actor.actor_id, "duration": spec["duration"]}

        if action == "hazard_check":
            actor = self.party.actors[str(args["actor_id"])]
            hazard_id = str(args["hazard_id"])
            category = self.ruleset.hazard_save(hazard_id)
            if category == "evasion_or_death":
                roll = self.rng.stream("combat").randint(1, 6)
                fallen = roll <= 3
                dmg = roll_dice(str(args.get("damage", "1d6")), self.rng.stream("combat"))[0] if fallen else 0
                if dmg > 0:
                    actor.hp = max(0, actor.hp - dmg)
                    actor.is_alive = actor.hp > 0
                return {"hazard_id": hazard_id, "mode": category, "roll": roll, "fallen": fallen, "damage": dmg, "hp": actor.hp}
            target = self.ruleset.save_target(actor.char_class, actor.level, category, actor.active_elf_class())
            roll = self.rng.stream("combat").randint(1, 20)
            saved = roll >= target
            dmg = 0
            if not saved and args.get("damage"):
                dmg = roll_dice(str(args["damage"]), self.rng.stream("combat"))[0]
                actor.hp = max(0, actor.hp - dmg)
                actor.is_alive = actor.hp > 0
            return {"hazard_id": hazard_id, "category": category, "target": target, "roll": roll, "saved": saved, "damage": dmg, "hp": actor.hp}

        if action == "oracle_yes_no":
            return self.oracle.ask_yes_no(
                question=str(args["question"]),
                likelihood=str(args["likelihood"]),
                reason=str(args["reason"]),
                beneficiary=str(args["beneficiary"]),
                fact_key=str(args["fact_key"]),
                rng=self.rng.stream("oracle"),
                ruleset=self.ruleset,
            )

        if action == "oracle_spark":
            return self.oracle.spark(self.rng.stream("oracle"), self.ruleset)

        if action == "return_to_surface":
            return self.party.return_to_surface(self.ruleset)

        if action == "level_up":
            return self.party.level_up(str(args["actor_id"]), self.rng.stream("world"), self.ruleset)

        if action == "promote_retainer":
            return self.party.promote_retainer(str(args["retainer_id"]))

        if action == "apply_heir":
            return self.party.apply_heir(str(args["heir_id"]), str(args["name"]), self.rng.stream("world"), self.ruleset)

        raise ValueError(f"Unknown session action: {action!r}")

    def player_view(self) -> dict[str, Any]:
        """Sanitized public view hiding GM/engine-only secrets."""
        cur = self.dungeon.current_node()
        visible_exits = [
            {"exit_id": ex["exit_id"], "wall": ex["wall"], "is_door": ex["is_door"]}
            for idx, ex in enumerate(cur.exits)
            if (not ex["is_secret"]) or ex["secret_found"]
        ]
        encounter_pub = None
        if self.encounter is not None and self.encounter.active:
            encounter_pub = {
                "encounter_id": self.encounter.encounter_id,
                "distance_ft": self.encounter.distance_ft,
                "reaction": self.encounter.reaction,
                "round_num": self.encounter.round_num,
                "living_count": len(self.encounter.living_monsters()),
                "kinds": sorted({m.name for m in self.encounter.living_monsters()}),
            }
        return {
            "turn_num": self.turns.turn_num,
            "depth": self.turns.depth,
            "light_turns_remaining": self.turns.light_turns_remaining,
            "in_darkness": self.turns.is_in_darkness(),
            "rest_debt": self.turns.rest_debt,
            "party_feet_per_turn": self.party.party_feet_per_turn(self.ruleset),
            "dungeon_loot_gp": self.party.dungeon_loot_gp,
            "surface_bank_gp": self.party.surface_bank_gp,
            "members": [a.public_summary(self.ruleset) for a in self.party.actors.values()],
            "current_room": {
                "node_id": cur.node_id,
                "kind": cur.kind,
                "shape": cur.shape,
                "size_ft": [cur.width_ft, cur.height_ft],
                "visible_exits": visible_exits,
            },
            "ascii_map": render_ascii_map(self.dungeon, include_unvisited=False),
            "active_encounter": encounter_pub,
            "sealed_commitments": [c["sha256"] for c in self.deck.commitments],
            "revealed_cards": [r["card"] for r in self.deck.revealed],
        }


def audit_session(ledger: Ledger) -> dict[str, Any]:
    """Audit ledger continuity and check oracle drift/bias from recorded events."""
    chain_errors = ledger.verify_chain()
    oracle_rows = [ev.payload["result"] for ev in ledger.events if ev.kind == "oracle_yes_no"]
    favorable = {"likely", "very_likely", "practically_certain"}
    party_rows = [r for r in oracle_rows if r.get("beneficiary") == "party"]
    party_fav = sum(1 for r in party_rows if r.get("likelihood") in favorable)
    skew = (party_fav / len(party_rows)) if party_rows else 0.0
    turns = [ev.payload["result"].get("turn", {}).get("turn_num") for ev in ledger.events if "turn" in ev.payload["result"]]
    turn_monotonic = all(turns[i] <= turns[i + 1] for i in range(len(turns) - 1)) if turns else True
    return {
        "events_count": len(ledger),
        "chain_valid": len(chain_errors) == 0,
        "chain_errors": chain_errors,
        "turn_monotonic": turn_monotonic,
        "oracle_queries": len(oracle_rows),
        "party_favorable_ratio": round(skew, 3),
        "oracle_skew_warning": len(party_rows) >= 5 and skew > 0.75,
        "tail_hash": ledger.tail_hash(),
    }


def replay(
    master_seed: int | str,
    commands: list[dict[str, Any]],
    ruleset: Ruleset | None = None,
    sealed_cards: list[dict[str, Any]] | None = None,
) -> tuple[RefereeSession, list[dict[str, Any]]]:
    session = RefereeSession(master_seed=master_seed, ruleset=ruleset, sealed_cards=sealed_cards)
    outputs = [session.dispatch(cmd["command_id"], cmd["action"], cmd.get("params")) for cmd in commands]
    return session, outputs
