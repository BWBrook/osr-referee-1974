# osr-referee-1974

> **Status:** Work in progress (`v0.1.0`). Low-level deterministic primitives and numeric lookup tables are verified; the session layer, bidirectional dungeon graph, unified combat state machine, and spell engine are undergoing Tranche 2 rework following independent cross-lab audits before live solo playtesting.

An **AI-Referee-native 1974 0e OSR dungeon engine**, structured rules core, hash-committed sealed-envelope deck, and deterministic procedural oracle suite written in **zero-dependency Python 3.11+**.

Rather than asking an LLM to remember or invent tabletop arithmetic, `osr-referee-1974` confines the AI Referee to interpreting natural-language intent, calling `RefereeSession.dispatch(...)`, and narrating verified outcomes from `player_view()`.

## Architecture Highlights

- **Strict rule registry (`R-001`–`R-040`)** in [`rules/ruleset.toml`](rules/ruleset.toml) backed by seven self-contained JSON tables under `rules/`.
- **Weapon Class tempo + Weapon-vs-Armor tables:** Melee helpers and data tables encode Weapon Class speed/reach priority alongside armor modifiers and natural-20 hit floors (full symmetric exchange and parry resolution are part of the active Tranche 2 rework).
- **Deterministic domain-isolated PRNG (`RngBank`):** Independent SHA-256 counter streams for `combat`, `dungeon`, `oracle`, `treasure`, and `world` isolate domain randomness.
- **Hash-chained idempotent `Ledger`:** Commands log SHA-256 linked events; `audit_session()` verifies chain integrity, turn monotonicity, and oracle bias skew.
- **Sealed mystery deck (`SealedDeck`) & Pre-committed Oracle:** Mystery cards use salted SHA-256 commitments gated on `contents == 18` or `trap == 20`; Oracle queries enforce pre-declared likelihoods, rationale, beneficiary, and duplicate `fact_key` blocking.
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
- **Design synthesis, rules encoding & Python core:** Gemini.
- **Comparative mechanical & architectural audits:** Codex and Claude.

## Licence

- **Code (`osr_referee/`, `scripts/`, `tests/`):** [MIT Licence](LICENSE).
- **Rules data, protocol specifications, and documentation (`rules/`, `protocol/`, `README.md`):** [CC BY-SA 4.0](LICENSE-CONTENT). See [ATTRIBUTION.md](ATTRIBUTION.md) for open-gaming terminology alignment.
