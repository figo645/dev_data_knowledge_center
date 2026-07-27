"""BDD-style protocol tests for LLM latency behavior. See features/llm_latency.feature."""
import json
import sys
from io import BytesIO
from pathlib import Path
import pytest
from werkzeug.datastructures import FileStorage
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import llm_insights as insights
import app as web_app

@pytest.fixture(autouse=True)
def model_policy_defaults_to_enabled():
    """Protocol tests opt into model mode unless a scenario disables it."""
    insights.set_capability_provider(lambda: True)
    yield
    insights.set_capability_provider(web_app.ai_capability_enabled)

class FakeResponse:
    def __init__(self): self.payload = {"choices": [{"message": {"content": "ok"}}]}
    def read(self): return json.dumps(self.payload).encode()
    def __enter__(self): return self
    def __exit__(self, *args): return False

class FakeStreamResponse:
    def __init__(self):
        self.lines = [
            'data: {"choices":[{"delta":{"content":"现状："}}]}\n\n'.encode(),
            'data: {"choices":[{"delta":{"content":"指标稳定"}}]}\n\n'.encode(),
            b'data: [DONE]\n\n',
        ]
    def __iter__(self): return iter(self.lines)
    def __enter__(self): return self
    def __exit__(self, *args): return False

def test_given_gemma_when_request_is_built_then_it_waits_for_full_non_streaming_response(monkeypatch):
    captured = {}
    monkeypatch.setattr(insights, "_config", lambda: {"api_key":"test", "base_url":"http://model/api", "model":"gemma4:31b-it-q8_0", "timeout_seconds":0})
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)
    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data)
        captured["timeout"] = timeout
        return FakeResponse()
    monkeypatch.setattr(insights, "urlopen", fake_urlopen)
    result = insights.analyze({"title":"月度趋势", "throughput":20, "defects":1})
    assert result["mode"] == "llm"
    assert captured["body"]["stream"] is False
    assert captured["body"]["max_tokens"] == 320
    assert captured["body"]["temperature"] == 0.1
    assert "指标 JSON：" in captured["body"]["messages"][1]["content"]
    assert captured["timeout"] is None

def test_given_zero_timeout_when_waiting_then_no_client_timeout_is_applied(monkeypatch):
    captured = {}
    monkeypatch.setattr(insights, "_config", lambda: {"api_key":"test", "base_url":"http://model/api", "model":"gemma4:31b-it-q8_0", "timeout_seconds":0})
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)
    def fake_urlopen(request, timeout): captured["timeout"] = timeout; return FakeResponse()
    monkeypatch.setattr(insights, "urlopen", fake_urlopen)
    insights.analyze({"title":"延迟验证"})
    assert captured["timeout"] is None

def test_given_any_chart_when_gemma_is_slow_then_shared_ui_api_has_no_abort_and_shows_elapsed_time():
    source = (Path(__file__).resolve().parents[1] / "static" / "ai_insights.js").read_text()
    assert "const AI_ANALYSIS_STREAM_API = '/api/ai/analyze/stream'" in source
    assert "AbortController" not in source
    assert "window.setInterval" in source
    assert "已等待 ${elapsedSeconds} 秒" in source
    assert "response.body.getReader()" in source
    assert "Gemma" not in source
    assert "message.data.model" in source


def test_given_model_capability_state_when_an_insight_dialog_opens_then_its_generation_step_matches_the_actual_execution_mode():
    source = (Path(__file__).resolve().parents[1] / "static" / "ai_insights.js").read_text()
    assert "setModelStepLabel(dialog, modelEnabled)" in source
    assert "'请求所选模型生成结论'" in source
    assert "'通过算法生成结论'" in source
    assert "已通过算法与受控事实生成结论" in source
    assert "算法与检索 未返回结果" not in source


def test_given_an_echarts_page_without_a_hand_authored_button_when_loaded_then_the_shared_insight_button_is_added_once():
    source = (Path(__file__).resolve().parents[1] / "static" / "ai_insights.js").read_text()
    theme = (Path(__file__).resolve().parents[1] / "static" / "theme.js").read_text()
    assert "function enablePageChartInsights()" in source
    assert "document.querySelectorAll('[id$=\"-chart\"], #chart')" in source
    assert "wrap.querySelector('.chart-action')" in source
    assert "window.enablePageChartInsights = enablePageChartInsights" in source
    assert 'script[src*="ai_insights.js"]' in theme


def test_given_a_hand_authored_chart_button_when_clicked_then_its_live_echarts_series_are_merged_into_the_analysis_context():
    source = (Path(__file__).resolve().parents[1] / "static" / "ai_insights.js").read_text()
    assert "const chartContext = element ? chartContextFromElement(element) : {};" in source
    assert "series:chartContext.series || supplied.series || []" in source
    assert "categories:chartContext.categories || supplied.categories || []" in source


