# osr-referee-1974

> **Status:** Tranche 5 (`v0.4.0`), playtest-hardened across three independent multi-lab solo dungeon campaigns (`observed`/`referee_mechanics`/`delta` channels, itemized `sheet`, sub-turn walking clock, honest 10-round combat clock, labeled ASCII/SVG fog-of-war `map`, prospective `adjudicate`, `world_state.json` continuation, and strict `--dry-run` validation) ahead of procedural dungeon and Oracle playtesting.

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
python3 -m osr_referee init --seed delve-01 --campaign /tmp/delve_camp
python3 -m osr_referee dispatch --campaign /tmp/delve_camp --command-id c1 --action buy_gear --params '{"item_id":"torches_6","qty":1}'
python3 -m osr_referee dispatch --campaign /tmp/delve_camp --command-id c2 --action enter_dungeon --concise --view
python3 -m osr_referee sheet --campaign /tmp/delve_camp
python3 -m osr_referee map --campaign /tmp/delve_camp --format ascii
python3 -m osr_referee summary --campaign /tmp/delve_camp --scope player --markdown
python3 -m osr_referee audit --campaign /tmp/delve_camp
```

## Documentation & Links

- [Project Roadmap](ROADMAP.md)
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
