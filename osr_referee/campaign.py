"""Campaign directory resolution and sanitized player/referee session briefings."""

from __future__ import annotations

import copy
from pathlib import Path
import os
from typing import Any, Mapping

from .protocol import RefereeSession, audit_session


def resolve_campaign_paths(
    *,
    campaign_dir: Path | None = None,
    ledger: Path | None = None,
    module: Path | None = None,
    sealed_deck: Path | None = None,
    party_json: Path | None = None,
    deck_secret: str | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve ledger, module, sealed deck, and party paths with explicit-over-campaign precedence."""
    env_map = os.environ if env is None else env
    raw_campaign = str(campaign_dir) if campaign_dir is not None else env_map.get("OSR_CAMPAIGN", "")
    campaign_path = Path(raw_campaign) if raw_campaign.strip() else None

    raw_ledger = str(ledger) if ledger is not None else env_map.get("OSR_LEDGER", "")
    if raw_ledger.strip():
        ledger_path: Path | None = Path(raw_ledger)
    elif campaign_path is not None:
        ledger_path = campaign_path / "ledger.jsonl"
    else:
        raise ValueError("--campaign / OSR_CAMPAIGN or --ledger / OSR_LEDGER is required")

    raw_module = str(module) if module is not None else env_map.get("OSR_MODULE", "")
    if raw_module.strip():
        module_path: Path | None = Path(raw_module)
    elif campaign_path is not None and (campaign_path / "module.json").exists():
        module_path = campaign_path / "module.json"
    else:
        module_path = None

    raw_deck = str(sealed_deck) if sealed_deck is not None else env_map.get("OSR_SEALED_DECK", "")
    if raw_deck.strip():
        sealed_deck_path: Path | None = Path(raw_deck)
    elif campaign_path is not None and (campaign_path / "sealed_deck.json").exists():
        sealed_deck_path = campaign_path / "sealed_deck.json"
    else:
        sealed_deck_path = None

    if party_json is not None:
        party_json_path: Path | None = party_json
    elif campaign_path is not None and (campaign_path / "party.json").exists():
        party_json_path = campaign_path / "party.json"
    else:
        party_json_path = None

    return {
        "campaign_dir": campaign_path,
        "ledger_path": ledger_path,
        "module_path": module_path,
        "sealed_deck_path": sealed_deck_path,
        "party_json_path": party_json_path,
        "deck_secret": deck_secret,
    }


def build_session_summary(session: RefereeSession, scope: str = "referee") -> dict[str, Any]:
    """Build a detached JSON-ready briefing scoped to either 'player' or 'referee' visibility."""
    if scope not in ("player", "referee"):
        raise ValueError(f"Unsupported summary scope: {scope!r}; expected 'player' or 'referee'")

    pview = session.player_view()
    audit = audit_session(session.ledger, session.deck)

    visited_rooms: list[dict[str, Any]] = []
    for node in sorted((n for n in session.dungeon.nodes.values() if n.visited), key=lambda n: n.node_id):
        visited_rooms.append(
            {
                "node_id": node.node_id,
                "label": node.label,
                "depth": node.depth,
                "kind": node.kind,
                "shape": node.shape,
                "size_ft": [node.width_ft, node.height_ft],
                "surface_exit": node.node_id in session.dungeon.surface_exit_node_ids,
                "description_brief": node.description_brief,
                "found_clues": [str(cl["text"]) for cl in node.search_clues if cl.get("found")],
                "public_notes": session._active_notes(visibility="public", node_id=node.node_id),
            }
        )

    summary: dict[str, Any] = {
        "scope": scope,
        "master_seed": session.master_seed,
        "module_id": str(session.module_spec["module_id"]) if session.module_spec else None,
        "phase": pview["phase"],
        "turn_num": pview["turn_num"],
        "campaign_turns_total": pview["campaign_turns_total"],
        "depth": pview["depth"],
        "light": {
            "source": pview["light_source"],
            "turns_remaining": pview["light_turns_remaining"],
            "carrier_id": pview["light_carrier_id"],
            "in_darkness": pview["in_darkness"],
        },
        "rest_debt": pview["rest_debt"],
        "fatigued": pview["fatigued"],
        "surface_bank_gp": pview["surface_bank_gp"],
        "dungeon_loot_value_gp": pview["dungeon_loot_value_gp"],
        "pending_monster_xp": pview["pending_monster_xp"],
        "party_coins": pview["party_coins"],
        "members": pview["members"],
        "current_room": pview["current_room"],
        "ascii_map": pview["ascii_map"],
        "visited_rooms": visited_rooms,
        "public_notes": session._active_notes(visibility="public"),
        "revealed_cards": pview["revealed_cards"],
        "active_encounter": pview["active_encounter"],
        "audit": {
            "audit_passed": audit["audit_passed"],
            "events_count": audit["events_count"],
            "notes_count": audit["notes_count"],
            "oracle_queries": audit["oracle_queries"],
            "situational_mods_count": audit["situational_mods_count"],
            "oracle_skew_warning": audit["oracle_skew_warning"],
            "situational_mod_skew_warning": audit["situational_mod_skew_warning"],
            "tail_hash": audit["tail_hash"],
        },
    }

    if scope == "referee":
        rview = session.referee_view()
        summary["referee"] = {
            "current_node_referee_notes": rview["current_node_referee_notes"],
            "sensed_nodes": rview["sensed_nodes"],
            "current_node_notes": rview["current_node_notes"],
            "campaign_notes": rview["campaign_notes"],
            "superseded_notes_count": rview["superseded_notes_count"],
            "settled_oracle_facts": rview["settled_oracle_facts"],
            "oracle_sparks": rview["oracle_sparks"],
            "sealed_cards_remaining": session.deck.remaining_count(),
        }

    return copy.deepcopy(summary)


def _format_coins(coins: dict[str, Any]) -> str:
    parts = [f"{int(coins[k])} {k}" for k in ("gp", "ep", "sp", "cp") if int(coins.get(k, 0)) > 0]
    gems = int(coins.get("gems_count", 0))
    if gems > 0:
        parts.append(f"{gems} gems ({int(coins.get('gems_value_gp', 0))} gp)")
    return ", ".join(parts) if parts else "none"


def _format_note_line(note: dict[str, Any]) -> str:
    hdr_bits = [note["note_id"], note["status"]]
    if note.get("node_id"):
        hdr_bits.append(f"node={note['node_id']}")
    hdr_bits.append(f"t={note['campaign_turns_total']}")
    if note.get("visibility") == "referee":
        hdr_bits.append("referee")
    title = f"**{note['title']}** — " if note.get("title") else ""
    tags = f" `[{', '.join(note['tags'])}]`" if note.get("tags") else ""
    return f"- `{' '.join(hdr_bits)}` {title}{note['text']}{tags}"


def render_summary_markdown(summary: dict[str, Any]) -> str:
    """Render a campaign summary dict into a readable Markdown briefing."""
    scope = summary["scope"]
    lines: list[str] = [
        "# Referee Resume Briefing" if scope == "referee" else "# Campaign Summary",
        "",
        f"- **Seed:** `{summary['master_seed']}` | **Module:** `{summary['module_id'] or 'procedural'}` | **Phase:** `{summary['phase']}` | **Depth:** {summary['depth']}",
        f"- **Turn:** {summary['turn_num']} (total {summary['campaign_turns_total']}) | **Light:** {summary['light']['source'] or 'none'} ({summary['light']['turns_remaining']} turns left, carrier `{summary['light']['carrier_id'] or 'none'}`)",
        f"- **Rest Debt:** {summary['rest_debt']} (fatigued={summary['fatigued']}) | **Bank:** {summary['surface_bank_gp']} gp | **Carried Loot:** {summary['dungeon_loot_value_gp']} gp | **Pending Monster XP:** {summary['pending_monster_xp']}",
        f"- **Audit:** passed={summary['audit']['audit_passed']} | events={summary['audit']['events_count']} | notes={summary['audit']['notes_count']} | oracle={summary['audit']['oracle_queries']} | tail `{summary['audit']['tail_hash'][:12]}`",
        "",
        "## Party",
        "",
        "| ID | Name | Class | Lvl | HP | AC | Status | Weapon / Armor | XP | Coins |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for m in summary["members"]:
        status = "alive" if m["is_alive"] else "dead"
        if m["is_alive"] and m.get("shaken_fled"):
            status = "shaken_fled"
        lines.append(
            f"| `{m['actor_id']}` | {m['name']} | {m['char_class']} | {m['level']} | {m['hp']}/{m['max_hp']} | {m['ac']} | {status} | {m['weapon_id']} / {m['armor_type']} | {m['xp']} | {_format_coins(m['coins'])} |"
        )

    cur = summary["current_room"]
    exits_str = ", ".join(
        f"`{ex['exit_id']}` ({ex['wall']}, {ex['door_state']}, target={ex['target_id'] or '?'})"
        for ex in cur.get("visible_exits", [])
    )
    lines.extend(
        [
            "",
            "## Current Location & Map",
            "",
            f"- **Room:** `{cur['node_id']}` — {cur['label']} ({cur['kind']}, {cur['size_ft'][0]}'x{cur['size_ft'][1]}')",
            f"- **Exits:** {exits_str or 'none'}",
            "",
            "```text",
            summary["ascii_map"],
            "```",
            "",
            "## Visited Rooms",
            "",
        ]
    )

    for room in summary["visited_rooms"]:
        lines.append(f"- **`{room['node_id']}` ({room['label']}, depth {room['depth']}):** {room['description_brief']}")
        if room["found_clues"]:
            lines.append(f"  - Found clues: {'; '.join(room['found_clues'])}")
        for n in room["public_notes"]:
            lines.append(f"  {_format_note_line(n)}")

    lines.extend(["", "## Public Chronicle Notes", ""])
    if summary["public_notes"]:
        lines.extend(_format_note_line(n) for n in summary["public_notes"])
    else:
        lines.append("- None.")

    if summary["revealed_cards"]:
        lines.extend(["", "## Revealed Mystery Cards", ""])
        for rec in summary["revealed_cards"]:
            card = rec.get("card", {})
            lines.append(f"- Card #{rec.get('index')} at `{rec.get('node_id')}` ({rec.get('trigger')}): **{card.get('title', 'Card')}** — `{card.get('payload', {})}`")

    if scope == "referee" and "referee" in summary:
        ref = summary["referee"]
        lines.extend(["", "## Current-Room Referee Notes", ""])
        if ref["current_node_referee_notes"]:
            lines.append(f"- Module note: {ref['current_node_referee_notes']}")
        if ref["current_node_notes"]:
            lines.extend(_format_note_line(n) for n in ref["current_node_notes"])
        if not ref["current_node_referee_notes"] and not ref["current_node_notes"]:
            lines.append("- None.")

        lines.extend(["", "## Active Referee Notes", ""])
        all_notes = ref["current_node_notes"] + ref["campaign_notes"]
        if not all_notes:
            lines.append("- None.")
        else:
            seen_ids: set[str] = set()
            ordered_notes: list[dict[str, Any]] = []
            for n in all_notes:
                if n["note_id"] not in seen_ids:
                    seen_ids.add(n["note_id"])
                    ordered_notes.append(n)
            for sc in ("room", "npc", "faction", "rumor", "spark", "session"):
                scoped = [n for n in ordered_notes if n["scope"] == sc]
                if scoped:
                    lines.append(f"### Scope: `{sc}`")
                    lines.extend(_format_note_line(n) for n in scoped)

        lines.extend(["", "## Settled Oracle Facts", ""])
        if ref["settled_oracle_facts"]:
            for fact in ref["settled_oracle_facts"]:
                comp = f" | Twist: {fact['complication']}" if fact.get("complication") else ""
                lines.append(
                    f"- `{fact['fact_key']}` ({fact['likelihood']} -> **{fact['outcome']}**): {fact['question']}{comp}"
                )
        else:
            lines.append("- None.")

        lines.extend(["", "## Drawn Oracle Sparks", ""])
        if ref["oracle_sparks"]:
            for idx, sp in enumerate(ref["oracle_sparks"], start=1):
                lines.append(f"- Spark #{idx}: `{sp['prompt']}`")
        else:
            lines.append("- None.")

        if ref["sensed_nodes"]:
            lines.extend(["", "## Sensed Unvisited Nodes", ""])
            for nid, info in sorted(ref["sensed_nodes"].items()):
                lines.append(f"- `{nid}`: {info}")

    return "\n".join(lines).rstrip() + "\n"
