import json, os, subprocess, time, uuid

DB=os.getenv('DATABASE_URL','postgresql:///jira_delivery_metrics?host=/tmp&port=5432'); PSQL=os.getenv('PSQL_BIN','/opt/homebrew/bin/psql')
def _lit(v): return "'"+str(v).replace("'","''")+"'"
def estimate(text): return max(1,(len(str(text or ''))+3)//4) if text else 0
def log_usage(feature, provider, model, prompt, output, elapsed, status, entry='chart_analysis', request_id=None):
    rid=request_id or 'llm_'+uuid.uuid4().hex
    i,o=estimate(prompt),estimate(output)
    sql=f"INSERT INTO llm_usage_logs(request_id,feature_code,entry_point,model_provider,model_name,input_tokens,output_tokens,total_tokens,latency_ms,status,metadata) VALUES ({_lit(rid)},{_lit(feature)},{_lit(entry)},{_lit(provider)},{_lit(model)},{i},{o},{i+o},{int(elapsed)},{_lit(status)},'{{}}'::jsonb)"
    subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c',sql],capture_output=True)
    return rid
def log_workflow(context, status, elapsed, provider):
    kind=str(context.get('assessment_kind') or '')
    workflow_map={
        'meeting_cmmi': ('cmmi_pa_screening', 'cmmi_assessment', [{'id':'evidence_collection','status':'done'},{'id':'pa_gap_mapping','status':'done'},{'id':'expert_reasoning','status':status},{'id':'snapshot_persistence','status':'done'}]),
        'knowledge_ingestion': ('knowledge_ingestion', 'knowledge_graph', [{'id':'source_parsing','status':'done'},{'id':'structure_extraction','status':status},{'id':'vector_indexing','status':'done'}]),
        'knowledge_relationship_rebuild': ('knowledge_relationship_rebuild', 'knowledge_graph', [{'id':'candidate_selection','status':'done'},{'id':'semantic_reasoning','status':status},{'id':'edge_validation','status':'done'}]),
        'stella_research': ('stella_research', 'stella_research', [{'id':'intent_routing','status':'done'},{'id':'fact_collection','status':'done'},{'id':'model_synthesis','status':status},{'id':'knowledge_save','status':'done'}]),
    }
    workflow_id, entry, steps = workflow_map.get(kind, ('delivery_efficiency_insight', 'chart_analysis', [{'id':'metric_snapshot','status':'done'},{'id':'benchmark','status':'done'},{'id':'model_synthesis','status':status},{'id':'result','status':'done'}]))
    rid='wf_'+uuid.uuid4().hex
    safe={k:context.get(k) for k in ('subject','period','throughput','defects','rank','score')}
    sql=f"INSERT INTO agent_workflow_runs(run_id,workflow_id,entry_point,status,elapsed_ms,steps,context) VALUES ({_lit(rid)},{_lit(workflow_id)},{_lit(entry)},{_lit(status)},{int(elapsed)},{_lit(json.dumps(steps))}::jsonb,{_lit(json.dumps(safe,ensure_ascii=False))}::jsonb)"
    subprocess.run([PSQL,DB,'-v','ON_ERROR_STOP=1','-c',sql],capture_output=True)
