"""Project the current SA workbook mapping onto active Jira teams by quarter."""
import csv, os, re, subprocess
from pathlib import Path
import pandas as pd

DB=os.getenv('DATABASE_URL','postgresql://127.0.0.1:55432/jira_delivery_metrics')
PSQL=os.getenv('PSQL_BIN','/opt/homebrew/bin/psql')
WORKBOOK=Path('/Users/xuchenfei/PycharmProjects/MyNorthstarPyService/metrics_analysis/SA_teams_mapping_v38.xlsx')

def norm(v): return re.sub(r'[^0-9a-z\u4e00-\u9fff]','',str(v).lower()).replace('中台销售','销售中台')
def query(sql):
 r=subprocess.run([PSQL,DB,'--csv','-v','ON_ERROR_STOP=1','-c',sql],capture_output=True,text=True,check=True)
 return list(csv.DictReader(r.stdout.splitlines()))
def copy(table, fields, rows):
 f=Path('/private/tmp')/(table+'.csv')
 with f.open('w',newline='',encoding='utf-8') as out:
  w=csv.DictWriter(out,fieldnames=fields);w.writeheader();w.writerows(rows)
 subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c',f'TRUNCATE {table};'],check=True)
 subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c',f"\\copy {table} ({', '.join(fields)}) FROM '{f}' WITH (FORMAT csv, HEADER true)"],check=True);f.unlink()

def main():
 seeds=pd.read_excel(WORKBOOK).fillna('')
 seeds=seeds[(seeds['是否活跃']=='是') & (seeds['负责SA']!='无负责人')]
 seed_rows=[{'source_code':str(r.code),'seed_team':r.team,'vendor':r.vendor,'project_group':r.project_group,'sa_name':r['负责SA'],'is_active':'true','source_file':WORKBOOK.name} for _,r in seeds.iterrows()]
 copy('sa_team_mapping_seed',['source_code','seed_team','vendor','project_group','sa_name','is_active','source_file'],seed_rows)
 activity=query("""SELECT period_start, dimension_value AS delivery_team, metric_value AS points FROM metric_eav
 WHERE time_grain='quarter' AND dimension_type='team' AND metric_key='delivery_completed_story_points' AND metric_value>0
 AND period_start BETWEEN '2024-01-01' AND '2026-04-01'""")
 # A candidate needs a strong name match. Conflicting SA matches are intentionally left unassigned.
 seed_info=[(norm(r.team),r.team,r['负责SA']) for _,r in seeds.iterrows()]
 candidates=[]
 for row in activity:
  team_norm=norm(row['delivery_team']); matches=[s for s in seed_info if s[0] and (s[0] in team_norm or team_norm.endswith(s[0]))]
  if not matches: continue
  best=max(len(s[0]) for s in matches); matches=[s for s in matches if len(s[0])==best]
  if len({s[2] for s in matches})!=1: continue
  candidates.append({**row,'seed_team':matches[0][1],'sa_name':matches[0][2]})
 quarters=sorted({x['period_start'] for x in candidates}); assignments=[]; previous={}
 for quarter in quarters:
  year=int(quarter[:4]); capacity=3 if year==2024 else 5 if year==2025 else 8
  by_sa={}
  for c in candidates:
   if c['period_start']==quarter: by_sa.setdefault(c['sa_name'],[]).append(c)
  for sa, rows in by_sa.items():
   prior=previous.get(sa,set()); rows.sort(key=lambda x:(x['delivery_team'] not in prior,-float(x['points']),x['delivery_team']))
   selected=rows[:capacity]; previous[sa]={x['delivery_team'] for x in selected}
   q=pd.Timestamp(quarter); end=(q+pd.offsets.QuarterEnd(0)).date().isoformat()
   for x in selected: assignments.append({'quarter_start':quarter,'quarter_end':end,'sa_name':sa,'delivery_team':x['delivery_team'],'seed_team':x['seed_team'],'mapping_method':'normalized_name_with_capacity_projection','confidence':'0.900'})
 copy('sa_team_assignments',['quarter_start','quarter_end','sa_name','delivery_team','seed_team','mapping_method','confidence'],assignments)
 subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c','SELECT refresh_sa_metric_eav()'],check=True)
 print(f'Loaded {len(seed_rows)} active seed rows and projected {len(assignments)} quarterly SA-team assignments.')
if __name__=='__main__': main()
