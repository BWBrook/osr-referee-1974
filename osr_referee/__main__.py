"""Thin CLI interface for turn-by-turn Referee sessions backed by JSONL ledgers."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .campaign import (
    build_session_summary,
    format_dispatch_channels,
    render_summary_markdown,
    resolve_campaign_paths,
)
from .dungeon import load_sealed_deck_file
from .mapping import render_ascii_map, render_svg_map
from .module import load_module_file, load_world_state_file
from .protocol import audit_session, replay_from_ledger, RefereeSession


def _add_common_args(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument("--campaign", type=Path, default=None, help="Campaign directory (or OSR_CAMPAIGN)")
    subparser.add_argument("--ledger", type=Path, default=None, help="Path to ledger JSONL (or OSR_LEDGER)")
    subparser.add_argument("--module", type=Path, default=None, help="Optional authored module JSON (or OSR_MODULE)")
    subparser.add_argument(
        "--sealed-deck",
        type=Path,
        default=None,
        help="Optional sealed deck JSON (or OSR_SEALED_DECK)",
    )
    subparser.add_argument(
        "--world-state",
        type=Path,
        default=None,
        help="Optional campaign world-state overlay JSON (or OSR_WORLD_STATE)",
    )
    subparser.add_argument("--deck-secret", default=None, help="Optional secret used to salt sealed deck commitments")
    subparser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output")


def _dump(payload: object, pretty: bool) -> str:
    return json.dumps(payload, indent=2 if pretty else None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="osr_referee", description="AI-Referee 1974 0e OSR CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize a new session ledger")
    p_init.add_argument("--seed", required=True)
    p_init.add_argument("--party-json", type=Path, default=None)
    p_init.add_argument("--force", action="store_true", help="Overwrite an existing non-empty ledger")
    _add_common_args(p_init)

    p_disp = sub.add_parser("dispatch", help="Apply one action command to a ledger")
    p_disp.add_argument("--command-id", required=True)
    p_disp.add_argument("--action", required=True)
    p_disp.add_argument("--params", default="{}")
    p_disp.add_argument("--view", action="store_true", help="Also emit updated player_view in output")
    p_disp.add_argument("--referee-view", action="store_true", help="Also emit updated referee_view in output")
    p_disp.add_argument("--dry-run", action="store_true", help="Validate and preview action without mutating ledger")
    p_disp.add_argument("--concise", action="store_true", help="Emit concise separated channels instead of verbose payload")
    _add_common_args(p_disp)

    p_map = sub.add_parser("map", help="Render explored dungeon map in ASCII or SVG without exposing unvisited rooms")
    p_map.add_argument("--format", choices=("ascii", "svg"), default="ascii")
    p_map.add_argument("--depth", type=int, default=None)
    p_map.add_argument("--out", type=Path, default=None, help="Optional output file path")
    _add_common_args(p_map)

    p_view = sub.add_parser("view", help="Inspect sanitized player_view for a ledger")
    _add_common_args(p_view)

    p_sheet = sub.add_parser("sheet", help="Inspect read-only itemized actor sheets and loads")
    p_sheet.add_argument("--actor", default=None, help="Optional actor_id or unambiguous actor name")
    _add_common_args(p_sheet)

    p_rview = sub.add_parser("referee-view", help="Inspect current-node referee notes and sensed clues")
    p_rview.add_argument("--node-id", default=None)
    _add_common_args(p_rview)

    p_aud = sub.add_parser("audit", help="Run semantic guardrail audit on a ledger")
    _add_common_args(p_aud)

    p_sum = sub.add_parser("summary", help="Render campaign resume briefing or player chronicle")
    p_sum.add_argument("--scope", choices=("referee", "player"), default="referee")
    p_sum.add_argument("--markdown", action="store_true", help="Emit Markdown instead of JSON")
    p_sum.add_argument("--out", type=Path, default=None, help="Optional output file path")
    _add_common_args(p_sum)

    args = parser.parse_args(argv)
    try:
        paths = resolve_campaign_paths(
            campaign_dir=args.campaign,
            ledger=args.ledger,
            module=args.module,
            sealed_deck=args.sealed_deck,
            world_state=args.world_state,
            party_json=getattr(args, "party_json", None),
            deck_secret=args.deck_secret,
            env=os.environ,
        )
    except ValueError as exc:
        parser.error(str(exc))

    ledger_path: Path = paths["ledger_path"]
    module_path: Path | None = paths["module_path"]
    sealed_deck_path: Path | None = paths["sealed_deck_path"]
    world_state_path: Path | None = paths["world_state_path"]
    party_json_path: Path | None = paths["party_json_path"]

    module_spec = load_module_file(module_path) if module_path is not None else None
    deck_spec = load_sealed_deck_file(sealed_deck_path) if sealed_deck_path is not None else None
    world_state_spec = load_world_state_file(world_state_path) if world_state_path is not None else None
    sealed_cards = deck_spec["cards"] if deck_spec is not None else None
    sealed_salts = deck_spec["salts"] if deck_spec is not None else None
    deck_secret = args.deck_secret or (deck_spec.get("deck_secret") if deck_spec else None) or "default-demo-deck"

    if args.cmd == "init":
        if ledger_path.exists() and ledger_path.stat().st_size > 0 and not args.force:
            print(
                _dump(
                    {
                        "ok": False,
                        "error": "ledger_exists",
                        "detail": f"Ledger already exists at {ledger_path}; pass --force to overwrite",
                    },
                    args.pretty,
                )
            )
            return 1
        party_spec = json.loads(party_json_path.read_text(encoding="utf-8")) if party_json_path is not None else None
        session = RefereeSession(
            master_seed=args.seed,
            sealed_cards=sealed_cards,
            sealed_salts=sealed_salts,
            deck_secret=deck_secret,
            party_spec=party_spec,
            module_spec=module_spec,
            world_state=world_state_spec,
        )
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(session.ledger.to_jsonl(), encoding="utf-8")
        print(_dump({"initialized": True, "tail_hash": session.ledger.tail_hash(), "view": session.player_view()}, args.pretty))
        return 0

    text = ledger_path.read_text(encoding="utf-8")
    session, _ = replay_from_ledger(
        text,
        sealed_cards=sealed_cards,
        sealed_salts=sealed_salts,
        deck_secret=deck_secret,
        module_spec=module_spec,
        world_state=world_state_spec,
    )

    if args.cmd == "dispatch":
        params = json.loads(args.params)
        if args.dry_run:
            prev = session.preview_dispatch(args.action, params)
            print(_dump(prev, args.pretty))
            return 0 if prev.get("ok", False) else 1
        before_view = session.player_view()
        out = session.dispatch(args.command_id, args.action, params)
        ledger_path.write_text(session.ledger.to_jsonl(), encoding="utf-8")
        after_view = session.player_view()
        channels = format_dispatch_channels(args.action, out, before_view, after_view)
        if args.concise:
            payload: dict[str, object] = {
                "ok": bool(out.get("ok", False)),
                "command_id": out.get("command_id", args.command_id),
                "action": args.action,
                "channels": channels,
            }
            if args.view:
                payload["player_view"] = after_view
            if args.referee_view:
                payload["referee_view"] = session.referee_view()
            print(_dump(payload, args.pretty))
        else:
            out["channels"] = channels
            if args.view:
                out["player_view"] = after_view
            if args.referee_view:
                out["referee_view"] = session.referee_view()
            print(_dump(out, args.pretty))
        return 0 if out.get("ok", False) else 1

    if args.cmd == "map":
        target_depth = session.dungeon.current_node().depth if args.depth is None else int(args.depth)
        rendered = (
            render_svg_map(session.dungeon, depth=target_depth, include_unvisited=False)
            if args.format == "svg"
            else render_ascii_map(session.dungeon, depth=target_depth, include_unvisited=False)
        )
        visited_cnt = sum(1 for n in session.dungeon.nodes.values() if n.depth == target_depth and n.visited)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered if rendered.endswith("\n") else rendered + "\n", encoding="utf-8")
            print(
                _dump(
                    {
                        "written": str(args.out),
                        "format": args.format,
                        "depth": target_depth,
                        "visited_nodes": visited_cnt,
                    },
                    args.pretty,
                )
            )
        else:
            print(rendered, end="" if rendered.endswith("\n") else "\n")
        return 0

    if args.cmd == "view":
        print(_dump(session.player_view(), args.pretty))
        return 0

    if args.cmd == "sheet":
        try:
            sheets = session.actor_sheets(actor_query=args.actor)
        except ValueError as exc:
            print(_dump({"ok": False, "error": "ValueError", "detail": str(exc)}, args.pretty))
            return 1
        print(_dump({"sheets": sheets}, args.pretty))
        return 0

    if args.cmd == "referee-view":
        print(_dump(session.referee_view(node_id=args.node_id), args.pretty))
        return 0

    if args.cmd == "audit":
        print(_dump(audit_session(session.ledger, session.deck), args.pretty))
        return 0

    if args.cmd == "summary":
        payload = build_session_summary(session, scope=args.scope)
        rendered = render_summary_markdown(payload) if args.markdown else _dump(payload, args.pretty)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered if rendered.endswith("\n") else rendered + "\n", encoding="utf-8")
            print(
                _dump(
                    {
                        "written": str(args.out),
                        "scope": args.scope,
                        "format": "markdown" if args.markdown else "json",
                    },
                    args.pretty,
                )
            )
        else:
            print(rendered, end="" if rendered.endswith("\n") else "\n")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
