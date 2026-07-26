import csv
import html
import hashlib
import io
import json
import os
import subprocess
import threading
import time
import uuid
import re
from queue import Queue
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import pandas as pd
from flask import Flask, Response, jsonify, render_template, request, send_file, stream_with_context
from llm_insights import (activate_model_profile, analyze, analyze_stream, delete_model_profile,
                          model_health, model_settings, save_model_profile, set_capability_provider, update_model)
from knowledge_graph import make_document, row_vector, score, seed_documents, vectorize
from stella_research import collect_facts as stella_collect_facts, options as stella_options, question_title as stella_question_title, safe_scope as stella_safe_scope

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 15 * 1024 * 1024
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")
GRAINS = {"month": "月度", "week": "周度", "quarter": "季度", "year": "年度", "sprint": "Sprint"}
DIMENSIONS = {"all": "全部", "team": "交付团队", "project": "项目集"}
CMMI_TARGET_SETTING = 'cmmi_target_maturity_level'
AI_CAPABILITY_SETTING = 'ai_capability_mode'
WORKFLOW_CATALOG = [
    {'id':'delivery_efficiency_insight','title':'交付效能智能解读','summary':'以当前图表范围为输入，生成基于指标的可验证解读。','trigger':'图表角落的智能解读按钮','nodes':[
        {'id':'metric_snapshot','title':'指标快照','settings':'读取当前筛选范围、吞吐量、缺陷率与排名。'},
        {'id':'benchmark','title':'同期基准','settings':'仅使用同范围均值、极值与历史可用指标。'},
        {'id':'model_synthesis','title':'模型生成','settings':'温度 0.1；最多 320 tokens；图表解读使用流式输出。'},
        {'id':'result','title':'结果封装','settings':'呈现现状、对比、可验证假设与下一步核查。'}]},
    {'id':'cmmi_pa_screening','title':'CMMI 3.0 PA 初筛','summary':'把组织目标映射为过程域证据覆盖与待补证信号。','trigger':'CMMI 页面“进入 PA 初筛队列”','nodes':[
        {'id':'evidence_collection','title':'证据收集','settings':'组合效能、沟通管理、组织级产出物与 CMMI 知识。'},
        {'id':'pa_gap_mapping','title':'PA 差距映射','settings':'以 Admin 设置的 L3/L4/L5 为目标，输出覆盖率而非能力定级。'},
        {'id':'expert_reasoning','title':'专家推理','settings':'温度 0.1；最多 320 tokens；后台持久化队列执行。'},
        {'id':'snapshot_persistence','title':'快照存档','settings':'保存模型、请求 ID、指标上下文与专家文本，便于复核。'}]},
    {'id':'knowledge_ingestion','title':'知识入库与结构化','summary':'解析 URL、文件、写作与语音材料，转成可检索向量知识。','trigger':'知识图谱的多模态补充入口','nodes':[
        {'id':'source_parsing','title':'来源解析','settings':'提取可读文本，保留来源、标题与原始证据边界。'},
        {'id':'structure_extraction','title':'结构化提炼','settings':'温度 0.1；最多 320 tokens；输出摘要、主题、实体与可检索知识。'},
        {'id':'vector_indexing','title':'向量索引','settings':'写入本地词项向量、元数据和来源引用。'}]},
    {'id':'knowledge_relationship_rebuild','title':'知识语义关系重组','summary':'由模型筛选跨来源候选对，只写入可审计的关系。','trigger':'知识图谱“AI 重组语义关系”','nodes':[
        {'id':'candidate_selection','title':'候选关系筛选','settings':'按跨来源词项相似度生成候选对。'},
        {'id':'semantic_reasoning','title':'语义关系判断','settings':'温度 0.1；最多 640 tokens；关系限定为支撑、风险信号、治理约束、验证证据、同主题。'},
        {'id':'edge_validation','title':'关系验证与写入','settings':'校验 JSON、置信度 0.50-0.95 与证据摘要后才写入。'}]},
    {'id':'stella_research','title':'星图智研','summary':'以固定事实路由组合交付、质量、过程与运行数据，支持多轮研究与知识存档。','trigger':'知识与智能体中的星图智研','nodes':[
        {'id':'intent_routing','title':'意图路由','settings':'关键词和用户主题选择映射到受控事实 API；不生成 SQL。'},
        {'id':'fact_collection','title':'事实采集','settings':'仅查询统一 EAV、证据台账和透明风险规则；校验团队、项目集、SA 和周期。'},
        {'id':'model_synthesis','title':'模型综合','settings':'温度 0.1；最多 520 tokens；流式输出，仅使用结构化事实。'},
        {'id':'knowledge_save','title':'知识存档','settings':'用户确认后写入可检索知识段，保留事实范围与请求 ID。'}]},
]
CMMI_JOB_QUEUE = Queue()
CMMI_QUEUE_LOCK = threading.Lock()
CMMI_WORKER_STARTED = False
KNOWLEDGE_REFRESH_QUEUE = Queue()
KNOWLEDGE_REFRESH_LOCK = threading.Lock()
KNOWLEDGE_REFRESH_WORKER_STARTED = False
KNOWLEDGE_RELATION_QUEUE = Queue()
KNOWLEDGE_RELATION_LOCK = threading.Lock()
KNOWLEDGE_RELATION_WORKER_STARTED = False
PMO_SIGNAL_CACHE = {'created_at': 0, 'value': None}
PMO_SIGNAL_CACHE_LOCK = threading.Lock()
PMO_SIGNAL_CACHE_TTL_SECONDS = 60

def sql_lit(value):
    return "'" + str(value).replace("'", "''") + "'"

