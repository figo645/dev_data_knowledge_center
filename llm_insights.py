"""OpenAI-compatible chart insight adapter with deterministic fallback."""
import json, os, re, uuid
from pathlib import Path
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from ai_audit import log_usage, log_workflow

DEFAULT_MODEL = 'qwen3.5:35b'
SUPPORTED_MODELS = ('qwen3.5:35b', 'gemma4:31b-it-q8_0', 'gemma4:31b-it-q4_K_M', 'qwen3:4b')
ALGORITHMIC_NOTICE = '已基于受控事实、规则与已检索证据生成结论。'
_capability_provider = lambda: True

def set_capability_provider(provider):
    """Install the application's persisted AI capability policy."""
    global _capability_provider
    _capability_provider = provider

def _capability_enabled():
    try:
        return bool(_capability_provider())
    except Exception:
        # A policy lookup failure must not accidentally permit an inference.
        return False

def _is_local_ollama_url(base_url):
    parsed = urlparse(str(base_url or ''))
    return parsed.hostname in {'127.0.0.1', 'localhost', '::1'} and parsed.port == 11434

def _can_call_model(config):
    return bool(config.get('api_key')) or _is_local_ollama_url(config.get('base_url'))

def _request_headers(api_key, streaming=False):
    headers = {'Content-Type':'application/json'}
    if api_key:
        headers['Authorization'] = 'Bearer ' + api_key
    if streaming:
        headers['Accept'] = 'text/event-stream'
    return headers

def _chat_messages(prompt, config):
    return [
        {'role':'system','content':'你是严谨、可审计的交付效能分析助手。'},
        {'role':'user','content':prompt},
    ]

def _max_output_tokens(context, config):
    requested = int(context.get('max_tokens', 320))
    if context.get('assessment_kind') == 'stella_report':
        return max(420, min(requested, 560))
    if _is_local_ollama_url(config.get('base_url')) and config.get('model') == 'qwen3:4b':
        # This installed Qwen3 weight is a Thinking variant. Empirical local tests
        # show 800 tokens ends during reasoning; 2048 reaches the final content.
        return max(2048, min(requested, 2400))
    return max(80, min(requested, 800))

def _config_path():
    return Path(os.getenv('LLM_CONFIG_PATH', Path(__file__).with_name('llm_config.json')))

def _saved_config():
    path=_config_path()
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

def _active_profile(saved):
    profiles = saved.get('profiles') if isinstance(saved.get('profiles'), list) else []
    if not profiles:
        return None
    active_id = str(saved.get('active_profile_id') or '')
    return next((item for item in profiles if isinstance(item, dict) and item.get('id') == active_id), profiles[0])

def _config():
    saved = _saved_config()
    profile = _active_profile(saved) or {}
    return {'api_key': os.getenv('LLM_API_KEY', profile.get('api_key', saved.get('api_key',''))).strip(),
            'base_url': os.getenv('LLM_BASE_URL', profile.get('base_url', saved.get('base_url','https://api.openai.com/v1'))).rstrip('/'),
            'model': os.getenv('LLM_MODEL', profile.get('model', saved.get('model',DEFAULT_MODEL))).strip(),
            'timeout_seconds': int(os.getenv('LLM_TIMEOUT_SECONDS', saved.get('timeout_seconds', 0))),
            'profile_id': str(profile.get('id') or '')}

def _public_profiles(saved):
    profiles = saved.get('profiles') if isinstance(saved.get('profiles'), list) else []
    if not profiles and any(saved.get(key) for key in ('model', 'base_url', 'api_key')):
        profiles = [{'id':'default','name':'默认模型配置','model':saved.get('model', DEFAULT_MODEL), 'base_url':saved.get('base_url', 'https://api.openai.com/v1'), 'api_key':saved.get('api_key','')}]
    active_id = str(saved.get('active_profile_id') or profiles[0].get('id') or 'default')
    return [{'id':str(item.get('id') or ''), 'name':str(item.get('name') or item.get('model') or '未命名配置'),
             'model':str(item.get('model') or DEFAULT_MODEL), 'base_url':str(item.get('base_url') or ''),
             'has_api_key':bool(item.get('api_key')), 'local_ollama':_is_local_ollama_url(item.get('base_url')),
             'active':str(item.get('id') or '') == active_id}
            for item in profiles if isinstance(item, dict)]

def model_settings():
    config = _config()
    profiles = _public_profiles(_saved_config())
    return {'model': config['model'], 'base_url': config['base_url'], 'available_models': list(SUPPORTED_MODELS),
            'profiles': profiles, 'active_profile_id': config['profile_id'] or next((item['id'] for item in profiles if item['active']), ''),
            'managed_by_environment': bool(os.getenv('LLM_MODEL') or os.getenv('LLM_BASE_URL') or os.getenv('LLM_API_KEY'))}

def update_model(model):
    if model not in SUPPORTED_MODELS:
        raise ValueError('不支持的模型。')
    if os.getenv('LLM_MODEL'):
        raise ValueError('当前模型由 LLM_MODEL 环境变量管理，不能在页面中修改。')
    path = _config_path()
    saved = _saved_config()
    active = _active_profile(saved)
    if active:
        active['model'] = model
    else:
        saved['model'] = model
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + '\n')
    path.chmod(0o600)
    return model_settings()

