"""BDD-style integration checks for the Jira defect-rate metric.

The matching Gherkin specification lives in features/defect_rate.feature.
These tests intentionally use psql so they exercise the same local PostgreSQL
facts and refresh function that feed the Flask display layer.
"""
import csv
import os
import subprocess

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")


def query_one(sql):
    result = subprocess.run(
        [PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql],
        check=True,
        capture_output=True,
        text=True,
    )
    return next(csv.DictReader(result.stdout.splitlines()))


def test_given_resolved_defects_when_eav_is_read_then_the_numerator_matches_source_table():
    """Given the completed mapping, the EAV numerator must reconcile to jira_defects."""
    totals = query_one("""
        WITH completed AS (
          SELECT jsonb_array_elements_text(setting_value) AS status
          FROM metric_settings WHERE setting_key = 'completed_statuses'
        )
        SELECT
          (SELECT count(*) FROM jira_defects WHERE resolved_at IS NOT NULL AND status IN (SELECT status FROM completed)) AS source_defects,
          (SELECT coalesce(sum(metric_value), 0) FROM metric_eav WHERE time_grain = 'month' AND dimension_type = 'all' AND dimension_value = '全部' AND metric_key = 'defect_completed_count') AS eav_defects,
          (SELECT bool_or(status = 'Resolved 问题已修复') FROM completed) AS resolved_status_is_configured
    """)
    assert totals["resolved_status_is_configured"] == "t"
    assert int(totals["eav_defects"]) == int(totals["source_defects"])


def test_given_delivery_points_when_rate_is_calculated_then_it_matches_the_formula():
    """Given EAV facts, Then the displayed defect rate is the documented formula."""
    totals = query_one("""
        SELECT
          sum(metric_value) FILTER (WHERE metric_key = 'defect_completed_count') AS defects,
          sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points') AS points
        FROM metric_eav
        WHERE time_grain = 'month' AND dimension_type = 'all' AND dimension_value = '全部'
    """)
    assert float(totals["points"]) > 0
    expected_rate = round(100 * float(totals["defects"]) / float(totals["points"]), 2)
    api_equivalent = query_one("""
        WITH monthly AS (
          SELECT period_start,
            max(metric_value) FILTER (WHERE metric_key = 'defect_completed_count') AS defects,
            max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points') AS points
          FROM metric_eav
          WHERE time_grain = 'month' AND dimension_type = 'all' AND dimension_value = '全部'
          GROUP BY period_start
        )
        SELECT round(100 * sum(defects) / nullif(sum(points), 0), 2) AS defect_rate FROM monthly
    """)
    assert float(api_equivalent["defect_rate"]) == expected_rate
