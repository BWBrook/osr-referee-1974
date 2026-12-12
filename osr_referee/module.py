"""Loader and structural validator for JSON authored dungeon modules."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

_ALLOWED_ARMOR_TYPES = {
    "no_armor",
    "leather",
    "leather_shield",
    "chain",
    "chain_shield",
    "plate",
    "plate_shield",
    "shield_only",
}

_REQUIRED_CUSTOM_MONSTER_FIELDS = (
    "name",
    "tier",
    "hd_dice",
    "hd_pip",
    "min_hp",
    "ac",
    "move_in",
    "attacks",
    "damage",
    "morale",
    "alignment",
    "sweep_eligible",
    "armor_type",
    "worn_armor",
    "mindless",
    "save_as",
    "xp_value",
    "observable_clue",
)


def canonical_module_hash(module_spec: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 hex digest over canonical JSON module data."""
    payload = json.dumps(module_spec, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_module_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate structure, graph links, coordinates, and custom monster schemas."""
    if not isinstance(spec, dict):
        raise ValueError("Module specification must be a JSON object")
    for req in ("module_id", "title", "start_node_id", "nodes"):
        if req not in spec:
            raise ValueError(f"Module missing required field {req!r}")

    nodes = spec["nodes"]
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError("Module 'nodes' must be a non-empty mapping")

    start_id = str(spec["start_node_id"])
    if start_id not in nodes:
        raise ValueError(f"start_node_id {start_id!r} not present in nodes")

    seen_coords: dict[tuple[int, int, int], str] = {}
    for nid, node in nodes.items():
        if not isinstance(node, dict):
            raise ValueError(f"Node {nid!r} must be an object")
        coord = (int(node.get("depth", 1)), int(node.get("x", 0)), int(node.get("y", 0)))
        if coord in seen_coords:
            raise ValueError(f"Duplicate node coordinate {coord} for {nid!r} and {seen_coords[coord]!r}")
        seen_coords[coord] = nid

        for ex in node.get("exits", []):
            if "exit_id" not in ex:
                raise ValueError(f"Node {nid!r} exit missing 'exit_id'")
            target = ex.get("target_id")
            if target is not None and str(target) not in nodes:
                raise ValueError(f"Node {nid!r} exit {ex['exit_id']!r} targets missing node {target!r}")

    custom_monsters = spec.get("custom_monsters", {})
    if not isinstance(custom_monsters, dict):
        raise ValueError("Module 'custom_monsters' must be an object")
    for mid, mspec in custom_monsters.items():
        if not isinstance(mspec, dict):
            raise ValueError(f"Custom monster {mid!r} must be an object")
        for req in _REQUIRED_CUSTOM_MONSTER_FIELDS:
            if req not in mspec:
                raise ValueError(f"Custom monster {mid!r} missing required field {req!r}")
        if str(mspec["armor_type"]) not in _ALLOWED_ARMOR_TYPES:
            raise ValueError(f"Custom monster {mid!r} has invalid armor_type {mspec['armor_type']!r}")

    return spec


def load_module_file(path: Path | str) -> dict[str, Any]:
    """Read and validate an authored module JSON file from disk."""
    raw = Path(path).read_text(encoding="utf-8")
    spec = json.loads(raw)
    return validate_module_spec(spec)


def canonical_world_state_hash(world_state: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 hex digest over canonical world-state overlay data."""
    payload = json.dumps(world_state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_world_state_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate an initial world-state overlay for continuing an expedition."""
    if not isinstance(spec, dict):
        raise ValueError("World-state specification must be a JSON object")
    nodes = spec.get("nodes", {})
    if not isinstance(nodes, dict):
        raise ValueError("World-state 'nodes' must be an object mapping node_id to overrides")
    for nid, nspec in nodes.items():
        if not isinstance(nspec, dict):
            raise ValueError(f"World-state node entry {nid!r} must be an object")
    clues = spec.get("discovered_clues", [])
    if not isinstance(clues, list):
        raise ValueError("World-state 'discovered_clues' must be a list of strings")
    notes = spec.get("initial_notes", [])
    if not isinstance(notes, list):
        raise ValueError("World-state 'initial_notes' must be a list of note objects")
    for idx, n in enumerate(notes):
        if not isinstance(n, dict) or not str(n.get("text", "")).strip():
            raise ValueError(f"World-state initial_notes[{idx}] requires non-empty 'text'")
    return spec


def load_world_state_file(path: Path | str) -> dict[str, Any]:
    """Read and validate a world-state overlay JSON file from disk."""
    raw = Path(path).read_text(encoding="utf-8")
    return validate_world_state_spec(json.loads(raw))
