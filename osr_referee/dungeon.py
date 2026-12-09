"""Procedural orthogonal dungeon generator and hash-committed SealedDeck."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass, field
from typing import Any

from .dice import DiceStream, roll_dice
from .rules import Ruleset


def _lookup_d_row(rows: list[dict[str, Any]], roll: int) -> dict[str, Any]:
    for row in rows:
        if int(row["min"]) <= roll <= int(row["max"]):
            return row
    return rows[-1]


class SealedDeck:
    """Hash-committed mystery deck allowing reveals solely on Table 4.9=18 or 4.11=20."""

    VALID_TRIGGERS = {"contents_18", "trap_20"}

    def __init__(self, cards: list[dict[str, Any]], salts: list[str] | None = None) -> None:
        if not cards:
            raise ValueError("SealedDeck requires at least one card")
        self._cards = [dict(c) for c in cards]
        self._salts = [s for s in salts] if salts is not None else [secrets.token_hex(16) for _ in cards]
        if len(self._salts) != len(self._cards):
            raise ValueError("Salts length must match cards length")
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

    def reveal(self, trigger_source: str) -> dict[str, Any]:
        if trigger_source not in self.VALID_TRIGGERS:
            raise PermissionError(
                f"SealedDeck reveal denied for trigger {trigger_source!r}; requires contents_18 or trap_20"
            )
        if self._cursor >= len(self._cards):
            return {"exhausted": True, "trigger": trigger_source}
        idx = self._cursor
        self._cursor += 1
        record = {
            "index": idx,
            "trigger": trigger_source,
            "salt": self._salts[idx],
            "card": self._cards[idx],
            "commitment_sha256": self.commitments[idx]["sha256"],
        }
        self.revealed.append(record)
        return record

    def verify_reveal(self, record: dict[str, Any]) -> bool:
        idx = int(record["index"])
        expected = self.commitments[idx]["sha256"]
        payload = json.dumps({"salt": record["salt"], "card": record["card"]}, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest() == expected


@dataclass
class DungeonNode:
    node_id: str
    depth: int
    kind: str  # "chamber", "corridor", "stairs"
    x: int
    y: int
    facing_deg: int
    width_ft: int
    height_ft: int
    shape: str
    exits: list[dict[str, Any]] = field(default_factory=list)
    contents_kind: str = "empty"
    trap: dict[str, Any] | None = None
    treasure_gp: int = 0
    sealed_card: dict[str, Any] | None = None
    visited: bool = False


class DungeonGraph:
    """90-degree orthogonal procedural dungeon layout initialized at Depth 1 Entrance."""

    _DIR_DELTAS = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}

    def __init__(self) -> None:
        self.nodes: dict[str, DungeonNode] = {}
        self.current_node_id: str = "N000"
        self._next_num = 1
        entrance = DungeonNode(
            node_id="N000",
            depth=1,
            kind="chamber",
            x=0,
            y=0,
            facing_deg=0,
            width_ft=20,
            height_ft=30,
            shape="entrance_hall",
            exits=[
                {"exit_id": "N000_E0", "wall": "north", "facing_deg": 0, "target_id": None, "is_door": True, "is_secret": False, "secret_found": True},
                {"exit_id": "N000_E1", "wall": "east", "facing_deg": 90, "target_id": None, "is_door": False, "is_secret": False, "secret_found": True},
            ],
            contents_kind="entrance",
            visited=True,
        )
        self.nodes["N000"] = entrance

    def current_node(self) -> DungeonNode:
        return self.nodes[self.current_node_id]

    def _new_id(self) -> str:
        nid = f"N{self._next_num:03d}"
        self._next_num += 1
        return nid

    def _generate_node(
        self,
        parent: DungeonNode,
        exit_index: int,
        rng: DiceStream,
        treasure_rng: DiceStream,
        ruleset: Ruleset,
        deck: SealedDeck | None,
    ) -> DungeonNode:
        ex = parent.exits[exit_index]
        facing = int(ex["facing_deg"]) % 360
        dx, dy = self._DIR_DELTAS[facing]
        nx, ny = parent.x + dx, parent.y + dy
        depth = parent.depth

        per_roll = rng.randint(1, 20)
        per = _lookup_d_row(ruleset.dungeon_gen["periodic_check_d20"], per_roll)
        kind_raw = per["kind"]

        nid = self._new_id()
        width_row = _lookup_d_row(ruleset.dungeon_gen["passage_width_d12"], rng.randint(1, 12))
        width_ft = int(width_row["width_ft"])
        height_ft = 60
        shape = "corridor"
        node_kind = "corridor"
        exits: list[dict[str, Any]] = []
        contents = "empty"
        trap = None
        treasure_gp = 0
        sealed_card = None

        if kind_raw in ("chamber", "door"):
            node_kind = "chamber"
            ch = _lookup_d_row(ruleset.dungeon_gen["chamber_shapes_d12"], rng.randint(1, 12))
            if ch["shape"] == "unusual":
                un = _lookup_d_row(ruleset.dungeon_gen["unusual_shape_d12"], rng.randint(1, 12))
                shape = un["shape"]
                width_ft = height_ft = int(un["diameter_ft"])
            else:
                shape = ch["shape"]
                width_ft = int(ch["width_ft"])
                height_ft = int(ch["height_ft"])
            exit_cnt = int(_lookup_d_row(ruleset.dungeon_gen["exit_count_d6"], rng.randint(1, 6))["exits"])
            for ei in range(exit_cnt):
                loc = _lookup_d_row(ruleset.dungeon_gen["exit_location_d12"], rng.randint(1, 12))
                e_facing = (facing + int(loc["direction_deg"])) % 360
                exits.append(
                    {
                        "exit_id": f"{nid}_E{ei}",
                        "wall": loc["wall"],
                        "facing_deg": e_facing,
                        "target_id": None,
                        "is_door": rng.randint(1, 6) <= 3,
                        "is_secret": False,
                        "secret_found": True,
                    }
                )
            cnt_roll = rng.randint(1, 20)
            contents = _lookup_d_row(ruleset.dungeon_gen["chamber_contents_d20"], cnt_roll)["kind"]
            if contents == "sealed_envelope":
                if deck is not None and deck.remaining_count() > 0:
                    sealed_card = deck.reveal("contents_18")
                else:
                    contents = "empty"
            elif contents == "trap":
                tr_roll = rng.randint(1, 20)
                trap = dict(_lookup_d_row(ruleset.dungeon_gen["traps_d20"], tr_roll))
                if trap["kind"] == "sealed_envelope" and deck is not None and deck.remaining_count() > 0:
                    sealed_card = deck.reveal("trap_20")
                elif trap["kind"] == "secret_door":
                    exits.append(
                        {
                            "exit_id": f"{nid}_S0",
                            "wall": "side",
                            "facing_deg": (facing + 90) % 360,
                            "target_id": None,
                            "is_door": True,
                            "is_secret": True,
                            "secret_found": False,
                        }
                    )
            if contents in ("monster_and_treasure", "unguarded_treasure"):
                t_row = next(
                    (r for r in ruleset.dungeon_gen["treasure_by_depth"] if r["min_depth"] <= depth <= r["max_depth"]),
                    ruleset.dungeon_gen["treasure_by_depth"][-1],
                )
                gp = roll_dice(t_row["gp_dice"], treasure_rng)[0] * int(t_row["gp_mult"])
                sp = roll_dice(t_row["sp_dice"], treasure_rng)[0] * int(t_row["sp_mult"])
                treasure_gp = gp + max(1, sp // 10)
        elif kind_raw == "stairs":
            node_kind = "stairs"
            st = _lookup_d_row(ruleset.dungeon_gen["stairs_d20"], rng.randint(1, 20))
            depth = max(1, parent.depth + int(st["delta_depth"]))
            shape = "stairs"
            exits.append(
                {"exit_id": f"{nid}_E0", "wall": "landing", "facing_deg": facing, "target_id": None, "is_door": False, "is_secret": False, "secret_found": True}
            )
        elif kind_raw == "trap_trigger":
            tr_roll = rng.randint(1, 20)
            trap = dict(_lookup_d_row(ruleset.dungeon_gen["traps_d20"], tr_roll))
            if trap["kind"] == "sealed_envelope" and deck is not None and deck.remaining_count() > 0:
                sealed_card = deck.reveal("trap_20")
            exits.append(
                {"exit_id": f"{nid}_E0", "wall": "opposite", "facing_deg": facing, "target_id": None, "is_door": False, "is_secret": False, "secret_found": True}
            )
        elif kind_raw == "dead_end":
            exits.append(
                {"exit_id": f"{nid}_S0", "wall": "end", "facing_deg": facing, "target_id": None, "is_door": True, "is_secret": True, "secret_found": False}
            )
        else:
            turn = 0
            if kind_raw == "side_passage_or_turn":
                turn = int(_lookup_d_row(ruleset.dungeon_gen["orthogonal_turns_d12"], rng.randint(1, 12))["turn_deg"])
            new_facing = (facing + turn) % 360
            exits.append(
                {"exit_id": f"{nid}_E0", "wall": "opposite", "facing_deg": new_facing, "target_id": None, "is_door": False, "is_secret": False, "secret_found": True}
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
            exits=exits,
            contents_kind=contents,
            trap=trap,
            treasure_gp=treasure_gp,
            sealed_card=sealed_card,
            visited=False,
        )
        self.nodes[nid] = node
        ex["target_id"] = nid
        return node

    def move_through_exit(
        self,
        exit_index: int,
        rng: DiceStream,
        treasure_rng: DiceStream,
        ruleset: Ruleset,
        deck: SealedDeck | None = None,
    ) -> DungeonNode:
        cur = self.current_node()
        if exit_index < 0 or exit_index >= len(cur.exits):
            raise IndexError(f"Invalid exit_index {exit_index} for {cur.node_id}")
        ex = cur.exits[exit_index]
        if ex["is_secret"] and not ex["secret_found"]:
            raise PermissionError("Cannot traverse undiscovered secret door")
        if ex["target_id"] is None:
            node = self._generate_node(cur, exit_index, rng, treasure_rng, ruleset, deck)
        else:
            node = self.nodes[ex["target_id"]]
        node.visited = True
        self.current_node_id = node.node_id
        return node

    def pregen_for_info_spell(
        self,
        rng: DiceStream,
        treasure_rng: DiceStream,
        ruleset: Ruleset,
        deck: SealedDeck | None = None,
    ) -> list[str]:
        """Pre-generate unvisited exits adjacent to current node (without marking visited) for ESP/Locate."""
        cur = self.current_node()
        created: list[str] = []
        for idx, ex in enumerate(cur.exits):
            if ex["target_id"] is None:
                node = self._generate_node(cur, idx, rng, treasure_rng, ruleset, deck)
                created.append(node.node_id)
        return created


def render_ascii_map(graph: DungeonGraph, include_unvisited: bool = False) -> str:
    shown = [n for n in graph.nodes.values() if n.visited or include_unvisited]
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
            elif node.kind == "chamber":
                cells.append("[C]")
            elif node.kind == "stairs":
                cells.append("[S]")
            else:
                cells.append(" + ")
        rows.append("".join(cells))
    return "\n".join(rows)
