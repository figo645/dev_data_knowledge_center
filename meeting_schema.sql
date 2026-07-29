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
    source_kind text NOT NULL CHECK (source_kind IN ('simulated_from_review_ledger', 'cmmi_review_ledger')),
    source_template_title text NOT NULL,
    source_file text NOT NULL,
    simulation_note text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE meeting_records
    DROP CONSTRAINT IF EXISTS meeting_records_source_kind_check;
ALTER TABLE meeting_records
    ADD CONSTRAINT meeting_records_source_kind_check
    CHECK (source_kind IN ('simulated_from_review_ledger', 'cmmi_review_ledger'));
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

-- A stopped batch preserves its audit trail while preventing pending work from
-- generating or replacing additional assessment snapshots.
ALTER TABLE meeting_cmmi_assessment_batches
    DROP CONSTRAINT IF EXISTS meeting_cmmi_assessment_batches_status_check;
ALTER TABLE meeting_cmmi_assessment_batches
    ADD CONSTRAINT meeting_cmmi_assessment_batches_status_check
    CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled'));
ALTER TABLE meeting_cmmi_assessment_jobs
    DROP CONSTRAINT IF EXISTS meeting_cmmi_assessment_jobs_status_check;
ALTER TABLE meeting_cmmi_assessment_jobs
    ADD CONSTRAINT meeting_cmmi_assessment_jobs_status_check
    CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled'));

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
-- A project-combination is a separate organization-level assessment scope.
-- Persist it on jobs, batches and snapshots so a full-organization result is
-- never reused for a selected project collection.
ALTER TABLE meeting_cmmi_assessment_snapshots ADD COLUMN IF NOT EXISTS scope_projects jsonb NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE meeting_cmmi_assessment_jobs ADD COLUMN IF NOT EXISTS scope_projects jsonb NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE meeting_cmmi_assessment_batches ADD COLUMN IF NOT EXISTS scope_projects jsonb NOT NULL DEFAULT '[]'::jsonb;
CREATE INDEX IF NOT EXISTS meeting_cmmi_assessment_scope_idx
    ON meeting_cmmi_assessment_snapshots (time_grain, period_start, dimension_type, scope_projects, created_at DESC);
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
ALTER TABLE knowledge_graph_edges ADD COLUMN IF NOT EXISTS to_knowledge_id text REFERENCES knowledge_documents(knowledge_id) ON DELETE CASCADE;
ALTER TABLE knowledge_graph_edges ADD COLUMN IF NOT EXISTS method text NOT NULL DEFAULT 'system';
ALTER TABLE knowledge_graph_edges ADD COLUMN IF NOT EXISTS confidence numeric(4,2);
ALTER TABLE knowledge_graph_edges ADD COLUMN IF NOT EXISTS evidence text;
CREATE INDEX IF NOT EXISTS knowledge_graph_edges_target_idx ON knowledge_graph_edges (to_knowledge_id, method);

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

