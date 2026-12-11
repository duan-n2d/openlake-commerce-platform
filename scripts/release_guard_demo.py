"""Run the synthetic Release Guard sequence in a fresh, isolated core Compose project."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "--profile", "core", "--profile", "streaming", "--profile", "lakehouse"]
API = "http://localhost:8000/analytics/release-guard/net-revenue?date=2026-12-11&currency=USD"


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def run(command: list[str], env: dict[str, str], report: dict, name: str) -> str:
    print(f"[{utc_now()}] {name}: {' '.join(command)}", flush=True)
    started = time.monotonic()
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, check=False)
    report["steps"].append({
        "name": name, "command": command, "exit_code": result.returncode,
        "duration_seconds": round(time.monotonic() - started, 3),
    })
    if result.returncode:
        raise RuntimeError(f"{name} failed with exit {result.returncode}: {result.stderr[-1200:]}")
    print(f"[{utc_now()}] {name}: exit 0", flush=True)
    return result.stdout


def compose(env: dict[str, str], report: dict, name: str, *args: str) -> str:
    return run([*COMPOSE, *args], env, report, name)


def ensure_fresh_project(project: str, env: dict[str, str], report: dict) -> None:
    if re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project) is None:
        raise ValueError("project name must contain only lowercase letters, digits, '_' or '-'")
    containers = run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"],
                     env, report, "fresh-project container guard").splitlines()
    labelled_volumes = run(["docker", "volume", "ls", "-q", "--filter",
                            f"label=com.docker.compose.project={project}"],
                           env, report, "fresh-project volume label guard").splitlines()
    all_volumes = run(["docker", "volume", "ls", "-q"], env, report,
                      "fresh-project volume name guard").splitlines()
    named_volumes = [name for name in all_volumes if name.startswith(f"{project}_")]
    if containers or labelled_volumes or named_volumes:
        raise RuntimeError(
            f"project {project} is not fresh: {len(containers)} containers and "
            f"{len(set(labelled_volumes + named_volumes))} volumes remain; choose a new name"
        )


def api() -> dict:
    with urllib.request.urlopen(API, timeout=15) as response:  # noqa: S310 - fixed local endpoint
        if response.status != 200:
            raise AssertionError(f"API HTTP {response.status}")
        return json.load(response)


def assert_state(report: dict, label: str, state: str, amount: int, generation: int, release_id: str) -> None:
    value = api()
    expected = {"state": state, "net_revenue_minor": amount, "generation": generation,
                "release_id": release_id}
    observed = {key: value[key] for key in expected}
    report["checks"].append({"name": label, "expected": expected, "observed": observed,
                             "passed": observed == expected})
    if observed != expected:
        raise AssertionError(f"{label}: {observed} != {expected}")


def assert_manifest_boundary(report: dict, env: dict[str, str], label: str, release_id: str, evidence: dict) -> None:
    if re.fullmatch(r"[0-9a-f]{64}", release_id) is None:
        raise AssertionError("unexpected release ID format")
    expected = (
        f"txid:{evidence['source_txid']};pg_snapshot:{evidence['postgres_snapshot']};"
        f"reference_sha256:{evidence['reference_hash']};boundary_sha256:{evidence['boundary_hash']}"
    )
    observed = compose(env, report, label, "exec", "-T", "postgres", "psql", "-tA", "-U",
                       "commerce_app", "-d", "commerce", "-c",
                       f"SELECT source_boundary FROM release_guard.manifests WHERE release_id = '{release_id}'").strip()  # noqa: S608 - 64 lowercase hex characters validated above
    report["checks"].append({"name": label, "expected": expected, "observed": observed,
                             "passed": observed == expected})
    if observed != expected:
        raise AssertionError(f"{label}: manifest boundary differs from frozen probe evidence")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="new Compose project name; existing projects are rejected")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--skip-build", action="store_true", help="reuse locally built images for a fresh project")
    parser.add_argument("--self-test-failure", action="store_true", help="prove a failed assertion exits nonzero")
    args = parser.parse_args()
    report = {"project": args.project, "started_at": utc_now(), "steps": [], "checks": [],
              "timings_seconds": {}, "status": "IN_PROGRESS"}
    env = os.environ.copy()
    env["COMPOSE_PROJECT_NAME"] = args.project
    started = time.monotonic()
    try:
        if args.self_test_failure:
            raise AssertionError("intentional failure probe")
        ensure_fresh_project(args.project, env, report)
        bootstrap = [sys.executable, "scripts/pipeline.py", "bootstrap", "--generate-orders", "3"]
        if args.skip_build:
            bootstrap.append("--skip-build")
        run(bootstrap,
            env, report, "core bootstrap")
        compose(env, report, "release migrations", "exec", "-T", "api", "python", "scripts/release_guard_migrate.py")
        compose(env, report, "refund Flink job", "exec", "-T", "flink-jobmanager", "flink", "run", "-d", "-py",
                "/opt/flink/usrlib/jobs/release_guard_refunds_job.py")
        seeded = json.loads(compose(env, report, "seed synthetic fixture", "exec", "-T", "api", "python",
                                    "scripts/release_guard_seed.py"))
        evidence_dir = ROOT / "docs/release-guard/evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        boundary_file = evidence_dir / f"{args.project}-boundary.json"
        boundary_file.write_text(compose(env, report, "pin source and Iceberg boundary", "exec", "-T", "api",
                                         "python", "scripts/release_guard_probe.py", "--source-txid",
                                         str(seeded["source_txid"]), "--timeout", "180"), encoding="utf-8")
        report["boundary_evidence"] = str(boundary_file.relative_to(ROOT))
        pinned = json.loads(boundary_file.read_text(encoding="utf-8"))
        if not pinned["validation"]["passed"]:
            raise AssertionError("pinned candidate failed")
        release1 = json.loads(compose(env, report, "publish v1", "exec", "-T", "api", "python",
                                      "scripts/release_guard_cli.py", "publish", "--evidence", str(boundary_file.relative_to(ROOT)),
                                      "--formula", "v1", "--request-id", "demo-v1", "--expected-generation", "0"))
        assert_manifest_boundary(report, env, "v1 manifest provenance", release1["release_id"], pinned)
        assert_state(report, "v1 served", "current", 34000, 1, release1["release_id"])
        detect_at = time.monotonic()
        rejected = json.loads(compose(env, report, "reject missing F1", "exec", "-T", "api", "python",
                                      "scripts/release_guard_cli.py", "attempt", "--evidence", str(boundary_file.relative_to(ROOT)),
                                      "--formula", "v2", "--request-id", "demo-missing-f1", "--simulate", "missing_f1"))
        if rejected["status"] != "REJECTED":
            raise AssertionError(f"missing F1 was not rejected: {rejected}")
        assert_state(report, "fallback served", "fallback", 34000, 1, release1["release_id"])
        report["timings_seconds"]["detect"] = round(time.monotonic() - detect_at, 3)
        replay_at = time.monotonic()
        previous = boundary_file
        for iteration in (1, 2):
            replay = json.loads(compose(env, report, f"replay {iteration}", "exec", "-T", "api", "python",
                                        "scripts/release_guard_replay.py"))
            path = evidence_dir / f"{args.project}-replay-{iteration}.json"
            path.write_text(compose(env, report, f"probe replay {iteration}", "exec", "-T", "api", "python",
                                    "scripts/release_guard_probe.py", "--source-txid", str(replay["source_txid"]),
                                    "--after-evidence", str(previous.relative_to(ROOT)), "--timeout", "180"),
                            encoding="utf-8")
            check = json.loads(path.read_text(encoding="utf-8"))
            if not check["validation"]["passed"] or check["candidate_refund_keys"] != pinned["candidate_refund_keys"]:
                raise AssertionError(f"replay {iteration} changed fixture or failed validation")
            previous = path
        release2 = json.loads(compose(env, report, "publish v2", "exec", "-T", "api", "python",
                                      "scripts/release_guard_cli.py", "publish", "--evidence", str(previous.relative_to(ROOT)),
                                      "--formula", "v2", "--request-id", "demo-v2", "--expected-generation", "1"))
        assert_manifest_boundary(report, env, "v2 manifest provenance", release2["release_id"],
                                 json.loads(previous.read_text(encoding="utf-8")))
        assert_state(report, "v2 served", "current", 35000, 2, release2["release_id"])
        report["timings_seconds"]["replay_to_publish"] = round(time.monotonic() - replay_at, 3)
        rollback_at = time.monotonic()
        compose(env, report, "rollback v1", "exec", "-T", "api", "python", "scripts/release_guard_cli.py",
                "rollback", "--target-release-id", release1["release_id"], "--request-id", "demo-rollback",
                "--expected-generation", "2")
        assert_state(report, "rollback served", "rollback", 34000, 3, release1["release_id"])
        report["timings_seconds"]["rollback_to_serve"] = round(time.monotonic() - rollback_at, 3)
        mcp = json.loads(compose(env, report, "MCP stdio parity", "exec", "-T", "api", "python",
                                 "scripts/release_guard_mcp_client.py"))
        if mcp["mcp"]["release_id"] != release1["release_id"]:
            raise AssertionError("MCP release differs from API")
        run([sys.executable, "scripts/pipeline.py", "dbt-build"], env, report,
            "refresh gold marts after synthetic source writes")
        compose(env, report, "original runtime smoke", "run", "--rm", "--no-deps", "runner", "python",
                "scripts/smoke_test.py", "--runtime", "--cdc")
        report["status"] = "PASS"
    except Exception as exc:
        report["status"] = "FAIL"
        report["error"] = str(exc)
        raise
    finally:
        report["finished_at"] = utc_now()
        report["duration_seconds"] = round(time.monotonic() - started, 3)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": report["status"], "report": str(args.report),
                          "checks": len(report["checks"]), "timings_seconds": report["timings_seconds"]}))


if __name__ == "__main__":
    main()
