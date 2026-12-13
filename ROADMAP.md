# Roadmap — `osr-referee-1974`

This document tracks the implemented core of `osr-referee-1974` and the upcoming playtest and feature phases. Design policy keeps every mechanic, table, and oracle strictly decoupled from live AI narration so any frontier language model can act as a fair tabletop Referee.

## Completed: Layer 1 Core & Playtest Hardening (Tranches 1–5)

- **Deterministic Rules Core (`R-001`–`R-040`):** Full 1974-style level progression, Weapon Class tempo (`2x`/`3x` flurries, parry/counter/breakage), Weapon-vs-Armor modifiers, saving throws, cleric turning, L1–3 spells, encumbrance bands (`750`/`1000`/`1500`/`3000` cn), retainer loyalty/hiring/wages, and XP accounting.
- **Session Persistence & Hygiene:** Atomic deep-copy rollback, SHA-256 hash-chained JSONL ledgers (`session_init` binding seed, ruleset hash, module/world-state hashes, and deck commitments), separated output channels (`observed`, `referee_mechanics`, `delta`), read-only `sheet`, `referee-view`, `summary`, and `audit` skew detection.
- **Phase 1 Module Playtests (3 Independent Referee Sessions):** Stress-tested end-to-end across three solo delves covering stealth/clues, parley and reinforcements, locked doors and traps, retainer morale, simultaneous blows, light management, and multi-delve continuation overlays (`world_state.json`).
- **Tranche 5 Hardening (`v0.4.0`):** Targeted trap resolution (`disarm_trap` `actor_id` / `take_treasure` `carrier_id`), safe lit-lantern handoff and corpse recovery, simultaneous tied-initiative damage symmetry, strict non-rolling `--dry-run`, sub-turn walking accumulator (`turn_feet_used`), spare weapon/potion/lantern weight tracking, natural skeleton AC without leather harness, combat `pickup` + `adjudicate` tactical combat hooks, and fog-of-war `map` CLI (`--format ascii|svg`).

## Phase 2: Procedural Dungeon, Oracle & SealedDeck Playtest (Next)

- **Focus:** Run full blind procedural exploration (`no --module`) exercising `DungeonGraph` room/corridor/stair generation, sub-turn movement pacing against wandering-monster cadence, custom SHA-256 `SealedDeck` commitments/reveals, `oracle_yes_no` & `oracle_spark` improvisation with skew auditing, and engine-generated `ascii`/`svg` player mapping.
- **Expected follow-up (Tranche 6):** Address procedural playtest telemetry (e.g., cross-depth multi-level mapping, stairway transitions, procedural key/door distribution, and Oracle complication ergonomics).

## Phase 3: Semi-Stocked Historical Sandbox Modules

- **Focus:** Test sparse, referee-expanded adventure outlines (minimalist room keys where the engine owns doors/treasure/encounters and the AI Referee fills atmospheric fiction consistently via `record_note`, `oracle_yes_no`, and multi-delve `world_state.json` persistence).

## Phase 4: Wilderness, Downtime & Optional Later-1970s Halos

- **Focus:** Modular campaign expansions layered cleanly outside the strict Layer 1 core:
  - Wilderness hex movement, terrain encounters, lair stocking, and strongholds.
  - Between-delve town activities (rumors, hiring boards, training, research).
  - Optional toggleable mid-1970s mechanical extensions (e.g., Thief class/skills, halfling stealth options) packaged as opt-in rule overlays without diluting default 1974 play.

## Phase 5: Guiding Pamphlet (~20 Pages) & Public `v1.0` Release

- **Focus:** Publish a concise, player-facing guide explaining how to run solo or DM-less troupe play with frontier LLMs, accompanied by multi-lab benchmark traces, finalized citation metadata, and an archival release snapshot.
