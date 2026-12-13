"""Campaign directory resolution, separated output channels, and session briefings."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Mapping

from .protocol import RefereeSession, audit_session


def resolve_campaign_paths(
    *,
    campaign_dir: Path | None = None,
    ledger: Path | None = None,
    module: Path | None = None,
    sealed_deck: Path | None = None,
    world_state: Path | None = None,
    party_json: Path | None = None,
    deck_secret: str | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve ledger, module, sealed deck, world-state, and party paths cleanly."""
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

    raw_ws = str(world_state) if world_state is not None else env_map.get("OSR_WORLD_STATE", "")
    if raw_ws.strip():
        world_state_path: Path | None = Path(raw_ws)
    elif campaign_path is not None and (campaign_path / "world_state.json").exists():
        world_state_path = campaign_path / "world_state.json"
    else:
        world_state_path = None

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
        "world_state_path": world_state_path,
        "party_json_path": party_json_path,
        "deck_secret": deck_secret,
    }


def _summarize_public_combat_round(rnd: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "round_completed": rnd.get("round_completed"),
        "engaged": rnd.get("engaged"),
        "distance_ft": rnd.get("distance_ft"),
        "encounter_active": rnd.get("encounter_active"),
        "living_monsters": rnd.get("living_monsters"),
        "satiated": rnd.get("satiated"),
    }
    if rnd.get("surprise_round"):
        out["surprise_round"] = rnd["surprise_round"]

    def _pub_atk(atk: dict[str, Any]) -> dict[str, Any]:
        item = {
            "target_id": atk.get("target_id"),
            "hit": atk.get("hit"),
            "damage": atk.get("damage", 0),
            "target_alive": atk.get("target_alive"),
        }
        for opt in ("blocked", "skipped", "immune_blocked", "out_of_ammo", "out_of_range", "reloading"):
            if atk.get(opt):
                item[opt] = atk[opt]
        if atk.get("defender_weapon_broken"):
            item["defender_weapon_broken"] = True
        return item

    if "party_actions" in rnd:
        pub_pc = []
        for pa in rnd["party_actions"]:
            p_item: dict[str, Any] = {"actor_id": pa.get("actor_id"), "action": pa.get("action")}
            if "attacks" in pa:
                p_item["attacks"] = [_pub_atk(a) for a in pa["attacks"]]
            for opt in (
                "to_actor_id", "item_id", "weapon_id", "source", "picked_up", "equipped",
                "failed", "withdrew_to", "screened", "healed", "spell_id", "effect",
                "interrupted", "turned_count", "destroyed_count", "eligible",
            ):
                if opt in pa and pa[opt] is not None:
                    p_item[opt] = pa[opt]
            if pa.get("parting_attack") is not None:
                p_item["parting_attack"] = _pub_atk(pa["parting_attack"])
            pub_pc.append(p_item)
        out["party_actions"] = pub_pc

    if "monster_actions" in rnd:
        pub_mon = []
        for ma in rnd["monster_actions"]:
            m_item = {
                "monster_id": ma.get("monster_id"),
                "target_id": ma.get("target_id"),
                "hit": ma.get("hit"),
                "damage": ma.get("damage", 0),
                "target_alive": ma.get("target_alive"),
            }
            if ma.get("special_effects"):
                m_item["special_effects"] = [
                    {k: v for k, v in sp.items() if k not in ("roll", "target")}
                    for sp in ma["special_effects"]
                ]
            if ma.get("defender_weapon_broken"):
                m_item["defender_weapon_broken"] = True
            if ma.get("counter_attack"):
                m_item["counter_attack"] = _pub_atk(ma["counter_attack"])
            pub_mon.append(m_item)
        out["monster_actions"] = pub_mon

    if rnd.get("parting_attacks"):
        out["parting_attacks"] = [
            {
                "monster_id": ma.get("monster_id"),
                "target_id": ma.get("target_id"),
                "hit": ma.get("hit"),
                "damage": ma.get("damage", 0),
                "target_alive": ma.get("target_alive"),
            }
            for ma in rnd["parting_attacks"]
        ]
    if isinstance(rnd.get("flee"), dict):
        fl = rnd["flee"]
        out["flee"] = {
            "escaped": fl.get("escaped"),
            "escaped_to": fl.get("escaped_to"),
            "distraction_paid": fl.get("distraction_paid"),
        }
    return out