def save_model_profile(payload):
    if os.getenv('LLM_MODEL') or os.getenv('LLM_BASE_URL') or os.getenv('LLM_API_KEY'):
        raise ValueError('当前模型连接由服务器环境变量管理，页面配置已锁定。')
    profile_id = str(payload.get('id') or '').strip()
    name = str(payload.get('name') or '').strip()
    model = str(payload.get('model') or '').strip()
    base_url = str(payload.get('base_url') or '').strip().rstrip('/')
    api_key = str(payload.get('api_key') or '').strip()
    if not profile_id or not re.match(r'^[a-zA-Z0-9_-]{2,64}$', profile_id):
        raise ValueError('配置标识仅支持 2-64 位字母、数字、下划线或连字符。')
    if not name or not model or not base_url:
        raise ValueError('请填写配置名称、模型名与 Base URL。')
    saved = _saved_config(); profiles = saved.get('profiles') if isinstance(saved.get('profiles'), list) else []
    if not profiles and any(saved.get(key) for key in ('model', 'base_url', 'api_key')):
        profiles = [{'id':'default','name':'默认模型配置','model':saved.get('model', DEFAULT_MODEL), 'base_url':saved.get('base_url', 'https://api.openai.com/v1'), 'api_key':saved.get('api_key','')}]
    existing = next((item for item in profiles if isinstance(item, dict) and item.get('id') == profile_id), None)
    if existing:
        existing.update({'name':name,'model':model,'base_url':base_url})
        if api_key: existing['api_key'] = api_key
    else:
        profiles.append({'id':profile_id,'name':name,'model':model,'base_url':base_url,'api_key':api_key})
    saved.pop('model', None); saved.pop('base_url', None); saved.pop('api_key', None)
    saved['profiles'] = profiles
    if payload.get('activate') or not saved.get('active_profile_id'):
        saved['active_profile_id'] = profile_id
    path = _config_path(); path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + '\n'); path.chmod(0o600)
    return model_settings()

def activate_model_profile(profile_id):
    if os.getenv('LLM_MODEL') or os.getenv('LLM_BASE_URL') or os.getenv('LLM_API_KEY'):
        raise ValueError('当前模型连接由服务器环境变量管理，页面配置已锁定。')
    saved = _saved_config(); profiles = saved.get('profiles') if isinstance(saved.get('profiles'), list) else []
    if not any(isinstance(item, dict) and item.get('id') == profile_id for item in profiles):
        raise ValueError('模型配置不存在。')
    saved['active_profile_id'] = profile_id
    path = _config_path(); path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + '\n'); path.chmod(0o600)
    return model_settings()

def delete_model_profile(profile_id):
    if os.getenv('LLM_MODEL') or os.getenv('LLM_BASE_URL') or os.getenv('LLM_API_KEY'):
        raise ValueError('当前模型连接由服务器环境变量管理，页面配置已锁定。')
    saved = _saved_config(); profiles = saved.get('profiles') if isinstance(saved.get('profiles'), list) else []
    kept = [item for item in profiles if not (isinstance(item, dict) and item.get('id') == profile_id)]
    if len(kept) == len(profiles): raise ValueError('模型配置不存在。')
    if not kept: raise ValueError('至少保留一个模型配置。')
    saved['profiles'] = kept
    if saved.get('active_profile_id') == profile_id: saved['active_profile_id'] = kept[0].get('id')
    path = _config_path(); path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + '\n'); path.chmod(0o600)
    return model_settings()

def model_health():
    """Check the model registry without submitting an inference request."""
    config = _config()
    result = {
        'base_url': config['base_url'],
        'model': config['model'],
        'api_key_configured': bool(config['api_key']),
        'status': 'checking' if _can_call_model(config) else 'not_configured',
        'model_available': None,
    }
    if not _can_call_model(config):
        return result
    try:
        request = Request(
            config['base_url'] + '/models',
            headers=_request_headers(config['api_key']),
            method='GET',
        )
        started = time.time()
        with urlopen(request, timeout=8) as response:
            payload = json.loads(response.read())
        models = payload.get('data', []) if isinstance(payload, dict) else []
        model_ids = {str(item.get('id', '')) for item in models if isinstance(item, dict)}
        result.update({
            'status': 'reachable',
            'latency_ms': round((time.time() - started) * 1000),
            'model_available': config['model'] in model_ids,
            'available_models': len(model_ids),
        })
    except Exception as error:
        # Some Open WebUI-compatible deployments expose chat completions but not
        # a responsive model registry. Do not conflate that with inference health.
        result.update({'status': 'registry_unavailable', 'message': str(error)[:240]})
    return result

