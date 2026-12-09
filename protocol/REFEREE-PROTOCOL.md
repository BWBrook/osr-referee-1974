# AI Referee Protocol

`osr-referee-1974` splits tabletop adjudication cleanly between **narration and intent translation** (the AI Referee) and **arithmetic, randomness, rules tables, and campaign state** (the deterministic `osr_referee` Python engine).

## Core Rule: No Number Originates in the Model

1. **No freehand dice or target math:** Never invent `d20`, `2d6`, `d6`, damage, hit points, encumbrance weights, armor modifiers, turning targets, or oracle rolls in text. Always issue a `RefereeSession.dispatch(command_id, action, params)` call and narrate only what the returned payload records.
2. **Pre-committed Oracle questions (`oracle_yes_no`):**
   - Supply a non-empty `reason`, a strict `likelihood` tier (`practically_impossible` through `practically_certain`), a `beneficiary` (`"party"`, `"foe"`, or `"neutral"`), and a stable `fact_key`.
   - The engine refuses duplicate queries for any previously settled `fact_key` so established fiction cannot be re-rolled.
   - `No, But...` and `Yes, But...` automatically append an engine-rolled complication twist.
3. **Closed Sealed-Envelope Commitments (`SealedDeck`):**
   - Mystery cards are SHA-256 hash-committed with per-card salts at session creation.
   - Unrevealed cards cannot be read or peeked; the engine draws the next card strictly when dungeon generation triggers chamber contents `18` (`contents_18`) or trap table `20` (`trap_20`).
4. **Information Boundary (`player_view`):**
   - Present only `session.player_view()` facts to the player: undiscovered secret doors, exact monster HP, hidden retainer loyalty, and unrevealed deck cards remain masked behind the referee boundary.
5. **Dual-Level Elf & Troupe Rules:**
   - Before entering a dungeon expedition, lock the Elf actor's `xp_target_class` (`"fighting_man"` or `"magic_user"`) for that adventure.
   - Level-1 solo parties start with up to two free-hire starter retainers capped by leader Charisma; treasure XP is awarded only when loot returns safely to the surface (`return_to_surface`).
6. **Idempotent Commands & Audit (`audit_session`):**
   - Every `dispatch(...)` call requires a unique `command_id` and appends a SHA-256 hash-chained event to the session `Ledger`. Re-submitting a `command_id` returns the cached event without advancing PRNG counters.
   - Run `audit_session(session.ledger)` at session close to verify chain hashes, monotonic turns, and oracle likelihood balance.

## Action Menu (`RefereeSession.dispatch`)

| Action | Required Parameters | Notes |
| --- | --- | --- |
| `add_retainer` | `retainer_id`, `name` | Optional `free_starter`, `char_class`, `armor_type`, `weapon_id` |
| `move_step` | `exit_index` | Advances 10-min turn, resolves map node, trap, treasure, encounter |
| `search_secret` | `actor_id` | Elves succeed on 1–2/6; non-Elves on 1/6 |
| `listen_door` | `actor_id` | Demihumans succeed on 1–2/6; humans on 1/6 |
| `force_door` | `actor_id` | Succeeds on 1–2/6; triggers mandatory extra wandering check |
| `rest_turn` | — | Resets rest debt while advancing torch/lantern clock |
| `drop_containers` | `actor_id` | Drops backpacks/sacks to regain light encumbrance speed |
| `flee` | — | Breaks contact and adds +2 pursuit exhaustion to rest debt |
| `melee_exchange` | — | Optional `parry_actor_ids`; enforces Weapon Class tempo and FM sweeps |
| `missile_attack` | `actor_id`, `range_ft` | Applies range-vs-armor matrix, DEX, and Halfling +2 missile bonus |
| `turn_undead` | `actor_id` | Requires Lawful Cleric vs undead encounter |
| `cast_spell` | `actor_id`, `spell_id` | Pre-generates adjacent rooms for divination spells (`ESP`, etc.) |
| `hazard_check` | `actor_id`, `hazard_id` | Explicit save category lookup or pit evasion roll |
| `oracle_yes_no` | `question`, `likelihood`, `reason`, `beneficiary`, `fact_key` | Committed 7-tier Yes/No resolution |
| `oracle_spark` | — | Two-word verb + aspect seed for open questions |
| `return_to_surface` | — | Converts carried dungeon treasure to XP and banks gold |
| `level_up` | `actor_id` | Method II HP upgrade preserving current wounds |
| `promote_retainer` | `retainer_id` | Promotes surviving retainer to troupe leader |
| `apply_heir` | `heir_id`, `name` | Establishes heir with 10% estate inheritance tax |
