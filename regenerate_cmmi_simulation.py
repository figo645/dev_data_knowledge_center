#!/usr/bin/env python3
"""Regenerate CMMI simulation facts from the supplied meeting and knowledge ledgers."""
import csv
import hashlib
import os
import re
import subprocess
import uuid
from datetime import date, datetime
from pathlib import Path

import pandas as pd

DB = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
MEETING_LEDGER = Path('/Users/xuchenfei/Downloads/2026年4-7月会议CMMI3.0评估台账（最终版）.xlsx')
KNOWLEDGE_LEDGER = Path('/Users/xuchenfei/Downloads/沃尔沃数字化研发知识库治理台账.xlsx')
MEETING_OUTPUT = Path('/private/tmp/cmmi_meeting_records.csv')
DELIVERABLE_OUTPUT = Path('/private/tmp/cmmi_deliverable_evidence.csv')
ORGANIZATION = '沃尔沃数字化研发'
MONTHS = [date(year, month, 1) for year in range(2024, 2027) for month in range(1, 13)
          if date(year, month, 1) <= date(2026, 4, 1)]


def query(sql):
    result = subprocess.run([PSQL, DB, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []


def stable_number(*parts):
    return int(hashlib.sha256('|'.join(map(str, parts)).encode()).hexdigest()[:12], 16)


def clean_text(value):
    return '' if value is None or pd.isna(value) else str(value).strip()


def scale_ten_to_five(value, allow_zero=False):
    score = pd.to_numeric(value, errors='coerce')
    if pd.isna(score): return 0.0 if allow_zero else 1.0
    return round(max(0 if allow_zero else 1, min(5, float(score) / 2)), 1)


def scale_hundred_to_five(value):
    score = pd.to_numeric(value, errors='coerce')
    if pd.isna(score): return 0.0
    return round(max(0, min(5, float(score) / 20)), 2)


def action_count(value):
    text = clean_text(value)
    if not text or '无行动项' in text or '未生成' in text: return 0
    bullets = re.findall(r'(?:^|\n)\s*(?:[-*]|\d+[.、])\s*', text)
    return max(1, len(bullets))


def active_team_months():
    rows = query("""
      WITH active_teams AS (
        SELECT period_start, dimension_value AS delivery_team, metric_value AS story_points
        FROM metric_eav
        WHERE time_grain='month' AND period_start BETWEEN '2024-01-01' AND '2026-04-01' AND dimension_type='team'
          AND metric_key='delivery_completed_story_points' AND metric_value>0
      ), projects AS (
        SELECT date_trunc('month', resolved_at)::date AS period_start, coalesce(nullif(delivery_team,''),'未分配交付团队') AS delivery_team,
          coalesce(nullif(project,''),'未分配项目集') AS project, count(*) AS issue_count,
          row_number() OVER (PARTITION BY date_trunc('month', resolved_at)::date, coalesce(nullif(delivery_team,''),'未分配交付团队') ORDER BY count(*) DESC, coalesce(nullif(project,''),'未分配项目集')) AS seq
        FROM jira_issues WHERE resolved_at >= '2024-01-01' AND resolved_at < '2026-05-01'
        GROUP BY 1,2,3
      )
      SELECT a.period_start, a.delivery_team, coalesce(p.project,'未分配项目集') AS project, coalesce(s.sa_name,'未映射 SA') AS sa_name
      FROM active_teams a
      LEFT JOIN projects p ON p.period_start=a.period_start AND p.delivery_team=a.delivery_team AND p.seq=1
      LEFT JOIN sa_team_assignments s ON s.delivery_team=a.delivery_team AND s.quarter_start=date_trunc('quarter',a.period_start)::date
      ORDER BY a.period_start, a.delivery_team
    """)
    if not rows: raise RuntimeError('未找到 2024-01 至 2026-04 的有效 Jira 交付团队，无法安全投射会议台账。')
    return rows


def meeting_templates():
    frame = pd.read_excel(MEETING_LEDGER, sheet_name='会议评估记录', dtype=object)
    templates = []
    for index, item in frame.iterrows():
        raw_occurred = item['会议日期时间']
        occurred = pd.to_datetime(raw_occurred, errors='coerce')
        if pd.isna(occurred): occurred = pd.to_datetime(raw_occurred, unit='ms', errors='coerce')
        if pd.isna(occurred): raise ValueError(f'会议台账第 {index + 2} 行日期无效。')
        source_title = clean_text(item.get('会议主题')) or '未命名会议'
        duration = pd.to_numeric(item.get('会议时长'), errors='coerce')
        templates.append({
            'source_index': index + 1, 'source_occurred': occurred,
            'meeting_type': clean_text(item.get('会议类型')) or '其他专项会议', 'title': source_title,
            'duration_minutes': max(1, int(duration) if not pd.isna(duration) else 1),
            'quality_score': scale_ten_to_five(item.get('会议质量等级')),
            'risk_score': scale_ten_to_five(item.get('风险等级'), allow_zero=True),
            'cmmi_score': scale_ten_to_five(item.get('合规程度')),
            'action_item_count': action_count(item.get('行动项')),
        })
    return templates


def meeting_records(active_rows):
    templates = meeting_templates()
    records = []
    for row in active_rows:
        month = datetime.fromisoformat(row['period_start'])
        seed = stable_number(row['period_start'], row['delivery_team'], row['project'])
        # A delivery team normally has its agile ceremony cadence plus topic-specific
        # collaboration. Preserve the supplied ledger's score distribution while
        # projecting 5-7 distinct meetings, rather than one sampled row per month.
        record_count = 5 + (1 if seed % 3 == 0 else 0) + (1 if seed % 7 == 0 else 0)
        for index in range(record_count):
            template = templates[(seed + index * 17) % len(templates)]
            source_time = template['source_occurred']
            occurred = month.replace(day=2 + ((seed + index * 4) % 23), hour=source_time.hour,
                                    minute=source_time.minute, second=0)
            records.append({
                'meeting_id': f"sim-{month:%Y%m}-{stable_number(row['delivery_team'], row['project'], template['source_index'], index):x}",
                'occurred_at': occurred.strftime('%Y-%m-%d %H:%M:%S'),
                'delivery_team': row['delivery_team'], 'project': row['project'], 'sa_name': row['sa_name'],
                'meeting_type': template['meeting_type'], 'title': template['title'], 'duration_minutes': template['duration_minutes'],
                'quality_score': template['quality_score'], 'risk_score': template['risk_score'], 'cmmi_score': template['cmmi_score'],
                'action_item_count': template['action_item_count'], 'source_kind': 'simulated_from_review_ledger',
                'source_template_title': template['title'], 'source_file': MEETING_LEDGER.name,
                'simulation_note': ('会议 CMMI3.0 台账的评分、类型、时长与行动项作为评分模板，投射到当月有有效 Jira 故事点的团队。'
                    '每个有效团队月份按稳定的 5-7 条会议节奏生成，构建 2024-01 至 2026-04 的可比较模拟时间序列；'
                    '不把台账中的个人主办人误作交付团队。'),
            })
    return records


def deliverable_records():
    frame = pd.read_excel(KNOWLEDGE_LEDGER, sheet_name='知识资产台账', dtype=object)
    records = []
    for _, item in frame.iterrows():
        asset_id = clean_text(item.get('知识唯一ID'))
        if not asset_id: continue
        completeness = scale_hundred_to_five(item.get('内容完整性得分'))
        traceability = scale_hundred_to_five(item.get('内容规范性得分'))
        lifecycle = clean_text(item.get('知识生命周期状态'))
        review_status = '已评审' if lifecycle == '稳定' else ('待复核' if lifecycle == '待更新' else '待评审')
        artifact_type = ' · '.join(part for part in [clean_text(item.get('一级文档类型')), clean_text(item.get('二级细分文档子类型')), clean_text(item.get('归属CMMI过程域'))] if part)
        records.append({
            'upload_id': 'knowledge_ledger_actual_baseline', 'evidence_date': date.today().isoformat(),
            'organization': ORGANIZATION, 'delivery_team': '', 'project': clean_text(item.get('归属产品线/项目')), 'architect': '',
            'artifact_type': artifact_type or '知识资产', 'artifact_name': clean_text(item.get('知识名称')) or asset_id,
            'version': f"真实资产导入 {date.today():%Y-%m-%d}", 'owner_name': clean_text(item.get('责任Owner')) or clean_text(item.get('创建人')),
            'review_status': review_status, 'completeness_score': completeness, 'traceability_score': traceability,
            'evidence_link': f"knowledge-ledger:{asset_id}", 'source_date_known': False,
            'temporal_note': '源知识库台账未提供创建/更新日期；作为当前真实组织级资产基线，不用于证明历史月份的产出物状态。',
        })
    return records


def write_csv(path, fields, rows):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(rows)


def main():
    if not MEETING_LEDGER.exists() or not KNOWLEDGE_LEDGER.exists():
        raise SystemExit('缺少指定的会议或知识库台账。')
    active_rows = active_team_months()
    meetings = meeting_records(active_rows)
    deliverables = deliverable_records()
    meeting_fields = ['meeting_id','occurred_at','delivery_team','project','sa_name','meeting_type','title','duration_minutes','quality_score','risk_score','cmmi_score','action_item_count','source_kind','source_template_title','source_file','simulation_note']
    deliverable_fields = ['upload_id','evidence_date','organization','delivery_team','project','architect','artifact_type','artifact_name','version','owner_name','review_status','completeness_score','traceability_score','evidence_link','source_date_known','temporal_note']
    write_csv(MEETING_OUTPUT, meeting_fields, meetings)
    write_csv(DELIVERABLE_OUTPUT, deliverable_fields, deliverables)
    upload_id = 'knowledge_ledger_actual_baseline'
    commands = [
        'BEGIN;',
        'TRUNCATE meeting_records, meeting_metric_eav RESTART IDENTITY;',
        'DELETE FROM meeting_cmmi_assessment_snapshots;',
        'DELETE FROM meeting_cmmi_assessment_jobs;',
        "DELETE FROM cmmi_deliverable_evidence WHERE upload_id IN ('simulation_knowledge_baseline_2026','knowledge_ledger_actual_baseline');",
        "DELETE FROM cmmi_evidence_uploads WHERE upload_id IN ('simulation_knowledge_baseline_2026','knowledge_ledger_actual_baseline');",
        f"INSERT INTO cmmi_evidence_uploads (upload_id,evidence_type,source_filename,row_count,columns) VALUES ('{upload_id}','deliverable','{KNOWLEDGE_LEDGER.name}',{len(deliverables)},'[\"知识唯一ID\",\"内容完整性得分\",\"内容规范性得分\",\"归属CMMI过程域\"]'::jsonb);",
        'COMMIT;',
    ]
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', ' '.join(commands)], check=True)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', f"\\copy meeting_records ({', '.join(meeting_fields)}) FROM '{MEETING_OUTPUT}' WITH (FORMAT csv, HEADER true)"], check=True)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', f"\\copy cmmi_deliverable_evidence ({', '.join(deliverable_fields)}) FROM '{DELIVERABLE_OUTPUT}' WITH (FORMAT csv, HEADER true)"], check=True)
    subprocess.run([PSQL, DB, '-v', 'ON_ERROR_STOP=1', '-c', 'SELECT refresh_meeting_metric_eav()'], check=True)
    print(f'Generated {len(meetings)} meeting records from {MEETING_LEDGER.name}.')
    print(f'Generated {len(deliverables)} organization deliverable snapshots from {KNOWLEDGE_LEDGER.name}.')


if __name__ == '__main__': main()