def _report_evidence_brief(context):
    """Feed precomputed management facts, never raw EAV lists, to report models."""
    def number(value):
        try: return round(float(value), 2)
        except (TypeError, ValueError): return None
    def mean(values):
        values = [value for value in values if value is not None]
        return round(sum(values) / len(values), 2) if values else None
    brief = []
    for fact in (context.get('facts') or []):
        if not isinstance(fact, dict):
            continue
        item = {key: fact.get(key) for key in ('source', 'period', 'scope', 'boundary') if fact.get(key) not in (None, '', {}, [])}
        if fact.get('periods'):
            periods = fact.get('periods') or []
            latest, previous = periods[-1], periods[-2] if len(periods) > 1 else {}
            item['computed_trend'] = {
                'latest_period':latest.get('period_label'), 'delivery_count':number(latest.get('delivery_count')),
                'story_points':number(latest.get('story_points')), 'throughput':number(latest.get('throughput')),
                'defect_rate':number(latest.get('defect_rate')),
                'throughput_change':number(latest.get('throughput')) - number(previous.get('throughput')) if number(latest.get('throughput')) is not None and number(previous.get('throughput')) is not None else None,
                'defect_rate_change':number(latest.get('defect_rate')) - number(previous.get('defect_rate')) if number(latest.get('defect_rate')) is not None and number(previous.get('defect_rate')) is not None else None,
                'period_count':len(periods),
            }
        if fact.get('teams'):
            teams = fact.get('teams') or []
            throughput = [number(row.get('throughput')) for row in teams]
            defects = [number(row.get('defect_rate')) for row in teams]
            top = max(teams, key=lambda row:number(row.get('throughput')) or float('-inf')) if teams else {}
            quality_risk = max(teams, key=lambda row:number(row.get('defect_rate')) or float('-inf')) if teams else {}
            item['computed_comparison'] = {'team_count':len(teams), 'average_throughput':mean(throughput),
                'average_defect_rate':mean(defects), 'top_throughput_team':top.get('team'),
                'top_throughput':number(top.get('throughput')), 'highest_defect_team':quality_risk.get('team'),
                'highest_defect_rate':number(quality_risk.get('defect_rate'))}
        if fact.get('architects'):
            rows = fact.get('architects') or []
            first = rows[0] if rows else {}
            item['computed_architects'] = {'architect_count':len(rows), 'top_architect':first.get('architect'),
                'top_score':number(first.get('score')), 'top_rank':number(first.get('rank'))}
        if fact.get('metrics'):
            metrics = fact.get('metrics') or {}
            item['computed_metrics'] = {key:number(metrics.get(key)) for key in sorted(metrics)[:8]}
        if fact.get('summary'):
            item['computed_summary'] = {key:number(value) if key not in {'source'} else value for key,value in (fact.get('summary') or {}).items()}
        if fact.get('endpoints'):
            rows = fact.get('endpoints') or []
            item['computed_operations'] = {'endpoint_count':len(rows), 'ticket_count':sum(number(row.get('ticket_count')) or 0 for row in rows),
                'overdue_count':sum(number(row.get('overdue_count')) or 0 for row in rows)}
        if fact.get('candidates'):
            item['candidate_count'] = len(fact.get('candidates') or [])
        brief.append(item)
    knowledge = [str(item.get('title') or '')[:80] for item in (context.get('knowledge_context') or [])[:2] if isinstance(item, dict) and item.get('title')]
    return {'scope':context.get('scope') or {}, 'report_template':context.get('report_template') or '',
            'report_sections':context.get('report_sections') or [], 'precomputed_management_facts':brief, 'knowledge_titles':knowledge,
            'data_boundary':context.get('data_boundary') or ''}


