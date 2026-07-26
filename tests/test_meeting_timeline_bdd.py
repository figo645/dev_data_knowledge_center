"""BDD acceptance check: projected meeting history follows delivery-efficiency history."""
import csv
import os
import subprocess


DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')


def query_one(sql):
    result = subprocess.run([PSQL, DATABASE_URL, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return next(csv.DictReader(result.stdout.splitlines()))


def test_given_delivery_efficiency_history_when_meetings_are_projected_then_every_delivery_month_has_database_backed_meeting_metrics():
    totals = query_one("""WITH delivery AS (
        SELECT DISTINCT period_start FROM metric_eav WHERE time_grain='month' AND dimension_type='all'
      ), meetings AS (
        SELECT DISTINCT period_start FROM meeting_metric_eav WHERE time_grain='month' AND dimension_type='all'
      ) SELECT min(m.period_start) AS first_meeting_period, max(m.period_start) AS last_meeting_period,
        count(*) AS meeting_periods,
        count(*) FILTER (WHERE m.period_start IS NULL) AS missing_delivery_periods
      FROM delivery d LEFT JOIN meetings m USING (period_start)""")
    assert totals == {
        'first_meeting_period': '2024-01-01',
        'last_meeting_period': '2026-04-01',
        'meeting_periods': '28',
        'missing_delivery_periods': '0',
    }


def test_given_the_projected_meeting_history_when_the_source_is_inspected_then_it_is_labeled_and_traceable_to_the_review_ledger():
    totals = query_one("""SELECT count(*) AS records,
        count(*) FILTER (WHERE source_kind='simulated_from_review_ledger') AS projected,
        count(*) FILTER (WHERE source_file='2026年4-7月会议CMMI3.0评估台账（最终版）.xlsx') AS traced
      FROM meeting_records""")
    assert int(totals['records']) > 0
    assert totals['projected'] == totals['records'] == totals['traced']

