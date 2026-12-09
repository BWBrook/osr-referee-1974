# AGENTS.md

## Project scope
`osr-referee-1974` is a pure Python 3.11+ standard-library deterministic game engine, structured 1974 0e OSR rules core (`rules/`), and AI-Referee protocol (`protocol/`).

## Non-negotiable invariants
1. **No LLM numbers:** Dice rolls, targets, modifiers, encumbrance, turns, commitments, and oracle selections happen strictly inside `osr_referee/`. The Referee narrator queries `RefereeSession.dispatch(...)` and `player_view()` only.
2. **Clean re-expression hygiene:** Never copy prose, product names, trademarks, or verbatim descriptions from external rulebooks. Keep `scripts/check_hygiene.py` clean.
3. **Zero external dependencies:** `osr_referee/` uses Python standard library only (`tomllib`, `hashlib`, `json`, `dataclasses`, `re`, `pathlib`, etc.).
4. **No local host paths:** Never commit machine-specific home or drive paths.
5. **Verification before commit:** Run `python3 -m unittest discover -s tests -v`, `python3 scripts/check_hygiene.py`, and `GIT_CONFIG_GLOBAL=/dev/null gitleaks protect --staged --verbose --source=.`.