def _prompt(context):
    if context.get('assessment_kind') == 'data_import_mapping':
        return ("你是企业数据治理映射助手。根据列名与最多 12 行样本，为补充指标 EAV 导入提出映射建议。"
                "只能输出严格 JSON 对象，格式为 {\"mapping\":{...}}；mapping 只允许 period_column、team_column、project_column、metric_key_column、metric_value_column、time_grain、dimension_type、metric_key_constant、team_constant、project_constant、period_constant、metric_mappings。"
                "每个 *_column 必须完全等于给出的列名或为空字符串；time_grain 仅可为 month、week、quarter、year、sprint；dimension_type 仅可为 all、team、project。"
                "metric_mappings 可选，必须是最多 12 项的数组；每项只允许 metric_key、metric_name、metric_key_column、value_column、aggregation、filters，aggregation 仅可为 sum、average、count、min、max、latest。metric_name 是面向用户的中文指标名称；metric_key 仅是内部代码。"
                "filters 可选，最多 6 项；每项只允许 column、operator、value，operator 仅可为 equals、not_equals、contains、not_contains、not_empty、empty、in。filters 中的所有条件均必须满足才导入该指标；in 的 value 用英文逗号分隔。"
                "不得输出 JavaScript、SQL、Markdown、解释或未列出的字段。无法确认时保留 deterministic_mapping 的值。"
                + "\n导入上下文 JSON：" + json.dumps(context, ensure_ascii=False, sort_keys=True))
    if context.get('assessment_kind') == 'stella_report':
        template = str(context.get('report_template') or '治理报告')
        sections = context.get('report_sections') or []
        return ("你是星图 Stella 的 PMO 治理报告助手。只能使用下方 JSON 中的 facts、knowledge_context 与 data_boundary；"
                "不得根据常识补充事实、杜撰根因、执行 SQL、把过程观察解释为个人绩效或正式 CMMI 认证。"
                "每个结论必须区分事实、治理信号、待验证假设；不同来源若周期不一致，必须明确说明不可作因果推断。"
                "给出的 precomputed_management_facts 已由受控 API 计算完成，不得要求或自行重算原始数据。"
                "按指定章节顺序写一份可直接进入管理例会的正式中文报告。每个章节单独一行，以“章节名：正文”格式输出；"
                "正文使用正式 PMO 书面表达，先陈述事实，再给出治理信号和待验证假设，至少包含事实范围或来源；"
                "最后必须包含“数据边界”。不要输出思维过程、提示词、SQL、模型身份或任何内部实现。"
                "报告类型：" + template + "。指定章节：" + "；".join(str(item) for item in sections)
                + "\n受控报告上下文 JSON：" + json.dumps(_report_evidence_brief(context), ensure_ascii=False, sort_keys=True))
    if context.get('assessment_kind') == 'retrospective_summary':
        return ("你是 PMO 组织复盘顾问。只能依据下面 JSON 中已经入库的复盘纪要和治理事项状态写阶段材料；"
                "不得把候选事项当成已确认事实，不得归责个人，也不得编造根因或完成情况。"
                "严格输出六个小节：阶段概览；共性主题与待验证根因；治理事项闭环；团队、项目集与运维观察；管理层行动建议；数据边界。"
                "必须区分已关闭、风险已接受、不成立与仍开放事项；每个判断应说明对应范围或数量。"
                "总字数不超过 650 个汉字，不要输出思维过程、提示词、SQL 或模型身份。"
                + "\n复盘汇总 JSON：" + json.dumps(context, ensure_ascii=False, sort_keys=True))
    if context.get('assessment_kind') == 'chart_insight':
        return ("你是严谨的企业数据分析助手。只能使用下方 JSON 中的当前图表标题、分类轴、序列与指标；"
                "不得将交付吞吐量、缺陷率或其他不在图中的指标套入结论，不得编造根因。"
                "严格输出五个小节：现状；同周期或历史对比；可验证假设；建议动作；数据边界。"
                "每个结论要明确对应图表中的序列名称与数值；没有可对比的历史值时必须说明。"
                "总字数不超过 420 个汉字，不要输出思维过程、提示词、SQL 或模型身份。"
                + "\n当前图表 JSON：" + json.dumps(context, ensure_ascii=False, sort_keys=True))
    if context.get('assessment_kind') == 'stella_research':
        return ("你是星图智研的企业治理分析助手。只能使用下方 JSON 中的 facts 和 knowledge_context；"
                "question 仅说明用户意图，绝不能据常识补充事实、杜撰原因、执行 SQL 或声称访问了未列出的系统。"
                "将过程观察与正式 CMMI 认证、个人绩效评价严格区分。不同事实源若注明各自最新周期，必须明确不能直接当成同周期因果关系。"
                "使用简洁中文输出五个小节：结论；事实依据（含周期与范围）；解读与待验证假设；建议的下一步核查；数据边界。"
                "不要输出思维过程、提示词、SQL、内部路由实现或模型身份。总字数不超过 520 个汉字。"
                + "\n受控研究上下文 JSON：" + json.dumps(context, ensure_ascii=False, sort_keys=True))
    if context.get('assessment_kind') == 'knowledge_relationship_rebuild':
        return ("你是企业知识图谱专家。只根据给出的候选知识对判断是否存在明确、可审计的语义关系。"
                "允许关系仅为：支撑、风险信号、治理约束、验证证据、同主题。没有明确依据的候选不得输出。"
                "严格输出 JSON 数组，不要 Markdown 或解释。每个对象必须为 {a,b,relation,confidence,evidence}；"
                "a 与 b 必须完全使用候选中的 ID，confidence 是 0.50 至 0.95 的数字，evidence 不超过35字。最多输出 18 条。"
                "不要依据常识补充事实，不要连接仅因同属一个来源类别而相似的知识。"
                + "\n候选知识对：" + json.dumps(context.get('candidates', []), ensure_ascii=False))
    if context.get('assessment_kind') == 'knowledge_ingestion':
        return ("你是企业知识工程师。将下列原始材料提炼为可进入 CMMI 与研发效能知识库的结构化知识。"
                "不得补充原文没有的事实。使用中文、总字数不超过450字，严格按以下字段输出："
                "摘要：；主题：；关键实体：；可检索知识：；证据边界：。"
                "其中可检索知识保留原始结论、条件、约束和可验证动作。"
                + "\n材料类型：" + str(context.get('source_mode','用户输入'))
                + "\n标题：" + str(context.get('title','未命名知识'))
                + "\n原始内容：" + str(context.get('content',''))[:12000])
    if context.get('assessment_kind') == 'meeting_cmmi':
        level = context.get('evaluation_level', 'team')
        if level == 'organization':
            scope_instruction = ("当前为组织级初筛：仅可基于组织汇总会议治理和组织级产出物证据评价。"
                "使用 CMMI 3.0 Practice Areas：GOV 治理、MPA 过程资产管理、PCM 过程管理、MPM 绩效与度量管理、PQA 过程与产品质量保证、MRO 风险与机会管理、TS 技术解决方案、VV 验证与确认。团队会议数据仅作为组织层输入，不得归责给个人或单个团队。"
                "若 deliverable_temporal_notice 非空，产出物是无日期的当前真实基线，只能描述当前状态，不能推断或评分历史月份状态。")
        else:
            scope_instruction = ("当前为团队或项目集级初筛：使用 CMMI 3.0 Practice Areas：PLAN 策划、RDM 需求开发与管理、MRO 风险与机会管理、MPM 绩效与度量管理、PQA 过程与产品质量保证、TS 技术解决方案、VV 验证与确认。"
                "产出物属于组织级证据，不得用于团队成熟度评分；如已上传，只能提示组织层可用。")
        return ("你同时是 CMMI 过程改进顾问和企业交付 AI 专家。" + scope_instruction + "仅依据下面 JSON 的效能、会议、人工证据和 knowledge_context 检索知识作初筛；knowledge_context 是参考框架，不可虚构未提供的审计证据，"
                "target_maturity_level 是组织自行设定的改进目标，不是系统的定级结论。围绕每个 process_domains.requirements 说明已覆盖要求、待补要求与可验证动作；只能引用 coverage_percent 作为目标要求证据覆盖率。"
                "不得把模拟数据当作真实会议纪要，也不得臆测人员责任或未提供的证据。严禁输出 CMMI 等级结论、成熟度级别或能力等级断言，严禁输出平均 CMMI 分数，或把合规率、会议质量等内部指标解释为过程域能力评分。"
                "若 communication_management_available 或 deliverable_evidence_available 为 false，明确仅按剩余可用数据进行范围受限评价，"
                "只提出待补充证据，不要给出该项的肯定结论。使用中文输出六个小节：执行摘要；PA 证据矩阵（每项以 PA 代码开头）；"
                "证据链与覆盖范围；过程风险与机会；管理层验证动作；证据缺口与评价边界。"
                "每项说明数据覆盖范围，全文不超过 650 个汉字。"
                +"\nCMMI 初筛指标 JSON："+json.dumps(context,ensure_ascii=False,sort_keys=True))
    return ("你是交付效能分析师。只根据以下 JSON 指标进行解读，不编造未提供的事实或根因。"
            "使用简洁中文输出四段：现状；对比；可验证假设；下一步核查。总字数不超过 350 个汉字。"
            +"\n指标 JSON："+json.dumps(context,ensure_ascii=False,sort_keys=True))

