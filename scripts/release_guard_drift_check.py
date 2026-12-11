"""Prove a changed synthetic source row blocks publish, then restore that row."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
from release_guard_seed import business_uuid

from common.settings import PlatformSettings

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    refund_id = business_uuid("F1")
    dsn = PlatformSettings().postgres_dsn
    with psycopg.connect(dsn) as conn:
        original = conn.execute(
            "SELECT amount FROM commerce.release_guard_refunds WHERE refund_id = %s", (refund_id,)
        ).fetchone()
        pointer = conn.execute(
            "SELECT release_id, generation FROM release_guard.current_pointer WHERE singleton = TRUE"
        ).fetchone()
    if original is None or original[0] != Decimal("20.00") or pointer is None:
        raise RuntimeError("synthetic F1 or release pointer does not match expected precondition")
    try:
        with psycopg.connect(dsn) as conn:
            conn.execute(
                "UPDATE commerce.release_guard_refunds SET amount = %s WHERE refund_id = %s",
                (Decimal("21.00"), refund_id),
            )
        command = [sys.executable, str(ROOT / "scripts/release_guard_cli.py"), "publish",
                   "--evidence", str(args.evidence), "--formula", "v2",
                   "--request-id", "drift-must-reject", "--expected-generation", str(pointer[1])]
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
        if result.returncode == 0 or "source fixture rows changed after probe" not in result.stderr:
            raise AssertionError(f"source drift did not fail closed: exit {result.returncode}: {result.stderr[-500:]}")
        with psycopg.connect(dsn) as conn:
            after_pointer = conn.execute(
                "SELECT release_id, generation FROM release_guard.current_pointer WHERE singleton = TRUE"
            ).fetchone()
        if after_pointer != pointer:
            raise AssertionError("rejected source drift changed the active release")
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute(
                "UPDATE commerce.release_guard_refunds SET amount = %s WHERE refund_id = %s",
                (original[0], refund_id),
            )
    with psycopg.connect(dsn) as conn:
        restored = conn.execute(
            "SELECT amount FROM commerce.release_guard_refunds WHERE refund_id = %s", (refund_id,)
        ).fetchone()
    if restored != original:
        raise AssertionError("synthetic F1 was not restored after drift check")
    print(json.dumps({"source_row": "F1", "mutated_minor": 2100, "restored_minor": int(restored[0] * 100),
                      "publish_exit_code": result.returncode, "reason": "source fixture rows changed after probe",
                      "pointer_unchanged": True, "generation": pointer[1]}))


if __name__ == "__main__":
    main()
