CREATE TABLE IF NOT EXISTS gold.realtime_order_metrics (
    metric_minute TIMESTAMP(3), order_count BIGINT,
    gross_revenue DECIMAL(18, 2), captured_revenue DECIMAL(18, 2),
    failed_payment_count BIGINT, payment_success_rate DOUBLE,
    PRIMARY KEY (metric_minute) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

CREATE TEMPORARY VIEW payment_by_order AS
SELECT order_id,
    SUM(CASE WHEN payment_status = 'captured' THEN amount ELSE CAST(0 AS DECIMAL(12, 2)) END) AS captured_revenue,
    SUM(CASE WHEN payment_status = 'captured' THEN CAST(1 AS BIGINT) ELSE CAST(0 AS BIGINT) END) AS captures,
    SUM(CASE WHEN payment_status = 'failed' THEN CAST(1 AS BIGINT) ELSE CAST(0 AS BIGINT) END) AS failures,
    COUNT(*) AS attempts
FROM kafka_payments GROUP BY order_id;

INSERT INTO gold.realtime_order_metrics
SELECT FLOOR(CAST(o.ordered_at AS TIMESTAMP(3)) TO MINUTE) AS metric_minute,
    COUNT(*) AS order_count,
    CAST(SUM(o.order_total) AS DECIMAL(18, 2)) AS gross_revenue,
    CAST(SUM(COALESCE(p.captured_revenue, 0)) AS DECIMAL(18, 2)) AS captured_revenue,
    SUM(COALESCE(p.failures, CAST(0 AS BIGINT))) AS failed_payment_count,
    CAST(SUM(COALESCE(p.captures, 0)) AS DOUBLE) / NULLIF(SUM(p.attempts), 0) AS payment_success_rate
FROM kafka_orders o LEFT JOIN payment_by_order p ON o.order_id = p.order_id
GROUP BY FLOOR(CAST(o.ordered_at AS TIMESTAMP(3)) TO MINUTE);

CREATE TABLE IF NOT EXISTS gold.inventory_risk_alerts (
    alert_id STRING, product_id STRING, sku STRING, warehouse_code STRING,
    quantity_on_hand INT, reorder_threshold INT, risk_level STRING,
    alert_ts TIMESTAMP_LTZ(3), PRIMARY KEY (alert_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO gold.inventory_risk_alerts
SELECT CONCAT(i.product_id, '-', i.warehouse_code), i.product_id, p.sku, i.warehouse_code,
    i.quantity_on_hand, i.reorder_threshold,
    CASE WHEN i.quantity_on_hand = 0 THEN 'critical'
        WHEN i.quantity_on_hand <= i.reorder_threshold THEN 'reorder' ELSE 'watch' END,
    i.updated_at
FROM kafka_inventory i LEFT JOIN kafka_products p ON i.product_id = p.product_id
WHERE i.quantity_on_hand <= i.reorder_threshold * 2;

CREATE TABLE IF NOT EXISTS gold.campaign_conversion_events (
    metric_minute TIMESTAMP(3), campaign_id STRING,
    sessions BIGINT, conversions BIGINT, conversion_rate DOUBLE,
    PRIMARY KEY (metric_minute, campaign_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO gold.campaign_conversion_events
SELECT FLOOR(CAST(occurred_at AS TIMESTAMP(3)) TO MINUTE), campaign_id,
    COUNT(DISTINCT session_id),
    COUNT(DISTINCT CASE WHEN event_type = 'purchase' THEN session_id END),
    CAST(COUNT(DISTINCT CASE WHEN event_type = 'purchase' THEN session_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT session_id), 0)
FROM kafka_clickstream_events WHERE campaign_id IS NOT NULL
GROUP BY FLOOR(CAST(occurred_at AS TIMESTAMP(3)) TO MINUTE), campaign_id;

CREATE TABLE IF NOT EXISTS gold.customer_activity_sessions (
    session_id STRING, customer_id STRING, campaign_id STRING,
    session_start TIMESTAMP_LTZ(3), session_end TIMESTAMP_LTZ(3),
    event_count BIGINT, purchase_count BIGINT,
    PRIMARY KEY (session_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO gold.customer_activity_sessions
SELECT session_id, MAX(customer_id), MAX(campaign_id), MIN(occurred_at), MAX(occurred_at), COUNT(*),
    SUM(CASE WHEN event_type = 'purchase' THEN CAST(1 AS BIGINT) ELSE CAST(0 AS BIGINT) END)
FROM kafka_clickstream_events GROUP BY session_id;
