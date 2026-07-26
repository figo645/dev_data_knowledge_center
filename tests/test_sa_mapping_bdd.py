"""BDD checks for SA relationship history derived from mapping, workforce and throughput."""
import csv
import os
import subprocess


DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")


def query_one(sql):
    result = subprocess.run([PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], text=True, capture_output=True, check=True)
    return next(csv.DictReader(result.stdout.splitlines()))


def test_given_the_sa_seed_and_workforce_history_when_relationships_are_projected_then_each_quarter_keeps_throughput_and_headcount_evidence():
    totals = query_one("""
      SELECT min(quarter_start) AS first_quarter,max(quarter_start) AS last_quarter,
        count(DISTINCT quarter_start) AS quarters,
        count(*) FILTER (WHERE mapping_method='seed_name_workforce_throughput_projection') AS projected,
        count(*) FILTER (WHERE throughput_per_100_story_points IS NOT NULL AND assignment_score IS NOT NULL) AS scored,
        max(assignment_score) AS max_score
      FROM sa_team_assignments
    """)
    assert {key: totals[key] for key in ("first_quarter", "last_quarter", "quarters")} == {"first_quarter":"2024-01-01","last_quarter":"2026-04-01","quarters":"10"}
    assert int(totals["projected"]) > 0
    assert totals["scored"] == totals["projected"]
    assert float(totals["max_score"]) <= 2
