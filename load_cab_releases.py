"""Load CAB change-management releases into facts and EAV."""
import csv,json,os,subprocess,tempfile
import pandas as pd
ROOT=os.path.dirname(__file__); PSQL=os.getenv('PSQL_BIN','/opt/homebrew/bin/psql'); DATABASE_URL=os.getenv('DATABASE_URL','postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
SOURCE='/Users/xuchenfei/Downloads/CAB变更管理委员会_20260119014121_1768758081257.xlsx'
def clean(v): return '' if pd.isna(v) else str(v).strip()
def stamp(v):
 p=pd.to_datetime(v,errors='coerce'); return '' if pd.isna(p) else p.strftime('%Y-%m-%d %H:%M:%S')
def yes(v): return clean(v)=='是'
def main():
 subprocess.run([PSQL,DATABASE_URL,'-v','ON_ERROR_STOP=1','-f',os.path.join(ROOT,'meeting_schema.sql')],check=True)
 df=pd.read_excel(SOURCE,dtype=object).fillna(''); rows=[]
 for _,r in df.iterrows():
  v=lambda k:clean(r.get(k,'')); release_id=v('发版序号'); created=stamp(r.get('创建时间'))
  if not release_id or not created: continue
  raw={str(k):clean(value) for k,value in r.items()}
  rows.append([release_id,created,stamp(r.get('更新时间')),v('发布类型'),v('发布分类'),v('工单阶段'),v('发版状态'),v('提交团队'),v('项目名称'),v('微服务名称/APP名称'),v('创建人'),v('发布负责人'),v('上线审核团队'),v('上线审核团队审批结果'),v('OPS审批结果'),yes(r.get('是否灰度发布')),v('Hotfix类型'),v('发版内容说明'),v('问题描述'),json.dumps(raw,ensure_ascii=False)])
 cols=['release_id','created_at','updated_at','release_type','release_category','workflow_stage','release_status','submit_team','project_name','service_name','submitter','release_owner','approver_team','online_approval_result','ops_approval_result','gray_release','hotfix_type','summary','issue_description','raw_data']
 with tempfile.NamedTemporaryFile('w',encoding='utf-8',newline='',suffix='.csv',delete=False) as out:
  path=out.name; writer=csv.writer(out); writer.writerow(cols); writer.writerows(rows)
 try:
  subprocess.run([PSQL,DATABASE_URL,'-v','ON_ERROR_STOP=1','-c','TRUNCATE cab_release_tickets;'],check=True)
  copy="\\copy cab_release_tickets ("+','.join(cols)+") FROM '"+path.replace("'","''")+"' WITH (FORMAT csv, HEADER true)"
  subprocess.run([PSQL,DATABASE_URL,'-v','ON_ERROR_STOP=1','-c',copy],check=True); subprocess.run([PSQL,DATABASE_URL,'-v','ON_ERROR_STOP=1','-c','SELECT refresh_cab_release_ticket_eav();'],check=True)
 finally: os.unlink(path)
 print(f'Loaded {len(rows)} CAB release tickets and refreshed cab_release_ticket_eav.')
if __name__=='__main__': main()
