"""Deterministic 1974 0e OSR dungeon core and AI-Referee protocol."""

from .campaign import build_session_summary, render_summary_markdown, resolve_campaign_paths
from .dice import DiceSpec, DiceStream, RngBank, parse_dice, roll_dice
from .dungeon import DungeonGraph, SealedDeck, load_sealed_deck_file, render_ascii_map, validate_sealed_deck_spec
from .exploration import TurnState
from .ledger import Event, Ledger
from .module import canonical_module_hash, load_module_file, validate_module_spec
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
    "load_module_file",
    "load_sealed_deck_file",
    "parse_dice",
    "prepare_spells",
    "render_ascii_map",
    "render_summary_markdown",
    "replay",
    "replay_from_ledger",
    "resolve_campaign_paths",
    "resolve_spell_cast",
    "roll_dice",
    "validate_module_spec",
    "validate_sealed_deck_spec",
]
