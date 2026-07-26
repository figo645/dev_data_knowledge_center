"""BDD reconciliation for the real Jira DevOps import and its EAV layer."""
import csv
import os
import subprocess


PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')


def query_one(sql):
    result = subprocess.run([PSQL, DATABASE_URL, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return next(csv.DictReader(result.stdout.splitlines()))


def test_given_the_devops_jira_export_when_it_is_loaded_then_the_monthly_all_scope_eav_reconciles_to_source_facts():
    """Given real DevOps facts, when EAV is refreshed, then source and monthly metrics agree."""
    totals = query_one("""
      SELECT
        (SELECT count(*) FROM devops_tickets) AS source_ticket_count,
        (SELECT count(*) FILTER (WHERE resolved_at IS NOT NULL OR status IN ('Done','任务完成 v1.0')) FROM devops_tickets) AS source_completed_count,
        (SELECT count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) FROM devops_tickets) AS source_active_count,
        (SELECT coalesce(sum(metric_value),0) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND metric_key='ticket_count') AS eav_ticket_count,
        (SELECT coalesce(sum(metric_value),0) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND metric_key='completed_count') AS eav_completed_count,
        (SELECT coalesce(sum(metric_value),0) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND metric_key='active_count') AS eav_active_count
    """)
    assert int(totals['source_ticket_count']) == 10657
    assert int(float(totals['eav_ticket_count'])) == int(totals['source_ticket_count'])
    assert int(float(totals['eav_completed_count'])) == int(totals['source_completed_count'])
    assert int(float(totals['eav_active_count'])) == int(totals['source_active_count'])
