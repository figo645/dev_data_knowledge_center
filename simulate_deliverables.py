#!/usr/bin/env python3
"""Create dated, clearly labeled organization deliverable simulation evidence.

Existing uploaded evidence is intentionally untouched. The rows created here are
kept under a dedicated upload id so they can be regenerated or removed safely.
"""
import csv
import hashlib
import os
import subprocess
from datetime import date
from pathlib import Path

DB = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
UPLOAD_ID = 'simulation_deliverable_timeline_2024_2026'
OUTPUT = Path('/private/tmp/cmmi_simulated_deliverables.csv')
FIELDS = ['upload_id', 'evidence_date', 'organization', 'delivery_team', 'project', 'architect',
          'artifact_type', 'artifact_name', 'version', 'owner_name', 'review_status',
          'completeness_score', 'traceability_score', 'evidence_link', 'source_date_known', 'temporal_note']
TYPES = [
    ('架构设计与技术方案', 'TS'), ('需求规格与追溯记录', 'RDM'), ('质量评审与验证记录', 'PQA / VV'),
    ('过程资产与交付模板', 'MPA / PCM'), ('风险与复盘记录', 'MRO / CAR'), ('交付计划与度量报告', 'PLAN / MPM'),
]


def stable_number(*parts):
    text = '|'.join(map(str, parts)).encode('utf-8')
    return int(hashlib.sha256(text).hexdigest()[:12], 16)


def query(sql):
    result = subprocess.run([PSQL, DB, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql],
                            text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []


def active_team_months():
    return query("""
      WITH timeline AS (
        SELECT date '2024-01-01' AS start_month, max(period_start) AS end_month
        FROM metric_eav
        WHERE time_grain='month' AND dimension_type='team'
          AND metric_key='delivery_completed_story_points' AND metric_value > 0
          AND period_start >= date '2024-01-01'
      ), active AS (
        SELECT period_start, dimension_value AS delivery_team
        FROM metric_eav CROSS JOIN timeline
        WHERE time_grain='month' AND dimension_type='team'
          AND metric_key='delivery_completed_story_points' AND metric_value > 0
          AND period_start BETWEEN timeline.start_month AND timeline.end_month
          AND dimension_value <> '未分配交付团队'
      ), project_rank AS (
        SELECT date_trunc('month', resolved_at)::date AS period_start,
          coalesce(nullif(delivery_team,''),'未分配交付团队') AS delivery_team,
          coalesce(nullif(project,''),'未分配项目集') AS project,
          row_number() OVER (PARTITION BY date_trunc('month', resolved_at)::date,
            coalesce(nullif(delivery_team,''),'未分配交付团队') ORDER BY count(*) DESC,
            coalesce(nullif(project,''),'未分配项目集')) AS rank
        FROM jira_issues CROSS JOIN timeline
        WHERE resolved_at >= timeline.start_month
          AND resolved_at < timeline.end_month + interval '1 month'
        GROUP BY 1,2,3
      )
      SELECT active.period_start, active.delivery_team, coalesce(project_rank.project,'未分配项目集') AS project,
        coalesce(sa.sa_name,'未映射 SA') AS architect
      FROM active
      LEFT JOIN project_rank ON project_rank.period_start=active.period_start
        AND project_rank.delivery_team=active.delivery_team AND project_rank.rank=1
      LEFT JOIN sa_team_assignments sa ON sa.delivery_team=active.delivery_team
        AND sa.quarter_start=date_trunc('quarter', active.period_start)::date
      ORDER BY active.period_start, active.delivery_team
    """)


def records(rows):
    output = []
    for row in rows:
        seed = stable_number(row['period_start'], row['delivery_team'], row['project'])
        # Increase the evidence cadence gradually as the organization grows.
        year = int(row['period_start'][:4])
        count = 1 + (seed % (2 if year == 2024 else 3))
        for index in range(count):
            kind, domain = TYPES[(seed + index * 11) % len(TYPES)]
            day = 3 + ((seed + index * 7) % 24)
            completeness = round(3.2 + ((seed + index * 3) % 17) / 10, 1)
            traceability = round(3.1 + ((seed + index * 5) % 18) / 10, 1)
            reviewed = (seed + index) % 5 != 0
            evidence_date = date.fromisoformat(row['period_start']).replace(day=day)
            output.append({
                'upload_id': UPLOAD_ID, 'evidence_date': evidence_date.isoformat(), 'organization': '沃尔沃数字化研发',
                'delivery_team': row['delivery_team'], 'project': row['project'], 'architect': row['architect'],
                'artifact_type': f'{kind} · {domain}',
                'artifact_name': f"{row['delivery_team']} {evidence_date:%Y-%m} {kind} #{index + 1}",
                'version': f'v{evidence_date:%Y.%m}.{index + 1}', 'owner_name': row['architect'],
                'review_status': '已评审' if reviewed else '待复核',
                'completeness_score': completeness, 'traceability_score': traceability,
                'evidence_link': f'simulation:deliverable:{evidence_date:%Y%m}:{seed:x}:{index + 1}',
                'source_date_known': 'true',
        'temporal_note': '模拟数据：依据当月存在有效 Jira 故事点的团队、主项目集和季度 SA 映射生成，仅用于研发效能时间线趋势和交互演示，不作为审计或真实 CMMI 证据。',
            })
    return output


def main():
    source = active_team_months()
    if not source:
        raise SystemExit('未找到 2024-01 起与研发效能时间线匹配的有效团队月份，未写入模拟产出物。')
    data = records(source)
    with OUTPUT.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader(); writer.writerows(data)
    sql = " ".join([
        'BEGIN;',
        f"DELETE FROM cmmi_deliverable_evidence WHERE upload_id='{UPLOAD_ID}';",
        f"DELETE FROM cmmi_evidence_uploads WHERE upload_id='{UPLOAD_ID}';",
        f"INSERT INTO cmmi_evidence_uploads (upload_id,evidence_type,source_filename,row_count,columns) VALUES ('{UPLOAD_ID}','deliverable','simulated_deliverable_timeline_2024_2026.csv',{len(data)},'[\"simulation\",\"2024 onward through latest delivery month\",\"active Jira teams\"]'::jsonb);",
        'COMMIT;',
    ])
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', sql], check=True)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c',
                    f"\\copy cmmi_deliverable_evidence ({', '.join(FIELDS)}) FROM '{OUTPUT}' WITH (FORMAT csv, HEADER true)"], check=True)
    print(f'Inserted {len(data)} simulated dated deliverables from {len(source)} active team-months, {source[0]["period_start"]} through {source[-1]["period_start"]}; existing uploads were retained.')


if __name__ == '__main__':
    main()
