CREATE SCHEMA IF NOT EXISTS release_guard;

CREATE TABLE IF NOT EXISTS release_guard.schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS release_guard.validation_reports (
    report_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL,
    passed BOOLEAN NOT NULL,
    checks JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS release_guard.manifests (
    release_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL UNIQUE,
    metric_name TEXT NOT NULL CHECK (metric_name = 'net_revenue'),
    formula_version TEXT NOT NULL CHECK (formula_version IN ('v1', 'v2')),
    definition_hash TEXT NOT NULL,
    source_boundary TEXT NOT NULL,
    as_of TIMESTAMPTZ NOT NULL,
    order_snapshot_id TEXT NOT NULL,
    refund_snapshot_id TEXT NOT NULL,
    validation_report_id TEXT NOT NULL REFERENCES release_guard.validation_reports(report_id),
    payload_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS release_guard.serving_rows (
    release_id TEXT NOT NULL REFERENCES release_guard.manifests(release_id),
    report_date DATE NOT NULL,
    currency TEXT NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    net_revenue_minor BIGINT NOT NULL,
    PRIMARY KEY (release_id, report_date, currency)
);

CREATE TABLE IF NOT EXISTS release_guard.attempt_events (
    event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    report_date DATE NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('STARTED', 'REJECTED', 'VALIDATED', 'PUBLISHED')),
    report_id TEXT REFERENCES release_guard.validation_reports(report_id),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS attempt_events_scope_latest
    ON release_guard.attempt_events (report_date, currency, event_id DESC);

CREATE TABLE IF NOT EXISTS release_guard.current_pointer (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    release_id TEXT REFERENCES release_guard.manifests(release_id),
    generation BIGINT NOT NULL DEFAULT 0 CHECK (generation >= 0),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_published_at TIMESTAMPTZ
);
INSERT INTO release_guard.current_pointer (singleton)
VALUES (TRUE) ON CONFLICT (singleton) DO NOTHING;

CREATE TABLE IF NOT EXISTS release_guard.pointer_audit (
    audit_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    action TEXT NOT NULL CHECK (action IN ('PUBLISH', 'ROLLBACK')),
    from_release_id TEXT,
    to_release_id TEXT NOT NULL REFERENCES release_guard.manifests(release_id),
    from_generation BIGINT NOT NULL,
    to_generation BIGINT NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION release_guard.prevent_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END;
$$;

DO $$
DECLARE table_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['validation_reports', 'manifests', 'serving_rows', 'attempt_events', 'pointer_audit']
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_trigger
            WHERE tgrelid = format('release_guard.%I', table_name)::regclass
              AND tgname = 'release_guard_immutable'
        ) THEN
            EXECUTE format(
                'CREATE TRIGGER release_guard_immutable BEFORE UPDATE OR DELETE ON release_guard.%I FOR EACH ROW EXECUTE FUNCTION release_guard.prevent_mutation()',
                table_name
            );
        END IF;
    END LOOP;
END;
$$;

INSERT INTO release_guard.schema_migrations (version) VALUES (1)
ON CONFLICT (version) DO NOTHING;