def test_given_an_ops_chart_when_algorithmic_analysis_is_used_then_the_fixed_template_uses_only_ops_series_not_delivery_metrics():
    result = insights._fallback({
        'assessment_kind': 'chart_insight', 'title': '运维工单运行态势',
        'categories': ['2026-03', '2026-04'],
        'series': [
            {'name':'工单量', 'data':[18, 24]},
            {'name':'已解决量', 'data':[14, 19]},
            {'name':'逾期率', 'data':[0.12, 0.18]},
        ],
    }, disabled=True)
    text = result['text']
    assert all(label in text for label in ['现状：', '同周期或历史对比：', '可验证假设：', '建议动作：', '数据边界：'])
    assert '工单量为 24.00' in text and '逾期率为 0.18' in text
    assert '百人天吞吐量' not in text and '百人天缺陷率' not in text
    assert '逾期和在途工单' in text


def test_given_any_chart_when_a_model_is_available_then_the_prompt_requires_the_same_fixed_chart_template():
    prompt = insights._prompt({'assessment_kind':'chart_insight', 'title':'发布治理', 'series':[]})
    assert '现状；同周期或历史对比；可验证假设；建议动作；数据边界' in prompt
    assert '不得将交付吞吐量、缺陷率或其他不在图中的指标套入结论' in prompt

def test_given_model_fallback_when_chart_api_returns_then_response_has_a_stable_contract(monkeypatch):
    monkeypatch.setattr(web_app, "analyze", lambda context: {
        "mode": "fallback", "text": "规则解读", "request_id": "llm_contract123", "warning": "model unavailable",
    })
    client = web_app.app.test_client()
    response = client.post("/api/ai/analyze", json={"context": {"subject": "月度趋势", "period": "2026-04", "throughput": 12, "defects": 1}})
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "fallback"
    assert body["provider"] == "algorithmic"
    assert body["request_id"] == "llm_contract123"
    assert body["analysis"]

def test_given_global_ai_policy_is_disabled_when_any_analysis_is_requested_then_no_model_http_request_is_made(monkeypatch):
    calls = []
    monkeypatch.setattr(insights, "_config", lambda: {"api_key":"test", "base_url":"http://model/api", "model":"gemma4:31b-it-q8_0", "timeout_seconds":0})
    monkeypatch.setattr(insights, "_capability_provider", lambda: False)
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "urlopen", lambda *_args, **_kwargs: pytest.fail("disabled policy must not call a model"))

    result = insights.analyze({"title":"月度趋势", "throughput":20, "defects":1})
    events = list(insights.analyze_stream({"title":"月度趋势", "throughput":20, "defects":1}))

    assert result["mode"] == "fallback"
    assert result["warning"] == insights.ALGORITHMIC_NOTICE
    assert [item["event"] for item in events] == ["meta", "complete"]
    assert events[-1]["data"]["provider"] == "algorithmic"
    assert calls and all(item[0][1] == "algorithmic" for item in calls)

def test_given_admin_disables_ai_when_chart_and_stella_are_called_then_the_policy_is_persisted_and_adapter_is_gated(monkeypatch):
    statements = []
    def fake_query(sql):
        statements.append(sql)
        if "SELECT setting_value" in sql:
            return [{"setting_value": '{"enabled": false}'}]
        return []
    monkeypatch.setattr(web_app, "query", fake_query)
    insights.set_capability_provider(web_app.ai_capability_enabled)
    monkeypatch.setattr(insights, "urlopen", lambda *_args, **_kwargs: pytest.fail("persisted disabled policy must not call a model"))
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)

    client = web_app.app.test_client()
    saved = client.post('/api/admin/ai-capability', json={"enabled": False})
    chart = client.post('/api/ai/analyze', json={"context": {"subject":"月度趋势", "throughput":12, "defects":1}})

    assert saved.status_code == 200 and saved.get_json()["enabled"] is False
    assert any("ai_capability_mode" in statement for statement in statements)
    assert chart.status_code == 200
    assert chart.get_json()["provider"] == "algorithmic"
    assert chart.get_json()["warning"] == insights.ALGORITHMIC_NOTICE

def test_given_admin_model_panel_when_rendered_then_it_exposes_one_global_persisted_ai_policy_switch():
    page = (Path(__file__).resolve().parents[1] / 'templates' / 'ai_admin.html').read_text()
    source = (Path(__file__).resolve().parents[1] / 'static' / 'ai_admin.js').read_text()
    schema = (Path(__file__).resolve().parents[1] / 'schema.sql').read_text()
    backend = (Path(__file__).resolve().parents[1] / 'app.py').read_text()

    assert 'id="ai-capability-toggle"' in page
    assert 'role="switch"' in page
    assert '/api/admin/ai-capability' in source
    assert "AI_CAPABILITY_SETTING = 'ai_capability_mode'" in backend
    assert "VALUES ('ai_capability_mode', '{\"enabled\": true}'::jsonb)" in schema

def test_given_model_success_when_chart_api_returns_then_response_has_a_stable_contract(monkeypatch):
    monkeypatch.setattr(web_app, "analyze", lambda context: {
        "mode": "llm", "text": "模型解读", "request_id": "llm_success123",
    })
    client = web_app.app.test_client()
    response = client.post("/api/ai/analyze", json={"context": {"subject": "月度趋势"}})
    body = response.get_json()
    assert response.status_code == 200
    assert body == {"status": "completed", "analysis": "模型解读", "provider": "open_webui", "request_id": "llm_success123"}

