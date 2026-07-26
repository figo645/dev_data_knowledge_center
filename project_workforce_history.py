#!/usr/bin/env python3
"""Project the real user directory into workforce history and delivery capacity."""
import csv
import hashlib
import math
import os
import re
import subprocess
import tempfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import pandas as pd

PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
SOURCE = Path("/Users/xuchenfei/Documents/咨询/百度云同步盘/#网盘同步资料/2022项目/Volvo项目资料/2025员工账户治理/用户列表_20251031135500.xls")
BATCH_ID = "user_list_delivery_capacity_projection_202401_202604"
START_MONTH = date(2024, 1, 1)
END_MONTH = date(2026, 4, 1)
SUPPORT_TEAM = "组织支持（未纳入交付容量）"
BASE_POINTS_PER_PERSON = 12.0


def clean(value):
    return "" if pd.isna(value) else str(value).strip()


def month_start(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else date(parsed.year, parsed.month, 1)


def months():
    cursor, result = START_MONTH, []
    while cursor <= END_MONTH:
        result.append(cursor)
        cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
    return result


def primary_team(value):
    teams = [part.strip() for part in re.split(r"[;；]", clean(value)) if part.strip()]
    return teams[0] if teams else "未提供团队"


def norm(value):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(value).lower())


def same_team(left, right):
    left, right = norm(left), norm(right)
    return bool(left and right and (left == right or (min(len(left), len(right)) >= 4 and (left in right or right in left))))


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def query(sql):
    result = subprocess.run([PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []


def execute(sql):
    subprocess.run([PSQL, DATABASE_URL, "-v", "ON_ERROR_STOP=1", "-c", sql], check=True)


def copy_rows(table, columns, rows):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", suffix=".csv", delete=False) as output:
        path = output.name
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerows([["\\N" if cell is None else cell for cell in row] for row in rows])
    try:
        execute("\\copy " + table + " (" + ",".join(columns) + ") FROM '" + path.replace("'", "''") + "' WITH (FORMAT csv, HEADER true, NULL '\\N')")
    finally:
        os.unlink(path)


def delivery_capacity_by_month():
    rows = query("""SELECT period_start,dimension_value AS team,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS points,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput
      FROM metric_eav WHERE time_grain='month' AND dimension_type='team'
        AND period_start BETWEEN '2024-01-01' AND '2026-04-01'
      GROUP BY period_start,dimension_value
      HAVING coalesce(max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'),0)>0
      ORDER BY period_start,team""")
    result = defaultdict(list)
    for row in rows:
        points = float(row["points"] or 0)
        throughput = float(row["throughput"] or 0)
        # Throughput affects staffing gently: a low rate reduces expected points
        # per person, while a high rate raises it. Clamp sparse-point outliers.
        normalized_throughput = min(60, max(12, throughput or 30))
        points_per_person = BASE_POINTS_PER_PERSON * (normalized_throughput / 30) ** 0.25
        people = max(2, math.ceil(points / points_per_person))
        result[row["period_start"]].append({"team": row["team"], "points": points, "throughput": throughput, "people": people})
    return result


def main():
    if not SOURCE.exists():
        raise SystemExit("Source file missing: " + str(SOURCE))
    directory = pd.read_excel(SOURCE, sheet_name="需求信息", dtype=object).fillna("")
    profiles = []
    for _, row in directory.iterrows():
        employee_id = clean(row.get("CDSID"))
        created = month_start(row.get("创建时间"))
        if not employee_id or created is None:
            continue
        disabled = clean(row.get("状态")) != "启用"
        modified = month_start(row.get("修改时间"))
        exit_month = modified if disabled and modified and modified >= created else None
        profiles.append({"employee_id": employee_id, "start": created, "exit": exit_month, "source_team": primary_team(row.get("团队"))})

    demand = delivery_capacity_by_month()
    assignments, audit_rows, previous = [], [], {}
    for month in months():
        active = [profile for profile in profiles if profile["start"] <= month and not (profile["exit"] and profile["exit"] <= month)]
        left = [profile for profile in profiles if profile["start"] <= month and profile["exit"] and profile["exit"] <= month]
        capacities = {item["team"]: item["people"] for item in demand.get(month.isoformat(), [])}
        available = {profile["employee_id"]: profile for profile in active}
        allocated = {}

        # Retain prior team allocation first. This prevents artificial monthly reshuffles.
        for team, target in capacities.items():
            retained = [employee_id for employee_id, prior_team in previous.items() if prior_team == team and employee_id in available]
            for employee_id in retained[:target]:
                allocated[employee_id] = team
                available.pop(employee_id)

        for team, target in capacities.items():
            needed = target - sum(1 for assigned in allocated.values() if assigned == team)
            if needed <= 0:
                continue
            candidates = sorted(available.values(), key=lambda profile: (
                not same_team(profile["source_team"], team),
                hashlib.sha1((profile["employee_id"] + team).encode()).hexdigest(),
            ))
            for profile in candidates[:needed]:
                allocated[profile["employee_id"]] = team
                available.pop(profile["employee_id"])

        for profile in available.values():
            allocated[profile["employee_id"]] = SUPPORT_TEAM

        for profile in active:
            employee_id, team = profile["employee_id"], allocated[profile["employee_id"]]
            prior_team = previous.get(employee_id)
            if month == profile["start"]:
                change = "hire"
                audit_rows.append([BATCH_ID, employee_id, "assignment", "created", "入职月", None, month.isoformat(), month.isoformat()])
            elif prior_team not in (None, team, SUPPORT_TEAM) and team != SUPPORT_TEAM:
                change = "transfer_in"
                audit_rows.append([BATCH_ID, employee_id, "assignment", "updated", "交付团队推演", prior_team, team, month.isoformat()])
            else:
                change = "stable"
            assignments.append([employee_id, month.isoformat(), team, None, "active", change, 1])

        for profile in left:
            employee_id = profile["employee_id"]
            team = previous.get(employee_id, profile["source_team"])
            change = "leave" if month == profile["exit"] else "stable"
            if change == "leave":
                audit_rows.append([BATCH_ID, employee_id, "assignment", "disabled", "推演退出月", None, month.isoformat(), month.isoformat()])
            assignments.append([employee_id, month.isoformat(), team, None, "left", change, 1])
        previous = allocated

    execute("DELETE FROM workforce_update_logs WHERE batch_id=" + quote(BATCH_ID))
    execute("DELETE FROM workforce_import_batches WHERE batch_id=" + quote(BATCH_ID))
    execute("DELETE FROM workforce_assignments WHERE employee_id IN (SELECT employee_id FROM workforce_people WHERE source_kind='user_list_export')")
    copy_rows("workforce_assignments", ["employee_id", "effective_month", "delivery_team", "project", "employment_status", "change_type", "fte"], assignments)
    execute("INSERT INTO workforce_import_batches (batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note) VALUES (" + quote(BATCH_ID) + "," + quote(SOURCE.name) + "," + str(len(directory)) + "," + str(len(assignments)) + ",0,0,'delivery_capacity_projection','基于真实用户目录推演 2024-01 至 2026-04：创建时间作为入职月、禁用账号修改时间作为推演退出月；交付团队人数按当月完成故事点与限幅后的百人天吞吐量计算，其他人员归入组织支持。')")
    copy_rows("workforce_update_logs", ["batch_id", "employee_id", "entity_type", "action_type", "field_name", "before_value", "after_value", "effective_month"], audit_rows)
    delivery_people = sum(1 for row in assignments if row[4] == "active" and row[2] != SUPPORT_TEAM)
    print(f"Projected {len(assignments)} monthly records, {delivery_people} delivery-capacity assignments and {len(audit_rows)} changes.")


if __name__ == "__main__":
    main()
