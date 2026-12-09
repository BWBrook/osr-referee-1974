# osr-referee-1974

> **Status:** Active open development. Layer 1 Playable Dungeon Core (`v0.1.0`) is complete and verified; live solo AI playtest logs and the user guiding pamphlet follow in the next tranche.

An **AI-Referee-native 1974 0e OSR dungeon engine**, structured rules core, hash-committed sealed-envelope deck, and deterministic procedural oracle suite written in **zero-dependency Python 3.11+**.

Rather than asking an LLM to remember or invent tabletop arithmetic, `osr-referee-1974` confines the AI Referee to interpreting natural-language intent, calling `RefereeSession.dispatch(...)`, and narrating verified outcomes from `player_view()`.

## Architecture Highlights

- **Strict rule registry (`R-001`–`R-040`)** in [`rules/ruleset.toml`](rules/ruleset.toml) backed by seven self-contained JSON tables under `rules/`.
- **Weapon Class tempo + Weapon-vs-Armor package:** Melee resolution computes Weapon Class speed/reach priority (first strike, 2x/3x flurries, parry stance) alongside armor modifiers and natural-20 hit floors.
- **Deterministic domain-isolated PRNG (`RngBank`):** Independent SHA-256 counter streams for `combat`, `dungeon`, `oracle`, `treasure`, and `world` ensure bit-exact replay regardless of unrelated queries.
- **Hash-chained idempotent `Ledger`:** Every command logs a SHA-256 linked event; `audit_session()` verifies chain integrity, turn monotonicity, and oracle bias skew.
- **Sealed mystery deck (`SealedDeck`) & Pre-committed Oracle:** Mystery cards are SHA-256 salted/hashed upfront and unlocked only by engine dungeon triggers (`contents == 18` or `trap == 20`). Oracle queries enforce pre-declared likelihoods, rationale, beneficiary, and duplicate `fact_key` blocking.
- **Pure standard library:** Zero PyPI runtime dependencies.

## Quickstart

Requires Python 3.11 or newer:

```bash
python3 -m unittest discover -s tests -v
python3 scripts/verify_all.py
python3 scripts/check_hygiene.py
```

### Minimal Python Session

```python
from osr_referee import RefereeSession, audit_session

session = RefereeSession(master_seed="expedition-01")
session.dispatch("c1", "add_retainer", {"retainer_id": "ret_1", "name": "Bram", "free_starter": True})
step = session.dispatch("c2", "move_step", {"exit_index": 0})
oracle = session.dispatch(
    "c3",
    "oracle_yes_no",
    {
        "question": "Are torch brackets still dry enough to light?",
        "likelihood": "likely",
        "reason": "Near upper dry gallery stairs",
        "beneficiary": "party",
        "fact_key": "n001_brackets_dry",
    },
)
print(session.player_view()["ascii_map"])
print(audit_session(session.ledger))
```

## Documentation & Links

- [Referee Protocol Contract](protocol/REFEREE-PROTOCOL.md)
- [Structured Rule Registry](rules/ruleset.toml)
- [Attribution & Licensing Notice](ATTRIBUTION.md)
- [Citation Metadata](CITATION.cff)

## How This Work Is Done

Directed and reviewed by **Barry W. Brook** (University of Tasmania) with independent multi-lab AI collaboration:
- **Design synthesis, rules encoding & Python core:** Gemini (Antigravity).
- **Comparative mechanical & regression audits:** Codex (`Sol`) and Claude (`Fable`).

## Licence

- **Code (`osr_referee/`, `scripts/`, `tests/`):** [MIT Licence](LICENSE).
- **Rules data, protocol specifications, and documentation (`rules/`, `protocol/`, `README.md`):** [CC BY-SA 4.0](LICENSE-CONTENT). See [ATTRIBUTION.md](ATTRIBUTION.md) for open-gaming terminology alignment.
