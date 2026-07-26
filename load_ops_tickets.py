"""Load the provided C/B operational ticket CSV exports into facts and EAV."""
import csv, json, os, subprocess, tempfile
import pandas as pd

ROOT = os.path.dirname(__file__)
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
SOURCES = {
    'B端': '/Users/xuchenfei/Downloads/B端运维工单系统_20260119014534_1768758334108.csv',
    'C端': '/Users/xuchenfei/Downloads/C端运维工单系统_20260119014147_1768758107807.csv',
}

def text(value):
    return '' if pd.isna(value) else str(value).strip()

def yes(value): return text(value) in {'是','超时','Y','Yes','true','True'}

def normalize(endpoint, frame):
    frame = frame.fillna('')
    rows = []
    for _, row in frame.iterrows():
        value = lambda key: text(row.get(key, ''))
        if endpoint == 'B端':
            overtime = yes(row.get('故障工单是否超时')) or yes(row.get('请求工单是否超时'))
            item = [value('工单号'), endpoint, value('创建时间'), value('优先级'), value('工单状态'), value('解决组'), value('处理人'), value('一级分类'), value('二级分类'), value('三级分类'), value('四级分类'), '', '', value('工单概述'), value('详细描述'), overtime, yes(row.get('VIP/加急'))]
        else:
            overtime = yes(row.get('五天结案是否超时')) or yes(row.get('CED是否超时'))
            item = [value('工单号'), endpoint, value('创建时间'), value('优先级'), value('工单状态'), value('解决组'), value('处理人'), value('事件分类'), value('二级分类'), value('三级分类'), value('四级分类'), value('事件类型'), value('事件来源'), value('事件简述'), '', overtime, False]
        raw = {str(key): text(val) for key, val in row.items()}
        rows.append(item + [json.dumps(raw, ensure_ascii=False)])
    return rows

def main():
    subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-f', os.path.join(ROOT, 'meeting_schema.sql')], check=True)
    all_rows = []
    for endpoint, path in SOURCES.items():
        frame = pd.read_csv(path, encoding='gb18030', dtype=object)
        all_rows.extend(normalize(endpoint, frame))
        print(f'{endpoint}: {len(frame)} tickets')
    columns = ['ticket_id','endpoint','created_at','priority','status','resolution_group','assignee','category_1','category_2','category_3','category_4','ticket_type','source_channel','summary','detail','overdue','vip','raw_data']
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', suffix='.csv', delete=False) as output:
        path = output.name; writer = csv.writer(output); writer.writerow(columns); writer.writerows(all_rows)
    try:
        subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-c', 'TRUNCATE ops_tickets;'], check=True)
        copy = "\\copy ops_tickets (" + ','.join(columns) + ") FROM '" + path.replace("'", "''") + "' WITH (FORMAT csv, HEADER true)"
        subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-c', copy], check=True)
        subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1', '-c', 'SELECT refresh_ops_ticket_eav();'], check=True)
    finally: os.unlink(path)
    print(f'Loaded {len(all_rows)} tickets and refreshed ops_ticket_eav.')

if __name__ == '__main__': main()
