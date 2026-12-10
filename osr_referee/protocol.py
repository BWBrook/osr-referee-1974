"""Atomic RefereeSession dispatch, visibility filtering, 8-guardrail audit, and ledger replay."""

from __future__ import annotations

import copy
from typing import Any

from . import combat as combat_mod
from . import spells as spells_mod
from .dice import RngBank, roll_dice
from .dungeon import DungeonGraph, DungeonNode, SealedDeck, render_ascii_map
from .exploration import TurnState
from .ledger import Ledger
from .module import canonical_module_hash, validate_module_spec
from .oracle import DuplicateFactKeyError, Oracle
from .party import Actor, Party, build_starter_actor
from .rules import Ruleset

_DISALLOWED_PUBLIC_KEYS = {"force_monster_id", "force_count", "damage", "range_ft", "loud_noise"}


class RefereeSession:
    """Single source of truth for game state, PRNG isolation, and audited tool dispatch."""

    def __init__(
        self,
        master_seed: int | str,
        ruleset: Ruleset | None = None,
        party_spec: list[dict[str, Any]] | None = None,
        sealed_cards: list[dict[str, Any]] | None = None,
        sealed_salts: list[str] | None = None,
        deck_secret: str = "default-demo-deck",
        test_hooks: dict[str, Any] | None = None,
        module_spec: dict[str, Any] | None = None,
        _from_replay: bool = False,
    ) -> None:
        self.ruleset = ruleset or Ruleset.load()
        self.master_seed = str(master_seed)
        self.rng = RngBank(self.master_seed)
        self.ledger = Ledger()
        self.deck_secret = str(deck_secret)
        self._test_hooks = copy.deepcopy(test_hooks or {})
        self.module_spec = copy.deepcopy(validate_module_spec(module_spec)) if module_spec is not None else None
        self.module_hash = canonical_module_hash(self.module_spec) if self.module_spec is not None else None
        self.custom_monsters = copy.deepcopy(self.module_spec.get("custom_monsters", {})) if self.module_spec else {}
        self.wandering_enabled = bool(self.module_spec.get("wandering_enabled", True)) if self.module_spec else True

        world_rng = self.rng.stream("world")
        starting_gp = roll_dice(
            self.ruleset.classes["retainers"]["starting_gold_dice"], world_rng
        )[0] * int(self.ruleset.classes["retainers"]["starting_gold_mult"])

        if party_spec:
            self._party_spec = copy.deepcopy(party_spec)
            actors: list[Actor] = []
            for idx, pspec in enumerate(self._party_spec):
                actors.append(
                    build_starter_actor(
                        actor_id=str(pspec.get("actor_id", f"pc_{idx + 1}")),
                        name=str(pspec.get("name", f"Adventurer {idx + 1}")),
                        char_class=str(pspec.get("char_class", "fighting_man")),
                        rng=world_rng,
                        ruleset=self.ruleset,
                        armor_type=str(pspec.get("armor_type", "plate_shield")),
                        weapon_id=str(pspec.get("weapon_id", "sword")),
                        missile_weapon_id=pspec.get("missile_weapon_id"),
                        alignment=str(pspec.get("alignment", "law")),
                        xp_target_class=pspec.get("xp_target_class"),
                        abilities=pspec.get("abilities"),
                        is_retainer=bool(pspec.get("is_retainer", False)),
                        items=pspec.get("items"),
                        oil_flasks=pspec.get("oil_flasks"),
                        torches=pspec.get("torches"),
                    )
                )
            self.party = Party(actors[0], starting_gp=starting_gp)
            for extra in actors[1:]:
                self.party.actors[extra.actor_id] = extra
        else:
            self._party_spec = [
                {
                    "actor_id": "pc_1",
                    "name": "Alden",
                    "char_class": "fighting_man",
                    "armor_type": "plate_shield",
                    "weapon_id": "sword",
                    "missile_weapon_id": None,
                    "alignment": "law",
                }
            ]
            leader = build_starter_actor(
                actor_id="pc_1",
                name="Alden",
                char_class="fighting_man",
                rng=world_rng,
                ruleset=self.ruleset,
            )
            self.party = Party(leader, starting_gp=starting_gp)

        if self.module_spec is not None:
            self.dungeon = DungeonGraph.from_module(self.module_spec)
            self.turns = TurnState(depth=self.dungeon.current_node().depth)
        else:
            self.turns = TurnState(depth=1)
            self.dungeon = DungeonGraph(self.ruleset, self.rng)
        cards = copy.deepcopy(sealed_cards) if sealed_cards is not None else copy.deepcopy(self.ruleset.oracles["demo_sealed_deck"])
        self.deck = SealedDeck(cards, salts=sealed_salts, deck_secret=self.deck_secret)
        self.oracle = Oracle()
        self.encounter: combat_mod.Encounter | None = None
        self.sensed_nodes: set[str] = set()
        self.discovered_clues: set[str] = set()

        if not _from_replay:
            init_params: dict[str, Any] = {
                "master_seed": self.master_seed,
                "ruleset_hash": self.ruleset.content_hash,
                "party_spec": copy.deepcopy(self._party_spec),
                "deck_commitments": copy.deepcopy(self.deck.commitments),
            }
            if self.module_spec is not None:
                init_params["module_id"] = str(self.module_spec["module_id"])
                init_params["module_hash"] = self.module_hash
            if self._test_hooks:
                init_params["test_hooks"] = copy.deepcopy(self._test_hooks)
            self.ledger.append(
                "session_init",
                "session_init",
                {
                    "params": init_params,
                    "result": {
                        "ok": True,
                        "starting_gp": starting_gp,
                        "leader_id": self.party.leader_id,
                    },
                },
            )

    def _snapshot(self) -> dict[str, Any]:
        return {
            "rng_counters": self.rng.snapshot(),
            "party": copy.deepcopy(self.party),
            "turns": copy.deepcopy(self.turns),
            "dungeon": copy.deepcopy(self.dungeon),
            "deck": copy.deepcopy(self.deck),
            "oracle": copy.deepcopy(self.oracle),
            "encounter": copy.deepcopy(self.encounter),
            "sensed_nodes": set(self.sensed_nodes),
            "discovered_clues": set(self.discovered_clues),
        }

    def _restore(self, snap: dict[str, Any]) -> None:
        self.rng.restore(snap["rng_counters"])
        self.party = snap["party"]
        self.turns = snap["turns"]
        self.dungeon = snap["dungeon"]
        self.deck = snap["deck"]
        self.oracle = snap["oracle"]
        self.encounter = snap["encounter"]
        self.sensed_nodes = snap["sensed_nodes"]
        self.discovered_clues = snap["discovered_clues"]

    def dispatch(self, command_id: str, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not command_id or command_id == "session_init":
            return {"ok": False, "error": "invalid_command_id", "detail": "command_id must be a non-empty unique ID"}

        args = copy.deepcopy(params or {})
        existing = self.ledger.get_by_command_id(command_id)
        if existing is not None:
            if existing.kind != action or existing.payload.get("params") != args:
                return {
                    "ok": False,
                    "command_id": command_id,
                    "error": "command_id_conflict",
                    "detail": f"command_id {command_id!r} already used for {existing.kind!r}",
                }
            res = copy.deepcopy(existing.payload["result"])
            res["command_id"] = command_id
            res["event_seq"] = existing.seq
            res["event_hash"] = existing.hash
            res["idempotent_replay"] = True
            return res

        bad_keys = sorted(_DISALLOWED_PUBLIC_KEYS.intersection(args.keys()))
        if bad_keys:
            return {
                "ok": False,
                "command_id": command_id,
                "error": "forbidden_caller_parameters",
                "detail": f"Referee cannot supply engine-owned numbers or overrides: {bad_keys}",
            }

        snap = self._snapshot()
        try:
            result = self._execute(action, args)
        except DuplicateFactKeyError as exc:
            self._restore(snap)
            self.oracle.duplicate_attempts.append({"fact_key": str(args.get("fact_key", "")), "command_id": command_id})
            ev = self.ledger.append(
                command_id,
                "refused_oracle_duplicate",
                {"params": args, "result": {"ok": False, "error": "DuplicateFactKeyError", "detail": str(exc)}},
            )
            out = copy.deepcopy(ev.payload["result"])
            out.update({"command_id": command_id, "event_seq": ev.seq, "event_hash": ev.hash, "idempotent_replay": False})
            return out
        except Exception as exc:
            self._restore(snap)
            return {
                "ok": False,
                "command_id": command_id,
                "error": type(exc).__name__,
                "detail": str(exc),
            }

        result_payload = {"ok": True, **result}
        ev = self.ledger.append(command_id, action, {"params": args, "result": result_payload})
        out = copy.deepcopy(result_payload)
        out.update({"command_id": command_id, "event_seq": ev.seq, "event_hash": ev.hash, "idempotent_replay": False})
        return out

    def _spawn_module_wave(self, node: DungeonNode, wave: dict[str, Any]) -> dict[str, Any]:
        wave["spawned"] = True
        surprise_override: tuple[bool, bool] | None = None
        if "surprise_if_clues_present" in wave or "surprise_if_clues_missing" in wave:
            req_clues = set(wave.get("required_clues", []))
            has_clues = req_clues.issubset(self.discovered_clues) if req_clues else False
            if has_clues and "surprise_if_clues_present" in wave:
                pair = wave["surprise_if_clues_present"]
                surprise_override = (bool(pair[0]), bool(pair[1]))
            elif not has_clues and "surprise_if_clues_missing" in wave:
                pair = wave["surprise_if_clues_missing"]
                surprise_override = (bool(pair[0]), bool(pair[1]))
        elif "surprise_override" in wave:
            pair = wave["surprise_override"]
            surprise_override = (bool(pair[0]), bool(pair[1]))

        enc_id = f"M_{self.turns.campaign_turns_total}_{node.node_id}_{wave.get('wave_id', 'w')}"
        self.encounter = combat_mod.spawn_encounter(
            enc_id,
            node.depth,
            self.rng.stream("combat"),
            self.ruleset,
            node_id=node.node_id,
            monster_id=str(wave["monster_id"]),
            count=int(wave["count"]),
            speaker_cha=self.party.leader().abilities["cha"],
            party_has_light=self.turns.has_light(),
            custom_monsters=self.custom_monsters,
            fixed_weapon=wave.get("fixed_weapon"),
            fixed_hp=wave.get("fixed_hp"),
            reaction_override=wave.get("reaction"),
            distance_ft_override=wave.get("distance_ft"),
            surprise_override=surprise_override,
        )
        return self.encounter.observable_summary()

    def _spawn_wandering_if_triggered(self, turn_res: dict[str, Any], node: DungeonNode) -> dict[str, Any] | None:
        if not self.wandering_enabled or not turn_res.get("wandering_triggered") or self.party.phase != "dungeon":
            return None
        if self.encounter is not None and self.encounter.active:
            return None
        enc_id = f"W_{self.turns.campaign_turns_total}_{node.node_id}"
        self.encounter = combat_mod.spawn_encounter(
            enc_id,
            node.depth,
            self.rng.stream("combat"),
            self.ruleset,
            node_id=node.node_id,
            monster_id=self._test_hooks.get("wandering_monster_id"),
            count=self._test_hooks.get("wandering_count"),
            speaker_cha=self.party.leader().abilities["cha"],
            party_has_light=self.turns.has_light(),
        )
        return self.encounter.observable_summary()

    def _resolve_node_trap_on_entry(self, node: DungeonNode) -> dict[str, Any] | None:
        tr = node.trap
        if not tr or tr.get("triggered") or tr.get("disarmed"):
            return None
        tr["triggered"] = True
        hazard_id = tr.get("hazard")
        if tr["kind"] == "descending_lift_room":
            max_d = int(self.ruleset.dungeon_gen["max_supported_depth"])
            shift = 1 if node.depth < max_d else 0
            node.depth += shift
            self.turns.depth = node.depth
            return {"kind": tr["kind"], "descended_levels": shift, "new_depth": node.depth}

        if not hazard_id and not tr.get("save_category"):
            return {"kind": tr["kind"], "gas_effect": tr.get("gas_effect"), "saved": True, "damage": 0}

        victims = self.party.living_members()
        if not victims:
            return None
        victim = self.rng.stream("combat").choice(victims)
        category = str(tr.get("save_category") or self.ruleset.hazard_save(str(hazard_id)))
        if category == "evasion_or_death":
            roll = self.rng.stream("combat").randint(1, 6)
            fallen = roll <= 3
            dmg = roll_dice(str(tr.get("damage") or "1d6"), self.rng.stream("combat"))[0] if fallen else 0
            if dmg > 0:
                victim.apply_damage(dmg)
            return {
                "kind": tr["kind"],
                "victim_id": victim.actor_id,
                "roll": roll,
                "fallen": fallen,
                "damage": dmg,
                "victim_alive": victim.is_alive,
            }

        save_tn = self.ruleset.save_target(
            victim.char_class, victim.level, category, victim.active_elf_class(), elf_levels=victim.class_levels
        )
        roll = self.rng.stream("combat").randint(1, 20)
        saved = roll >= save_tn
        dmg = 0
        lethal_triggered = False
        if not saved:
            if hazard_id == "lethal_gas":
                dmg = victim.hp
                victim.apply_damage(dmg)
                lethal_triggered = True
            elif hazard_id == "sleep_gas":
                dur = self.rng.stream("combat").roll(6, 2)[0]
                victim.conditions["paralyzed_turns"] = max(int(victim.conditions.get("paralyzed_turns", 0)), dur)
            elif hazard_id == "blind_gas":
                victim.conditions["blind_turns"] = self.rng.stream("combat").randint(1, 6)
            elif tr.get("damage") and str(tr["damage"]) != "0":
                dmg = roll_dice(str(tr["damage"]), self.rng.stream("combat"))[0]
                victim.apply_damage(dmg)
        return {
            "kind": tr["kind"],
            "hazard": hazard_id,
            "victim_id": victim.actor_id,
            "category": category,
            "roll": roll,
            "target": save_tn,
            "saved": saved,
            "damage": dmg,
            "lethal_triggered": lethal_triggered,
            "victim_alive": victim.is_alive,
        }

    def _require_dungeon(self) -> None:
        if self.party.phase != "dungeon":
            raise PermissionError("Party is on the surface; call enter_dungeon first")

    def _require_no_active_encounter(self) -> None:
        if self.encounter is not None and self.encounter.active:
            raise PermissionError("Action unavailable while an active encounter is engaged; resolve or flee combat first")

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
                missile_weapon_id=args.get("missile_weapon_id"),
            )

        if action == "buy_gear":
            return self.party.buy_gear(
                str(args.get("actor_id", self.party.leader_id)),
                str(args["item_id"]),
                int(args.get("qty", 1)),
                self.ruleset,
            )

        if action == "set_elf_role":
            return self.party.set_elf_role(str(args["actor_id"]), str(args["role"]))

        if action == "prepare_spells":
            actor = self.party.actors[str(args["actor_id"])]
            return spells_mod.prepare_spells(actor, list(args["spell_ids"]), self.ruleset)

        if action == "level_up":
            return self.party.level_up(str(args["actor_id"]), self.rng.stream("world"), self.ruleset)

        if action == "rest_day":
            return self.turns.natural_heal_day(self.party, int(args.get("days", 1)), self.ruleset)

        if action == "promote_retainer":
            return self.party.promote_retainer(str(args["retainer_id"]))

        if action == "apply_heir":
            return self.party.apply_heir(
                str(args["heir_id"]),
                str(args["name"]),
                self.rng.stream("world"),
                self.ruleset,
                char_class=str(args.get("char_class", "fighting_man")),
            )

        if action == "enter_dungeon":
            if self.party.phase == "dungeon":
                return {"already_in_dungeon": True, "node_id": self.dungeon.current_node_id}
            if not self.party.living_members():
                raise ValueError("Cannot enter dungeon with no living members")
            self.party.phase = "dungeon"
            self.party.days_rested_consecutive = 0
            if not self.turns.has_light():
                self.turns.light_new_source(self.party, str(args.get("light_source", "torch")), self.ruleset)
            return {
                "phase": self.party.phase,
                "node_id": self.dungeon.current_node_id,
                "light_turns_remaining": self.turns.light_turns_remaining,
                "in_darkness": self.turns.is_in_darkness(),
            }

        if action == "light_source":
            lit = self.turns.light_new_source(self.party, str(args.get("source", "torch")), self.ruleset)
            return {"lit": lit, "light_source": self.turns.light_source, "light_turns_remaining": self.turns.light_turns_remaining}

        if action == "move_to":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            if cur.special_event and cur.special_event.get("kind") == "riddle_gate" and cur.special_event.get("blocks_exit_until_answered") and not cur.special_event.get("resolved"):
                raise PermissionError("Exit blocked until room riddle is answered; use answer_riddle")
            exit_id = args.get("exit_id")
            exit_idx = int(args["exit_index"]) if "exit_index" in args else None
            _, ex = self.dungeon.find_exit(cur, exit_id=exit_id, exit_index=exit_idx)
            door_state = ex.get("door_state", "open")
            if ex.get("is_door") and door_state == "stuck":
                raise PermissionError(f"Exit {ex['exit_id']} is stuck shut; force_door required")
            if ex.get("is_door") and door_state == "locked":
                raise PermissionError(f"Exit {ex['exit_id']} is locked; unlock_door required")
            if ex.get("is_door") and door_state == "barred":
                raise PermissionError(str(ex.get("blocked_reason") or f"Exit {ex['exit_id']} is barred from the far side"))
            if ex.get("target_id") is None and ex.get("blocked_reason"):
                raise PermissionError(str(ex["blocked_reason"]))
            if self.turns.is_in_darkness() and ex["target_id"] is None:
                raise PermissionError("Cannot map into unexplored territory without light")

            dest, first_visit = self.dungeon.move_through_exit(
                self.rng, self.ruleset, deck=self.deck, exit_id=exit_id, exit_index=exit_idx
            )
            ex["door_state"] = "open"
            self.turns.depth = dest.depth
            move_dist = int(ex.get("distance_ft") or dest.distance_ft)
            turn_cost = self.turns.move_turn_cost(move_dist, self.party, self.ruleset)
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                count=turn_cost,
                action="explore",
                wandering_enabled=self.wandering_enabled,
            )
            trap_outcome = None
            if first_visit and dest.trap and dest.trap.get("trigger_on", "enter_room") == "enter_room":
                trap_outcome = self._resolve_node_trap_on_entry(dest)

            spawned = None
            if dest.lingering_encounter is not None and dest.lingering_encounter.living_monsters():
                self.encounter = dest.lingering_encounter
                self.encounter.active = True
                dest.lingering_encounter = None
                spawned = self.encounter.observable_summary()
            elif dest.encounters:
                wave = next((w for w in dest.encounters if not w.get("spawned") and w.get("trigger", "on_enter") == "on_enter"), None)
                if wave is not None:
                    dest.monsters_spawned = True
                    spawned = self._spawn_module_wave(dest, wave)
            else:
                room_monsters = (first_visit and dest.contents_kind in ("monster_only", "monster_and_treasure") and not dest.monsters_spawned)
                if room_monsters or dest.wandering_on_entry:
                    dest.monsters_spawned = True
                    dest.wandering_on_entry = False
                    enc_id = f"E_{self.turns.campaign_turns_total}_{dest.node_id}"
                    self.encounter = combat_mod.spawn_encounter(
                        enc_id,
                        dest.depth,
                        self.rng.stream("combat"),
                        self.ruleset,
                        node_id=dest.node_id,
                        monster_id=self._test_hooks.get("room_monster_id"),
                        count=self._test_hooks.get("room_monster_count"),
                        speaker_cha=self.party.leader().abilities["cha"],
                        party_has_light=self.turns.has_light(),
                    )
                    spawned = self.encounter.observable_summary()
                else:
                    spawned = self._spawn_wandering_if_triggered(turn_res, dest)

            return {
                "node_id": dest.node_id,
                "label": dest.label,
                "depth": dest.depth,
                "kind": dest.kind,
                "contents": dest.contents_kind,
                "first_visit": first_visit,
                "trap_outcome": trap_outcome,
                "treasure_present": bool(dest.treasure and not dest.treasure.get("claimed")),
                "sealed_card_revealed": bool(first_visit and dest.sealed_card is not None),
                "cave_or_pool": dest.cave_or_pool,
                "turn": turn_res,
                "encounter": spawned,
            }

        if action == "take_treasure":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            if not cur.treasure or cur.treasure.get("claimed"):
                return {"taken": False, "reason": "no_unclaimed_treasure"}
            trap_outcome = None
            if cur.trap and cur.trap.get("trigger_on") == "take_treasure" and not cur.trap.get("triggered") and not cur.trap.get("disarmed"):
                trap_outcome = self._resolve_node_trap_on_entry(cur)
                if not self.party.living_members():
                    return {"taken": False, "trap_outcome": trap_outcome, "reason": "party_eliminated"}
            hoard = self.party.add_treasure_hoard(
                gp=int(cur.treasure.get("gp", 0)),
                ep=int(cur.treasure.get("ep", 0)),
                sp=int(cur.treasure.get("sp", 0)),
                cp=int(cur.treasure.get("cp", 0)),
                gems_count=int(cur.treasure.get("gems_count", 0)),
                gems_value_gp=int(cur.treasure.get("gems_value_gp", 0)),
                magic_items=list(cur.treasure.get("magic_items", [])),
                key_items=list(cur.treasure.get("key_items", [])),
            )
            cur.treasure["claimed"] = True
            res = {"taken": True, **hoard}
            if trap_outcome is not None:
                res["trap_outcome"] = trap_outcome
            return res

        if action == "disarm_trap":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            if not cur.trap or cur.trap.get("disarmed") or cur.trap.get("triggered"):
                return {"disarmed": False, "reason": "no_active_trap"}
            roll = self.rng.stream("dungeon").randint(1, 6)
            ok = roll <= 3
            if ok:
                cur.trap["disarmed"] = True
                return {"disarmed": True, "roll": roll}
            outcome = self._resolve_node_trap_on_entry(cur)
            return {"disarmed": False, "roll": roll, "triggered": outcome}

        if action == "search_room":
            self._require_dungeon()
            self._require_no_active_encounter()
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot search")
            cur = self.dungeon.current_node()
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="search",
                wandering_enabled=self.wandering_enabled,
            )
            found_texts: list[str] = []
            granted_items: list[str] = []
            need_roll = any(not cl.get("found") and not cl.get("auto_find", True) for cl in cur.search_clues) or any(
                ex["is_secret"] and not ex["secret_found"] for ex in cur.exits
            )
            secret_res = self.turns.check_search_secret(actor.char_class == "elf", self.rng.stream("dungeon"), self.ruleset) if need_roll else {"roll": None, "found": True}
            for cl in cur.search_clues:
                if cl.get("found"):
                    continue
                if cl.get("auto_find", True) or secret_res["found"]:
                    cl["found"] = True
                    found_texts.append(str(cl["text"]))
                    if cl.get("clue_id"):
                        self.discovered_clues.add(str(cl["clue_id"]))
                    item = cl.get("grants_item")
                    if item and item not in actor.items:
                        actor.items.append(str(item))
                        granted_items.append(str(item))
            revealed_exits = []
            if secret_res["found"]:
                for ex in cur.exits:
                    if ex["is_secret"] and not ex["secret_found"]:
                        ex["secret_found"] = True
                        revealed_exits.append(ex["exit_id"])
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {
                "found_clues": found_texts,
                "granted_items": granted_items,
                "revealed_exits": revealed_exits,
                "search_roll": secret_res["roll"],
                "turn": turn_res,
                "encounter": wand,
            }

        if action == "unlock_door":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            _, ex = self.dungeon.find_exit(cur, exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
            if ex.get("door_state") != "locked":
                return {"unlocked": False, "reason": "door_not_locked", "door_state": ex.get("door_state")}
            req_key = ex.get("requires_key")
            holder = next((a for a in self.party.living_members() if req_key and req_key in a.items), None)
            if req_key and holder is None:
                return {"unlocked": False, "reason": "missing_key", "required_key": req_key}
            ex["door_state"] = "open"
            target_id = ex.get("target_id")
            if target_id and target_id in self.dungeon.nodes:
                for rex in self.dungeon.nodes[target_id].exits:
                    if rex.get("target_id") == cur.node_id and rex.get("door_state") == "locked":
                        rex["door_state"] = "open"
            return {"unlocked": True, "exit_id": ex["exit_id"], "key_used": req_key}

        if action == "answer_riddle":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            ev = cur.special_event
            if not ev or ev.get("kind") != "riddle_gate":
                return {"answered": False, "reason": "no_riddle_in_room"}
            if ev.get("resolved"):
                return {"answered": False, "reason": "riddle_already_resolved"}
            raw_ans = str(args["answer"]).strip().lower()
            accepted = {str(a).strip().lower() for a in ev.get("accepted_answers", [])}
            correct = raw_ans in accepted
            ev["resolved"] = True
            effect = ev.get("on_correct" if correct else "on_wrong", "")
            treasure_change: dict[str, int] = {}
            if effect == "double_carried_treasure":
                treasure_change = self.party.double_carried_treasure()
            elif effect == "vanish_carried_treasure":
                treasure_change = self.party.vanish_carried_treasure()
            return {"answered": True, "correct": correct, "effect": effect, "treasure_change": treasure_change}

        if action == "use_item":
            if self.encounter is not None and self.encounter.active:
                raise PermissionError("During active combat, use items inside combat_round intents")
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot use items")
            item_id = str(args["item_id"])
            if item_id != "potion_healing":
                raise ValueError(f"Unsupported out-of-combat item: {item_id!r}")
            if item_id in actor.items:
                actor.items.remove(item_id)
            elif item_id in actor.magic_items:
                actor.magic_items.remove(item_id)
            else:
                raise ValueError(f"Actor {actor.actor_id!r} lacks {item_id!r}")
            amt = roll_dice("1d6+1", self.rng.stream("world"))[0]
            healed = actor.apply_heal(amt)
            return {"used": item_id, "actor_id": actor.actor_id, "roll": amt, "healed": healed, "hp": actor.hp, "max_hp": actor.max_hp}

        if action == "equip_weapon":
            if self.encounter is not None and self.encounter.active:
                raise PermissionError("During active combat, switch weapons inside combat_round intents")
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot equip weapons")
            new_wep = str(args["weapon_id"])
            if new_wep not in actor.items:
                raise ValueError(f"Actor {actor.actor_id!r} does not carry {new_wep!r}")
            if new_wep not in self.ruleset.combat["melee_weapons"]:
                raise ValueError(f"Unknown melee weapon: {new_wep!r}")
            allowed_wep = self.ruleset.class_spec(actor.char_class)["allowed_weapons"]
            if isinstance(allowed_wep, list) and new_wep not in allowed_wep:
                raise ValueError(f"{actor.char_class} cannot wield {new_wep}")
            actor.items.remove(new_wep)
            if not actor.weapon_broken and actor.weapon_id:
                actor.items.append(actor.weapon_id)
            actor.weapon_id = new_wep
            actor.weapon_broken = False
            actor.weapon_silver = False
            return {"actor_id": actor.actor_id, "weapon_id": actor.weapon_id, "items": list(actor.items)}

        if action == "search_secret":
            self._require_dungeon()
            self._require_no_active_encounter()
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot search")
            res = self.turns.check_search_secret(actor.char_class == "elf", self.rng.stream("dungeon"), self.ruleset)
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="search",
                wandering_enabled=self.wandering_enabled,
            )
            cur = self.dungeon.current_node()
            revealed = []
            if res["found"]:
                for ex in cur.exits:
                    if ex["is_secret"] and not ex["secret_found"]:
                        ex["secret_found"] = True
                        revealed.append(ex["exit_id"])
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {"search": res, "revealed_exits": revealed, "turn": turn_res, "encounter": wand}

        if action == "listen_door":
            self._require_dungeon()
            self._require_no_active_encounter()
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot listen")
            cur = self.dungeon.current_node()
            _, ex = self.dungeon.find_exit(cur, exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
            is_demi = actor.char_class in ("elf", "dwarf", "halfling")
            custom_clue = cur.listen_clues.get(ex["exit_id"])
            if custom_clue is not None and custom_clue.get("d6_max") is not None:
                roll = self.rng.stream("dungeon").randint(1, 6)
                res = {"roll": roll, "heard": roll <= int(custom_clue["d6_max"])}
            else:
                res = self.turns.check_listen(is_demi, self.rng.stream("dungeon"), self.ruleset)
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="listen",
                wandering_enabled=self.wandering_enabled,
            )
            sound_clue = None
            if res["heard"]:
                if custom_clue is not None:
                    sound_clue = str(custom_clue["text"])
                    if custom_clue.get("clue_id"):
                        self.discovered_clues.add(str(custom_clue["clue_id"]))
                else:
                    if ex["target_id"] is None:
                        adj = self.dungeon._generate_node(cur, ex, self.rng, self.ruleset)
                    else:
                        adj = self.dungeon.nodes[ex["target_id"]]
                    self.sensed_nodes.add(adj.node_id)
                    sound_clue = "faint_movement_or_chatter" if adj.contents_kind in ("monster_only", "monster_and_treasure") else "silence_and_drafts"
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {"listen": res, "exit_id": ex["exit_id"], "sound_clue": sound_clue, "turn": turn_res, "encounter": wand}

        if action == "force_door":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            _, ex = self.dungeon.find_exit(cur, exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
            if ex.get("unbashable") or ex.get("door_state") == "barred":
                res: dict[str, Any] = {"roll": None, "opened": False, "unbashable": True}
            else:
                res = self.turns.check_door_force(self.rng.stream("dungeon"), self.ruleset)
                if res["opened"]:
                    ex["door_state"] = "open"
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="force",
                loud_noise=True,
                wandering_enabled=self.wandering_enabled,
            )
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {"force_door": res, "exit_id": ex["exit_id"], "turn": turn_res, "encounter": wand}

        if action == "rest_turn":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="rest",
                wandering_enabled=self.wandering_enabled,
            )
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {"turn": turn_res, "encounter": wand}

        if action == "drop_containers":
            actor_id = str(args.get("actor_id", self.party.leader_id))
            dropped_cn = self.party.drop_containers(actor_id)
            return {"actor_id": actor_id, "dropped_cn": dropped_cn, "dungeon_loot_gp": self.party.dungeon_loot_value_gp()}

        if action == "parley":
            self._require_dungeon()
            if self.encounter is None or not self.encounter.active:
                raise ValueError("No active encounter to parley with")
            if self.encounter.reaction in ("hostile", "attack_immediate"):
                return {"parley": "refused_hostile", "reaction": self.encounter.reaction}
            roll = self.rng.stream("combat").randint(1, 6)
            peaceful = roll <= 4 or self.encounter.reaction in ("positive", "agreeable", "enthusiastic")
            if peaceful:
                self.encounter.active = False
            return {"parley": "truce" if peaceful else "stalled", "roll": roll, "encounter_active": self.encounter.active}

        if action == "combat_round":
            self._require_dungeon()
            if self.encounter is None or not self.encounter.active:
                raise ValueError("No active encounter for combat_round")
            before_slain = self.encounter.slain_xp
            intents = list(args.get("intents", []))
            res = combat_mod.resolve_combat_round(
                self.party, self.encounter, intents, self.turns, self.dungeon, self.rng, self.ruleset, sensed_nodes=self.sensed_nodes
            )
            self.party.pending_monster_xp += max(0, self.encounter.slain_xp - before_slain)
            if res.get("pursuit_exhaustion"):
                self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    action="flee",
                    pursuit_exhaustion=True,
                    wandering_enabled=self.wandering_enabled,
                )
            elif res.get("round_completed", 0) % int(self.ruleset.exploration["checks"]["extended_melee_noise_round"]) == 0:
                self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    action="combat",
                    loud_noise=True,
                    wandering_enabled=self.wandering_enabled,
                )
            if not self.encounter.active and self.party.living_members():
                cur = self.dungeon.current_node()
                if self.encounter.satiated and cur.alternate_treasure_on_satiate is not None and (not cur.treasure or not cur.treasure.get("claimed")):
                    cur.treasure = copy.deepcopy(cur.alternate_treasure_on_satiate)
                    res["alternate_treasure_activated"] = True
                next_wave = next(
                    (w for w in cur.encounters if not w.get("spawned") and w.get("trigger") == "after_previous_wave"),
                    None,
                )
                if next_wave is not None:
                    res["reinforcements"] = self._spawn_module_wave(cur, next_wave)
                    res["encounter_active"] = True
            return res

        if action == "cast_spell":
            actor = self.party.actors[str(args["actor_id"])]
            spell_id = str(args["spell_id"])
            if self.encounter is not None and self.encounter.active:
                raise PermissionError("During active combat, cast spells inside combat_round intents")
            res = spells_mod.resolve_spell_cast(
                actor,
                spell_id,
                list(args.get("target_ids", [])),
                None,
                self.party,
                self.turns,
                self.dungeon,
                self.rng,
                self.ruleset,
                reversed_mode=bool(args.get("reversed", False)),
                sensed_nodes=self.sensed_nodes,
            )
            if self.party.phase == "dungeon":
                turn_res = self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    action="spell",
                    wandering_enabled=self.wandering_enabled,
                )
                res["turn"] = turn_res
            return res

        if action == "oracle_yes_no":
            res = self.oracle.ask_yes_no(
                question=str(args["question"]),
                likelihood=str(args["likelihood"]),
                reason=str(args["reason"]),
                beneficiary=str(args["beneficiary"]),
                fact_key=str(args["fact_key"]),
                rng=self.rng.stream("oracle"),
                ruleset=self.ruleset,
                ability_shift=int(args.get("ability_shift", 0)),
            )
            comp = res.get("complication")
            if comp and self.party.phase == "dungeon":
                eff = comp.get("effect")
                if eff == "burn_light_1" and self.turns.light_turns_remaining > 0:
                    self.turns.light_turns_remaining -= 1
                elif eff == "extra_turn_1":
                    turn_res = self.turns.advance_turns(
                        self.party,
                        self.rng.stream("dungeon"),
                        self.ruleset,
                        action="oracle_delay",
                        wandering_enabled=self.wandering_enabled,
                    )
                    res["complication_turn"] = turn_res
                    self._spawn_wandering_if_triggered(turn_res, self.dungeon.current_node())
                elif eff == "loud_noise":
                    turn_res = self.turns.advance_turns(
                        self.party,
                        self.rng.stream("dungeon"),
                        self.ruleset,
                        action="oracle_noise",
                        loud_noise=True,
                        wandering_enabled=self.wandering_enabled,
                    )
                    res["complication_turn"] = turn_res
                    self._spawn_wandering_if_triggered(turn_res, self.dungeon.current_node())
            return res

        if action == "oracle_spark":
            return self.oracle.spark(self.rng.stream("oracle"), self.ruleset)

        if action == "return_to_surface":
            self._require_no_active_encounter()
            if self.party.phase == "dungeon" and self.dungeon.current_node_id not in self.dungeon.surface_exit_node_ids:
                exits_str = ", ".join(sorted(self.dungeon.surface_exit_node_ids))
                raise PermissionError(
                    f"Must return along explored exits to a surface exit ({exits_str}) before surfacing (at {self.dungeon.current_node_id})"
                )
            return self.party.return_to_surface(self.ruleset)

        raise ValueError(f"Unknown session action: {action!r}")

    def player_view(self) -> dict[str, Any]:
        """Sanitized detached public state masking hidden enemy stats, loyalty, and unrevealed cards."""
        cur = self.dungeon.current_node()
        visible_exits = [
            {
                "exit_id": ex["exit_id"],
                "wall": ex["wall"],
                "explored": ex["target_id"] is not None,
                "target_id": ex["target_id"] if (ex["target_id"] and self.dungeon.nodes[ex["target_id"]].visited) else None,
                "is_door": ex["is_door"],
                "door_state": ex.get("door_state", "open"),
                "is_stairs": ex.get("is_stairs", False),
                "stairs_delta_depth": ex.get("stairs_delta_depth", 0),
            }
            for ex in cur.exits
            if (not ex["is_secret"]) or ex["secret_found"]
        ]
        encounter_pub = self.encounter.observable_summary() if (self.encounter and self.encounter.active) else None
        room_treasure = None
        if cur.treasure and not cur.treasure.get("claimed"):
            room_treasure = {
                "gp": cur.treasure.get("gp", 0),
                "ep": cur.treasure.get("ep", 0),
                "sp": cur.treasure.get("sp", 0),
                "cp": cur.treasure.get("cp", 0),
                "gems_count": cur.treasure.get("gems_count", 0),
                "magic_items_count": len(cur.treasure.get("magic_items", [])),
                "key_items_count": len(cur.treasure.get("key_items", [])),
            }
        active_riddle = None
        if cur.special_event and cur.special_event.get("kind") == "riddle_gate" and not cur.special_event.get("resolved"):
            active_riddle = str(cur.special_event.get("prompt", ""))
        found_clues = [str(cl["text"]) for cl in cur.search_clues if cl.get("found")]
        return copy.deepcopy(
            {
                "phase": self.party.phase,
                "turn_num": self.turns.turn_num,
                "campaign_turns_total": self.turns.campaign_turns_total,
                "depth": self.turns.depth,
                "light_source": "magic" if (self.turns.permanent_light or self.turns.magic_light_turns > 0) else self.turns.light_source,
                "light_turns_remaining": self.turns.light_turns_remaining,
                "in_darkness": self.turns.is_in_darkness(),
                "rest_debt": self.turns.rest_debt,
                "fatigued": self.turns.is_fatigued(self.ruleset),
                "party_feet_per_turn": self.party.party_feet_per_turn(self.ruleset),
                "dungeon_loot_value_gp": self.party.dungeon_loot_value_gp(),
                "pending_monster_xp": self.party.pending_monster_xp,
                "surface_bank_gp": self.party.surface_bank_gp,
                "members": [a.public_summary(self.ruleset) for a in self.party.actors.values()],
                "current_room": {
                    "node_id": cur.node_id,
                    "label": cur.label,
                    "description_brief": cur.description_brief,
                    "surface_exit": cur.node_id in self.dungeon.surface_exit_node_ids,
                    "kind": cur.kind,
                    "shape": cur.shape,
                    "size_ft": [cur.width_ft, cur.height_ft],
                    "distance_ft": cur.distance_ft,
                    "visible_exits": visible_exits,
                    "found_clues": found_clues,
                    "active_riddle": active_riddle,
                    "unclaimed_treasure": room_treasure,
                    "cave_or_pool": cur.cave_or_pool,
                },
                "ascii_map": render_ascii_map(self.dungeon, depth=cur.depth, include_unvisited=False),
                "active_encounter": encounter_pub,
                "sealed_commitments": [c["sha256"] for c in self.deck.commitments],
                "revealed_cards": list(self.deck.revealed),
            }
        )

    def referee_view(self, node_id: str | None = None) -> dict[str, Any]:
        """Bounded sensed clues unlocked via divination spells or door listening (no unrevealed cards)."""
        unlocked = {}
        targets = [node_id] if node_id else sorted(self.sensed_nodes)
        for nid in targets:
            if nid not in self.sensed_nodes or nid not in self.dungeon.nodes:
                continue
            n = self.dungeon.nodes[nid]
            unlocked[nid] = {
                "kind": n.kind,
                "depth": n.depth,
                "contents_kind": n.contents_kind,
                "has_unclaimed_treasure": bool(n.treasure and not n.treasure.get("claimed")),
                "has_trap": bool(n.trap and not n.trap.get("disarmed")),
            }
        return {"sensed_nodes": unlocked}