def test_given_long_inference_when_flask_starts_then_debug_reloader_is_disabled():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text()
    assert "debug=False, threaded=True" in source

def test_given_gemma_stream_when_request_is_built_then_content_is_yielded_before_completion(monkeypatch):
    captured = {}
    monkeypatch.setattr(insights, "_config", lambda: {"api_key":"test", "base_url":"http://model/api", "model":"gemma4:31b-it-q8_0", "timeout_seconds":0})
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)
    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data)
        captured["timeout"] = timeout
        return FakeStreamResponse()
    monkeypatch.setattr(insights, "urlopen", fake_urlopen)
    events = list(insights.analyze_stream({"title":"月度趋势"}))
    assert captured["body"]["stream"] is True
    assert captured["timeout"] is None
    assert [event["event"] for event in events] == ["meta", "delta", "delta", "complete"]
    assert "".join(event["data"].get("text", "") for event in events) == "现状：指标稳定"
    assert events[-1]["data"]["status"] == "completed"


def test_given_local_ollama_without_an_api_key_when_streaming_then_qwen3_is_called_over_the_openai_compatible_endpoint(monkeypatch):
    captured = {}
    monkeypatch.setattr(insights, "_config", lambda: {"api_key":"", "base_url":"http://127.0.0.1:11434/v1", "model":"qwen3:4b", "timeout_seconds":0})
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)
    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data)
        return FakeStreamResponse()
    monkeypatch.setattr(insights, "urlopen", fake_urlopen)

    events = list(insights.analyze_stream({"title":"本地模型验证"}))

    assert "qwen3:4b" in insights.SUPPORTED_MODELS
    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert captured["body"]["model"] == "qwen3:4b"
    assert captured["body"]["max_tokens"] == 2048
    assert [message["role"] for message in captured["body"]["messages"]] == ["system", "user"]
    assert not any(key.lower() == "authorization" for key in captured["headers"])
    assert events[-1]["data"]["status"] == "completed"