def format_dispatch_channels(
    action: str,
    result: dict[str, Any],
    before_view: dict[str, Any],
    after_view: dict[str, Any],
) -> dict[str, Any]:
    """Separate player-safe observations, private referee mechanics, and state deltas."""
    observed: dict[str, Any] = {"action": action, "ok": bool(result.get("ok", True))}
    referee_mechanics: dict[str, Any] = {}
    deltas: list[str] = []

    if not result.get("ok", True):
        observed["error"] = result.get("error")
        observed["detail"] = result.get("detail")
        return {"observed": observed, "referee_mechanics": {}, "delta": []}

    for key in (
        "node_id", "label", "read_aloud", "first_visit", "trap_outcome", "treasure_present",
        "sealed_card_revealed", "cave_or_pool", "on_enter_clues", "found_clues", "granted_items",
        "revealed_exits", "sound_clue", "answered", "correct", "effect", "taken", "returned_gp",
        "note", "postures", "order", "ruling", "success",
        "exit_id", "unlocked", "key_used", "disarmed", "actor_id", "reason", "triggered",
        "carrier_id", "gp", "ep", "sp", "cp", "gems_count", "gems_value_gp", "magic_items",
        "key_items", "total_value_gp", "recovered", "prepared_spells", "banked_gp", "xp_awarded",
        "retainer_payments", "retainer_wage_payouts", "surface_bank_gp", "xp_shares",
        "from_actor_id", "to_actor_id", "item_id", "oil_flasks", "torches",
        "dropped", "dropped_cn", "bought", "qty", "cost_gp", "bank_gp", "weapon_id", "items",
        "used", "healed", "hp", "max_hp", "lit", "light_source", "light_turns_remaining",
        "light_carrier_id", "extinguished", "previous_source", "in_darkness",
        "accepted", "days", "leveled_up", "new_leader_id", "heir_id", "xp_target_class",
        "alternate_treasure_activated",
    ):
        if key in result and result[key] not in (None, [], ""):
            observed[key] = copy.deepcopy(result[key])
    if isinstance(result.get("force_door"), dict):
        fd = result["force_door"]
        observed["force_door"] = {
            "opened": fd.get("opened"),
            "unbashable": fd.get("unbashable", False),
        }
    if action == "move_to" and isinstance(result.get("turn"), dict):
        tr = result["turn"]
        observed["movement"] = {
            "turns_elapsed": tr.get("turns_elapsed"),
            "distance_ft": tr.get("distance_ft"),
            "turn_feet_used": tr.get("turn_feet_used"),
            "effective_feet_per_turn": tr.get("effective_feet_per_turn"),
        }
    if action == "combat_round":
        observed["combat"] = _summarize_public_combat_round(result)
    elif action == "combat_until" and isinstance(result.get("rounds"), list):
        observed["combat_until"] = {
            "rounds_run": result.get("rounds_run"),
            "stop_reason": result.get("stop_reason"),
            "encounter_active": result.get("encounter_active"),
            "rounds": [_summarize_public_combat_round(r) for r in result["rounds"]],
        }
    if "revealed_cards" in after_view and len(after_view["revealed_cards"]) > len(before_view.get("revealed_cards", [])):
        observed["revealed_card"] = copy.deepcopy(after_view["revealed_cards"][-1])

    enc = result.get("encounter") or result.get("reinforcements") or result.get("wandering_encounter")
    if isinstance(enc, dict):
        observed["encounter"] = {
            "clues": enc.get("clues"),
            "visible_weapons": enc.get("visible_weapons"),
            "visible_armor": enc.get("visible_armor"),
            "distance_ft": enc.get("distance_ft"),
            "surprise_party": enc.get("surprise_party"),
            "surprise_monsters": enc.get("surprise_monsters"),
            "monsters": enc.get("monsters"),
        }
        referee_mechanics["encounter_open"] = {
            "reaction": enc.get("reaction"),
            "opening_status": enc.get("opening_status"),
            "threat_readout": enc.get("threat_readout"),
            "legal_actions": enc.get("legal_actions"),
        }

    for key in (
        "force_door", "search_roll", "listen", "turn", "clock", "initiative", "surprise_round",
        "surprise_intents_ignored", "morale_checks", "party_actions", "monster_actions",
        "parting_attacks", "flee", "resolution", "applied_effects", "parley", "roll", "outcome",
    ):
        if key in result and result[key] is not None:
            referee_mechanics[key] = copy.deepcopy(result[key])

    if action == "party_turn" and isinstance(result.get("tasks"), list):
        pub_tasks = []
        priv_tasks = []
        for t in result["tasks"]:
            pub_item = {"actor_id": t.get("actor_id"), "task": t.get("task")}
            for pk in ("found", "description", "found_clues", "granted_items", "revealed_exits", "sound_clue", "heard"):
                if pk in t:
                    pub_item[pk] = t[pk]
            pub_tasks.append(pub_item)
            priv_tasks.append(copy.deepcopy(t))
        observed["tasks"] = pub_tasks
        referee_mechanics["tasks"] = priv_tasks

    if before_view.get("phase") != after_view.get("phase"):
        deltas.append(f"phase: {before_view.get('phase')} -> {after_view.get('phase')}")
    b_room = before_view.get("current_room", {}).get("node_id")
    a_room = after_view.get("current_room", {}).get("node_id")
    if b_room != a_room:
        deltas.append(f"room: {b_room} -> {a_room}")
    if before_view.get("turn_num") != after_view.get("turn_num"):
        deltas.append(f"turn: {before_view.get('turn_num')} -> {after_view.get('turn_num')}")
    if (
        before_view.get("light_turns_remaining") != after_view.get("light_turns_remaining")
        or before_view.get("light_carrier_id") != after_view.get("light_carrier_id")
        or before_view.get("in_darkness") != after_view.get("in_darkness")
    ):
        deltas.append(
            f"light: {after_view.get('light_source')} ({after_view.get('light_turns_remaining')} left, carrier={after_view.get('light_carrier_id')}, dark={after_view.get('in_darkness')})"
        )
    if before_view.get("rest_debt") != after_view.get("rest_debt") or before_view.get("fatigued") != after_view.get("fatigued"):
        deltas.append(f"rest_debt: {before_view.get('rest_debt')} -> {after_view.get('rest_debt')} (fatigued={after_view.get('fatigued')})")
    if before_view.get("surface_bank_gp") != after_view.get("surface_bank_gp"):
        deltas.append(f"bank_gp: {before_view.get('surface_bank_gp')} -> {after_view.get('surface_bank_gp')}")
    if before_view.get("dungeon_loot_value_gp") != after_view.get("dungeon_loot_value_gp"):
        deltas.append(f"loot_gp: {before_view.get('dungeon_loot_value_gp')} -> {after_view.get('dungeon_loot_value_gp')}")

    b_mem = {m["actor_id"]: m for m in before_view.get("members", [])}
    for m in after_view.get("members", []):
        aid = m["actor_id"]
        bm = b_mem.get(aid)
        if bm is None:
            deltas.append(f"{aid}: joined ({m['hp']}/{m['max_hp']} HP, posture={m.get('posture')})")
            continue
        changes = []
        if bm["hp"] != m["hp"]:
            changes.append(f"hp {bm['hp']}->{m['hp']}")
        if bm["armor_type"] != m["armor_type"]:
            changes.append(f"armor {bm['armor_type']}->{m['armor_type']} (AC {m['ac']})")
        if bm.get("weapon_display") != m.get("weapon_display"):
            changes.append(f"weapon {bm.get('weapon_display')}->{m.get('weapon_display')}")
        if bm.get("posture") != m.get("posture"):
            changes.append(f"posture {bm.get('posture')}->{m.get('posture')}")
        if bm.get("shaken_fled") != m.get("shaken_fled"):
            changes.append(f"shaken_fled={m.get('shaken_fled')}")
        if bm.get("encounter_withdrawn") != m.get("encounter_withdrawn"):
            changes.append(f"withdrawn={m.get('encounter_withdrawn')}")
        if bm.get("has_lantern") != m.get("has_lantern"):
            changes.append(f"lantern={m.get('has_lantern')}")
        if changes:
            deltas.append(f"{aid}: {', '.join(changes)}")

    return {"observed": observed, "referee_mechanics": referee_mechanics, "delta": deltas}


