-- Flink owns tables, including Iceberg identifier fields and upsert properties.
-- Optional namespace setup after Polaris catalog bootstrap.
CREATE SCHEMA IF NOT EXISTS iceberg.bronze;
CREATE SCHEMA IF NOT EXISTS iceberg.silver;
CREATE SCHEMA IF NOT EXISTS iceberg.gold;
