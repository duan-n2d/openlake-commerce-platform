USE silver;

CREATE TEMPORARY TABLE kafka_release_guard_refunds (
    refund_id STRING,
    order_id STRING,
    refund_status STRING,
    amount DECIMAL(12, 2),
    currency STRING,
    refunded_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (refund_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.release_guard_refunds',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-release-guard-refunds',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.release_guard_refunds (
    refund_id STRING,
    order_id STRING,
    refund_status STRING,
    amount DECIMAL(12, 2),
    currency STRING,
    refunded_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (refund_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.release_guard_refunds
SELECT refund_id, order_id, refund_status, amount, currency, refunded_at, updated_at, record_updated_at
FROM kafka_release_guard_refunds;
