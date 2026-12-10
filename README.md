# osr-referee-1974

> **Status:** Active Tranche 2.2 engine build (`v0.2.0`). Bidirectional dungeon graph, unified `combat_round` state machine (symmetric Weapon Class tempo + parry/breakage/counter-strike, Fighting-Man Level-1 sweeps, monster specials, dungeon pursuit), L1–3 Vancian spells, atomic JSONL ledger replay, and CLI are implemented ahead of live solo AI playtesting.

An **AI-Referee-native 1974 0e OSR dungeon engine**, structured rules core, hash-committed sealed-envelope deck, and deterministic procedural oracle suite written in **zero-dependency Python 3.11+**.

Rather than asking an LLM to remember or invent tabletop arithmetic, `osr-referee-1974` confines the AI Referee to interpreting natural-language intent, calling `RefereeSession.dispatch(...)` (or `python3 -m osr_referee`), and narrating verified outcomes from `player_view()`.

## Architecture Highlights

- **Strict rule registry (`R-001`–`R-040`)** packaged in [`osr_referee/rules/ruleset.toml`](osr_referee/rules/ruleset.toml) with seven self-contained JSON tables inside `osr_referee/rules/` (bundled via `importlib.resources`).
- **Symmetric Combat State Machine (`combat_round`):** Pairs declared PC intents (`melee`, `missile`, `spell`, `turn`, `parry`, `flee`) with engine-resolved Weapon Class tempo (`2x`/`3x` flurries, Round 1 vs Round 2+ first strike, parry breakage and counter-strikes), Fighting-Man sweeps on the L1 row, Weapon-vs-Armor (worn armor only; `+3` Halfling missile bonus), Table 2.13 morale, and wired monster specials.
- **Bidirectional Collision-Safe Dungeon & SealedDeck:** Rolled entrance hall, reciprocal return exits, depth-capped stairs (`<= 4`), cave/pool tables, room traps/treasure as explicit room state, per-edge deterministic streams, and salted SHA-256 `SealedDeck` commitments revealed strictly upon physical entry (`contents_18` / `trap_20`).
- **Atomic Ledger, Replay & CLI:** Every command is deep-copied and snapshot-protected (`dispatch` failures never mutate state or RNG); `session_init` binds seed, rules hash, party, and deck commitments for exact `replay_from_ledger()`.
- **Pure standard library:** Zero PyPI runtime dependencies.

## Quickstart

Requires Python 3.11 or newer:

```bash
python3 -m unittest discover -s tests -v
python3 scripts/verify_all.py
python3 scripts/check_hygiene.py
```

### CLI Session Workflow

```bash
python3 -m osr_referee init --seed delve-01 --ledger /tmp/delve.jsonl
python3 -m osr_referee dispatch --ledger /tmp/delve.jsonl --command-id c1 --action buy_gear --params '{"item_id":"torches_6","qty":1}'
python3 -m osr_referee dispatch --ledger /tmp/delve.jsonl --command-id c2 --action enter_dungeon
python3 -m osr_referee view --ledger /tmp/delve.jsonl
python3 -m osr_referee audit --ledger /tmp/delve.jsonl
```

## Documentation & Links

- [Referee Operating Procedure](protocol/REFEREE-PROTOCOL.md)
- [Structured Rule Registry](osr_referee/rules/ruleset.toml)
- [Attribution & Licensing Notice](ATTRIBUTION.md)
- [Citation Metadata](CITATION.cff)

## How This Work Is Done

Directed and reviewed by **Barry W. Brook** (University of Tasmania) with independent multi-lab AI collaboration:
- **Design synthesis, rules encoding & Python core:** Gemini.
- **Comparative mechanical & architectural audits:** Codex and Claude.

## Licence

- **Code (`osr_referee/`, `scripts/`, `tests/`):** [MIT Licence](LICENSE).
- **Rules data, protocol specifications, and documentation (`osr_referee/rules/`, `protocol/`, `README.md`):** [CC BY-SA 4.0](LICENSE-CONTENT). See [ATTRIBUTION.md](ATTRIBUTION.md) for details.
