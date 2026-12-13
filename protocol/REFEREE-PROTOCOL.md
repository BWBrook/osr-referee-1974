# AI Referee Operating Procedure

`osr-referee-1974` separates **narrative framing and player-intent parsing** (AI Referee) from **PRNG streams, combat arithmetic, encumbrance, clocks, and hash-chained persistence** (`osr_referee`).

## Core Invariants

1. **Zero LLM Arithmetic:** Roll abilities, hit points, attacks, damage, saves, reaction checks, morale, turning, clues, coin weights, and experience strictly inside `RefereeSession.dispatch(...)` or CLI `dispatch`. Never pass forbidden caller overrides (`force_monster_id`, `force_count`, `damage`, `range_ft`, `loud_noise`).
2. **Pre-Committed Judgment Valves:**
   - World-fact uncertainties go through `oracle_yes_no` with declared `likelihood`, `ability_shift`, `reason`, `beneficiary`, and unique `fact_key`.
   - Situational adjustments on `parley`, `combat_round` morale, `add_retainer`, and `sweeten_hire` accept a bounded `situational_mod` in `-2..+2` paired with a mandatory `reason` string; the ledger audits skew automatically.
3. **Information Boundary (`view` vs `referee-view`):**
   - `view` (`player_view()`) exposes party abilities, per-actor coins/containers/items, `effective_feet_per_turn`, `encumbrance_bands` (`750/1000/1500/3000`), `legal_actions`, `current_room.read_aloud`, `on_enter_clues`, `features_available`, untraversed exit fog (`explored: false`), coarse monster handles (`monsters[]`), `threat_readout`, and `public_notes`.
   - `referee-view` exposes `current_node_referee_notes`, `sensed_nodes` (unlocked by listening or divination), `current_node_notes`, `campaign_notes`, `settled_oracle_facts`, and `oracle_sparks`—never unread rooms or unrevealed `SealedDeck` cards.
4. **Atomic Replayable Ledger:** Failed commands roll back state and PRNG counters cleanly (`session_init` records rolled starting gold, kit charge, ability scores, HP dice, and sealed-deck commitments).

## Campaign Layout & CLI Quick Reference

Store live sessions outside git tracking using one self-contained directory per adventure (`--campaign` / `OSR_CAMPAIGN`), defaulting to `local/campaigns/<slug>/` or any path outside the repository:

```text
<campaign_dir>/
  party.json         # optional starting PC spec (auto-loaded by init)
  ledger.jsonl       # hash-chained mechanical + canonical note log
  sealed_deck.json   # optional pre-generated mystery cards (hash-committed at init)
  world_state.json   # optional initial dungeon/world state overlay (hash-verified at replay)
  chronicle.md       # optional player-safe recap written by `summary --scope player --markdown --out`
```

Optional `sealed_deck.json` schema: `{"deck_id": "...", "deck_secret": "...", "cards": [{"id": "...", "kind": "revelation|hazard|parley", "title": "...", "payload": {...}}], "salts": [...]}` (`deck_secret` and `salts` are optional).

Set environment defaults to avoid repeating file paths:

```bash
export OSR_CAMPAIGN=/path/to/campaign_dir   # resolves ledger.jsonl and optional party.json / module.json / sealed_deck.json / world_state.json
export OSR_LEDGER=/path/to/session.jsonl    # optional explicit override
export OSR_MODULE=/path/to/module.json      # omit for procedural dungeon mode
export OSR_SEALED_DECK=/path/to/deck.json   # optional explicit override
export OSR_WORLD_STATE=/path/to/state.json  # optional explicit override
```

Subcommands:
- `python3 -m osr_referee init --seed <seed> [--party-json party.json] [--force] [--pretty]` (refuses to overwrite a non-empty ledger unless `--force` is passed)
- `python3 -m osr_referee dispatch --command-id <id> --action <action> --params '<json>' [--view] [--referee-view] [--dry-run] [--concise] [--pretty]` (emits separated `channels`: `observed`, `referee_mechanics`, `delta`; `--dry-run` validates schemas and previews movement without rolling or leaking clues)
- `python3 -m osr_referee view [--pretty]`
- `python3 -m osr_referee sheet [--actor <id_or_name>] [--pretty]` (read-only saves, itemized load, gear condition, and posture)
- `python3 -m osr_referee map [--format ascii|svg] [--depth N] [--out <path>] [--pretty]` (explored subgraph only, with `?` stubs and safe room labels)
- `python3 -m osr_referee referee-view [--node-id <id>] [--pretty]`
- `python3 -m osr_referee summary [--scope referee|player] [--markdown] [--out <path>] [--pretty]`
- `python3 -m osr_referee audit [--pretty]`

## Complete Dispatch Action Reference

