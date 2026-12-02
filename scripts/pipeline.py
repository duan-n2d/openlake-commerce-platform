"""Manage the local pipeline with Docker Compose (Python standard library only)."""

from __future__ import annotations

import argparse
import json
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = [
    "docker",
    "compose",
    "--profile",
    "core",
    "--profile",
    "streaming",
    "--profile",
    "lakehouse",
]


def run(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True)


def runner(*args: str) -> None:
    run("run", "--rm", "--no-deps", "runner", *args)


def submit_flink(url: str) -> None:
    # Re-running bootstrap must not create a second writer for the same tables.
    with urllib.request.urlopen(f"{url}/jobs/overview", timeout=15) as response:  # noqa: S310 - configured local Flink endpoint
        jobs = json.load(response)["jobs"]
    active = [
        job
        for job in jobs
        if job["name"] == "openlake-commerce-streaming"
        and job["state"] not in {"FINISHED", "FAILED", "CANCELED", "SUSPENDED"}
    ]
    if len(active) > 1:
        raise RuntimeError(
            "Multiple OpenLake writers already exist; inspect Flink before continuing"
        )
    if active:
        print(f"Using existing Flink job {active[0]['jid']} ({active[0]['state']}).", flush=True)
        return
    run(
        "exec",
        "-T",
        "flink-jobmanager",
        "flink",
        "run",
        "-d",
        "-py",
        "/opt/flink/usrlib/jobs/commerce_streaming_job.py",
    )


def build_marts() -> None:
    for command in ("deps", "build", "source freshness"):
        runner("dbt", *command.split(), "--project-dir", "dbt", "--profiles-dir", "dbt")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "bootstrap",
            "flink-job",
            "dbt-build",
            "quality",
            "smoke",
            "topics",
            "register-connector",
        ],
    )
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--flink-url", default="http://localhost:8081")
    parser.add_argument(
        "--generate-orders",
        type=int,
        default=0,
        help="Add this many synthetic orders during bootstrap",
    )
    args = parser.parse_args()
    if args.command == "bootstrap":
        command = ["up", "-d", "--wait", "--wait-timeout", "300"]
        if not args.skip_build:
            command.append("--build")
        run(*command)
        run("exec", "-T", "kafka", "bash", "/opt/openlake/scripts/create_kafka_topics.sh")
        runner("python", "scripts/register_debezium_connector.py")
        if args.generate_orders:
            runner(
                "python",
                "-m",
                "data_generator.cli",
                "generate",
                "--events",
                str(args.generate_orders),
            )
        submit_flink(args.flink_url)
        runner(
            "python",
            "scripts/smoke_test.py",
            "--runtime",
            "--phase",
            "ingestion",
            "--cdc",
            "--timeout",
            "300",
        )
        build_marts()
        runner("python", "scripts/run_quality_checks.py")
        runner("python", "scripts/smoke_test.py", "--runtime")
    elif args.command == "flink-job":
        submit_flink(args.flink_url)
    elif args.command == "dbt-build":
        build_marts()
    elif args.command == "topics":
        run("exec", "-T", "kafka", "bash", "/opt/openlake/scripts/create_kafka_topics.sh")
    elif args.command == "register-connector":
        runner("python", "scripts/register_debezium_connector.py")
    elif args.command == "quality":
        runner("python", "scripts/run_quality_checks.py")
    else:
        runner("python", "scripts/smoke_test.py", "--runtime", "--cdc")


if __name__ == "__main__":
    main()
