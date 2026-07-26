"""Project SA workbook mappings onto active teams with workforce and throughput evidence."""
import csv
import os
import re
import statistics
import subprocess
from collections import defaultdict
from pathlib import Path

import pandas as pd

DB = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")
WORKBOOK = Path("/Users/xuchenfei/PycharmProjects/MyNorthstarPyService/metrics_analysis/SA_teams_mapping_v38.xlsx")


def norm(value):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(value).lower()).replace("中台销售", "销售中台")


def query(sql):
    result = subprocess.run([PSQL, DB, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []


def copy(table, fields, rows):
    path = Path("/private/tmp") / (table + ".csv")
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    subprocess.run([PSQL, DB, "-v", "ON_ERROR_STOP=1", "-c", "TRUNCATE " + table], check=True)
    subprocess.run([PSQL, DB, "-v", "ON_ERROR_STOP=1", "-c", "\\copy " + table + " (" + ", ".join(fields) + ") FROM '" + str(path) + "' WITH (FORMAT csv, HEADER true)"], check=True)
    path.unlink()


def quarter(value):
    stamp = pd.Timestamp(value)
    return stamp.to_period("Q").start_time.date().isoformat()


def capacity(year):
    return 3 if year == 2024 else 5 if year == 2025 else 8


def same_team(left, right):
    left, right = norm(left), norm(right)
    return bool(left and right and (left == right or (min(len(left), len(right)) >= 4 and (left in right or right in left))))


def bounded_ratio(value, baseline, ceiling=2.0):
    """Keep sparse-story-point throughput ratios from dominating an SA assignment."""
    return min(ceiling, max(0, float(value or 0) / max(float(baseline or 0), 1)))


def main():
    seeds = pd.read_excel(WORKBOOK).fillna("")
    seeds = seeds[(seeds["是否活跃"] == "是") & (seeds["负责SA"] != "无负责人")]
    seed_rows = [{"source_code": str(row.code), "seed_team": row.team, "vendor": row.vendor, "project_group": row.project_group, "sa_name": row["负责SA"], "is_active": "true", "source_file": WORKBOOK.name} for _, row in seeds.iterrows()]
    copy("sa_team_mapping_seed", ["source_code", "seed_team", "vendor", "project_group", "sa_name", "is_active", "source_file"], seed_rows)

    activity = query("""SELECT period_start, dimension_value AS delivery_team,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS points,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput
      FROM metric_eav WHERE time_grain='quarter' AND dimension_type='team'
        AND period_start BETWEEN '2024-01-01' AND '2026-04-01'
      GROUP BY period_start,dimension_value
      HAVING coalesce(max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'),0)>0
      ORDER BY period_start,delivery_team""")
    staffing_rows = query("""SELECT effective_month,delivery_team,count(DISTINCT employee_id) AS people
      FROM workforce_assignments WHERE employment_status='active'
        AND effective_month BETWEEN '2024-01-01' AND '2026-04-01'
      GROUP BY effective_month,delivery_team""")

    seed_info = [(norm(row.team), row.team, row["负责SA"]) for _, row in seeds.iterrows()]
    candidates, by_quarter = [], defaultdict(list)
    for row in activity:
        team_norm = norm(row["delivery_team"])
        matches = [seed for seed in seed_info if seed[0] and (seed[0] in team_norm or team_norm.endswith(seed[0]))]
        if not matches:
            continue
        longest = max(len(seed[0]) for seed in matches)
        matches = [seed for seed in matches if len(seed[0]) == longest]
        if len({seed[2] for seed in matches}) != 1:
            continue
        item = {**row, "seed_team": matches[0][1], "sa_name": matches[0][2], "workforce_count": 0}
        candidates.append(item)
        by_quarter[row["period_start"]].append(item)

    # Workforce data uses the real directory's primary team. Assign a headcount
    # only when its normalized team name has one unambiguous active Jira match.
    for row in staffing_rows:
        candidates_for_month = by_quarter.get(quarter(row["effective_month"]), [])
        matches = [candidate for candidate in candidates_for_month if same_team(candidate["delivery_team"], row["delivery_team"])]
        if len(matches) == 1:
            matches[0]["workforce_count"] += float(row["people"])

    assignments, previous = [], defaultdict(set)
    for period in sorted(by_quarter):
        rows = by_quarter[period]
        point_baseline = statistics.median([max(float(row["points"] or 0), 1) for row in rows])
        throughput_baseline = statistics.median([max(float(row["throughput"] or 0), 1) for row in rows])
        observed_people = [row["workforce_count"] for row in rows if row["workforce_count"] > 0]
        people_baseline = statistics.median(observed_people) if observed_people else 1
        by_sa = defaultdict(list)
        for row in rows:
            points_factor = bounded_ratio(row["points"], point_baseline)
            people_factor = bounded_ratio(row["workforce_count"], people_baseline) if row["workforce_count"] else 0.15
            throughput_factor = bounded_ratio(row["throughput"], throughput_baseline)
            # Management priority: actual delivery load first, then organization
            # size and efficiency. These values are retained with each assignment.
            row["assignment_score"] = round(0.50 * points_factor + 0.30 * people_factor + 0.20 * throughput_factor, 3)
            by_sa[row["sa_name"]].append(row)
        for sa, options in by_sa.items():
            prior = previous[sa]
            options.sort(key=lambda row: (row["delivery_team"] not in prior, -row["assignment_score"], row["delivery_team"]))
            selected = options[:capacity(int(period[:4]))]
            previous[sa] = {row["delivery_team"] for row in selected}
            end = (pd.Timestamp(period) + pd.offsets.QuarterEnd(0)).date().isoformat()
            for row in selected:
                confidence = 0.78 + (0.08 if row["workforce_count"] else 0) + (0.06 if row["throughput"] not in (None, "") else 0) + (0.04 if row["delivery_team"] in prior else 0)
                assignments.append({"quarter_start": period, "quarter_end": end, "sa_name": sa, "delivery_team": row["delivery_team"], "seed_team": row["seed_team"], "mapping_method": "seed_name_workforce_throughput_projection", "confidence": f"{min(confidence, 0.980):.3f}", "workforce_count": f"{row['workforce_count']:.0f}", "throughput_per_100_story_points": row["throughput"], "assignment_score": row["assignment_score"]})

    copy("sa_team_assignments", ["quarter_start", "quarter_end", "sa_name", "delivery_team", "seed_team", "mapping_method", "confidence", "workforce_count", "throughput_per_100_story_points", "assignment_score"], assignments)
    subprocess.run([PSQL, DB, "-v", "ON_ERROR_STOP=1", "-c", "SELECT refresh_sa_metric_eav()"], check=True)
    observed = sum(1 for row in assignments if float(row["workforce_count"]) > 0)
    print(f"Loaded {len(seed_rows)} active seed rows and projected {len(assignments)} quarterly relationships; {observed} use matched workforce evidence.")


if __name__ == "__main__":
    main()
