# OpenLake Release Guard — Codex implementation spec

## Mission and limits

Implement a two-week, local, reproducible vertical slice inside duan-n2d/openlake-commerce-platform. Demonstrate that a bad incremental batch cannot replace a trusted KPI; then replay, publish and roll back while the browser dashboard and a real local MCP tool agree. Budget: 28–34 hours across 14 calendar days; milestone days are targets, not permission to mark unverified work complete. Ship one KPI, two pinned formulas, three rejected failure cases, one dashboard and one MCP tool. No cloud/HA, no live company data, no large stack replacement, no autonomous GitHub changes, no chart suite or DataHub integration. This is a local demonstration, not a production availability or exactly-once guarantee.

## Work contract for the coding agent

1. Read repository instructions and this spec plus OPENLAKE_RELEASE_GUARD_TRACKER.md. Verify repo identity, current branch/HEAD and dirty files. Preserve user edits; use an isolated branch/worktree if safe. Do not push, deploy, change credentials, delete volumes, or edit another repo. Keep synthetic inputs separate from existing demo data; never point commands at production.
2. Inspect actual Compose, Postgres source schema, Debezium/Flink offsets or progress signals, Iceberg/Trino tables, dbt marts and tests, existing FastAPI endpoints, PowerShell helper and CI. Capture exact paths and baseline in the tracker before naming new modules. The names below describe interfaces, not assumptions about existing paths. Reuse current tools and avoid breaking existing commands. Verify how to invoke make pipeline / make smoke-runtime (or documented equivalents); check Docker disk before the full run. Do not install system-wide services to get a pass.
3. Update the tracker first, then implement, not just propose. Follow task dependencies and run tests through real entry points. When blocked, document the exact attempted command/result and work on independent items. Stubbed/fixture-only and actual-stack runs are separate evidence; neither substitutes for the other. Don't change expected numbers or lower gates to pass. Escalate only genuinely destructive or material scope decisions.
4. Keep public-facing code/docs consistent with repo conventions. Use versioned SQL migrations and small diffs. Do not force an AGENTS.md edit. Stop when all mandatory acceptance IDs pass or report exact unmet IDs; never say done based on code inspection. Update the tracker before finishing or switching sessions.

## A. KPI and independently specified fixture

Grain: UTC reporting day × one currency. In the fixture each order and its refund are on the same UTC day; for source adaptation use documented UTC transaction dates, with order and refund each booked on its own event day. Normalize money to integer minor units or exact fixed decimals, never float. Do not aggregate across currencies. v1 = settled order total minus all fixture refund rows (including pending, a deliberate legacy teaching simplification). v2 = settled order total minus completed refunds only. Other statuses must be explicitly mapped or fail validation, not silently treated as completed. No tax/FX/chargeback rules in this slice.

Ten business rows, report date 2026-12-11 UTC, currency USD (timestamps/IDs are synthetic; adapt to existing status enums with an explicit mapping):
- Orders O1–O5, settled: USD 100, 80, 120, 60, 40.
- Refund F1→O1 USD 20 completed; F2→O2 USD 10 completed; F3→O3 USD 15 completed; F4→O4 USD 5 completed; F5→O5 USD 10 pending.
- Expected: gross 400; refunds v1 60 and v2 50; R1/v1 net 340; valid R2/v2 net 350. Candidate R2 without F1: 370 before gate. Put the hand-calculated expectations under version control, independent of the candidate query.
- Missing F1 must fail key parity and reconciliation. A conflicting duplicate F1 (same business ID, incompatible payload) fails key/contract checks; exact identical event redelivery must dedup and cannot inflate results. Incompatible in-scope schema change (such as nonnumeric money input) fails schema validation. Include one equal-total/different-IDs negative test. Do not introduce bad data into an existing live/demo volume; inject missing/duplicate/schema errors only in a bounded candidate input in the isolated run and label them as simulated failures.

## B. Bounded snapshot and release protocol

1. For the real local run, load the synthetic source batch; quiesce the writer at a known point. Capture the bounded Postgres reference in a consistent transaction; wait with timeout for demonstrable ingestion of the final marker or an equivalent observable boundary across the relevant tables. Resolve and pin the specific Iceberg table snapshots used for the candidate (record order and refund snapshot IDs separately); dbt/Trino must actually read those pinned inputs, not later mutable tables. Record the source boundary identifier, frozen reference identifier and UTC as_of. Capture that boundary over the **same set of fixture keys** in reference and candidate. If the current stack cannot prove the boundary, fail closed with a diagnostic; do not claim globally consistent multi-table production snapshots. Use a separate test harness for quick fixture-only checks, never to mark the core-stack gate done.
2. Publish candidate grouped values only after independent Postgres-vs-Iceberg checks: correct types, key uniqueness and parity, expected row counts, refund-to-order references, valid statuses, exact day/currency totals. Required input missing, null/unknown state, timeout, or check exceptions are failures. An empty reference and empty candidate are not a passing fixture run. Persist attempt ID, check outcomes, expected/actual values and bounded discrepancy examples. Never return rejected values from serving endpoints.
3. Use Postgres for the release manifest, immutable serving rows, append-only attempt/audit records and current pointer. A manifest includes release ID, metric/definition version (plus definition identifier or hash), source boundary, as_of, snapshot IDs, validation report reference and payload identity. Separate attempt lifecycle from immutable release content; rollback must not edit old data or disguise its age. Candidate identity is deterministic for the same pinned inputs and canonical payload. An exact retry is a no-op; different content is a different candidate and must be revalidated.
4. Publish a checked release in one DB transaction. Verify all required rows exist and the check report belongs to the exact manifest; update pointer and audit atomically. Use row lock or compare-and-swap with a monotonically increasing generation; reject a stale expected generation including after rollback (release ID alone is insufficient). Initialize exactly one pointer row. Concurrent same-generation attempts cannot both switch it. Rollback can only target a retained, previously published good release and increments generation. Repeating an already-applied request can return current state without duplicating audit or results. Prefer local CLI for write operations; no public publish or rollback endpoints.
5. Replay only the bounded batch with stable keys and deterministic upserts; show which source is replayed and check fresh candidate lineage. Persist first and second run outputs: identical expected business keys, cardinality and KPI. The second run must not create another publish or serving-row copy of the same release. Keep the existing CDC pipeline behavior unchanged outside this demo.

