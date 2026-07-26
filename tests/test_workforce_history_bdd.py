"""BDD reconciliation for the user-directory-based workforce history projection."""
import csv
import os
import subprocess


DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")


def query_one(sql):
    result = subprocess.run([PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], text=True, capture_output=True, check=True)
    return next(csv.DictReader(result.stdout.splitlines()))


def test_given_the_real_user_directory_when_monthly_history_is_projected_then_the_full_requested_period_and_snapshot_are_available():
    """Given one real 2025-10 directory snapshot, history remains continuous and auditable through 2026-04."""
    totals = query_one("""
      SELECT min(effective_month) AS first_month, max(effective_month) AS last_month,
        count(DISTINCT effective_month) AS months,
        count(*) FILTER (WHERE effective_month='2025-10-01') AS snapshot_rows,
        count(*) FILTER (WHERE effective_month='2025-10-01' AND employment_status='active') AS snapshot_active,
        (SELECT count(*) FROM workforce_import_batches WHERE batch_id='user_list_delivery_capacity_projection_202401_202604') AS projection_batches
      FROM workforce_assignments
      WHERE employee_id IN (SELECT employee_id FROM workforce_people WHERE source_kind='user_list_export')
    """)
    assert totals == {
        "first_month": "2024-01-01",
        "last_month": "2026-04-01",
        "months": "28",
        "snapshot_rows": "2101",
        "snapshot_active": "827",
        "projection_batches": "1",
    }


def test_given_the_delivery_capacity_projection_when_a_team_is_shown_then_it_has_actual_monthly_story_points():
    totals = query_one("""
      SELECT count(*) AS unmatched
      FROM workforce_assignments assignment
      LEFT JOIN metric_eav metric ON metric.time_grain='month' AND metric.period_start=assignment.effective_month
        AND metric.dimension_type='team' AND metric.dimension_value=assignment.delivery_team
        AND metric.metric_key='delivery_completed_story_points' AND metric.metric_value>0
      WHERE assignment.employment_status='active' AND assignment.delivery_team <> '组织支持（未纳入交付容量）'
        AND metric.dimension_value IS NULL
    """)
    assert totals['unmatched'] == '0'
