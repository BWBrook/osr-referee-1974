"""Bidirectional orthogonal procedural dungeon graph and deterministic SealedDeck."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .dice import DiceStream, RngBank, roll_dice
from .rules import Ruleset


def _lookup_d_row(rows: list[dict[str, Any]], roll: int) -> dict[str, Any]:
    for row in rows:
        if int(row["min"]) <= roll <= int(row["max"]):
            return row
    return rows[-1]


class SealedDeck:
    """Hash-committed mystery deck allowing reveals strictly on room entry for contents_18 / trap_20."""

    VALID_TRIGGERS = {"contents_18", "trap_20"}

    def __init__(
        self,
        cards: list[dict[str, Any]],
        salts: list[str] | None = None,
        deck_secret: str = "default-demo-deck",
    ) -> None:
        if not cards:
            raise ValueError("SealedDeck requires at least one card")
        self._cards = [copy.deepcopy(c) for c in cards]
        if salts is not None:
            if len(salts) != len(self._cards):
                raise ValueError("Salts length must match cards length")
            self._salts = [str(s) for s in salts]
        else:
            self._salts = [
                hashlib.sha256(f"{deck_secret}::card::{idx}".encode("utf-8")).hexdigest()[:32]
                for idx in range(len(self._cards))
            ]
        self.commitments: list[dict[str, Any]] = []
        for idx, (card, salt) in enumerate(zip(self._cards, self._salts)):
            payload = json.dumps({"salt": salt, "card": card}, sort_keys=True, separators=(",", ":"))
            self.commitments.append({"index": idx, "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest()})
        self.revealed: list[dict[str, Any]] = []
        self._cursor = 0

    def remaining_count(self) -> int:
        return len(self._cards) - self._cursor

    def peek_unrevealed(self) -> None:
        raise PermissionError("Unrevealed SealedDeck contents cannot be inspected before engine trigger")

    def reveal(self, trigger_source: str, node_id: str = "") -> dict[str, Any]:
        if trigger_source not in self.VALID_TRIGGERS:
            raise PermissionError(
                f"SealedDeck reveal denied for trigger {trigger_source!r}; requires contents_18 or trap_20"
            )
        if self._cursor >= len(self._cards):
            return {"exhausted": True, "trigger": trigger_source, "node_id": node_id}
        idx = self._cursor
        self._cursor += 1
        record = {
            "index": idx,
            "trigger": trigger_source,
            "node_id": node_id,
            "salt": self._salts[idx],
            "card": copy.deepcopy(self._cards[idx]),
            "commitment_sha256": self.commitments[idx]["sha256"],
        }
        self.revealed.append(copy.deepcopy(record))
        return record

    def verify_reveal(self, record: dict[str, Any]) -> bool:
        if record.get("trigger") not in self.VALID_TRIGGERS:
            return False
        idx = int(record["index"])
        if idx < 0 or idx >= len(self.commitments):
            return False
        expected = self.commitments[idx]["sha256"]
        payload = json.dumps({"salt": record["salt"], "card": record["card"]}, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest() == expected


def validate_sealed_deck_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a custom SealedDeck JSON payload."""
    if not isinstance(spec, dict):
        raise ValueError("Sealed deck specification must be a JSON object")
    cards = spec.get("cards")
    if not isinstance(cards, list) or not cards:
        raise ValueError("Sealed deck 'cards' must be a non-empty list")

    norm_cards: list[dict[str, Any]] = []
    for idx, card in enumerate(cards):
        if not isinstance(card, dict):
            raise ValueError(f"Sealed deck card at index {idx} must be an object")
        cid = card.get("id")
        title = card.get("title")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError(f"Sealed deck card at index {idx} requires non-empty string 'id'")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"Sealed deck card at index {idx} requires non-empty string 'title'")
        norm_cards.append(copy.deepcopy(card))

    salts = spec.get("salts")
    norm_salts: list[str] | None = None
    if salts is not None:
        if not isinstance(salts, list) or len(salts) != len(norm_cards):
            raise ValueError("Sealed deck 'salts' must be a list matching 'cards' length")
        norm_salts = []
        for idx, salt in enumerate(salts):
            if not isinstance(salt, str) or not salt.strip():
                raise ValueError(f"Sealed deck salt at index {idx} must be a non-empty string")
            norm_salts.append(salt)

    deck_secret = spec.get("deck_secret")
    if deck_secret is not None:
        if not isinstance(deck_secret, str) or not deck_secret.strip():
            raise ValueError("Sealed deck 'deck_secret' must be a non-empty string")

    return {
        "deck_id": str(spec.get("deck_id", "custom_deck")),
        "deck_secret": deck_secret,
        "cards": norm_cards,
        "salts": norm_salts,
    }


