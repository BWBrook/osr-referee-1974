"""Deterministic 1974 0e OSR dungeon core and AI-Referee protocol."""

from .dice import DiceSpec, DiceStream, RngBank, parse_dice, roll_dice
from .dungeon import DungeonGraph, SealedDeck, render_ascii_map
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
    "build_starter_actor",
    "canonical_module_hash",
    "load_module_file",
    "parse_dice",
    "prepare_spells",
    "render_ascii_map",
    "replay",
    "replay_from_ledger",
    "resolve_spell_cast",
    "roll_dice",
    "validate_module_spec",
]