def _audit_feature(context):
    return {'meeting_cmmi':'cmmi_pa_screening', 'knowledge_ingestion':'knowledge_ingestion',
            'knowledge_relationship_rebuild':'knowledge_relationship_rebuild', 'stella_research':'stella_research',
            'retrospective_summary':'pmo_retrospective_summary', 'stella_report':'stella_report_generation',
            'data_import_mapping':'data_import_mapping'}.get(str(context.get('assessment_kind') or ''), 'chart_insight')

def analyze(context):
    config=_config(); key=config['api_key']; base=config['base_url']; model=config['model']
    request_id='llm_'+uuid.uuid4().hex
    prompt=_prompt(context)
    started=time.time()
    if context.get('execution_mode') == 'algorithm' or not _capability_enabled():
        fallback = _fallback(context, disabled=True)
        log_usage(_audit_feature(context),'algorithmic','',prompt,fallback['text'],0,'fallback',request_id=request_id)
        log_workflow(context,'fallback',0,'algorithmic')
        fallback.update({'request_id':request_id, 'warning':ALGORITHMIC_NOTICE})
        return fallback
    if _can_call_model(config):
        try:
            max_tokens = _max_output_tokens(context, config)
            body=json.dumps({'model':model,'messages':_chat_messages(prompt, config),'temperature':0.1,'stream':False,'max_tokens':max_tokens}).encode()
            req=Request(base+'/chat/completions',data=body,headers=_request_headers(key),method='POST')
            timeout_seconds = config['timeout_seconds']
            # Zero means wait for the model to finish; do not mistake long inference for failure.
            with urlopen(req, timeout=timeout_seconds or None) as response: payload=json.loads(response.read())
            text=payload['choices'][0]['message']['content']; elapsed=(time.time()-started)*1000
            log_usage(_audit_feature(context),'open_webui',model,prompt,text,elapsed,'success',request_id=request_id);log_workflow(context,'success',elapsed,'open_webui')
            return {'mode':'llm','text':text,'request_id':request_id}
        except Exception as error:
            fallback=_fallback(context); elapsed=(time.time()-started)*1000;log_usage(_audit_feature(context),'open_webui',model,prompt,fallback['text'],elapsed,'fallback',request_id=request_id);log_workflow(context,'fallback',elapsed,'open_webui');fallback.update({'request_id':request_id,'warning':'模型调用失败，已切换至规则解读：'+str(error)}); return fallback
    fallback=_fallback(context);log_usage(_audit_feature(context),'rule','',prompt,fallback['text'],0,'fallback',request_id=request_id);log_workflow(context,'fallback',0,'rule');fallback['request_id']=request_id;return fallback

def analyze_stream(context):
    """Yield public SSE events while retaining one fixed model protocol and audit path."""
    config=_config(); key=config['api_key']; base=config['base_url']; model=config['model']
    request_id='llm_'+uuid.uuid4().hex; prompt=_prompt(context); started=time.time(); parts=[]
    if context.get('execution_mode') == 'algorithm' or not _capability_enabled():
        fallback = _fallback(context, disabled=True)
        log_usage(_audit_feature(context),'algorithmic','',prompt,fallback['text'],0,'fallback',request_id=request_id)
        log_workflow(context,'fallback',0,'algorithmic')
        yield {'event':'meta','data':{'request_id':request_id,'provider':'algorithmic','model':'算法与检索','status':'fallback'}}
        yield {'event':'complete','data':{'status':'fallback','provider':'algorithmic','request_id':request_id,'analysis':fallback['text'],'warning':ALGORITHMIC_NOTICE}}
        return
    yield {'event':'meta','data':{'request_id':request_id,'provider':'open_webui','model':model,'status':'started'}}
    if not _can_call_model(config):
        fallback=_fallback(context); log_usage(_audit_feature(context),'rule','',prompt,fallback['text'],0,'fallback',request_id=request_id); log_workflow(context,'fallback',0,'rule')
        yield {'event':'complete','data':{'status':'fallback','provider':'rule_based_fallback','request_id':request_id,'analysis':fallback['text'],'warning':fallback['warning']}}
        return
    try:
        max_tokens = _max_output_tokens(context, config)
        body=json.dumps({'model':model,'messages':_chat_messages(prompt, config),'temperature':0.1,'stream':True,'max_tokens':max_tokens}).encode()
        req=Request(base+'/chat/completions',data=body,headers=_request_headers(key, streaming=True),method='POST')
        with urlopen(req, timeout=config['timeout_seconds'] or None) as response:
            for raw_line in response:
                line=raw_line.decode('utf-8', errors='replace').strip()
                if not line.startswith('data:'): continue
                encoded=line[5:].strip()
                if encoded=='[DONE]': break
                chunk=json.loads(encoded)
                delta=((chunk.get('choices') or [{}])[0].get('delta') or {}).get('content')
                if delta:
                    parts.append(delta)
                    yield {'event':'delta','data':{'text':delta}}
        text=''.join(parts).strip()
        if not text: raise ValueError('模型流未包含可展示内容')
        elapsed=(time.time()-started)*1000
        log_usage(_audit_feature(context),'open_webui',model,prompt,text,elapsed,'success',request_id=request_id); log_workflow(context,'success',elapsed,'open_webui')
        yield {'event':'complete','data':{'status':'completed','provider':'open_webui','request_id':request_id,'analysis':text}}
    except Exception as error:
        fallback=_fallback(context); elapsed=(time.time()-started)*1000
        log_usage(_audit_feature(context),'open_webui',model,prompt,fallback['text'],elapsed,'fallback',request_id=request_id); log_workflow(context,'fallback',elapsed,'open_webui')
        detail = str(error)
        if _is_local_ollama_url(base) and model == 'qwen3:4b' and '模型流未包含可展示内容' in detail:
            detail = '当前本机 qwen3:4b 为 Thinking 权重，在输出预算内仅生成内部推理，未生成可展示结论。请切换到 Gemma，或安装 Qwen3 4B Instruct / 升级支持 think:false 的 Ollama。'
        yield {'event':'complete','data':{'status':'fallback','provider':'rule_based_fallback','request_id':request_id,'analysis':fallback['text'],'warning':'模型调用失败，已切换至规则解读：'+detail}}