def audit_session(ledger: Ledger, deck: SealedDeck | None = None) -> dict[str, Any]:
    """Audit ledger continuity and enforce 8-guardrail semantic verification."""
    chain_errors = ledger.verify_chain()
    has_genesis = bool(ledger.events and ledger.events[0].kind == "session_init")
    oracle_rows = [ev.payload["result"] for ev in ledger.events if ev.kind == "oracle_yes_no"]
    dup_attempts = sum(1 for ev in ledger.events if ev.kind == "refused_oracle_duplicate")

    favorable = {"likely", "very_likely", "practically_certain"}
    party_rows = [r for r in oracle_rows if r.get("beneficiary") == "party"]
    party_fav = sum(1 for r in party_rows if r.get("likelihood") in favorable)
    party_ratio = (party_fav / len(party_rows)) if party_rows else 0.0
    yes_ratio = (sum(1 for r in oracle_rows if r.get("outcome") in ("yes", "yes_but")) / len(oracle_rows)) if oracle_rows else 0.0

    turns = [ev.payload["result"].get("turn", {}).get("campaign_turns_total") for ev in ledger.events if "turn" in ev.payload.get("result", {})]
    turn_monotonic = all(turns[i] <= turns[i + 1] for i in range(len(turns) - 1)) if turns else True

    # Verify reaction logged at every spawned encounter & no illegal errors slipped through
    reaction_ok = True
    for ev in ledger.events:
        enc = ev.payload.get("result", {}).get("encounter")
        if isinstance(enc, dict) and not enc.get("reaction"):
            reaction_ok = False

    reveals_valid = True
    if deck is not None:
        reveals_valid = all(deck.verify_reveal(rec) for rec in deck.revealed)

    dead_guard_ok = not any(ev.payload.get("result", {}).get("error") == "dead_actor_acted" for ev in ledger.events)

    return {
        "events_count": len(ledger),
        "has_genesis": has_genesis,
        "chain_valid": len(chain_errors) == 0,
        "chain_errors": chain_errors,
        "turn_monotonic": turn_monotonic,
        "reaction_before_combat_ok": reaction_ok,
        "dead_actor_guard_ok": dead_guard_ok,
        "sealed_reveals_valid": reveals_valid,
        "oracle_queries": len(oracle_rows),
        "duplicate_fact_key_attempts": dup_attempts,
        "party_favorable_ratio": round(party_ratio, 3),
        "overall_yes_ratio": round(yes_ratio, 3),
        "oracle_skew_warning": (len(party_rows) >= 5 and party_ratio > 0.75) or (len(oracle_rows) >= 8 and yes_ratio > 0.8),
        "tail_hash": ledger.tail_hash(),
    }


