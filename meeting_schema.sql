CREATE TABLE IF NOT EXISTS meeting_records (
    meeting_id text PRIMARY KEY,
    occurred_at timestamptz NOT NULL,
    delivery_team text NOT NULL,
    project text NOT NULL,
    sa_name text NOT NULL,
    meeting_type text NOT NULL,
    title text NOT NULL,
    duration_minutes integer NOT NULL CHECK (duration_minutes > 0),
    quality_score numeric(3,1) NOT NULL CHECK (quality_score BETWEEN 1 AND 5),
    risk_score numeric(3,1) NOT NULL CHECK (risk_score BETWEEN 0 AND 5),
    cmmi_score numeric(3,1) NOT NULL CHECK (cmmi_score BETWEEN 1 AND 5),
    action_item_count integer NOT NULL DEFAULT 0,
    source_kind text NOT NULL CHECK (source_kind IN ('simulated_from_review_ledger')),
    source_template_title text NOT NULL,
    source_file text NOT NULL,
    simulation_note text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS meeting_records_reporting_idx ON meeting_records (occurred_at, delivery_team, project, meeting_type);

CREATE TABLE IF NOT EXISTS meeting_metric_eav (
    time_grain text NOT NULL CHECK (time_grain IN ('month', 'quarter', 'year')),
    period_start date NOT NULL,
    period_label text NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('all', 'team', 'project')),
    dimension_value text NOT NULL,
    metric_key text NOT NULL CHECK (metric_key IN ('meeting_count', 'meeting_hours', 'avg_quality_score', 'avg_cmmi_score', 'avg_risk_score', 'action_item_count', 'compliance_rate')),
    metric_value numeric NOT NULL,
    refreshed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (time_grain, period_start, period_label, dimension_type, dimension_value, metric_key)
);
CREATE INDEX IF NOT EXISTS meeting_metric_eav_query_idx ON meeting_metric_eav (time_grain, dimension_type, dimension_value, period_start);

CREATE TABLE IF NOT EXISTS meeting_cmmi_assessment_snapshots (
    id bigserial PRIMARY KEY,
    time_grain text NOT NULL CHECK (time_grain IN ('month', 'quarter', 'year')),
    period_start date NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('team', 'project')),
    model_name text NOT NULL,
    assessment text NOT NULL,
    status text NOT NULL,
    request_id text,
    source_metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS meeting_cmmi_assessment_lookup_idx
    ON meeting_cmmi_assessment_snapshots (time_grain, period_start, dimension_type, created_at DESC);

CREATE TABLE IF NOT EXISTS meeting_cmmi_assessment_jobs (
    job_id text PRIMARY KEY,
    time_grain text NOT NULL CHECK (time_grain IN ('month', 'quarter', 'year')),
    period_start date NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('team', 'project')),
    status text NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    phase text NOT NULL,
    message text NOT NULL,
    request_id text,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz
);
CREATE INDEX IF NOT EXISTS meeting_cmmi_assessment_jobs_lookup_idx
    ON meeting_cmmi_assessment_jobs (status, created_at);

CREATE TABLE IF NOT EXISTS meeting_cmmi_assessment_batches (
    batch_id text PRIMARY KEY,
    time_grain text NOT NULL CHECK (time_grain IN ('month', 'quarter', 'year')),
    dimension_type text NOT NULL CHECK (dimension_type IN ('team', 'project', 'organization')),
    total_count integer NOT NULL DEFAULT 0,
    completed_count integer NOT NULL DEFAULT 0,
    failed_count integer NOT NULL DEFAULT 0,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    message text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);