def _fallback(c, disabled=False):
    policy_notice = ALGORITHMIC_NOTICE if disabled else '模型不可用，当前为受控事实提示。'
    if c.get('assessment_kind') == 'retrospective_summary':
        retrospectives = c.get('retrospectives') or []
        actions = c.get('governance_actions') or []
        status_counts = {}
        for item in actions:
            status = str(item.get('governance_status') or 'triage')
            status_counts[status] = status_counts.get(status, 0) + 1
        scope_counts = {}
        for item in retrospectives:
            metadata = item.get('metadata') or {}
            scope = str(metadata.get('scope') or '未标注范围')
            scope_counts[scope] = scope_counts.get(scope, 0) + 1
        closed = status_counts.get('closed', 0)
        accepted = status_counts.get('risk_accepted', 0)
        rejected = status_counts.get('rejected', 0)
        open_count = max(0, len(actions) - closed - accepted - rejected)
        scope_text = '、'.join(f'{key} {value} 份' for key, value in sorted(scope_counts.items())) or '尚无已入库复盘纪要'
        return {'mode':'fallback', 'text':(
            f"阶段概览：当前范围已纳入 {len(retrospectives)} 份复盘纪要（{scope_text}）。\n"
            f"共性主题与待验证根因：纪要已纳入知识库供检索；在未进行原始证据逐条核验前，不能将其中观察直接认定为根因。\n"
            f"治理事项闭环：共纳入 {len(actions)} 项，其中已关闭 {closed} 项、风险已接受 {accepted} 项、不成立 {rejected} 项，仍开放 {open_count} 项。\n"
            "团队、项目集与运维观察：应按所选组织范围对比重复出现的风险信号、依赖阻塞和关闭证据，避免把单一团队事件泛化为组织结论。\n"
            "管理层行动建议：优先推动开放事项完成责任确认、处理、验证和关闭；对跨团队重复主题建立行动负责人、截止日期与复核证据。\n"
            "数据边界：材料仅基于已上传复盘纪要及当前治理状态，不替代项目原始记录、正式审计或根因分析。"
        ), 'warning':policy_notice}
    if c.get('assessment_kind') == 'chart_insight':
        return {'mode':'fallback', 'text':_chart_rule_analysis(c), 'warning':policy_notice}
    if c.get('assessment_kind') == 'stella_research':
        return {'mode':'fallback', 'text':_stella_rule_analysis(c, policy_notice), 'warning':policy_notice}
    if c.get('assessment_kind') == 'stella_report':
        return {'mode':'fallback', 'text':_stella_report_rule_analysis(c, policy_notice), 'warning':policy_notice}
    if c.get('meeting_count') is not None:
        name=c.get('entity_name') or c.get('title','当前会议图表')
        return {'mode':'fallback','text':f"证据摘要：{name} 在 {c.get('period','当前范围')} 已纳入 {c.get('meeting_count')} 条会议治理记录与 {c.get('meeting_hours')} 小时沟通投入。该信息仅用于识别过程证据覆盖、行动项闭环和风险升级的验证重点，不构成 CMMI 等级、成熟度或过程域能力评分。建议优先抽样核查行动项关闭证据、会议类型配置与跨团队风险升级记录。",'warning':policy_notice if disabled else '未配置 LLM_API_KEY，当前为规则解读。'}
    t=float(c.get('throughput') or 0); d=float(c.get('defects') or 0); rank=c.get('rank'); name=c.get('entity_name') or c.get('title','当前图表')
    text=f"现状：{name} 的百人天吞吐量为 {t:.2f}，百人天缺陷率为 {d:.2f}。"
    if rank: text+=f" 当前综合排名为第 {rank}。"
    text+=" 建议先核查完成故事点规模、缺陷关闭状态和团队人员/团队映射变化；指标仅反映结果，不能单独证明根因。"
    return {'mode':'fallback','text':text,'warning':policy_notice if disabled else '未配置 LLM_API_KEY，当前为规则解读。'}


