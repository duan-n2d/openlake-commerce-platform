USE silver;

CREATE TEMPORARY TABLE kafka_customers (
    customer_id STRING,
    email STRING,
    first_name STRING,
    last_name STRING,
    phone STRING,
    loyalty_tier STRING,
    marketing_opt_in BOOLEAN,
    city STRING,
    state STRING,
    country STRING,
    created_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (customer_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.customers',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-customers',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.customers (
    customer_id STRING,
    email STRING,
    first_name STRING,
    last_name STRING,
    phone STRING,
    loyalty_tier STRING,
    marketing_opt_in BOOLEAN,
    city STRING,
    state STRING,
    country STRING,
    created_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (customer_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.customers
SELECT customer_id, email, first_name, last_name, phone, loyalty_tier, marketing_opt_in, city, state, country, created_at, updated_at, record_updated_at
FROM kafka_customers;

CREATE TEMPORARY TABLE kafka_products (
    product_id STRING,
    sku STRING,
    product_name STRING,
    category STRING,
    brand STRING,
    unit_price DECIMAL(12, 2),
    active BOOLEAN,
    created_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (product_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.products',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-products',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.products (
    product_id STRING,
    sku STRING,
    product_name STRING,
    category STRING,
    brand STRING,
    unit_price DECIMAL(12, 2),
    active BOOLEAN,
    created_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (product_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.products
SELECT product_id, sku, product_name, category, brand, unit_price, active, created_at, updated_at, record_updated_at
FROM kafka_products;

CREATE TEMPORARY TABLE kafka_inventory (
    inventory_id STRING,
    product_id STRING,
    warehouse_code STRING,
    quantity_on_hand INT,
    reorder_threshold INT,
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (inventory_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.inventory',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-inventory',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.inventory (
    inventory_id STRING,
    product_id STRING,
    warehouse_code STRING,
    quantity_on_hand INT,
    reorder_threshold INT,
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (inventory_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.inventory
SELECT inventory_id, product_id, warehouse_code, quantity_on_hand, reorder_threshold, updated_at, record_updated_at
FROM kafka_inventory;

CREATE TEMPORARY TABLE kafka_marketing_campaigns (
    campaign_id STRING,
    campaign_code STRING,
    campaign_name STRING,
    channel STRING,
    start_date BIGINT,
    end_date BIGINT,
    budget_amount DECIMAL(12, 2),
    created_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (campaign_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.marketing_campaigns',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-marketing_campaigns',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.marketing_campaigns (
    campaign_id STRING,
    campaign_code STRING,
    campaign_name STRING,
    channel STRING,
    start_date DATE,
    end_date DATE,
    budget_amount DECIMAL(12, 2),
    created_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (campaign_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.marketing_campaigns
SELECT campaign_id, campaign_code, campaign_name, channel, CAST(TIMESTAMPADD(DAY, CAST(start_date AS INT), DATE '1970-01-01') AS DATE) AS start_date, CAST(TIMESTAMPADD(DAY, CAST(end_date AS INT), DATE '1970-01-01') AS DATE) AS end_date, budget_amount, created_at, record_updated_at
FROM kafka_marketing_campaigns;

CREATE TEMPORARY TABLE kafka_orders (
    order_id STRING,
    customer_id STRING,
    campaign_id STRING,
    order_status STRING,
    order_total DECIMAL(12, 2),
    currency STRING,
    ordered_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (order_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.orders',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-orders',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.orders (
    order_id STRING,
    customer_id STRING,
    campaign_id STRING,
    order_status STRING,
    order_total DECIMAL(12, 2),
    currency STRING,
    ordered_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (order_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.orders
SELECT order_id, customer_id, campaign_id, order_status, order_total, currency, ordered_at, updated_at, record_updated_at
FROM kafka_orders;

CREATE TEMPORARY TABLE kafka_order_items (
    item_id STRING,
    order_id STRING,
    product_id STRING,
    quantity INT,
    unit_price DECIMAL(12, 2),
    discount_amount DECIMAL(12, 2),
    line_total DECIMAL(12, 2),
    created_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (item_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.order_items',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-order_items',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.order_items (
    item_id STRING,
    order_id STRING,
    product_id STRING,
    quantity INT,
    unit_price DECIMAL(12, 2),
    discount_amount DECIMAL(12, 2),
    line_total DECIMAL(12, 2),
    created_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (item_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.order_items
SELECT item_id, order_id, product_id, quantity, unit_price, discount_amount, line_total, created_at, record_updated_at
FROM kafka_order_items;

CREATE TEMPORARY TABLE kafka_payments (
    payment_id STRING,
    order_id STRING,
    payment_method STRING,
    payment_status STRING,
    amount DECIMAL(12, 2),
    failure_reason STRING,
    processed_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (payment_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.payments',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-payments',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.payments (
    payment_id STRING,
    order_id STRING,
    payment_method STRING,
    payment_status STRING,
    amount DECIMAL(12, 2),
    failure_reason STRING,
    processed_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (payment_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.payments
SELECT payment_id, order_id, payment_method, payment_status, amount, failure_reason, processed_at, updated_at, record_updated_at
FROM kafka_payments;

CREATE TEMPORARY TABLE kafka_shipments (
    shipment_id STRING,
    order_id STRING,
    carrier STRING,
    tracking_number STRING,
    shipment_status STRING,
    shipped_at TIMESTAMP_LTZ(3),
    estimated_delivery_at TIMESTAMP_LTZ(3),
    delivered_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (shipment_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.shipments',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-shipments',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.shipments (
    shipment_id STRING,
    order_id STRING,
    carrier STRING,
    tracking_number STRING,
    shipment_status STRING,
    shipped_at TIMESTAMP_LTZ(3),
    estimated_delivery_at TIMESTAMP_LTZ(3),
    delivered_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (shipment_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.shipments
SELECT shipment_id, order_id, carrier, tracking_number, shipment_status, shipped_at, estimated_delivery_at, delivered_at, updated_at, record_updated_at
FROM kafka_shipments;

CREATE TEMPORARY TABLE kafka_clickstream_events (
    event_id STRING,
    session_id STRING,
    customer_id STRING,
    campaign_id STRING,
    product_id STRING,
    event_type STRING,
    page_url STRING,
    user_agent STRING,
    occurred_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.clickstream_events',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-clickstream_events',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.clickstream_events (
    event_id STRING,
    session_id STRING,
    customer_id STRING,
    campaign_id STRING,
    product_id STRING,
    event_type STRING,
    page_url STRING,
    user_agent STRING,
    occurred_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.clickstream_events
SELECT event_id, session_id, customer_id, campaign_id, product_id, event_type, page_url, user_agent, occurred_at, record_updated_at
FROM kafka_clickstream_events;

CREATE TEMPORARY TABLE kafka_support_tickets (
    ticket_id STRING,
    customer_id STRING,
    order_id STRING,
    channel STRING,
    priority STRING,
    ticket_status STRING,
    subject STRING,
    opened_at TIMESTAMP_LTZ(3),
    resolved_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL,
    PRIMARY KEY (ticket_id) NOT ENFORCED
) WITH (
    'connector' = 'kafka',
    'topic' = 'openlake_pg.public.support_tickets',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-silver-support_tickets',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'debezium-json',
    'debezium-json.timestamp-format.standard' = 'ISO-8601'
);

CREATE TABLE IF NOT EXISTS silver.support_tickets (
    ticket_id STRING,
    customer_id STRING,
    order_id STRING,
    channel STRING,
    priority STRING,
    ticket_status STRING,
    subject STRING,
    opened_at TIMESTAMP_LTZ(3),
    resolved_at TIMESTAMP_LTZ(3),
    updated_at TIMESTAMP_LTZ(3),
    record_updated_at TIMESTAMP_LTZ(3),
    PRIMARY KEY (ticket_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO silver.support_tickets
SELECT ticket_id, customer_id, order_id, channel, priority, ticket_status, subject, opened_at, resolved_at, updated_at, record_updated_at
FROM kafka_support_tickets;

CREATE TEMPORARY TABLE kafka_raw (
    payload STRING,
    topic STRING METADATA VIRTUAL,
    kafka_partition INT METADATA FROM 'partition' VIRTUAL,
    kafka_offset BIGINT METADATA FROM 'offset' VIRTUAL,
    ingest_ts TIMESTAMP_LTZ(3) METADATA FROM 'timestamp' VIRTUAL
) WITH (
    'connector' = 'kafka',
    'topic-pattern' = 'openlake_pg[.]public[.](customers|products|inventory|marketing_campaigns|orders|order_items|payments|shipments|clickstream_events|support_tickets)',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.group.id' = 'openlake-bronze',
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'raw'
);

CREATE TABLE IF NOT EXISTS bronze.raw_cdc_events (
    event_id STRING, source_table STRING, op STRING, payload STRING,
    event_ts TIMESTAMP_LTZ(3), ingest_ts TIMESTAMP_LTZ(3),
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true');

INSERT INTO bronze.raw_cdc_events
SELECT CONCAT(topic, ':', CAST(kafka_partition AS STRING), ':', CAST(kafka_offset AS STRING)),
    REGEXP_EXTRACT(topic, 'openlake_pg[.]public[.](.*)', 1),
    JSON_VALUE(payload, '$.op'), payload,
    TO_TIMESTAMP_LTZ(CAST(JSON_VALUE(payload, '$.source.ts_ms') AS BIGINT), 3), ingest_ts
FROM kafka_raw WHERE payload IS NOT NULL;
