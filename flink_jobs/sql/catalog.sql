CREATE CATALOG openlake WITH (
    'type' = 'iceberg',
    'catalog-type' = 'rest',
    'uri' = '${POLARIS_URI}',
    'credential' = '${POLARIS_CLIENT_ID}:${POLARIS_CLIENT_SECRET}',
    'scope' = 'PRINCIPAL_ROLE:ALL',
    'header.Polaris-Realm' = '${POLARIS_REALM}',
    'oauth2-server-uri' = '${POLARIS_URI}/v1/oauth/tokens',
    'warehouse' = 'commerce',
    'io-impl' = 'org.apache.iceberg.aws.s3.S3FileIO',
    's3.endpoint' = '${MINIO_ENDPOINT}',
    's3.path-style-access' = 'true',
    's3.access-key-id' = '${MINIO_ROOT_USER}',
    's3.secret-access-key' = '${MINIO_ROOT_PASSWORD}',
    'client.region' = 'us-east-1'
);

USE CATALOG openlake;

CREATE DATABASE IF NOT EXISTS bronze;
CREATE DATABASE IF NOT EXISTS silver;
CREATE DATABASE IF NOT EXISTS gold;
