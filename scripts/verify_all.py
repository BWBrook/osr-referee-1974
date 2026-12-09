#!/usr/bin/env python3
"""Run all verification gates: rules integrity, unit/integration tests, and hygiene checks."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from osr_referee import RefereeSession, audit_session, replay
from osr_referee.rules import Ruleset


def main() -> int:
    rs = Ruleset.load(ROOT / "rules")
    print(f"Ruleset verified: {len(rs.rule_ids)} rules, hash={rs.content_hash[:12]}")

    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if not result.wasSuccessful():
        return 1

    # Smoke replay check
    cmds = [
        {"command_id": "v1", "action": "add_retainer", "params": {"retainer_id": "r1", "name": "Hector", "free_starter": True}},
        {"command_id": "v2", "action": "move_step", "params": {"exit_index": 0}},
        {"command_id": "v3", "action": "oracle_spark", "params": {}},
        {"command_id": "v4", "action": "rest_turn", "params": {}},
    ]
    s1, _ = replay("verify-seed", cmds)
    s2, _ = replay("verify-seed", cmds)
    assert s1.ledger.tail_hash() == s2.ledger.tail_hash(), "Replay tail hash mismatch"
    audit = audit_session(s1.ledger)
    assert audit["chain_valid"], "Ledger chain verification failed"
    print(f"Replay verified: events={audit['events_count']}, tail_hash={audit['tail_hash'][:12]}")

    hyg = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_hygiene.py")], check=False)
    return hyg.returncode


if __name__ == "__main__":
    raise SystemExit(main())
