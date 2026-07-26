-- Post-restore guardrail. A successful query returns no rows.
WITH required_tables(table_name) AS (
    VALUES
      ('jira_stories'), ('jira_technical_requests'), ('jira_defects'), ('metric_eav'),
      ('sa_team_mapping_seed'), ('sa_team_assignments'), ('sa_metric_eav'),
      ('meeting_records'), ('meeting_metric_eav'), ('meeting_cmmi_assessment_snapshots'),
      ('cmmi_evidence_uploads'), ('cmmi_communication_evidence'), ('cmmi_deliverable_evidence'),
      ('workforce_people'), ('workforce_accounts'), ('workforce_assignments'),
      ('ops_tickets'), ('ops_ticket_eav'), ('devops_tickets'), ('devops_ticket_eav'),
      ('cab_release_tickets'), ('cab_release_ticket_eav'), ('knowledge_documents'),
      ('knowledge_graph_edges'), ('stella_research_conversations'), ('stella_research_messages'),
      ('llm_usage_logs'), ('agent_workflow_runs')
)
SELECT required_tables.table_name AS missing_table
FROM required_tables
LEFT JOIN information_schema.tables actual
  ON actual.table_schema = 'public' AND actual.table_name = required_tables.table_name
WHERE actual.table_name IS NULL
ORDER BY required_tables.table_name;