ALTER TABLE meeting_cmmi_assessment_jobs ADD COLUMN IF NOT EXISTS batch_id text REFERENCES meeting_cmmi_assessment_batches(batch_id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS meeting_cmmi_assessment_jobs_batch_idx ON meeting_cmmi_assessment_jobs (batch_id, created_at);

-- Existing installations created the first CMMI module before organization-level
-- assessment was introduced. Keep the migration idempotent while widening scope.
ALTER TABLE meeting_cmmi_assessment_snapshots
    DROP CONSTRAINT IF EXISTS meeting_cmmi_assessment_snapshots_dimension_type_check;
ALTER TABLE meeting_cmmi_assessment_snapshots
    ADD CONSTRAINT meeting_cmmi_assessment_snapshots_dimension_type_check
    CHECK (dimension_type IN ('team', 'project', 'organization'));
ALTER TABLE meeting_cmmi_assessment_jobs
    DROP CONSTRAINT IF EXISTS meeting_cmmi_assessment_jobs_dimension_type_check;
ALTER TABLE meeting_cmmi_assessment_jobs
    ADD CONSTRAINT meeting_cmmi_assessment_jobs_dimension_type_check
    CHECK (dimension_type IN ('team', 'project', 'organization'));
ALTER TABLE meeting_records
    DROP CONSTRAINT IF EXISTS meeting_records_risk_score_check;
ALTER TABLE meeting_records
    ADD CONSTRAINT meeting_records_risk_score_check CHECK (risk_score BETWEEN 0 AND 5);

-- User-supplied evidence is retained separately from the simulated meeting ledger.
-- This keeps the CMMI screening auditable and lets snapshots record exactly what was available.
CREATE TABLE IF NOT EXISTS cmmi_evidence_uploads (
    upload_id text PRIMARY KEY,
    evidence_type text NOT NULL CHECK (evidence_type IN ('communication', 'deliverable')),
    source_filename text NOT NULL,
    row_count integer NOT NULL CHECK (row_count >= 0),
    columns jsonb NOT NULL DEFAULT '[]'::jsonb,
    uploaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cmmi_communication_evidence (
    id bigserial PRIMARY KEY,
    upload_id text NOT NULL REFERENCES cmmi_evidence_uploads(upload_id) ON DELETE RESTRICT,
    evidence_date date NOT NULL,
    organization text,
    delivery_team text,
    project text,
    architect text,
    communication_type text,
    stakeholder text,
    topic text,
    decision_or_action text,
    action_status text,
    risk_level text,
    evidence_link text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cmmi_communication_evidence_lookup_idx
    ON cmmi_communication_evidence (evidence_date, delivery_team, project, architect);

CREATE TABLE IF NOT EXISTS cmmi_deliverable_evidence (
    id bigserial PRIMARY KEY,
    upload_id text NOT NULL REFERENCES cmmi_evidence_uploads(upload_id) ON DELETE RESTRICT,
    evidence_date date NOT NULL,
    organization text,
    delivery_team text,
    project text,
    architect text,
    artifact_type text,
    artifact_name text,
    version text,
    owner_name text,
    review_status text,
    completeness_score numeric(5,2),
    traceability_score numeric(5,2),
    evidence_link text,
    source_date_known boolean NOT NULL DEFAULT true,
    temporal_note text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (completeness_score IS NULL OR completeness_score BETWEEN 0 AND 5),
    CHECK (traceability_score IS NULL OR traceability_score BETWEEN 0 AND 5)
);
CREATE INDEX IF NOT EXISTS cmmi_deliverable_evidence_lookup_idx
    ON cmmi_deliverable_evidence (evidence_date, delivery_team, project, architect);
ALTER TABLE cmmi_deliverable_evidence
    ADD COLUMN IF NOT EXISTS source_date_known boolean NOT NULL DEFAULT true;
ALTER TABLE cmmi_deliverable_evidence
    ADD COLUMN IF NOT EXISTS temporal_note text;

-- Unified, auditable knowledge graph. vector_json is a local lexical vector so
-- retrieval remains available without a proprietary embedding service.
CREATE TABLE IF NOT EXISTS knowledge_documents (
    knowledge_id text PRIMARY KEY,
    source_type text NOT NULL CHECK (source_type IN ('cmmi3_professional','knowledge_asset','communication','delivery_efficiency','user_url','user_file','user_text','user_voice')),
    title text NOT NULL,
    content text NOT NULL,
    source_ref text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    vector_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS knowledge_documents_source_idx ON knowledge_documents (source_type, updated_at DESC);
CREATE TABLE IF NOT EXISTS knowledge_graph_edges (
    edge_id bigserial PRIMARY KEY,
    from_knowledge_id text NOT NULL REFERENCES knowledge_documents(knowledge_id) ON DELETE CASCADE,
    to_label text NOT NULL,
    relation_type text NOT NULL,
    weight numeric(5,2) NOT NULL DEFAULT 1,
    UNIQUE (from_knowledge_id, to_label, relation_type)
);

-- Workforce identities are simulated and replaceable by an approved HR/account
-- feed. Their monthly team allocations are coupled to delivery team/month
-- workload in metric_eav, so they can be analysed alongside efficiency facts.
CREATE TABLE IF NOT EXISTS workforce_people (
    employee_id text PRIMARY KEY,
    display_name text NOT NULL,
    role_name text NOT NULL,
    employment_start date NOT NULL,
    employment_end date,
    source_kind text NOT NULL DEFAULT 'simulated'
);
CREATE TABLE IF NOT EXISTS workforce_accounts (
    account_id text PRIMARY KEY,
    employee_id text NOT NULL REFERENCES workforce_people(employee_id) ON DELETE CASCADE,
    account_name text NOT NULL,
    account_type text NOT NULL,
    account_status text NOT NULL CHECK (account_status IN ('active','disabled','pending_review')),
    created_at date NOT NULL,
    deactivated_at date,
    source_kind text NOT NULL DEFAULT 'simulated'
);
CREATE INDEX IF NOT EXISTS workforce_accounts_employee_idx ON workforce_accounts (employee_id, account_status);
CREATE TABLE IF NOT EXISTS workforce_assignments (
    employee_id text NOT NULL REFERENCES workforce_people(employee_id) ON DELETE CASCADE,
    effective_month date NOT NULL,
    delivery_team text NOT NULL,
    project text,
    employment_status text NOT NULL CHECK (employment_status IN ('active','left')),
    change_type text NOT NULL CHECK (change_type IN ('stable','hire','transfer_in','transfer_out','leave')),
    fte numeric(3,2) NOT NULL DEFAULT 1 CHECK (fte > 0 AND fte <= 1),
    PRIMARY KEY (employee_id, effective_month)
);
CREATE INDEX IF NOT EXISTS workforce_assignments_period_idx ON workforce_assignments (effective_month, delivery_team);

-- Auditable user imports.  A batch is immutable evidence of one upload while
-- the per-field log makes individual corrections traceable afterwards.
CREATE TABLE IF NOT EXISTS workforce_import_batches (
    batch_id text PRIMARY KEY,
    source_filename text NOT NULL,
    row_count integer NOT NULL CHECK (row_count >= 0),
    inserted_count integer NOT NULL DEFAULT 0,
    updated_count integer NOT NULL DEFAULT 0,
    skipped_count integer NOT NULL DEFAULT 0,
    source_kind text NOT NULL DEFAULT 'user_upload',
    note text,
    uploaded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS workforce_import_batches_history_idx ON workforce_import_batches (uploaded_at DESC);
CREATE TABLE IF NOT EXISTS workforce_update_logs (
    log_id bigserial PRIMARY KEY,
    batch_id text NOT NULL REFERENCES workforce_import_batches(batch_id) ON DELETE RESTRICT,
    employee_id text NOT NULL,
    entity_type text NOT NULL CHECK (entity_type IN ('person','assignment','account')),
    action_type text NOT NULL CHECK (action_type IN ('created','updated','disabled')),
    field_name text,
    before_value text,
    after_value text,
    effective_month date,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS workforce_update_logs_history_idx ON workforce_update_logs (batch_id, employee_id, created_at DESC);

INSERT INTO workforce_import_batches (batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note,uploaded_at)
SELECT 'workforce_simulated_change_history_202604','模拟人员调整台账.xlsx',6,1,5,0,'simulation','用于展示人员、组织和账户的更新留痕。','2026-04-08 09:30:00+08'
WHERE NOT EXISTS (SELECT 1 FROM workforce_import_batches WHERE batch_id='workforce_simulated_change_history_202604');
INSERT INTO workforce_update_logs (batch_id,employee_id,entity_type,action_type,field_name,before_value,after_value,effective_month,created_at)
SELECT 'workforce_simulated_change_history_202604','EMP0001','assignment','updated','交付团队','B端中后台 - 售后（DTCC）','B端中后台 - NewbieLTO&OTD','2026-04-01','2026-04-08 09:30:00+08'
WHERE EXISTS (SELECT 1 FROM workforce_import_batches WHERE batch_id='workforce_simulated_change_history_202604')
  AND NOT EXISTS (SELECT 1 FROM workforce_update_logs WHERE batch_id='workforce_simulated_change_history_202604');

CREATE OR REPLACE FUNCTION refresh_meeting_metric_eav() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  TRUNCATE meeting_metric_eav;
  INSERT INTO meeting_metric_eav (time_grain, period_start, period_label, dimension_type, dimension_value, metric_key, metric_value)
  WITH periodized AS (
    SELECT 'month'::text AS time_grain, date_trunc('month', occurred_at)::date AS period_start, to_char(occurred_at, 'YYYY-MM') AS period_label, * FROM meeting_records
    UNION ALL SELECT 'quarter', date_trunc('quarter', occurred_at)::date, to_char(occurred_at, 'YYYY') || '-Q' || extract(quarter FROM occurred_at), * FROM meeting_records
    UNION ALL SELECT 'year', date_trunc('year', occurred_at)::date, to_char(occurred_at, 'YYYY'), * FROM meeting_records
  ), aggregates AS (
    SELECT p.time_grain, p.period_start, p.period_label, d.dimension_type, d.dimension_value,
      count(*)::numeric AS meeting_count,
      round(sum(p.duration_minutes)::numeric / 60, 2) AS meeting_hours,
      round(avg(p.quality_score), 2) AS avg_quality_score,
      round(avg(p.cmmi_score), 2) AS avg_cmmi_score,
      round(avg(p.risk_score), 2) AS avg_risk_score,
      sum(p.action_item_count)::numeric AS action_item_count,
      round(100 * avg(CASE WHEN p.cmmi_score >= 4 THEN 1 ELSE 0 END), 2) AS compliance_rate
    FROM periodized p CROSS JOIN LATERAL (VALUES
      ('all'::text, '全部'::text), ('team'::text, p.delivery_team), ('project'::text, p.project)
    ) AS d(dimension_type, dimension_value)
    GROUP BY 1,2,3,4,5
  )
  SELECT time_grain, period_start, period_label, dimension_type, dimension_value, key, value
  FROM aggregates CROSS JOIN LATERAL (VALUES
    ('meeting_count', meeting_count), ('meeting_hours', meeting_hours), ('avg_quality_score', avg_quality_score),
    ('avg_cmmi_score', avg_cmmi_score), ('avg_risk_score', avg_risk_score), ('action_item_count', action_item_count), ('compliance_rate', compliance_rate)
  ) AS metric(key, value);
END $$;