### Surface Preparation & Succession
| Action | Required Params | Key Optional Params & Behavior |
| --- | --- | --- |
| `buy_gear` | `item_id` | `actor_id`, `qty`. Rejects duplicate armor; moves previous intact weapon to `items`; keeps flat `80 cn` miscellaneous allowance. |
| `add_retainer` | `retainer_id`, `name` | `free_starter` (up to 2 free), `char_class`, `armor_type`, `weapon_id`, `missile_weapon_id`, `offer_gp`, `monthly_wage_gp`, `treasure_share_ratio`, `situational_mod`, `reason`. Paid hires deduct `10 gp` recruiting expense upfront. |
| `sweeten_hire` | `retainer_id`, `offer_gp` | One follow-up offer at least `+25 gp` higher on an `Uncertain` candidate without another recruiting expense. |
| `set_elf_role` | `actor_id`, `role` | Switches Elf between `"fighting_man"` and `"magic_user"` between delves. |
| `prepare_spells` | `actor_id`, `spell_ids` | Enforces class lists and prepared slot limits. |
| `rest_day` | — | `days`. Day 1 heals `0`, Day 2+ heals `1 HP/day` and ticks retainer days toward monthly wages. |
| `level_up` | `actor_id` | Keep-if-higher Method II reroll preserving current wounds. |
| `promote_retainer` | `retainer_id` | Promotes living retainer to party leader when on surface or after leader falls. |
| `apply_heir` | `heir_id`, `name` | `char_class`. Valid on surface OR immediately after a TPK (`10%` estate tax). |

**Gear & Weapon Catalog IDs:**
- Armor: `no_armor`, `shield_only`, `leather`, `leather_shield`, `chain`, `chain_shield`, `plate`, `plate_shield`
- Melee: `dagger`, `hand_axe`, `mace`, `sword`, `battle_axe`, `morning_star`, `flail`, `spear`, `pole_arm`, `halberd`, `two_handed_sword`, `lance`, `pike`, `club`, `staff`, `silver_dagger`
- Missile & Ammo: `short_bow`, `long_bow`, `composite_bow` (`arrows_20`), `light_crossbow`, `heavy_crossbow` (`quarrels_30`)
- Gear: `backpack`, `large_sack`, `small_sack`, `torches_6`, `lantern`, `oil_flask`, `rations_standard_week`, `rations_iron_week`, `rope_50ft`, `pole_10ft`, `spikes_12`, `holy_water`, `mirror_steel`, `wooden_cross`, `silver_cross`

### Dungeon Exploration & Logistics
| Action | Required Params | Notes |
| --- | --- | --- |
| `enter_dungeon` | — | Optional `light_source` (`"torch"`/`"lantern"`; lantern requires owning `lantern` + `oil_flasks > 0`), `entry_node_id`. |
| `move_to` | `exit_id` or `exit_index` | Sub-turn walking accumulator (`turn_feet_used`) ticks a 10-minute turn when crossing `effective_feet_per_turn`. Marks exits `traversed`. |
| `search_room` | — | `actor_id`. Always rolls `1d6` (`2/6`, `4/6` Elf), discovers room clues/keys and secret doors, costs 1 turn. |
| `search_secret` | — | `actor_id`. Same `1d6` check focused on secret doors. |
| `listen` / `listen_door` | — | Optional `exit_id`/`exit_index` (room-wide when omitted). `1/6` human, `2/6` demihuman, costs 1 turn. |
| `examine` | `feature_id` | Inspects an interactive feature listed in `current_room.features_available`. |
| `force_door` | `exit_id` or `exit_index` | `1–2/6` on stuck doors; loud noise triggers extra wandering check; fails on `barred`/`unbashable` doors. |
| `unlock_door` | `exit_id` or `exit_index` | Opens locked door when a living member carries matching `requires_key`. |
| `disarm_trap` | — | Optional `actor_id` (defaults to living leader). `1–3/6` to disarm; `4–6` springs the trap against `actor_id`. Costs 1 exploration turn (listed in `legal_actions` only once discovered). |
| `take_treasure` | — | Optional `carrier_id`. Blocked while encounter is active or `truce` guards the hoard. Costs 1 turn when lifting `>= 100` coins. |
| `transfer` | `from_actor_id`, `to_actor_id` | Optional `gp`, `ep`, `sp`, `cp`, `gems_count`, `item_id`, `oil_flasks`, `torches` between living members (handles equipped intact weapons and transfers live lantern carrier). |
| `drop_treasure` | `actor_id` | Optional `gp`, `ep`, `sp`, `cp`, `gems_count`, `item_id` (including equipped weapons or lantern). Leaves reclaimable room cache. |
| `drop_containers` | `actor_id` | Drops all containers on that actor immediately. |
| `loot_fallen` | `from_actor_id` | Optional `to_actor_id`. Recovers coins, keys, items, lantern, oil, torches, and intact weapon from a dead member (1 turn). |
| `set_formation` | — | Optional `order` (full list of actor IDs) and `postures` (`{actor_id: "front"\|"rear"\|"guarding"}`). Monsters target front-rank actors while any stand. |
| `party_turn` | `declarations` | Runs coordinated compatible room actions (`examine`, `listen`, `search_room`, `search_secret`, `guard`, `wait`) by distinct actors at a cost of 0 turns (examine/guard/wait only) or at most 1 exploration turn total. |
| `adjudicate` | `ruling`, `reason` | Optional `authority`, `resolution` (`automatic`, `d6`, `ability_check`, `save`, `oracle`), and `on_success`/`on_failure` (`disengage_encounter`, `set_distance`, `set_posture`, `set_monster_prone`, `set_next_attack_mod`, `advance_combat_round`, `consume_item`, `advance_turns`, `record_note`). Logged and audited in ledger. |
| `light_source` / `extinguish_light` | `source` (on light) | Lights torch/lantern or extinguishes active light immediately. |
| `rest_turn` | — | Clears `rest_debt` (`1` turn per `6` exploring). |
| `answer_riddle` | `answer` | Resolves active room `riddle_gate`. |
| `use_item` / `equip_weapon` | `item_id` / `weapon_id` | Uses healing potion (`1d6+1` HP) or equips carried spare melee weapon out of combat. |
| `cast_spell` | `actor_id`, `spell_id` | Out-of-combat casting (`target_ids`, `reversed`); advances 1 turn in dungeon. |
| `record_note` | `text` | Zero-cost canonical note logged in ledger (`scope`: `room`\|`npc`\|`faction`\|`rumor`\|`spark`\|`session`; `visibility`: `referee`\|`public`; `status`: `active`\|`resolved`; optional `node_id`, `title`, `tags`, `supersedes`). Public notes reject unvisited nodes. |
| `return_to_surface` | — | Valid from any `surface_exit`. Resets light/rest clocks, pays retainer treasure shares & accrued wages, banks remaining gp, settles `100 XP/HD` defeated-monster + `1 gp = 1 XP` treasure shares (`1.0` PC / `0.5` retainer, adjusted by prime requisite). |

