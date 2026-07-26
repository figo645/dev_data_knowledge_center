-- Run this file while connected to the postgres maintenance database:
--   psql -d postgres -f database/00_create_database.sql
-- It is safe to execute repeatedly.
SELECT format('CREATE DATABASE %I', 'jira_delivery_metrics')
WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = 'jira_delivery_metrics'
)\gexec