## C. Shared consumption

Add a read-only FastAPI route, e.g. GET /analytics/release-guard/net-revenue?date=2026-12-11&currency=USD, following existing conventions. Read pointer, manifest, combined serving row and latest relevant attempt status consistently in one statement or read snapshot; report release_id, formula_version, as_of, currency, net_revenue_minor, and freshness state/reason. Before first release return an explicit no-release response. A latest rejected attempt for a newer candidate leaves the last-known-good release unchanged and visibly flags fallback. After rollback show that the older release was chosen and retain its original as_of. Missing data isn't zero; use explicit error/no-data states. Preserve existing analytics routes.

Expose one small dashboard card that fetches this endpoint (fallback: plain local FastAPI-served HTML, not a static screenshot). Expose real MCP tool get_net_revenue(date,currency), using a local MCP transport supported by the chosen dependency and calling the same endpoint; no separate calculation, agent token, or dependency on a live LLM. Verify with an MCP client/tool call, not just a direct Python function. Test actual browser rendering and fallback banner. Compare outputs pinned to the same state and input, not calls intentionally straddling a release change.

## D. Sprint work breakdown and checkpoints

- RG-01 (Days 1–2, 4h): repo map, baseline and disk, source boundary and fixture definitions, hand-calculated tests. Depends on none. Evidence AC-01/02.
- RG-02 (Days 3–4, 4h): migrations, immutable manifests and serving rows, attempt records, initial current pointer and no-release/safe read. Depends RG-01. AC-03 and part of AC-08.
- RG-03 (Days 5–6, 5h): real candidate input contract, independent reference, check reports and simulated failures. Depends RG-01/02. AC-04/05.
- RG-04 (Day 7, 2h): first happy publish and missing-refund fallback through Docker and actual API. Depends RG-02/03. First part of AC-06.
- RG-05 (Days 8–9, 5h): bounded replay twice, atomic publish/rollback, concurrency and retry checks. Depends RG-04. AC-06/07.
- RG-06 (Days 10–11, 4h): API output parity with dashboard and MCP, no synthetic result baked into consumers. Depends RG-04; use final replay/rollback proof from RG-05. AC-08.
- RG-07 (Day 12, 2h): run complete clean-stack integration, collect report and timings. Depends RG-05/06. AC-09.
- RG-08 (Days 13–14, 2–8h): rerun failures, fix regressions, write runbook/README and demo sequence, record a short demo if capture is available. Depends RG-07 for completion. AC-10. Provide exact demo capture instructions if recording is blocked; leave the capture explicitly pending. Document Airflow #77672 as merged upstream, not released; profile repo update is a separate owner action, not part of this checkout.

At end of day 7, if the guard isn't proven on the real path, prioritize that over visuals. If short on time, use plain HTML and one MCP tool, no additional charts/services; don't remove any correctness gates. Day 14 is buffer and proof, not new scope.

## E. Acceptance matrix (mandatory, trace evidence in tracker)

| ID | Pass condition |
|---|---|
| AC-01 | Repo HEAD, existing entry points and exact baseline commands recorded; actual local Docker baseline checked. Static-only when Docker is unavailable must be marked blocked for real-stack proof. |
| AC-02 | Versioned 10-row fixture, independent 340/350/370 assertions, exact money and no cross-currency sum. |
| AC-03 | No release before publish; unapproved candidate invisible afterwards. Reads linked to just one consistent active release. |
| AC-04 | Real local pinned Iceberg input and same-boundary Postgres reference recorded; inability to establish completeness or unknown schema fails closed. |
| AC-05 | Missing F1, conflicting duplicate and incompatible schema each reject with cause; equal totals with different keys reject. Active release unchanged. |
| AC-06 | Baseline 340 → block 370 and still serve 340/fallback → replay twice, each correct at 350 and no duplicate release/rows → publish 350 → rollback 340 with original timestamp. |
| AC-07 | Race with same expected generation permits exactly one pointer switch; old request after rollback can't overwrite; rollback rejects a never-published candidate; retries are non-duplicating. |
| AC-08 | Actual API, browser card and MCP transport agree on KPI, release ID, version/as_of and fallback/rollback states at stable checkpoints. Existing endpoints still pass smoke. |
| AC-09 | Documented one-command demo against an isolated local Compose project on the real path; fresh project run passes, fails nonzero on a failed assertion, writes machine-readable checks and timings (detect, replay-to-publish, rollback-to-serve). Include command and artifacts; no invented SLA. |
| AC-10 | README architecture and known limits, runbook for failed checks/replay/rollback, demo script/storyboard and recording or explicit recording blocker. Report actual results and residual risk. |

Definition of release-ready: AC-01 through AC-10 all pass for the specified evidence, original smoke still passes, tracker accurately records every command/result. No external publish or Git push is implied.
