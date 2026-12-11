"""Exercise two real Postgres pointer switches with the same expected generation."""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/release_guard_cli.py"


def contender(name: str, evidence: str) -> dict:
    command = [
        sys.executable, str(CLI), "publish", "--evidence", str(ROOT / evidence),
        "--formula", "v2", "--request-id", name, "--expected-generation", "3",
    ]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    return {"request_id": name, "exit_code": result.returncode,
            "stdout": result.stdout.strip(), "stderr_tail": result.stderr.strip().splitlines()[-1:]}


def main() -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(contender, "rg-race-replay1", "docs/release-guard/evidence/replay-1-20261211.json")
        second = pool.submit(contender, "rg-race-replay2", "docs/release-guard/evidence/replay-2-20261211.json")
        results = [first.result(), second.result()]
    print(json.dumps(results))
    winners = [result for result in results if result["exit_code"] == 0]
    losers = [result for result in results if result["exit_code"] != 0]
    if len(winners) != 1 or len(losers) != 1 or "stale generation" not in " ".join(losers[0]["stderr_tail"]):
        raise RuntimeError("same-generation race did not produce exactly one pointer switch")


if __name__ == "__main__":
    main()