def test_given_qwen3_thinking_only_stream_when_no_final_content_exists_then_the_fallback_explains_the_model_constraint(monkeypatch):
    class ReasoningOnlyResponse:
        def __iter__(self):
            return iter([b'data: {"choices":[{"delta":{"reasoning":"internal"}}]}\n\n', b'data: [DONE]\n\n'])
        def __enter__(self): return self
        def __exit__(self, *args): return False
    monkeypatch.setattr(insights, "_config", lambda: {"api_key":"", "base_url":"http://127.0.0.1:11434/v1", "model":"qwen3:4b", "timeout_seconds":0})
    monkeypatch.setattr(insights, "log_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "log_workflow", lambda *args, **kwargs: None)
    monkeypatch.setattr(insights, "urlopen", lambda request, timeout: ReasoningOnlyResponse())

    events = list(insights.analyze_stream({"title":"Thinking 模型边界"}))

    assert events[-1]["data"]["status"] == "fallback"
    assert "Thinking 权重" in events[-1]["data"]["warning"]
    assert "未返回结果" not in events[-1]["data"]["warning"]


def test_given_qwen3_thinking_model_when_a_chart_requests_its_normal_budget_then_the_adapter_reserves_enough_tokens_for_final_content():
    local = {"api_key":"", "base_url":"http://127.0.0.1:11434/v1", "model":"qwen3:4b"}
    remote = {"api_key":"key", "base_url":"http://model/api", "model":"gemma4:31b-it-q8_0"}

    assert insights._max_output_tokens({"max_tokens":320}, local) == 2048
    assert insights._max_output_tokens({"max_tokens":320}, remote) == 320

def test_given_chart_stream_api_when_model_yields_events_then_sse_contract_is_stable(monkeypatch):
    monkeypatch.setattr(web_app, "analyze_stream", lambda context: iter([
        {"event":"meta", "data":{"request_id":"llm_stream123", "status":"started"}},
        {"event":"delta", "data":{"text":"现状："}},
        {"event":"complete", "data":{"status":"completed", "analysis":"现状：", "request_id":"llm_stream123"}},
    ]))
    response = web_app.app.test_client().post("/api/ai/analyze/stream", json={"context":{"subject":"月度趋势"}})
    body = response.get_data(as_text=True)
    assert response.mimetype == "text/event-stream"
    assert "event: meta" in body
    assert "event: delta" in body
    assert "event: complete" in body
    assert "llm_stream123" in body

def test_given_cmmi_snapshot_when_meeting_page_loads_then_no_model_call_is_made(monkeypatch):
    monkeypatch.setattr(web_app, "query", lambda sql: [])
    monkeypatch.setattr(web_app, "analyze", lambda context: (_ for _ in ()).throw(AssertionError("read must not call model")))
    response = web_app.app.test_client().get('/api/meetings/cmmi-assessment?grain=month&dimension=team&period=2026-04-01')
    assert response.status_code == 200
    assert response.get_json() == {'snapshot': None}

def test_given_no_cmmi_snapshot_when_context_preview_is_requested_then_pa_evidence_is_available_without_model(monkeypatch):
    monkeypatch.setattr(web_app, 'meeting_cmmi_context', lambda grain, dimension, period: {'evaluation_level':'team','process_domains':[{'code':'PLAN','name':'策划'}]})
    monkeypatch.setattr(web_app, 'analyze', lambda context: (_ for _ in ()).throw(AssertionError('preview must not call model')))
    response = web_app.app.test_client().get('/api/meetings/cmmi-assessment/context?grain=month&dimension=team&period=2026-04-01')
    assert response.status_code == 200
    assert response.get_json()['context']['process_domains'][0]['code'] == 'PLAN'

def test_given_cmmi_refresh_when_submitted_then_it_returns_a_queue_job_without_waiting_for_model(monkeypatch):
    monkeypatch.setattr(web_app, "enqueue_cmmi_job", lambda grain, dimension, period: 'cmmi_queue123')
    monkeypatch.setattr(web_app, "analyze", lambda context: (_ for _ in ()).throw(AssertionError('request must not wait for model')))
    response = web_app.app.test_client().post('/api/meetings/cmmi-assessment/refresh', json={'grain':'month','dimension':'team','period':'2026-04-01'})
    body = response.get_json()
    assert response.status_code == 202
    assert body == {'job_id':'cmmi_queue123', 'status':'queued', 'message':'已加入 CMMI 评估队列。'}

def test_given_cmmi_job_when_frontend_polls_then_current_phase_is_returned(monkeypatch):
    monkeypatch.setattr(web_app, 'query', lambda sql: [{'job_id':'cmmi_queue123','status':'running','phase':'model_reasoning','message':'默认模型正在评估。','request_id':'','error_message':'','created_at':'now','started_at':'now','completed_at':''}])
    response = web_app.app.test_client().get('/api/meetings/cmmi-assessment/jobs/cmmi_queue123')
    assert response.status_code == 200
    assert response.get_json()['job']['phase'] == 'model_reasoning'

def test_given_cmmi_module_when_opened_then_it_has_a_dedicated_route_and_no_meeting_page_duplicate():
    client = web_app.app.test_client()
    page = client.get('/cmmi-assessment')
    meetings = client.get('/meetings')
    assert page.status_code == 200
    assert 'AI 与 CMMI 3.0 专家联合初筛' in page.get_data(as_text=True)
    assert '进入 PA 初筛队列' in page.get_data(as_text=True)
    assert '进入 PA 初筛队列' not in meetings.get_data(as_text=True)

def test_given_chart_or_ai_context_when_rendered_then_story_point_unit_is_not_injected():
    static_dir = Path(__file__).resolve().parents[1] / "static"
    rendered_sources = [
        (static_dir / "dashboard.js").read_text(),
        (static_dir / "comparison.js").read_text(),
        (static_dir / "sa_rankings.js").read_text(),
        (static_dir / "ai_insights.js").read_text(),
    ]
    assert all("/ 100 SP" not in source for source in rendered_sources)

def test_given_dashboard_governance_when_assets_are_undated_then_only_latest_month_has_the_current_baseline(monkeypatch):
    monkeypatch.setattr(web_app, 'selection', lambda: ('month', 'all', '全部', []))
    def fake_query(sql):
        if 'FROM metric_eav' in sql: return [
            {'period_start':'2026-03-01', 'period_label':'2026-03', 'throughput':'12', 'defects':'1'},
            {'period_start':'2026-04-01', 'period_label':'2026-04', 'throughput':'15', 'defects':'0.8'},
        ]
        if 'FROM meeting_metric_eav' in sql: return [
            {'period_start':'2026-03-01', 'meeting_count':'7'},
            {'period_start':'2026-04-01', 'meeting_count':'9'},
        ]
        if 'source_date_known=true' in sql: return [{'period_start':'2026-04-01', 'asset_count':'2'}]
        if 'source_date_known=false' in sql: return [{'asset_count':'40'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    payload = web_app.app.test_client().get('/api/dashboard-governance').get_json()
    assert [row['meeting_count'] for row in payload['periods']] == ['7', '9']
    assert [row['dated_asset_cumulative'] for row in payload['periods']] == [0, 2]
    assert [row['current_asset_baseline'] for row in payload['periods']] == [None, 40]
    assert '无历史日期' in payload['asset_note']

def test_given_delivery_dashboard_when_rendered_then_governance_chart_has_assets_meetings_and_ai_entry():
    root = Path(__file__).resolve().parents[1]
    page = (root / 'templates' / 'dashboard.html').read_text()
    source = (root / 'static' / 'dashboard.js').read_text()
    assert 'id="governance-chart"' in page
    assert 'id="ai-governance"' in page
    assert '/api/dashboard-governance?' in source
    assert "'会议数量'" in source
    assert "'带日期产出物累计'" in source
    assert "'当前产出物基线'" in source

def test_given_knowledge_graph_when_opened_then_it_exposes_all_ingestion_modes_and_cmmi_route(monkeypatch):
    page = web_app.app.test_client().get('/knowledge-graph')
    body = page.get_data(as_text=True)
    assert page.status_code == 200
    source = (Path(__file__).resolve().parents[1] / 'static' / 'knowledge_graph.js').read_text()
    assert '/api/knowledge-graph/sync' in source
    assert '直接写作' in body and '网页知识' in body and '文件知识' in body and '口述知识' in body
    assert 'SpeechRecognition' in source

def test_given_system_knowledge_rows_when_synced_then_cmmi_retrieval_has_traceable_sources(monkeypatch):
    captured = {}
    monkeypatch.setattr(web_app, 'query', lambda sql: [] if 'SELECT artifact_name' in sql or 'FROM meeting_records' in sql or 'FROM metric_eav' in sql else captured.setdefault('sql', sql) and [])
    monkeypatch.setattr(web_app, 'save_knowledge_documents', lambda documents, replace_sources: captured.update({'documents':documents, 'sources':replace_sources}) or len(documents))
    assert web_app.sync_system_knowledge() == 6
    assert captured['sources'] == ('cmmi3_professional','knowledge_asset','communication','delivery_efficiency')
    assert all(item['source_type'] == 'cmmi3_professional' for item in captured['documents'])

def test_given_cmmi_knowledge_and_meeting_knowledge_when_retrieved_then_professional_framework_is_prioritized(monkeypatch):
    rows = [
        {'knowledge_id':'meeting','source_type':'communication','title':'会议','content':'','source_ref':'','metadata':'{}','vector_json':'{"沟通": 8}'},
        {'knowledge_id':'cmmi','source_type':'cmmi3_professional','title':'CMMI','content':'','source_ref':'','metadata':'{}','vector_json':'{"沟通": 1, "过程": 2}'},
    ]
    monkeypatch.setattr(web_app, 'query', lambda sql: rows)
    result = web_app.retrieve_knowledge('沟通 过程', limit=2)
    assert result[0]['source_type'] == 'cmmi3_professional'
    assert {item['source_type'] for item in result} == {'cmmi3_professional','communication'}

def test_given_admin_selects_qwen_when_model_is_saved_then_connection_configuration_is_preserved(monkeypatch, tmp_path):
    config_path = tmp_path / 'llm_config.json'
    config_path.write_text(json.dumps({'base_url':'http://model/api', 'api_key':'secret', 'model':'gemma4:31b-it-q8_0'}))
    monkeypatch.setenv('LLM_CONFIG_PATH', str(config_path))
    monkeypatch.delenv('LLM_MODEL', raising=False)
    settings = insights.update_model('qwen3.5:35b')
    saved = json.loads(config_path.read_text())
    assert saved == {'base_url':'http://model/api', 'api_key':'secret', 'model':'qwen3.5:35b'}
    assert settings['model'] == 'qwen3.5:35b'
    assert settings['base_url'] == 'http://model/api'
    assert 'api_key' not in settings

def test_given_admin_model_config_when_read_then_api_never_returns_api_key(monkeypatch):
    monkeypatch.setattr(web_app, 'model_settings', lambda: {'model':'qwen3.5:35b', 'base_url':'http://model/api', 'available_models':['qwen3.5:35b'], 'managed_by_environment':False})
    response = web_app.app.test_client().get('/api/admin/model-config')
    assert response.status_code == 200
    assert response.get_json()['model'] == 'qwen3.5:35b'
    assert 'api_key' not in response.get_json()

def test_given_an_organization_target_when_pa_gap_map_is_built_then_the_target_requirements_are_counted_without_assigning_a_rating():
    domains = [{'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能度量'}]
    summary = {'meeting_count':'4', 'action_item_count':'3', 'average_quality_score':'4.2', 'average_risk_score':'2.0'}
    evidence = {'communication_evidence_available':True, 'deliverable_evidence_available':False,
                'communication':{'closed_actions':'2'}, 'deliverables':{'reviewed_artifacts':'0'}}
    result = web_app.cmmi_target_gap_map(domains, 4, summary, evidence, [{'entity_name':'全部'}], [])
    pa = result[0]
    assert pa['target_level'] == 4
    assert pa['required_count'] == 5
    assert pa['covered_count'] == 5
    assert pa['coverage_percent'] == 100
    assert all(item['tier'] in {3, 4} for item in pa['requirements'])
    assert 'rating' not in pa

def test_given_admin_sets_a_target_level_when_saved_then_it_uses_a_stable_setting_contract(monkeypatch):
    calls = []
    monkeypatch.setattr(web_app, 'query', lambda sql: calls.append(sql) or [])
    response = web_app.app.test_client().post('/api/admin/cmmi-target', json={'target_level': 5})
    assert response.status_code == 200
    assert response.get_json()['target_level'] == 5
    assert any("cmmi_target_maturity_level" in sql and 'ON CONFLICT' in sql for sql in calls)

def test_given_target_gap_ui_when_rendered_then_coverage_is_not_presented_as_a_cmmi_rating():
    source = (Path(__file__).resolve().parents[1] / 'static' / 'cmmi_assessment.js').read_text()
    admin = (Path(__file__).resolve().parents[1] / 'templates' / 'ai_admin.html').read_text()
    assert 'PA 要求覆盖矩阵' in source
    assert 'domain.covered_count' in source and 'domain.required_count' in source
    assert 'id="cmmi-target-level"' in admin
    assert '正式 CMMI 定级' in admin

def test_given_meeting_dashboard_when_rendered_then_each_chart_has_shared_ai_insight_entry():
    root = Path(__file__).resolve().parents[1]
    template = (root / 'templates' / 'meetings.html').read_text()
    source = (root / 'static' / 'meetings.js').read_text()
    for button_id in ('ai-meeting-trend', 'ai-meeting-entities', 'ai-meeting-types'):
        assert button_id in template
        assert f"#{button_id}" in source
    assert 'ai_insights.js' in template
    assert 'meeting_type_breakdown' in source

def evidence_csv(evidence_type, values):
    headers = web_app.EVIDENCE_COLUMNS[evidence_type]
    return FileStorage(stream=BytesIO((','.join(headers) + '\n' + ','.join(values) + '\n').encode()), filename=f'{evidence_type}.csv')

def test_given_communication_template_when_requested_then_a_downloadable_xlsx_is_returned():
    response = web_app.app.test_client().get('/api/cmmi/templates/communication')
    assert response.status_code == 200
    assert response.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert response.data[:2] == b'PK'

def test_given_valid_communication_evidence_when_parsed_then_required_scope_and_date_are_preserved():
    file = evidence_csv('communication', ['2026-04-15','组织','团队A','项目A','架构师A','架构评审','产品','接口','已决策','已完成','中','https://example.com'])
    rows, filename, columns = web_app.evidence_rows_from_upload('communication', file)
    assert filename == 'communication.csv'
    assert columns == web_app.EVIDENCE_COLUMNS['communication']
    assert rows[0]['日期'].isoformat() == '2026-04-15'
    assert rows[0]['交付团队'] == '团队A'

def test_given_evidence_missing_required_columns_when_parsed_then_upload_is_rejected():
    file = FileStorage(stream=BytesIO('日期,交付团队\n2026-04-15,团队A\n'.encode()), filename='broken.csv')
    with pytest.raises(ValueError, match='缺少必填列'):
        web_app.evidence_rows_from_upload('deliverable', file)

def test_given_deliverable_evidence_when_uploaded_then_persistence_contract_returns_row_count(monkeypatch):
    monkeypatch.setattr(web_app, 'persist_evidence', lambda kind, rows, filename, columns: 'evidence_test123')
    data = {'file': (BytesIO((',' .join(web_app.EVIDENCE_COLUMNS['deliverable']) + '\n2026-04-18,组织,团队A,项目A,架构师A,设计,方案,v1,张三,已评审,4.5,4,https://example.com\n').encode()), 'deliverable.csv')}
    response = web_app.app.test_client().post('/api/cmmi/evidence/deliverable', data=data, content_type='multipart/form-data')
    assert response.status_code == 200
    assert response.get_json()['upload_id'] == 'evidence_test123'
    assert response.get_json()['row_count'] == 1

def test_given_no_deliverable_evidence_when_cmmi_context_is_built_then_communication_and_efficiency_remain_usable(monkeypatch):
    def fake_query(sql):
        if 'cmmi_communication_evidence' in sql: return [{'evidence_count':'2','team_coverage':'1','project_coverage':'1','architect_coverage':'1','closed_actions':'1'}]
        if 'cmmi_deliverable_evidence' in sql: return [{'evidence_count':'0','team_coverage':'0','project_coverage':'0','architect_coverage':'0','average_completeness_score':'','average_traceability_score':'','reviewed_artifacts':'0'}]
        if 'FROM metric_eav' in sql: return [{'dimension_type':'all','entity_name':'全部','throughput':'15','defect_rate':'1'}]
        if 'FROM sa_metric_eav' in sql: return [{'entity_name':'架构师A','throughput':'15','defect_rate':'1','efficiency_rank':'1'}]
        if 'meeting_metric_eav' in sql: return [{}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    context = web_app.meeting_cmmi_context('month', 'team', '2026-04-01')
    assert context['communication_evidence_available'] is True
    assert context['deliverable_evidence_available'] is False
    assert context['efficiency_data'][0]['throughput'] == '15'

def test_given_team_scope_when_cmmi_context_is_built_then_organization_assets_are_excluded_from_team_scoring(monkeypatch):
    def fake_query(sql):
        if 'cmmi_communication_evidence' in sql: return [{'evidence_count':'0', 'team_coverage':'0', 'project_coverage':'0', 'architect_coverage':'0', 'closed_actions':'0'}]
        if 'cmmi_deliverable_evidence' in sql: return [{'evidence_count':'40', 'current_real_baseline_count':'40', 'dated_evidence_count':'0', 'team_coverage':'0', 'project_coverage':'0', 'architect_coverage':'0', 'average_completeness_score':'4.4', 'average_traceability_score':'4.2', 'reviewed_artifacts':'35'}]
        if 'meeting_metric_eav' in sql: return [{'meeting_count':'4'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    context = web_app.meeting_cmmi_context('month', 'team', '2026-04-01')
    assert context['communication_management_available'] is True
    assert context['deliverable_evidence_available'] is False
    assert context['evidence']['deliverables']['included'] is False

def test_given_evidence_modules_when_rendered_then_uploads_are_separated_from_cmmi_assessment():
    root = Path(__file__).resolve().parents[1]
    cmmi_page = (root / 'templates' / 'cmmi_assessment.html').read_text()
    communication_page = (root / 'templates' / 'meetings.html').read_text()
    knowledge_page = (root / 'templates' / 'knowledge_assets.html').read_text()
    source = (root / 'static' / 'cmmi_assessment.js').read_text()
    assert 'data-evidence-type="communication"' in communication_page
    assert '/api/cmmi/templates/communication' in communication_page
    assert 'data-evidence-type="deliverable"' in knowledge_page
    assert '/api/cmmi/templates/deliverable' in knowledge_page
    assert 'data-evidence-type=' not in cmmi_page
    assert '沟通管理' in cmmi_page and '产出物' in cmmi_page
    assert 'uploadEvidence(type' not in source
    assert 'loadInputStatus' in source
    assert 'renderGovernanceVisual(source, snapshot.assessment' in source
    assert '组织级 PA 要求覆盖矩阵' in source
    assert '团队过程协同成熟度观察' in source

def test_given_knowledge_assets_route_when_opened_then_it_exposes_organization_only_upload_boundary():
    response = web_app.app.test_client().get('/knowledge-assets')
    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'data-evidence-type="deliverable"' in page
    assert '仅用于组织级 CMMI 评价' in page
    assert '/api/cmmi/templates/deliverable' in page

def test_given_knowledge_asset_api_when_query_returns_baseline_then_summary_and_assets_are_exposed(monkeypatch):
    def fake_query(sql):
        if 'FROM cmmi_deliverable_evidence' in sql and 'asset_count' in sql:
            return [{'asset_count':'40', 'average_completeness_score':'4.2', 'average_traceability_score':'4.1', 'reviewed_count':'31', 'current_baseline_count':'40'}]
        if 'FROM cmmi_deliverable_evidence' in sql:
            return [{'artifact_name':'架构方案', 'artifact_type':'设计', 'project':'平台', 'owner_name':'张三', 'version':'v1', 'review_status':'已评审', 'completeness_score':'4.5', 'traceability_score':'4.2', 'source_date_known':'f', 'temporal_note':'无日期', 'evidence_link':'https://example.com'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    payload = web_app.app.test_client().get('/api/knowledge-assets').get_json()
    assert payload['summary']['current_baseline_count'] == '40'
    assert payload['assets'][0]['source_date_known'] == 'f'
    source = (Path(__file__).resolve().parents[1] / 'static' / 'knowledge_assets.js').read_text()
    assert "asset.source_date_known === 'f'" not in source
    assert "asset.source_date_known === 't'" in source

def test_given_team_and_organization_cmmi_when_prompted_then_process_domains_and_evidence_boundaries_differ():
    team_prompt = insights._prompt({'assessment_kind':'meeting_cmmi', 'evaluation_level':'team'})
    organization_prompt = insights._prompt({'assessment_kind':'meeting_cmmi', 'evaluation_level':'organization'})
    assert '不得用于团队成熟度评分' in team_prompt
    assert 'MPA 过程资产管理' in organization_prompt
    assert 'GOV 治理' in organization_prompt

def test_given_organization_scope_when_cmmi_refresh_is_submitted_then_it_uses_a_distinct_queue_dimension(monkeypatch):
    captured = {}
    monkeypatch.setattr(web_app, 'enqueue_cmmi_job', lambda grain, dimension, period: captured.update({'grain':grain, 'dimension':dimension, 'period':period}) or 'cmmi_org123')
    response = web_app.app.test_client().post('/api/meetings/cmmi-assessment/refresh', json={'grain':'month','dimension':'organization','period':'2026-04-01'})
    assert response.status_code == 202
    assert captured == {'grain':'month', 'dimension':'organization', 'period':'2026-04-01'}

def test_given_monthly_pa_refresh_when_requested_then_the_entire_monthly_range_is_queued(monkeypatch):
    monkeypatch.setattr(web_app, 'enqueue_cmmi_batch', lambda grain, dimension: ('cmmi_batch123', 28))
    response = web_app.app.test_client().post('/api/meetings/cmmi-assessment/refresh', json={'grain':'month','dimension':'team','period':'2026-04-01','refresh_scope':'grain'})
    assert response.status_code == 202
    assert response.get_json()['batch_id'] == 'cmmi_batch123'
    assert response.get_json()['total_count'] == 28

def test_given_cmmi_pa_page_when_rendered_then_one_refresh_is_explicitly_a_grain_batch():
    source = (Path(__file__).resolve().parents[1] / 'static' / 'cmmi_assessment.js').read_text()
    assert "refresh_scope: 'grain'" in source
    assert 'pollBatch' in source
    assert '全部${grainLabel}周期' in source
    assert '团队级 PA 要求覆盖矩阵' in source
    assert 'availablePeriods.has(state.period)' in source

def test_given_cmmi_evidence_command_board_when_opened_then_organization_scope_is_fixed_and_team_details_are_clickable():
    root = Path(__file__).resolve().parents[1]
    template = (root / 'templates' / 'cmmi_assessment.html').read_text()
    source = (root / 'static' / 'cmmi_assessment.js').read_text()
    assert 'dimension-control' not in template
    assert 'data-dimension="team"' not in template
    assert "dimension: 'organization'" in source
    assert 'showTeamAssessment(entity.name)' in source
    assert 'team-assessment-detail' in template
    assert '/api/meetings/cmmi-assessment/team-detail?' in source

def test_given_a_pa_refresh_when_it_is_submitted_then_queue_state_is_server_restorable_and_stoppable():
    root = Path(__file__).resolve().parents[1]
    template = (root / 'templates' / 'cmmi_assessment.html').read_text()
    source = (root / 'static' / 'cmmi_assessment.js').read_text()
    backend = (root / 'app.py').read_text()
    schema = (root / 'meeting_schema.sql').read_text()
    assert '进入 PA 初筛队列' in template
    assert '停止队列' in template
    assert 'batches/latest' in source and 'restoreBatch' in source
    assert 'batches/${batchId}/cancel' in source
    assert "status='cancelled'" in backend
    assert "'cancelled'" in schema

def test_given_an_active_pa_batch_when_user_stops_it_then_queued_jobs_are_cancelled(monkeypatch):
    statements = []
    def fake_query(sql):
        statements.append(sql)
        if 'SELECT status FROM meeting_cmmi_assessment_batches' in sql:
            return [{'status':'running'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    response = web_app.app.test_client().post('/api/meetings/cmmi-assessment/batches/cmmi_batch123/cancel')
    assert response.status_code == 200
    assert response.get_json()['status'] == 'cancelled'
    assert any("status='cancelled'" in statement and "status='queued'" in statement for statement in statements)

def test_given_a_team_matrix_row_when_detail_is_requested_then_only_team_scoped_evidence_is_returned(monkeypatch):
    def fake_query(sql):
        if 'FROM meeting_metric_eav' in sql:
            return [{'meeting_count': '8', 'meeting_hours': '6.5', 'average_quality_score': '4.1', 'average_risk_score': '2.2', 'action_item_count': '4', 'compliance_rate': '92'}]
        if 'FROM meeting_records' in sql:
            return [{'meeting_type': 'Sprint Planning', 'meeting_count': '3', 'meeting_hours': '2.5'}]
        if 'FROM cmmi_communication_evidence' in sql:
            return [{'evidence_count': '2', 'closed_actions': '1'}]
        if 'FROM metric_eav' in sql:
            return [{'throughput': '34', 'defect_rate': '2'}]
        if 'FROM metric_settings' in sql:
            return []
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    response = web_app.app.test_client().get('/api/meetings/cmmi-assessment/team-detail?grain=month&period=2026-04-01&team=平台团队')
    assert response.status_code == 200
    detail = response.get_json()['detail']
    assert detail['team'] == '平台团队'
    assert detail['efficiency']['throughput'] == '34'
    assert detail['notice'].startswith('团队级过程观察')
    assert all(domain['code'] != 'MPA' for domain in detail['process_domains'])
    assert detail['recommendations']
    assert all('产出物' not in recommendation for recommendation in detail['recommendations'])

def test_given_cmmi_pa_report_when_rendered_then_it_never_presents_simulated_scores_as_maturity_ratings():
    source = (Path(__file__).resolve().parents[1] / 'static' / 'cmmi_assessment.js').read_text()
    fallback = insights._fallback({'meeting_count':8, 'meeting_hours':4, 'period':'2026-04'})['text']
    assert '平均 CMMI' not in source
    assert 'CMMI 合规率' not in source
    assert '成熟度或过程域能力评分' in fallback
    assert '严禁输出 CMMI 等级' in insights._prompt({'assessment_kind':'meeting_cmmi', 'evaluation_level':'team'})

def test_given_knowledge_ledger_scores_when_simulation_maps_deliverables_then_hundred_point_scores_become_five_point_scores():
    import regenerate_cmmi_simulation as simulation
    assert simulation.scale_hundred_to_five(5) == 0.25
    assert simulation.scale_hundred_to_five(15) == 0.75
    assert simulation.scale_hundred_to_five(100) == 5

def test_given_cmmi_templates_when_projected_then_the_simulation_covers_jira_history_through_april_2026_only():
    import regenerate_cmmi_simulation as simulation
    assert simulation.MONTHS[0].isoformat() == '2024-01-01'
    assert simulation.MONTHS[-1].isoformat() == '2026-04-01'
    deliverables = simulation.deliverable_records()
    assert len(deliverables) == 40
    assert all(row['source_date_known'] is False for row in deliverables)
    records = simulation.meeting_records([{'period_start':'2024-01-01','delivery_team':'团队A','project':'项目A','sa_name':'架构师A'}])
    assert 5 <= len(records) <= 7
    assert all(record['occurred_at'].startswith('2024-01-') for record in records)
    assert len({record['meeting_id'] for record in records}) == len(records)
