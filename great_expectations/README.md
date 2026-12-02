# Critical data quality

Install `pip install -e '.[quality]'` or use the Compose runner:

```bash
python scripts/pipeline.py quality
```

The runner uses Great Expectations **1.x Python APIs**, not the removed checkpoint CLI or V0 YAML configuration. `checkpoints/commerce_critical_checkpoint.json` is a project manifest consumed by `common.quality.run_checkpoint`; it is not a native GX export.

For each configured dataset it creates a SQL table asset, whole-table batch definition, expectation suite, and validation definition in an ephemeral context. A real GX Checkpoint validates orders, payments, and bronze CDC records. Table-specific expectations prevent a payment rule from being applied to the orders dataset. Empty critical tables fail validation.

The command exits with status 1 on validation failure and writes `uncommitted/critical.json`. Connection or configuration errors propagate with nonzero exit status. Reports are ignored by Git and collected by the integration workflow. The tests execute this path against a SQLite database and cover valid, negative, duplicate, invalid-status, and empty data. Trino checks run during full pipeline integration.
