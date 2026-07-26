#!/usr/bin/env python3
"""Create clearly labelled simulated delivery-meeting records from the Feishu review ledger."""
import csv
import hashlib
import os
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

DB = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
LEDGER = Path('/Users/xuchenfei/Downloads/2026年4-7月会议纪要评审台账.xlsx')
OUTPUT = Path('/private/tmp/meeting_records.csv')
TYPES = ('敏捷例会', '业务沟通会议', 'Scrum of Scrums', '技术架构会议', 'Sprint Planning', 'Grooming', 'Retro', 'Review')
DURATIONS = {'敏捷例会': 30, '业务沟通会议': 60, 'Scrum of Scrums': 45, '技术架构会议': 75, 'Sprint Planning': 90, 'Grooming': 60, 'Retro': 60, 'Review': 60}

def query(sql):
    result = subprocess.run([PSQL, DB, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines()))

def stable_number(*parts):
    return int(hashlib.sha256('|'.join(map(str, parts)).encode()).hexdigest()[:12], 16)

def template_rows():
    data = pd.read_excel(LEDGER).fillna('')
    rows = []
    for _, item in data.iterrows():
        actions = len(re.findall(r'(\[待办\]|待办)', str(item['行动项'])))
        rows.append({
            'title': str(item['会议主题']).strip() or '未命名会议',
            'quality': float(item['会议质量等级（1-5分）']),
            'risk': float(item['风险等级（1-5分）']),
            'cmmi': float(item['CMMI合规程度（1-5分）']),
            'actions': actions,
        })
    return rows

def active_team_months():
    return query("""
      WITH points AS (
        SELECT period_start, dimension_value AS delivery_team, metric_value AS story_points
        FROM metric_eav WHERE time_grain='month' AND dimension_type='team'
          AND metric_key='delivery_completed_story_points' AND metric_value>0
      ), projects AS (
        SELECT date_trunc('month', resolved_at)::date AS period_start,
          coalesce(nullif(delivery_team,''),'未分配交付团队') AS delivery_team,
          coalesce(nullif(project,''),'未分配项目集') AS project,
          count(*) AS issue_count,
          row_number() OVER (PARTITION BY date_trunc('month', resolved_at)::date, coalesce(nullif(delivery_team,''),'未分配交付团队') ORDER BY count(*) DESC, coalesce(nullif(project,''),'未分配项目集')) AS seq
        FROM jira_issues WHERE resolved_at IS NOT NULL GROUP BY 1,2,3
      )
      SELECT p.period_start, p.delivery_team, p.story_points, coalesce(pr.project,'未分配项目集') AS project,
        coalesce(a.sa_name,'未映射 SA') AS sa_name
      FROM points p LEFT JOIN projects pr ON pr.period_start=p.period_start AND pr.delivery_team=p.delivery_team AND pr.seq=1
      LEFT JOIN sa_team_assignments a ON a.delivery_team=p.delivery_team AND a.quarter_start=date_trunc('quarter',p.period_start)::date
      WHERE p.period_start BETWEEN '2024-01-01' AND '2026-04-01'
      ORDER BY p.period_start, p.delivery_team
    """)

def meeting_types(row):
    types = ['敏捷例会', 'Sprint Planning', 'Grooming', 'Retro', 'Review']
    seed = stable_number(row['period_start'], row['delivery_team'])
    if seed % 2 == 0: types.append('业务沟通会议')
    if seed % 3 == 0: types.append('技术架构会议')
    return types

def build_records():
    templates = template_rows()
    records = []
    for row in active_team_months():
        month = datetime.fromisoformat(row['period_start'])
        for index, meeting_type in enumerate(meeting_types(row)):
            key = stable_number(row['period_start'], row['delivery_team'], meeting_type)
            template = templates[key % len(templates)]
            day = 2 + key % 23
            hour = 9 + (key // 23) % 8
            occurred = month.replace(day=min(day, 28), hour=hour, minute=(key // 7) % 4 * 15) + timedelta(days=index % 3)
            records.append({
                'meeting_id': f"sim-{month:%Y%m}-{key:x}", 'occurred_at': occurred.isoformat(sep=' '),
                'delivery_team': row['delivery_team'], 'project': row['project'], 'sa_name': row['sa_name'],
                'meeting_type': meeting_type, 'title': f"{row['delivery_team']} · {meeting_type}",
                'duration_minutes': DURATIONS[meeting_type], 'quality_score': template['quality'], 'risk_score': template['risk'],
                'cmmi_score': template['cmmi'], 'action_item_count': template['actions'],
                'source_kind': 'simulated_from_review_ledger', 'source_template_title': template['title'],
                'source_file': LEDGER.name,
                'simulation_note': '基于会议纪要评审台账的质量/风险/合规分布，按当月有效交付团队、主项目与季度 SA 映射确定。',
            })
    # Add an SA-level Scrum of Scrums only when the architect has active mapped teams that month.
    sa_months = {}
    for row in active_team_months():
        if row['sa_name'] != '未映射 SA': sa_months.setdefault((row['period_start'], row['sa_name']), row)
    for (period, sa_name), row in sa_months.items():
        key = stable_number(period, sa_name, 'Scrum of Scrums'); template = templates[key % len(templates)]; month = datetime.fromisoformat(period)
        records.append({'meeting_id':f"sim-sos-{month:%Y%m}-{key:x}", 'occurred_at':month.replace(day=18, hour=15, minute=0).isoformat(sep=' '),
            'delivery_team':row['delivery_team'], 'project':row['project'], 'sa_name':sa_name, 'meeting_type':'Scrum of Scrums',
            'title':f"{sa_name} · Scrum of Scrums", 'duration_minutes':DURATIONS['Scrum of Scrums'], 'quality_score':template['quality'], 'risk_score':template['risk'], 'cmmi_score':template['cmmi'], 'action_item_count':template['actions'],
            'source_kind':'simulated_from_review_ledger', 'source_template_title':template['title'], 'source_file':LEDGER.name,
            'simulation_note':'基于会议纪要评审台账的质量/风险/合规分布，按当月有效交付团队、主项目与季度 SA 映射确定。'})
    return records

def main():
    if not LEDGER.exists(): raise SystemExit(f'会议台账不存在：{LEDGER}')
    records = build_records()
    fields = ['meeting_id','occurred_at','delivery_team','project','sa_name','meeting_type','title','duration_minutes','quality_score','risk_score','cmmi_score','action_item_count','source_kind','source_template_title','source_file','simulation_note']
    with OUTPUT.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(records)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', 'TRUNCATE meeting_records'], check=True)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', f"\\copy meeting_records ({', '.join(fields)}) FROM '{OUTPUT}' WITH (FORMAT csv, HEADER true)"], check=True)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', 'SELECT refresh_meeting_metric_eav()'], check=True)
    print(f'Generated {len(records)} simulated meeting records.')

if __name__ == '__main__': main()
