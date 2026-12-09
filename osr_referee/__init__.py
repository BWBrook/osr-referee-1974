"""Deterministic 1974 0e OSR dungeon core and AI-Referee protocol."""

from .dice import DiceSpec, DiceStream, RngBank, parse_dice, roll_dice
from .dungeon import DungeonGraph, SealedDeck, render_ascii_map
from .exploration import TurnState
from .ledger import Event, Ledger
from .oracle import Oracle
from .party import Actor, Party, build_starter_actor
from .protocol import RefereeSession, audit_session, replay
from .rules import Ruleset

__all__ = [
    "Actor",
    "DiceSpec",
    "DiceStream",
    "DungeonGraph",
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
    "parse_dice",
    "render_ascii_map",
    "replay",
    "roll_dice",
]
