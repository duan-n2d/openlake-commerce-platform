# Release Guard local runbook

This runbook uses only synthetic rows and an isolated Compose project. The [tracker](OPENLAKE_RELEASE_GUARD_TRACKER.md) is the execution record; add each attempted command, exit code, revision, result, artifact, blocker and one next action there. Do not treat a unit fixture result as a core-stack or browser pass.

## Prerequisites and start

Use a shell with Docker Compose and Python 3.11+ on the same local host. Stop a different OpenLake project if it occupies ports 8000, 8080, 8081, 8083, 8181, 9000 or 9001; `docker compose stop` preserves its volumes. Choose a fresh `--project` value: the demo refuses a project with existing containers or volumes, including after `docker compose down` without `-v`.

```bash
python3 scripts/release_guard_demo.py --project openlake_rg_demo_example --report docs/release-guard/evidence/demo-example.json
```

The command returns nonzero on a failed step or assertion. Its report contains every subprocess command, exit code, elapsed time, observed API checkpoint, and measured detect, replay-to-publish and rollback-to-serve durations. A failure probe is available without starting Docker:

```bash
python3 scripts/release_guard_demo.py --project openlake_rg_failure_probe --report docs/release-guard/evidence/demo-failure-probe.json --self-test-failure
```

That probe must exit 1 and write `status: FAIL`; it is not evidence that the real stack passed.

## Diagnose a failed check

Inspect the report's first nonzero step and its named stage. Check `docker compose --profile core --profile streaming --profile lakehouse ps --all` under the same `COMPOSE_PROJECT_NAME`, then `docker compose logs --tail=100 <service>` for the named failing service. Check Debezium connector task status and Flink `/jobs/overview` before retrying a probe. A probe timeout means the fixture boundary was not demonstrated; do not publish using a later mutable table or a fixture-only result.

The pinned boundary JSON records source txid, frozen Postgres snapshot, UTC `as_of`, the complete frozen ten-row reference, `reference_hash` and `boundary_hash`, separate Iceberg order/refund snapshot IDs, fixture key lists and validation checks. Publish validates against that frozen reference and requires the current source fixture content to still match it. An older probe artifact without these hashes fails closed and must be regenerated. A rejected candidate writes a validation report and attempt event but leaves the pointer unchanged. Keep the bounded failure simulations out of source tables and existing demo volumes. Investigate `failed_checks`, expected/actual values and discrepancy examples in the validation report. An empty input, missing key, unknown status or schema, or unavailable snapshot must fail closed.

After a successful fresh demo, the optional local drift regression changes only synthetic F1 from 20.00 to 21.00, calls the actual publish CLI with pinned evidence, requires exit 1 and an unchanged pointer, then restores F1 and reads it back. Run it only against that isolated project:

```bash
COMPOSE_PROJECT_NAME=openlake_rg_hardened_20261211 docker compose exec -T api python scripts/release_guard_drift_check.py --evidence docs/release-guard/evidence/openlake_rg_hardened_20261211-replay-2.json
```

The December 11 hardened run wrote `evidence/demo-hardened-20261211.json` (21 steps, six checks, smoke pass), `evidence/source-drift-20261211.json` (publish exit 1, pointer unchanged, F1 restored) and `evidence/volume-guard-20261211.json` (0 containers, four retained volumes, pre-bootstrap refusal).

## Replay and rollback

Replay uses the ten stable synthetic business keys and unchanged payloads. After each replay, run the boundary probe with `--after-evidence` pointing to the previous JSON; both order and refund snapshot IDs must advance while the ten keys and v2 result stay the same. Publish only from a passing pinned evidence file and an expected pointer generation.

```bash
docker compose exec -T api python scripts/release_guard_replay.py
docker compose exec -T api python scripts/release_guard_probe.py --source-txid <printed-txid> --after-evidence docs/release-guard/evidence/<previous>.json --timeout 180
docker compose exec -T api python scripts/release_guard_cli.py publish --evidence docs/release-guard/evidence/<new>.json --formula v2 --request-id <unique-id> --expected-generation <current-generation>
```

Rollback requires a retained, previously published release ID and the current generation. The command increments generation and preserves the old release's `as_of`. A stale generation or never-published candidate fails. Repeating an already applied request ID does not create another audit row.

```bash
docker compose exec -T api python scripts/release_guard_cli.py rollback --target-release-id <published-release-id> --request-id <unique-id> --expected-generation <current-generation>
```

