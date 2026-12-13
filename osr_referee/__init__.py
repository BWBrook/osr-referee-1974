"""Deterministic 1974 0e OSR dungeon core and AI-Referee protocol."""

from .campaign import build_session_summary, format_dispatch_channels, render_summary_markdown, resolve_campaign_paths
from .dice import DiceSpec, DiceStream, RngBank, parse_dice, roll_dice
from .dungeon import DungeonGraph, SealedDeck, load_sealed_deck_file, validate_sealed_deck_spec
from .exploration import TurnState
from .ledger import Event, Ledger
from .mapping import render_ascii_map, render_svg_map
from .module import (
    canonical_module_hash,
    canonical_world_state_hash,
    load_module_file,
    load_world_state_file,
    validate_module_spec,
    validate_world_state_spec,
)
from .oracle import DuplicateFactKeyError, Oracle
from .party import Actor, Container, Party, build_starter_actor
from .protocol import RefereeSession, audit_session, replay, replay_from_ledger
from .rules import Ruleset
from .spells import prepare_spells, resolve_spell_cast

__all__ = [
    "Actor",
    "Container",
    "DiceSpec",
    "DiceStream",
    "DungeonGraph",
    "DuplicateFactKeyError",
    "Event",
    "Ledger",
    "Oracle",
    "Party",
    "RefereeSession",
    "RngBank",
    "Ruleset",
    "SealedDeck",
    "TurnState",
    "audit_session",
    "build_session_summary",
    "build_starter_actor",
    "canonical_module_hash",
    "canonical_world_state_hash",
    "format_dispatch_channels",
    "load_module_file",
    "load_sealed_deck_file",
    "load_world_state_file",
    "parse_dice",
    "prepare_spells",
    "render_ascii_map",
    "render_summary_markdown",
    "render_svg_map",
    "replay",
    "replay_from_ledger",
    "resolve_campaign_paths",
    "resolve_spell_cast",
    "roll_dice",
    "validate_module_spec",
    "validate_sealed_deck_spec",
    "validate_world_state_spec",
]
