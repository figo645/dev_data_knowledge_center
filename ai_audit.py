import json, os, subprocess, time, uuid

DB=os.getenv('DATABASE_URL','postgresql://127.0.0.1:55432/jira_delivery_metrics'); PSQL=os.getenv('PSQL_BIN','/opt/homebrew/bin/psql')
def _lit(v): return "'"+str(v).replace("'","''")+"'"
def estimate(text): return max(1,(len(str(text or ''))+3)//4) if text else 0
def log_usage(feature, provider, model, prompt, output, elapsed, status, entry='chart_analysis', request_id=None):
    rid=request_id or 'llm_'+uuid.uuid4().hex
    i,o=estimate(prompt),estimate(output)
    sql=f"INSERT INTO llm_usage_logs(request_id,feature_code,entry_point,model_provider,model_name,input_tokens,output_tokens,total_tokens,latency_ms,status,metadata) VALUES ({_lit(rid)},{_lit(feature)},{_lit(entry)},{_lit(provider)},{_lit(model)},{i},{o},{i+o},{int(elapsed)},{_lit(status)},'{{}}'::jsonb)"
    subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c',sql],capture_output=True)
    return rid
def log_workflow(context, status, elapsed, provider):
    rid='wf_'+uuid.uuid4().hex; steps=[{'id':'metric_snapshot','status':'done'},{'id':'benchmark','status':'done'},{'id':'model_synthesis','status':status},{'id':'result','status':'done'}]
    safe={k:context.get(k) for k in ('subject','period','throughput','defects','rank','score')}
    sql=f"INSERT INTO agent_workflow_runs(run_id,workflow_id,entry_point,status,elapsed_ms,steps,context) VALUES ({_lit(rid)},'delivery_efficiency_insight','chart_analysis',{_lit(status)},{int(elapsed)},{_lit(json.dumps(steps))}::jsonb,{_lit(json.dumps(safe,ensure_ascii=False))}::jsonb)"
    subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c',sql],capture_output=True)
