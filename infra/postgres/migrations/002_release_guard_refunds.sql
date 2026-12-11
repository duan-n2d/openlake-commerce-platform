CREATE TABLE IF NOT EXISTS commerce.release_guard_refunds (
    refund_id UUID PRIMARY KEY,
    order_id UUID NOT NULL REFERENCES commerce.orders(order_id),
    refund_status TEXT NOT NULL CHECK (refund_status IN ('completed', 'pending')),
    amount NUMERIC(12, 2) NOT NULL CHECK (amount >= 0),
    currency TEXT NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    refunded_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE commerce.release_guard_refunds REPLICA IDENTITY FULL;
GRANT SELECT ON commerce.release_guard_refunds TO debezium;

INSERT INTO release_guard.schema_migrations (version) VALUES (2)
ON CONFLICT (version) DO NOTHING;
