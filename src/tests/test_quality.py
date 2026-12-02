from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from common.quality import run_checkpoint

pytest.importorskip("great_expectations.data_context")
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "values,success",
    [
        ([("one", "paid", 20)], True),
        ([("one", "paid", -1)], False),
        ([("one", "paid", 20), ("one", "paid", 20)], False),
        ([("one", "invalid", 20)], False),
        ([], False),
    ],
)
def test_real_gx_checkpoint_rejects_bad_source_data(
    tmp_path: Path, values: list, success: bool
) -> None:
    database = tmp_path / "quality.db"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE orders (order_id TEXT, order_status TEXT, order_total NUMERIC)")
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?)", values)
    config = json.loads(
        (ROOT / "great_expectations/checkpoints/commerce_critical_checkpoint.json").read_text()
    )
    config["tables"] = [config["tables"][0]]
    config["tables"][0]["schema"] = "main"
    manifest = tmp_path / "checkpoint.json"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    report = tmp_path / "report.json"
    assert run_checkpoint(f"sqlite:///{database.as_posix()}", manifest, report) is success
    payload = json.loads(report.read_text())
    assert payload["success"] is success
    validation = payload["validation_results"][0]
    assert validation["dataset"] == "main.orders"
    assert validation["success"] is success
    assert (validation["statistics"]["unsuccessful_expectations"] == 0) is success