def replay_from_ledger(
    jsonl_text: str,
    ruleset: Ruleset | None = None,
    sealed_cards: list[dict[str, Any]] | None = None,
    sealed_salts: list[str] | None = None,
    deck_secret: str = "default-demo-deck",
    module_spec: dict[str, Any] | None = None,
) -> tuple[RefereeSession, list[dict[str, Any]]]:
    """Reconstruct session deterministically from a saved JSONL ledger."""
    imported = Ledger.from_jsonl(jsonl_text, verify=True)
    if not imported.events or imported.events[0].kind != "session_init":
        raise ValueError("Ledger missing session_init genesis event")
    genesis_params = imported.events[0].payload["params"]
    rs = ruleset or Ruleset.load()
    if genesis_params.get("ruleset_hash") != rs.content_hash:
        raise ValueError("Ruleset hash mismatch during ledger replay")
    expected_mhash = canonical_module_hash(module_spec) if module_spec is not None else None
    if genesis_params.get("module_hash") != expected_mhash:
        raise ValueError("Module hash mismatch during ledger replay")

    session = RefereeSession(
        master_seed=genesis_params["master_seed"],
        ruleset=rs,
        party_spec=genesis_params["party_spec"],
        sealed_cards=sealed_cards,
        sealed_salts=sealed_salts,
        deck_secret=deck_secret,
        test_hooks=genesis_params.get("test_hooks"),
        module_spec=module_spec,
        _from_replay=False,
    )
    outputs = []
    for ev in imported.events[1:]:
        if ev.kind == "refused_oracle_duplicate":
            out = session.dispatch(ev.command_id, "oracle_yes_no", ev.payload["params"])
        else:
            out = session.dispatch(ev.command_id, ev.kind, ev.payload["params"])
        outputs.append(out)
    if session.ledger.tail_hash() != imported.tail_hash():
        raise ValueError(f"Replay tail hash {session.ledger.tail_hash()} != imported {imported.tail_hash()}")
    return session, outputs


def replay(
    master_seed: int | str,
    commands: list[dict[str, Any]],
    ruleset: Ruleset | None = None,
    party_spec: list[dict[str, Any]] | None = None,
    sealed_cards: list[dict[str, Any]] | None = None,
    sealed_salts: list[str] | None = None,
    deck_secret: str = "default-demo-deck",
    module_spec: dict[str, Any] | None = None,
) -> tuple[RefereeSession, list[dict[str, Any]]]:
    session = RefereeSession(
        master_seed=master_seed,
        ruleset=ruleset,
        party_spec=party_spec,
        sealed_cards=sealed_cards,
        sealed_salts=sealed_salts,
        deck_secret=deck_secret,
        module_spec=module_spec,
    )
    outputs = [session.dispatch(cmd["command_id"], cmd["action"], cmd.get("params")) for cmd in commands]
    return session, outputs
