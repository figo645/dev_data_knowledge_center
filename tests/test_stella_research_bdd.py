"""BDD contracts for the fixed-route Stella Research agent."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app as web_app
import stella_research as research
from llm_insights import _stella_rule_analysis as research_fallback


def test_given_a_research_question_when_routed_then_only_predefined_domains_are_selected():
    routes = research.route_intents('请比较本月团队吞吐量、缺陷率和 DevOps 工单')
    assert routes == ['delivery', 'quality', 'comparison', 'devops']
    assert all(route in {item[0] for item in research.TOPICS} for route in routes)


def test_given_unknown_scope_when_resolved_then_it_is_not_included_in_any_query():
    seen = []
    def fake_query(sql):
        seen.append(sql)
        if "dimension_type='team'" in sql: return [{'value':'已知团队'}]
        if "dimension_type='project'" in sql: return []
        if "entity_type='architect'" in sql: return []
        if "time_grain='month'" in sql: return [{'period_start':'2026-04-01','period_label':'2026-04'}]
        return []
    scope, _ = research.safe_scope(fake_query, web_app.sql_lit, {'team':'x\'; DROP TABLE metric_eav; --','grain':'month','period':'2026-04-01'})
    assert scope['team'] == ''
    assert scope['rejected']['team'].startswith("x'")
    assert not any('DROP TABLE' in statement for statement in seen)


def test_given_research_stream_when_model_yields_then_sse_includes_route_facts_and_complete(monkeypatch):
    monkeypatch.setattr(web_app, 'stella_research_request', lambda payload: {'intent_routes':['delivery'], 'route_trace':['交付效率'], 'scope':{'period_label':'2026-04'}, 'facts':[{'source':'统一交付指标 EAV'}]})
    monkeypatch.setattr(web_app, 'analyze_stream', lambda context: iter([
        {'event':'meta','data':{'request_id':'research_1','status':'started'}},
        {'event':'delta','data':{'text':'结论：稳定'}},
        {'event':'complete','data':{'request_id':'research_1','status':'completed','analysis':'结论：稳定'}},
    ]))
    response = web_app.app.test_client().post('/api/stella-research/query/stream', json={'question':'本月交付情况？'})
    body = response.get_data(as_text=True)
    assert response.mimetype == 'text/event-stream'
    assert 'event: routed' in body and '交付效率' in body
    assert 'event: progress' in body and '受控事实采集' in body
    assert 'event: delta' in body and 'event: complete' in body
    assert '统一交付指标 EAV' in body


def test_given_completed_analysis_when_user_saves_then_a_traceable_document_is_written(monkeypatch):
    captured = {}
    monkeypatch.setattr(web_app, 'stella_research_request', lambda payload: {'intent_routes':['delivery'], 'route_trace':['交付效率'], 'scope':{'period_label':'2026-04'}, 'facts':[{'source':'统一交付指标 EAV'}], 'data_boundary':'固定边界'})
    monkeypatch.setattr(web_app, 'save_knowledge_documents', lambda documents: captured.update({'documents':documents}) or 1)
    monkeypatch.setattr(web_app, 'model_settings', lambda: {'model':'test-model'})
    response = web_app.app.test_client().post('/api/stella-research/save', json={'question':'团队情况？','analysis':'结论：需要核验。','request_id':'research_1','scope':{}})
    assert response.status_code == 200
    document = captured['documents'][0]
    assert document['source_type'] == 'stella_research'
    assert '研究问题：团队情况？' in document['content']
    assert document['metadata']['request_id'] == 'research_1'


def test_given_research_page_when_opened_then_navigation_and_fixed_router_ui_are_present():
    page = web_app.app.test_client().get('/stella-research')
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    navigation = (ROOT / 'static' / 'theme.js').read_text()
    assert page.status_code == 200
    assert '星图智研' in page.get_data(as_text=True)
    assert '/api/stella-research/query/stream' in source
    assert '/api/stella-research/save' in source
    assert "['/stella-research','星图智研']" in navigation
    assert 'NLP' not in source
    assert 'research-grain' not in page.get_data(as_text=True)
    assert '你可以这样问' in page.get_data(as_text=True)
    assert all(label in page.get_data(as_text=True) for label in ['最近的吞吐量和缺陷率趋势有什么变化？', '当前周期各交付团队的表现如何分布？', '百人天吞吐量和缺陷率分别是什么意思？'])
    assert '查看事实范围与来源' in source
    assert '分析过程' in source
    assert 'chain-of-thought' not in source


def test_given_the_model_is_disabled_when_a_fixed_research_mode_runs_then_real_fact_content_is_returned():
    context = {
        'assessment_kind': 'stella_research', 'scope': {'period_label': '2026-04'},
        'route_trace': ['交付效率', '横向比较'],
        'facts': [
            {'source': '统一交付指标 EAV', 'periods': [
                {'period_label': '2026-03', 'throughput': 12, 'defect_rate': 0.8},
                {'period_label': '2026-04', 'throughput': 15, 'defect_rate': 0.5},
            ]},
            {'source': '统一交付指标 EAV', 'teams': [
                {'team': '团队 A', 'throughput': 18, 'defect_rate': 0.2},
                {'team': '团队 B', 'throughput': 11, 'defect_rate': 1.1},
            ]},
        ],
    }
    result = research_fallback(context, '已基于受控事实、规则与已检索证据生成结论。')
    assert '2026-04 吞吐量 15.00' in result
    assert '团队 A' in result and '团队 B' in result


def test_given_a_user_selects_each_research_mode_when_the_request_is_sent_then_it_uses_fixed_topics_with_the_shared_api():
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    assert "topics: ['delivery', 'quality']" in source
    assert "topics: ['comparison', 'delivery', 'quality']" in source
    assert "topics: ['glossary']" in source
    assert "topics: ['delivery', 'quality', 'comparison', 'sa_ranking', 'risk_actions']" in source
    assert "topics: ['people']" in source
    assert "topics:selected?.topics || []" in source


def test_given_a_glossary_or_people_question_when_routed_then_the_deterministic_api_adapters_are_selected():
    assert research.route_intents('请解释指标计算公式', ['glossary']) == ['glossary']
    assert research.route_intents('查询王工的人员信息', ['people']) == ['people']


def test_given_a_glossary_question_when_facts_are_collected_then_the_governed_encyclopedia_provider_is_used():
    entries = [{'id':'throughput', 'name':'百人天吞吐量', 'formula':'受管公式', 'definition':'受管定义'}]
    routes, trace, facts = research.collect_facts(lambda _sql: [], lambda value: repr(value), '解释吞吐量',
        {'grain':'month', 'period':'2026-04-01'}, ['glossary'], encyclopedia_provider=lambda: entries)
    assert routes == ['glossary'] and trace == ['指标小百科']
    assert facts[0]['source'] == '指标小百科'
    assert facts[0]['definitions'] == entries


def test_given_a_chatbi_research_result_when_it_contains_facts_then_echarts_visuals_are_rendered_and_persisted():
    page = (ROOT / 'templates' / 'stella_research.html').read_text()
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    assert "filename='echarts.min.js'" in page
    assert 'const renderBiCharts' in source
    assert "'交付与质量趋势'" in source
    assert "'团队横向分布'" in source
    assert "name:'百人天吞吐量',type:'bar'" in source
    assert "name:'百人天缺陷率',type:'bar'" in source
    assert "'人员与变动快照'" in source
    assert "'指标小百科口径关系'" in source
    assert 'facts:complete.facts || []' in source
    assert "'facts':context['facts']" in backend


def test_given_research_workspace_when_rendered_then_it_loads_the_shared_application_shell_layout():
    page = (ROOT / 'templates' / 'stella_research.html').read_text()
    assert "filename='dashboard.css'" in page
    assert "filename='stella_research.css'" in page


def test_given_a_persisted_stella_conversation_when_the_user_follows_up_then_server_history_is_used_and_the_turn_is_saved(monkeypatch):
    stored, captured = [], {}
    conversation_id = 'stella_' + 'a' * 32
    client_id = 'workspace_' + 'b' * 32
    monkeypatch.setattr(web_app, 'ensure_stella_memory_storage', lambda: None)
    monkeypatch.setattr(web_app, 'stella_owned_conversation', lambda conversation, client: {'conversation_id':conversation} if conversation == conversation_id and client == client_id else None)
    monkeypatch.setattr(web_app, 'stella_conversation_history', lambda conversation: [{'role':'user','content':'上一轮问题'}, {'role':'assistant','content':'上一轮结论'}])
    monkeypatch.setattr(web_app, 'stella_store_message', lambda *args: stored.append(args))
    def request_context(payload):
        captured['history'] = payload['history']
        return {'question':payload['question'], 'intent_routes':['delivery'], 'route_trace':['交付效率'], 'scope':{'period_label':'2026-04'}, 'facts':[]}
    monkeypatch.setattr(web_app, 'stella_research_request', request_context)
    monkeypatch.setattr(web_app, 'analyze_stream', lambda context: iter([{'event':'complete','data':{'request_id':'turn_1','status':'completed','analysis':'新的结论'}}]))

    response = web_app.app.test_client().post('/api/stella-research/query/stream', json={
        'question':'基于上一轮继续分析', 'conversation_id':conversation_id, 'client_id':client_id,
        'history':[{'role':'user','content':'不应由浏览器决定的历史'}],
    })

    assert response.status_code == 200
    response.get_data(as_text=True)
    assert captured['history'][0]['content'] == '上一轮问题'
    assert stored[0][:3] == (conversation_id, 'user', '基于上一轮继续分析')
    assert stored[1][:3] == (conversation_id, 'assistant', '新的结论')


def test_given_the_research_workspace_when_rendered_then_it_has_a_persistent_history_sidebar_without_browser_message_cache():
    page = (ROOT / 'templates' / 'stella_research.html').read_text()
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    schema = (ROOT / 'schema.sql').read_text()
    assert 'id="conversation-list"' in page
    assert 'id="new-research"' in page
    assert 'class="stella-shell"' in page
    assert 'class="app-shell"' not in page
    assert '/api/stella-research/conversations' in source
    assert 'conversation_id:state.conversationId' in source
    assert 'stella-research-history' not in source
    assert 'CREATE TABLE IF NOT EXISTS stella_research_conversations' in schema
    assert 'CREATE TABLE IF NOT EXISTS stella_research_messages' in schema