def load_sealed_deck_file(path: Path | str) -> dict[str, Any]:
    """Read and validate a custom sealed-deck JSON file from disk."""
    raw = Path(path).read_text(encoding="utf-8")
    return validate_sealed_deck_spec(json.loads(raw))


@dataclass
class DungeonNode:
    node_id: str
    depth: int
    kind: str  # "chamber", "corridor", "stairs", "cave"
    x: int
    y: int
    facing_deg: int
    width_ft: int
    height_ft: int
    shape: str
    distance_ft: int = 60
    exits: list[dict[str, Any]] = field(default_factory=list)
    contents_kind: str = "empty"
    monsters_spawned: bool = False
    wandering_on_entry: bool = False
    trap: dict[str, Any] | None = None
    treasure: dict[str, Any] | None = None
    cave_or_pool: dict[str, Any] | None = None
    pending_sealed_trigger: str | None = None
    sealed_card: dict[str, Any] | None = None
    visited: bool = False
    label: str = ""
    description_brief: str = ""
    read_aloud: str = ""
    referee_notes: str = ""
    features: dict[str, str] = field(default_factory=dict)
    on_enter_clues: list[str] = field(default_factory=list)
    treasure_guarded_by_truce: bool = False
    surface_exit: bool = False
    search_clues: list[dict[str, Any]] = field(default_factory=list)
    listen_clues: dict[str, dict[str, Any]] = field(default_factory=dict)
    encounters: list[dict[str, Any]] = field(default_factory=list)
    alternate_treasure_on_satiate: dict[str, Any] | None = None
    special_event: dict[str, Any] | None = None
    lingering_encounter: Any = None


def _normalize_treasure(tr: dict[str, Any] | None) -> dict[str, Any] | None:
    if tr is None:
        return None
    return {
        "gp": int(tr.get("gp", 0)),
        "ep": int(tr.get("ep", 0)),
        "sp": int(tr.get("sp", 0)),
        "cp": int(tr.get("cp", 0)),
        "gems_count": int(tr.get("gems_count", 0)),
        "gems_value_gp": int(tr.get("gems_value_gp", 0)),
        "magic_items": list(tr.get("magic_items", [])),
        "key_items": list(tr.get("key_items", [])),
        "claimed": bool(tr.get("claimed", False)),
    }