def build_session_summary(session: RefereeSession, scope: str = "referee") -> dict[str, Any]:
    """Build a detached JSON-ready briefing scoped to either 'player' or 'referee' visibility."""
    if scope not in ("player", "referee"):
        raise ValueError(f"Unsupported summary scope: {scope!r}; expected 'player' or 'referee'")

    pview = session.player_view()
    audit = audit_session(session.ledger, session.deck)

    seen_order: list[str] = []
    for nid in session.dungeon.visited_order:
        if nid in session.dungeon.nodes and session.dungeon.nodes[nid].visited and nid not in seen_order:
            seen_order.append(nid)
    for nid in sorted(session.dungeon.nodes):
        if session.dungeon.nodes[nid].visited and nid not in seen_order:
            seen_order.append(nid)

    visited_rooms: list[dict[str, Any]] = []
    for nid in seen_order:
        node = session.dungeon.nodes[nid]
        visited_rooms.append(
            {
                "node_id": node.node_id,
                "label": (node.public_label or node.label) if scope == "player" else node.label,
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
        "route": list(session.dungeon.visited_order),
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
            "adjudications_count": audit["adjudications_count"],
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
            "resolved_notes": rview.get("resolved_notes", []),
            "superseded_notes_count": rview["superseded_notes_count"],
            "settled_oracle_facts": rview["settled_oracle_facts"],
            "oracle_sparks": rview["oracle_sparks"],
            "adjudications": copy.deepcopy(session.adjudications),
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
        f"- **Audit:** passed={summary['audit']['audit_passed']} | events={summary['audit']['events_count']} | notes={summary['audit']['notes_count']} | adjudications={summary['audit']['adjudications_count']} | oracle={summary['audit']['oracle_queries']} | tail `{summary['audit']['tail_hash'][:12]}`",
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
        elif m["is_alive"] and m.get("encounter_withdrawn"):
            status = "withdrawn"
        posture = m.get("posture", "front")
        wep_txt = m.get("weapon_display") or m.get("weapon_id") or "unarmed"
        spells_txt = f"; spells: {', '.join(m['prepared_spells'])}" if (m["is_alive"] and m.get("prepared_spells")) else ""
        lines.append(
            f"| `{m['actor_id']}` | {m['name']} | {m['char_class']} | {m['level']} | {m['hp']}/{m['max_hp']} | {m['ac']} | {status} ({posture}) | {wep_txt} / {m['armor_type']}{spells_txt} | {m['xp']} | {_format_coins(m['coins'])} |"
        )

    cur = summary["current_room"]
    exits_str = ", ".join(
        f"`{ex['exit_id']}` ({ex['wall']}, {ex['door_state']}, target={ex['target_id'] or '?'})"
        for ex in cur.get("visible_exits", [])
    )
    route_str = " -> ".join(summary.get("route", []))
    loc_line = (
        f"- **Location:** Surface (last exit: `{cur['node_id']}` — {cur['label']})"
        if summary["phase"] == "surface"
        else f"- **Room:** `{cur['node_id']}` — {cur['label']} ({cur['kind']}, {cur['size_ft'][0]}'x{cur['size_ft'][1]})"
    )
    lines.extend(
        [
            "",
            "## Current Location & Map",
            "",
            loc_line,
            f"- **Route:** `{route_str}`" if route_str else "- **Route:** none",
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
        active_notes = [n for n in (ref["current_node_notes"] + ref["campaign_notes"]) if n.get("status", "active") == "active"]
        if not active_notes:
            lines.append("- None.")
        else:
            seen_ids: set[str] = set()
            ordered_notes: list[dict[str, Any]] = []
            for n in active_notes:
                if n["note_id"] not in seen_ids:
                    seen_ids.add(n["note_id"])
                    ordered_notes.append(n)
            for sc in ("room", "npc", "faction", "rumor", "spark", "session"):
                scoped = [n for n in ordered_notes if n["scope"] == sc]
                if scoped:
                    lines.append(f"### Scope: `{sc}`")
                    lines.extend(_format_note_line(n) for n in scoped)

        resolved_notes = ref.get("resolved_notes", [])
        if resolved_notes:
            lines.extend(["", "## Resolved Notes", ""])
            lines.extend(_format_note_line(n) for n in resolved_notes)

        adjs = ref.get("adjudications", [])
        if adjs:
            lines.extend(["", "## Referee Adjudications", ""])
            for adj in adjs:
                lines.append(f"- `{adj.get('adjudication_id')}` ({adj.get('authority')}): {adj.get('ruling')} — success={adj.get('success')} ({adj.get('reason')})")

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
