# PostgreSQL Restore Assets

This directory is the versioned PostgreSQL restore contract for the Stella delivery-governance application.

Run the files in this order:

```bash
psql -d postgres -v ON_ERROR_STOP=1 -f database/00_create_database.sql
psql -d jira_delivery_metrics -v ON_ERROR_STOP=1 -f database/10_core_schema.sql
psql -d jira_delivery_metrics -v ON_ERROR_STOP=1 -f database/20_governance_schema.sql
psql -d jira_delivery_metrics -v ON_ERROR_STOP=1 -f database/snapshots/jira_delivery_metrics_data_20260727.sql
psql -d jira_delivery_metrics -v ON_ERROR_STOP=1 -f database/25_runtime_settings.sql
psql -d jira_delivery_metrics -v ON_ERROR_STOP=1 -f database/30_verify_schema.sql
```

`schema.sql` and `meeting_schema.sql` are the canonical DDL sources. They are intentionally kept at the repository root because the application restoration and loader scripts already refer to those files. The numbered scripts provide a stable installation sequence.

The SQL snapshot is generated with `pg_dump --data-only --no-owner --no-privileges --exclude-table=metric_settings`. Runtime settings are stored as idempotent upserts in `25_runtime_settings.sql`, preventing a primary-key collision with the default setting seeds in `schema.sql`. Together they contain real imported operational, meeting, workforce, Jira, CMMI, and knowledge data. They may contain personal or operationally sensitive content, so they must only be versioned in the approved private repository and must not be pushed to a public remote.

To refresh the snapshot after an approved database update:

```bash
pg_dump "postgresql:///jira_delivery_metrics?host=/tmp&port=5432" \
  --data-only --no-owner --no-privileges --exclude-table=metric_settings \
  --file database/snapshots/jira_delivery_metrics_data_YYYYMMDD.sql
```
