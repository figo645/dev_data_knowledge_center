CREATE TABLE metric_settings (
    setting_key text PRIMARY KEY,
    setting_value jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO metric_settings (setting_key, setting_value)
VALUES ('completed_statuses', '["Done", "任务完成 Done", "Closed", "已完成", "Resolved 问题已修复"]'::jsonb)
ON CONFLICT (setting_key) DO NOTHING;

INSERT INTO metric_settings (setting_key, setting_value)
VALUES ('cmmi_target_maturity_level', '{"level": 3}'::jsonb)
ON CONFLICT (setting_key) DO NOTHING;

INSERT INTO metric_settings (setting_key, setting_value)
VALUES ('ai_capability_mode', '{"enabled": true}'::jsonb)
ON CONFLICT (setting_key) DO NOTHING;

CREATE TABLE jira_stories (
    issue_key text PRIMARY KEY,
    summary text,
    delivery_team text,
    issue_type text,
    status text,
    story_points numeric,
    sprint text,
    project text,
    created_at timestamp,
    resolved_at timestamp,
    raw_data jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE jira_technical_requests (LIKE jira_stories INCLUDING ALL);
CREATE TABLE jira_defects (LIKE jira_stories INCLUDING ALL);

CREATE OR REPLACE VIEW jira_issues AS
SELECT 'story'::text AS source_type, * FROM jira_stories
UNION ALL
SELECT 'technical_request'::text AS source_type, * FROM jira_technical_requests
UNION ALL
SELECT 'defect'::text AS source_type, * FROM jira_defects;

CREATE INDEX jira_stories_reporting_idx ON jira_stories (resolved_at, delivery_team, project, status);
CREATE INDEX jira_technical_requests_reporting_idx ON jira_technical_requests (resolved_at, delivery_team, project, status);
CREATE INDEX jira_defects_reporting_idx ON jira_defects (resolved_at, delivery_team, project, status);

-- Presentation-facing EAV fact table. Every row is one metric for one period and one dimension member.
CREATE TABLE metric_eav (
    time_grain text NOT NULL CHECK (time_grain IN ('month', 'week', 'quarter', 'year', 'sprint')),
    period_start date NOT NULL,
    period_label text NOT NULL,
    dimension_type text NOT NULL CHECK (dimension_type IN ('all', 'team', 'project')),
    dimension_value text NOT NULL,
    metric_key text NOT NULL CHECK (metric_key IN (
        'delivery_completed_count', 'delivery_completed_story_points', 'defect_completed_count',
        'throughput_per_100_story_points', 'defect_rate_per_100_story_points'
    )),
    metric_value numeric NOT NULL,
    refreshed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (time_grain, period_start, period_label, dimension_type, dimension_value, metric_key)
);
CREATE INDEX metric_eav_query_idx ON metric_eav (time_grain, dimension_type, dimension_value, period_start);

-- User-confirmed supplemental facts are kept separate from the Jira-derived
-- table so scheduled refreshes cannot overwrite imported evidence.
CREATE TABLE IF NOT EXISTS metric_import_batches (
    batch_id text PRIMARY KEY, source_filename text NOT NULL, row_count integer NOT NULL,
    mapping jsonb NOT NULL, analysis_mode text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz, imported_count integer NOT NULL DEFAULT 0, source_fingerprint text
);
CREATE UNIQUE INDEX IF NOT EXISTS metric_import_batches_source_fingerprint_uidx
  ON metric_import_batches (source_fingerprint) WHERE source_fingerprint IS NOT NULL;
CREATE TABLE IF NOT EXISTS metric_import_eav (
    source_batch_id text NOT NULL REFERENCES metric_import_batches(batch_id), source_row integer NOT NULL,
    time_grain text NOT NULL, period_start date NOT NULL, period_label text NOT NULL,
    dimension_type text NOT NULL, dimension_value text NOT NULL, metric_key text NOT NULL,
    metric_value numeric NOT NULL, source_team text, source_project text, source_status text, normalized_status text, imported_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source_batch_id, source_row, time_grain, dimension_type, dimension_value, metric_key)
);
CREATE INDEX metric_import_eav_lookup_idx ON metric_import_eav (time_grain, period_start, dimension_type, dimension_value, metric_key);

-- An explicit review record is required before supplemental facts can affect
-- formal delivery metrics.  The projection is replayed after each Jira refresh.
CREATE TABLE IF NOT EXISTS metric_import_promotions (
    source_batch_id text NOT NULL REFERENCES metric_import_batches(batch_id),
    source_metric_key text NOT NULL, target_metric_key text NOT NULL CHECK (target_metric_key IN ('delivery_completed_count','delivery_completed_story_points','defect_completed_count')),
    approved_at timestamptz NOT NULL DEFAULT now(), approved_by text NOT NULL DEFAULT 'system',
    PRIMARY KEY (source_batch_id, source_metric_key)
);

CREATE OR REPLACE FUNCTION apply_metric_import_promotions() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO metric_eav (time_grain, period_start, period_label, dimension_type, dimension_value, metric_key, metric_value)
  WITH reviewed AS (
    SELECT f.time_grain,f.period_start,f.period_label,f.source_team,f.source_project,
      p.target_metric_key, f.metric_value
    FROM metric_import_eav f JOIN metric_import_promotions p
      ON p.source_batch_id=f.source_batch_id AND p.source_metric_key=f.metric_key
    WHERE f.normalized_status IN ('completed','closed')
  ), expanded AS (
    SELECT r.time_grain,r.period_start,r.period_label,d.dimension_type,d.dimension_value,r.target_metric_key,r.metric_value
    FROM reviewed r CROSS JOIN LATERAL (VALUES
      ('all'::text,'全部'::text),
      ('team'::text,coalesce(nullif(r.source_team,''),'未分配交付团队')),
      ('project'::text,coalesce(nullif(r.source_project,''),'未分配项目集'))
    ) AS d(dimension_type,dimension_value)
  ) SELECT time_grain,period_start,period_label,dimension_type,dimension_value,target_metric_key,sum(metric_value)
    FROM expanded GROUP BY 1,2,3,4,5,6
  ON CONFLICT (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key)
    DO UPDATE SET metric_value=metric_eav.metric_value + EXCLUDED.metric_value, refreshed_at=now();

  DELETE FROM metric_eav WHERE metric_key IN ('throughput_per_100_story_points','defect_rate_per_100_story_points');
  INSERT INTO metric_eav (time_grain,period_start,period_label,dimension_type,dimension_value,metric_key,metric_value)
  SELECT time_grain,period_start,period_label,dimension_type,dimension_value,'throughput_per_100_story_points',round(100*delivery_count/nullif(delivery_points,0),2)
  FROM (SELECT time_grain,period_start,period_label,dimension_type,dimension_value,
    sum(metric_value) FILTER (WHERE metric_key='delivery_completed_count') AS delivery_count,
    sum(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS delivery_points
    FROM metric_eav GROUP BY 1,2,3,4,5) totals WHERE delivery_points > 0
  UNION ALL
  SELECT time_grain,period_start,period_label,dimension_type,dimension_value,'defect_rate_per_100_story_points',round(100*defect_count/nullif(delivery_points,0),2)
  FROM (SELECT time_grain,period_start,period_label,dimension_type,dimension_value,
    sum(metric_value) FILTER (WHERE metric_key='defect_completed_count') AS defect_count,
    sum(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS delivery_points
    FROM metric_eav GROUP BY 1,2,3,4,5) totals WHERE delivery_points > 0;
END $$;

CREATE OR REPLACE FUNCTION refresh_metric_eav() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    TRUNCATE metric_eav;
    INSERT INTO metric_eav (time_grain, period_start, period_label, dimension_type, dimension_value, metric_key, metric_value)
    WITH completed_statuses AS (
        SELECT jsonb_array_elements_text(setting_value) AS status
        FROM metric_settings WHERE setting_key = 'completed_statuses'
    ), completed AS (
        SELECT i.source_type, i.story_points, i.sprint, i.resolved_at,
            coalesce(nullif(i.delivery_team, ''), '未分配交付团队') AS delivery_team,
            coalesce(nullif(i.project, ''), '未分配项目集') AS project
        FROM jira_issues i JOIN completed_statuses s ON i.status = s.status
        WHERE i.resolved_at IS NOT NULL
    ), periodized AS (
        SELECT 'month'::text AS time_grain, date_trunc('month', resolved_at)::date AS period_start,
            to_char(resolved_at, 'YYYY-MM') AS period_label, * FROM completed
        UNION ALL SELECT 'week', date_trunc('week', resolved_at)::date,
            to_char(resolved_at, 'IYYY-"W"IW'), * FROM completed
        UNION ALL SELECT 'quarter', date_trunc('quarter', resolved_at)::date,
            to_char(resolved_at, 'YYYY') || '-Q' || extract(quarter FROM resolved_at), * FROM completed
        UNION ALL SELECT 'year', date_trunc('year', resolved_at)::date,
            to_char(resolved_at, 'YYYY'), * FROM completed
        UNION ALL SELECT 'sprint', (min(resolved_at) OVER (PARTITION BY sprint))::date, sprint, *
            FROM completed WHERE nullif(sprint, '') IS NOT NULL
    ), aggregates AS (
        SELECT p.time_grain, p.period_start, p.period_label, d.dimension_type, d.dimension_value,
            count(*) FILTER (WHERE p.source_type IN ('story', 'technical_request'))::numeric AS delivery_count,
            coalesce(sum(p.story_points) FILTER (WHERE p.source_type IN ('story', 'technical_request')), 0) AS delivery_points,
            count(*) FILTER (WHERE p.source_type = 'defect')::numeric AS defect_count
        FROM periodized p
        CROSS JOIN LATERAL (VALUES
            ('all'::text, '全部'::text), ('team'::text, p.delivery_team), ('project'::text, p.project)
        ) AS d(dimension_type, dimension_value)
        GROUP BY p.time_grain, p.period_start, p.period_label, d.dimension_type, d.dimension_value
    ), metrics AS (
        SELECT time_grain, period_start, period_label, dimension_type, dimension_value,
            'delivery_completed_count'::text AS metric_key, delivery_count AS metric_value FROM aggregates
        UNION ALL SELECT time_grain, period_start, period_label, dimension_type, dimension_value,
            'delivery_completed_story_points', delivery_points FROM aggregates
        UNION ALL SELECT time_grain, period_start, period_label, dimension_type, dimension_value,
            'defect_completed_count', defect_count FROM aggregates
        UNION ALL SELECT time_grain, period_start, period_label, dimension_type, dimension_value,
            'throughput_per_100_story_points', round(100 * delivery_count / nullif(delivery_points, 0), 2) FROM aggregates WHERE delivery_points <> 0
        UNION ALL SELECT time_grain, period_start, period_label, dimension_type, dimension_value,
            'defect_rate_per_100_story_points', round(100 * defect_count / nullif(delivery_points, 0), 2) FROM aggregates WHERE delivery_points <> 0
    )
    SELECT time_grain, period_start, period_label, dimension_type, dimension_value, metric_key, metric_value FROM metrics;
END $$;

CREATE TABLE sa_team_mapping_seed (
    source_code text PRIMARY KEY, seed_team text NOT NULL, vendor text, project_group text,
    sa_name text, is_active boolean NOT NULL, source_file text NOT NULL
);
CREATE TABLE sa_team_assignments (
    quarter_start date NOT NULL, quarter_end date NOT NULL, sa_name text NOT NULL,
    delivery_team text NOT NULL, seed_team text NOT NULL, mapping_method text NOT NULL,
    confidence numeric(4,3) NOT NULL, workforce_count numeric NOT NULL DEFAULT 0,
    throughput_per_100_story_points numeric, assignment_score numeric,
    PRIMARY KEY (quarter_start, sa_name, delivery_team)
);
CREATE INDEX sa_team_assignment_lookup_idx ON sa_team_assignments (delivery_team, quarter_start);
ALTER TABLE sa_team_assignments ADD COLUMN IF NOT EXISTS workforce_count numeric NOT NULL DEFAULT 0;
ALTER TABLE sa_team_assignments ADD COLUMN IF NOT EXISTS throughput_per_100_story_points numeric;
ALTER TABLE sa_team_assignments ADD COLUMN IF NOT EXISTS assignment_score numeric;

CREATE TABLE sa_metric_eav (
    time_grain text NOT NULL, period_start date NOT NULL, period_label text NOT NULL,
    entity_type text NOT NULL CHECK (entity_type IN ('team', 'architect')), entity_name text NOT NULL,
    metric_key text NOT NULL, metric_value numeric NOT NULL,
    PRIMARY KEY (time_grain, period_start, entity_type, entity_name, metric_key)
);

CREATE OR REPLACE FUNCTION refresh_sa_metric_eav() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  TRUNCATE sa_metric_eav;
  INSERT INTO sa_metric_eav (time_grain, period_start, period_label, entity_type, entity_name, metric_key, metric_value)
  WITH team_base AS (
    SELECT time_grain, period_start, period_label, dimension_value AS team,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_count') AS delivery_count,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS delivery_points,
      max(metric_value) FILTER (WHERE metric_key='defect_completed_count') AS defect_count
    FROM metric_eav WHERE dimension_type='team' AND time_grain IN ('week','month','quarter','year')
    GROUP BY 1,2,3,4
  ), entities AS (
    SELECT time_grain, period_start, period_label, 'team'::text AS entity_type, team AS entity_name,
      delivery_count, delivery_points, defect_count FROM team_base WHERE delivery_points > 0
    UNION ALL
    SELECT b.time_grain, b.period_start, b.period_label, 'architect', a.sa_name,
      sum(b.delivery_count), sum(b.delivery_points), sum(b.defect_count)
    FROM team_base b JOIN sa_team_assignments a ON a.delivery_team=b.team
      AND date_trunc('quarter', b.period_start)::date=a.quarter_start
    WHERE b.delivery_points > 0 GROUP BY 1,2,3,4,5
  ), rates AS (
    SELECT *, round(100*delivery_count/nullif(delivery_points,0),2) AS throughput,
      round(100*defect_count/nullif(delivery_points,0),2) AS defect_rate FROM entities
  ), scored AS (
    SELECT *, round((50*percent_rank() OVER (PARTITION BY time_grain,period_start,entity_type ORDER BY throughput)
      +50*(1-percent_rank() OVER (PARTITION BY time_grain,period_start,entity_type ORDER BY defect_rate)) )::numeric,2) AS score
    FROM rates
  ), ranked AS (
    SELECT *, dense_rank() OVER (PARTITION BY time_grain,period_start,entity_type ORDER BY score DESC, throughput DESC, defect_rate ASC) AS efficiency_rank FROM scored
  )
  SELECT time_grain,period_start,period_label,entity_type,entity_name,key,value FROM ranked
  CROSS JOIN LATERAL (VALUES ('delivery_completed_count',delivery_count),('delivery_completed_story_points',delivery_points),
    ('defect_completed_count',defect_count),('throughput_per_100_story_points',throughput),
    ('defect_rate_per_100_story_points',defect_rate),('efficiency_score',score),('efficiency_rank',efficiency_rank::numeric)) AS v(key,value);
END $$;

CREATE TABLE llm_usage_logs (
    id bigserial PRIMARY KEY, request_id text NOT NULL UNIQUE, feature_code text NOT NULL,
    entry_point text NOT NULL, model_provider text NOT NULL, model_name text NOT NULL,
    input_tokens integer NOT NULL DEFAULT 0, output_tokens integer NOT NULL DEFAULT 0,
    total_tokens integer NOT NULL DEFAULT 0, latency_ms integer NOT NULL DEFAULT 0,
    status text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX llm_usage_logs_created_idx ON llm_usage_logs (created_at DESC);
CREATE TABLE agent_workflow_runs (
    id bigserial PRIMARY KEY, run_id text NOT NULL UNIQUE, workflow_id text NOT NULL, entry_point text NOT NULL,
    status text NOT NULL, elapsed_ms integer NOT NULL DEFAULT 0, steps jsonb NOT NULL DEFAULT '[]'::jsonb,
    context jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX agent_workflow_runs_created_idx ON agent_workflow_runs (created_at DESC);

-- Persistent, browser-scoped conversation memory for the Stella research agent.
CREATE TABLE IF NOT EXISTS stella_research_conversations (
    conversation_id text PRIMARY KEY,
    client_id text NOT NULL,
    title text NOT NULL DEFAULT '新对话',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS stella_research_conversations_client_idx
    ON stella_research_conversations (client_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS stella_research_messages (
    id bigserial PRIMARY KEY,
    conversation_id text NOT NULL REFERENCES stella_research_conversations(conversation_id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS stella_research_messages_conversation_idx
    ON stella_research_messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS stella_report_tasks (
    task_id text PRIMARY KEY,
    client_id text NOT NULL,
    report_type text NOT NULL,
    title text NOT NULL,
    execution_mode text NOT NULL CHECK (execution_mode IN ('algorithm', 'llm')),
    status text NOT NULL,
    phase text NOT NULL DEFAULT 'queued',
    progress integer NOT NULL DEFAULT 0,
    scope jsonb NOT NULL DEFAULT '{}'::jsonb,
    report_content text,
    source_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    request_id text,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);
CREATE INDEX IF NOT EXISTS stella_report_tasks_client_idx
    ON stella_report_tasks (client_id, created_at DESC);

CREATE TABLE IF NOT EXISTS stella_scheduled_tasks (
    schedule_id text PRIMARY KEY,
    client_id text NOT NULL,
    title text NOT NULL,
    prompt text NOT NULL,
    execution_mode text NOT NULL CHECK (execution_mode IN ('algorithm','llm')),
    cadence text NOT NULL CHECK (cadence IN ('minutely','hourly','daily','weekly','monthly')),
    scope jsonb NOT NULL DEFAULT '{}'::jsonb,
    api_plan jsonb NOT NULL DEFAULT '{}'::jsonb,
    task_kind text NOT NULL DEFAULT 'report' CHECK (task_kind IN ('report','risk_scan','risk_rule')),
    system_managed boolean NOT NULL DEFAULT false,
    rule_config jsonb NOT NULL DEFAULT '{}'::jsonb,
    schedule_config jsonb NOT NULL DEFAULT '{}'::jsonb,
    active boolean NOT NULL DEFAULT true,
    next_run_at timestamptz NOT NULL DEFAULT now(),
    last_run_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS stella_scheduled_tasks_due_idx ON stella_scheduled_tasks (active,next_run_at);

CREATE TABLE IF NOT EXISTS stella_scheduled_task_runs (
    run_id text PRIMARY KEY,
    schedule_id text NOT NULL REFERENCES stella_scheduled_tasks(schedule_id) ON DELETE CASCADE,
    status text NOT NULL,
    phase text NOT NULL DEFAULT 'queued',
    report_content text,
    execution_log jsonb NOT NULL DEFAULT '[]'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);
CREATE INDEX IF NOT EXISTS stella_scheduled_task_runs_schedule_idx ON stella_scheduled_task_runs (schedule_id,started_at DESC);
