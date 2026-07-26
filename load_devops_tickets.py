"""Load the supplied Jira DevOps HTML/XLS export into fact and EAV tables."""
import csv
import json
import os
import subprocess
import tempfile

import pandas as pd

ROOT = os.path.dirname(__file__)
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
SOURCE = '/Users/xuchenfei/Documents/咨询/百度云同步盘/#网盘同步资料/聚科联诚Service Offering/2026沃尔沃重要文件/Jira 2026-04-30T09_24_43+0800 devops工单.xls'


def clean(value):
    return '' if pd.isna(value) else str(value).strip()


def read_source(path):
    # Jira's .xls export is an UTF-8 HTML workbook, not an OLE Excel binary.
    frame = pd.read_html(path, encoding='utf-8')[0]
    frame.columns = [clean(value) for value in frame.iloc[0]]
    return frame.iloc[1:].copy()


def timestamp(value):
    parsed = pd.to_datetime(value, errors='coerce')
    return '' if pd.isna(parsed) else parsed.strftime('%Y-%m-%d %H:%M:%S')


def main():
    subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-f', os.path.join(ROOT, 'meeting_schema.sql')], check=True)
    frame = read_source(SOURCE).fillna('')
    rows = []
    for _, row in frame.iterrows():
        value = lambda key: clean(row.get(key, ''))
        ticket_id = value('Key')
        created_at = timestamp(row.get('Created'))
        if not ticket_id or not created_at:
            continue
        raw = {str(key): clean(item) for key, item in row.items()}
        rows.append([ticket_id, value('环境'), value('交付团队'), value('Issue Type'), value('Status'), value('Project'),
                     value('Priority'), value('Assignee'), value('Reporter'), value('Sprint'), value('Summary'),
                     value('Description'), created_at, timestamp(row.get('Updated')), timestamp(row.get('Resolved')),
                     json.dumps(raw, ensure_ascii=False)])
    columns = ['ticket_id','environment','delivery_team','issue_type','status','project','priority','assignee','reporter','sprint','summary','description','created_at','updated_at','resolved_at','raw_data']
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', suffix='.csv', delete=False) as output:
        path = output.name
        writer = csv.writer(output); writer.writerow(columns); writer.writerows(rows)
    try:
        subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-c', 'TRUNCATE devops_tickets;'], check=True)
        copy = "\\copy devops_tickets (" + ','.join(columns) + ") FROM '" + path.replace("'", "''") + "' WITH (FORMAT csv, HEADER true)"
        subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-c', copy], check=True)
        subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-c', 'SELECT refresh_devops_ticket_eav();'], check=True)
    finally:
        os.unlink(path)
    print(f'Loaded {len(rows)} DevOps tickets and refreshed devops_ticket_eav.')


if __name__ == '__main__':
    main()