Read `http://localhost:8000/analytics/release-guard/net-revenue?date=2026-12-11&currency=USD` and the card at `/analytics/release-guard/card`. For the local MCP stdio transport run `docker compose exec -T api python scripts/release_guard_mcp_client.py`; it calls `get_net_revenue` and compares the same API fields. Capture these at stable checkpoints, with no pointer change between calls.

## Demo storyboard and capture

1. Show the fixture and independent 340.00 / 350.00 / 370.00 expectations.
2. Run the one-command demo and show the JSON report: core baseline, pinned source and Iceberg boundary, blocked F1 candidate, two fresh replay snapshots, v2 publish, rollback and original smoke.
3. Show the card in a real browser at stable fallback and rollback checkpoints. Capture its KPI, release ID, version, `as_of` and banner next to the API and MCP output.
4. Show the validation report and pointer audit. Explain that the old release remains immutable and that the boundary covers only fixture keys.

If screen recording is unavailable, record the concrete capture blocker in the tracker. Browser proof still requires an actual browser render; API HTML or unit tests alone do not satisfy it.

On December 11, 2026 the card was rendered and inspected in Chrome Guest at rollback and fallback checkpoints; the observed values are in `evidence/browser-parity-20261211.json`, with screenshots in the Codex CUA conversation. The installed Snipping Tool window exposed only still-image New/Mode/Save Snip controls and no video recording control, so no video file was captured in this run. The four-step storyboard above is the repeatable capture sequence when a recorder is available.

## Limits and separate owner work

The 7.7 GiB local core run is one observation, not a minimum guarantee; the README's 16 GB recommendation applies to the complete add-on stack. The isolated project uses local ports and persistent volumes but no production data or cloud deployment. There is no HA, continuous source writer, global multi-table snapshot, production freshness SLA or exactly-once claim. The post-bootstrap Docker daemon restart observed in the first baseline remains undiagnosed.

Airflow issue #77672 is tracked as merged upstream but not released in the sprint spec. Updating a separate profile repository belongs to its owner and is outside this checkout.


### Request identity

Use a fresh request ID when switching between publish, rollback, and rejection, or when correcting a rejected candidate. A retry of a previously recorded pointer decision must use its original action and target release. Reusing an ID for a different action is rejected rather than replaying an unrelated decision.

### Recovering a lost pointer response

After a publish or rollback request times out, the pointer transaction may
already have committed. Keep the original request ID; do not manufacture a
new ID or refresh the expected generation just to retry an unknown result.

Inspect the recorded pointer decision without reading or revalidating the
source or performing a write:

```bash
python scripts/release_guard_cli.py receipt --request-id <original-request-id> \
  --for-action publish --target-release-id <expected-release-id>
```

Use `--for-action rollback` for rollback. If the expected target is not known,
omit `--target-release-id` and independently confirm the returned target
before treating the receipt as confirmation of your intended action.

- `POINTER_RECEIPT` reports the immutable original action, from/to releases
  and generations, plus the current pointer observed in the same SQL
  statement. A subsequent rollback or publish may have changed the pointer.
  A mismatching expected action or supplied target is rejected.
- `NO_POINTER_RECEIPT` is deliberately inconclusive: a transaction may be
  in flight, rolled back, rejected, or a successful no-op that did not move
  the pointer. This is not permission to retry, nor proof of failure.
- A fresh or ordinary repeated publish still validates the frozen reference
  and rejects source drift; inquiry does not bypass that gate.

The local integration drill uses a fresh **disposable** PostgreSQL database
named `openlake_rg_test` on loopback. Install the project's dev dependencies,
set the existing CI environment variables to the disposable database
(including `OPENLAKE_TEST_POSTGRES=1`), then run:

```bash
python -m pytest src/tests/test_release_guard_cli.py src/tests/test_release_guard_receipt.py src/tests/test_release_guard_provenance.py -q
```

The probe and Iceberg read are stubbed with synthetic evidence; actual
PostgreSQL publication, audit, rollback, read-only inquiry and source
provenance validation are exercised. The test discards a successful
response, observes the commit via a separate connection, replays the
original request, introduces reference drift, then inspects the original
receipt even after a rollback. An injected failure at the audit insert
and an uncommitted audit row are separate controls. This tests the release
pointer transaction boundary, not full CDC/sink exactly-once delivery or
production availability.
