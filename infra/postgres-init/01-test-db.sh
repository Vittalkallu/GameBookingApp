#!/bin/sh
# Runs once, on first start of an empty data volume: creates the test database.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
  SELECT 'CREATE DATABASE ${TEST_POSTGRES_DB}'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${TEST_POSTGRES_DB}')\gexec
EOSQL