-- PMO candidate signals become durable governance work items. Source metrics stay
-- read-only; lifecycle, assignee and decisions are tracked separately.
CREATE TABLE IF NOT EXISTS governance_action_items (
    item_id text PRIMARY KEY,
    candidate_key text NOT NULL UNIQUE,
    source text NOT NULL,
    source_scope text NOT NULL,
    project text,
    delivery_team text,
    severity text NOT NULL CHECK (severity IN ('risk','attention')),
    title text NOT NULL,
    facts text NOT NULL,
    hypothesis text NOT NULL,
    next_step text NOT NULL,
    governance_status text NOT NULL DEFAULT 'triage' CHECK (governance_status IN ('triage','assigned','accepted','in_progress','pending_validation','closed','risk_accepted','rejected')),
    assignee_employee_id text REFERENCES workforce_people(employee_id) ON DELETE SET NULL,
    assigned_at timestamptz,
    accepted_at timestamptz,
    closed_at timestamptz,
    decision_note text,
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS governance_action_items_filter_idx
    ON governance_action_items (governance_status, project, delivery_team, assignee_employee_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS governance_action_history (
    history_id bigserial PRIMARY KEY,
    item_id text NOT NULL REFERENCES governance_action_items(item_id) ON DELETE CASCADE,
    action_code text NOT NULL,
    from_status text,
    to_status text NOT NULL,
    actor_name text NOT NULL DEFAULT 'PMO 界面操作',
    note text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS governance_action_history_item_idx ON governance_action_history (item_id, created_at DESC);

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

CREATE TABLE IF NOT EXISTS ops_tickets (
    ticket_id text PRIMARY KEY,
    endpoint text NOT NULL CHECK (endpoint IN ('B端','C端')),
    created_at timestamp NOT NULL,
    priority text,
    status text,
    resolution_group text,
    assignee text,
    category_1 text,
    category_2 text,
    category_3 text,
    category_4 text,
    ticket_type text,
    source_channel text,
    summary text,
    detail text,
    overdue boolean NOT NULL DEFAULT false,
    vip boolean NOT NULL DEFAULT false,
    raw_data jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS ops_tickets_reporting_idx ON ops_tickets (created_at, endpoint, resolution_group, category_1, status);
CREATE TABLE IF NOT EXISTS ops_ticket_eav (
    time_grain text NOT NULL CHECK (time_grain IN ('month','week','quarter','year')),
    period_start date NOT NULL,
    period_label text NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('all','endpoint','resolution_group','category')),
    dimension_value text NOT NULL,
    metric_key text NOT NULL CHECK (metric_key IN ('ticket_count','resolved_count','overdue_count','overdue_rate','vip_count','active_count')),
    metric_value numeric NOT NULL,
    PRIMARY KEY (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key)
);
CREATE INDEX IF NOT EXISTS ops_ticket_eav_reporting_idx ON ops_ticket_eav (time_grain,period_start,dimension_type,dimension_value);
CREATE OR REPLACE FUNCTION refresh_ops_ticket_eav() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  TRUNCATE ops_ticket_eav;
  INSERT INTO ops_ticket_eav (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key,metric_value)
  WITH periodized AS (
    SELECT 'month'::text time_grain,date_trunc('month',created_at)::date period_start,to_char(created_at,'YYYY-MM') period_label,* FROM ops_tickets
    UNION ALL SELECT 'week',date_trunc('week',created_at)::date,to_char(created_at,'IYYY-"W"IW'),* FROM ops_tickets
    UNION ALL SELECT 'quarter',date_trunc('quarter',created_at)::date,to_char(created_at,'YYYY')||'-Q'||extract(quarter FROM created_at),* FROM ops_tickets
    UNION ALL SELECT 'year',date_trunc('year',created_at)::date,to_char(created_at,'YYYY'),* FROM ops_tickets
  ), aggregate AS (
    SELECT time_grain,period_start,period_label,d.dimension_type,d.dimension_value,count(*)::numeric ticket_count,
      count(*) FILTER (WHERE status IN ('已解决','已关闭','Closed','Resolved'))::numeric resolved_count,
      count(*) FILTER (WHERE overdue)::numeric overdue_count,count(*) FILTER (WHERE vip)::numeric vip_count,
      count(*) FILTER (WHERE status NOT IN ('已解决','已关闭','Closed','Resolved'))::numeric active_count
    FROM periodized p CROSS JOIN LATERAL (VALUES ('all'::text,'全部'::text),('endpoint',p.endpoint),('resolution_group',coalesce(nullif(p.resolution_group,''),'未分配解决组')),('category',coalesce(nullif(p.category_1,''),'未分类'))) d(dimension_type,dimension_value)
    GROUP BY 1,2,3,4,5
  ) SELECT time_grain,period_start,period_label,dimension_type,dimension_value,key,value FROM aggregate CROSS JOIN LATERAL (VALUES
    ('ticket_count',ticket_count),('resolved_count',resolved_count),('overdue_count',overdue_count),('overdue_rate',round(100*overdue_count/nullif(ticket_count,0),2)),('vip_count',vip_count),('active_count',active_count)) metric(key,value);
END $$;

ALTER TABLE knowledge_documents DROP CONSTRAINT IF EXISTS knowledge_documents_source_type_check;
ALTER TABLE knowledge_documents ADD CONSTRAINT knowledge_documents_source_type_check CHECK (source_type IN ('cmmi3_professional','knowledge_asset','communication','delivery_efficiency','user_url','user_file','user_text','user_voice','ops_ticket_b','ops_ticket_c','devops_ticket','cab_release'));

-- User-confirmed conversational research is retained as a separate source so
-- it can be retrieved with its route, data scope and model request boundary.
ALTER TABLE knowledge_documents DROP CONSTRAINT IF EXISTS knowledge_documents_source_type_check;
ALTER TABLE knowledge_documents ADD CONSTRAINT knowledge_documents_source_type_check CHECK (source_type IN ('cmmi3_professional','knowledge_asset','communication','delivery_efficiency','user_url','user_file','user_text','user_voice','ops_ticket_b','ops_ticket_c','devops_ticket','cab_release','stella_research'));

-- CAB change-management release records are a separate governance source from Jira DevOps tickets.
CREATE TABLE IF NOT EXISTS cab_release_tickets (
    release_id text PRIMARY KEY,
    created_at timestamp NOT NULL,
    updated_at timestamp,
    release_type text,
    release_category text,
    workflow_stage text,
    release_status text,
    submit_team text,
    project_name text,
    service_name text,
    submitter text,
    release_owner text,
    approver_team text,
    online_approval_result text,
    ops_approval_result text,
    gray_release boolean,
    hotfix_type text,
    summary text,
    issue_description text,
    raw_data jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS cab_release_tickets_reporting_idx ON cab_release_tickets (created_at, release_type, release_category, submit_team, online_approval_result);
CREATE TABLE IF NOT EXISTS cab_release_ticket_eav (
    time_grain text NOT NULL CHECK (time_grain IN ('month','week','quarter','year')),
    period_start date NOT NULL,
    period_label text NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('all','release_type','release_category','submit_team')),
    dimension_value text NOT NULL,
    metric_key text NOT NULL CHECK (metric_key IN ('release_count','approved_count','pending_count','rejected_count','hotfix_count','gray_count','success_count')),
    metric_value numeric NOT NULL,
    PRIMARY KEY (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key)
);
CREATE INDEX IF NOT EXISTS cab_release_ticket_eav_reporting_idx ON cab_release_ticket_eav (time_grain,period_start,dimension_type,dimension_value);
CREATE OR REPLACE FUNCTION refresh_cab_release_ticket_eav() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  TRUNCATE cab_release_ticket_eav;
  INSERT INTO cab_release_ticket_eav (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key,metric_value)
  WITH periodized AS (
    SELECT 'month'::text time_grain,date_trunc('month',created_at)::date period_start,to_char(created_at,'YYYY-MM') period_label,* FROM cab_release_tickets
    UNION ALL SELECT 'week',date_trunc('week',created_at)::date,to_char(created_at,'IYYY-"W"IW'),* FROM cab_release_tickets
    UNION ALL SELECT 'quarter',date_trunc('quarter',created_at)::date,to_char(created_at,'YYYY')||'-Q'||extract(quarter FROM created_at),* FROM cab_release_tickets
    UNION ALL SELECT 'year',date_trunc('year',created_at)::date,to_char(created_at,'YYYY'),* FROM cab_release_tickets
  ), aggregate AS (
    SELECT time_grain,period_start,period_label,d.dimension_type,d.dimension_value,count(*)::numeric release_count,
      count(*) FILTER (WHERE online_approval_result='审批通过')::numeric approved_count,
      count(*) FILTER (WHERE online_approval_result IN ('未审批','审批中') OR online_approval_result IS NULL) ::numeric pending_count,
      count(*) FILTER (WHERE online_approval_result='审批拒绝')::numeric rejected_count,
      count(*) FILTER (WHERE lower(coalesce(release_category,''))='hotfix' OR release_category='紧急发布')::numeric hotfix_count,
      count(*) FILTER (WHERE gray_release)::numeric gray_count,
      count(*) FILTER (WHERE release_status='发版成功')::numeric success_count
    FROM periodized p CROSS JOIN LATERAL (VALUES ('all'::text,'全部'::text),('release_type',coalesce(nullif(p.release_type,''),'未填写类型')),('release_category',coalesce(nullif(p.release_category,''),'未分类')),('submit_team',coalesce(nullif(p.submit_team,''),'未填写团队'))) d(dimension_type,dimension_value)
    GROUP BY 1,2,3,4,5
  ) SELECT time_grain,period_start,period_label,dimension_type,dimension_value,key,value FROM aggregate CROSS JOIN LATERAL (VALUES
    ('release_count',release_count),('approved_count',approved_count),('pending_count',pending_count),('rejected_count',rejected_count),('hotfix_count',hotfix_count),('gray_count',gray_count),('success_count',success_count)
  ) metric(key,value);
END $$;

CREATE TABLE IF NOT EXISTS knowledge_refresh_jobs (
    job_id text PRIMARY KEY,
    job_type text NOT NULL CHECK (job_type IN ('system','ops','devops','cab')),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed')),
    phase text NOT NULL DEFAULT 'queued',
    progress integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    message text NOT NULL DEFAULT '已加入知识刷新队列。',
    document_count integer NOT NULL DEFAULT 0,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz
);
CREATE INDEX IF NOT EXISTS knowledge_refresh_jobs_lookup_idx ON knowledge_refresh_jobs (job_type, created_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_relation_jobs (
    job_id text PRIMARY KEY,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed')),
    phase text NOT NULL DEFAULT 'queued',
    progress integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    message text NOT NULL DEFAULT '已加入语义关系重组队列。',
    relation_count integer NOT NULL DEFAULT 0,
    candidate_count integer NOT NULL DEFAULT 0,
    request_id text,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz
);
CREATE INDEX IF NOT EXISTS knowledge_relation_jobs_lookup_idx ON knowledge_relation_jobs (created_at DESC);

-- DevOps Jira export: the source's Created time is the incoming-work time axis.
CREATE TABLE IF NOT EXISTS devops_tickets (
    ticket_id text PRIMARY KEY,
    environment text,
    delivery_team text,
    issue_type text NOT NULL,
    status text,
    project text,
    priority text,
    assignee text,
    reporter text,
    sprint text,
    summary text,
    description text,
    created_at timestamp NOT NULL,
    updated_at timestamp,
    resolved_at timestamp,
    raw_data jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS devops_tickets_reporting_idx ON devops_tickets (created_at, issue_type, status, project, environment, assignee);
CREATE TABLE IF NOT EXISTS devops_ticket_eav (
    time_grain text NOT NULL CHECK (time_grain IN ('month','week','quarter','year')),
    period_start date NOT NULL,
    period_label text NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('all','issue_type','environment','project','assignee')),
    dimension_value text NOT NULL,
    metric_key text NOT NULL CHECK (metric_key IN ('ticket_count','completed_count','active_count','critical_count','avg_resolution_hours')),
    metric_value numeric NOT NULL,
    PRIMARY KEY (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key)
);
CREATE INDEX IF NOT EXISTS devops_ticket_eav_reporting_idx ON devops_ticket_eav (time_grain,period_start,dimension_type,dimension_value);
CREATE OR REPLACE FUNCTION refresh_devops_ticket_eav() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  TRUNCATE devops_ticket_eav;
  INSERT INTO devops_ticket_eav (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key,metric_value)
  WITH periodized AS (
    SELECT 'month'::text time_grain,date_trunc('month',created_at)::date period_start,to_char(created_at,'YYYY-MM') period_label,* FROM devops_tickets
    UNION ALL SELECT 'week',date_trunc('week',created_at)::date,to_char(created_at,'IYYY-"W"IW'),* FROM devops_tickets
    UNION ALL SELECT 'quarter',date_trunc('quarter',created_at)::date,to_char(created_at,'YYYY')||'-Q'||extract(quarter FROM created_at),* FROM devops_tickets
    UNION ALL SELECT 'year',date_trunc('year',created_at)::date,to_char(created_at,'YYYY'),* FROM devops_tickets
  ), aggregate AS (
    SELECT time_grain,period_start,period_label,d.dimension_type,d.dimension_value,
      count(*)::numeric ticket_count,
      count(*) FILTER (WHERE resolved_at IS NOT NULL OR status IN ('Done','任务完成 v1.0'))::numeric completed_count,
      count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单'))::numeric active_count,
      count(*) FILTER (WHERE priority IN ('Critical: P1','High: P2'))::numeric critical_count,
      round(avg(extract(epoch FROM (resolved_at-created_at))/3600) FILTER (WHERE resolved_at >= created_at),2) avg_resolution_hours
    FROM periodized p CROSS JOIN LATERAL (VALUES
      ('all'::text,'全部'::text),('issue_type',coalesce(nullif(p.issue_type,''),'未分类')),
      ('environment',coalesce(nullif(p.environment,''),'未填写环境')),('project',coalesce(nullif(p.project,''),'未填写项目')),
      ('assignee',coalesce(nullif(p.assignee,''),'未分配负责人'))
    ) d(dimension_type,dimension_value) GROUP BY 1,2,3,4,5
  ) SELECT time_grain,period_start,period_label,dimension_type,dimension_value,key,coalesce(value,0) FROM aggregate CROSS JOIN LATERAL (VALUES
    ('ticket_count',ticket_count),('completed_count',completed_count),('active_count',active_count),('critical_count',critical_count),('avg_resolution_hours',avg_resolution_hours)
  ) metric(key,value);
END $$;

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