def _chart_value(value):
    if isinstance(value, dict):
        value = value.get('value')
    if isinstance(value, (list, tuple)):
        value = next((item for item in reversed(value) if isinstance(item, (int, float)) or str(item).replace('.', '', 1).isdigit()), None)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _chart_domain_guidance(title):
    normalized = str(title or '').lower()
    if any(word in normalized for word in ('运维', '工单', 'incident', 'devops')):
        return ('待验证进入量、解决量、在途或逾期量的口径与时间窗口是否一致；需区分工单数量与服务影响。', '按优先级复核逾期和在途工单，抽样检查解决记录、责任组分配和重复问题。')
    if any(word in normalized for word in ('发布', 'cab', '变更')):
        return ('待验证发布分类、审批状态和提交团队是否在同一统计周期；紧急变更需与常规变更分开阅读。', '优先复核驳回、待决与紧急发布的原因、审批证据和后续纠正行动。')
    if any(word in normalized for word in ('会议', '沟通', 'cmmi')):
        return ('待验证会议记录完整性、行动项关闭证据和跨团队协作范围；会议数量本身不代表过程质量。', '抽样检查行动项责任、截止时间和关闭证据，并结合质量或风险信号进行复盘。')
    if any(word in normalized for word in ('人员', '容量', '账户', 'fte')):
        return ('待验证人员快照生效日期、团队归属与账户状态是否同步；规模变化不能单独解释交付结果。', '复核转入转出记录、未分配容量和账户停用状态，再结合对应团队的工作量观察。')
    if any(word in normalized for word in ('产出物', '证据', '文档')):
        return ('待验证产出物日期、评审状态和可追溯链接是否完整；累计数量不等同于质量。', '优先抽样核查未评审或低完整度产出物的责任人、评审记录和关联需求。')
    if any(word in normalized for word in ('风险', '项目状态', '健康')):
        return ('待验证风险状态、项目更新时间和责任人闭环是否及时；图表仅反映当前治理台账。', '优先处理高风险或长期未更新事项，明确责任人、截止时间、验证证据和升级路径。')
    return ('待验证各序列的统计口径、时间范围和筛选条件是否一致；单张图不能单独证明根因。', '回到图表涉及的原始记录和当前筛选条件，核查异常值、缺失值与口径变更。')


def _chart_rule_analysis(context):
    """Deterministic, chart-specific answer used when a model is unavailable."""
    title = str(context.get('title') or context.get('subject') or '当前图表')
    categories = list(context.get('categories') or [])
    series = list(context.get('series') or [])
    latest_label = str(categories[-1]) if categories else '当前筛选范围'
    snapshots, comparisons = [], []
    for item in series[:6]:
        values = [_chart_value(value) for value in (item.get('data') or [])]
        values = [value for value in values if value is not None]
        if not values:
            continue
        name = str(item.get('name') or '未命名序列')
        snapshots.append(f"{name}为 {values[-1]:.2f}")
        if len(values) > 1:
            change = values[-1] - values[-2]
            comparisons.append(f"{name}较上一点{'上升' if change > 0 else '下降' if change < 0 else '持平'} {abs(change):.2f}")
    if not snapshots and any(key in context for key in ('throughput', 'defects')):
        snapshots = [f"百人天吞吐量为 {float(context.get('throughput') or 0):.2f}", f"百人天缺陷率为 {float(context.get('defects') or 0):.2f}"]
    hypothesis, action = _chart_domain_guidance(title)
    current = '；'.join(snapshots) if snapshots else '图表未返回可读取的数值序列'
    contrast = '；'.join(comparisons) if comparisons else '图中未提供可直接比较的相邻历史点。'
    return '\n'.join([
        f"现状：{title} 在 {latest_label} 的图表数据为：{current}。",
        f"同周期或历史对比：{contrast}",
        f"可验证假设：{hypothesis}",
        f"建议动作：{action}",
        "数据边界：结论仅基于当前图表已加载的筛选范围、分类轴和序列值，不构成根因判断或个人评价。",
    ])


def _stella_number(value):
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "--"


def _stella_rule_analysis(context, notice):
    """Render the already-collected facts into a useful answer when inference is off.

    This deliberately has no model dependency: the same selected research mode
    always produces a bounded explanation from its API-adapter payload.
    """
    scope = context.get('scope') or {}
    facts = context.get('facts') or []
    labels = '、'.join(context.get('route_trace') or []) or '交付效率、质量与知识检索'
    lines = [f"结论：{notice}", f"事实范围：{scope.get('period_label') or '当前可用周期'}；已组合 {labels}。"]
    delivery = next((fact for fact in facts if fact.get('source') == '统一交付指标 EAV' and fact.get('periods')), None)
    comparison = next((fact for fact in facts if fact.get('teams') is not None), None)
    architects = next((fact for fact in facts if fact.get('architects') is not None), None)
    glossary = next((fact for fact in facts if fact.get('source') == '指标小百科'), None)
    people = next((fact for fact in facts if fact.get('source') == '人员与账户月度快照'), None)
    risks = next((fact for fact in facts if fact.get('source') == '风险与行动透明规则'), None)

    if delivery:
        periods = delivery.get('periods') or []
        latest, earliest = periods[-1], periods[0]
        detail = f"趋势：{latest.get('period_label')} 吞吐量 {_stella_number(latest.get('throughput'))}，缺陷率 {_stella_number(latest.get('defect_rate'))}。"
        if len(periods) > 1:
            detail += f" 对比 {earliest.get('period_label')}，吞吐量 {_stella_number(earliest.get('throughput'))}，缺陷率 {_stella_number(earliest.get('defect_rate'))}。"
        lines.append(detail)
    if comparison:
        teams = comparison.get('teams') or []
        if teams:
            best = teams[0]
            highest_defect = max(teams, key=lambda item: float(item.get('defect_rate') or 0))
            lines.append(f"横向：共比较 {len(teams)} 个团队；吞吐量最高为 {best.get('team')}（{_stella_number(best.get('throughput'))}），缺陷率最高为 {highest_defect.get('team')}（{_stella_number(highest_defect.get('defect_rate'))}）。")
        else:
            lines.append("横向：当前周期没有可比较的团队指标记录。")
    if architects:
        rows = architects.get('architects') or []
        if rows:
            first = rows[0]
            lines.append(f"架构师：当前排名第 1 为 {first.get('architect')}，综合分 {_stella_number(first.get('score'))}，覆盖指标来自 SA 效能 EAV。")
    if glossary:
        definitions = glossary.get('definitions') or []
        summary = '；'.join(f"{item.get('name')}：{item.get('formula')}" for item in definitions[:2])
        standards = '；'.join(f"{item.get('name')} 参考 {item.get('standard')}，系统出处为 {item.get('source')}" for item in definitions[:2])
        lines.append(f"指标小百科：{summary}。")
        lines.append(f"标准与出处：{standards}。")
    if people:
        summary = people.get('summary') or {}
        rows = people.get('people') or []
        lines.append(f"人员：当前快照在岗 {summary.get('active_people') or 0} 人，流入 {summary.get('inflow') or 0} 人，流出 {summary.get('outflow') or 0} 人。")
        if people.get('requested_names'):
            if rows:
                view = '；'.join(f"{row.get('display_name')} / {row.get('role_name')} / {row.get('delivery_team') or '未分配'}" for row in rows[:5])
                lines.append(f"查询结果：{view}。")
            else:
                lines.append("查询结果：所选周期没有该人员的可用快照，请核对姓名或切换周期。")
        else:
            lines.append("可在输入框中补充具体姓名，以查看该人员的角色、团队、项目集与账户覆盖。")
    if risks:
        candidates = risks.get('candidates') or []
        lines.append(f"治理信号：当前规则识别 {len(candidates)} 项候选事项，候选事项需由责任人确认后进入治理状态。")
    lines.append("下一步核查：核验完成状态、故事点口径、团队归属与时间周期是否一致；以上是组织观察，不构成个人绩效或正式 CMMI 定级。")
    return '\n'.join(lines)