### Combat & Encounter Resolution
- **`parley`:** Optional `approach`, `offer_gp`, `situational_mod` (`-2..+2`), `reason`. Uses `2d6 + CHA + bribe_mod + situational_mod`. Allows at most one follow-up bribe if `uncertain`. Truce closes hostility without awarding monster XP and leaves guarded room treasure protected.
- **`combat_round`:** `intents: [{"actor_id": ..., "action": ...}]` plus optional `situational_mod` & `reason` for morale. Unknown keys, unknown actions, or mixed `flee` fail atomically without substituting attacks. Supported actor `action`s:
  - `melee` (optional `target_id`), `missile` (optional `target_id`; requires front screen when `engaged: true`), `parry`, `turn` (Cleric vs undead), `spell` (`spell_id`, optional `target_id`, `reversed`), `use_item` (`item_id`), `equip_weapon` (`weapon_id`), `pickup` (`item_id`, optional dead `from_actor_id` to recover fallen ally weapons/lantern or room floor items), `handoff` (`to_actor_id`, `item_id`), `withdraw` (`to: "rear"` OR `escape_exit_id`; screened by front rank or suffers 1 parting attack), `wait`, `flee` (unanimous active party; blocked during Round-1 hostile surprise; `1–4/6` base evasion or `1–5/6` faster or with an owned consumed distraction via `distraction_item` / `distraction_rations` / `distraction_coins_gp` / `distraction_drop`).
- **`combat_until`:** Runs up to `max_rounds` (`10`) of identical `intents`, halting automatically on encounter end, reinforcements, casualty or `hp <= stop_hp`, weapon breakage, or monster special effects (including on `parting_attacks`).
- **Combat Clock & Morale:** Combat advances 1 minute per round across fights, ticking 1 exploration turn every **10** combat rounds (`noise` wandering checks roll every 3 rounds without extra lamp burn). Non-mindless solitary monsters check morale once at `<= 50%` HP; retainer gear-loss checks fire only on the affected retainer (`orderly_retreat` withdraws from this encounter; `chaotic_rout` lasts until surface). Slain, dispelled, and routed monsters award `100 XP / HD`; truce awards `0`.

## Concrete JSON Examples

`party_turn` (coordinated room actions):

```json
{
  "declarations": [
    {"actor_id": "pc_1", "task": "examine", "feature_id": "stone_chest"},
    {"actor_id": "ret_1", "task": "guard"},
    {"actor_id": "ret_2", "task": "search_room"}
  ]
}
```

`adjudicate` (tactical shield-rush knockdown with both `on_success` and `on_failure` objects):

```json
{
  "ruling": "Knock goblin Spearman off balance into mud",
  "reason": "Heavy warrior charges short slick slope",
  "authority": "referee_judgment",
  "resolution": {"kind": "ability_check", "actor_id": "pc_1", "ability": "str", "modifier": 1},
  "on_success": {
    "set_monster_prone": {"target_id": "M_5_R7_m1", "rounds": 1},
    "record_note": {"scope": "session", "visibility": "public", "text": "Spearman knocked prone in the mire."}
  },
  "on_failure": {
    "set_next_attack_mod": {"actor_id": "pc_1", "mod": -1}
  }
}
```