def cmmi_target_level():
    """Return the organization-selected target; this is a planning target, not a rating."""
    rows = query(f"SELECT setting_value FROM metric_settings WHERE setting_key={sql_lit(CMMI_TARGET_SETTING)}")
    if not rows:
        return 3
    value = rows[0].get('setting_value')
    try:
        value = json.loads(value) if isinstance(value, str) else value
        value = int(value.get('level') if isinstance(value, dict) else value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 3
    return value if value in {3, 4, 5} else 3

def ai_capability_enabled():
    """Return the persisted global inference policy.

    A missing setting preserves the historic model-enabled behaviour; an
    explicit false value prevents every adapter call from reaching a model.
    """
    rows = query(f"SELECT setting_value FROM metric_settings WHERE setting_key={sql_lit(AI_CAPABILITY_SETTING)}")
    if not rows:
        return True
    value = rows[0].get('setting_value')
    try:
        value = json.loads(value) if isinstance(value, str) else value
        enabled = value.get('enabled') if isinstance(value, dict) else value
        return enabled if isinstance(enabled, bool) else True
    except (TypeError, ValueError, json.JSONDecodeError):
        return True

set_capability_provider(ai_capability_enabled)

def query(sql):
    result = subprocess.run([PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []

EVIDENCE_COLUMNS = {
    'communication': ['日期', '组织', '交付团队', '项目集', '架构师', '沟通类型', '干系人', '议题', '决策或行动项', '行动项状态', '风险等级', '证据链接'],
    'deliverable': ['日期', '组织', '交付团队', '项目集', '架构师', '产出物类型', '产出物名称', '版本', '责任人', '评审状态', '完整性评分', '可追溯性评分', '证据链接'],
}
WORKFORCE_IMPORT_COLUMNS = ['员工编号', '姓名', '岗位', '生效月份', '交付团队', '项目集', '人员状态', '变动类型', 'FTE', '账户动作', '账户编号', '账户名称', '账户类型', '账户状态']
WORKFORCE_IMPORT_REQUIRED = ['员工编号', '生效月份', '交付团队', '人员状态']

def normalize_cell(value):
    if value is None or pd.isna(value): return None
    value = str(value).strip()
    return value or None

def evidence_rows_from_upload(evidence_type, file):
    filename = file.filename or ''
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if extension not in {'xlsx', 'xls', 'csv'}:
        raise ValueError('仅支持 .xlsx、.xls 或 .csv 文件。')
    content = file.read()
    if not content: raise ValueError('上传文件为空。')
    try:
        if extension == 'csv':
            frame = pd.read_csv(io.BytesIO(content), dtype=object)
        else:
            frame = pd.read_excel(io.BytesIO(content), dtype=object)
    except Exception as error:
        raise ValueError(f'无法解析表格：{str(error)[:160]}') from error
    frame.columns = [str(column).strip() for column in frame.columns]
    required = EVIDENCE_COLUMNS[evidence_type]
    missing = [column for column in required if column not in frame.columns]
    if missing: raise ValueError('缺少必填列：' + '、'.join(missing))
    rows = []
    for index, source in frame[required].iterrows():
        item = {column: normalize_cell(source[column]) for column in required}
        if not any(item.values()): continue
        raw_date = item['日期']
        parsed = pd.to_datetime(raw_date, errors='coerce')
        if pd.isna(parsed): raise ValueError(f'第 {index + 2} 行的“日期”无效。')
        if not item['交付团队'] and not item['项目集'] and not item['架构师']:
            raise ValueError(f'第 {index + 2} 行至少填写交付团队、项目集或架构师之一。')
        item['日期'] = parsed.date()
        for score in ('完整性评分', '可追溯性评分'):
            if score in item and item[score] is not None:
                try: item[score] = float(item[score])
                except (TypeError, ValueError) as error: raise ValueError(f'第 {index + 2} 行的“{score}”必须为 0 至 5 的数值。') from error
                if not 0 <= item[score] <= 5: raise ValueError(f'第 {index + 2} 行的“{score}”必须介于 0 和 5。')
        rows.append(item)
    if not rows: raise ValueError('未发现可导入的有效数据行。')
    return rows, filename, required


def workforce_rows_from_upload(file):
    filename = file.filename or ''
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if extension not in {'xlsx', 'xls', 'csv'}:
        raise ValueError('仅支持 .xlsx、.xls 或 .csv 文件。')
    content = file.read()
    if not content: raise ValueError('上传文件为空。')
    try:
        if extension == 'csv':
            frame = pd.read_csv(io.BytesIO(content), dtype=object)
        else:
            sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, dtype=object)
            frame = sheets.get('员工账户导入')
            if frame is None:
                frame = next((item for item in sheets.values() if set(WORKFORCE_IMPORT_REQUIRED).issubset({str(column).strip() for column in item.columns})), None)
            if frame is None: frame = next(iter(sheets.values()))
    except Exception as error:
        raise ValueError(f'无法解析表格：{str(error)[:160]}') from error
    frame.columns = [str(column).strip() for column in frame.columns]
    missing = [column for column in WORKFORCE_IMPORT_REQUIRED if column not in frame.columns]
    if missing: raise ValueError('缺少必填列：' + '、'.join(missing))
    if len(frame) > 1000: raise ValueError('单次最多导入 1000 行。')
    rows = []
    for index, source in frame.iterrows():
        row = {column: normalize_cell(source[column]) if column in frame.columns else None for column in WORKFORCE_IMPORT_COLUMNS}
        if not any(row.values()): continue
        required_missing = [column for column in WORKFORCE_IMPORT_REQUIRED if not row[column]]
        if required_missing: raise ValueError(f'第 {index + 2} 行缺少：' + '、'.join(required_missing))
        parsed_month = pd.to_datetime(row['生效月份'], errors='coerce')
        if pd.isna(parsed_month): raise ValueError(f'第 {index + 2} 行的“生效月份”无效。')
        row['生效月份'] = parsed_month.to_period('M').to_timestamp().date()
        status = row['人员状态'].lower()
        if status not in {'active', 'left', '在岗', '离职'}: raise ValueError(f'第 {index + 2} 行的“人员状态”仅支持 在岗、离职、active 或 left。')
        row['人员状态'] = 'active' if status in {'active', '在岗'} else 'left'
        row['变动类型'] = {'入职':'hire', '转入':'transfer_in', '转出':'transfer_out', '离职':'leave', '稳定':'stable'}.get(row['变动类型'], row['变动类型'] or 'stable')
        if row['变动类型'] not in {'stable', 'hire', 'transfer_in', 'transfer_out', 'leave'}:
            raise ValueError(f'第 {index + 2} 行的“变动类型”无效。')
        try: row['FTE'] = float(row['FTE']) if row['FTE'] is not None else 1.0
        except (TypeError, ValueError) as error: raise ValueError(f'第 {index + 2} 行的 FTE 必须是 0 至 1 的数值。') from error
        if not 0 < row['FTE'] <= 1: raise ValueError(f'第 {index + 2} 行的 FTE 必须介于 0 和 1。')
        if row['账户动作'] and row['账户动作'] not in {'新增', '更新', '停用'}:
            raise ValueError(f'第 {index + 2} 行的“账户动作”仅支持 新增、更新 或 停用。')
        rows.append(row)
    if not rows: raise ValueError('未发现可导入的有效数据行。')
    return rows, filename


def persist_workforce_import(rows, filename):
    batch_id = 'workforce_' + uuid.uuid4().hex
    people = {row['employee_id']: row for row in query('SELECT employee_id,display_name,role_name,employment_start,employment_end FROM workforce_people')}
    assignments = {(row['employee_id'], row['effective_month']): row for row in query('SELECT employee_id,effective_month,delivery_team,project,employment_status,change_type,fte FROM workforce_assignments')}
    accounts = {row['account_id']: row for row in query('SELECT account_id,employee_id,account_name,account_type,account_status,created_at,deactivated_at FROM workforce_accounts')}
    statements, logs = [], []
    inserted = updated = skipped = 0

    def log(employee_id, entity_type, action_type, field_name=None, before=None, after=None, month=None):
        logs.append((employee_id, entity_type, action_type, field_name, before, after, month))

    for row in rows:
        employee_id, month = row['员工编号'], row['生效月份']
        person = people.get(employee_id)
        if not person:
            statements.append(f"INSERT INTO workforce_people (employee_id,display_name,role_name,employment_start,employment_end,source_kind) VALUES ({sql_lit(employee_id)},{sql_lit(row['姓名'] or employee_id)},{sql_lit(row['岗位'] or '未设置岗位')},{sql_lit(month)},{'NULL' if row['人员状态']=='active' else sql_lit(month)},'user_upload')")
            people[employee_id] = {'employee_id':employee_id, 'display_name':row['姓名'] or employee_id, 'role_name':row['岗位'] or '未设置岗位', 'employment_start':str(month), 'employment_end':None}
            log(employee_id, 'person', 'created', '员工', None, row['姓名'] or employee_id, month); inserted += 1
        else:
            updates = {'display_name': row['姓名'], 'role_name': row['岗位']}
            changed = False
            for field, value in updates.items():
                if value and str(person.get(field) or '') != value:
                    statements.append(f"UPDATE workforce_people SET {field}={sql_lit(value)},source_kind='user_upload' WHERE employee_id={sql_lit(employee_id)}")
                    log(employee_id, 'person', 'updated', field, person.get(field), value, month); person[field] = value; changed = True
            if changed: updated += 1
        assignment_key = (employee_id, str(month))
        assignment = assignments.get(assignment_key)
        desired = {'delivery_team':row['交付团队'], 'project':row['项目集'], 'employment_status':row['人员状态'], 'change_type':row['变动类型'], 'fte':str(row['FTE'])}
        if not assignment:
            statements.append(f"INSERT INTO workforce_assignments (employee_id,effective_month,delivery_team,project,employment_status,change_type,fte) VALUES ({sql_lit(employee_id)},{sql_lit(month)},{sql_lit(desired['delivery_team'])},{sql_lit(desired['project']) if desired['project'] else 'NULL'},{sql_lit(desired['employment_status'])},{sql_lit(desired['change_type'])},{row['FTE']})")
            assignments[assignment_key] = {**desired, 'employee_id':employee_id, 'effective_month':str(month)}
            log(employee_id, 'assignment', 'created', '月度快照', None, desired['delivery_team'], month); inserted += 1
        else:
            changed_fields = [field for field, value in desired.items() if str(assignment.get(field) or '') != str(value or '')]
            if changed_fields:
                sets = ','.join(f"{field}={sql_lit(desired[field]) if desired[field] is not None else 'NULL'}" for field in changed_fields)
                statements.append(f"UPDATE workforce_assignments SET {sets} WHERE employee_id={sql_lit(employee_id)} AND effective_month={sql_lit(month)}")
                for field in changed_fields: log(employee_id, 'assignment', 'updated', field, assignment.get(field), desired[field], month)
                assignment.update(desired); updated += 1
        if row['账户动作']:
            account_id = row['账户编号'] or f"UPL-{employee_id}-{(row['账户类型'] or '账号').upper()}"
            account = accounts.get(account_id)
            account_status = 'disabled' if row['账户动作'] == '停用' else (row['账户状态'] or 'active')
            if not account:
                statements.append(f"INSERT INTO workforce_accounts (account_id,employee_id,account_name,account_type,account_status,created_at,deactivated_at,source_kind) VALUES ({sql_lit(account_id)},{sql_lit(employee_id)},{sql_lit(row['账户名称'] or account_id)},{sql_lit(row['账户类型'] or '企业账号')},{sql_lit(account_status)},{sql_lit(month)},{sql_lit(month) if account_status=='disabled' else 'NULL'},'user_upload')")
                accounts[account_id] = {'account_id':account_id, 'employee_id':employee_id, 'account_name':row['账户名称'] or account_id, 'account_type':row['账户类型'] or '企业账号', 'account_status':account_status}
                log(employee_id, 'account', 'created' if account_status != 'disabled' else 'disabled', 'account_status', None, account_status, month); inserted += 1
            else:
                account_updates = {'account_name':row['账户名称'] or account.get('account_name'), 'account_type':row['账户类型'] or account.get('account_type'), 'account_status':account_status}
                changed_fields = [field for field, value in account_updates.items() if str(account.get(field) or '') != str(value or '')]
                if changed_fields:
                    sets = ','.join(f"{field}={sql_lit(account_updates[field])}" for field in changed_fields)
                    sets += f",deactivated_at={'NULL' if account_status!='disabled' else sql_lit(month)},source_kind='user_upload'"
                    statements.append(f"UPDATE workforce_accounts SET {sets} WHERE account_id={sql_lit(account_id)}")
                    for field in changed_fields:
                        action = 'disabled' if field == 'account_status' and account_status == 'disabled' else 'updated'
                        log(employee_id, 'account', action, field, account.get(field), account_updates[field], month)
                    account.update(account_updates); updated += 1
        if not logs or logs[-1][0] != employee_id: skipped += 1
    log_values = ','.join('(' + ','.join([sql_lit(batch_id), sql_lit(item[0]), sql_lit(item[1]), sql_lit(item[2]), sql_lit(item[3]) if item[3] else 'NULL', sql_lit(item[4]) if item[4] is not None else 'NULL', sql_lit(item[5]) if item[5] is not None else 'NULL', sql_lit(item[6]) if item[6] else 'NULL']) + ')' for item in logs)
    statements.insert(0, f"INSERT INTO workforce_import_batches (batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note) VALUES ({sql_lit(batch_id)},{sql_lit(filename)},{len(rows)},{inserted},{updated},{skipped},'user_upload','Excel 增量导入')")
    if log_values: statements.append(f"INSERT INTO workforce_update_logs (batch_id,employee_id,entity_type,action_type,field_name,before_value,after_value,effective_month) VALUES {log_values}")
    query('BEGIN;' + ';'.join(statements) + ';COMMIT;')
    return {'batch_id':batch_id, 'row_count':len(rows), 'inserted_count':inserted, 'updated_count':updated, 'skipped_count':skipped}

def persist_evidence(evidence_type, rows, filename, columns):
    upload_id = 'evidence_' + uuid.uuid4().hex
    if evidence_type == 'communication':
        db_columns = ['upload_id', 'evidence_date', 'organization', 'delivery_team', 'project', 'architect', 'communication_type', 'stakeholder', 'topic', 'decision_or_action', 'action_status', 'risk_level', 'evidence_link']
        source_columns = ['日期', '组织', '交付团队', '项目集', '架构师', '沟通类型', '干系人', '议题', '决策或行动项', '行动项状态', '风险等级', '证据链接']
        table = 'cmmi_communication_evidence'
    else:
        db_columns = ['upload_id', 'evidence_date', 'organization', 'delivery_team', 'project', 'architect', 'artifact_type', 'artifact_name', 'version', 'owner_name', 'review_status', 'completeness_score', 'traceability_score', 'evidence_link']
        source_columns = ['日期', '组织', '交付团队', '项目集', '架构师', '产出物类型', '产出物名称', '版本', '责任人', '评审状态', '完整性评分', '可追溯性评分', '证据链接']
        table = 'cmmi_deliverable_evidence'
    values = []
    for row in rows:
        fields = [sql_lit(upload_id)] + [sql_lit(row[column].isoformat() if column == '日期' else row[column]) if row[column] is not None else 'NULL' for column in source_columns]
        values.append('(' + ', '.join(fields) + ')')
    query(f"""BEGIN;
      INSERT INTO cmmi_evidence_uploads (upload_id, evidence_type, source_filename, row_count, columns)
      VALUES ({sql_lit(upload_id)}, {sql_lit(evidence_type)}, {sql_lit(filename)}, {len(rows)}, {sql_lit(json.dumps(columns, ensure_ascii=False))}::jsonb);
      INSERT INTO {table} ({', '.join(db_columns)}) VALUES {', '.join(values)};
      COMMIT;""")
    return upload_id

def save_knowledge_documents(documents, replace_sources=()):
    if not documents: return 0
    deletions = []
    for source in replace_sources:
        source_ids = [document['knowledge_id'] for document in documents if document['source_type'] == source]
        keep = ','.join(sql_lit(item) for item in source_ids) or "''"
        deletions.append(f"DELETE FROM knowledge_documents WHERE source_type={sql_lit(source)} AND knowledge_id NOT IN ({keep});")
    values = []
    for document in documents:
        values.append('(' + ','.join([
            sql_lit(document['knowledge_id']), sql_lit(document['source_type']), sql_lit(document['title']),
            sql_lit(document['content']), sql_lit(document.get('source_ref') or ''),
            sql_lit(json.dumps(document.get('metadata') or {}, ensure_ascii=False)) + '::jsonb',
            sql_lit(json.dumps(vectorize(document['content']), ensure_ascii=False)) + '::jsonb']) + ')')
    edge_values = []
    for document in documents:
        label = str((document.get('metadata') or {}).get('category') or document['source_type'])
        edge_values.append(f"({sql_lit(document['knowledge_id'])},{sql_lit(label)},'来自',1)")
    query(f"""BEGIN; {''.join(deletions)}
      INSERT INTO knowledge_documents (knowledge_id,source_type,title,content,source_ref,metadata,vector_json) VALUES {','.join(values)}
      ON CONFLICT (knowledge_id) DO UPDATE SET source_type=EXCLUDED.source_type, title=EXCLUDED.title,
        content=EXCLUDED.content, source_ref=EXCLUDED.source_ref, metadata=EXCLUDED.metadata,
        vector_json=EXCLUDED.vector_json, updated_at=now();
      INSERT INTO knowledge_graph_edges (from_knowledge_id,to_label,relation_type,weight) VALUES {','.join(edge_values)}
        ON CONFLICT (from_knowledge_id,to_label,relation_type) DO UPDATE SET weight=EXCLUDED.weight;
      COMMIT;""")
    return len(documents)

def sync_system_knowledge():
    documents = seed_documents()
    for row in query("""SELECT id,artifact_name,artifact_type,project,version,review_status,completeness_score,traceability_score,evidence_link
                         FROM cmmi_deliverable_evidence ORDER BY artifact_name LIMIT 200"""):
        documents.append(make_document('knowledge_asset', row.get('artifact_name'),
            f"产出物类型：{row.get('artifact_type')}；项目：{row.get('project')}；版本：{row.get('version')}；评审：{row.get('review_status')}；完整性：{row.get('completeness_score')}；可追溯性：{row.get('traceability_score')}",
            {'category':'组织产出物'}, f"artifact:{row.get('id')}", stable=True))
    for row in query("""SELECT meeting_id,occurred_at::date AS occurred_at,delivery_team,project,meeting_type,title,quality_score,cmmi_score,action_item_count
                         FROM meeting_records ORDER BY occurred_at DESC LIMIT 500"""):
        documents.append(make_document('communication', row.get('title'),
            f"日期：{row.get('occurred_at')}；团队：{row.get('delivery_team')}；项目：{row.get('project')}；沟通类型：{row.get('meeting_type')}；质量：{row.get('quality_score')}；CMMI：{row.get('cmmi_score')}；行动项：{row.get('action_item_count')}",
            {'category':'沟通管理', 'team':row.get('delivery_team'), 'project':row.get('project')}, f"meeting:{row.get('meeting_id')}", stable=True))
    for row in query("""SELECT period_label,
          max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
          max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects,
          max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS points
        FROM metric_eav WHERE time_grain='month' AND dimension_type='all' GROUP BY period_label ORDER BY period_label"""):
        documents.append(make_document('delivery_efficiency', f"{row.get('period_label')} 研发效能",
            f"月份：{row.get('period_label')}；百人天吞吐量：{row.get('throughput')}；百人天缺陷率：{row.get('defects')}；完成故事点：{row.get('points')}",
            {'category':'研发效能数据', 'period':row.get('period_label')}, f"metric:{row.get('period_label')}", stable=True))
    return save_knowledge_documents(documents, ('cmmi3_professional','knowledge_asset','communication','delivery_efficiency'))

def sync_ops_ticket_knowledge_data():
    docs=[]
    for row in query("""SELECT endpoint,coalesce(nullif(category_1,''),'未分类') category_1,coalesce(nullif(category_2,''),'未分类') category_2,count(*) ticket_count,count(*) FILTER (WHERE overdue) overdue_count,max(coalesce(nullif(summary,''),'未填写概述')) examples FROM ops_tickets GROUP BY 1,2,3 ORDER BY ticket_count DESC LIMIT 500"""):
        side=row['endpoint']; title=f"{side}运维 · {row['category_1']} / {row['category_2']}"
        content=f"工单量：{row['ticket_count']}；超时量：{row['overdue_count']}；代表性工单：{str(row.get('examples') or '')[:1800]}"
        docs.append(make_document('ops_ticket_b' if side=='B端' else 'ops_ticket_c',title,content,{'category':'运维工单知识','endpoint':side,'ticket_count':row['ticket_count']},'ops_tickets'))
    return save_knowledge_documents(docs,('ops_ticket_b','ops_ticket_c'))

def sync_devops_ticket_knowledge_data():
    docs=[]
    for row in query("""SELECT issue_type,coalesce(nullif(environment,''),'未填写环境') environment,coalesce(nullif(project,''),'未填写项目') project,count(*) ticket_count,count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) active_count,max(coalesce(nullif(summary,''),'未填写概述')) examples FROM devops_tickets GROUP BY 1,2,3 ORDER BY ticket_count DESC LIMIT 500"""):
        title=f"DevOps · {row['issue_type']} · {row['environment']}"
        content=f"项目：{row['project']}；工单量：{row['ticket_count']}；未完成量：{row['active_count']}；代表性工单：{str(row.get('examples') or '')[:1800]}"
        docs.append(make_document('devops_ticket',title,content,{'category':'DevOps 工单知识','issue_type':row['issue_type'],'environment':row['environment'],'ticket_count':row['ticket_count']},f"devops:{row['issue_type']}:{row['environment']}:{row['project']}",stable=True))
    return save_knowledge_documents(docs,('devops_ticket',))

def sync_cab_release_knowledge_data():
    docs=[]
    for row in query("""SELECT coalesce(nullif(submit_team,''),'未填写团队') submit_team,coalesce(nullif(release_category,''),'未分类') release_category,count(*) release_count,count(*) FILTER (WHERE online_approval_result='审批拒绝') rejected_count,max(coalesce(nullif(summary,''),'未填写发布说明')) example FROM cab_release_tickets GROUP BY 1,2 ORDER BY release_count DESC LIMIT 500"""):
        title=f"CAB 发布治理 · {row['submit_team']} · {row['release_category']}"
        content=f"发布申请量：{row['release_count']}；审批拒绝量：{row['rejected_count']}；代表性发布说明：{str(row.get('example') or '')[:1800]}"
        docs.append(make_document('cab_release',title,content,{'category':'CAB 变更发布知识','submit_team':row['submit_team'],'release_category':row['release_category'],'release_count':row['release_count']},f"cab:{row['submit_team']}:{row['release_category']}",stable=True))
    return save_knowledge_documents(docs,('cab_release',))

def update_knowledge_refresh_job(job_id, status, phase, progress, message, **fields):
    values=[f"status={sql_lit(status)}",f"phase={sql_lit(phase)}",f"progress={int(progress)}",f"message={sql_lit(message)}"]
    values.extend(f"{key}=now()" if value == 'now()' else f"{key}={sql_lit(value)}" for key,value in fields.items())
    query(f"UPDATE knowledge_refresh_jobs SET {', '.join(values)} WHERE job_id={sql_lit(job_id)}")

def run_knowledge_refresh_job(job_id):
    rows=query(f"SELECT job_type,status FROM knowledge_refresh_jobs WHERE job_id={sql_lit(job_id)}")
    if not rows or rows[0]['status'] != 'queued': return
    job_type=rows[0]['job_type']
    actions={'system':sync_system_knowledge,'ops':sync_ops_ticket_knowledge_data,'devops':sync_devops_ticket_knowledge_data,'cab':sync_cab_release_knowledge_data}
    labels={'system':'系统知识','ops':'运维工单知识','devops':'DevOps 工单知识','cab':'CAB 发布治理知识'}
    try:
        update_knowledge_refresh_job(job_id,'running','collecting',10,'正在收集来源记录并识别增量。',started_at='now()')
        update_knowledge_refresh_job(job_id,'running','structuring',45,'正在提炼知识段、来源与治理标签。')
        count=actions[job_type]()
        update_knowledge_refresh_job(job_id,'running','indexing',82,'正在写入向量索引与知识关系。',document_count=count)
        update_knowledge_refresh_job(job_id,'completed','completed',100,f"{labels[job_type]}已刷新完成，共写入 {count} 个知识段。",document_count=count,completed_at='now()')
    except Exception as error:
        update_knowledge_refresh_job(job_id,'failed','failed',100,'知识刷新未完成。',error_message=str(error)[:500],completed_at='now()')

def knowledge_refresh_worker():
    while True:
        run_knowledge_refresh_job(KNOWLEDGE_REFRESH_QUEUE.get())
        KNOWLEDGE_REFRESH_QUEUE.task_done()

def ensure_knowledge_refresh_worker():
    global KNOWLEDGE_REFRESH_WORKER_STARTED
    with KNOWLEDGE_REFRESH_LOCK:
        if not KNOWLEDGE_REFRESH_WORKER_STARTED:
            threading.Thread(target=knowledge_refresh_worker,name='knowledge-refresh-worker',daemon=True).start()
            KNOWLEDGE_REFRESH_WORKER_STARTED=True

def enqueue_knowledge_refresh(job_type):
    job_id='knowledge_'+uuid.uuid4().hex
    query(f"INSERT INTO knowledge_refresh_jobs (job_id,job_type) VALUES ({sql_lit(job_id)},{sql_lit(job_type)})")
    ensure_knowledge_refresh_worker()
    KNOWLEDGE_REFRESH_QUEUE.put(job_id)
    return job_id

SEMANTIC_RELATIONS = {'支撑', '风险信号', '治理约束', '验证证据', '同主题'}

def knowledge_relation_candidates(limit=18):
    rows = query("SELECT knowledge_id,source_type,title,content,vector_json FROM knowledge_documents ORDER BY updated_at DESC LIMIT 420")
    candidates = []
    for index, left in enumerate(rows):
        left_vector = row_vector(left)
        for right in rows[index + 1:]:
            if left.get('source_type') == right.get('source_type'): continue
            similarity = score(left_vector, row_vector(right))
            if similarity < 2: continue
            candidates.append((similarity, left, right))
    candidates.sort(key=lambda item: item[0], reverse=True)
    result, used_pairs = [], set()
    for similarity, left, right in candidates:
        pair = tuple(sorted((left['knowledge_id'], right['knowledge_id'])))
        if pair in used_pairs: continue
        used_pairs.add(pair)
        result.append({'a':left['knowledge_id'], 'a_title':left['title'][:90], 'a_source':left['source_type'], 'a_excerpt':left['content'][:280],
                       'b':right['knowledge_id'], 'b_title':right['title'][:90], 'b_source':right['source_type'], 'b_excerpt':right['content'][:280],
                       'candidate_score':similarity})
        if len(result) >= limit: break
    return result

def rebuild_knowledge_relations(progress_callback=None):
    report = progress_callback or (lambda *_args, **_kwargs: None)
    report('candidate_selection',20,'正在筛选跨来源候选知识对。')
    candidates = knowledge_relation_candidates()
    if not candidates: return {'status':'no_candidates', 'count':0, 'message':'当前知识段之间缺少可供模型复核的跨来源候选关系。'}
    report('model_reasoning',55,f'正在由 Stella 判断 {len(candidates)} 个候选关系。', candidate_count=len(candidates))
    result = analyze({'assessment_kind':'knowledge_relationship_rebuild', 'candidates':candidates, 'max_tokens':640})
    if result.get('mode') != 'llm':
        return {'status':'fallback', 'count':0, 'message':'模型未返回可审计的关系判断，保留现有语义关系。', 'warning':result.get('warning','')}
    report('validating',82,'正在解析模型结论并校验关系证据。',candidate_count=len(candidates),request_id=result.get('request_id',''))
    raw = str(result.get('text') or '').strip()
    match = re.search(r'\[\s*\{.*\}\s*\]', raw, flags=re.S)
    if not match: return {'status':'invalid', 'count':0, 'message':'模型响应未满足关系 JSON 格式，现有语义关系未改动。'}
    try: decisions = json.loads(match.group(0))
    except ValueError: return {'status':'invalid', 'count':0, 'message':'模型响应无法解析为关系 JSON，现有语义关系未改动。'}
    document_map = {item['a']:{'title':item['a_title']} for item in candidates}
    document_map.update({item['b']:{'title':item['b_title']} for item in candidates})
    approved = []
    for item in decisions if isinstance(decisions, list) else []:
        if not isinstance(item, dict): continue
        source, target, relation = str(item.get('a','')), str(item.get('b','')), str(item.get('relation',''))
        try: confidence = float(item.get('confidence', 0))
        except (TypeError, ValueError): continue
        if source not in document_map or target not in document_map or source == target or relation not in SEMANTIC_RELATIONS or not .5 <= confidence <= .95: continue
        approved.append((source, target, relation, confidence, str(item.get('evidence',''))[:160]))
    if not approved: return {'status':'no_relations', 'count':0, 'message':'模型未确认足够明确的语义关系，现有语义关系未改动。'}
    values = ','.join(f"({sql_lit(source)},{sql_lit(document_map[target]['title'])},{sql_lit(target)},{sql_lit(relation)},{confidence},'llm',{confidence},{sql_lit(evidence)})" for source, target, relation, confidence, evidence in approved)
    report('writing_graph',95,'正在写入已确认的语义关系。',candidate_count=len(candidates),relation_count=len(approved),request_id=result.get('request_id',''))
    query(f"""BEGIN;
      DELETE FROM knowledge_graph_edges WHERE method='llm';
      INSERT INTO knowledge_graph_edges (from_knowledge_id,to_label,to_knowledge_id,relation_type,weight,method,confidence,evidence)
      VALUES {values}
      ON CONFLICT (from_knowledge_id,to_label,relation_type) DO UPDATE SET to_knowledge_id=EXCLUDED.to_knowledge_id,
        weight=EXCLUDED.weight, method=EXCLUDED.method, confidence=EXCLUDED.confidence, evidence=EXCLUDED.evidence;
      COMMIT;""")
    return {'status':'completed', 'count':len(approved), 'candidate_count':len(candidates), 'message':f'模型已从 {len(candidates)} 个候选对中确认 {len(approved)} 条语义关系。', 'request_id':result.get('request_id','')}

def update_knowledge_relation_job(job_id, status, phase, progress, message, **fields):
    values=[f"status={sql_lit(status)}",f"phase={sql_lit(phase)}",f"progress={int(progress)}",f"message={sql_lit(message)}"]
    values.extend(f"{key}=now()" if value=='now()' else f"{key}={sql_lit(value)}" for key,value in fields.items())
    query(f"UPDATE knowledge_relation_jobs SET {', '.join(values)} WHERE job_id={sql_lit(job_id)}")

def run_knowledge_relation_job(job_id):
    rows=query(f"SELECT status FROM knowledge_relation_jobs WHERE job_id={sql_lit(job_id)}")
    if not rows or rows[0]['status'] != 'queued': return
    try:
        update_knowledge_relation_job(job_id,'running','candidate_selection',8,'正在加载知识图谱并准备候选关系。',started_at='now()')
        def report(phase, progress, message, **fields):
            update_knowledge_relation_job(job_id,'running',phase,progress,message,**fields)
        result=rebuild_knowledge_relations(report)
        final_status='completed' if result.get('status') in {'completed','no_candidates','no_relations','fallback','invalid'} else 'failed'
        update_knowledge_relation_job(job_id,final_status,'completed' if final_status=='completed' else 'failed',100,result.get('message','语义关系重组结束。'),relation_count=result.get('count',0),candidate_count=result.get('candidate_count',0),request_id=result.get('request_id',''),completed_at='now()')
    except Exception as error:
        update_knowledge_relation_job(job_id,'failed','failed',100,'语义关系重组未完成。',error_message=str(error)[:500],completed_at='now()')

def knowledge_relation_worker():
    while True:
        run_knowledge_relation_job(KNOWLEDGE_RELATION_QUEUE.get())
        KNOWLEDGE_RELATION_QUEUE.task_done()

def ensure_knowledge_relation_worker():
    global KNOWLEDGE_RELATION_WORKER_STARTED
    with KNOWLEDGE_RELATION_LOCK:
        if not KNOWLEDGE_RELATION_WORKER_STARTED:
            threading.Thread(target=knowledge_relation_worker,name='knowledge-relation-worker',daemon=True).start()
            KNOWLEDGE_RELATION_WORKER_STARTED=True

def enqueue_knowledge_relation_job():
    job_id='relation_'+uuid.uuid4().hex
    query(f"INSERT INTO knowledge_relation_jobs (job_id) VALUES ({sql_lit(job_id)})")
    ensure_knowledge_relation_worker()
    KNOWLEDGE_RELATION_QUEUE.put(job_id)
    return job_id

def retrieve_knowledge(query_text, limit=6):
    try:
        vector = vectorize(query_text)
        rows = query("SELECT knowledge_id,source_type,title,content,source_ref,metadata,vector_json FROM knowledge_documents ORDER BY updated_at DESC LIMIT 1200")
        ranked = sorted(((score(vector, row_vector(row)), row) for row in rows), key=lambda item: item[0], reverse=True)
        selected, used_sources = [], set()
        # CMMI assessments need both the normative frame and organization evidence.
        for value, row in ranked:
            if value > 0 and row.get('source_type') not in used_sources:
                selected.append((value, row)); used_sources.add(row.get('source_type'))
        selected.sort(key=lambda item: (item[1].get('source_type') != 'cmmi3_professional', -item[0]))
        if len(selected) < limit:
            selected_ids = {row['knowledge_id'] for _, row in selected}
            selected.extend((value, row) for value, row in ranked if value > 0 and row['knowledge_id'] not in selected_ids)
        return [{key:row.get(key) for key in ('knowledge_id','source_type','title','content','source_ref','metadata')} for _,row in selected[:limit]]
    except Exception:
        return []

def selection():
    grain = request.args.get("grain", "month")
    dimension = request.args.get("dimension", "all")
    grain = grain if grain in GRAINS else "month"
    dimension = dimension if dimension in DIMENSIONS else "all"
    members = query(f"SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type = {sql_lit(dimension)} ORDER BY 1")
    valid_members = {row["value"] for row in members}
    value = request.args.get("value", "")
    default = "全部" if dimension == "all" else ""
    return grain, dimension, value if value in valid_members else default, members

@app.get("/")
def stella_overview():
    return render_template("stella_overview.html")

@app.get('/pmo-command')
def pmo_command():
    return render_template('pmo_command.html')

@app.get('/risk-actions')
def risk_actions():
    return render_template('risk_actions.html')

@app.get("/delivery-efficiency")
def dashboard():
    return render_template("dashboard.html")

@app.get("/comparison")
def comparison():
    return render_template("comparison.html")

@app.get("/sa-rankings")
def sa_rankings():
    return render_template("sa_rankings.html")

@app.get("/meetings")
def meetings():
    return render_template("meetings.html")

@app.get('/knowledge-assets')
def knowledge_assets():
    return render_template('knowledge_assets.html')

@app.get('/workforce')
def workforce():
    return render_template('workforce.html', view='people')

@app.get('/workforce/teams')
def workforce_teams():
    return render_template('workforce.html', view='teams')

@app.get('/workforce/accounts')
def workforce_accounts():
    return render_template('workforce.html', view='accounts')

@app.get('/knowledge-graph')
def knowledge_graph():
    return render_template('knowledge_graph.html')

@app.get('/stella-research')
def stella_research():
    return render_template('stella_research.html')

@app.get('/ops-tickets')
def ops_tickets():
    return render_template('ops_tickets.html')

@app.get('/devops-tickets')
def devops_tickets():
    return render_template('devops_tickets.html')

@app.get('/cab-releases')
def cab_releases():
    return render_template('cab_releases.html')

def _number(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0

def pmo_signal_data():
    """Read-only governance signals assembled from the existing evidence layers.

    The returned records intentionally distinguish source facts from governance
    attention. They are candidates for PMO review, never an inferred incident
    or a formal compliance conclusion.
    """
    now = time.monotonic()
    with PMO_SIGNAL_CACHE_LOCK:
        cached = PMO_SIGNAL_CACHE.get('value')
        if cached and now - PMO_SIGNAL_CACHE['created_at'] < PMO_SIGNAL_CACHE_TTL_SECONDS:
            return cached

    # One database round-trip keeps the command center responsive even when the
    # local psql bridge has noticeable connection setup latency.
    rows = query("""WITH periods AS (
      SELECT (SELECT max(period_start) FROM metric_eav WHERE time_grain='month' AND dimension_type='project') AS delivery,
        (SELECT max(period_start) FROM meeting_metric_eav WHERE time_grain='month' AND dimension_type='team') AS meetings,
        (SELECT max(period_start) FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type='resolution_group') AS ops,
        (SELECT max(period_start) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='project') AS devops,
        (SELECT max(period_start) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type='submit_team') AS releases
    ), completed_statuses AS (
      SELECT jsonb_array_elements_text(setting_value) AS status
      FROM metric_settings WHERE setting_key='completed_statuses'
    ), project_teams AS (
      SELECT DISTINCT coalesce(nullif(issue.project,''),'未分配项目集') AS name,
        coalesce(nullif(issue.delivery_team,''),'未分配交付团队') AS delivery_team
      FROM jira_issues issue
      JOIN completed_statuses status ON status.status=issue.status
      CROSS JOIN periods
      WHERE date_trunc('month', issue.resolved_at)::date=periods.delivery
    ), project_meetings AS (
      SELECT project_teams.name, count(meeting.meeting_id)::numeric AS meeting_count
      FROM project_teams
      JOIN meeting_records meeting ON meeting.delivery_team=project_teams.delivery_team
      CROSS JOIN periods
      WHERE date_trunc('month', meeting.occurred_at)::date=periods.delivery
      GROUP BY project_teams.name
    ), project_deliverables AS (
      SELECT project_teams.name, count(DISTINCT evidence.id)::numeric AS deliverable_count
      FROM project_teams
      JOIN cmmi_deliverable_evidence evidence
        ON evidence.delivery_team=project_teams.delivery_team OR evidence.project=project_teams.name
      GROUP BY project_teams.name
    ), projects AS (SELECT delivery.dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS story_points,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_count') AS completed_count,
      coalesce(max(project_meetings.meeting_count), 0) AS meeting_count,
      coalesce(max(project_deliverables.deliverable_count), 0) AS deliverable_count
      FROM metric_eav delivery
      CROSS JOIN periods
      LEFT JOIN project_meetings ON project_meetings.name=delivery.dimension_value
      LEFT JOIN project_deliverables ON project_deliverables.name=delivery.dimension_value
      WHERE delivery.time_grain='month' AND delivery.dimension_type='project' AND delivery.period_start=periods.delivery
      GROUP BY delivery.dimension_value
    ), meeting_teams AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate,
      max(metric_value) FILTER (WHERE metric_key='action_item_count') AS action_item_count
      FROM meeting_metric_eav, periods WHERE time_grain='month' AND dimension_type='team' AND period_start=periods.meetings GROUP BY dimension_value
    ), ops_groups AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='overdue_count') AS overdue_count,
      max(metric_value) FILTER (WHERE metric_key='active_count') AS active_count
      FROM ops_ticket_eav, periods WHERE time_grain='month' AND dimension_type='resolution_group' AND period_start=periods.ops GROUP BY dimension_value
      HAVING max(metric_value) FILTER (WHERE metric_key='overdue_count') > 0
    ), devops_projects AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='active_count') AS active_count,
      max(metric_value) FILTER (WHERE metric_key='critical_count') AS critical_count
      FROM devops_ticket_eav, periods WHERE time_grain='month' AND dimension_type='project' AND period_start=periods.devops GROUP BY dimension_value
      HAVING max(metric_value) FILTER (WHERE metric_key='active_count') > 0
    ), release_teams AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='release_count') AS release_count,
      max(metric_value) FILTER (WHERE metric_key='rejected_count') AS rejected_count,
      max(metric_value) FILTER (WHERE metric_key='pending_count') AS pending_count
      FROM cab_release_ticket_eav, periods WHERE time_grain='month' AND dimension_type='submit_team' AND period_start=periods.releases GROUP BY dimension_value
      HAVING max(metric_value) FILTER (WHERE metric_key='rejected_count') > 0 OR max(metric_value) FILTER (WHERE metric_key='pending_count') > 0
    ) SELECT json_build_object('delivery',delivery,'meetings',meetings,'ops',ops,'devops',devops,'releases',releases)::text AS periods,
      coalesce((SELECT json_agg(projects ORDER BY defect_rate DESC NULLS LAST, completed_count DESC)::text FROM projects),'[]') AS projects,
      coalesce((SELECT json_agg(meeting_teams ORDER BY compliance_rate ASC NULLS LAST)::text FROM meeting_teams),'[]') AS meeting_teams,
      coalesce((SELECT json_agg(ops_groups ORDER BY overdue_count DESC NULLS LAST)::text FROM ops_groups),'[]') AS ops_groups,
      coalesce((SELECT json_agg(devops_projects ORDER BY critical_count DESC NULLS LAST, active_count DESC)::text FROM devops_projects),'[]') AS devops_projects,
      coalesce((SELECT json_agg(release_teams ORDER BY rejected_count DESC NULLS LAST, pending_count DESC NULLS LAST)::text FROM release_teams),'[]') AS release_teams
      FROM periods""")
    raw = rows[0] if rows else {}
    periods = json.loads(raw.get('periods') or '{}')
    projects = json.loads(raw.get('projects') or '[]')
    meeting_teams = json.loads(raw.get('meeting_teams') or '[]')
    ops_groups = json.loads(raw.get('ops_groups') or '[]')
    devops_projects = json.loads(raw.get('devops_projects') or '[]')
    release_teams = json.loads(raw.get('release_teams') or '[]')

    candidates = []
    nonzero_defects = [_number(item.get('defect_rate')) for item in projects if _number(item.get('defect_rate')) > 0]
    defect_baseline = sum(nonzero_defects) / len(nonzero_defects) if nonzero_defects else 0
    for row in projects:
        rate = _number(row.get('defect_rate'))
        if rate > 0 and rate >= max(10, defect_baseline * 1.35):
            candidates.append({'id':f"delivery:{row['name']}", 'severity':'attention', 'source':'研发效能', 'scope':row['name'],
                'title':'缺陷率高于当前项目集基准', 'facts':f"缺陷率 {rate:.2f}；完成故事点 {_number(row.get('story_points')):.0f}。",
                'hypothesis':'需结合缺陷关闭口径、版本节奏与需求变更核查质量压力来源。', 'next_step':'复核高缺陷事项与最近发布、需求变更的关联。', 'href':'/delivery-efficiency', 'status':'待判断'})
    for row in meeting_teams:
        compliance = _number(row.get('compliance_rate'))
        if compliance and compliance < 85:
            candidates.append({'id':f"meeting:{row['name']}", 'severity':'attention', 'source':'会议治理', 'scope':row['name'],
                'title':'沟通治理记录存在覆盖缺口', 'facts':f"合规观察 {compliance:.2f}%；会议 {_number(row.get('meeting_count')):.0f} 场；行动项 {_number(row.get('action_item_count')):.0f} 个。",
                'hypothesis':'可能存在纪要、行动责任或关闭记录未完整沉淀。', 'next_step':'抽查会议纪要与行动项责任人、截止日期和关闭依据。', 'href':'/meetings', 'status':'待验证'})
    for row in ops_groups[:8]:
        candidates.append({'id':f"ops:{row['name']}", 'severity':'risk', 'source':'运维工单', 'scope':row['name'],
            'title':'解决组存在逾期工单', 'facts':f"逾期 {_number(row.get('overdue_count')):.0f}；处理中 {_number(row.get('active_count')):.0f}；本期工单 {_number(row.get('ticket_count')):.0f}。",
            'hypothesis':'需由责任组确认是否为资源瓶颈、依赖阻塞或工单状态滞后。', 'next_step':'核对逾期工单负责人、预计恢复时间与升级路径。', 'href':'/ops-tickets', 'status':'待派发'})
    for row in devops_projects[:8]:
        critical = _number(row.get('critical_count'))
        active = _number(row.get('active_count'))
        if critical > 0 or active >= 3:
            candidates.append({'id':f"devops:{row['name']}", 'severity':'risk' if critical else 'attention', 'source':'DevOps 工单', 'scope':row['name'],
                'title':'存在未关闭的运行交付事项', 'facts':f"处理中 {active:.0f}；高优先级 {critical:.0f}；本期工单 {_number(row.get('ticket_count')):.0f}。",
                'hypothesis':'需要确认事项是否影响近期交付承诺或发布窗口。', 'next_step':'在项目周例会确认负责人、目标日期与依赖项。', 'href':'/devops-tickets', 'status':'待判断'})
    for row in release_teams[:8]:
        rejected, pending = _number(row.get('rejected_count')), _number(row.get('pending_count'))
        candidates.append({'id':f"release:{row['name']}", 'severity':'risk' if rejected else 'attention', 'source':'发布治理', 'scope':row['name'],
            'title':'发布审批存在待处理或拒绝记录', 'facts':f"拒绝 {rejected:.0f}；待审批 {pending:.0f}；本期发布 {_number(row.get('release_count')):.0f}。",
            'hypothesis':'可能需要补齐发布准入材料、审批意见或窗口协调信息。', 'next_step':'检查 CAB 审批意见，并明确下一次提交前的补证责任。', 'href':'/cab-releases', 'status':'待派发'})
    priority = {'risk': 0, 'attention': 1}
    candidates.sort(key=lambda item: (priority.get(item['severity'], 2), item['source'], item['scope']))
    result = {'periods':periods, 'projects':projects, 'meeting_teams':meeting_teams, 'candidates':candidates,
              'notice':'所有事项均为跨系统事实信号形成的治理候选项；需由 PMO 或责任人判断、派发和验证后才可关闭。'}
    with PMO_SIGNAL_CACHE_LOCK:
        PMO_SIGNAL_CACHE.update({'created_at': time.monotonic(), 'value': result})
    return result

@app.get('/api/pmo-command')
def pmo_command_data():
    signals = pmo_signal_data()
    projects = signals['projects']
    candidate_count = len(signals['candidates'])
    return jsonify({'periods':signals['periods'], 'projects':projects[:12],
        'candidate_preview':signals['candidates'][:6], 'summary':{'project_count':len(projects), 'attention_count':candidate_count,
        'risk_count':sum(1 for item in signals['candidates'] if item['severity']=='risk'),
        'meeting_count':sum(_number(item.get('meeting_count')) for item in signals['meeting_teams'])}, 'notice':signals['notice']})

@app.get('/api/risk-actions')
def risk_action_data():
    signals = pmo_signal_data()
    return jsonify({'periods':signals['periods'], 'items':signals['candidates'], 'notice':signals['notice']})

@app.get('/api/cab-releases')
def cab_release_data():
    release_type = request.args.get('release_type', '全部')
    release_type = release_type if release_type in {'A类','B类','C类'} else '全部'
    dimension_type = 'all' if release_type == '全部' else 'release_type'
    scope_value = '全部' if release_type == '全部' else release_type
    ticket_where = '' if release_type == '全部' else f"WHERE release_type={sql_lit(release_type)}"
    and_ticket_where = '' if release_type == '全部' else f"AND release_type={sql_lit(release_type)}"
    latest_period = f"(SELECT max(period_start) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)})"
    summary = query(f"SELECT metric_key,metric_value FROM cab_release_ticket_eav WHERE time_grain='month' AND period_start={latest_period} AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)}")
    trend = query(f"""SELECT period_label,period_start,max(metric_value) FILTER (WHERE metric_key='release_count') release_count,max(metric_value) FILTER (WHERE metric_key='approved_count') approved_count,max(metric_value) FILTER (WHERE metric_key='hotfix_count') hotfix_count,max(metric_value) FILTER (WHERE metric_key='rejected_count') rejected_count FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)} GROUP BY 1,2 ORDER BY period_start""")
    categories = query(f"""SELECT coalesce(nullif(release_category,''),'未分类') name,count(*) value,count(*) FILTER (WHERE online_approval_result='审批拒绝') rejected_count FROM cab_release_tickets WHERE date_trunc('month',created_at)::date={latest_period} {and_ticket_where} GROUP BY 1 ORDER BY value DESC,name LIMIT 10""")
    teams = query(f"""SELECT coalesce(nullif(submit_team,''),'未填写团队') name,count(*) release_count,count(*) FILTER (WHERE online_approval_result='审批通过') approved_count,count(*) FILTER (WHERE online_approval_result='审批拒绝') rejected_count FROM cab_release_tickets WHERE date_trunc('month',created_at)::date={latest_period} {and_ticket_where} GROUP BY 1 ORDER BY release_count DESC,name LIMIT 12""")
    approvals = query(f"""SELECT coalesce(nullif(online_approval_result,''),'未填写审批') name,count(*) value,count(*) FILTER (WHERE lower(coalesce(release_category,''))='hotfix' OR release_category='紧急发布') hotfix_count FROM cab_release_tickets WHERE date_trunc('month',created_at)::date={latest_period} {and_ticket_where} GROUP BY 1 ORDER BY value DESC,name LIMIT 10""")
    recent = query(f"SELECT release_id,release_type,release_category,workflow_stage,release_status,submit_team,project_name,summary,created_at FROM cab_release_tickets {ticket_where} ORDER BY created_at DESC LIMIT 120")
    labels = query(f"SELECT to_char({latest_period},'YYYY-MM') label")
    return jsonify({'release_type':release_type,'latest_period':labels[0].get('label','') if labels else '', 'summary':{item['metric_key']:item['metric_value'] for item in summary},'trend':trend,'categories':categories,'teams':teams,'approvals':approvals,'recent':recent})

@app.post('/api/knowledge-graph/sync-cab-releases')
def sync_cab_release_knowledge():
    count=sync_cab_release_knowledge_data()
    return jsonify({'count':count,'message':'已按 CAB 提交团队和发布分类归纳发布治理知识。'})

@app.get('/api/devops-tickets')
def devops_ticket_data():
    issue_type = request.args.get('issue_type', '全部')
    allowed_types = {'DevOps运维工单', 'DevOps发布工单', 'DevOps运维任务', 'DevOps研发故事'}
    issue_type = issue_type if issue_type in allowed_types else '全部'
    dimension_type = 'all' if issue_type == '全部' else 'issue_type'
    scope_value = '全部' if issue_type == '全部' else issue_type
    ticket_where = '' if issue_type == '全部' else f"WHERE issue_type={sql_lit(issue_type)}"
    and_ticket_where = '' if issue_type == '全部' else f"AND issue_type={sql_lit(issue_type)}"
    latest_period = f"(SELECT max(period_start) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)})"
    summary = query(f"""SELECT metric_key, metric_value FROM devops_ticket_eav
      WHERE time_grain='month' AND period_start={latest_period}
        AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)}""")
    trend = query(f"""SELECT period_label, period_start,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='completed_count') AS completed_count,
      max(metric_value) FILTER (WHERE metric_key='active_count') AS active_count,
      max(metric_value) FILTER (WHERE metric_key='avg_resolution_hours') AS avg_resolution_hours
      FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)}
        AND dimension_value={sql_lit(scope_value)} GROUP BY 1,2 ORDER BY period_start""")
    environments = query(f"""SELECT coalesce(nullif(environment,''),'未填写环境') AS name, count(*) AS value,
      count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) AS active_count
      FROM devops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    assignees = query(f"""SELECT coalesce(nullif(assignee,''),'未分配负责人') AS name, count(*) AS ticket_count,
      count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) AS active_count,
      count(*) FILTER (WHERE priority IN ('Critical: P1','High: P2')) AS critical_count
      FROM devops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY ticket_count DESC, name LIMIT 12""")
    statuses = query(f"""SELECT coalesce(nullif(status,''),'未填写状态') AS name, count(*) AS value,
      count(*) FILTER (WHERE priority IN ('Critical: P1','High: P2')) AS critical_count
      FROM devops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    recent = query(f"""SELECT ticket_id,issue_type,environment,priority,status,assignee,project,summary,created_at,resolved_at
      FROM devops_tickets {ticket_where} ORDER BY created_at DESC LIMIT 120""")
    label_rows = query(f"SELECT to_char({latest_period}, 'YYYY-MM') AS label")
    return jsonify({'issue_type':issue_type, 'latest_period':label_rows[0].get('label', '') if label_rows else '',
                    'summary':{item['metric_key']:item['metric_value'] for item in summary}, 'trend':trend,
                    'environments':environments, 'assignees':assignees, 'statuses':statuses, 'recent':recent})

@app.post('/api/knowledge-graph/sync-devops-tickets')
def sync_devops_ticket_knowledge():
    count=sync_devops_ticket_knowledge_data()
    return jsonify({'count':count,'message':'已按 DevOps 工单类型、环境和项目归纳知识并写入向量库。'})

@app.get('/api/ops-tickets')
def ops_ticket_data():
    endpoint = request.args.get('endpoint', '全部')
    endpoint = endpoint if endpoint in {'全部', 'B端', 'C端'} else '全部'
    dimension_type = 'all' if endpoint == '全部' else 'endpoint'
    scope_value = '全部' if endpoint == '全部' else endpoint
    ticket_where = '' if endpoint == '全部' else f"WHERE endpoint={sql_lit(endpoint)}"
    and_ticket_where = '' if endpoint == '全部' else f"AND endpoint={sql_lit(endpoint)}"
    latest_period = f"(SELECT max(period_start) FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)})"
    summary = query(f"""SELECT metric_key, metric_value FROM ops_ticket_eav
      WHERE time_grain='month' AND period_start={latest_period}
        AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)}""")
    trend = query(f"""SELECT period_label, period_start,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='resolved_count') AS resolved_count,
      max(metric_value) FILTER (WHERE metric_key='overdue_rate') AS overdue_rate
      FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)}
        AND dimension_value={sql_lit(scope_value)} GROUP BY 1,2 ORDER BY period_start""")
    categories = query(f"""SELECT coalesce(nullif(category_1,''),'未分类') AS name, count(*) AS value,
      count(*) FILTER (WHERE overdue) AS overdue_count
      FROM ops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    resolution_groups = query(f"""SELECT coalesce(nullif(resolution_group,''),'未分配解决组') AS name,
      count(*) AS ticket_count, count(*) FILTER (WHERE overdue) AS overdue_count,
      count(*) FILTER (WHERE status NOT IN ('已解决','已关闭','Closed','Resolved')) AS active_count
      FROM ops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY ticket_count DESC, name LIMIT 12""")
    statuses = query(f"""SELECT coalesce(nullif(status,''),'未填写状态') AS name, count(*) AS value,
      count(*) FILTER (WHERE overdue) AS overdue_count FROM ops_tickets
      WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    recent = query(f"""SELECT ticket_id,endpoint,created_at,priority,status,resolution_group,category_1,summary,overdue
      FROM ops_tickets {ticket_where} ORDER BY created_at DESC LIMIT 120""")
    label_rows = query(f"SELECT to_char({latest_period}, 'YYYY-MM') AS label")
    return jsonify({'endpoint':endpoint, 'latest_period': label_rows[0].get('label', '') if label_rows else '',
                    'summary':{item['metric_key']:item['metric_value'] for item in summary}, 'trend':trend,
                    'categories':categories, 'resolution_groups':resolution_groups, 'statuses':statuses, 'recent':recent})

@app.post('/api/knowledge-graph/sync-ops-tickets')
def sync_ops_ticket_knowledge():
    count=sync_ops_ticket_knowledge_data()
    return jsonify({'count':count,'message':'已按 C/B 端分别归纳运维工单知识并写入向量库。'})

@app.post('/api/knowledge-graph/sync')
def sync_knowledge_graph():
    try:
        return jsonify({'count':sync_system_knowledge(), 'message':'已从 CMMI 专业知识、产出物、沟通管理和研发效能数据刷新知识图谱。'})
    except Exception as error:
        app.logger.exception('knowledge graph sync failed')
        return jsonify({'error':f'知识图谱同步失败：{str(error)[:160]}'}), 500

@app.post('/api/knowledge-refresh/jobs')
def create_knowledge_refresh_job():
    payload=request.get_json(silent=True) or {}
    job_type=payload.get('job_type','')
    if job_type not in {'system','ops','devops','cab'}:
        return jsonify({'error':'不支持的知识刷新任务类型。'}),400
    job_id=enqueue_knowledge_refresh(job_type)
    return jsonify({'job_id':job_id,'status':'queued','progress':0,'message':'已加入知识刷新队列。'}),202

@app.get('/api/knowledge-refresh/jobs/latest')
def latest_knowledge_refresh_job():
    job_type=request.args.get('job_type','')
    if job_type not in {'system','ops','devops','cab'}:
        return jsonify({'job':None})
    rows=query(f"SELECT job_id,job_type,status,phase,progress,message,document_count,error_message,created_at,started_at,completed_at FROM knowledge_refresh_jobs WHERE job_type={sql_lit(job_type)} ORDER BY created_at DESC LIMIT 1")
    return jsonify({'job':rows[0] if rows else None})

@app.post('/api/knowledge-graph/rebuild-relations')
def rebuild_knowledge_graph_relations():
    try:
        return jsonify(rebuild_knowledge_relations())
    except Exception as error:
        app.logger.exception('knowledge relation rebuild failed')
        return jsonify({'error':f'AI 关系重组失败：{str(error)[:160]}'}), 500

@app.post('/api/knowledge-graph/relation-jobs')
def create_knowledge_relation_job():
    job_id=enqueue_knowledge_relation_job()
    return jsonify({'job_id':job_id,'status':'queued','progress':0,'message':'已加入 AI 语义关系重组队列。'}),202

@app.get('/api/knowledge-graph/relation-jobs/latest')
def latest_knowledge_relation_job():
    rows=query("SELECT job_id,status,phase,progress,message,relation_count,candidate_count,request_id,error_message,created_at,started_at,completed_at FROM knowledge_relation_jobs ORDER BY created_at DESC LIMIT 1")
    return jsonify({'job':rows[0] if rows else None})

@app.get('/api/knowledge-graph')
def knowledge_graph_data():
    source = request.args.get('source', '').strip()
    where = f"WHERE source_type={sql_lit(source)}" if source else ''
    try:
        summary = query(f"SELECT source_type,count(*) AS count FROM knowledge_documents {where} GROUP BY source_type ORDER BY source_type")
        documents = query(f"SELECT knowledge_id,source_type,title,content,source_ref,metadata,updated_at FROM knowledge_documents {where} ORDER BY updated_at DESC LIMIT 160")
        edges = query("""SELECT e.from_knowledge_id,e.to_label,e.to_knowledge_id,e.relation_type,e.method,e.confidence,e.evidence,d.source_type,d.title
                         FROM knowledge_graph_edges e JOIN knowledge_documents d ON d.knowledge_id=e.from_knowledge_id
                         ORDER BY e.edge_id DESC LIMIT 400""")
    except Exception as error:
        return jsonify({'error':'知识库尚未初始化，请先同步。', 'detail':str(error)[:120]}), 503
    nodes = [{'id':f"source:{row['source_type']}", 'name':row['source_type'], 'category':0, 'symbolSize':42} for row in summary]
    nodes += [{'id':row['knowledge_id'], 'name':row['title'][:28], 'category':1, 'symbolSize':14, 'source_type':row['source_type']} for row in documents]
    visible_ids = {row['knowledge_id'] for row in documents}
    links = [{'source':row['from_knowledge_id'], 'target':row['to_knowledge_id'] if row.get('to_knowledge_id') else f"source:{row['source_type']}",
              'name':row['relation_type'], 'method':row.get('method') or 'system', 'confidence':row.get('confidence'), 'evidence':row.get('evidence')}
             for row in edges if row['from_knowledge_id'] in visible_ids and (not row.get('to_knowledge_id') or row['to_knowledge_id'] in visible_ids)]
    return jsonify({'summary':summary, 'documents':documents, 'graph':{'nodes':nodes, 'links':links}})

@app.delete('/api/knowledge-graph/documents/<knowledge_id>')
def delete_knowledge_document(knowledge_id):
    rows=query(f"SELECT title FROM knowledge_documents WHERE knowledge_id={sql_lit(knowledge_id)}")
    if not rows:
        return jsonify({'error':'知识内容不存在或已删除。'}),404
    query(f"""BEGIN;
      DELETE FROM knowledge_graph_edges WHERE from_knowledge_id={sql_lit(knowledge_id)} OR to_knowledge_id={sql_lit(knowledge_id)};
      DELETE FROM knowledge_documents WHERE knowledge_id={sql_lit(knowledge_id)};
      COMMIT;""")
    return jsonify({'message':f"已删除知识内容：{rows[0]['title']}，并清理关联关系。"})

def knowledge_content_from_file(file):
    name = file.filename or 'uploaded-file'
    extension = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    content = file.read()
    if not content: raise ValueError('上传文件为空。')
    if extension in {'csv'}:
        return name, pd.read_csv(io.BytesIO(content), dtype=str).fillna('').to_csv(index=False)
    if extension in {'xlsx','xls'}:
        sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, dtype=str)
        return name, '\n'.join(f"工作表：{sheet}\n{frame.fillna('').to_csv(index=False)}" for sheet, frame in sheets.items())
    if extension == 'pdf':
        from pypdf import PdfReader
        return name, '\n'.join(page.extract_text() or '' for page in PdfReader(io.BytesIO(content)).pages)
    if extension == 'docx':
        from docx import Document
        return name, '\n'.join(paragraph.text for paragraph in Document(io.BytesIO(content)).paragraphs)
    if extension in {'txt','md'}: return name, content.decode('utf-8', errors='replace')
    raise ValueError('支持 PDF、Word、Excel、CSV、TXT 或 Markdown 文件。')

def structure_knowledge(title, content, source_mode):
    """Keep the original evidence while adding one AI-generated retrieval layer."""
    clean = str(content or '').strip()
    if not clean: raise ValueError('未提取到可分析文本。')
    result = analyze({'assessment_kind':'knowledge_ingestion', 'title':title, 'source_mode':source_mode, 'content':clean})
    structured = str(result.get('text') or '').strip()
    return clean + ('\n\n[AI 结构化解析]\n' + structured if structured else ''), result.get('mode','fallback')

def web_page_text(content):
    content = re.sub(r'<script[^>]*>.*?</script>|<style[^>]*>.*?</style>', ' ', content, flags=re.I | re.S)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', content))).strip()

@app.post('/api/knowledge-graph/ingest')
def ingest_knowledge():
    payload = request.form if request.form else (request.get_json(silent=True) or {})
    mode = str(payload.get('mode') or 'text').strip()
    try:
        if mode == 'file':
            file = request.files.get('file')
            if not file: raise ValueError('请选择知识文件。')
            title, content = knowledge_content_from_file(file)
            source_type, source_ref = 'user_file', title
        elif mode == 'url':
            source_ref = str(payload.get('url') or '').strip()
            parsed = urlparse(source_ref)
            if parsed.scheme not in {'http','https'} or not parsed.netloc: raise ValueError('请输入有效的 HTTP 或 HTTPS URL。')
            with urlopen(Request(source_ref, headers={'User-Agent':'CMMI-Knowledge-Graph/1.0'}), timeout=12) as response:
                content = web_page_text(response.read(1_500_000).decode('utf-8', errors='replace'))
            title, source_type = str(payload.get('title') or parsed.netloc), 'user_url'
        else:
            content = str(payload.get('content') or '').strip()
            if not content: raise ValueError('请输入需要沉淀的知识内容。')
            title = str(payload.get('title') or '用户知识笔记').strip()
            source_type = 'user_voice' if mode == 'voice' else 'user_text'
            source_ref = 'browser_speech' if mode == 'voice' else 'manual_authoring'
        content, ai_mode = structure_knowledge(title, content, {'file':'文件', 'url':'网页', 'voice':'语音转写', 'text':'富文本写作'}.get(mode, mode))
        document = make_document(source_type, title, content, {'category':'用户补充知识', 'mode':mode, 'ai_structure_mode':ai_mode}, source_ref)
        save_knowledge_documents([document])
        return jsonify({'knowledge_id':document['knowledge_id'], 'message':'已完成 AI 结构解析、向量化并加入图谱。', 'ai_mode':ai_mode})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('knowledge ingest failed')
        return jsonify({'error':f'知识导入失败：{str(error)[:160]}'}), 500

@app.post('/api/knowledge-graph/refine')
def refine_knowledge_voice():
    payload = request.get_json(silent=True) or {}
    content = str(payload.get('content') or '').strip()
    if not content: return jsonify({'error':'请先完成语音转写。'}), 400
    try:
        refined, mode = structure_knowledge(str(payload.get('title') or '语音知识草稿'), content, '语音转写')
        return jsonify({'content':refined, 'ai_mode':mode, 'message':'已生成可编辑的 AI 优化稿。'})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400

@app.get('/cmmi-assessment')
def cmmi_assessment():
    return render_template('cmmi_assessment.html')

@app.get('/api/cmmi/templates/<evidence_type>')
def cmmi_evidence_template(evidence_type):
    if evidence_type not in EVIDENCE_COLUMNS: return jsonify({'error':'未知证据类型。'}), 404
    filename = f'cmmi_{evidence_type}_template.xlsx'
    path = os.path.join(app.static_folder, 'cmmi_templates', filename)
    if not os.path.exists(path): return jsonify({'error':'模板文件尚未生成。'}), 503
    return send_file(path, as_attachment=True, download_name=filename,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.post('/api/cmmi/evidence/<evidence_type>')
def upload_cmmi_evidence(evidence_type):
    if evidence_type not in EVIDENCE_COLUMNS: return jsonify({'error':'未知证据类型。'}), 404
    file = request.files.get('file')
    if not file: return jsonify({'error':'请选择要上传的表格文件。'}), 400
    try:
        rows, filename, columns = evidence_rows_from_upload(evidence_type, file)
        upload_id = persist_evidence(evidence_type, rows, filename, columns)
        return jsonify({'upload_id':upload_id, 'evidence_type':evidence_type, 'filename':filename,
                        'row_count':len(rows), 'message':f'已导入 {len(rows)} 条{ "沟通" if evidence_type == "communication" else "产出物" }证据。'})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('CMMI evidence upload failed')
        return jsonify({'error':f'证据保存失败：{str(error)[:160]}'}), 500

@app.get('/api/cmmi/evidence/summary')
def cmmi_evidence_summary():
    rows = query("""SELECT evidence_type, count(*) AS uploads, coalesce(sum(row_count),0) AS rows,
                     max(uploaded_at) AS latest_upload
                   FROM cmmi_evidence_uploads GROUP BY evidence_type ORDER BY evidence_type""")
    return jsonify({'evidence':{row['evidence_type']:row for row in rows}})

@app.get('/api/workforce')
def workforce_data():
    grain = request.args.get('grain', 'month')
    grain = grain if grain in {'month', 'quarter'} else 'month'
    period_expression = "date_trunc('quarter', effective_month)::date" if grain == 'quarter' else 'effective_month'
    label_expression = "to_char(date_trunc('quarter', effective_month), 'YYYY') || '-Q' || extract(quarter FROM effective_month)" if grain == 'quarter' else "to_char(effective_month, 'YYYY-MM')"
    periods = query(f"""SELECT DISTINCT {period_expression} AS period_start, {label_expression} AS period_label
        FROM workforce_assignments ORDER BY period_start""")
    period = request.args.get('period', periods[-1]['period_start'] if periods else '')
    valid_periods = {row['period_start'] for row in periods}
    period = period if period in valid_periods else (periods[-1]['period_start'] if periods else '')
    if not period:
        return jsonify({'error':'人员与账户数据库尚未初始化。'}), 503
    trend = query(f"""SELECT {period_expression} AS period_start, {label_expression} AS period_label,
        count(DISTINCT employee_id) FILTER (WHERE employment_status='active') AS active_people,
        count(DISTINCT employee_id) FILTER (WHERE change_type='hire') AS hires,
        count(DISTINCT employee_id) FILTER (WHERE change_type='leave') AS leavers,
        count(DISTINCT employee_id) FILTER (WHERE change_type='transfer_in') AS transfers
      FROM workforce_assignments GROUP BY 1,2 ORDER BY 1""")
    current = query(f"""WITH selected AS (
        SELECT * FROM workforce_assignments WHERE {period_expression}={sql_lit(period)} AND employment_status='active'
      ), delivery_selected AS (
        SELECT selected.*
        FROM selected JOIN metric_eav metric ON metric.time_grain={sql_lit(grain)}
          AND metric.period_start={sql_lit(period)} AND metric.dimension_type='team'
          AND metric.dimension_value=selected.delivery_team
          AND metric.metric_key='delivery_completed_story_points' AND metric.metric_value > 0
      ), named_delivery_selected AS (
        SELECT * FROM delivery_selected WHERE delivery_team <> '未分配交付团队'
      ) SELECT count(DISTINCT selected.employee_id) AS active_people,
        coalesce(sum(selected.fte),0) AS active_fte,
        count(DISTINCT selected.employee_id) FILTER (WHERE selected.change_type='hire') AS hires,
        count(DISTINCT selected.employee_id) FILTER (WHERE selected.change_type='transfer_in') AS transfers,
        (SELECT count(DISTINCT employee_id) FROM named_delivery_selected) AS delivery_active_people,
        (SELECT coalesce(sum(fte),0) FROM named_delivery_selected) AS delivery_active_fte,
        (SELECT count(DISTINCT employee_id) FROM delivery_selected WHERE delivery_team='未分配交付团队') AS unassigned_delivery_people,
        (SELECT count(*) FROM workforce_accounts account WHERE account.account_status='active' AND account.created_at <= ({sql_lit(period)}::date + interval '{'3 months' if grain == 'quarter' else '1 month'}')::date AND (account.deactivated_at IS NULL OR account.deactivated_at > {sql_lit(period)}::date)) AS active_accounts,
        (SELECT count(*) FROM workforce_accounts WHERE account_status='pending_review') AS accounts_pending_review
      FROM selected""")[0]
    teams = query(f"""WITH selected AS (
        SELECT * FROM workforce_assignments WHERE {period_expression}={sql_lit(period)} AND employment_status='active'
      ), delivery_metrics AS (
        SELECT dimension_value AS team,
          coalesce(sum(metric_value) FILTER (WHERE metric_key='delivery_completed_count'),0) AS delivery_count,
          coalesce(sum(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'),0) AS story_points,
          coalesce(sum(metric_value) FILTER (WHERE metric_key='defect_completed_count'),0) AS defect_count
        FROM metric_eav
        WHERE time_grain={sql_lit(grain)} AND dimension_type='team' AND period_start={sql_lit(period)}
        GROUP BY dimension_value
      ) SELECT selected.delivery_team AS team, max(selected.project) AS project, count(DISTINCT selected.employee_id) AS people_count,
        count(DISTINCT selected.employee_id)::numeric AS fte, count(DISTINCT selected.employee_id) FILTER (WHERE selected.change_type IN ('hire','transfer_in')) AS inflow,
        count(DISTINCT account.account_id) FILTER (WHERE account.account_status='active') AS account_count,
        coalesce(max(delivery_metrics.story_points),0) AS story_points,
        round(100 * max(delivery_metrics.delivery_count) / nullif(max(delivery_metrics.story_points),0),2) AS throughput,
        round(100 * max(delivery_metrics.defect_count) / nullif(max(delivery_metrics.story_points),0),2) AS defect_rate,
        round(max(delivery_metrics.story_points) / nullif(count(DISTINCT selected.employee_id),0),2) AS story_points_per_person
      FROM selected
      LEFT JOIN workforce_accounts account ON account.employee_id=selected.employee_id
      INNER JOIN delivery_metrics ON delivery_metrics.team=selected.delivery_team AND delivery_metrics.story_points > 0
      WHERE selected.delivery_team NOT IN ('组织支持（未纳入交付容量）', '未分配交付团队')
      GROUP BY selected.delivery_team ORDER BY people_count DESC, team""")
    people = query(f"""WITH selected AS (
        SELECT * FROM workforce_assignments WHERE {period_expression}={sql_lit(period)}
      ) SELECT person.employee_id, person.display_name, person.role_name, selected.delivery_team, selected.project,
        selected.employment_status, selected.change_type, count(account.account_id) FILTER (WHERE account.account_status='active') AS active_accounts,
        count(account.account_id) FILTER (WHERE account.account_status='disabled') AS disabled_accounts
      FROM selected JOIN workforce_people person ON person.employee_id=selected.employee_id
      LEFT JOIN workforce_accounts account ON account.employee_id=person.employee_id
      GROUP BY person.employee_id,person.display_name,person.role_name,selected.delivery_team,selected.project,selected.employment_status,selected.change_type
      ORDER BY selected.employment_status, selected.delivery_team, person.employee_id LIMIT 120""")
    return jsonify({'grain':grain, 'period':period, 'periods':periods, 'trend':trend, 'summary':current,
                    'teams':teams, 'people':people,
                    'data_notice':'组织规模来自真实用户列表；团队容量仅统计当期有完成故事点且 Jira 已填写交付团队的记录。Jira 未填写交付团队的故事点对应人员单列为待归属容量，不强行映射到团队。'})


@app.get('/api/workforce/template')
def workforce_import_template():
    path = os.path.join(app.static_folder, 'templates', 'workforce_import_template.xlsx')
    if not os.path.exists(path): return jsonify({'error':'员工导入模板尚未生成。'}), 503
    return send_file(path, as_attachment=True, download_name='员工与账户增量导入模板.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.post('/api/workforce/import')
def import_workforce():
    file = request.files.get('file')
    if not file: return jsonify({'error':'请选择 Excel 或 CSV 文件。'}), 400
    try:
        rows, filename = workforce_rows_from_upload(file)
        result = persist_workforce_import(rows, filename)
        result['message'] = f"已处理 {result['row_count']} 行：新增 {result['inserted_count']}，更新 {result['updated_count']}，无变化 {result['skipped_count']}。"
        return jsonify(result)
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('workforce import failed')
        return jsonify({'error':f'人员与账户导入失败：{str(error)[:160]}'}), 500


@app.get('/api/workforce/import-history')
def workforce_import_history():
    batches = query("""SELECT batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note,uploaded_at
      FROM workforce_import_batches ORDER BY uploaded_at DESC LIMIT 24""")
    logs = query("""SELECT log.batch_id,log.employee_id,log.entity_type,log.action_type,log.field_name,log.before_value,log.after_value,
      log.effective_month,log.created_at,batch.source_filename,batch.source_kind
      FROM workforce_update_logs log JOIN workforce_import_batches batch ON batch.batch_id=log.batch_id
      ORDER BY log.created_at DESC,log.log_id DESC LIMIT 80""")
    return jsonify({'batches':batches, 'logs':logs})

@app.get('/api/knowledge-assets')
def knowledge_asset_data():
    summary = query("""SELECT count(*) AS asset_count,
        round(avg(completeness_score),2) AS average_completeness_score,
        round(avg(traceability_score),2) AS average_traceability_score,
        count(*) FILTER (WHERE review_status IN ('已评审','通过','Approved','Done')) AS reviewed_count,
        count(*) FILTER (WHERE source_date_known=false) AS current_baseline_count,
        count(*) FILTER (WHERE upload_id='simulation_deliverable_timeline_2024_2026') AS simulated_timeline_count
      FROM cmmi_deliverable_evidence""")[0]
    assets = query("""SELECT artifact_name, artifact_type, project, owner_name, version, review_status, upload_id,
        completeness_score, traceability_score, source_date_known, temporal_note, evidence_link
      FROM cmmi_deliverable_evidence
      ORDER BY source_date_known, completeness_score ASC NULLS LAST, artifact_name
      LIMIT 80""")
    by_type = query("""SELECT coalesce(nullif(artifact_type,''), '未分类') AS name, count(*) AS value
      FROM cmmi_deliverable_evidence GROUP BY 1 ORDER BY value DESC, name LIMIT 12""")
    by_project = query("""SELECT coalesce(nullif(project,''), '未归属项目集') AS name, count(*) AS value
      FROM cmmi_deliverable_evidence GROUP BY 1 ORDER BY value DESC, name LIMIT 12""")
    by_review = query("""SELECT coalesce(nullif(review_status,''), '未标记') AS name, count(*) AS value
      FROM cmmi_deliverable_evidence GROUP BY 1 ORDER BY value DESC, name""")
    cmmi_domains = query("""WITH source AS (
        SELECT id, concat_ws(' ', artifact_type, artifact_name, project) AS source_text
        FROM cmmi_deliverable_evidence
      ), mapped AS (
        SELECT source.id, domain.code, domain.name
        FROM source CROSS JOIN LATERAL (VALUES
          ('MPA', '过程资产管理', true),
          ('GOV', '治理', source.source_text ~* '治理|规范|制度'),
          ('PCM', '过程管理', source.source_text ~* '过程|PAD|流程'),
          ('CAR', '因果分析与解决', source.source_text ~* 'CAR|复盘|根因|经验'),
          ('TS', '技术解决方案', source.source_text ~* '架构|技术|设计|方案'),
          ('RDM', '需求开发与管理', source.source_text ~* '需求|requirement'),
          ('VV', '验证与确认', source.source_text ~* '测试|验证|确认'),
          ('PQA', '过程与产品质量保证', source.source_text ~* '质量|评审|审核'),
          ('MRO', '风险与机会管理', source.source_text ~* '风险|机会'),
          ('PLAN', '策划', source.source_text ~* '计划|策划')
        ) AS domain(code, name, matched) WHERE domain.matched
      ) SELECT code, name, count(DISTINCT id) AS value
      FROM mapped GROUP BY code, name ORDER BY value DESC, code""")
    trend = query("""WITH delivery_bounds AS (
        SELECT date '2024-01-01' AS start_month, max(period_start) AS end_month
        FROM metric_eav
        WHERE time_grain='month' AND dimension_type='all'
          AND metric_key='delivery_completed_story_points' AND metric_value > 0
          AND period_start >= date '2024-01-01'
      ) SELECT date_trunc('month', evidence_date)::date AS period_start,
        to_char(evidence_date, 'YYYY-MM') AS period_label, count(*) AS added_count
      FROM cmmi_deliverable_evidence CROSS JOIN delivery_bounds
      WHERE source_date_known=true
        AND evidence_date >= delivery_bounds.start_month
        AND evidence_date < delivery_bounds.end_month + interval '1 month'
      GROUP BY 1,2 ORDER BY 1""")
    simulated_range_rows = query("""SELECT to_char(min(evidence_date), 'YYYY-MM') AS start_label,
        to_char(max(evidence_date), 'YYYY-MM') AS end_label
      FROM cmmi_deliverable_evidence WHERE upload_id='simulation_deliverable_timeline_2024_2026'""")
    simulated_range = simulated_range_rows[0] if simulated_range_rows else {}
    simulated_timeline = (f"{simulated_range.get('start_label')} 至 {simulated_range.get('end_label')}"
                          if simulated_range.get('start_label') and simulated_range.get('end_label') else '无')
    return jsonify({'summary':summary, 'assets':assets,
                    'distributions': {'type':by_type, 'project':by_project, 'review':by_review, 'cmmi_domain':cmmi_domains},
                    'trend':trend,
                    'trend_notice':f'趋势包含明确标识的 {simulated_timeline} 模拟产出物时间序列；现有上传的无日期真实基线仍仅作为当前库存展示。',
                    'cmmi_domain_notice':'过程域图为产出物证据标签映射，可用于识别证据覆盖与补证方向；不代表 CMMI 成熟度或能力评级。'})

@app.get('/ai-admin')
def ai_admin():
    return render_template('ai_admin.html')

@app.get('/api/admin/llm-usage')
def admin_llm_usage():
    summary=query("SELECT count(*) AS requests, coalesce(sum(total_tokens),0) AS tokens, coalesce(sum(latency_ms),0) AS latency_ms FROM llm_usage_logs WHERE created_at >= now()-interval '30 days'")[0]
    models=query("SELECT model_provider,model_name,count(*) AS requests,sum(total_tokens) AS tokens,round(avg(latency_ms)) AS avg_latency_ms FROM llm_usage_logs GROUP BY 1,2 ORDER BY tokens DESC")
    features=query("""SELECT feature_code,count(*) AS requests,coalesce(sum(input_tokens),0) AS input_tokens,
      coalesce(sum(output_tokens),0) AS output_tokens,coalesce(sum(total_tokens),0) AS tokens,
      round(avg(latency_ms)) AS avg_latency_ms,count(*) FILTER (WHERE status <> 'success') AS non_success_count
      FROM llm_usage_logs WHERE created_at >= now()-interval '30 days'
      GROUP BY 1 ORDER BY tokens DESC, feature_code""")
    daily=query("""SELECT to_char(date_trunc('day',created_at),'MM-DD') AS day,
      coalesce(sum(total_tokens),0) AS tokens,count(*) AS requests
      FROM llm_usage_logs WHERE created_at >= now()-interval '30 days'
      GROUP BY 1,date_trunc('day',created_at) ORDER BY date_trunc('day',created_at)""")
    recent=query("SELECT feature_code,entry_point,model_provider,model_name,input_tokens,output_tokens,total_tokens,latency_ms,status,created_at FROM llm_usage_logs ORDER BY created_at DESC LIMIT 80")
    return jsonify({'summary':summary,'models':models,'features':features,'daily':daily,'recent':recent})

@app.get('/api/admin/agent-workflows')
def admin_agent_workflows():
    runs=query("SELECT run_id,workflow_id,entry_point,status,elapsed_ms,steps,context,created_at FROM agent_workflow_runs ORDER BY created_at DESC LIMIT 60")
    return jsonify({'catalog':WORKFLOW_CATALOG,'runs':runs})

@app.get('/api/admin/agent-workflows/<workflow_id>')
def admin_agent_workflow_detail(workflow_id):
    workflow = next((item for item in WORKFLOW_CATALOG if item['id'] == workflow_id), None)
    if not workflow: return jsonify({'error':'工作流不存在。'}), 404
    runs=query(f"SELECT run_id,status,elapsed_ms,steps,context,created_at FROM agent_workflow_runs WHERE workflow_id={sql_lit(workflow_id)} ORDER BY created_at DESC LIMIT 16")
    return jsonify({'workflow':workflow,'runs':runs})

@app.post('/api/admin/model-health')
def admin_model_health():
    health = model_health()
    recent = query("SELECT status, latency_ms, created_at FROM llm_usage_logs WHERE model_provider = 'open_webui' ORDER BY created_at DESC LIMIT 1")
    health['last_inference'] = recent[0] if recent else None
    return jsonify(health)

@app.route('/api/admin/model-config', methods=['GET', 'POST'])
def admin_model_config():
    if request.method == 'GET':
        return jsonify(model_settings())
    payload = request.get_json(silent=True) or {}
    try:
        action = str(payload.get('action') or 'select')
        if action == 'save_profile': return jsonify(save_model_profile(payload))
        if action == 'activate_profile': return jsonify(activate_model_profile(str(payload.get('id') or '').strip()))
        if action == 'delete_profile': return jsonify(delete_model_profile(str(payload.get('id') or '').strip()))
        return jsonify(update_model(str(payload.get('model', '')).strip()))
    except ValueError as error:
        return jsonify({'error': str(error)}), 400

@app.route('/api/admin/ai-capability', methods=['GET', 'POST'])
def admin_ai_capability():
    if request.method == 'GET':
        enabled = ai_capability_enabled()
        return jsonify({'enabled': enabled,
                        'mode': 'model_enhanced' if enabled else 'algorithmic_retrieval',
                        'notice': '模型增强模式会调用当前活动模型。' if enabled else '已关闭全部模型推理；系统仅使用算法、规则、固定事实路由与向量检索。'})
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload.get('enabled'), bool):
        return jsonify({'error':'enabled 必须为布尔值。'}), 400
    enabled = payload['enabled']
    query(f"""INSERT INTO metric_settings (setting_key, setting_value, updated_at)
              VALUES ({sql_lit(AI_CAPABILITY_SETTING)}, {sql_lit(json.dumps({'enabled': enabled}))}::jsonb, now())
              ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value, updated_at=now()""")
    return jsonify({'enabled': enabled,
                    'mode': 'model_enhanced' if enabled else 'algorithmic_retrieval',
                    'notice': '模型增强模式已启用。' if enabled else '模型能力已关闭；后续分析不会向任何模型服务发起推理请求。'})

@app.get('/api/admin/queues')
def admin_queues():
    cmmi_batches=query("""SELECT 'cmmi_batch' AS queue_type,b.batch_id AS job_id,'CMMI PA 初筛' AS queue_name,
      b.status,count(*) FILTER (WHERE j.status='completed') AS completed_count,
      count(*) FILTER (WHERE j.status='failed') AS failed_count,
      count(*) FILTER (WHERE j.status='running') AS running_count,b.total_count,
      concat(b.time_grain, ' · ', b.dimension_type) AS scope,b.message,b.created_at,b.completed_at
      FROM meeting_cmmi_assessment_batches b LEFT JOIN meeting_cmmi_assessment_jobs j ON j.batch_id=b.batch_id
      GROUP BY b.batch_id ORDER BY b.created_at DESC LIMIT 24""")
    refresh=query("""SELECT 'knowledge_refresh' AS queue_type,job_id,concat('知识刷新 · ',job_type) AS queue_name,status,
      CASE WHEN status='completed' THEN 1 ELSE 0 END AS completed_count,CASE WHEN status='failed' THEN 1 ELSE 0 END AS failed_count,
      CASE WHEN status='running' THEN 1 ELSE 0 END AS running_count,1 AS total_count,phase AS scope,message,created_at,completed_at,progress,error_message
      FROM knowledge_refresh_jobs ORDER BY created_at DESC LIMIT 24""")
    relations=query("""SELECT 'knowledge_relation' AS queue_type,job_id,'知识语义关系重组' AS queue_name,status,
      CASE WHEN status='completed' THEN 1 ELSE 0 END AS completed_count,CASE WHEN status='failed' THEN 1 ELSE 0 END AS failed_count,
      CASE WHEN status='running' THEN 1 ELSE 0 END AS running_count,1 AS total_count,phase AS scope,message,created_at,completed_at,progress,error_message
      FROM knowledge_relation_jobs ORDER BY created_at DESC LIMIT 24""")
    items=cmmi_batches + refresh + relations
    summary={'active':sum(1 for item in items if item['status'] in {'queued','running'}), 'failed':sum(1 for item in items if item['status']=='failed'), 'items':len(items)}
    return jsonify({'summary':summary,'items':items})

@app.post('/api/admin/queues/<queue_type>/<job_id>/<action>')
def admin_queue_action(queue_type, job_id, action):
    if action not in {'restart','delete'}: return jsonify({'error':'不支持的队列操作。'}), 400
    if queue_type == 'cmmi_batch':
        batch=query(f"SELECT status FROM meeting_cmmi_assessment_batches WHERE batch_id={sql_lit(job_id)}")
        if not batch: return jsonify({'error':'CMMI 批次不存在。'}),404
        if action == 'delete':
            query(f"""BEGIN; UPDATE meeting_cmmi_assessment_batches SET status='cancelled',message='已由 Admin 从队列停止。',completed_at=now() WHERE batch_id={sql_lit(job_id)};
              UPDATE meeting_cmmi_assessment_jobs SET status='cancelled',phase='cancelled',message='已由 Admin 从队列停止。',completed_at=now() WHERE batch_id={sql_lit(job_id)} AND status='queued'; COMMIT;""")
            return jsonify({'message':'已停止 CMMI 批次；审计记录将保留。'})
        if batch[0]['status'] in {'queued','running'}: return jsonify({'error':'批次仍在执行或排队中，无需重复重启。'}),409
        query(f"""BEGIN; UPDATE meeting_cmmi_assessment_batches SET status='queued',message='已由 Admin 重新加入队列。',completed_at=NULL WHERE batch_id={sql_lit(job_id)};
          UPDATE meeting_cmmi_assessment_jobs SET status='queued',phase='queued',message='已由 Admin 重新加入队列。',started_at=NULL,completed_at=NULL,error_message=NULL WHERE batch_id={sql_lit(job_id)} AND status IN ('failed','cancelled'); COMMIT;""")
        rows=query(f"SELECT job_id FROM meeting_cmmi_assessment_jobs WHERE batch_id={sql_lit(job_id)} AND status='queued' ORDER BY created_at")
        ensure_cmmi_worker()
        for row in rows: CMMI_JOB_QUEUE.put(row['job_id'])
        return jsonify({'message':f'已重新加入 {len(rows)} 个 CMMI 周期任务。'})
    table = {'knowledge_refresh':'knowledge_refresh_jobs','knowledge_relation':'knowledge_relation_jobs'}.get(queue_type)
    if not table: return jsonify({'error':'未知队列。'}),400
    rows=query(f"SELECT status{',job_type' if queue_type == 'knowledge_refresh' else ''} FROM {table} WHERE job_id={sql_lit(job_id)}")
    if not rows: return jsonify({'error':'队列节点不存在。'}),404
    if rows[0]['status'] == 'running': return jsonify({'error':'节点正在运行，请等待完成后再重试或删除。'}),409
    if action == 'delete':
        query(f"DELETE FROM {table} WHERE job_id={sql_lit(job_id)}")
        return jsonify({'message':'队列节点已删除。'})
    query(f"UPDATE {table} SET status='queued',phase='queued',progress=0,message='已由 Admin 重新加入队列。',started_at=NULL,completed_at=NULL,error_message=NULL WHERE job_id={sql_lit(job_id)}")
    if queue_type == 'knowledge_refresh': ensure_knowledge_refresh_worker(); KNOWLEDGE_REFRESH_QUEUE.put(job_id)
    else: ensure_knowledge_relation_worker(); KNOWLEDGE_RELATION_QUEUE.put(job_id)
    return jsonify({'message':'队列节点已重新加入执行队列。'})

@app.route('/api/admin/cmmi-target', methods=['GET', 'POST'])
def admin_cmmi_target():
    if request.method == 'GET':
        return jsonify({'target_level': cmmi_target_level(), 'available_levels': [3, 4, 5],
                        'notice': '目标等级用于过程域改进差距映射，不构成 CMMI 认证、成熟度或能力评级。'})
    payload = request.get_json(silent=True) or {}
    try:
        level = int(payload.get('target_level'))
    except (TypeError, ValueError):
        level = 0
    if level not in {3, 4, 5}:
        return jsonify({'error': 'CMMI 目标等级仅可设置为 3、4 或 5。'}), 400
    query(f"""INSERT INTO metric_settings (setting_key, setting_value, updated_at)
              VALUES ({sql_lit(CMMI_TARGET_SETTING)}, {sql_lit(json.dumps({'level': level}))}::jsonb, now())
              ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value, updated_at=now()""")
    return jsonify({'target_level': level, 'notice': '目标已保存。后续 PA 差距评估将按此目标等级映射要求项。'})

@app.get("/api/options")
def options():
    dimensions = {key: query(f"SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type = {sql_lit(key)} ORDER BY 1") for key in DIMENSIONS}
    statuses = query("SELECT jsonb_array_elements_text(setting_value) AS value FROM metric_settings WHERE setting_key = 'completed_statuses'")
    return jsonify({"grains": [{"value": k, "label": v} for k, v in GRAINS.items()], "dimensions": [{"value": k, "label": v} for k, v in DIMENSIONS.items()], "members": dimensions, "completed_statuses": [row["value"] for row in statuses]})

@app.get("/api/metrics")
def metrics():
    grain, dimension, value, _ = selection()
    if not value:
        return jsonify({"grain": grain, "dimension": dimension, "value": "", "months": [], "summary": {}})
    where = f"time_grain = {sql_lit(grain)} AND dimension_type = {sql_lit(dimension)} AND dimension_value = {sql_lit(value)}"
    rows = query(f"""
        SELECT period_label, period_start,
          max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_count') AS completed_delivery,
          max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points') AS delivery_points,
          max(metric_value) FILTER (WHERE metric_key = 'defect_completed_count') AS completed_defects,
          max(metric_value) FILTER (WHERE metric_key = 'throughput_per_100_story_points') AS throughput_per_100_points,
          max(metric_value) FILTER (WHERE metric_key = 'defect_rate_per_100_story_points') AS defects_per_100_points
        FROM metric_eav WHERE {where} GROUP BY period_label, period_start ORDER BY period_start, period_label
    """)
    totals = query(f"""
        SELECT coalesce(sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_count'), 0) AS completed_delivery,
          coalesce(sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points'), 0) AS delivery_points,
          coalesce(sum(metric_value) FILTER (WHERE metric_key = 'defect_completed_count'), 0) AS completed_defects
        FROM metric_eav WHERE {where}
    """)[0]
    points = float(totals["delivery_points"] or 0)
    totals["throughput_per_100_points"] = round(100 * float(totals["completed_delivery"]) / points, 2) if points else None
    totals["defects_per_100_points"] = round(100 * float(totals["completed_defects"]) / points, 2) if points else None
    return jsonify({"grain": grain, "dimension": dimension, "value": value, "periods": rows, "summary": totals})

@app.get('/api/dashboard-delivery-mix')
def dashboard_delivery_mix():
    """Monthly completed delivery throughput split by story and technical request."""
    _, dimension, value, _ = selection()
    if not value:
        return jsonify({'periods': [], 'notice': '当前筛选范围没有可用的交付维度。'})
    dimension_filter = ''
    if dimension == 'team':
        dimension_filter = f"AND coalesce(nullif(delivery_team,''),'未分配交付团队')={sql_lit(value)}"
    elif dimension == 'project':
        dimension_filter = f"AND coalesce(nullif(project,''),'未分配项目集')={sql_lit(value)}"
    rows = query(f"""
        WITH completed_statuses AS (
          SELECT jsonb_array_elements_text(setting_value) AS status
          FROM metric_settings WHERE setting_key='completed_statuses'
        ), completed AS (
          SELECT source_type, resolved_at
          FROM jira_issues
          WHERE source_type IN ('story','technical_request') AND resolved_at IS NOT NULL
            AND status IN (SELECT status FROM completed_statuses) {dimension_filter}
        ) SELECT date_trunc('month', resolved_at)::date AS period_start, to_char(resolved_at, 'YYYY-MM') AS period_label,
          count(*) FILTER (WHERE source_type='story') AS story_completed,
          count(*) FILTER (WHERE source_type='technical_request') AS technical_completed,
          count(*) AS completed_total,
          round(100 * count(*) FILTER (WHERE source_type='story')::numeric / nullif(count(*), 0), 2) AS story_share_percent,
          round(100 * count(*) FILTER (WHERE source_type='technical_request')::numeric / nullif(count(*), 0), 2) AS technical_share_percent
        FROM completed GROUP BY 1,2 ORDER BY period_start
    """)
    return jsonify({'periods': rows,
                    'notice': '按 Resolved 月份与当前完成状态配置统计。每根柱由已完成的故事和技术需求构成，表示月度完成吞吐量及其工作项结构。'})

@app.get('/api/dashboard-governance')
def dashboard_governance():
    """Aggregate monthly governance facts into the dashboard's selected time grain."""
    grain, dimension, value, _ = selection()
    if not value:
        return jsonify({'periods': [], 'asset_current_baseline_count': 0, 'asset_note': '当前筛选范围没有交付效能数据。'})
    metric_where = f"time_grain={sql_lit(grain)} AND dimension_type={sql_lit(dimension)} AND dimension_value={sql_lit(value)}"
    delivery_rows = query(f"""SELECT period_start, period_label,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects
      FROM metric_eav WHERE {metric_where} GROUP BY 1,2 ORDER BY period_start""")
    meeting_dimension = 'all' if dimension == 'all' else dimension
    meeting_value_filter = "AND dimension_value='全部'" if dimension == 'all' else f"AND dimension_value={sql_lit(value)}"
    meeting_rows = query(f"""SELECT period_start,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type={sql_lit(meeting_dimension)} {meeting_value_filter}
      GROUP BY period_start""")
    asset_grain = {'month': 'month', 'quarter': 'quarter', 'year': 'year'}.get(grain)
    dated_assets = query(f"""SELECT date_trunc('{asset_grain}', evidence_date)::date AS period_start, count(*) AS asset_count
      FROM cmmi_deliverable_evidence WHERE source_date_known=true GROUP BY 1 ORDER BY 1""") if asset_grain else []
    baseline = query("SELECT count(*) AS asset_count FROM cmmi_deliverable_evidence WHERE source_date_known=false")[0]
    meetings = {row['period_start']: row.get('meeting_count') for row in meeting_rows}
    assets = {row['period_start']: int(row.get('asset_count') or 0) for row in dated_assets}
    cumulative_assets = 0
    periods = []
    for index, row in enumerate(delivery_rows):
        period = row['period_start']
        cumulative_assets += assets.get(period, 0)
        periods.append({**row, 'meeting_count': meetings.get(period), 'dated_asset_cumulative': cumulative_assets,
                        'current_asset_baseline': int(baseline.get('asset_count') or 0) if index == len(delivery_rows) - 1 else None})
    baseline_count = int(baseline.get('asset_count') or 0)
    grain_note = {'month': '月度原子数据', 'quarter': '月度数据按季度聚合', 'year': '月度数据按年度聚合'}.get(grain, '产出物暂不按 Sprint 归属')
    note = (f'当前真实产出物基线无历史日期，仅在最新{GRAINS[grain]}标记；趋势包含明确标识的模拟产出物，后续上传的带日期产出物也会按月份累计。{grain_note}。'
            if baseline_count else '当前没有无日期产出物基线；带日期的产出物会按月份累计。')
    return jsonify({'grain': grain, 'periods': periods, 'asset_current_baseline_count': baseline_count, 'asset_note': note,
                    'scope_label': '组织级产出物基线（不参与团队成熟度评分）'})

@app.get("/api/comparison")
def comparison_data():
    grain = request.args.get("grain", "month")
    grain = grain if grain in {"year", "quarter", "month", "week"} else "month"
    date_part = {"year": "year", "quarter": "quarter", "month": "month", "week": "week"}[grain]
    records = query(f"""
        WITH team_metrics AS (
          SELECT period_start, period_label, dimension_value AS team,
            max(metric_value) FILTER (WHERE metric_key = 'throughput_per_100_story_points') AS throughput,
            max(metric_value) FILTER (WHERE metric_key = 'defect_rate_per_100_story_points') AS defects
          FROM metric_eav
          WHERE time_grain = {sql_lit(grain)} AND dimension_type = 'team'
          GROUP BY period_start, period_label, dimension_value
        ), meeting_metrics AS (
          SELECT date_trunc({sql_lit(date_part)}, occurred_at)::date AS period_start,
            delivery_team AS team,
            count(*)::numeric AS meeting_count,
            round(sum(duration_minutes)::numeric / 60, 2) AS meeting_hours,
            round(avg(cmmi_score), 2) AS cmmi_quantitative_score,
            sum(action_item_count)::numeric AS action_item_count
          FROM meeting_records
          GROUP BY 1, 2
        ), communication_evidence AS (
          SELECT date_trunc({sql_lit(date_part)}, evidence_date)::date AS period_start,
            delivery_team AS team,
            count(*)::numeric AS communication_evidence_count
          FROM cmmi_communication_evidence
          WHERE coalesce(delivery_team, '') <> ''
          GROUP BY 1, 2
        ), unified AS (
          SELECT delivery.period_start, delivery.period_label, delivery.team, delivery.throughput, delivery.defects,
            coalesce(meeting.meeting_count, 0) AS meeting_count,
            coalesce(meeting.meeting_hours, 0) AS meeting_hours,
            meeting.cmmi_quantitative_score,
            coalesce(meeting.action_item_count, 0) AS action_item_count,
            coalesce(evidence.communication_evidence_count, 0) AS communication_evidence_count
          FROM team_metrics delivery
          LEFT JOIN meeting_metrics meeting ON meeting.period_start = delivery.period_start AND meeting.team = delivery.team
          LEFT JOIN communication_evidence evidence ON evidence.period_start = delivery.period_start AND evidence.team = delivery.team
        ), annotated AS (
          SELECT *,
            round(avg(throughput) OVER (PARTITION BY period_start), 2) AS throughput_avg,
            round(min(throughput) OVER (PARTITION BY period_start), 2) AS throughput_min,
            round(max(throughput) OVER (PARTITION BY period_start), 2) AS throughput_max,
            round(avg(defects) OVER (PARTITION BY period_start), 2) AS defects_avg,
            round(min(defects) OVER (PARTITION BY period_start), 2) AS defects_min,
            round(max(defects) OVER (PARTITION BY period_start), 2) AS defects_max,
            round(avg(meeting_count) OVER (PARTITION BY period_start), 2) AS communication_avg,
            round(min(meeting_count) OVER (PARTITION BY period_start), 2) AS communication_min,
            round(max(meeting_count) OVER (PARTITION BY period_start), 2) AS communication_max,
            round(avg(cmmi_quantitative_score) OVER (PARTITION BY period_start), 2) AS cmmi_quantitative_avg,
            round(min(cmmi_quantitative_score) OVER (PARTITION BY period_start), 2) AS cmmi_quantitative_min,
            round(max(cmmi_quantitative_score) OVER (PARTITION BY period_start), 2) AS cmmi_quantitative_max
          FROM unified
          WHERE throughput IS NOT NULL AND defects IS NOT NULL
        )
        SELECT * FROM annotated ORDER BY period_start, team
    """)
    return jsonify({"grain": grain, "grain_label": GRAINS[grain], "records": records,
                    "cmmi_notice": "CMMI 量化观察分来自会议量化台账，仅用于过程数据横向观察；不代表 CMMI 成熟度或能力评级。"})

def ai_analyze_payload(payload):
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    subject = str(context.get("subject") or "当前图表").strip()
    model_result = analyze({"title": subject, "entity_name": subject, **context})
    if model_result.get("mode") == "llm":
        return jsonify({"status":"completed", "analysis": model_result["text"], "provider": "open_webui", "request_id": model_result.get("request_id")})
    return jsonify({"status":"fallback", "provider":"algorithmic", "request_id": model_result.get("request_id"), "warning":model_result.get("warning"), "analysis": model_result["text"]})

@app.post("/api/ai/analyze")
def ai_analyze():
    return ai_analyze_payload(request.get_json(silent=True) or {})

@app.post("/api/ai/analyze/stream")
def ai_analyze_stream():
    payload = request.get_json(silent=True) or {}
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    subject = str(context.get("subject") or "当前图表").strip()

    def event_stream():
        for item in analyze_stream({"title": subject, "entity_name": subject, **context}):
            yield f"event: {item['event']}\ndata: {json.dumps(item['data'], ensure_ascii=False)}\n\n"

    return Response(stream_with_context(event_stream()), mimetype="text/event-stream", headers={"Cache-Control":"no-cache", "X-Accel-Buffering":"no"})

@app.get('/api/stella-research/options')
def stella_research_options():
    """Enumerations for the research scope selector; no free-form identifiers."""
    return jsonify(stella_options(query))

STELLA_MEMORY_LOCK = threading.Lock()
STELLA_MEMORY_READY = False
STELLA_CONVERSATION_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{16,80}$')

def ensure_stella_memory_storage():
    """Apply the small additive migration for persisted Stella conversations."""
    global STELLA_MEMORY_READY
    if STELLA_MEMORY_READY:
        return
    with STELLA_MEMORY_LOCK:
        if STELLA_MEMORY_READY:
            return
        query("""CREATE TABLE IF NOT EXISTS stella_research_conversations (
          conversation_id text PRIMARY KEY, client_id text NOT NULL,
          title text NOT NULL DEFAULT '新对话', created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now())""")
        query("""CREATE INDEX IF NOT EXISTS stella_research_conversations_client_idx
          ON stella_research_conversations (client_id, updated_at DESC)""")
        query("""CREATE TABLE IF NOT EXISTS stella_research_messages (
          id bigserial PRIMARY KEY,
          conversation_id text NOT NULL REFERENCES stella_research_conversations(conversation_id) ON DELETE CASCADE,
          role text NOT NULL CHECK (role IN ('user', 'assistant')), content text NOT NULL,
          metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now())""")
        query("""CREATE INDEX IF NOT EXISTS stella_research_messages_conversation_idx
          ON stella_research_messages (conversation_id, id)""")
        STELLA_MEMORY_READY = True

def stella_client_id(payload):
    client_id = str((payload or {}).get('client_id') or '').strip()
    if not STELLA_CONVERSATION_ID_RE.fullmatch(client_id):
        raise ValueError('无效的星图智研工作区标识。请刷新页面后重试。')
    return client_id

def stella_owned_conversation(conversation_id, client_id):
    if not STELLA_CONVERSATION_ID_RE.fullmatch(str(conversation_id or '')):
        return None
    rows = query(f"""SELECT conversation_id,title,created_at,updated_at FROM stella_research_conversations
      WHERE conversation_id={sql_lit(conversation_id)} AND client_id={sql_lit(client_id)}""")
    return rows[0] if rows else None

def stella_conversation_history(conversation_id, limit=8):
    rows = query(f"""SELECT role,content FROM stella_research_messages
      WHERE conversation_id={sql_lit(conversation_id)} ORDER BY id DESC LIMIT {int(limit)}""")
    return [{'role':row['role'], 'content':row['content']} for row in reversed(rows)]

def stella_store_message(conversation_id, role, content, metadata=None):
    text = str(content or '').strip()
    if role not in {'user', 'assistant'} or not text:
        return
    query(f"""INSERT INTO stella_research_messages (conversation_id,role,content,metadata)
      VALUES ({sql_lit(conversation_id)},{sql_lit(role)},{sql_lit(text[:12000])},{sql_lit(json.dumps(metadata or {}, ensure_ascii=False))}::jsonb)""")
    title_update = ''
    if role == 'user':
        title_update = f", title=CASE WHEN title='新对话' THEN {sql_lit(stella_question_title(text)[:72])} ELSE title END"
    query(f"UPDATE stella_research_conversations SET updated_at=now(){title_update} WHERE conversation_id={sql_lit(conversation_id)}")

@app.get('/api/stella-research/conversations')
def stella_research_conversations():
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        rows = query(f"""SELECT c.conversation_id,c.title,c.created_at,c.updated_at,
          coalesce((SELECT m.content FROM stella_research_messages m WHERE m.conversation_id=c.conversation_id
                    AND m.role='user' ORDER BY m.id DESC LIMIT 1), '') AS preview,
          (SELECT count(*) FROM stella_research_messages m WHERE m.conversation_id=c.conversation_id) AS message_count
          FROM stella_research_conversations c WHERE c.client_id={sql_lit(client_id)}
          ORDER BY c.updated_at DESC LIMIT 80""")
        return jsonify({'conversations':rows})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.post('/api/stella-research/conversations')
def create_stella_research_conversation():
    payload = request.get_json(silent=True) or {}
    try:
        client_id = stella_client_id(payload)
        ensure_stella_memory_storage()
        conversation_id = 'stella_' + uuid.uuid4().hex
        query(f"""INSERT INTO stella_research_conversations (conversation_id,client_id,title)
          VALUES ({sql_lit(conversation_id)},{sql_lit(client_id)},'新对话')""")
        return jsonify({'conversation':{'conversation_id':conversation_id, 'title':'新对话', 'messages':[]}}), 201
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.get('/api/stella-research/conversations/<conversation_id>')
def stella_research_conversation_detail(conversation_id):
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        conversation = stella_owned_conversation(conversation_id, client_id)
        if not conversation:
            return jsonify({'error':'会话不存在或不属于当前工作区。'}), 404
        messages = query(f"""SELECT role,content,metadata,created_at FROM stella_research_messages
          WHERE conversation_id={sql_lit(conversation_id)} ORDER BY id""")
        return jsonify({'conversation':{**conversation, 'messages':messages}})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.delete('/api/stella-research/conversations/<conversation_id>')
def delete_stella_research_conversation(conversation_id):
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        if not stella_owned_conversation(conversation_id, client_id):
            return jsonify({'error':'会话不存在或不属于当前工作区。'}), 404
        query(f"DELETE FROM stella_research_conversations WHERE conversation_id={sql_lit(conversation_id)} AND client_id={sql_lit(client_id)}")
        return jsonify({'status':'deleted'})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

def stella_research_request(payload):
    question = str(payload.get('question') or '').strip()
    if not question:
        raise ValueError('请输入需要研究的问题。')
    if len(question) > 1200:
        raise ValueError('问题最多 1200 个字符。')
    scope, _ = stella_safe_scope(query, sql_lit, payload.get('scope'))
    requested_topics = payload.get('topics') if isinstance(payload.get('topics'), list) else []
    routes, trace, facts = stella_collect_facts(query, sql_lit, question, scope, requested_topics, pmo_signal_data)
    history = payload.get('history') if isinstance(payload.get('history'), list) else []
    bounded_history = []
    for item in history[-8:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get('role') or '')
        content = str(item.get('content') or '').strip()
        if role in {'user', 'assistant'} and content:
            bounded_history.append({'role':role, 'content':content[:1200]})
    knowledge = retrieve_knowledge(question + ' ' + ' '.join(trace), limit=4)
    context = {
        'assessment_kind':'stella_research', 'title':'星图智研', 'entity_name':scope.get('team') or scope.get('project') or scope.get('architect') or '组织范围',
        'question':question, 'scope':scope, 'intent_routes':routes, 'route_trace':trace, 'facts':facts,
        'knowledge_context':knowledge, 'conversation_history':bounded_history, 'max_tokens':520,
        'data_boundary':'全部结论仅基于受控事实适配器和检索知识。不同数据源可能使用各自最新可用周期；系统不执行模型生成的 SQL，也不把过程观察作为个人绩效或正式 CMMI 定级。',
    }
    return context

@app.post('/api/stella-research/query/stream')
def stella_research_query_stream():
    payload = request.get_json(silent=True) or {}
    conversation_id = str(payload.get('conversation_id') or '').strip()
    client_id = ''
    try:
        if conversation_id:
            client_id = stella_client_id(payload)
            ensure_stella_memory_storage()
            if not stella_owned_conversation(conversation_id, client_id):
                return jsonify({'error':'会话不存在或不属于当前工作区。'}), 404
            payload = {**payload, 'history':stella_conversation_history(conversation_id)}
        context = stella_research_request(payload)
        if conversation_id:
            stella_store_message(conversation_id, 'user', context['question'])
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

    def event_stream():
        # This is an auditable progress trace, not a model chain-of-thought.
        completed = None
        yield f"event: routed\ndata: {json.dumps({'routes':context['intent_routes'], 'labels':context['route_trace'], 'scope':context['scope'], 'rejected':context['scope'].get('rejected', {})}, ensure_ascii=False)}\n\n"
        yield f"event: progress\ndata: {json.dumps({'phase':'fact_collection', 'status':'completed', 'message':'已完成受控事实采集与范围校验。'}, ensure_ascii=False)}\n\n"
        yield f"event: progress\ndata: {json.dumps({'phase':'benchmark', 'status':'active', 'message':'正在建立可用周期与同范围基准。'}, ensure_ascii=False)}\n\n"
        for item in analyze_stream(context):
            data = item['data']
            if item['event'] == 'meta':
                yield f"event: progress\ndata: {json.dumps({'phase':'benchmark', 'status':'completed', 'message':'已完成范围基准整理。'}, ensure_ascii=False)}\n\n"
                yield f"event: progress\ndata: {json.dumps({'phase':'model_synthesis', 'status':'active', 'message':'正在基于受控事实生成解读。'}, ensure_ascii=False)}\n\n"
            if item['event'] == 'complete':
                data = {**data, 'facts':context['facts'], 'routes':context['intent_routes'], 'labels':context['route_trace'], 'scope':context['scope']}
                completed = data
                yield f"event: progress\ndata: {json.dumps({'phase':'model_synthesis', 'status':'completed', 'message':'已完成事实综合与边界校验。'}, ensure_ascii=False)}\n\n"
            yield f"event: {item['event']}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        if conversation_id and completed and completed.get('analysis'):
            try:
                stella_store_message(conversation_id, 'assistant', completed['analysis'], {
                    'request_id':completed.get('request_id', ''), 'status':completed.get('status', ''),
                    'labels':context['route_trace'], 'scope':context['scope'],
                })
            except Exception:
                app.logger.exception('stella conversation response persistence failed')

    return Response(stream_with_context(event_stream()), mimetype='text/event-stream', headers={'Cache-Control':'no-cache', 'X-Accel-Buffering':'no'})

@app.post('/api/stella-research/save')
def stella_research_save():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get('question') or '').strip()
    answer = str(payload.get('analysis') or '').strip()
    if not question or not answer:
        return jsonify({'error':'需要问题和已完成的分析，才能加入知识源。'}), 400
    if len(answer) > 12000:
        return jsonify({'error':'分析内容超出知识存档上限。'}), 400
    try:
        context = stella_research_request({**payload, 'question':question, 'history':[]})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400
    request_id = str(payload.get('request_id') or '')[:120]
    content = '\n'.join([
        f"研究问题：{question}", f"事实路由：{'、'.join(context['route_trace'])}",
        f"数据范围：{json.dumps(context['scope'], ensure_ascii=False)}", f"事实依据：{json.dumps(context['facts'], ensure_ascii=False)}",
        f"智能解读：{answer}", f"数据边界：{context['data_boundary']}",
    ])
    document = make_document('stella_research', '星图智研 · ' + stella_question_title(question), content,
        {'category':'星图智研分析', 'intent_routes':context['intent_routes'], 'scope':context['scope'], 'request_id':request_id,
         'model':model_settings().get('model',''), 'saved_by':'user_confirmation'},
        'stella_research:' + (request_id or uuid.uuid4().hex), stable=True)
    save_knowledge_documents([document])
    return jsonify({'status':'saved', 'knowledge_id':document['knowledge_id'], 'message':'分析已作为可检索知识加入知识源。'})

@app.get("/api/sa-rankings")
def sa_ranking_data():
    grain = request.args.get("grain", "quarter")
    grain = grain if grain in {"year", "quarter", "month", "week"} else "quarter"
    periods = query(f"SELECT DISTINCT period_start, period_label FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} ORDER BY period_start")
    period = request.args.get("period", periods[-1]["period_start"] if periods else "")
    if period not in {row["period_start"] for row in periods}: period = periods[-1]["period_start"] if periods else ""
    rows = query(f"""SELECT entity_type, entity_name,
      max(metric_value) FILTER (WHERE metric_key='efficiency_rank') AS rank,
      max(metric_value) FILTER (WHERE metric_key='efficiency_score') AS score,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects
      FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
      GROUP BY entity_type,entity_name ORDER BY entity_type, rank, entity_name""") if period else []
    interval = {'week': "1 week", 'month': "1 month", 'quarter': "3 months", 'year': "1 year"}[grain]
    observations = query(f"""WITH ranked_teams AS (
        SELECT entity_name AS delivery_team FROM sa_metric_eav
        WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND entity_type='team'
      ), team_observations AS (
        SELECT ranked_teams.delivery_team,
          max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
          max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi_observation
        FROM ranked_teams LEFT JOIN meeting_metric_eav meeting
          ON meeting.time_grain={sql_lit(grain)} AND meeting.period_start={sql_lit(period)}
          AND meeting.dimension_type='team' AND meeting.dimension_value=ranked_teams.delivery_team
        GROUP BY 1
      ), assignments AS (
        SELECT DISTINCT assignment.sa_name, assignment.delivery_team
        FROM sa_team_assignments assignment JOIN ranked_teams ON ranked_teams.delivery_team=assignment.delivery_team
        WHERE assignment.quarter_start < ({sql_lit(period)}::date + interval '{interval}')::date
          AND assignment.quarter_end >= {sql_lit(period)}::date
      ) SELECT assignments.sa_name AS architect, assignments.delivery_team,
          count(*) OVER (PARTITION BY assignments.sa_name) AS team_count,
          coalesce(team_observations.meeting_count, 0) AS meeting_count,
          team_observations.cmmi_observation
        FROM assignments LEFT JOIN team_observations ON team_observations.delivery_team=assignments.delivery_team""") if period else []
    by_architect = {}
    by_team = {}
    portfolio_teams = {}
    seen_assignments = set()
    team_metrics = {row['entity_name']: row for row in rows if row['entity_type'] == 'team'}
    for item in observations:
        architect = item.get('architect')
        team = item.get('delivery_team')
        assignment_key = (architect, team)
        if architect and team and assignment_key in seen_assignments:
            continue
        if architect and team:
            seen_assignments.add(assignment_key)
        if architect:
            summary = by_architect.setdefault(architect, {'team_count': 0, 'meeting_count': 0, 'cmmi_values': []})
            summary['team_count'] = max(summary['team_count'], int(item.get('team_count') or 0))
            summary['meeting_count'] += float(item.get('meeting_count') or 0)
            try:
                cmmi_observation = float(item.get('cmmi_observation'))
            except (TypeError, ValueError):
                cmmi_observation = None
            if cmmi_observation is not None:
                summary['cmmi_values'].append(cmmi_observation)
        if team and architect and team not in by_team: by_team[team] = architect
        if team and architect:
            metrics = team_metrics.get(team, {})
            portfolio_teams.setdefault(architect, []).append({
                'entity_name': team, 'rank': metrics.get('rank'), 'score': metrics.get('score'),
                'throughput': metrics.get('throughput'), 'defects': metrics.get('defects'),
                'meeting_count': item.get('meeting_count'), 'cmmi_quantitative_score': item.get('cmmi_observation'),
            })
    for row in rows:
        if row['entity_type'] == 'architect':
            summary = by_architect.get(row['entity_name'], {})
            row['team_count'] = summary.get('team_count', 0)
            row['meeting_count'] = round(summary.get('meeting_count', 0), 2)
            values = summary.get('cmmi_values', [])
            row['cmmi_quantitative_score'] = round(sum(values) / len(values), 2) if values else None
        else:
            row['architect'] = by_team.get(row['entity_name'], '未映射 SA')
            row['meeting_count'] = next((item.get('meeting_count') for item in observations if item.get('delivery_team') == row['entity_name']), None)
            row['cmmi_quantitative_score'] = next((item.get('cmmi_observation') for item in observations if item.get('delivery_team') == row['entity_name']), None)
    response = jsonify({"grain":grain,"period":period,"periods":periods,"rows":rows,"portfolios":portfolio_teams})
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    return response

@app.get('/api/meetings')
def meeting_data():
    grain = request.args.get('grain', 'month')
    grain = grain if grain in {'year', 'quarter', 'month'} else 'month'
    dimension = request.args.get('dimension', 'team')
    dimension = dimension if dimension in {'team', 'project', 'organization'} else 'team'
    entity_dimension = 'team' if dimension == 'organization' else dimension
    periods = query(f"SELECT DISTINCT period_start, period_label FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type='all' ORDER BY period_start")
    period = request.args.get('period', periods[-1]['period_start'] if periods else '')
    valid_periods = {row['period_start'] for row in periods}
    period = period if period in valid_periods else (periods[-1]['period_start'] if periods else '')
    trend = query(f"""SELECT period_start, period_label,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type='all'
      GROUP BY 1,2 ORDER BY period_start""")
    if not period:
        return jsonify({'grain':grain,'dimension':dimension,'period':'','periods':[],'trend':[],'summary':{},'entities':[],'types':[]})
    summary = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type='all'""")[0]
    entities = query(f"""SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type={sql_lit(entity_dimension)}
      GROUP BY dimension_value ORDER BY quality DESC, meeting_count DESC, dimension_value""")
    date_trunc = {'month':'month','quarter':'quarter','year':'year'}[grain]
    types = query(f"""SELECT meeting_type, count(*) AS meeting_count, round(sum(duration_minutes)::numeric/60,2) AS meeting_hours
      FROM meeting_records WHERE date_trunc({sql_lit(date_trunc)}, occurred_at)::date={sql_lit(period)}
      GROUP BY meeting_type ORDER BY meeting_count DESC, meeting_type""")
    return jsonify({'grain':grain,'dimension':dimension,'period':period,'periods':periods,'trend':trend,'summary':summary,'entities':entities,'types':types,
                    'simulation':False,'data_source':'meeting_records 与 meeting_metric_eav（已导入会议 CMMI 评估台账）'})

def cmmi_target_gap_map(process_domains, target_level, summary, evidence, efficiency, meeting_types):
    """Map available, auditable evidence to the organization-selected target requirements.

    This is deliberately a gap map rather than an inferred appraisal result: a missing
    record stays missing even when proxy operational metrics look favorable.
    """
    meeting_count = int(summary.get('meeting_count') or 0)
    action_count = int(summary.get('action_item_count') or 0)
    has_communication = bool(evidence.get('communication_evidence_available')) or meeting_count > 0
    has_deliverables = bool(evidence.get('deliverable_evidence_available'))
    reviewed = int((evidence.get('deliverables') or {}).get('reviewed_artifacts') or 0) > 0
    has_efficiency = bool(efficiency)
    has_quality = summary.get('average_quality_score') is not None
    has_risk = summary.get('average_risk_score') is not None
    closed_actions = int((evidence.get('communication') or {}).get('closed_actions') or 0) > 0
    technical = any(item.get('meeting_type') == '技术架构会议' and int(item.get('meeting_count') or 0) > 0 for item in meeting_types)
    specific = {
        'GOV': ('治理决策与责任记录', action_count > 0), 'MPA': ('版本、评审与可追溯性产出物', has_deliverables and reviewed),
        'PCM': ('过程改进或部署行动记录', action_count > 0), 'MPM': ('效能度量与趋势基线', has_efficiency),
        'PQA': ('质量评价或合规检查记录', has_quality), 'MRO': ('风险识别与处置记录', has_risk and action_count > 0),
        'TS': ('技术方案或架构评审记录', technical), 'VV': ('验证结果或闭环记录', closed_actions),
        'PLAN': ('计划、承诺或跟踪行动记录', action_count > 0), 'RDM': ('需求沟通、变更或追溯记录', has_communication),
    }
    results = []
    for domain in process_domains:
        label, specific_met = specific.get(domain['code'], ('该过程域的实施证据', False))
        requirements = [
            {'tier': 3, 'label': '已定义并执行的过程活动记录', 'met': meeting_count > 0},
            {'tier': 3, 'label': label, 'met': specific_met},
            {'tier': 3, 'label': '责任、沟通或评审证据链', 'met': has_communication or (domain['code'] == 'MPA' and has_deliverables)},
        ]
        if target_level >= 4:
            requirements += [
                {'tier': 4, 'label': '量化度量基线或目标记录', 'met': has_efficiency},
                {'tier': 4, 'label': '定量偏差分析与管理行动', 'met': has_efficiency and action_count > 0},
            ]
        if target_level >= 5:
            requirements += [
                {'tier': 5, 'label': '根因分析与预防措施记录', 'met': False},
                {'tier': 5, 'label': '改进部署效果或验证证据', 'met': closed_actions},
            ]
        covered = sum(1 for requirement in requirements if requirement['met'])
        results.append({**domain, 'target_level': target_level, 'requirements': requirements,
                        'required_count': len(requirements), 'covered_count': covered,
                        'coverage_percent': round(100 * covered / len(requirements)) if requirements else 0,
                        'gaps': [requirement['label'] for requirement in requirements if not requirement['met']]})
    return results

def meeting_cmmi_context(grain, dimension, period):
    grain = grain if grain in {'year', 'quarter', 'month'} else 'month'
    dimension = dimension if dimension in {'team', 'project', 'organization'} else 'team'
    entity_dimension = 'team' if dimension == 'organization' else dimension
    summary_rows = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS average_quality_score,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS average_cmmi_score,
      max(metric_value) FILTER (WHERE metric_key='avg_risk_score') AS average_risk_score,
      max(metric_value) FILTER (WHERE metric_key='action_item_count') AS action_item_count,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type='all'""")
    summary = summary_rows[0] if summary_rows else {}
    is_organization = dimension == 'organization'
    if is_organization:
        entities = query(f"""WITH delivery_teams AS (
            SELECT dimension_value AS name
            FROM metric_eav
            WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
              AND dimension_type='team' AND dimension_value <> '未分配交付团队'
            GROUP BY dimension_value
            HAVING coalesce(max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'), 0) > 0
          ), meeting_observations AS (
            SELECT dimension_value AS name,
              max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
              max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
              max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
              max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
            FROM meeting_metric_eav
            WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type='team'
            GROUP BY dimension_value
          ) SELECT delivery_teams.name, coalesce(meeting_observations.meeting_count, 0) AS meeting_count,
              meeting_observations.quality, meeting_observations.cmmi, meeting_observations.compliance_rate
            FROM delivery_teams LEFT JOIN meeting_observations ON meeting_observations.name=delivery_teams.name
            ORDER BY meeting_observations.meeting_count DESC NULLS LAST, delivery_teams.name""")
    else:
        entities = query(f"""SELECT dimension_value AS name,
          max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
          max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
          max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
          max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
          FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type={sql_lit(entity_dimension)}
          GROUP BY dimension_value ORDER BY quality DESC, dimension_value""")
    types = query(f"""SELECT meeting_type, count(*) AS meeting_count, round(sum(duration_minutes)::numeric/60,2) AS meeting_hours
      FROM meeting_records WHERE date_trunc({sql_lit({'month':'month','quarter':'quarter','year':'year'}[grain])}, occurred_at)::date={sql_lit(period)}
      GROUP BY meeting_type ORDER BY meeting_count DESC, meeting_type""")
    date_part = {'month':'month','quarter':'quarter','year':'year'}[grain]
    scope = f"date_trunc({sql_lit(date_part)}, evidence_date)::date={sql_lit(period)}"
    communication_summary = query(f"""SELECT count(*) AS evidence_count,
        count(DISTINCT nullif(delivery_team,'')) AS team_coverage,
        count(DISTINCT nullif(project,'')) AS project_coverage,
        count(DISTINCT nullif(architect,'')) AS architect_coverage,
        count(*) FILTER (WHERE action_status IN ('已完成','完成','Closed','Done')) AS closed_actions
      FROM cmmi_communication_evidence WHERE {scope}""")[0]
    deliverable_summary = query(f"""SELECT count(*) AS evidence_count,
        count(*) FILTER (WHERE source_date_known=false) AS current_real_baseline_count,
        count(*) FILTER (WHERE source_date_known=true) AS dated_evidence_count,
        count(DISTINCT nullif(delivery_team,'')) AS team_coverage,
        count(DISTINCT nullif(project,'')) AS project_coverage,
        count(DISTINCT nullif(architect,'')) AS architect_coverage,
        round(avg(completeness_score),2) AS average_completeness_score,
        round(avg(traceability_score),2) AS average_traceability_score,
        count(*) FILTER (WHERE review_status IN ('已评审','通过','Approved','Done')) AS reviewed_artifacts
      FROM cmmi_deliverable_evidence WHERE source_date_known=false OR {scope}""")[0]
    team_evidence = query(f"""WITH evidence AS (
        SELECT delivery_team AS entity_name, 'communication' AS source FROM cmmi_communication_evidence WHERE {scope}
        UNION ALL SELECT delivery_team, 'deliverable' FROM cmmi_deliverable_evidence WHERE source_date_known=true AND {scope}
      ) SELECT entity_name, count(*) AS evidence_count,
        count(*) FILTER (WHERE source='communication') AS communication_count,
        count(*) FILTER (WHERE source='deliverable') AS deliverable_count
      FROM evidence WHERE coalesce(entity_name,'')<>'' GROUP BY entity_name ORDER BY evidence_count DESC, entity_name LIMIT 12""")
    architect_evidence = query(f"""WITH evidence AS (
        SELECT architect AS entity_name, 'communication' AS source FROM cmmi_communication_evidence WHERE {scope}
        UNION ALL SELECT architect, 'deliverable' FROM cmmi_deliverable_evidence WHERE source_date_known=true AND {scope}
      ) SELECT entity_name, count(*) AS evidence_count,
        count(*) FILTER (WHERE source='communication') AS communication_count,
        count(*) FILTER (WHERE source='deliverable') AS deliverable_count
      FROM evidence WHERE coalesce(entity_name,'')<>'' GROUP BY entity_name ORDER BY evidence_count DESC, entity_name LIMIT 12""")
    efficiency = query(f"""SELECT dimension_type, dimension_value AS entity_name,
        max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
        max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate
      FROM metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
        AND dimension_type IN ('all','team','project')
      GROUP BY dimension_type, dimension_value ORDER BY dimension_type, entity_name LIMIT 80""")
    architect_efficiency = query(f"""SELECT entity_name,
        max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
        max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate,
        max(metric_value) FILTER (WHERE metric_key='efficiency_rank') AS efficiency_rank
      FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND entity_type='architect'
      GROUP BY entity_name ORDER BY efficiency_rank NULLS LAST, entity_name LIMIT 30""")
    evidence = {
        'communication_evidence_available': int(communication_summary.get('evidence_count') or 0) > 0,
        'deliverable_evidence_available': int(deliverable_summary.get('evidence_count') or 0) > 0,
        'communication': communication_summary,
        'deliverables': deliverable_summary,
        'team_coverage': team_evidence,
        'architect_coverage': architect_evidence,
    }
    communication_management_available = int(summary.get('meeting_count') or 0) > 0 or evidence['communication_evidence_available']
    process_domains = ([
        {'code':'GOV', 'name':'治理', 'scope':'组织治理决策、责任与监督'},
        {'code':'MPA', 'name':'过程资产管理', 'scope':'组织级产出物、版本、评审与可追溯性'},
        {'code':'PCM', 'name':'过程管理', 'scope':'过程定义、部署与持续改进'},
        {'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能度量、趋势和管理决策'},
        {'code':'PQA', 'name':'过程与产品质量保证', 'scope':'客观评价、合规和问题闭环'},
        {'code':'MRO', 'name':'风险与机会管理', 'scope':'风险识别、升级和行动项验证'},
        {'code':'TS', 'name':'技术解决方案', 'scope':'架构决策、技术评审和方案证据'},
        {'code':'VV', 'name':'验证与确认', 'scope':'评审、验证记录和反馈闭环'}
    ] if is_organization else [
        {'code':'PLAN', 'name':'策划', 'scope':'工作策划、承诺和跟踪'},
        {'code':'RDM', 'name':'需求开发与管理', 'scope':'需求沟通、变更与追溯'},
        {'code':'MRO', 'name':'风险与机会管理', 'scope':'风险识别、行动项和升级'},
        {'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能指标、趋势和偏差'},
        {'code':'PQA', 'name':'过程与产品质量保证', 'scope':'会议过程质量与合规证据'},
        {'code':'TS', 'name':'技术解决方案', 'scope':'技术评审和架构决策'},
        {'code':'VV', 'name':'验证与确认', 'scope':'行动项关闭与结果验证'}
    ])
    if not is_organization:
        evidence['deliverables'] = {'included': False, 'reason': '产出物属于组织级证据，不进入团队级评分。'}
        evidence['team_coverage'] = [row for row in team_evidence if int(row.get('communication_count') or 0) > 0]
    target_level = cmmi_target_level()
    process_domains = cmmi_target_gap_map(process_domains, target_level, summary, evidence, efficiency, types)
    knowledge_context = retrieve_knowledge('CMMI 过程治理 沟通 协同 项目管理 风险 架构 质量 产出物 效能', limit=6)
    return {'assessment_kind':'meeting_cmmi','subject':'组织级 CMMI 治理初筛' if is_organization else '团队级会议治理 CMMI 初筛','period':period,'time_grain':grain,
            'evaluation_level':'organization' if is_organization else 'team',
            'process_domains':process_domains,
            'target_maturity_level':target_level,
            'target_assessment_notice':'组织设定的目标等级用于过程域要求差距评估，不等同于 CMMI 认证、成熟度或能力评级。',
            'comparison_dimension':'组织级（团队会议汇总）' if is_organization else ('交付团队' if dimension == 'team' else '项目集'),'summary':summary,
            'entities':entities,'meeting_types':types,'efficiency_data':efficiency,'architect_efficiency':architect_efficiency,
            'evidence':evidence,
            'communication_evidence_available':evidence['communication_evidence_available'],
            'communication_management_available':communication_management_available,
            'deliverable_evidence_available':evidence['deliverable_evidence_available'] if is_organization else False,
            'deliverable_temporal_notice':('产出物台账未提供日期，当前真实产出物基线仅反映现状，不用于证明历史月份的产出物状态。'
                                          if int(deliverable_summary.get('current_real_baseline_count') or 0) > 0 else ''),
            'knowledge_context':knowledge_context,
            'data_notice':('组织级评估将会议综合态势与组织级产出物证据并列纳入初筛。' if is_organization else
                           '团队级评估仅基于会议治理过程数据；产出物证据不用于团队成熟度评分。') + ' 会议数据来自已导入会议 CMMI 评审台账，仅用于过程协同证据观察。'}

def team_cmmi_detail(grain, period, team):
    """Return a deterministic, team-scoped evidence view without triggering an LLM call."""
    grain = grain if grain in {'year', 'quarter', 'month'} else 'month'
    date_part = {'month':'month', 'quarter':'quarter', 'year':'year'}[grain]
    summary_rows = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS average_quality_score,
      max(metric_value) FILTER (WHERE metric_key='avg_risk_score') AS average_risk_score,
      max(metric_value) FILTER (WHERE metric_key='action_item_count') AS action_item_count,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
        AND dimension_type='team' AND dimension_value={sql_lit(team)}""")
    summary = summary_rows[0] if summary_rows else {}
    meeting_types = query(f"""SELECT meeting_type, count(*) AS meeting_count,
      round(sum(duration_minutes)::numeric/60,2) AS meeting_hours
      FROM meeting_records WHERE delivery_team={sql_lit(team)}
        AND date_trunc({sql_lit(date_part)}, occurred_at)::date={sql_lit(period)}
      GROUP BY meeting_type ORDER BY meeting_count DESC, meeting_type""")
    communication_rows = query(f"""SELECT count(*) AS evidence_count,
      count(*) FILTER (WHERE action_status IN ('已完成','完成','Closed','Done')) AS closed_actions
      FROM cmmi_communication_evidence
      WHERE delivery_team={sql_lit(team)}
        AND date_trunc({sql_lit(date_part)}, evidence_date)::date={sql_lit(period)}""")
    communication = communication_rows[0] if communication_rows else {}
    efficiency_rows = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate
      FROM metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
        AND dimension_type='team' AND dimension_value={sql_lit(team)}""")
    efficiency = efficiency_rows[0] if efficiency_rows else {}
    evidence = {
        'communication_evidence_available': int(communication.get('evidence_count') or 0) > 0,
        'deliverable_evidence_available': False,
        'communication': communication,
        'deliverables': {'included': False, 'reason': '产出物仅作为组织级证据。'},
    }
    domains = [
        {'code':'PLAN', 'name':'策划', 'scope':'工作策划、承诺和跟踪'},
        {'code':'RDM', 'name':'需求开发与管理', 'scope':'需求沟通、变更与追溯'},
        {'code':'MRO', 'name':'风险与机会管理', 'scope':'风险识别、行动项和升级'},
        {'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能指标、趋势和偏差'},
        {'code':'PQA', 'name':'过程与产品质量保证', 'scope':'会议过程质量与合规证据'},
        {'code':'TS', 'name':'技术解决方案', 'scope':'技术评审和架构决策'},
        {'code':'VV', 'name':'验证与确认', 'scope':'行动项关闭与结果验证'},
    ]
    process_domains = cmmi_target_gap_map(domains, cmmi_target_level(), summary, evidence, [efficiency], meeting_types)
    recommendations = []
    for domain in process_domains:
        if domain['gaps']:
            recommendations.append(f"{domain['code']}：补充“{domain['gaps'][0]}”的会议纪要、责任人与可追溯链接，并在下一个周期复核。")
    if not recommendations:
        recommendations.append('保持当前证据链：每项行动项应明确责任人、完成状态与验证记录，并在下一个周期抽样复核。')
    return {
        'team': team, 'period': period, 'time_grain': grain, 'summary': summary,
        'meeting_types': meeting_types, 'communication': communication, 'efficiency': efficiency,
        'process_domains': process_domains, 'recommendations': recommendations[:3],
        'notice': '团队级过程观察仅使用该团队的会议治理、沟通闭环与交付效能数据。产出物仅参与组织级证据归纳；本观察不构成 CMMI 过程域评级或认证结论。',
    }

def update_cmmi_job(job_id, status, phase, message, **fields):
    additions = [f"status={sql_lit(status)}", f"phase={sql_lit(phase)}", f"message={sql_lit(message)}"]
    additions.extend(f"{key}=now()" if value == 'now()' else f"{key}={sql_lit(value)}" for key, value in fields.items())
    query(f"UPDATE meeting_cmmi_assessment_jobs SET {', '.join(additions)} WHERE job_id={sql_lit(job_id)}")

def run_cmmi_job(job_id):
    rows = query(f"""SELECT j.time_grain, j.period_start, j.dimension_type, j.status,
      coalesce(b.status, '') AS batch_status
      FROM meeting_cmmi_assessment_jobs j LEFT JOIN meeting_cmmi_assessment_batches b ON b.batch_id=j.batch_id
      WHERE j.job_id={sql_lit(job_id)}""")
    if not rows: return
    job = rows[0]
    if job['status'] == 'cancelled' or job.get('batch_status') == 'cancelled': return
    try:
        update_cmmi_job(job_id, 'running', 'collecting_metrics', '正在收集会议治理指标与比较范围。', started_at='now()')
        context = meeting_cmmi_context(job['time_grain'], job['dimension_type'], job['period_start'])
        scope_label = '组织级会议综合与产出物治理' if context.get('evaluation_level') == 'organization' else '团队级会议治理过程域'
        update_cmmi_job(job_id, 'running', 'model_reasoning', f'默认模型正在进行{scope_label}评估。')
        result = analyze(context)
        result_status = 'completed' if result.get('mode') == 'llm' else 'fallback'
        model = model_settings()['model'] if result_status == 'completed' else 'rule_based_fallback'
        cancelled = query(f"""SELECT j.status, coalesce(b.status, '') AS batch_status
          FROM meeting_cmmi_assessment_jobs j LEFT JOIN meeting_cmmi_assessment_batches b ON b.batch_id=j.batch_id
          WHERE j.job_id={sql_lit(job_id)}""")
        if cancelled and (cancelled[0]['status'] == 'cancelled' or cancelled[0].get('batch_status') == 'cancelled'):
            update_cmmi_job(job_id, 'cancelled', 'cancelled', '队列已停止，未保存本周期初筛快照。', completed_at='now()')
            return
        update_cmmi_job(job_id, 'running', 'saving_snapshot', '正在保存评估快照与审计记录。', request_id=result.get('request_id') or '')
        query(f"""INSERT INTO meeting_cmmi_assessment_snapshots
          (time_grain, period_start, dimension_type, model_name, assessment, status, request_id, source_metrics)
          VALUES ({sql_lit(job['time_grain'])}, {sql_lit(job['period_start'])}, {sql_lit(job['dimension_type'])}, {sql_lit(model)}, {sql_lit(result['text'])},
                  {sql_lit(result_status)}, {sql_lit(result.get('request_id') or '')}, {sql_lit(json.dumps(context, ensure_ascii=False))}::jsonb)""")
        update_cmmi_job(job_id, 'completed', 'completed', '评估已完成，新的 CMMI 快照已保存。', request_id=result.get('request_id') or '', completed_at='now()')
    except Exception as error:
        update_cmmi_job(job_id, 'failed', 'failed', '评估任务未完成。', error_message=str(error)[:500], completed_at='now()')

def cmmi_worker():
    while True:
        run_cmmi_job(CMMI_JOB_QUEUE.get())
        CMMI_JOB_QUEUE.task_done()

def ensure_cmmi_worker():
    global CMMI_WORKER_STARTED
    with CMMI_QUEUE_LOCK:
        if not CMMI_WORKER_STARTED:
            threading.Thread(target=cmmi_worker, name='cmmi-assessment-worker', daemon=True).start()
            CMMI_WORKER_STARTED = True

def recover_pending_cmmi_jobs():
    """Restore durable CMMI work interrupted by a previous process.

    The database is the source of truth for assessment jobs. Queue instances are
    intentionally in-memory, so a Flask restart must put persisted work back
    onto the new worker queue. A `running` row has no live worker after this
    process starts, so it is returned to `queued` before recovery. Cancelled
    batches are excluded because their pending jobs are deliberately retained
    only as audit history.
    """
    query("""UPDATE meeting_cmmi_assessment_jobs j
      SET status='queued', phase='queued',
          message='服务重启后已恢复到 CMMI 评估队列。', started_at=NULL
      FROM meeting_cmmi_assessment_batches b
      WHERE j.batch_id=b.batch_id AND j.status='running' AND b.status <> 'cancelled'""")
    query("""UPDATE meeting_cmmi_assessment_jobs
      SET status='queued', phase='queued',
          message='服务重启后已恢复到 CMMI 评估队列。', started_at=NULL
      WHERE batch_id IS NULL AND status='running'""")
    rows = query("""SELECT j.job_id
      FROM meeting_cmmi_assessment_jobs j
      LEFT JOIN meeting_cmmi_assessment_batches b ON b.batch_id=j.batch_id
      WHERE j.status='queued' AND coalesce(b.status, '') <> 'cancelled'
      ORDER BY j.created_at, j.job_id""")
    if not rows:
        return 0
    ensure_cmmi_worker()
    for row in rows:
        CMMI_JOB_QUEUE.put(row['job_id'])
    app.logger.info('Restored %s persisted CMMI assessment job(s) after startup.', len(rows))
    return len(rows)

def enqueue_cmmi_job(grain, dimension, period, batch_id=None):
    job_id = 'cmmi_' + uuid.uuid4().hex
    query(f"""INSERT INTO meeting_cmmi_assessment_jobs
      (job_id, time_grain, period_start, dimension_type, batch_id, status, phase, message)
      VALUES ({sql_lit(job_id)}, {sql_lit(grain)}, {sql_lit(period)}, {sql_lit(dimension)}, {sql_lit(batch_id) if batch_id else 'NULL'}, 'queued', 'queued', '已加入 CMMI 评估队列，等待前序任务完成。')""")
    ensure_cmmi_worker()
    CMMI_JOB_QUEUE.put(job_id)
    return job_id

def enqueue_cmmi_batch(grain, dimension):
    periods = query(f"SELECT DISTINCT period_start FROM metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type='all' ORDER BY period_start")
    if not periods: raise ValueError('当前时间粒度没有可评价的交付效能周期。')
    batch_id = 'cmmi_batch_' + uuid.uuid4().hex
    jobs = [('cmmi_' + uuid.uuid4().hex, row['period_start']) for row in periods]
    job_values = ','.join(
        f"({sql_lit(job_id)},{sql_lit(grain)},{sql_lit(period)},{sql_lit(dimension)},'queued','queued','已加入 CMMI 评估队列，等待前序任务完成。',{sql_lit(batch_id)})"
        for job_id, period in jobs
    )
    query(f"""BEGIN;
      INSERT INTO meeting_cmmi_assessment_batches (batch_id,time_grain,dimension_type,total_count,status,message)
      VALUES ({sql_lit(batch_id)},{sql_lit(grain)},{sql_lit(dimension)},{len(jobs)},'queued','已加入全周期 CMMI 3.0 PA 初筛队列。');
      INSERT INTO meeting_cmmi_assessment_jobs (job_id,time_grain,period_start,dimension_type,status,phase,message,batch_id)
      VALUES {job_values};
      COMMIT;""")
    ensure_cmmi_worker()
    for job_id, _ in jobs:
        CMMI_JOB_QUEUE.put(job_id)
    return batch_id, len(periods)

@app.get('/api/meetings/cmmi-assessment')
def meeting_cmmi_assessment():
    grain = request.args.get('grain', 'month')
    dimension = request.args.get('dimension', 'team')
    period = request.args.get('period', '')
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'} or not period:
        return jsonify({'snapshot':None})
    rows = query(f"""SELECT model_name, assessment, status, request_id, source_metrics, created_at
      FROM meeting_cmmi_assessment_snapshots WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type={sql_lit(dimension)}
      ORDER BY created_at DESC LIMIT 1""")
    if rows and isinstance(rows[0].get('source_metrics'), str):
        try: rows[0]['source_metrics'] = json.loads(rows[0]['source_metrics'])
        except ValueError: rows[0]['source_metrics'] = {}
    return jsonify({'snapshot': rows[0] if rows else None})

@app.get('/api/cmmi/periods')
def cmmi_assessment_periods():
    """CMMI review follows the delivery-efficiency timeline, not meeting availability alone."""
    grain = request.args.get('grain', 'month')
    if grain not in {'year', 'quarter', 'month'}:
        return jsonify({'error': '请提供月度、季度或年度时间粒度。'}), 400
    periods = query(f"""SELECT DISTINCT period_start, period_label FROM metric_eav
      WHERE time_grain={sql_lit(grain)} AND dimension_type='all' ORDER BY period_start""")
    return jsonify({'grain': grain, 'periods': periods})

@app.get('/api/meetings/cmmi-assessment/context')
def meeting_cmmi_assessment_context():
    grain = request.args.get('grain', 'month')
    dimension = request.args.get('dimension', 'team')
    period = request.args.get('period', '')
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'} or not period:
        return jsonify({'error':'请先选择有效的评价范围。'}), 400
    return jsonify({'context':meeting_cmmi_context(grain, dimension, period)})

@app.get('/api/meetings/cmmi-assessment/team-detail')
def meeting_cmmi_team_detail():
    grain = request.args.get('grain', 'month')
    period = request.args.get('period', '')
    team = request.args.get('team', '').strip()
    if grain not in {'year', 'quarter', 'month'} or not period or not team:
        return jsonify({'error':'请提供有效的时间粒度、周期和团队。'}), 400
    return jsonify({'detail': team_cmmi_detail(grain, period, team)})

@app.post('/api/meetings/cmmi-assessment/refresh')
def refresh_meeting_cmmi_assessment():
    payload = request.get_json(silent=True) or {}
    grain = str(payload.get('grain', 'month'))
    dimension = str(payload.get('dimension', 'team'))
    period = str(payload.get('period', ''))
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'}:
        return jsonify({'error':'请先选择有效的时间粒度、比较维度和周期。'}), 400
    if payload.get('refresh_scope') == 'grain':
        try:
            batch_id, total = enqueue_cmmi_batch(grain, dimension)
            return jsonify({'batch_id':batch_id, 'status':'queued', 'total_count':total, 'message':f'已加入 {total} 个{GRAINS[grain]}周期的 CMMI 3.0 PA 初筛队列。'}), 202
        except ValueError as error:
            return jsonify({'error':str(error)}), 400
    if not period:
        return jsonify({'error':'请先选择有效的周期。'}), 400
    job_id = enqueue_cmmi_job(grain, dimension, period)
    return jsonify({'job_id':job_id, 'status':'queued', 'message':'已加入 CMMI 评估队列。'}), 202

@app.get('/api/meetings/cmmi-assessment/jobs/<job_id>')
def cmmi_assessment_job(job_id):
    rows = query(f"""SELECT job_id, status, phase, message, request_id, error_message, created_at, started_at, completed_at
      FROM meeting_cmmi_assessment_jobs WHERE job_id={sql_lit(job_id)}""")
    if not rows: return jsonify({'error':'评估任务不存在。'}), 404
    return jsonify({'job':rows[0]})

@app.get('/api/meetings/cmmi-assessment/batches/<batch_id>')
def cmmi_assessment_batch(batch_id):
    rows = query(f"""SELECT b.batch_id,b.time_grain,b.dimension_type,b.total_count,b.status,b.message,
      count(j.job_id) AS job_count,
      count(j.job_id) FILTER (WHERE j.status='completed') AS completed_count,
      count(j.job_id) FILTER (WHERE j.status='failed') AS failed_count,
      count(j.job_id) FILTER (WHERE j.status='running') AS running_count
      FROM meeting_cmmi_assessment_batches b LEFT JOIN meeting_cmmi_assessment_jobs j ON j.batch_id=b.batch_id
      WHERE b.batch_id={sql_lit(batch_id)} GROUP BY b.batch_id""")
    if not rows: return jsonify({'error':'批量初筛任务不存在。'}), 404
    batch = rows[0]; completed = int(batch.get('completed_count') or 0); failed = int(batch.get('failed_count') or 0); total = int(batch.get('total_count') or 0); jobs = int(batch.get('job_count') or 0)
    if batch['status'] == 'cancelled':
        batch['message'] = batch.get('message') or '队列已停止；已完成的周期快照会保留。'
    elif jobs != total:
        batch['status'] = 'failed'
        batch['message'] = f'批次任务不完整：预期 {total} 个周期，实际创建 {jobs} 个任务。请重新刷新 PA 初筛。'
    else:
        batch['status'] = 'completed' if completed + failed >= total else ('running' if int(batch.get('running_count') or 0) else 'queued')
        batch['message'] = f"已完成 {completed} / {total} 个周期" + (f"，失败 {failed} 个。" if failed else '。')
    return jsonify({'batch':batch})

@app.get('/api/meetings/cmmi-assessment/batches/latest')
def latest_cmmi_assessment_batch():
    grain = request.args.get('grain', 'month')
    dimension = request.args.get('dimension', 'organization')
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'}:
        return jsonify({'batch':None})
    rows = query(f"""SELECT batch_id FROM meeting_cmmi_assessment_batches
      WHERE time_grain={sql_lit(grain)} AND dimension_type={sql_lit(dimension)}
      ORDER BY created_at DESC LIMIT 1""")
    if not rows: return jsonify({'batch':None})
    return cmmi_assessment_batch(rows[0]['batch_id'])

@app.post('/api/meetings/cmmi-assessment/batches/<batch_id>/cancel')
def cancel_cmmi_assessment_batch(batch_id):
    rows = query(f"SELECT status FROM meeting_cmmi_assessment_batches WHERE batch_id={sql_lit(batch_id)}")
    if not rows: return jsonify({'error':'批量初筛任务不存在。'}), 404
    if rows[0]['status'] in {'completed', 'failed', 'cancelled'}:
        return jsonify({'error':'该批次已经结束，无法停止。'}), 409
    query(f"""BEGIN;
      UPDATE meeting_cmmi_assessment_batches SET status='cancelled', message='队列已由用户停止；已完成的周期快照会保留。', completed_at=now()
      WHERE batch_id={sql_lit(batch_id)};
      UPDATE meeting_cmmi_assessment_jobs SET status='cancelled', phase='cancelled', message='队列已停止。', completed_at=now()
      WHERE batch_id={sql_lit(batch_id)} AND status='queued';
      COMMIT;""")
    return jsonify({'batch_id':batch_id, 'status':'cancelled', 'message':'队列已停止；正在推理的任务将不会保存新的快照。'})

@app.post('/api/ai/insight')
def ai_insight():
    context=request.get_json(silent=True) or {}
    return ai_analyze_payload({'context': context})

@app.post("/api/settings/completed-statuses")
def update_completed_statuses():
    values = request.get_json(silent=True) or {}
    statuses = [str(item).strip() for item in values.get("statuses", []) if str(item).strip()]
    if not statuses:
        return jsonify({"error": "至少保留一个完成状态。"}), 400
    payload = json.dumps(statuses, ensure_ascii=False)
    query(f"UPDATE metric_settings SET setting_value = {sql_lit(payload)}::jsonb, updated_at = now() WHERE setting_key = 'completed_statuses'")
    query("SELECT refresh_metric_eav()")
    query("SELECT refresh_sa_metric_eav()")
    return jsonify({"completed_statuses": statuses})

if __name__ == "__main__":
    recover_pending_cmmi_jobs()
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5003")), debug=False, threaded=True)
