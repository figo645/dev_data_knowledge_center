import csv
import os
import subprocess

PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')

def query_one(sql):
    result = subprocess.run([PSQL, DATABASE_URL, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return next(csv.DictReader(result.stdout.splitlines()))

def test_given_real_cab_release_records_when_eav_is_refreshed_then_monthly_release_and_approval_totals_reconcile():
    totals = query_one("""
      SELECT (SELECT count(*) FROM cab_release_tickets) source_count,
        (SELECT count(*) FILTER (WHERE online_approval_result='审批通过') FROM cab_release_tickets) source_approved,
        (SELECT coalesce(sum(metric_value),0) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND metric_key='release_count') eav_count,
        (SELECT coalesce(sum(metric_value),0) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND metric_key='approved_count') eav_approved
    """)
    assert int(totals['source_count']) == 4472
    assert int(float(totals['eav_count'])) == int(totals['source_count'])
    assert int(float(totals['eav_approved'])) == int(totals['source_approved'])
