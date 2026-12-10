"""Thin CLI interface for turn-by-turn Referee sessions backed by JSONL ledgers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .module import load_module_file
from .protocol import RefereeSession, audit_session, replay_from_ledger


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="osr_referee", description="AI-Referee 1974 0e OSR CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize a new session ledger")
    p_init.add_argument("--seed", required=True)
    p_init.add_argument("--ledger", type=Path, required=True)
    p_init.add_argument("--deck-secret", default="default-demo-deck")
    p_init.add_argument("--module", type=Path, default=None)
    p_init.add_argument("--party-json", type=Path, default=None)

    p_disp = sub.add_parser("dispatch", help="Apply one action command to a ledger")
    p_disp.add_argument("--ledger", type=Path, required=True)
    p_disp.add_argument("--command-id", required=True)
    p_disp.add_argument("--action", required=True)
    p_disp.add_argument("--params", default="{}")
    p_disp.add_argument("--deck-secret", default="default-demo-deck")
    p_disp.add_argument("--module", type=Path, default=None)

    p_view = sub.add_parser("view", help="Inspect sanitized player_view for a ledger")
    p_view.add_argument("--ledger", type=Path, required=True)
    p_view.add_argument("--deck-secret", default="default-demo-deck")
    p_view.add_argument("--module", type=Path, default=None)

    p_aud = sub.add_parser("audit", help="Run 8-guardrail semantic audit on a ledger")
    p_aud.add_argument("--ledger", type=Path, required=True)
    p_aud.add_argument("--deck-secret", default="default-demo-deck")
    p_aud.add_argument("--module", type=Path, default=None)

    args = parser.parse_args(argv)
    module_spec = load_module_file(args.module) if args.module is not None else None

    if args.cmd == "init":
        party_spec = json.loads(args.party_json.read_text(encoding="utf-8")) if args.party_json is not None else None
        session = RefereeSession(
            master_seed=args.seed,
            deck_secret=args.deck_secret,
            party_spec=party_spec,
            module_spec=module_spec,
        )
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
        args.ledger.write_text(session.ledger.to_jsonl(), encoding="utf-8")
        print(json.dumps({"initialized": True, "tail_hash": session.ledger.tail_hash(), "view": session.player_view()}))
        return 0

    text = args.ledger.read_text(encoding="utf-8")
    session, _ = replay_from_ledger(text, deck_secret=args.deck_secret, module_spec=module_spec)

    if args.cmd == "dispatch":
        params = json.loads(args.params)
        out = session.dispatch(args.command_id, args.action, params)
        args.ledger.write_text(session.ledger.to_jsonl(), encoding="utf-8")
        print(json.dumps(out))
        return 0 if out.get("ok", False) else 1

    if args.cmd == "view":
        print(json.dumps(session.player_view()))
        return 0

    if args.cmd == "audit":
        print(json.dumps(audit_session(session.ledger, session.deck)))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
