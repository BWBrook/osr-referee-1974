# AI Referee Operating Procedure

`osr-referee-1974` enforces a hard separation between **narration/intent translation** (AI Referee) and **arithmetic, randomness, state transitions, and campaign persistence** (`osr_referee`).

## Core Invariants

1. **No Number Originates in the Model:** Never roll dice, compute modifiers, adjust HP, spawn monsters, invent trap damage, or set movement speeds outside `RefereeSession.dispatch(...)`. Public dispatch rejects forbidden caller parameters (`force_monster_id`, `force_count`, `damage`, `range_ft`, `loud_noise`).
2. **Pre-Committed Oracle (`oracle_yes_no`):** Declare `likelihood`, `ability_shift` (`-1`/`0`/`+1`), `reason`, `beneficiary` (`"party"`/`"foe"`/`"neutral"`), and canonical `fact_key` before rolling. Duplicate `fact_key` queries roll back and log `refused_oracle_duplicate`. Bound complication effects execute directly on the turn/light clock.
3. **Deferred Sealed Commitments (`SealedDeck`):** Salted SHA-256 commitments bind at `session_init`. `pregen_for_info_spell` never reveals cards; cards unlock with cryptographic proofs strictly when the party physically enters a `contents == 18` or `trap == 20` room.
4. **Information Boundary (`player_view` vs `referee_view`):** Expose `session.player_view()` only; inspect `session.referee_view()` only for nodes unlocked by divination spells or successful `listen_door`. Never surface raw monster HP, morale, hidden retainer loyalty, or unvisited rooms.
5. **Surface vs Dungeon Phase:** Party creation/equipment (`buy_gear`, `add_retainer`, `set_elf_role`, `level_up`, `rest_day`, `apply_heir`) executes only at `"surface"`. Call `enter_dungeon` to delve, walk back via explored exits (`_BACK` or named exits) to `N000`, and call `return_to_surface` when safe to bank wealth and settle XP.
6. **Atomic Ledger & CLI Persistence:** Failed commands roll back both state and RNG counters cleanly. Save `session.ledger.to_jsonl()` after each command or invoke `python3 -m osr_referee {init,dispatch,view,audit}`.

## Expedition Loop

1. **Surface Setup:** Inspect `player_view()` -> equip supplies (`buy_gear` for `torches_6`, `arrows_20`, `silver_dagger`, armor, containers) -> recruit starter troupe (`add_retainer`, max 2 free starters capped by CHA) -> select Elf career (`set_elf_role`) -> `prepare_spells`.
2. **Enter & Delve:** Call `enter_dungeon`. Present `current_room.visible_exits` (`exit_id`, doors, stairs) to the player. Traverse via `move_to(exit_id=...)` (cannot skip stuck doors or active encounters, cannot map new rooms in darkness).
3. **Traps, Secrets & Loot:** Entry resolves room traps automatically. If rooms hold unguarded/cleared coins, call `take_treasure` explicitly after any fight ends. Use `listen_door`, `force_door`, `search_secret` (`2/6` default, `4/6` Elf), `disarm_trap`, and `rest_turn`.
4. **Unified Combat (`combat_round`):** On spawn, state only `observable` fair-warning clues (count, visible weapons/armor, `clues`, `reaction`, `distance_ft`). Run `parley` if non-hostile or pass per-actor `intents` to `combat_round` (`melee`, `missile`, `spell`, `turn`, `parry`, `flee`, `wait`). Both sides act symmetrically under Weapon Class tempo, parry breakage/counter-strikes, monster specials, and Table 2.13 morale.
5. **Retreat & Surface Settlement:** Return to `N000` -> `return_to_surface` banks `gp + sp/10 + gems` + `pending_monster_xp` (`1.0` per PC share, `0.5` per retainer share, adjusted by prime requisite). Run `audit_session(session.ledger, session.deck)` at session end.

## Dispatch Action Reference

| Action | Phase | Required Parameters | Notes |
| --- | --- | --- | --- |
| `add_retainer` | Surface | `retainer_id`, `name` | `free_starter` up to 2; paid hires cost 50 gp |
| `buy_gear` | Surface | `item_id` | Optional `actor_id`, `qty`; debits banked gold |
| `set_elf_role` | Surface | `actor_id`, `role` | `"fighting_man"` or `"magic_user"` |
| `prepare_spells` | Surface | `actor_id`, `spell_ids` | Enforces class lists & slot quotas |
| `level_up` | Surface | `actor_id` | Capped per class; Method II keep-if-higher preserving wounds |
| `rest_day` | Surface | — | Optional `days`; Day 1 heals 0, Day 2+ heals 1 HP/day |
| `promote_retainer` | Surface/Leader Dead | `retainer_id` | Promotes living retainer to party leader |
| `apply_heir` | Surface | `heir_id`, `name` | Requires dead leader; applies 10% estate tax |
| `enter_dungeon` | Surface | — | Enters `N000` and lights carried torch/lantern |
| `light_source` | Dungeon | `source` | Ignites carried `"torch"` or `"lantern"` |
| `move_to` | Dungeon | `exit_id` (or `exit_index`) | Bidirectional graph movement; calculates turn cost |
| `take_treasure` | Dungeon | — | Claims room hoard only when no encounter active |
| `disarm_trap` | Dungeon | — | 1–3/6 disarm chance on active room trap |
| `search_secret` | Dungeon | — | `2/6` (or `4/6` Elf) reveals secret exits + advances turn |
| `listen_door` | Dungeon | `exit_id` | `2/6` demihuman / `1/6` human + advances turn |
| `force_door` | Dungeon | `exit_id` | `1–2/6` open + triggers loud-noise wandering check |
| `rest_turn` | Dungeon | — | Clears `rest_debt` + triggers wandering check |
| `drop_containers` | Any | `actor_id` | Drops backpacks/sacks to regain lighter speed |
| `parley` | Dungeon | — | Attempts truce during non-hostile encounter |
| `combat_round` | Dungeon | `intents` | Unified 6-step round (melee/missile/spell/turn/parry/flee) |
| `cast_spell` | Out of Combat | `actor_id`, `spell_id` | Consumes prepared slot; optional `target_ids`, `reversed` |
| `oracle_yes_no` | Any | `question`, `likelihood`, `reason`, `beneficiary`, `fact_key` | Committed 7-tier resolution + bound twists |
| `oracle_spark` | Any | — | Two-word verb/aspect seed |
| `return_to_surface` | Dungeon (`N000`) | — | Must stand at entrance; settles gold + XP |