def _stella_report_rule_analysis(context, notice):
    """A reproducible report from the same bounded facts used by model mode."""
    scope = context.get('scope') or {}
    facts = context.get('facts') or []
    sections = context.get('report_sections') or []
    period = scope.get('period_label') or '当前可用周期'
    delivery = next((item for item in facts if item.get('source') == '统一交付指标 EAV' and item.get('periods')), None)
    comparison = next((item for item in facts if item.get('teams') is not None), None)
    meetings = next((item for item in facts if item.get('source') == '会议治理 EAV'), None)
    deliverables = next((item for item in facts if item.get('source') == '产出物证据台账'), None)
    risks = next((item for item in facts if item.get('source') == '风险与行动透明规则'), None)
    lines = [f"报告范围：本报告覆盖 {period}，评价对象为 {scope.get('team') or scope.get('project') or scope.get('architect') or '组织'}；编制依据为当前任务已接入的受控事实。"]
    for section in sections:
        if section == '执行摘要':
            lines.append(f"执行摘要：本报告采用规则化正式编制，纳入 {'、'.join(context.get('route_trace') or []) or '受控数据源'}。{notice} 当前结论用于管理复核与治理行动编排。")
        elif section in {'交付与质量', '年度交付质量与趋势'}:
            if delivery:
                latest = delivery['periods'][-1]
                lines.append(f"{section}：{latest.get('period_label')} 完成交付 {latest.get('delivery_count') or 0} 项、完成故事点 {latest.get('story_points') or 0}、吞吐量 {_stella_number(latest.get('throughput'))}、缺陷率 {_stella_number(latest.get('defect_rate'))}。")
            else: lines.append(f"{section}：当前范围没有可用交付趋势记录，需补齐 Jira 完成状态、Resolved 与 Story Point。")
        elif section in {'项目状态与关键风险', '风险、行动和复盘闭环'}:
            count = len((risks or {}).get('candidates') or [])
            lines.append(f"{section}：规则识别 {count} 项治理候选；候选项须由责任人确认后，才能进入正式风险或行动闭环。")
        elif section in {'沟通、产出物与过程观察', '协作与过程治理'}:
            metric_count = len((meetings or {}).get('metrics') or {})
            artifact_count = ((deliverables or {}).get('summary') or {}).get('artifact_count')
            lines.append(f"{section}：会议治理已返回 {metric_count} 项量化观察；组织级产出物当前基线为 {artifact_count if artifact_count is not None else '未提供'} 项。会议与产出物仅为过程证据，不构成 CMMI 定级。")
        elif section in {'运行与发布影响', '组织能力与 SA/团队观察'}:
            team_count = len((comparison or {}).get('teams') or [])
            lines.append(f"{section}：当前周期可横向比较 {team_count} 个团队。需要将运行、发布、人员与交付事实对齐后，再判断是否存在跨域影响。")
        elif section in {'下月治理行动', '下一年度治理重点'}:
            lines.append(f"{section}：建议先核验异常指标对应的原始事项、责任人和截止时间；对跨团队重复信号建立可追溯行动、验证证据与复盘日期。")
        elif section == 'AI 治理与 Token 产出观察':
            lines.append("AI 治理与 Token 产出观察：本次任务的模型调用与 Token 消耗写入管理后台；算法模式不产生推理 Token。应将 Token 与确认后的治理产出、响应时效共同观察。")
        elif section != '数据边界':
            lines.append(f"{section}：当前受控事实已纳入报告，需结合来源记录完成管理层复核。")
    lines.append("数据边界：结论仅来自当前任务的受控事实适配器与已检索知识；周期、口径或来源不同的数据不可直接推导因果，不替代审计、根因分析或个人评价。")
    return '\n'.join(lines)
