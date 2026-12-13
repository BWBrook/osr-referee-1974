"""Atomic RefereeSession dispatch, visibility filtering, 8-guardrail audit, and ledger replay."""

from __future__ import annotations

import copy
from typing import Any

from . import combat as combat_mod
from . import spells as spells_mod
from .dice import RngBank, roll_dice
from .dungeon import DungeonGraph, DungeonNode, SealedDeck
from .exploration import TurnState
from .ledger import Ledger
from .mapping import render_ascii_map
from .module import (
    canonical_module_hash,
    canonical_world_state_hash,
    validate_module_spec,
    validate_world_state_spec,
)
from .oracle import DuplicateFactKeyError, Oracle
from .party import Actor, Party, build_starter_actor, starter_kit_cost_gp
from .rules import Ruleset

_DISALLOWED_PUBLIC_KEYS = {"force_monster_id", "force_count", "damage", "range_ft", "loud_noise"}
_ALLOWED_NOTE_SCOPES = ("room", "npc", "faction", "rumor", "spark", "session")
_ALLOWED_NOTE_VISIBILITIES = ("public", "referee")
_ALLOWED_NOTE_STATUSES = ("active", "resolved")
_MAX_NOTE_TEXT_LEN = 1000
_MAX_NOTE_TITLE_LEN = 120
_UNSET = object()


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
        world_state: dict[str, Any] | None = None,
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
        self.world_state = copy.deepcopy(validate_world_state_spec(world_state)) if world_state is not None else None
        self.world_state_hash = canonical_world_state_hash(self.world_state) if self.world_state is not None else None
        self.custom_monsters = copy.deepcopy(self.module_spec.get("custom_monsters", {})) if self.module_spec else {}
        self.wandering_enabled = bool(self.module_spec.get("wandering_enabled", True)) if self.module_spec else True

        world_rng = self.rng.stream("world")
        rolled_gp = roll_dice(
            self.ruleset.classes["retainers"]["starting_gold_dice"], world_rng
        )[0] * int(self.ruleset.classes["retainers"]["starting_gold_mult"])

        if party_spec:
            self._party_spec = copy.deepcopy(party_spec)
            actors: list[Actor] = []
            for idx, pspec in enumerate(self._party_spec):
                wep_val = pspec["weapon_id"] if "weapon_id" in pspec else "sword"
                actors.append(
                    build_starter_actor(
                        actor_id=str(pspec.get("actor_id", f"pc_{idx + 1}")),
                        name=str(pspec.get("name", f"Adventurer {idx + 1}")),
                        char_class=str(pspec.get("char_class", "fighting_man")),
                        rng=world_rng,
                        ruleset=self.ruleset,
                        armor_type=str(pspec.get("armor_type", "plate_shield")),
                        weapon_id=wep_val,
                        missile_weapon_id=pspec.get("missile_weapon_id"),
                        alignment=str(pspec.get("alignment", "law")),
                        xp_target_class=pspec.get("xp_target_class"),
                        abilities=pspec.get("abilities"),
                        is_retainer=bool(pspec.get("is_retainer", False)),
                        items=pspec.get("items"),
                        oil_flasks=pspec.get("oil_flasks"),
                        torches=pspec.get("torches"),
                        has_lantern=pspec.get("has_lantern"),
                        monthly_wage_gp=int(pspec.get("monthly_wage_gp", 0)),
                        treasure_share_ratio=float(pspec.get("treasure_share_ratio", 0.0)),
                        level=int(pspec.get("level", 1)),
                        xp=int(pspec.get("xp", 0)),
                        hp=pspec.get("hp"),
                        max_hp=pspec.get("max_hp"),
                        posture=str(pspec.get("posture", "front")),
                    )
                )
            kit_paid = all(bool(p.get("kit_paid", False)) for p in self._party_spec)
            if kit_paid:
                kit_cost_gp = 0
                starting_gp = int(self._party_spec[0].get("starting_gp", 0))
            else:
                kit_cost_gp = starter_kit_cost_gp(actors[0], self.ruleset)
                starting_gp = max(0, rolled_gp - kit_cost_gp)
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
            kit_cost_gp = starter_kit_cost_gp(leader, self.ruleset)
            starting_gp = max(0, rolled_gp - kit_cost_gp)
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
        self.situational_mods: list[dict[str, Any]] = []
        self.notes: list[dict[str, Any]] = []
        self.adjudications: list[dict[str, Any]] = []

        if self.world_state is not None:
            self._apply_world_state(self.world_state)
            starting_gp = self.party.surface_bank_gp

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
            if self.world_state is not None:
                init_params["world_state_id"] = str(self.world_state.get("state_id", "custom_world_state"))
                init_params["world_state_hash"] = self.world_state_hash
            if self._test_hooks:
                init_params["test_hooks"] = copy.deepcopy(self._test_hooks)
            actor_rolls = {
                a.actor_id: {"abilities": dict(a.abilities), "hp": a.hp, "hp_rolls": list(a.hp_rolls)}
                for a in self.party.actors.values()
            }
            self.ledger.append(
                "session_init",
                "session_init",
                {
                    "params": init_params,
                    "result": {
                        "ok": True,
                        "starting_gp": starting_gp,
                        "starting_gp_rolled": rolled_gp,
                        "kit_cost_gp": kit_cost_gp,
                        "leader_id": self.party.leader_id,
                        "actor_rolls": actor_rolls,
                        "initial_notes_count": len(self.notes),
                    },
                },
            )

    def _apply_world_state(self, ws: dict[str, Any]) -> None:
        if "surface_bank_gp" in ws:
            self.party.surface_bank_gp = max(0, int(ws["surface_bank_gp"]))
        for cid in ws.get("discovered_clues", []):
            self.discovered_clues.add(str(cid))
        for nid, nspec in ws.get("nodes", {}).items():
            if nid not in self.dungeon.nodes:
                raise ValueError(f"world_state references unknown node_id {nid!r}")
            node = self.dungeon.nodes[nid]
            if nspec.get("visited"):
                node.visited = True
                if nid not in self.dungeon.visited_order:
                    self.dungeon.visited_order.append(nid)
            trav_set = {str(e) for e in nspec.get("traversed_exits", [])}
            if trav_set:
                for ex in node.exits:
                    if ex["exit_id"] in trav_set:
                        ex["traversed"] = True
            res_waves = {str(w) for w in nspec.get("resolved_waves", [])}
            if res_waves:
                for w in node.encounters:
                    if str(w.get("wave_id", "")) in res_waves:
                        w["spawned"] = True
                if all(w.get("spawned") for w in node.encounters):
                    node.monsters_spawned = True
            if nspec.get("treasure_claimed") and node.treasure is not None:
                node.treasure["claimed"] = True
            if "treasure_guarded_by_truce" in nspec:
                node.treasure_guarded_by_truce = bool(nspec["treasure_guarded_by_truce"])
            if nspec.get("special_event_resolved") and node.special_event is not None:
                node.special_event["resolved"] = True
            if nspec.get("trap_disarmed") and node.trap is not None:
                node.trap["disarmed"] = True
            found_set = {str(c) for c in nspec.get("found_clues", [])}
            if found_set:
                for cl in node.search_clues:
                    if str(cl.get("clue_id", "")) in found_set:
                        cl["found"] = True
                        self.discovered_clues.add(str(cl["clue_id"]))
            for txt_key in ("read_aloud", "description_brief", "referee_notes"):
                if txt_key in nspec:
                    setattr(node, txt_key, str(nspec[txt_key]))
        if "starting_node_id" in ws:
            snid = str(ws["starting_node_id"])
            if snid not in self.dungeon.nodes:
                raise ValueError(f"world_state starting_node_id {snid!r} not in nodes")
            self.dungeon.current_node_id = snid
            self.dungeon.nodes[snid].visited = True
            self.turns.depth = self.dungeon.nodes[snid].depth
        if isinstance(ws.get("formation"), dict):
            fm = ws["formation"]
            self.party.set_formation(
                order=fm.get("order"),
                postures=fm.get("postures"),
                current_node_id=self.dungeon.current_node_id,
            )
        for nspec in ws.get("initial_notes", []):
            scope = str(nspec.get("scope", "session")).strip().lower()
            visibility = str(nspec.get("visibility", "referee")).strip().lower()
            status = str(nspec.get("status", "active")).strip().lower()
            if scope not in _ALLOWED_NOTE_SCOPES or visibility not in _ALLOWED_NOTE_VISIBILITIES or status not in _ALLOWED_NOTE_STATUSES:
                raise ValueError("Invalid note field in world_state initial_notes")
            node_ref = nspec.get("node_id")
            if node_ref is not None and str(node_ref) not in self.dungeon.nodes:
                raise ValueError(f"world_state note references unknown node_id {node_ref!r}")
            self.notes.append(
                {
                    "note_id": f"N{len(self.notes) + 1:03d}",
                    "scope": scope,
                    "visibility": visibility,
                    "status": status,
                    "node_id": str(node_ref) if node_ref is not None else None,
                    "title": str(nspec.get("title", "")).strip(),
                    "text": str(nspec["text"]).strip(),
                    "tags": [str(t).strip().lower() for t in nspec.get("tags", []) if str(t).strip()],
                    "supersedes": None,
                    "phase": "surface",
                    "turn_num": 0,
                    "campaign_turns_total": 0,
                }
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
            "situational_mods": copy.deepcopy(self.situational_mods),
            "notes": copy.deepcopy(self.notes),
            "adjudications": copy.deepcopy(self.adjudications),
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
        self.situational_mods = snap["situational_mods"]
        self.notes = snap["notes"]
        self.adjudications = snap["adjudications"]

    def _active_notes(
        self,
        *,
        visibility: str | None = None,
        node_id: Any = _UNSET,
        exclude_node_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        superseded = {str(n["supersedes"]) for n in self.notes if n.get("supersedes")}
        out: list[dict[str, Any]] = []
        for note in self.notes:
            if note["note_id"] in superseded:
                continue
            if visibility is not None and note["visibility"] != visibility:
                continue
            if status is not None and note.get("status", "active") != status:
                continue
            if node_id is not _UNSET and note.get("node_id") != node_id:
                continue
            if exclude_node_id is not None and note.get("node_id") == exclude_node_id:
                continue
            out.append(copy.deepcopy(note))
        return out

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

    def _matching_wave(self, node: DungeonNode, trigger_name: str) -> dict[str, Any] | None:
        for w in node.encounters:
            if w.get("spawned"):
                continue
            trig = w.get("trigger", "on_enter")
            if (isinstance(trig, list) and trigger_name in trig) or trig == trigger_name:
                return w
        return None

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
            mindless_override=wave.get("mindless_override"),
        )
        return self.encounter.observable_summary(self.party, self.ruleset)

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
        return self.encounter.observable_summary(self.party, self.ruleset)

    def _resolve_node_trap_on_entry(
        self,
        node: DungeonNode,
        target_actor_id: str | None = None,
    ) -> dict[str, Any] | None:
        tr = node.trap
        if not tr or tr.get("triggered") or tr.get("disarmed"):
            return None
        tr["triggered"] = True
        tr["discovered"] = True
        hazard_id = tr.get("hazard")
        if tr["kind"] == "descending_lift_room":
            max_d = int(self.ruleset.dungeon_gen["max_supported_depth"])
            shift = 1 if node.depth < max_d else 0
            node.depth += shift
            self.turns.depth = node.depth
            return {"kind": tr["kind"], "descended_levels": shift, "new_depth": node.depth}

        if not hazard_id and not tr.get("save_category"):
            return {"kind": tr["kind"], "gas_effect": tr.get("gas_effect"), "saved": True, "damage": 0}

        if target_actor_id is not None:
            if target_actor_id not in self.party.actors:
                raise ValueError(f"Unknown target actor_id: {target_actor_id!r}")
            victim = self.party.actors[target_actor_id]
            if not victim.is_alive:
                raise ValueError(f"Dead actor {target_actor_id!r} cannot trigger trap")
        else:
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
            self.turns.sync_light_carrier_death(self.party, node.node_id)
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
        self.turns.sync_light_carrier_death(self.party, node.node_id)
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

    def _mark_trap_discovered_on_examine(self, cur: DungeonNode, fid: str, desc: str) -> None:
        if cur.trap and not cur.trap.get("discovered") and not cur.trap.get("disarmed") and not cur.trap.get("triggered"):
            low_fid = fid.lower()
            low_desc = desc.lower()
            if (
                fid in cur.trap.get("reveal_on_examine", [])
                or any(tok in low_fid for tok in ("chest", "trap", "wire", "lock", "box"))
                or any(tok in low_desc for tok in ("wire", "trap", "needle", "blade", "spring"))
            ):
                cur.trap["discovered"] = True

    def _validate_party_turn_args(self, args: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        self._require_dungeon()
        self._require_no_active_encounter()
        decls = args.get("declarations")
        if not isinstance(decls, list) or not decls:
            raise ValueError("party_turn requires a non-empty 'declarations' list")
        cur = self.dungeon.current_node()
        seen_actors: set[str] = set()
        search_count = 0
        needs_turn = False
        allowed_tasks = {"examine", "listen", "search_room", "search_secret", "guard", "wait"}
        for d in decls:
            if not isinstance(d, dict) or "actor_id" not in d or "task" not in d:
                raise ValueError("Each party_turn declaration requires 'actor_id' and 'task'")
            aid = str(d["actor_id"])
            if aid in seen_actors:
                raise ValueError(f"Duplicate actor_id {aid!r} in party_turn")
            seen_actors.add(aid)
            actor = self.party.actors[aid]
            if not actor.is_alive:
                raise ValueError(f"Dead actor {aid!r} cannot act in party_turn")
            task = str(d["task"]).strip().lower()
            if task not in allowed_tasks:
                raise ValueError(f"Unknown party_turn task {task!r}")
            if task == "examine" and "feature_id" not in d:
                raise ValueError(f"examine task for {aid!r} requires 'feature_id'")
            if task in ("search_room", "search_secret"):
                search_count += 1
                if search_count > 1:
                    raise ValueError("Only one actor may perform search_room / search_secret per party_turn")
                needs_turn = True
            elif task == "listen":
                if d.get("exit_id") is not None or d.get("exit_index") is not None:
                    self.dungeon.find_exit(cur, exit_id=d.get("exit_id"), exit_index=d.get("exit_index"))
                needs_turn = True
        return decls, needs_turn

    def _validate_adjudicate_args(self, args: dict[str, Any]) -> tuple[str, str, str, dict[str, Any], str]:
        raw_ruling = args.get("ruling")
        raw_reason = args.get("reason")
        raw_auth = args.get("authority", "referee_judgment")
        if not isinstance(raw_ruling, str) or not raw_ruling.strip():
            raise ValueError("adjudicate requires a non-empty 'ruling' string")
        if not isinstance(raw_reason, str) or not raw_reason.strip():
            raise ValueError("adjudicate requires a non-empty 'reason' string")
        if not isinstance(raw_auth, str) or not raw_auth.strip():
            raise ValueError("adjudicate requires a non-empty 'authority' string")

        res_spec = args.get("resolution") or {"kind": "automatic"}
        if not isinstance(res_spec, dict):
            raise ValueError("adjudicate 'resolution' must be an object")
        r_kind = str(res_spec.get("kind", "automatic")).strip().lower()
        if r_kind == "automatic":
            pass
        elif r_kind == "d6":
            tmax = int(res_spec.get("target_max", 3))
            if tmax < 1 or tmax > 6:
                raise ValueError("d6 resolution target_max must be 1..6")
        elif r_kind == "ability_check":
            aid = str(res_spec.get("actor_id", self.party.leader_id))
            actor = self.party.actors[aid]
            ab = str(res_spec["ability"]).strip().lower()
            if ab not in actor.abilities:
                raise ValueError(f"Unknown ability {ab!r}")
        elif r_kind == "save":
            aid = str(res_spec.get("actor_id", self.party.leader_id))
            actor = self.party.actors[aid]
            cat = str(res_spec["category"])
            self.ruleset.save_target(actor.char_class, actor.level, cat, actor.active_elf_class(), elf_levels=actor.class_levels)
        elif r_kind == "oracle":
            for req in ("question", "likelihood", "beneficiary", "fact_key"):
                if not str(res_spec.get(req, "")).strip():
                    raise ValueError(f"oracle resolution requires {req!r}")
        else:
            raise ValueError(f"Unsupported adjudicate resolution kind: {r_kind!r}")

        allowed_eff = {
            "disengage_encounter",
            "satiated",
            "set_distance",
            "set_posture",
            "consume_item",
            "advance_turns",
            "record_note",
            "set_monster_prone",
            "set_next_attack_mod",
            "advance_combat_round",
        }
        for eff_key in ("on_success", "on_failure"):
            eff = args.get(eff_key, {})
            if eff is None:
                eff = {}
            if not isinstance(eff, dict):
                raise ValueError(f"adjudicate '{eff_key}' must be an object")
            bad_eff = sorted(set(eff.keys()) - allowed_eff)
            if bad_eff:
                raise ValueError(f"Unsupported adjudicate effect key(s): {bad_eff}")
            if "consume_item" in eff and not isinstance(eff["consume_item"], dict):
                raise ValueError(f"adjudicate '{eff_key}.consume_item' must be an object")
            if "set_posture" in eff:
                pspec = eff["set_posture"]
                if not isinstance(pspec, dict) or "actor_id" not in pspec or "posture" not in pspec:
                    raise ValueError(f"adjudicate '{eff_key}.set_posture' requires 'actor_id' and 'posture'")
            if "set_distance" in eff:
                int(eff["set_distance"])
            if "advance_turns" in eff:
                int(eff["advance_turns"])
            if "set_monster_prone" in eff:
                mpr = eff["set_monster_prone"]
                if not isinstance(mpr, dict) or "target_id" not in mpr:
                    raise ValueError(f"adjudicate '{eff_key}.set_monster_prone' requires 'target_id'")
                int(mpr.get("rounds", 1))
            if "set_next_attack_mod" in eff:
                nmod = eff["set_next_attack_mod"]
                if not isinstance(nmod, dict) or "mod" not in nmod or ("actor_id" not in nmod and "target_id" not in nmod):
                    raise ValueError(f"adjudicate '{eff_key}.set_next_attack_mod' requires 'mod' and 'actor_id' or 'target_id'")
                int(nmod["mod"])
        return raw_ruling.strip(), raw_reason.strip(), raw_auth.strip(), res_spec, r_kind

    def _validate_dry_run_preconditions(self, action: str, args: dict[str, Any]) -> None:
        """Validate RNG/secret-bearing actions strictly without mutating state or rolling dice."""
        if action in ("search_room", "search_secret", "listen", "listen_door"):
            self._require_dungeon()
            self._require_no_active_encounter()
            aid = str(args.get("actor_id", self.party.leader_id))
            actor = self.party.actors[aid]
            if not actor.is_alive:
                raise ValueError(f"Dead actor {aid!r} cannot act")
            if action in ("listen", "listen_door") and (args.get("exit_id") is not None or args.get("exit_index") is not None):
                self.dungeon.find_exit(self.dungeon.current_node(), exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
        elif action == "force_door":
            self._require_dungeon()
            self._require_no_active_encounter()
            self.dungeon.find_exit(self.dungeon.current_node(), exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
        elif action == "disarm_trap":
            self._require_dungeon()
            self._require_no_active_encounter()
            living = self.party.living_members()
            if not living:
                raise ValueError("Dead party cannot disarm traps")
            aid = str(args["actor_id"]) if args.get("actor_id") is not None else (
                self.party.leader().actor_id if self.party.leader().is_alive else living[0].actor_id
            )
            if not self.party.actors[aid].is_alive:
                raise ValueError(f"Dead actor {aid!r} cannot disarm traps")
        elif action == "take_treasure":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            if cur.treasure_guarded_by_truce:
                raise PermissionError("Monsters hold this chamber under truce; defeat or drive them off before looting")
            if args.get("carrier_id") is not None:
                cid = str(args["carrier_id"])
                if not self.party.actors[cid].is_alive:
                    raise ValueError(f"Carrier {cid!r} must be a living party member")
        elif action == "loot_fallen":
            self._require_dungeon()
            self._require_no_active_encounter()
            from_id = str(args["from_actor_id"])
            to_id = str(args.get("to_actor_id", self.party.leader_id))
            if self.party.actors[from_id].is_alive:
                raise ValueError(f"Actor {from_id!r} is still alive")
            if not self.party.actors[to_id].is_alive:
                raise ValueError(f"Dead actor {to_id!r} cannot loot")
        elif action == "rest_turn":
            self._require_dungeon()
            self._require_no_active_encounter()
        elif action == "use_item":
            if self.encounter is not None and self.encounter.active:
                raise PermissionError("During active combat, use items inside combat_round intents")
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot use items")
            item_id = str(args["item_id"])
            if item_id != "potion_healing":
                raise ValueError(f"Unsupported out-of-combat item: {item_id!r}")
            if item_id not in actor.items and item_id not in actor.magic_items:
                raise ValueError(f"Actor {actor.actor_id!r} lacks {item_id!r}")
        elif action == "cast_spell":
            if self.encounter is not None and self.encounter.active:
                raise PermissionError("During active combat, cast spells inside combat_round intents")
            actor = self.party.actors[str(args["actor_id"])]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot cast spells")
            sid = str(args["spell_id"])
            self.ruleset.spell(sid)
        elif action == "parley":
            self._require_dungeon()
            if self.encounter is None or not self.encounter.active:
                raise ValueError("No active encounter to parley with")
            s_mod = int(args.get("situational_mod", 0))
            if s_mod < -2 or s_mod > 2:
                raise ValueError("situational_mod must be within [-2, +2]")
            if s_mod != 0 and not str(args.get("reason", "")).strip():
                raise ValueError("Non-zero situational_mod requires a logged reason")
        elif action == "oracle_yes_no":
            for req in ("question", "likelihood", "reason", "beneficiary", "fact_key"):
                if not str(args.get(req, "")).strip():
                    raise ValueError(f"oracle_yes_no requires {req!r}")
            if str(args["likelihood"]) not in self.ruleset.oracles["yes_no_d20"]:
                raise ValueError(f"Unknown likelihood: {args['likelihood']!r}")
            if str(args["fact_key"]).strip() in {r["fact_key"] for r in self.oracle.history}:
                raise DuplicateFactKeyError(f"fact_key {args['fact_key']!r} already queried")
        elif action == "oracle_spark":
            pass
        elif action == "answer_riddle":
            self._require_dungeon()
            self._require_no_active_encounter()
            if "answer" not in args:
                raise ValueError("answer_riddle requires 'answer'")
        elif action == "add_retainer":
            if self.party.phase != "surface":
                raise PermissionError("Retainers can only be recruited at the surface")
            rid = str(args["retainer_id"])
            if not str(args.get("name", "")).strip():
                raise ValueError("add_retainer requires 'name'")
            if rid in self.party.actors or rid in self.party.attempted_hires or rid in self.party.pending_hires:
                raise ValueError(f"Duplicate or already attempted retainer {rid!r}")
        elif action == "sweeten_hire":
            if self.party.phase != "surface":
                raise PermissionError("Retainers can only be recruited at the surface")
            rid = str(args["retainer_id"])
            if rid not in self.party.pending_hires:
                raise ValueError(f"No open Uncertain hiring negotiation for {rid!r}")
            int(args["offer_gp"])
        elif action == "level_up":
            self.party.actors[str(args["actor_id"])]
        elif action == "apply_heir":
            str(args["heir_id"])
            str(args["name"])

    def _execute(self, action: str, args: dict[str, Any]) -> dict[str, Any]:
        if action == "add_retainer":
            s_mod = int(args.get("situational_mod", 0))
            reason = str(args.get("reason", ""))
            res = self.party.hire_retainer(
                retainer_id=str(args["retainer_id"]),
                name=str(args["name"]),
                char_class=str(args.get("char_class", "fighting_man")),
                rng=self.rng.stream("world"),
                ruleset=self.ruleset,
                free_starter=bool(args.get("free_starter", False)),
                armor_type=str(args.get("armor_type", "chain_shield")),
                weapon_id=str(args.get("weapon_id", "spear")),
                missile_weapon_id=args.get("missile_weapon_id"),
                offer_gp=int(args["offer_gp"]) if "offer_gp" in args else None,
                monthly_wage_gp=int(args["monthly_wage_gp"]) if "monthly_wage_gp" in args else None,
                treasure_share_ratio=float(args["treasure_share_ratio"]) if "treasure_share_ratio" in args else None,
                situational_mod=s_mod,
                reason=reason,
            )
            if s_mod != 0:
                self.situational_mods.append({"action": action, "mod": s_mod, "reason": reason})
            return res

        if action == "sweeten_hire":
            s_mod = int(args.get("situational_mod", 0))
            reason = str(args.get("reason", ""))
            res = self.party.sweeten_hire(
                retainer_id=str(args["retainer_id"]),
                offer_gp=int(args["offer_gp"]),
                rng=self.rng.stream("world"),
                ruleset=self.ruleset,
                situational_mod=s_mod,
                reason=reason,
            )
            if s_mod != 0:
                self.situational_mods.append({"action": action, "mod": s_mod, "reason": reason})
            return res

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
            entry_id = args.get("entry_node_id")
            if entry_id is not None:
                entry_id = str(entry_id)
                if entry_id not in self.dungeon.surface_exit_node_ids:
                    raise PermissionError(f"Node {entry_id!r} is not a valid surface entrance")
                self.dungeon.enter_node(self.dungeon.nodes[entry_id], deck=None)
                self.turns.depth = self.dungeon.current_node().depth
            self.party.phase = "dungeon"
            self.party.days_rested_consecutive = 0
            for actor in self.party.living_members():
                actor.shaken_fled = False
            if not self.turns.has_light():
                self.turns.light_new_source(self.party, str(args.get("light_source", "torch")), self.ruleset)
            return {
                "phase": self.party.phase,
                "node_id": self.dungeon.current_node_id,
                "light_source": self.turns.light_source,
                "light_turns_remaining": self.turns.light_turns_remaining,
                "light_carrier_id": self.turns.light_carrier_id,
                "in_darkness": self.turns.is_in_darkness(),
            }

        if action == "light_source":
            lit = self.turns.light_new_source(self.party, str(args.get("source", "torch")), self.ruleset)
            return {
                "lit": lit,
                "light_source": self.turns.light_source,
                "light_turns_remaining": self.turns.light_turns_remaining,
                "light_carrier_id": self.turns.light_carrier_id,
            }

        if action == "extinguish_light":
            return self.turns.extinguish_light()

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
            if self.turns.light_dropped_node_id is not None and self.turns.light_carrier_id is None:
                self.turns.extinguish_light()
            if self.turns.is_in_darkness() and ex["target_id"] is None:
                raise PermissionError("Cannot map into unexplored territory without light")

            dest, first_visit = self.dungeon.move_through_exit(
                self.rng, self.ruleset, deck=self.deck, exit_id=exit_id, exit_index=exit_idx
            )
            ex["door_state"] = "open"
            ex["door_state_known"] = True
            self.turns.depth = dest.depth
            move_dist = int(ex.get("distance_ft") or dest.distance_ft)
            turn_res = self.turns.advance_move(
                move_dist,
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                wandering_enabled=self.wandering_enabled,
            )
            trap_outcome = None
            if first_visit and dest.trap and dest.trap.get("trigger_on", "enter_room") == "enter_room":
                trap_outcome = self._resolve_node_trap_on_entry(dest)

            spawned = None
            if dest.lingering_encounter is not None and dest.lingering_encounter.living_monsters():
                self.encounter = dest.lingering_encounter
                self.encounter.active = True
                self.encounter.surprise_party = False
                self.encounter.surprise_monsters = False
                dest.lingering_encounter = None
                spawned = self.encounter.observable_summary(self.party, self.ruleset)
            elif dest.encounters:
                wave = self._matching_wave(dest, "on_enter")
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
                    spawned = self.encounter.observable_summary(self.party, self.ruleset)
                elif turn_res.get("wandering_triggered"):
                    spawned = self._spawn_wandering_if_triggered(turn_res, dest)

            return {
                "node_id": dest.node_id,
                "label": dest.public_label or dest.label,
                "read_aloud": dest.read_aloud,
                "on_enter_clues": list(dest.on_enter_clues),
                "depth": dest.depth,
                "kind": dest.kind,
                "contents": "encounter" if spawned is not None else dest.contents_kind,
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
            if cur.treasure_guarded_by_truce:
                raise PermissionError("Monsters hold this chamber under truce; defeat or drive them off before looting")
            if not cur.treasure or cur.treasure.get("claimed"):
                return {"taken": False, "reason": "no_unclaimed_treasure"}
            living = self.party.living_members()
            if not living:
                raise ValueError("Cannot collect treasure with no living members")
            req_carrier = args.get("carrier_id")
            if req_carrier is not None:
                handler_id = str(req_carrier)
                if handler_id not in self.party.actors or not self.party.actors[handler_id].is_alive:
                    raise ValueError(f"Carrier {handler_id!r} must be a living party member")
            else:
                leader = self.party.leader()
                handler_id = leader.actor_id if leader.is_alive else living[0].actor_id

            trap_outcome = None
            if cur.trap and cur.trap.get("trigger_on") == "take_treasure" and not cur.trap.get("triggered") and not cur.trap.get("disarmed"):
                trap_outcome = self._resolve_node_trap_on_entry(cur, target_actor_id=handler_id)
                if not self.party.living_members():
                    return {"taken": False, "trap_outcome": trap_outcome, "reason": "party_eliminated"}
                if not self.party.actors[handler_id].is_alive:
                    return {"taken": False, "trap_outcome": trap_outcome, "reason": "carrier_killed_by_trap"}
            gp = int(cur.treasure.get("gp", 0))
            ep = int(cur.treasure.get("ep", 0))
            sp = int(cur.treasure.get("sp", 0))
            cp = int(cur.treasure.get("cp", 0))
            total_coins = gp + ep + sp + cp
            hoard = self.party.add_treasure_hoard(
                gp=gp,
                ep=ep,
                sp=sp,
                cp=cp,
                gems_count=int(cur.treasure.get("gems_count", 0)),
                gems_value_gp=int(cur.treasure.get("gems_value_gp", 0)),
                magic_items=list(cur.treasure.get("magic_items", [])),
                key_items=list(cur.treasure.get("key_items", [])),
                carrier_id=args.get("carrier_id"),
            )
            cur.treasure["claimed"] = True
            turn_res = None
            wand = None
            if total_coins >= 100:
                turn_res = self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    action="loot",
                    wandering_enabled=self.wandering_enabled,
                )
                wand = self._spawn_wandering_if_triggered(turn_res, cur)
            res: dict[str, Any] = {"taken": True, **hoard}
            if trap_outcome is not None:
                res["trap_outcome"] = trap_outcome
            if turn_res is not None:
                res["turn"] = turn_res
            if wand is not None:
                res["encounter"] = wand
            return res

        if action == "transfer":
            from_id = str(args["from_actor_id"])
            to_id = str(args["to_actor_id"])
            item_id = args.get("item_id")
            res = self.party.transfer_assets(
                from_actor_id=from_id,
                to_actor_id=to_id,
                gp=int(args.get("gp", 0)),
                ep=int(args.get("ep", 0)),
                sp=int(args.get("sp", 0)),
                cp=int(args.get("cp", 0)),
                gems_count=int(args.get("gems_count", 0)),
                item_id=item_id,
                oil_flasks=int(args.get("oil_flasks", 0)),
                torches=int(args.get("torches", 0)),
            )
            if item_id == "lantern" and self.turns.light_source == "lantern" and self.turns.light_carrier_id == from_id:
                self.turns.light_carrier_id = to_id
                res["light_carrier_updated_to"] = to_id
            return res

        if action == "drop_treasure":
            self._require_dungeon()
            cur = self.dungeon.current_node()
            actor_id = str(args.get("actor_id", self.party.leader_id))
            dropped = self.party.drop_treasure(
                actor_id=actor_id,
                gp=int(args.get("gp", 0)),
                ep=int(args.get("ep", 0)),
                sp=int(args.get("sp", 0)),
                cp=int(args.get("cp", 0)),
                gems_count=int(args.get("gems_count", 0)),
                item_id=args.get("item_id"),
            )
            if dropped.get("dropped_lantern") and self.turns.light_source == "lantern" and self.turns.light_carrier_id == actor_id:
                self.turns.extinguish_light()
            cache_payload = {
                "gp": dropped["gp"],
                "ep": dropped["ep"],
                "sp": dropped["sp"],
                "cp": dropped["cp"],
                "gems_count": dropped["gems_count"],
                "gems_value_gp": dropped["gems_value_gp"],
                "magic_items": list(dropped["magic_items"]),
                "key_items": list(dropped["key_items"]),
            }
            if cur.treasure is None or cur.treasure.get("claimed"):
                cur.treasure = {**cache_payload, "claimed": False}
            else:
                for k in ("gp", "ep", "sp", "cp", "gems_count", "gems_value_gp"):
                    cur.treasure[k] = int(cur.treasure.get(k, 0)) + int(cache_payload[k])
                cur.treasure.setdefault("magic_items", []).extend(cache_payload["magic_items"])
                cur.treasure.setdefault("key_items", []).extend(cache_payload["key_items"])
                cur.treasure["claimed"] = False
            return {"dropped": dropped, "node_id": cur.node_id, "dungeon_loot_value_gp": self.party.dungeon_loot_value_gp()}

        if action == "loot_fallen":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            from_id = str(args["from_actor_id"])
            to_id = str(args.get("to_actor_id", self.party.leader_id))
            recovered = self.party.loot_fallen(
                from_actor_id=from_id,
                to_actor_id=to_id,
            )
            if (
                recovered.get("took_lantern")
                and self.turns.light_source == "lantern"
                and self.turns.light_turns_remaining > 0
                and (
                    self.turns.light_carrier_id == from_id
                    or (self.turns.light_carrier_id is None and self.turns.light_dropped_node_id == cur.node_id)
                )
            ):
                self.turns.light_carrier_id = to_id
                self.turns.light_dropped_node_id = None
                recovered["light_carrier_updated_to"] = to_id
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="loot",
                wandering_enabled=self.wandering_enabled,
            )
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {"recovered": recovered, "turn": turn_res, "encounter": wand}

        if action == "examine":
            self._require_dungeon()
            cur = self.dungeon.current_node()
            fid = str(args["feature_id"])
            if fid not in cur.features:
                return {"found": False, "feature_id": fid, "available": sorted(cur.features.keys())}
            desc = cur.features[fid]
            self._mark_trap_discovered_on_examine(cur, fid, desc)
            return {"found": True, "feature_id": fid, "description": desc}

        if action == "disarm_trap":
            self._require_dungeon()
            self._require_no_active_encounter()
            living = self.party.living_members()
            if not living:
                raise ValueError("Dead party cannot disarm traps")
            actor_id = str(args["actor_id"]) if args.get("actor_id") is not None else (
                self.party.leader().actor_id if self.party.leader().is_alive else living[0].actor_id
            )
            if actor_id not in self.party.actors:
                raise ValueError(f"Unknown actor_id: {actor_id!r}")
            actor = self.party.actors[actor_id]
            if not actor.is_alive:
                raise ValueError(f"Dead actor {actor_id!r} cannot disarm traps")
            cur = self.dungeon.current_node()
            if not cur.trap or cur.trap.get("disarmed") or cur.trap.get("triggered"):
                return {"disarmed": False, "reason": "no_active_trap"}
            cur.trap["discovered"] = True
            roll = self.rng.stream("dungeon").randint(1, 6)
            ok = roll <= 3
            outcome = None
            if ok:
                cur.trap["disarmed"] = True
            else:
                outcome = self._resolve_node_trap_on_entry(cur, target_actor_id=actor.actor_id)
            turn_res = None
            wand = None
            if self.party.living_members():
                turn_res = self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    action="disarm",
                    wandering_enabled=self.wandering_enabled,
                )
                wand = self._spawn_wandering_if_triggered(turn_res, cur)
            res_dis: dict[str, Any] = {
                "disarmed": ok,
                "actor_id": actor.actor_id,
                "roll": roll,
                "encounter": wand,
            }
            if turn_res is not None:
                res_dis["turn"] = turn_res
            if outcome is not None:
                res_dis["triggered"] = outcome
            return res_dis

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
            secret_res = self.turns.check_search_secret(actor.char_class == "elf", self.rng.stream("dungeon"), self.ruleset)
            for cl in cur.search_clues:
                if cl.get("found"):
                    continue
                if cl.get("auto_find", True) or secret_res["found"]:
                    cl["found"] = True
                    found_texts.append(str(cl["text"]))
                    if cl.get("clue_id"):
                        self.discovered_clues.add(str(cl["clue_id"]))
                    if cl.get("reveals_trap") and cur.trap and not cur.trap.get("disarmed") and not cur.trap.get("triggered"):
                        cur.trap["discovered"] = True
                    item = cl.get("grants_item")
                    if item and item not in actor.items:
                        actor.items.append(str(item))
                        granted_items.append(str(item))
            revealed_exits = []
            if secret_res["found"]:
                if cur.trap and not cur.trap.get("disarmed") and not cur.trap.get("triggered"):
                    cur.trap["discovered"] = True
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
            ex["door_state_known"] = True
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

        if action in ("listen_door", "listen"):
            self._require_dungeon()
            self._require_no_active_encounter()
            actor = self.party.actors[str(args.get("actor_id", self.party.leader_id))]
            if not actor.is_alive:
                raise ValueError("Dead actor cannot listen")
            cur = self.dungeon.current_node()
            is_demi = actor.char_class in ("elf", "dwarf", "halfling")
            exit_id_arg = args.get("exit_id")
            exit_idx_arg = args.get("exit_index")
            if exit_id_arg is not None or exit_idx_arg is not None:
                _, ex = self.dungeon.find_exit(cur, exit_id=exit_id_arg, exit_index=exit_idx_arg)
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

            # General room-level listen across authored listen_clues or exits
            res = self.turns.check_listen(is_demi, self.rng.stream("dungeon"), self.ruleset)
            turn_res = self.turns.advance_turns(
                self.party,
                self.rng.stream("dungeon"),
                self.ruleset,
                action="listen",
                wandering_enabled=self.wandering_enabled,
            )
            clues_heard: list[str] = []
            if res["heard"]:
                for eid, cl in cur.listen_clues.items():
                    clues_heard.append(f"[{eid}] {cl['text']}")
                    if cl.get("clue_id"):
                        self.discovered_clues.add(str(cl["clue_id"]))
                if not cur.listen_clues:
                    clues_heard.append("silence_and_drafts")
            wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {
                "listen": res,
                "exit_id": None,
                "sound_clue": "; ".join(clues_heard) if clues_heard else None,
                "turn": turn_res,
                "encounter": wand,
            }

        if action == "force_door":
            self._require_dungeon()
            self._require_no_active_encounter()
            cur = self.dungeon.current_node()
            _, ex = self.dungeon.find_exit(cur, exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
            ex["door_state_known"] = True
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
            s_mod = int(args.get("situational_mod", 0))
            reason = str(args.get("reason", ""))
            res = combat_mod.resolve_parley(
                self.party,
                self.encounter,
                self.rng.stream("combat"),
                self.ruleset,
                approach=str(args.get("approach", "friendly")),
                offer_gp=int(args.get("offer_gp", 0)),
                situational_mod=s_mod,
                reason=reason,
            )
            if s_mod != 0:
                self.situational_mods.append({"action": action, "mod": s_mod, "reason": reason})
            cur = self.dungeon.current_node()
            if res.get("parley") == "truce":
                if cur.treasure and not cur.treasure.get("claimed"):
                    cur.treasure_guarded_by_truce = True
                for a in self.party.living_members():
                    a.encounter_withdrawn = False
                    if a.posture == "withdrawn" and not a.shaken_fled:
                        a.posture = "rear"
            if res.get("parley") == "stalled":
                stall_wave = self._matching_wave(cur, "on_parley_stall")
                if stall_wave is not None:
                    stall_wave["spawned"] = True
                    extra = combat_mod.spawn_encounter(
                        f"M_{self.turns.campaign_turns_total}_{cur.node_id}_{stall_wave.get('wave_id', 'w2')}",
                        cur.depth,
                        self.rng.stream("combat"),
                        self.ruleset,
                        node_id=cur.node_id,
                        monster_id=str(stall_wave["monster_id"]),
                        count=int(stall_wave["count"]),
                        speaker_cha=self.party.leader().abilities["cha"],
                        party_has_light=self.turns.has_light(),
                        custom_monsters=self.custom_monsters,
                        fixed_weapon=stall_wave.get("fixed_weapon"),
                        fixed_hp=stall_wave.get("fixed_hp"),
                        reaction_override="hostile",
                        distance_ft_override=stall_wave.get("distance_ft"),
                    )
                    for idx, m in enumerate(extra.monsters):
                        m.instance_id = f"{self.encounter.encounter_id}_reinf_{idx + 1}"
                        self.encounter.monsters.append(m)
                    self.encounter.initial_count = len(self.encounter.monsters)
                    self.encounter.reaction = "hostile"
                    self.encounter.parley_locked = True
                    res["reinforcements"] = self.encounter.observable_summary(self.party, self.ruleset)
            return res

        if action == "combat_round":
            self._require_dungeon()
            if self.encounter is None or not self.encounter.active:
                raise ValueError("No active encounter for combat_round")
            before_slain = self.encounter.slain_xp
            intents = list(args.get("intents", []))
            s_mod = int(args.get("situational_mod", 0))
            reason = str(args.get("reason", ""))
            if s_mod < -2 or s_mod > 2:
                raise ValueError("situational_mod must be within [-2, +2]")
            if s_mod != 0 and not reason.strip():
                raise ValueError("Non-zero situational_mod requires a logged reason")
            if s_mod != 0:
                self.situational_mods.append({"action": action, "mod": s_mod, "reason": reason})
            res = combat_mod.resolve_combat_round(
                self.party,
                self.encounter,
                intents,
                self.turns,
                self.dungeon,
                self.rng,
                self.ruleset,
                sensed_nodes=self.sensed_nodes,
                situational_mod=s_mod,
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
            else:
                clock_res = self.turns.record_combat_round(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    round_num=int(res.get("round_completed", 1)),
                    wandering_enabled=self.wandering_enabled,
                )
                res["clock"] = clock_res
                if clock_res.get("turn") is not None:
                    res["turn"] = clock_res["turn"]
                if not self.encounter.active and clock_res.get("wandering_triggered"):
                    wand = self._spawn_wandering_if_triggered(clock_res, self.dungeon.current_node())
                    if wand is not None:
                        res["wandering_encounter"] = wand
            if not self.encounter.active and self.party.living_members():
                for a in self.party.living_members():
                    a.encounter_withdrawn = False
                    if a.posture == "withdrawn" and not a.shaken_fled:
                        a.posture = "rear"
                cur = self.dungeon.current_node()
                if not self.encounter.truce:
                    cur.treasure_guarded_by_truce = False
                if self.encounter.satiated and cur.alternate_treasure_on_satiate is not None and (not cur.treasure or not cur.treasure.get("claimed")):
                    cur.treasure = copy.deepcopy(cur.alternate_treasure_on_satiate)
                    res["alternate_treasure_activated"] = True
                next_wave = None
                if self.encounter.last_morale_outcome == "orderly_retreat":
                    next_wave = self._matching_wave(cur, "on_orderly_retreat")
                if next_wave is None:
                    next_wave = self._matching_wave(cur, "after_previous_wave")
                if next_wave is not None:
                    res["reinforcements"] = self._spawn_module_wave(cur, next_wave)
                    res["encounter_active"] = True
            self.turns.sync_light_carrier_death(self.party, self.dungeon.current_node_id)
            return res

        if action == "combat_until":
            self._require_dungeon()
            if self.encounter is None or not self.encounter.active:
                raise ValueError("No active encounter for combat_until")
            max_rounds = max(1, min(30, int(args.get("max_rounds", 10))))
            stop_hp = int(args.get("stop_hp", 2))
            intents = list(args.get("intents", []))
            rounds: list[dict[str, Any]] = []
            stop_reason = "max_rounds_reached"
            for _ in range(max_rounds):
                r = self._execute("combat_round", {"intents": intents})
                rounds.append(r)
                if not self.party.living_members():
                    stop_reason = "party_wiped"
                    break
                if r.get("reinforcements") is not None:
                    stop_reason = "reinforcements_arrived"
                    break
                if not r.get("encounter_active"):
                    stop_reason = "encounter_ended"
                    break
                if any(a.is_alive and a.hp <= stop_hp for a in self.party.living_members()) or any(not a.is_alive for a in self.party.actors.values()):
                    stop_reason = "casualty_or_low_hp"
                    break
                all_hits = list(r.get("monster_actions", [])) + list(r.get("parting_attacks", []))
                special_hit = any(
                    ma.get("defender_weapon_broken")
                    or any(
                        sp.get("kind") in ("rust_metal", "poison", "paralysis", "energy_drain", "disease")
                        and not sp.get("no_metal_remaining")
                        and not sp.get("saved")
                        for sp in ma.get("special_effects", [])
                    )
                    for ma in all_hits
                )
                if special_hit:
                    stop_reason = "special_effect_or_breakage"
                    break
            return {
                "rounds_run": len(rounds),
                "stop_reason": stop_reason,
                "encounter_active": bool(self.encounter and self.encounter.active),
                "rounds": rounds,
            }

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

        if action == "set_formation":
            cur_id = self.dungeon.current_node_id if self.party.phase == "dungeon" else None
            return self.party.set_formation(
                order=args.get("order"),
                postures=args.get("postures"),
                current_node_id=cur_id,
            )

        if action == "party_turn":
            decls, needs_turn = self._validate_party_turn_args(args)
            cur = self.dungeon.current_node()

            turn_res = None
            wand = None
            if needs_turn:
                turn_res = self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    action="party_turn",
                    wandering_enabled=self.wandering_enabled,
                )

            task_results: list[dict[str, Any]] = []
            for d in decls:
                aid = str(d["actor_id"])
                actor = self.party.actors[aid]
                task = str(d["task"]).strip().lower()
                if task == "wait":
                    task_results.append({"actor_id": aid, "task": "wait"})
                elif task == "guard":
                    actor.posture = "guarding"
                    actor.posted_node_id = cur.node_id
                    task_results.append({"actor_id": aid, "task": "guard", "node_id": cur.node_id})
                elif task == "examine":
                    fid = str(d["feature_id"])
                    if fid in cur.features:
                        desc = cur.features[fid]
                        self._mark_trap_discovered_on_examine(cur, fid, desc)
                        task_results.append({"actor_id": aid, "task": "examine", "feature_id": fid, "found": True, "description": desc})
                    else:
                        task_results.append({"actor_id": aid, "task": "examine", "feature_id": fid, "found": False, "available": sorted(cur.features.keys())})
                elif task == "listen":
                    is_demi = actor.char_class in ("elf", "dwarf", "halfling")
                    res_l = self.turns.check_listen(is_demi, self.rng.stream("dungeon"), self.ruleset)
                    if d.get("exit_id") is not None or d.get("exit_index") is not None:
                        _, ex = self.dungeon.find_exit(cur, exit_id=d.get("exit_id"), exit_index=d.get("exit_index"))
                        sound_clue = None
                        custom_clue = cur.listen_clues.get(ex["exit_id"])
                        if res_l["heard"]:
                            target_id = ex.get("target_id")
                            if target_id and target_id in self.dungeon.nodes:
                                self.sensed_nodes.add(target_id)
                            if custom_clue:
                                sound_clue = str(custom_clue["text"])
                                if custom_clue.get("clue_id"):
                                    self.discovered_clues.add(str(custom_clue["clue_id"]))
                            elif target_id and target_id in self.dungeon.nodes and self.dungeon.nodes[target_id].contents_kind in ("monster_only", "monster_and_treasure"):
                                sound_clue = "faint_movement_or_breathing"
                            else:
                                sound_clue = "silence"
                        task_results.append({"actor_id": aid, "task": "listen", "exit_id": ex["exit_id"], "heard": res_l["heard"], "listen": res_l, "sound_clue": sound_clue})
                    else:
                        clues_out: list[str] = []
                        if res_l["heard"]:
                            for cl in cur.listen_clues.values():
                                clues_out.append(str(cl["text"]))
                                if cl.get("clue_id"):
                                    self.discovered_clues.add(str(cl["clue_id"]))
                        task_results.append({"actor_id": aid, "task": "listen", "heard": res_l["heard"], "listen": res_l, "sound_clues": clues_out})
                elif task == "search_room":
                    secret_res = self.turns.check_search_secret(actor.char_class == "elf", self.rng.stream("dungeon"), self.ruleset)
                    found_texts: list[str] = []
                    granted_items: list[str] = []
                    for cl in cur.search_clues:
                        if cl.get("found"):
                            continue
                        if cl.get("auto_find", True) or secret_res["found"]:
                            cl["found"] = True
                            found_texts.append(str(cl["text"]))
                            if cl.get("clue_id"):
                                self.discovered_clues.add(str(cl["clue_id"]))
                            if cl.get("reveals_trap") and cur.trap and not cur.trap.get("disarmed") and not cur.trap.get("triggered"):
                                cur.trap["discovered"] = True
                            item = cl.get("grants_item")
                            if item and item not in actor.items:
                                actor.items.append(str(item))
                                granted_items.append(str(item))
                    revealed_exits: list[str] = []
                    if secret_res["found"]:
                        if cur.trap and not cur.trap.get("disarmed") and not cur.trap.get("triggered"):
                            cur.trap["discovered"] = True
                        for ex in cur.exits:
                            if ex["is_secret"] and not ex["secret_found"]:
                                ex["secret_found"] = True
                                revealed_exits.append(ex["exit_id"])
                    task_results.append({"actor_id": aid, "task": "search_room", "found_clues": found_texts, "granted_items": granted_items, "revealed_exits": revealed_exits, "search_roll": secret_res["roll"]})
                elif task == "search_secret":
                    sres = self.turns.check_search_secret(actor.char_class == "elf", self.rng.stream("dungeon"), self.ruleset)
                    revealed_exits = []
                    if sres["found"]:
                        for ex in cur.exits:
                            if ex["is_secret"] and not ex["secret_found"]:
                                ex["secret_found"] = True
                                revealed_exits.append(ex["exit_id"])
                    task_results.append({"actor_id": aid, "task": "search_secret", "revealed_exits": revealed_exits, "search_roll": sres["roll"]})

            if turn_res is not None:
                wand = self._spawn_wandering_if_triggered(turn_res, cur)
            return {"tasks": task_results, "turns_spent": 1 if needs_turn else 0, "turn": turn_res, "encounter": wand}

        if action == "adjudicate":
            raw_ruling, raw_reason, raw_auth, res_spec, r_kind = self._validate_adjudicate_args(args)
            res_detail: dict[str, Any] = {"kind": r_kind}
            success = True
            if r_kind == "automatic":
                pass
            elif r_kind == "d6":
                tmax = int(res_spec.get("target_max", 3))
                r = self.rng.stream("world").randint(1, 6)
                success = r <= tmax
                res_detail.update({"roll": r, "target_max": tmax})
            elif r_kind == "ability_check":
                aid = str(res_spec.get("actor_id", self.party.leader_id))
                actor = self.party.actors[aid]
                ab = str(res_spec["ability"]).strip().lower()
                mod = max(-2, min(2, int(res_spec.get("modifier", 0))))
                score = int(actor.abilities[ab])
                r = self.rng.stream("world").randint(1, 20)
                target = max(1, score + mod)
                success = r <= target
                res_detail.update({"actor_id": aid, "ability": ab, "score": score, "modifier": mod, "roll": r, "target_max": target})
            elif r_kind == "save":
                aid = str(res_spec.get("actor_id", self.party.leader_id))
                actor = self.party.actors[aid]
                cat = str(res_spec["category"])
                mod = max(-2, min(2, int(res_spec.get("modifier", 0))))
                tn = self.ruleset.save_target(actor.char_class, actor.level, cat, actor.active_elf_class(), elf_levels=actor.class_levels)
                r = self.rng.stream("world").randint(1, 20)
                success = (r + mod) >= tn
                res_detail.update({"actor_id": aid, "category": cat, "modifier": mod, "roll": r, "target": tn})
            elif r_kind == "oracle":
                ores = self.oracle.ask_yes_no(
                    question=str(res_spec["question"]),
                    likelihood=str(res_spec["likelihood"]),
                    reason=str(res_spec.get("reason") or raw_reason),
                    beneficiary=str(res_spec["beneficiary"]),
                    fact_key=str(res_spec["fact_key"]),
                    rng=self.rng.stream("oracle"),
                    ruleset=self.ruleset,
                    ability_shift=int(res_spec.get("ability_shift", 0)),
                )
                success = ores["outcome"] in ("yes", "yes_but")
                res_detail.update({"oracle": ores})

            eff_key = "on_success" if success else "on_failure"
            eff = args.get(eff_key) or {}
            applied: dict[str, Any] = {}
            if "consume_item" in eff:
                cspec = eff["consume_item"]
                applied["consumed"] = self.party.consume_distraction(
                    str(cspec.get("actor_id", self.party.leader_id)),
                    item_id=cspec.get("item_id"),
                    rations=int(cspec.get("rations", 0)),
                    coins_gp=int(cspec.get("coins_gp", 0)),
                )
            if "set_posture" in eff:
                pspec = eff["set_posture"]
                aid = str(pspec["actor_id"])
                applied["formation"] = self.party.set_formation(
                    postures={aid: str(pspec["posture"])},
                    current_node_id=self.dungeon.current_node_id if self.party.phase == "dungeon" else None,
                )
            if "set_monster_prone" in eff:
                if self.encounter is None or not self.encounter.active:
                    raise ValueError("adjudicate 'set_monster_prone' requires an active encounter")
                mpr = eff["set_monster_prone"]
                tid = str(mpr["target_id"])
                rds = max(1, min(3, int(mpr.get("rounds", 1))))
                tgt = next((m for m in self.encounter.living_monsters() if m.instance_id == tid), None)
                if tgt is None:
                    raise ValueError(f"Unknown or inactive monster target_id: {tid!r}")
                tgt.prone_rounds = rds
                applied["monster_prone"] = {"target_id": tid, "rounds": rds}
            if "set_next_attack_mod" in eff:
                nmod = eff["set_next_attack_mod"]
                val = max(-2, min(2, int(nmod["mod"])))
                if "actor_id" in nmod:
                    aid = str(nmod["actor_id"])
                    actor = self.party.actors[aid]
                    if not actor.is_alive:
                        raise ValueError(f"Dead actor {aid!r} cannot receive next_attack_mod")
                    actor.active_effects["next_attack_mod"] = val
                    applied["next_attack_mod"] = {"actor_id": aid, "mod": val}
                else:
                    if self.encounter is None or not self.encounter.active:
                        raise ValueError("adjudicate monster 'set_next_attack_mod' requires an active encounter")
                    tid = str(nmod["target_id"])
                    tgt = next((m for m in self.encounter.living_monsters() if m.instance_id == tid), None)
                    if tgt is None:
                        raise ValueError(f"Unknown or inactive monster target_id: {tid!r}")
                    tgt.next_attack_mod = val
                    applied["next_attack_mod"] = {"target_id": tid, "mod": val}
            if "set_distance" in eff:
                if self.encounter is None or not self.encounter.active:
                    raise ValueError("adjudicate 'set_distance' requires an active encounter")
                dist = max(0, int(eff["set_distance"]))
                self.encounter.distance_ft = dist
                self.encounter.engaged = dist == 0
                applied["distance_ft"] = dist
            if eff.get("disengage_encounter"):
                if self.encounter is None or not self.encounter.active:
                    raise ValueError("adjudicate 'disengage_encounter' requires an active encounter")
                self.encounter.active = False
                if isinstance(eff.get("satiated"), bool) or eff.get("disengage_encounter") == "satiated":
                    self.encounter.satiated = True
                cur = self.dungeon.current_node()
                if self.encounter.living_monsters():
                    cur.lingering_encounter = self.encounter
                for a in self.party.living_members():
                    a.encounter_withdrawn = False
                    if a.posture == "withdrawn" and not a.shaken_fled:
                        a.posture = "rear"
                applied["encounter_disengaged"] = True
            if "advance_turns" in eff:
                cnt = max(1, min(6, int(eff["advance_turns"])))
                applied["turn"] = self.turns.advance_turns(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    count=cnt,
                    action="adjudicate",
                    wandering_enabled=self.wandering_enabled,
                )
            if eff.get("advance_combat_round"):
                if self.encounter is None or not self.encounter.active:
                    raise ValueError("adjudicate 'advance_combat_round' requires an active encounter")
                c_res = self.turns.record_combat_round(
                    self.party,
                    self.rng.stream("dungeon"),
                    self.ruleset,
                    round_num=self.encounter.round_num,
                    wandering_enabled=self.wandering_enabled,
                )
                self.encounter.round_num += 1
                applied["combat_clock"] = c_res
            if "record_note" in eff:
                ns = eff["record_note"]
                nargs = {"scope": "session", "visibility": "referee", "text": str(ns)} if isinstance(ns, str) else dict(ns)
                applied["note"] = self._execute("record_note", nargs)["note"]

            adj_rec = {
                "adjudication_id": f"A{len(self.adjudications) + 1:03d}",
                "ruling": raw_ruling,
                "reason": raw_reason,
                "authority": raw_auth,
                "resolution": res_detail,
                "success": success,
                "applied_effects": applied,
                "turn_num": self.turns.turn_num,
                "campaign_turns_total": self.turns.campaign_turns_total,
            }
            self.adjudications.append(adj_rec)
            return copy.deepcopy(adj_rec)

        if action == "record_note":
            raw_text = args.get("text")
            if not isinstance(raw_text, str):
                raise ValueError("Note 'text' must be a non-empty string")
            text = raw_text.strip()
            if not text or len(text) > _MAX_NOTE_TEXT_LEN:
                raise ValueError(f"Note 'text' must be 1..{_MAX_NOTE_TEXT_LEN} characters")

            scope = str(args.get("scope", "session")).strip().lower()
            if scope not in _ALLOWED_NOTE_SCOPES:
                raise ValueError(f"Invalid note scope: {scope!r}")

            visibility = str(args.get("visibility", "referee")).strip().lower()
            if visibility not in _ALLOWED_NOTE_VISIBILITIES:
                raise ValueError(f"Invalid note visibility: {visibility!r}")

            status = str(args.get("status", "active")).strip().lower()
            if status not in _ALLOWED_NOTE_STATUSES:
                raise ValueError(f"Invalid note status: {status!r}")

            raw_title = args.get("title", "")
            if not isinstance(raw_title, str):
                raise ValueError("Note 'title' must be a string")
            title = raw_title.strip()
            if len(title) > _MAX_NOTE_TITLE_LEN:
                raise ValueError(f"Note 'title' exceeds {_MAX_NOTE_TITLE_LEN} characters")

            raw_tags = args.get("tags", [])
            if not isinstance(raw_tags, list):
                raise ValueError("Note 'tags' must be a list of strings")
            tags: list[str] = []
            seen_tags: set[str] = set()
            for t in raw_tags:
                if not isinstance(t, str):
                    raise ValueError("Each note tag must be a string")
                clean_t = t.strip().lower()
                if clean_t and clean_t not in seen_tags:
                    seen_tags.add(clean_t)
                    tags.append(clean_t)

            node_id = args.get("node_id")
            if scope == "room" and node_id is None:
                node_id = self.dungeon.current_node_id
            if node_id is not None:
                if not isinstance(node_id, str) or not node_id.strip():
                    raise ValueError("Note 'node_id' must be a non-empty string when provided")
                node_id = node_id.strip()
                if node_id not in self.dungeon.nodes:
                    raise ValueError(f"Unknown dungeon node_id: {node_id!r}")
                if visibility == "public" and not self.dungeon.nodes[node_id].visited:
                    raise PermissionError("Cannot attach a public note to an unvisited node")

            supersedes = args.get("supersedes")
            if supersedes is not None:
                if not isinstance(supersedes, str) or not supersedes.strip():
                    raise ValueError("Note 'supersedes' must be a non-empty note_id")
                supersedes = supersedes.strip()
                existing_ids = {n["note_id"] for n in self.notes}
                if supersedes not in existing_ids:
                    raise ValueError(f"Unknown superseded note_id: {supersedes!r}")

            note = {
                "note_id": f"N{len(self.notes) + 1:03d}",
                "scope": scope,
                "visibility": visibility,
                "status": status,
                "node_id": node_id,
                "title": title,
                "text": text,
                "tags": tags,
                "supersedes": supersedes,
                "phase": self.party.phase,
                "turn_num": self.turns.turn_num,
                "campaign_turns_total": self.turns.campaign_turns_total,
            }
            self.notes.append(note)
            return {"note": copy.deepcopy(note), "total_notes": len(self.notes)}

        if action == "return_to_surface":
            self._require_no_active_encounter()
            if self.party.phase == "dungeon" and self.dungeon.current_node_id not in self.dungeon.surface_exit_node_ids:
                exits_str = ", ".join(sorted(self.dungeon.surface_exit_node_ids))
                raise PermissionError(
                    f"Must return along explored exits to a surface exit ({exits_str}) before surfacing (at {self.dungeon.current_node_id})"
                )
            res = self.party.return_to_surface(self.ruleset)
            self.turns.reset_surface_clocks()
            return res

        raise ValueError(f"Unknown session action: {action!r}")

    def preview_dispatch(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate and summarize how a command will be interpreted without mutating state or rolling dice."""
        args = copy.deepcopy(params or {})
        bad_keys = sorted(_DISALLOWED_PUBLIC_KEYS.intersection(args.keys()))
        if bad_keys:
            return {"ok": False, "dry_run": True, "error": "forbidden_caller_parameters", "detail": f"Disallowed keys: {bad_keys}"}

        if action == "move_to":
            try:
                self._require_dungeon()
                self._require_no_active_encounter()
                cur = self.dungeon.current_node()
                if cur.special_event and cur.special_event.get("kind") == "riddle_gate" and cur.special_event.get("blocks_exit_until_answered") and not cur.special_event.get("resolved"):
                    raise PermissionError("Exit blocked until room riddle is answered; use answer_riddle")
                _, ex = self.dungeon.find_exit(cur, exit_id=args.get("exit_id"), exit_index=args.get("exit_index"))
                door_state = ex.get("door_state", "open")
                if ex.get("is_door") and door_state in ("stuck", "locked", "barred"):
                    raise PermissionError(f"Exit {ex['exit_id']} is {door_state}")
                if ex.get("target_id") is None and ex.get("blocked_reason"):
                    raise PermissionError(str(ex["blocked_reason"]))
                if self.turns.is_in_darkness() and ex["target_id"] is None:
                    raise PermissionError("Cannot map into unexplored territory without light")
                dist = int(ex.get("distance_ft") or 60)
                pm = self.turns.preview_move(dist, self.party, self.ruleset)
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": action,
                    "exit_id": ex["exit_id"],
                    "explored": bool(ex.get("traversed")),
                    "distance_ft": dist,
                    "estimated_turns": pm["turns_ticked"],
                    "turn_feet_before": pm["turn_feet_before"],
                    "turn_feet_after": pm["turn_feet_after"],
                    "effective_feet_per_turn": pm["effective_feet_per_turn"],
                }
            except Exception as exc:
                return {"ok": False, "dry_run": True, "action": action, "error": type(exc).__name__, "detail": str(exc)}

        if action in ("combat_round", "combat_until"):
            try:
                self._require_dungeon()
                if self.encounter is None or not self.encounter.active:
                    raise ValueError(f"No active encounter for {action}")
                intents = list(args.get("intents", []))
                by_id: dict[str, dict[str, Any]] = {}
                for it in intents:
                    if not isinstance(it, dict) or "actor_id" not in it:
                        raise ValueError("Each combat intent must be an object with 'actor_id'")
                    aid = str(it["actor_id"])
                    if aid not in self.party.actors:
                        raise ValueError(f"Unknown actor_id in combat intent: {aid!r}")
                    bad_k = sorted(set(it.keys()) - combat_mod._ALLOWED_INTENT_KEYS)
                    if bad_k:
                        raise ValueError(f"Unknown combat intent key(s) for {aid}: {bad_k}")
                    act_name = str(it.get("action", "melee"))
                    if act_name not in combat_mod._ALLOWED_COMBAT_ACTIONS:
                        raise ValueError(f"Unknown combat action {act_name!r} for {aid}")
                    if act_name == "handoff":
                        to_id = str(it.get("to_actor_id", ""))
                        if not to_id or to_id not in self.party.actors or to_id == aid or not self.party.actors[to_id].is_alive:
                            raise ValueError(f"handoff for {aid} requires a valid living 'to_actor_id'")
                        if not str(it.get("item_id", "")).strip():
                            raise ValueError(f"handoff for {aid} requires 'item_id'")
                    if act_name == "pickup":
                        if not str(it.get("item_id", "")).strip():
                            raise ValueError(f"pickup for {aid} requires 'item_id'")
                        from_id = it.get("from_actor_id")
                        if from_id is not None:
                            fid = str(from_id)
                            if fid not in self.party.actors:
                                raise ValueError(f"Unknown from_actor_id in pickup intent: {fid!r}")
                            if self.party.actors[fid].is_alive:
                                raise ValueError(f"pickup from living ally {fid!r} requires handoff instead")
                    by_id[aid] = it
                active_pcs = [
                    a for a in self.party.living_members()
                    if int(a.conditions.get("paralyzed_turns", 0)) == 0
                    and not a.shaken_fled
                    and not a.encounter_withdrawn
                    and a.posture != "withdrawn"
                ]
                hostile_surp = (
                    self.encounter.round_num == 1
                    and self.encounter.surprise_party
                    and not self.encounter.surprise_monsters
                    and self.encounter.reaction in ("hostile", "attack_immediate")
                )
                flee_ids = [a.actor_id for a in active_pcs if by_id.get(a.actor_id, {}).get("action") == "flee"]
                if not hostile_surp and flee_ids and len(flee_ids) < len(active_pcs):
                    raise ValueError("Mixed 'flee' is not allowed; use 'withdraw' for individual disengagement")
                interpreted = [
                    {"actor_id": a.actor_id, "posture": a.posture, "action": str(by_id.get(a.actor_id, {}).get("action", "melee"))}
                    for a in active_pcs
                ]
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": action,
                    "opening_status": self.encounter.opening_status(),
                    "engaged": self.encounter.engaged,
                    "distance_ft": self.encounter.distance_ft,
                    "interpreted_intents": interpreted,
                    "note": "No dice rolled; round outcomes depend on initiative and rolls.",
                }
            except Exception as exc:
                return {"ok": False, "dry_run": True, "action": action, "error": type(exc).__name__, "detail": str(exc)}

        if action == "party_turn":
            try:
                decls, needs_turn = self._validate_party_turn_args(args)
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": action,
                    "estimated_turns": 1 if needs_turn else 0,
                    "declarations": decls,
                    "note": "Validated without rolling search/listen dice or revealing hidden clues.",
                }
            except Exception as exc:
                return {"ok": False, "dry_run": True, "action": action, "error": type(exc).__name__, "detail": str(exc)}

        if action == "adjudicate":
            try:
                ruling, _, auth, res_spec, r_kind = self._validate_adjudicate_args(args)
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": action,
                    "ruling": ruling,
                    "authority": auth,
                    "resolution_kind": r_kind,
                    "note": "Validated resolution and on_success/on_failure schemas without rolling or mutating state.",
                }
            except Exception as exc:
                return {"ok": False, "dry_run": True, "action": action, "error": type(exc).__name__, "detail": str(exc)}

        if action in (
            "search_room",
            "search_secret",
            "listen",
            "listen_door",
            "force_door",
            "disarm_trap",
            "take_treasure",
            "loot_fallen",
            "rest_turn",
            "use_item",
            "cast_spell",
            "parley",
            "oracle_yes_no",
            "oracle_spark",
            "answer_riddle",
            "add_retainer",
            "sweeten_hire",
            "level_up",
            "apply_heir",
        ):
            try:
                self._validate_dry_run_preconditions(action, args)
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": action,
                    "phase": self.party.phase,
                    "params": args,
                    "note": "Check requires RNG resolution on dispatch; no state changed or hidden info revealed.",
                }
            except Exception as exc:
                return {"ok": False, "dry_run": True, "action": action, "error": type(exc).__name__, "detail": str(exc)}

        snap = self._snapshot()
        try:
            res = self._execute(action, args)
            return {"ok": True, "dry_run": True, "action": action, "preview": res}
        except Exception as exc:
            return {"ok": False, "dry_run": True, "action": action, "error": type(exc).__name__, "detail": str(exc)}
        finally:
            self._restore(snap)

    def actor_sheets(self, actor_query: str | None = None) -> list[dict[str, Any]]:
        """Return detailed read-only character sheets for all members or one matching actor_id/name."""
        if actor_query is None:
            return [a.sheet(self.ruleset) for a in self.party.actors.values()]
        q = str(actor_query).strip()
        if q in self.party.actors:
            return [self.party.actors[q].sheet(self.ruleset)]
        q_low = q.lower()
        matches = [a for a in self.party.actors.values() if a.name.lower() == q_low]
        if len(matches) == 1:
            return [matches[0].sheet(self.ruleset)]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous actor name {actor_query!r}; specify actor_id")
        raise ValueError(f"No actor matching {actor_query!r}")

    def player_view(self) -> dict[str, Any]:
        """Sanitized detached public state masking hidden enemy stats, loyalty, and unrevealed cards."""
        cur = self.dungeon.current_node()
        if self.party.phase == "dungeon":
            self.turns.sync_light_carrier_death(self.party, cur.node_id)
        visible_exits = []
        for ex in cur.exits:
            if ex["is_secret"] and not ex["secret_found"]:
                continue
            raw_door_state = str(ex.get("door_state", "open"))
            masked_door_state = (
                "closed"
                if (
                    ex.get("is_door")
                    and raw_door_state in ("stuck", "locked", "barred")
                    and not ex.get("door_state_known")
                    and not ex.get("traversed")
                )
                else raw_door_state
            )
            visible_exits.append(
                {
                    "exit_id": ex["exit_id"],
                    "wall": ex["wall"],
                    "explored": bool(ex.get("traversed", False)),
                    "target_id": ex["target_id"] if ex.get("traversed") else None,
                    "is_door": ex["is_door"],
                    "door_state": masked_door_state,
                    "is_stairs": ex.get("is_stairs", False),
                    "stairs_delta_depth": ex.get("stairs_delta_depth", 0),
                    "visible_from": ex.get("visible_from", ""),
                }
            )
        encounter_pub = self.encounter.observable_summary(self.party, self.ruleset) if (self.encounter and self.encounter.active) else None
        room_treasure: dict[str, Any] | None = None
        if cur.treasure and not cur.treasure.get("claimed"):
            if encounter_pub is not None:
                room_treasure = {"guarded": True}
            elif cur.treasure_guarded_by_truce:
                room_treasure = {"guarded_by_truce": True}
            elif cur.treasure.get("sealed_container") or (
                cur.trap
                and cur.trap.get("trigger_on") == "take_treasure"
                and not cur.trap.get("triggered")
                and not cur.trap.get("disarmed")
            ):
                room_treasure = {"present": True, "sealed_container": True}
            else:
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
        if not self.party.living_members():
            legal_actions = ["apply_heir", "record_note"]
        elif self.party.phase == "surface":
            legal_actions = ["buy_gear", "add_retainer", "sweeten_hire", "rest_day", "level_up", "prepare_spells", "set_elf_role", "set_formation", "transfer", "enter_dungeon", "record_note"]
        elif encounter_pub is not None:
            legal_actions = encounter_pub["legal_actions"] + ["drop_treasure", "transfer", "record_note", "adjudicate"]
        else:
            legal_actions = ["move_to", "party_turn", "search_room", "listen", "examine", "rest_turn", "light_source", "extinguish_light", "set_formation", "transfer", "drop_treasure", "cast_spell", "use_item", "equip_weapon", "record_note", "adjudicate"]
            if room_treasure and not room_treasure.get("guarded_by_truce"):
                legal_actions.append("take_treasure")
            if cur.trap and cur.trap.get("discovered") and not cur.trap.get("disarmed") and not cur.trap.get("triggered"):
                legal_actions.append("disarm_trap")
            if active_riddle:
                legal_actions.append("answer_riddle")
            if any(not a.is_alive for a in self.party.actors.values()):
                legal_actions.append("loot_fallen")
            if cur.node_id in self.dungeon.surface_exit_node_ids:
                legal_actions.append("return_to_surface")

        party_coins: dict[str, int] = {"gp": 0, "ep": 0, "sp": 0, "cp": 0, "gems_count": 0, "gems_value_gp": 0}
        for a in self.party.living_members():
            c = a.coins_summary()
            for k in party_coins:
                party_coins[k] += c[k]

        return copy.deepcopy(
            {
                "phase": self.party.phase,
                "turn_num": self.turns.turn_num,
                "campaign_turns_total": self.turns.campaign_turns_total,
                "turn_feet_used": self.turns.turn_feet_used,
                "depth": self.turns.depth,
                "light_source": "magic" if (self.turns.permanent_light or self.turns.magic_light_turns > 0) else self.turns.light_source,
                "light_turns_remaining": self.turns.light_turns_remaining,
                "light_carrier_id": self.turns.light_carrier_id,
                "light_dropped_node_id": self.turns.light_dropped_node_id,
                "in_darkness": self.turns.is_in_darkness(),
                "rest_debt": self.turns.rest_debt,
                "max_debt_before_fatigue": int(self.ruleset.exploration["rest_rules"]["max_debt_before_fatigue"]),
                "fatigued": self.turns.is_fatigued(self.ruleset),
                "party_feet_per_turn": self.party.party_feet_per_turn(self.ruleset),
                "effective_feet_per_turn": self.turns.effective_feet_per_turn(self.party, self.ruleset),
                "encumbrance_bands": [b["max_cn"] for b in self.ruleset.exploration["encumbrance_bands"]],
                "party_coins": party_coins,
                "dungeon_loot_value_gp": self.party.dungeon_loot_value_gp(),
                "pending_monster_xp": self.party.pending_monster_xp,
                "surface_bank_gp": self.party.surface_bank_gp,
                "legal_actions": legal_actions,
                "members": [a.public_summary(self.ruleset) for a in self.party.actors.values()],
                "current_room": {
                    "node_id": cur.node_id,
                    "label": cur.public_label or cur.label,
                    "description_brief": cur.description_brief,
                    "read_aloud": cur.read_aloud,
                    "on_enter_clues": list(cur.on_enter_clues),
                    "features_available": sorted(cur.features.keys()),
                    "room_prompt": "Inspect, listen, search, or choose an exit." if self.party.phase == "dungeon" else "Manage party supplies or enter the dungeon.",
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
                    "public_notes": self._active_notes(visibility="public", node_id=cur.node_id),
                },
                "public_notes": self._active_notes(visibility="public", node_id=None),
                "ascii_map": render_ascii_map(self.dungeon, depth=cur.depth, include_unvisited=False),
                "active_encounter": encounter_pub,
                "sealed_commitments": [c["sha256"] for c in self.deck.commitments],
                "revealed_cards": list(self.deck.revealed),
            }
        )

    def referee_view(self, node_id: str | None = None) -> dict[str, Any]:
        """Current-node referee notes plus bounded sensed clues unlocked via divination or listening."""
        cur = self.dungeon.current_node()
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
        superseded_count = len({str(n["supersedes"]) for n in self.notes if n.get("supersedes")})
        settled_facts = [
            {
                "fact_key": r["fact_key"],
                "question": r["question"],
                "outcome": r["outcome"],
                "likelihood": r["likelihood"],
                "beneficiary": r["beneficiary"],
                "complication": r["complication"]["text"] if r.get("complication") else None,
            }
            for r in self.oracle.history
        ]
        return {
            "current_node_id": cur.node_id,
            "current_node_label": cur.label,
            "current_node_public_label": cur.public_label or cur.label,
            "current_node_referee_notes": cur.referee_notes,
            "sensed_nodes": unlocked,
            "current_node_notes": self._active_notes(node_id=cur.node_id, status="active"),
            "campaign_notes": self._active_notes(exclude_node_id=cur.node_id, status="active"),
            "resolved_notes": self._active_notes(status="resolved"),
            "superseded_notes_count": superseded_count,
            "settled_oracle_facts": settled_facts,
            "oracle_sparks": copy.deepcopy(self.oracle.sparks),
            "adjudications": copy.deepcopy(self.adjudications),
        }


def audit_session(ledger: Ledger, deck: SealedDeck | None = None) -> dict[str, Any]:
    """Audit ledger continuity and enforce semantic verification guardrails."""
    chain_errors = ledger.verify_chain()
    has_genesis = bool(ledger.events and ledger.events[0].kind == "session_init")
    oracle_rows = [ev.payload["result"] for ev in ledger.events if ev.kind == "oracle_yes_no"]
    dup_attempts = sum(1 for ev in ledger.events if ev.kind == "refused_oracle_duplicate")

    favorable = {"likely", "very_likely", "practically_certain"}
    party_rows = [r for r in oracle_rows if r.get("beneficiary") == "party"]
    party_fav = sum(1 for r in party_rows if r.get("likelihood") in favorable)
    party_ratio = (party_fav / len(party_rows)) if party_rows else 0.0
    yes_ratio = (sum(1 for r in oracle_rows if r.get("outcome") in ("yes", "yes_but")) / len(oracle_rows)) if oracle_rows else 0.0

    sit_mods = [
        int(ev.payload.get("params", {}).get("situational_mod", 0))
        for ev in ledger.events
        if int(ev.payload.get("params", {}).get("situational_mod", 0)) != 0
    ]
    pos_sit = sum(1 for m in sit_mods if m > 0)
    sit_skew = len(sit_mods) >= 5 and (pos_sit / len(sit_mods)) > 0.75

    turns = [
        ev.payload["result"]["turn"].get("campaign_turns_total")
        for ev in ledger.events
        if isinstance(ev.payload.get("result", {}).get("turn"), dict)
    ]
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
    audit_passed = (
        has_genesis
        and len(chain_errors) == 0
        and turn_monotonic
        and reaction_ok
        and dead_guard_ok
        and reveals_valid
    )

    recorded_notes = sum(1 for ev in ledger.events if ev.kind == "record_note")
    adj_notes = sum(
        1
        for ev in ledger.events
        if ev.kind == "adjudicate"
        and isinstance(ev.payload.get("result", {}).get("applied_effects"), dict)
        and "note" in ev.payload["result"]["applied_effects"]
    )
    init_notes = int(ledger.events[0].payload.get("result", {}).get("initial_notes_count", 0)) if has_genesis else 0

    return {
        "audit_passed": audit_passed,
        "events_count": len(ledger),
        "has_genesis": has_genesis,
        "chain_valid": len(chain_errors) == 0,
        "chain_errors": chain_errors,
        "turn_monotonic": turn_monotonic,
        "reaction_before_combat_ok": reaction_ok,
        "dead_actor_guard_ok": dead_guard_ok,
        "sealed_reveals_valid": reveals_valid,
        "oracle_queries": len(oracle_rows),
        "notes_count": recorded_notes + adj_notes + init_notes,
        "recorded_notes_count": recorded_notes,
        "adjudications_count": sum(1 for ev in ledger.events if ev.kind == "adjudicate"),
        "duplicate_fact_key_attempts": dup_attempts,
        "party_favorable_ratio": round(party_ratio, 3),
        "overall_yes_ratio": round(yes_ratio, 3),
        "oracle_skew_warning": (len(party_rows) >= 5 and party_ratio > 0.75) or (len(oracle_rows) >= 8 and yes_ratio > 0.8),
        "situational_mods_count": len(sit_mods),
        "situational_mod_skew_warning": sit_skew,
        "tail_hash": ledger.tail_hash(),
    }


def replay_from_ledger(
    jsonl_text: str,
    ruleset: Ruleset | None = None,
    sealed_cards: list[dict[str, Any]] | None = None,
    sealed_salts: list[str] | None = None,
    deck_secret: str = "default-demo-deck",
    module_spec: dict[str, Any] | None = None,
    world_state: dict[str, Any] | None = None,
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
    expected_whash = canonical_world_state_hash(world_state) if world_state is not None else None
    if genesis_params.get("world_state_hash") != expected_whash:
        raise ValueError("World state hash mismatch during ledger replay")

    session = RefereeSession(
        master_seed=genesis_params["master_seed"],
        ruleset=rs,
        party_spec=genesis_params["party_spec"],
        sealed_cards=sealed_cards,
        sealed_salts=sealed_salts,
        deck_secret=deck_secret,
        test_hooks=genesis_params.get("test_hooks"),
        module_spec=module_spec,
        world_state=world_state,
        _from_replay=False,
    )
    expected_commitments = genesis_params.get("deck_commitments")
    if expected_commitments is not None and session.deck.commitments != expected_commitments:
        raise ValueError("Sealed deck commitments mismatch during ledger replay")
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
    world_state: dict[str, Any] | None = None,
) -> tuple[RefereeSession, list[dict[str, Any]]]:
    session = RefereeSession(
        master_seed=master_seed,
        ruleset=ruleset,
        party_spec=party_spec,
        sealed_cards=sealed_cards,
        sealed_salts=sealed_salts,
        deck_secret=deck_secret,
        module_spec=module_spec,
        world_state=world_state,
    )
    outputs = [session.dispatch(cmd["command_id"], cmd["action"], cmd.get("params")) for cmd in commands]
    return session, outputs
