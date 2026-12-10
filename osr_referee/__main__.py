"""Thin CLI interface for turn-by-turn Referee sessions backed by JSONL ledgers."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .module import load_module_file
from .protocol import audit_session, replay_from_ledger, RefereeSession


def _add_common_args(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument("--ledger", type=Path, default=None, help="Path to ledger JSONL (or OSR_LEDGER)")
    subparser.add_argument("--module", type=Path, default=None, help="Optional authored module JSON (or OSR_MODULE)")
    subparser.add_argument("--deck-secret", default="default-demo-deck")
    subparser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output")


def _dump(payload: object, pretty: bool) -> str:
    return json.dumps(payload, indent=2 if pretty else None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="osr_referee", description="AI-Referee 1974 0e OSR CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize a new session ledger")
    p_init.add_argument("--seed", required=True)
    p_init.add_argument("--party-json", type=Path, default=None)
    _add_common_args(p_init)

    p_disp = sub.add_parser("dispatch", help="Apply one action command to a ledger")
    p_disp.add_argument("--command-id", required=True)
    p_disp.add_argument("--action", required=True)
    p_disp.add_argument("--params", default="{}")
    p_disp.add_argument("--view", action="store_true", help="Also emit updated player_view in output")
    _add_common_args(p_disp)

    p_view = sub.add_parser("view", help="Inspect sanitized player_view for a ledger")
    _add_common_args(p_view)

    p_rview = sub.add_parser("referee-view", help="Inspect current-node referee notes and sensed clues")
    p_rview.add_argument("--node-id", default=None)
    _add_common_args(p_rview)

    p_aud = sub.add_parser("audit", help="Run semantic guardrail audit on a ledger")
    _add_common_args(p_aud)

    args = parser.parse_args(argv)
    ledger_env = os.environ.get("OSR_LEDGER")
    ledger_path = args.ledger if args.ledger is not None else (Path(ledger_env) if ledger_env else None)
    if ledger_path is None:
        parser.error("--ledger or OSR_LEDGER environment variable is required")

    mod_env = os.environ.get("OSR_MODULE")
    module_path = args.module if args.module is not None else (Path(mod_env) if mod_env else None)
    module_spec = load_module_file(module_path) if module_path is not None else None

    if args.cmd == "init":
        party_spec = json.loads(args.party_json.read_text(encoding="utf-8")) if args.party_json is not None else None
        session = RefereeSession(
            master_seed=args.seed,
            deck_secret=args.deck_secret,
            party_spec=party_spec,
            module_spec=module_spec,
        )
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(session.ledger.to_jsonl(), encoding="utf-8")
        print(_dump({"initialized": True, "tail_hash": session.ledger.tail_hash(), "view": session.player_view()}, args.pretty))
        return 0

    text = ledger_path.read_text(encoding="utf-8")
    session, _ = replay_from_ledger(text, deck_secret=args.deck_secret, module_spec=module_spec)

    if args.cmd == "dispatch":
        params = json.loads(args.params)
        out = session.dispatch(args.command_id, args.action, params)
        ledger_path.write_text(session.ledger.to_jsonl(), encoding="utf-8")
        if args.view:
            out["player_view"] = session.player_view()
        print(_dump(out, args.pretty))
        return 0 if out.get("ok", False) else 1

    if args.cmd == "view":
        print(_dump(session.player_view(), args.pretty))
        return 0

    if args.cmd == "referee-view":
        print(_dump(session.referee_view(node_id=args.node_id), args.pretty))
        return 0

    if args.cmd == "audit":
        print(_dump(audit_session(session.ledger, session.deck), args.pretty))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
