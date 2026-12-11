from __future__ import annotations

import importlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from release_guard.fixture import load
from release_guard.provenance import boundary_hash, canonical_reference, frozen_reference
from release_guard.store import digest


def probe_evidence() -> tuple[dict, dict]:
    reference, _ = load()
    frozen = canonical_reference(reference)
    evidence = {
        "source_txid": 787,
        "postgres_snapshot": "788:788:",
        "as_of": "2026-12-11T04:58:44+00:00",
        "reference": frozen,
        "reference_hash": digest(frozen),
    }
    evidence["boundary_hash"] = boundary_hash(evidence, frozen)
    return evidence, reference


def test_frozen_reference_matches_unchanged_source_regardless_of_row_order() -> None:
    evidence, reference = probe_evidence()
    live = deepcopy(reference)
    live["orders"].reverse()
    assert frozen_reference(evidence, live) == (canonical_reference(reference), evidence["reference_hash"])


def test_changed_source_after_probe_fails_before_publish() -> None:
    evidence, reference = probe_evidence()
    changed = deepcopy(reference)
    changed["refunds"][0]["amount_minor"] += 100
    with pytest.raises(ValueError, match="source fixture rows changed after probe"):
        frozen_reference(evidence, changed)


def test_tampered_reference_or_boundary_fails() -> None:
    evidence, reference = probe_evidence()
    changed_reference = deepcopy(evidence)
    changed_reference["reference"]["refunds"][0]["amount_minor"] += 100
    with pytest.raises(ValueError, match="reference hash"):
        frozen_reference(changed_reference, reference)
    changed_boundary = deepcopy(evidence)
    changed_boundary["as_of"] = "2026-12-11T05:00:00+00:00"
    with pytest.raises(ValueError, match="boundary hash"):
        frozen_reference(changed_boundary, reference)


def test_old_probe_artifact_fails_closed() -> None:
    evidence, reference = probe_evidence()
    del evidence["reference"]
    with pytest.raises(ValueError, match="rerun probe"):
        frozen_reference(evidence, reference)


def test_publish_entry_point_rejects_source_drift_before_iceberg(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    cli = importlib.import_module("release_guard_cli")
    evidence, reference = probe_evidence()
    evidence.update({"order_snapshot_id": 11, "refund_snapshot_id": 22})
    evidence_path = tmp_path / "probe.json"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    changed = deepcopy(reference)
    changed["orders"][0]["amount_minor"] += 100
    monkeypatch.setattr(cli, "PlatformSettings", lambda: object())
    monkeypatch.setattr(cli, "read_reference", lambda *_args: (changed, "999:999:", "later"))
    monkeypatch.setattr(cli, "AnalyticsRepository", lambda *_args: pytest.fail("Iceberg should not be read"))
    with pytest.raises(ValueError, match="source fixture rows changed after probe"):
        cli.candidate_inputs(evidence_path, "v2")