class DungeonGraph:
    """Bidirectional collision-safe orthogonal dungeon layout capped at Depth 4."""

    _DIR_DELTAS = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}

    def __init__(self, ruleset: Ruleset, rng_bank: RngBank) -> None:
        self.nodes: dict[str, DungeonNode] = {}
        self.coords: dict[tuple[int, int, int], str] = {}
        self.current_node_id: str = "N000"
        self.surface_exit_node_ids: set[str] = {"N000"}
        self.visited_order: list[str] = ["N000"]
        self.is_authored: bool = False
        self._next_num = 1

        ent_rng = rng_bank.derive_stream("map::entrance")
        ent_row = _lookup_d_row(ruleset.dungeon_gen["entrance_room_d6"], ent_rng.randint(1, 6))
        exits: list[dict[str, Any]] = []
        wall_names = ("north", "east", "west", "south")
        facings = (0, 90, 270, 180)
        for ei in range(int(ent_row["exits"])):
            exits.append(
                {
                    "exit_id": f"N000_E{ei}",
                    "wall": wall_names[ei % 4],
                    "facing_deg": facings[ei % 4],
                    "target_id": None,
                    "is_door": ei == 0,
                    "door_state": "closed" if ei == 0 else "open",
                    "is_secret": False,
                    "secret_found": True,
                    "is_stairs": False,
                    "stairs_delta_depth": 0,
                }
            )

        entrance = DungeonNode(
            node_id="N000",
            depth=1,
            kind="chamber",
            x=0,
            y=0,
            facing_deg=0,
            width_ft=int(ent_row["width_ft"]),
            height_ft=int(ent_row["height_ft"]),
            shape=str(ent_row["shape"]),
            distance_ft=int(ent_row["height_ft"]),
            exits=exits,
            contents_kind="entrance",
            visited=True,
        )
        self.nodes["N000"] = entrance
        self.coords[(1, 0, 0)] = "N000"

    @classmethod
    def from_module(cls, module_spec: dict[str, Any]) -> "DungeonGraph":
        """Construct a pre-mapped DungeonGraph from a validated authored module spec."""
        graph = cls.__new__(cls)
        graph.nodes = {}
        graph.coords = {}
        graph.current_node_id = str(module_spec["start_node_id"])
        graph.surface_exit_node_ids = set()
        graph.visited_order = [graph.current_node_id]
        graph.is_authored = True
        graph._next_num = 1

        for nid, raw in module_spec["nodes"].items():
            exits = []
            for ex in raw.get("exits", []):
                exits.append(
                    {
                        "exit_id": str(ex["exit_id"]),
                        "wall": str(ex.get("wall", "north")),
                        "facing_deg": int(ex.get("facing_deg", 0)),
                        "target_id": ex.get("target_id"),
                        "distance_ft": int(ex["distance_ft"]) if ex.get("distance_ft") is not None else None,
                        "is_door": bool(ex.get("is_door", False)),
                        "door_state": str(ex.get("door_state", "open")),
                        "is_secret": bool(ex.get("is_secret", False)),
                        "secret_found": bool(ex.get("secret_found", not ex.get("is_secret", False))),
                        "is_stairs": bool(ex.get("is_stairs", False)),
                        "stairs_delta_depth": int(ex.get("stairs_delta_depth", 0)),
                        "requires_key": ex.get("requires_key"),
                        "unbashable": bool(ex.get("unbashable", False)),
                        "blocked_reason": ex.get("blocked_reason"),
                        "visible_from": str(ex.get("visible_from", "")),
                        "traversed": bool(ex.get("traversed", False)),
                    }
                )
            clues = []
            for cl in raw.get("search_clues", []):
                c_copy = copy.deepcopy(cl)
                c_copy.setdefault("found", False)
                clues.append(c_copy)
            waves = []
            for wv in raw.get("encounters", []):
                w_copy = copy.deepcopy(wv)
                w_copy.setdefault("spawned", False)
                waves.append(w_copy)
            trap = copy.deepcopy(raw.get("trap"))
            if trap is not None:
                trap.setdefault("triggered", False)
                trap.setdefault("disarmed", False)
                trap.setdefault("trigger_on", "enter_room")
            special_event = copy.deepcopy(raw.get("special_event"))
            if special_event is not None:
                special_event.setdefault("resolved", False)

            node = DungeonNode(
                node_id=str(nid),
                depth=int(raw.get("depth", 1)),
                kind=str(raw.get("kind", "chamber")),
                x=int(raw.get("x", 0)),
                y=int(raw.get("y", 0)),
                facing_deg=int(raw.get("facing_deg", 0)),
                width_ft=int(raw.get("width_ft", 30)),
                height_ft=int(raw.get("height_ft", 30)),
                shape=str(raw.get("shape", "square")),
                distance_ft=int(raw.get("distance_ft", raw.get("height_ft", 30))),
                exits=exits,
                contents_kind=str(raw.get("contents_kind", "empty")),
                trap=trap,
                treasure=_normalize_treasure(raw.get("treasure")),
                cave_or_pool=copy.deepcopy(raw.get("cave_or_pool")),
                visited=(str(nid) == graph.current_node_id),
                label=str(raw.get("label", nid)),
                description_brief=str(raw.get("description_brief", "")),
                read_aloud=str(raw.get("read_aloud", "")),
                referee_notes=str(raw.get("referee_notes", "")),
                features=dict(raw.get("features", {})),
                on_enter_clues=list(raw.get("on_enter_clues", [])),
                surface_exit=bool(raw.get("surface_exit", False)),
                search_clues=clues,
                listen_clues=copy.deepcopy(raw.get("listen_clues", {})),
                encounters=waves,
                alternate_treasure_on_satiate=_normalize_treasure(raw.get("alternate_treasure_on_satiate")),
                special_event=special_event,
            )
            graph.nodes[node.node_id] = node
            graph.coords[(node.depth, node.x, node.y)] = node.node_id
            if node.surface_exit:
                graph.surface_exit_node_ids.add(node.node_id)

        if not graph.surface_exit_node_ids:
            graph.surface_exit_node_ids.add(graph.current_node_id)
        return graph

    def current_node(self) -> DungeonNode:
        return self.nodes[self.current_node_id]

    def find_exit(self, node: DungeonNode, exit_id: str | None = None, exit_index: int | None = None) -> tuple[int, dict[str, Any]]:
        if exit_id is not None:
            for idx, ex in enumerate(node.exits):
                if ex["exit_id"] == exit_id:
                    return idx, ex
            raise ValueError(f"Exit {exit_id!r} not found on node {node.node_id}")
        if exit_index is not None:
            if exit_index < 0 or exit_index >= len(node.exits):
                raise IndexError(f"Invalid exit_index {exit_index} for {node.node_id}")
            return exit_index, node.exits[exit_index]
        raise ValueError("Must supply exit_id or exit_index")

    def _new_id(self) -> str:
        nid = f"N{self._next_num:03d}"
        self._next_num += 1
        return nid

    def _ensure_reciprocal_link(self, source: DungeonNode, target: DungeonNode, facing_deg: int) -> None:
        if any(e["target_id"] == source.node_id for e in target.exits):
            return
        target.exits.insert(
            0,
            {
                "exit_id": f"{target.node_id}_BACK_{len(target.exits)}",
                "wall": "return",
                "facing_deg": (facing_deg + 180) % 360,
                "target_id": source.node_id,
                "is_door": False,
                "door_state": "open",
                "is_secret": False,
                "secret_found": True,
                "is_stairs": source.depth != target.depth,
                "stairs_delta_depth": source.depth - target.depth,
            },
        )

    def _place_coords(self, parent: DungeonNode, facing: int, target_depth: int) -> tuple[int, int, int]:
        dx, dy = self._DIR_DELTAS[facing]
        nx, ny = parent.x + dx, parent.y + dy
        if (target_depth, nx, ny) not in self.coords:
            return target_depth, nx, ny
        # Probe open cardinal offsets on that depth before extending radially
        for step in (1, 2):
            for ox, oy in ((dx * step, dy * step), (1 * step, 0), (0, 1 * step), (-1 * step, 0), (0, -1 * step)):
                cx, cy = parent.x + ox, parent.y + oy
                if (target_depth, cx, cy) not in self.coords:
                    return target_depth, cx, cy
        k = 3
        while (target_depth, parent.x + dx * k, parent.y + dy * k) in self.coords:
            k += 1
        return target_depth, parent.x + dx * k, parent.y + dy * k

    def _roll_treasure(self, depth: int, rng: DiceStream, ruleset: Ruleset) -> dict[str, Any]:
        row = next(
            (r for r in ruleset.dungeon_gen["treasure_by_depth"] if int(r["min_depth"]) <= depth <= int(r["max_depth"])),
            ruleset.dungeon_gen["treasure_by_depth"][-1],
        )
        sp = roll_dice(row["sp_dice"], rng)[0] * int(row["sp_mult"])
        gp = roll_dice(row["gp_dice"], rng)[0] * int(row["gp_mult"]) if rng.percent() <= int(row["gp_presence_pct"]) else 0
        gems_count = roll_dice(row["gems_dice"], rng)[0] if rng.randint(1, 20) <= int(row["gems_d20_max"]) else 0
        gems_value_gp = sum(rng.choice([10, 50, 100, 500]) for _ in range(gems_count))
        magic_items = []
        if rng.randint(1, 20) <= int(row["magic_d20_max"]):
            magic_items.append(rng.choice(ruleset.dungeon_gen["starter_magic_items"]))
        return {
            "gp": gp,
            "sp": sp,
            "gems_count": gems_count,
            "gems_value_gp": gems_value_gp,
            "magic_items": magic_items,
            "claimed": False,
        }

    def _generate_node(
        self,
        parent: DungeonNode,
        ex: dict[str, Any],
        rng_bank: RngBank,
        ruleset: Ruleset,
    ) -> DungeonNode:
        facing = int(ex["facing_deg"]) % 360
        max_depth = int(ruleset.dungeon_gen.get("max_supported_depth", 4))

        # Handle stair traversal explicitly chosen by player
        if ex.get("is_stairs"):
            target_depth = max(1, min(max_depth, parent.depth + int(ex.get("stairs_delta_depth", 1))))
        else:
            target_depth = parent.depth

        # Check immediate neighbor collision first for same-depth loops
        dx, dy = self._DIR_DELTAS[facing]
        cand = (target_depth, parent.x + dx, parent.y + dy)
        if cand in self.coords and self.coords[cand] != parent.node_id and not ex.get("is_stairs"):
            existing = self.nodes[self.coords[cand]]
            ex["target_id"] = existing.node_id
            self._ensure_reciprocal_link(parent, existing, facing)
            return existing

        depth, nx, ny = self._place_coords(parent, facing, target_depth)
        gen_rng = rng_bank.derive_stream(f"map::{parent.node_id}::{ex['exit_id']}")

        per = _lookup_d_row(ruleset.dungeon_gen["periodic_check_d20"], gen_rng.randint(1, 20))
        kind_raw = per["kind"]

        nid = self._new_id()
        width_ft = int(_lookup_d_row(ruleset.dungeon_gen["passage_width_d12"], gen_rng.randint(1, 12))["width_ft"])
        height_ft = 60
        distance_ft = 60
        shape = "corridor"
        node_kind = "corridor"
        exits: list[dict[str, Any]] = [
            {
                "exit_id": f"{nid}_BACK",
                "wall": "return",
                "facing_deg": (facing + 180) % 360,
                "target_id": parent.node_id,
                "is_door": bool(ex.get("is_door", False)),
                "door_state": "open",
                "is_secret": False,
                "secret_found": True,
                "is_stairs": bool(ex.get("is_stairs", False)),
                "stairs_delta_depth": parent.depth - depth,
            }
        ]
        contents = "empty"
        wandering_on_entry = kind_raw == "wandering_monster"
        trap = None
        treasure = None
        cave_or_pool = None
        pending_sealed = None

        if kind_raw in ("chamber", "door"):
            is_room = kind_raw == "door"
            node_kind = "chamber"
            ch = _lookup_d_row(ruleset.dungeon_gen["chamber_shapes_d12"], gen_rng.randint(1, 12))
            if ch["shape"] == "unusual":
                un = _lookup_d_row(ruleset.dungeon_gen["unusual_shape_d12"], gen_rng.randint(1, 12))
                if un["shape"] == "irregular" and gen_rng.randint(1, 6) <= 2:
                    # Route cavernous irregular finds into cave + lake/pool generator (4.13-4.15)
                    node_kind = "cave"
                    cv = _lookup_d_row(ruleset.dungeon_gen["caves_d12"], gen_rng.randint(1, 12))
                    shape = "cavern"
                    width_ft, height_ft = int(cv["width_ft"]), int(cv["height_ft"])
                    if cv["check_pool"] or cv["check_lake"]:
                        lp = _lookup_d_row(ruleset.dungeon_gen["lakes_pools_d12"], gen_rng.randint(1, 12))
                        cave_or_pool = dict(lp)
                        if lp["magic"]:
                            cave_or_pool["magic_effect"] = _lookup_d_row(
                                ruleset.dungeon_gen["magic_pools_d12"], gen_rng.randint(1, 12)
                            )["effect"]
                else:
                    shape = str(un["shape"])
                    width_ft = height_ft = int(un["diameter_ft"])
            else:
                shape = str(ch["shape"])
                if is_room:
                    width_ft, height_ft = int(ch["room_alt"][0]), int(ch["room_alt"][1])
                else:
                    width_ft, height_ft = int(ch["width_ft"]), int(ch["height_ft"])
            distance_ft = max(30, min(60, height_ft))
            raw_exit_cnt = int(_lookup_d_row(ruleset.dungeon_gen["exit_count_d6"], gen_rng.randint(1, 6))["exits"])
            exit_cnt = max(1, raw_exit_cnt - 1) if is_room else raw_exit_cnt
            used_facings = {(facing + 180) % 360}
            for ei in range(exit_cnt):
                loc = _lookup_d_row(ruleset.dungeon_gen["exit_location_d12"], gen_rng.randint(1, 12))
                e_facing = (facing + int(loc["direction_deg"])) % 360
                if e_facing in used_facings:
                    e_facing = (e_facing + 90) % 360
                used_facings.add(e_facing)
                exits.append(
                    {
                        "exit_id": f"{nid}_E{ei}",
                        "wall": str(loc["wall"]),
                        "facing_deg": e_facing,
                        "target_id": None,
                        "is_door": gen_rng.randint(1, 6) <= 3,
                        "door_state": "closed",
                        "is_secret": False,
                        "secret_found": True,
                        "is_stairs": False,
                        "stairs_delta_depth": 0,
                    }
                )
            contents = str(_lookup_d_row(ruleset.dungeon_gen["chamber_contents_d20"], gen_rng.randint(1, 20))["kind"])
            if contents == "sealed_envelope":
                pending_sealed = "contents_18"
            elif contents == "trap":
                tr = dict(_lookup_d_row(ruleset.dungeon_gen["traps_d20"], gen_rng.randint(1, 20)))
                if tr["kind"] == "sealed_envelope":
                    pending_sealed = "trap_20"
                elif tr["kind"] == "gas_vent":
                    gas = _lookup_d_row(ruleset.dungeon_gen["gas_d12"], gen_rng.randint(1, 12))
                    tr["gas_effect"] = gas["effect"]
                    tr["hazard"] = gas["hazard"]
                elif tr["kind"] == "secret_door":
                    exits.append(
                        {
                            "exit_id": f"{nid}_S0",
                            "wall": "side",
                            "facing_deg": (facing + 90) % 360,
                            "target_id": None,
                            "is_door": True,
                            "door_state": "closed",
                            "is_secret": True,
                            "secret_found": False,
                            "is_stairs": False,
                            "stairs_delta_depth": 0,
                        }
                    )
                tr["triggered"] = False
                tr["disarmed"] = tr["kind"] in ("secret_door", "sealed_envelope")
                trap = tr
            if contents in ("monster_and_treasure", "unguarded_treasure"):
                treasure = self._roll_treasure(depth, gen_rng, ruleset)
        elif kind_raw == "stairs":
            node_kind = "stairs"
            st = _lookup_d_row(ruleset.dungeon_gen["stairs_d20"], gen_rng.randint(1, 20))
            delta = int(st["delta_depth"])
            clamped_target = max(1, min(max_depth, depth + delta))
            shape = "stairs_landing"
            distance_ft = 30
            exits.append(
                {
                    "exit_id": f"{nid}_STAIRS",
                    "wall": "stairwell",
                    "facing_deg": facing,
                    "target_id": None,
                    "is_door": False,
                    "door_state": "open",
                    "is_secret": False,
                    "secret_found": True,
                    "is_stairs": True,
                    "stairs_delta_depth": clamped_target - depth,
                    "stair_description": st["description"],
                }
            )
            exits.append(
                {
                    "exit_id": f"{nid}_E0",
                    "wall": "opposite",
                    "facing_deg": facing,
                    "target_id": None,
                    "is_door": False,
                    "door_state": "open",
                    "is_secret": False,
                    "secret_found": True,
                    "is_stairs": False,
                    "stairs_delta_depth": 0,
                }
            )
        elif kind_raw == "trap_trigger":
            tr = dict(_lookup_d_row(ruleset.dungeon_gen["traps_d20"], gen_rng.randint(1, 20)))
            if tr["kind"] == "sealed_envelope":
                pending_sealed = "trap_20"
            elif tr["kind"] == "gas_vent":
                gas = _lookup_d_row(ruleset.dungeon_gen["gas_d12"], gen_rng.randint(1, 12))
                tr["gas_effect"] = gas["effect"]
                tr["hazard"] = gas["hazard"]
            tr["triggered"] = False
            tr["disarmed"] = tr["kind"] in ("secret_door", "sealed_envelope")
            trap = tr
            exits.append(
                {
                    "exit_id": f"{nid}_E0",
                    "wall": "opposite",
                    "facing_deg": facing,
                    "target_id": None,
                    "is_door": False,
                    "door_state": "open",
                    "is_secret": False,
                    "secret_found": True,
                    "is_stairs": False,
                    "stairs_delta_depth": 0,
                }
            )
        elif kind_raw == "dead_end":
            shape = "alcove_end"
            distance_ft = 30
            # Keep return exit visible so dead ends never stall; add bonus secret door!
            exits.append(
                {
                    "exit_id": f"{nid}_S0",
                    "wall": "end",
                    "facing_deg": facing,
                    "target_id": None,
                    "is_door": True,
                    "door_state": "closed",
                    "is_secret": True,
                    "secret_found": False,
                    "is_stairs": False,
                    "stairs_delta_depth": 0,
                }
            )
        elif kind_raw == "side_passage_or_turn":
            turn = int(_lookup_d_row(ruleset.dungeon_gen["orthogonal_turns_d12"], gen_rng.randint(1, 12))["turn_deg"])
            new_facing = (facing + turn) % 360
            exits.append(
                {
                    "exit_id": f"{nid}_E0",
                    "wall": "branch",
                    "facing_deg": new_facing,
                    "target_id": None,
                    "is_door": False,
                    "door_state": "open",
                    "is_secret": False,
                    "secret_found": True,
                    "is_stairs": False,
                    "stairs_delta_depth": 0,
                }
            )
            if gen_rng.randint(1, 6) <= 3:
                exits.append(
                    {
                        "exit_id": f"{nid}_E1",
                        "wall": "ahead",
                        "facing_deg": facing,
                        "target_id": None,
                        "is_door": False,
                        "door_state": "open",
                        "is_secret": False,
                        "secret_found": True,
                        "is_stairs": False,
                        "stairs_delta_depth": 0,
                    }
                )
        else:
            exits.append(
                {
                    "exit_id": f"{nid}_E0",
                    "wall": "opposite",
                    "facing_deg": facing,
                    "target_id": None,
                    "is_door": False,
                    "door_state": "open",
                    "is_secret": False,
                    "secret_found": True,
                    "is_stairs": False,
                    "stairs_delta_depth": 0,
                }
            )

        node = DungeonNode(
            node_id=nid,
            depth=depth,
            kind=node_kind,
            x=nx,
            y=ny,
            facing_deg=facing,
            width_ft=width_ft,
            height_ft=height_ft,
            shape=shape,
            distance_ft=distance_ft,
            exits=exits,
            contents_kind=contents,
            wandering_on_entry=wandering_on_entry,
            trap=trap,
            treasure=treasure,
            cave_or_pool=cave_or_pool,
            pending_sealed_trigger=pending_sealed,
            visited=False,
        )
        self.nodes[nid] = node
        self.coords[(depth, nx, ny)] = nid
        ex["target_id"] = nid
        return node

    def enter_node(self, node: DungeonNode, deck: SealedDeck | None = None) -> DungeonNode:
        node.visited = True
        self.current_node_id = node.node_id
        if not self.visited_order or self.visited_order[-1] != node.node_id:
            self.visited_order.append(node.node_id)
        if node.pending_sealed_trigger and node.sealed_card is None and deck is not None and deck.remaining_count() > 0:
            node.sealed_card = deck.reveal(node.pending_sealed_trigger, node_id=node.node_id)
            node.pending_sealed_trigger = None
        return node

    def move_through_exit(
        self,
        rng_bank: RngBank,
        ruleset: Ruleset,
        deck: SealedDeck | None = None,
        exit_id: str | None = None,
        exit_index: int | None = None,
    ) -> tuple[DungeonNode, bool]:
        """Move through an exit; returns (destination_node, first_time_entered)."""
        cur = self.current_node()
        _, ex = self.find_exit(cur, exit_id=exit_id, exit_index=exit_index)
        if ex["is_secret"] and not ex["secret_found"]:
            raise PermissionError("Cannot traverse undiscovered secret door")
        first_visit = ex["target_id"] is None
        if ex["target_id"] is None:
            if self.is_authored:
                raise PermissionError(str(ex.get("blocked_reason") or "Passage is impassable"))
            node = self._generate_node(cur, ex, rng_bank, ruleset)
        else:
            node = self.nodes[ex["target_id"]]
            first_visit = not node.visited
        ex["traversed"] = True
        for rex in node.exits:
            if rex.get("target_id") == cur.node_id:
                rex["traversed"] = True
        self.enter_node(node, deck)
        return node, first_visit

    def pregen_for_info_spell(self, rng_bank: RngBank, ruleset: Ruleset) -> list[str]:
        """Pre-generate unvisited exits WITHOUT visiting or triggering SealedDeck reveals."""
        cur = self.current_node()
        created: list[str] = []
        for ex in cur.exits:
            if ex["target_id"] is None and (not ex["is_secret"] or ex["secret_found"]):
                node = self._generate_node(cur, ex, rng_bank, ruleset)
                created.append(node.node_id)
        return created


def render_ascii_map(graph: DungeonGraph, depth: int | None = None, include_unvisited: bool = False) -> str:
    target_depth = graph.current_node().depth if depth is None else int(depth)
    shown = [n for n in graph.nodes.values() if n.depth == target_depth and (n.visited or include_unvisited)]
    if not shown:
        return "(empty)"
    xs = [n.x for n in shown]
    ys = [n.y for n in shown]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    by_xy = {(n.x, n.y): n for n in shown}
    rows: list[str] = []
    for y in range(max_y, min_y - 1, -1):
        cells = []
        for x in range(min_x, max_x + 1):
            node = by_xy.get((x, y))
            if node is None:
                cells.append(" . ")
            elif node.node_id == graph.current_node_id:
                cells.append("[*]")
            elif node.kind in ("chamber", "cave"):
                cells.append("[C]")
            elif node.kind == "stairs":
                cells.append("[S]")
            else:
                cells.append(" + ")
        rows.append("".join(cells))
    return "\n".join(rows)
