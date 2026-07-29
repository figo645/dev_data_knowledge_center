"""BDD acceptance contracts for the application shell and page loading boundaries."""
from pathlib import Path
import io
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app as web_app


PAGES = {
    '/': {'title': '星图总览', 'script': 'theme.js'},
    '/pmo-command': {'title': '项目状态智能汇总', 'script': 'pmo_command.js'},
    '/risk-actions': {'title': '风险与行动中心', 'script': 'risk_actions.js'},
    '/retrospectives': {'title': 'PMO 复盘', 'script': 'retrospectives.js'},
    '/delivery-efficiency': {'title': '交付效能看板', 'script': 'dashboard.js'},
    '/comparison': {'title': '横向排名', 'script': 'comparison.js'},
    '/sa-rankings': {'title': 'SA 效能排名', 'script': 'sa_rankings.js'},
    '/workforce': {'title': '人员与变动', 'script': 'workforce.js'},
    '/workforce/teams': {'title': '团队容量', 'script': 'workforce.js'},
    '/workforce/accounts': {'title': '账户与导入', 'script': 'workforce.js'},
    '/meetings': {'title': '沟通管理', 'script': 'meetings.js'},
    '/knowledge-assets': {'title': '产出物', 'script': 'knowledge_assets.js'},
    '/metric-encyclopedia': {'title': '指标小百科', 'script': 'metric_encyclopedia.js'},
    '/knowledge-graph': {'title': '知识图谱', 'script': 'knowledge_graph.js'},
    '/ops-tickets': {'title': '运维工单分析', 'script': 'ops_tickets.js'},
    '/devops-tickets': {'title': 'DevOps 工单分析', 'script': 'devops_tickets.js'},
    '/cab-releases': {'title': 'DevOps 发布治理', 'script': 'cab_releases.js'},
    '/cmmi-assessment': {'title': 'CMMI 流程评估', 'script': 'cmmi_assessment.js'},
    '/ai-admin': {'title': 'Stella 管理中心', 'script': 'ai_admin.js'},
}

NAVIGATION_ROUTES = (
    '/', '/pmo-command', '/risk-actions', '/retrospectives', '/delivery-efficiency', '/comparison', '/sa-rankings', '/meetings', '/knowledge-assets', '/metric-encyclopedia',
    '/knowledge-graph', '/cmmi-assessment',
)


def test_given_an_operational_workspace_page_when_it_uses_a_hero_then_the_title_density_matches_the_delivery_dashboard():
    theme = (ROOT / 'static' / 'theme.css').read_text()

    assert '.hero h1{margin:4px 0 16px!important;font-size:28px!important' in theme
    assert '.hero{padding:26px 0 22px!important' in theme
    for route in ('/comparison', '/sa-rankings', '/meetings', '/knowledge-assets', '/knowledge-graph', '/cmmi-assessment', '/ai-admin'):
        body = web_app.app.test_client().get(route).get_data(as_text=True)
        assert 'theme.css' in body


def test_given_any_workspace_when_the_navigation_is_loaded_then_the_user_sees_a_persistent_two_level_information_architecture():
    navigation = (ROOT / 'static' / 'theme.js').read_text()
    styles = (ROOT / 'static' / 'theme.css').read_text()

    for group in ('平台总览', 'PMO 指挥台', '协作与过程治理', '研发效能洞察', '运行与发布治理', '知识与智能体', '组织与账户基线', '系统控制'):
        assert f"label:'{group}'" in navigation
    for route in ('/workforce', '/workforce/teams', '/workforce/accounts', '/ops-tickets', '/devops-tickets', '/cab-releases'):
        assert f"['{route}'" in navigation
    for panel in ('models', 'queues', 'tokens', 'workflows'):
        assert f"/ai-admin?panel={panel}" in navigation
    assert "Stella 总览" not in navigation
    assert "document.querySelectorAll('.app-content').forEach" in navigation
    assert "topbar.className = 'topbar'" in navigation
    assert "pageHeader?.querySelectorAll('.theme-switch, .admin-link')" in navigation
    assert ".stella-topbar .header-actions" in navigation
    assert "const isDefaultAdmin" in navigation
    assert "localStorage.setItem(navStateKey" in navigation
    assert 'const initiallyOpen = active || collapsed[group.id] === false' in navigation
    assert '.nav-group.is-collapsed .nav-subitems' in styles
    assert '.sidebar{position:static!important;height:auto!important;align-self:start}' in styles
    assert '.grouped-navigation .nav-item{position:relative;padding:7px 10px 7px 20px;font-size:12px}' in styles
    assert "{ id:'pmo', label:'PMO 指挥台', items:[['/pmo-command','项目状态'],['/risk-actions','风险与行动'],['/retrospectives','复盘']] }" in navigation
    assert "['/metric-encyclopedia','指标小百科']" in navigation
    assert "{ id:'operations', label:'运行与发布治理', items:[['/ops-tickets','运维工单'],['/devops-tickets','DevOps 工单'],['/cab-releases','发布治理']] }" in navigation


def test_given_any_workspace_when_rendered_then_the_stella_overview_shell_remains_the_visual_baseline_for_type_topbar_and_sidebar():
    theme = (ROOT / 'static' / 'theme.css').read_text()
    for route in PAGES:
        body = web_app.app.test_client().get(route).get_data(as_text=True)
        assert 'theme.js' in body
    assert 'body[data-theme]{font-family:-apple-system,BlinkMacSystemFont,"Noto Sans SC","Microsoft YaHei",sans-serif}' in theme
    assert '.app-content>.topbar{position:relative;z-index:20;min-height:52px' in theme
    assert 'Overview is the shared shell' in theme


def test_given_a_system_control_subpage_when_it_is_opened_then_only_its_matching_operational_panel_is_shown():
    page = (ROOT / 'templates' / 'ai_admin.html').read_text()
    source = (ROOT / 'static' / 'ai_admin.js').read_text()

    for panel in ('models', 'system', 'queues', 'tokens', 'workflows'):
        assert f'data-admin-panel="{panel}"' in page
        assert f"{panel}: ['" in source
    assert "new URLSearchParams(window.location.search).get('panel')" in source
    assert "section.hidden = selected !== 'overview' && section.dataset.adminPanel !== selected" in source
    assert "selectedPanel === 'system'" in source
    assert "? [loadModelConfig()]" in source
    assert "? [loadAiCapability(), loadPresentationMasking(), loadCmmiTarget()]" in source
    assert "selectedPanel === 'queues'" in source


def test_given_an_admin_user_when_system_level_policy_is_opened_then_non_model_controls_are_grouped_outside_model_configuration():
    page = (ROOT / 'templates' / 'ai_admin.html').read_text()
    source = (ROOT / 'static' / 'ai_admin.js').read_text()
    navigation = (ROOT / 'static' / 'theme.js').read_text()

    model_section = page.split('data-admin-panel="models"', 1)[1].split('data-admin-panel="system"', 1)[0]
    system_section = page.split('data-admin-panel="system"', 1)[1].split('data-admin-panel="queues"', 1)[0]
    assert 'model-profiles' in model_section and '模型连接检查' in model_section
    assert 'ai-capability-toggle' not in model_section and 'presentation-masking-toggle' not in model_section and 'cmmi-target-level' not in model_section
    for control in ('ai-capability-toggle', 'presentation-masking-toggle', 'cmmi-target-level'):
        assert control in system_section
    assert "['/ai-admin?panel=system','系统控制']" in navigation


def test_given_a_workspace_user_when_user_guidance_is_opened_then_they_can_choose_a_showcase_or_a_safe_cross_page_tour():
    navigation = (ROOT / 'static' / 'theme.js').read_text()
    source = (ROOT / 'static' / 'user_guide.js').read_text()
    styles = (ROOT / 'static' / 'user_guide.css').read_text()

    assert "guideButton.textContent = '用户指引'" in navigation
    assert "guideScript.src = '/static/user_guide.js?v=20260729-tour-route'" in navigation
    assert '功能走马灯' in source and '全页面导览' in source
    assert "path:'/delivery-efficiency'" in source and "path:'/stella-research'" in source and "path:'/pmo-command'" in source and "path:'/retrospectives'" in source and "path:'/ai-admin?panel=system'" in source
    assert '让每一张图都能说明自己' in source and '图表即问即答' in source
    assert '标题、段落、项目符号和编号会自动排版' in source
    assert 'target.scrollIntoView' in source and 'guide-spotlight' in source and 'guide-caption' in source
    assert '退出导览' in source and "event.key === 'Escape'" in source and 'prefers-reduced-motion' in source
    assert '.guide-showcase' in styles and '.guide-choice-grid' in styles and '.guide-spotlight' in styles
    assert '@media(max-width:640px)' in styles and '@media(prefers-reduced-motion:reduce)' in styles


def test_given_a_tour_step_for_the_delivery_dashboard_when_the_dashboard_adds_filter_query_parameters_then_the_tour_stays_on_the_second_step_without_a_redirect_loop():
    source = (ROOT / 'static' / 'user_guide.js').read_text()

    assert 'function isCurrentTourRoute(step)' in source
    assert 'window.location.pathname === destination.pathname' in source
    assert '(!destination.search || window.location.search === destination.search)' in source
    assert 'if (!isCurrentTourRoute(step)) {' in source
    assert 'pending?.index === index && pending.destination === step.path' in source
    assert 'storeTour({ index, destination:step.path }); window.location.assign(step.path); return;' in source


def test_given_a_new_pmo_workspace_when_it_is_released_then_navigation_overview_and_user_guidance_reference_the_same_destination():
    navigation = (ROOT / 'static' / 'theme.js').read_text()
    overview = (ROOT / 'templates' / 'stella_overview.html').read_text()
    guide = (ROOT / 'static' / 'user_guide.js').read_text()

    assert "['/retrospectives','复盘']" in navigation
    assert 'href="/retrospectives"' in overview and '复盘与组织学习' in overview
    assert "path:'/retrospectives'" in guide and '让每一次复盘成为下一次交付的证据' in guide and '先处理事项，再补充组织证据' in guide


def test_given_a_workspace_is_available_in_navigation_when_the_overview_is_rendered_then_it_has_a_direct_entry_inside_the_single_architecture_map():
    overview = (ROOT / 'templates' / 'stella_overview.html').read_text()
    expected_workspaces = [
        '/pmo-command', '/risk-actions', '/retrospectives',
        '/meetings', '/knowledge-assets', '/cmmi-assessment',
        '/delivery-efficiency', '/comparison', '/sa-rankings', '/workforce/teams',
        '/ops-tickets', '/devops-tickets', '/cab-releases',
        '/stella-research', '/knowledge-graph', '/metric-encyclopedia', '/ai-admin?panel=workflows',
        '/workforce', '/workforce/accounts',
        '/ai-admin?panel=models', '/ai-admin?panel=system', '/ai-admin?panel=queues', '/ai-admin?panel=tokens',
    ]
    assert overview.count('class="architecture-board"') == 1
    assert 'workspace-index' not in overview
    assert 'card-links' in overview and 'PMO 治理闭环' in overview
    assert 'ANALYSIS AGENT' in overview and 'CHARTBI' not in overview
    assert all(label in overview for label in ('产出物质量', 'CMMI 过程观察', '人员与变动', '账户与导入'))
    assert '组织与账户' in overview and 'href="/workforce">人员与变动</a><a href="/workforce/accounts">账户与导入</a>' in overview
    assert '协作治理' in overview and 'href="/meetings#meeting-governance">会议治理</a>' in overview
    assert "['/meetings','沟通管理']" in (ROOT / 'static' / 'theme.js').read_text()
    for path in expected_workspaces:
        assert f'href="{path}"' in overview


def test_given_new_pmo_automation_and_data_agent_capabilities_when_the_overview_is_rendered_then_their_workspaces_and_governance_path_are_explicit():
    overview = (ROOT / 'templates' / 'stella_overview.html').read_text()
    research = (ROOT / 'static' / 'stella_research.js').read_text()
    guide = (ROOT / 'static' / 'user_guide.js').read_text()

    assert '风险行动趋势' in overview and '定时任务与工作流' in overview
    assert '挂起管理' in overview and 'href="/scheduled-tasks"' in overview
    assert '星图智研与数据智能体' in overview and 'href="/stella-research?workspace=import"' in overview
    assert "new URLSearchParams(window.location.search).get('workspace')" in research
    assert "['qa','task','import','schedule'].includes(requestedWorkspace)" in research
    assert "path:'/scheduled-tasks'" in guide and '让治理规则按计划执行' in guide
    assert '自动化</li><li>复盘' in overview


def test_given_project_and_delivery_team_filters_when_any_governance_workspace_is_used_then_they_share_one_valid_jira_relationship_set():
    backend = (ROOT / 'app.py').read_text()
    theme = (ROOT / 'static' / 'theme.js').read_text()

    assert 'def organization_dimension_options()' in backend
    assert 'team_project_pairs' in backend
    assert 'organization_relations' in backend
    assert 'FROM jira_issues ORDER BY project,team' in backend
    assert "allowed_projects = {item['project'] for item in relations if not team_filter or item['team'] == team_filter}" in backend
    assert 'window.applyTeamProjectLinkage' in theme
    assert "!relations.some(item => item.project === selectedProject && item.team === selectedTeam)" in theme
    assert "addEventListener('change', () => sync('project'), true)" in theme
    for source_name, project_id, team_id in (
        ('pmo_command.js', '#pmo-project-filter', '#pmo-team-filter'),
        ('risk_actions.js', '#risk-project-filter', '#risk-team-filter'),
        ('retrospectives.js', '#retro-project-filter', '#retro-team-filter'),
    ):
        source = (ROOT / 'static' / source_name).read_text()
        if source_name == 'retrospectives.js':
            assert 'refreshLinkedDimensions' in source and 'team_project_pairs' in source
            assert "byId('retro-project-filter')" in source and "byId('retro-team-filter')" in source
            assert 'reloadOnExactDimensionInput' in source and 'options.includes(value)' in source
        else:
            assert 'applyTeamProjectLinkage' in source
            assert project_id in source and team_id in source


def test_given_a_governance_candidate_when_it_reaches_a_terminal_state_then_pmo_must_record_evidence_and_can_review_its_audit_history(monkeypatch):
    page = (ROOT / 'templates' / 'risk_actions.html').read_text()
    source = (ROOT / 'static' / 'risk_actions.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert '待研判 <i>→</i> 已派发' in page
    assert 'id="governance-decision-dialog"' in page and '验证依据或决策说明' in page
    assert 'terminalActions' in source and "new Set(['close','accept_risk','reject'])" in source
    assert "fetch(`/api/risk-actions/${encodeURIComponent(itemId)}/history`)" in source
    assert "if action in {'close','accept_risk','reject'} and len(note) < 6" in backend
    assert "@app.get('/api/risk-actions/<item_id>/history')" in backend

    def fake_query(sql):
        if 'FROM governance_action_items WHERE item_id' in sql:
            return [{'item_id':'gai_1','title':'候选事项','governance_status':'closed','decision_note':'已核验','updated_at':'2026-04-30'}]
        if 'FROM governance_action_history' in sql:
            return [{'action_code':'close','from_status':'pending_validation','to_status':'closed','actor_name':'PMO 界面操作','note':'验证通过','created_at':'2026-04-30'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    response = web_app.app.test_client().get('/api/risk-actions/gai_1/history')
    assert response.status_code == 200
    assert response.get_json()['history'][0]['to_status'] == 'closed'


def test_given_an_unassigned_candidate_when_a_user_changes_its_status_then_a_searchable_operator_becomes_the_default_owner_and_is_audited():
    page = (ROOT / 'templates' / 'risk_actions.html').read_text()
    risk_source = (ROOT / 'static' / 'risk_actions.js').read_text()
    retro_page = (ROOT / 'templates' / 'retrospectives.html').read_text()
    retro_source = (ROOT / 'static' / 'retrospectives.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert 'id="risk-operator"' in page and '输入或选择；未派发时默认承接' in page
    assert 'list="risk-assignee-options" data-assignee' in risk_source
    assert 'operator_employee_id:operatorEmployeeId' in risk_source
    assert 'id="retro-operator"' in retro_page
    assert 'list="retro-assignee-options" data-assignee' in retro_source
    assert "'accept': ('accepted', {'triage','assigned'})" in backend
    assert '未派发事项请先填写本次操作人' in backend
    assert 'actor_name,note' in backend


def test_given_a_metric_governance_user_when_the_encyclopedia_is_opened_then_the_definition_formula_source_and_monthly_baseline_are_auditable(monkeypatch):
    page = (ROOT / 'templates' / 'metric_encyclopedia.html').read_text()
    source = (ROOT / 'static' / 'metric_encyclopedia.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert '行业标准' in page and '系统出处' in page and '计算方法' in page
    assert '当前组织月度均值' in page and 'metric-trend-chart' in page
    assert 'METRIC_ENCYCLOPEDIA' in backend and "@app.get('/api/metric-encyclopedia')" in backend
    assert "table = selected['table']" in backend and "metric_key={sql_lit(metric_key)}" in backend
    assert 'echarts.init' in source and 'openMetric' in source and 'metric-page-link' in source

    statements = []
    def fake_query(sql):
        statements.append(sql)
        return [{'period_label': '2026-04', 'period_start': '2026-04-01', 'value': '12.5'}]
    monkeypatch.setattr(web_app, 'query', fake_query)
    response = web_app.app.test_client().get('/api/metric-encyclopedia?metric=throughput')
    payload = response.get_json()
    assert response.status_code == 200
    assert payload['metric']['name'] == '百人天吞吐量'
    assert payload['trend'][0]['value'] == '12.5'
    assert any("FROM metric_eav" in statement and "dimension_type='all'" in statement for statement in statements)
    assert web_app.app.test_client().get('/api/metric-encyclopedia?metric=not-allowed').status_code == 404


def test_given_a_metric_encyclopedia_user_when_the_workspace_loads_then_it_uses_the_shared_topbar_hero_and_navigation_system():
    page = (ROOT / 'templates' / 'metric_encyclopedia.html').read_text()
    styles = (ROOT / 'static' / 'metric_encyclopedia.css').read_text()

    assert "filename='comparison.css'" in page
    assert '<header class="topbar"><span>指标小百科</span>' in page
    assert '<section class="hero encyclopedia-hero">' in page
    assert 'encyclopedia-header' not in page and '.encyclopedia-header' not in styles
    assert '.encyclopedia-hero' in styles and 'var(--surface)' in styles and 'var(--line)' in styles


def test_given_a_workspace_page_when_the_brand_is_rendered_then_stella_is_the_product_and_agent_identity():
    for route in PAGES:
        body = web_app.app.test_client().get(route).get_data(as_text=True)
        assert '<strong class="brand-primary">星图</strong><span class="brand-secondary">Stella <i class="brand-mark" aria-hidden="true">*</i></span>' in body
        assert 'AI 管理中心' not in body
        assert '<span>JIRA</span>' not in body
    overview = web_app.app.test_client().get('/').get_data(as_text=True)
    assert 'STELLA ORGANIZATIONAL INTELLIGENCE' in overview


def test_given_a_user_opens_the_homepage_when_the_stella_architecture_is_rendered_then_every_capability_card_is_a_direct_workspace_link():
    page = (ROOT / 'templates' / 'stella_overview.html').read_text()
    styles = (ROOT / 'static' / 'stella_overview.css').read_text()

    assert 'Stella AI-Native PMO 治理架构' in page
    for target in ('/pmo-command', '/risk-actions', '/meetings', '/knowledge-graph', '/ops-tickets', '/delivery-efficiency', '/stella-research', '/metric-encyclopedia'):
        assert f'href="{target}"' in page
    assert 'AI-NATIVE PMO GOVERNANCE ARCHITECTURE' in page and '从信息噪音走向治理闭环' in page
    assert 'PMO 治理闭环' in page and '事实</li><li>洞察</li><li>判断</li><li>行动</li><li>自动化</li><li>复盘' in page
    assert '智能分析与解释' in page and '图表智能解读' in page and '图表即问即答' in page
    assert '.card-primary:focus-visible' in styles and '.card-links a:focus-visible' in styles
    assert '.architecture-layer{display:grid;grid-template-columns:148px repeat(4,minmax(0,1fr))' in styles
    assert '.constellation' not in styles and 'orbit-line' not in page
    assert 'linear-gradient' not in styles


def test_given_a_pmo_user_when_the_command_center_is_opened_then_cross_system_facts_are_kept_separate_from_governance_judgement():
    page = (ROOT / 'templates' / 'pmo_command.html').read_text()
    source = (ROOT / 'static' / 'pmo_command.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert '项目状态智能汇总' in page and '事实信号' in page and '待验证' in page
    assert '风险与行动中心' in page and 'delivery-queue-chart' in page and 'operations-queue-chart' in page
    assert 'GOVERNANCE QUEUE' in page and '交付治理队列' in page and '运维治理队列' in page
    assert 'href="/delivery-efficiency">交付效能</a>' not in page
    assert "@app.get('/pmo-command')" in backend
    assert "@app.get('/api/pmo-command')" in backend
    assert "fetch('/api/pmo-command')" in source
    assert 'queueDrill' in source and 'delivery_queue' in source and 'operations_queue' in source
    assert 'queueDestination' in source and 'window.location.assign(queueDestination(type, row))' in source
    assert "query.set('item_ids', itemIds.join(','))" in source
    assert "query.set('start', start)" in source and "query.set('end', end)" in source
    assert '点击柱状图进入风险与行动中心' in source
    assert '所有事项均为跨系统事实信号形成的治理候选项' in backend
    assert "'delivery_queue':delivery_queue" in backend and "'operations_queue':operations_queue" in backend
    assert "'ops_groups':ops_groups" in backend and "signals.get('ops_groups', [])" in backend
    assert 'PMO_SIGNAL_CACHE_TTL_SECONDS = 60' in backend
    assert 'One database round-trip keeps the command center responsive' in backend


def test_given_a_user_clicks_a_governance_queue_bar_when_the_action_center_opens_then_the_source_and_scope_filters_are_preserved():
    source = (ROOT / 'static' / 'risk_actions.js').read_text()
    assert "riskEntry.get('source')" in source and "riskEntry.get('scope')" in source and "riskEntry.get('item_ids')" in source
    assert "query.set('source',riskState.source)" in source and "query.set('scope',riskState.scope)" in source and "query.set('item_ids',riskState.itemIds)" in source
    candidates = [
        {'item_id':'gai_delivery','source':'研发效能','source_scope':'项目甲','project':'项目甲','delivery_team':'团队甲','assignee_name':'','governance_status':'triage'},
        {'source':'运维工单','source_scope':'运维组甲','project':'','delivery_team':'','assignee_name':'','governance_status':'triage'},
        {'item_id':'gai_other','source':'运维工单','source_scope':'运维组甲','project':'','delivery_team':'','assignee_name':'','governance_status':'triage'},
    ]
    candidates[1]['item_id'] = 'gai_ops'
    with web_app.app.test_request_context('/api/risk-actions?source=运维工单&scope=运维组甲&item_ids=gai_ops'):
        assert web_app.filter_governance_items(candidates) == [candidates[1]]


def test_given_project_collections_and_operations_teams_when_the_governance_queue_loads_then_every_scope_is_present_and_has_drilldown_items(monkeypatch):
    monkeypatch.setattr(web_app, 'governance_time_window', lambda: ('2026-04', '2026-04', ['2026-04']))
    monkeypatch.setattr(web_app, 'organization_dimension_options', lambda: {
        'projects':['项目甲', '项目乙'], 'teams':['团队甲'],
        'team_project_pairs':[{'project':'项目甲', 'team':'团队甲'}],
    })
    monkeypatch.setattr(web_app, 'pmo_signal_data', lambda: {
        'periods':{'delivery':'2026-04-01', 'meetings':'2026-04-01', 'ops':'2026-04-01', 'devops':'2026-04-01', 'releases':'2026-04-01'},
        'projects':[{'name':'项目甲','throughput':20,'defect_rate':3,'story_points':60}, {'name':'项目乙','throughput':10,'defect_rate':0,'story_points':30}],
        'ops_groups':[{'name':'运维组甲','ticket_count':12,'active_count':3,'overdue_count':2}, {'name':'运维组乙','ticket_count':7,'active_count':0,'overdue_count':0}],
        'meeting_teams':[], 'candidates':[], 'notice':'治理候选项仅供核验。',
    })
    monkeypatch.setattr(web_app, 'governance_action_items', lambda _candidates: [
        {'item_id':'gai_delivery','source':'研发效能','source_scope':'项目甲','severity':'attention','title':'交付核验','facts':'缺陷率偏高','next_step':'核验版本','status_label':'待研判','assignee_name':''},
        {'item_id':'gai_ops','source':'运维工单','source_scope':'运维组甲','severity':'risk','title':'逾期工单','facts':'逾期 2','next_step':'派发负责人','status_label':'待派发','assignee_name':''},
    ])
    monkeypatch.setattr(web_app, 'governance_action_trends', lambda _start, _end: {'delivery':[], 'operations':[]})
    payload = web_app.app.test_client().get('/api/pmo-command').get_json()
    assert [row['name'] for row in payload['delivery_queue']] == ['项目甲', '项目乙']
    assert [row['name'] for row in payload['operations_queue']] == ['运维组甲', '运维组乙']
    assert payload['delivery_queue'][0]['queue_items'][0]['item_id'] == 'gai_delivery'
    assert payload['operations_queue'][0]['risk_count'] == 1
    assert payload['operations_queue'][1]['queue_count'] == 0


def test_given_a_pmo_user_when_filtering_governance_workspaces_then_time_range_and_jira_backed_searchable_dimensions_are_available():
    pmo_page = (ROOT / 'templates' / 'pmo_command.html').read_text()
    risk_page = (ROOT / 'templates' / 'risk_actions.html').read_text()
    pmo_source = (ROOT / 'static' / 'pmo_command.js').read_text()
    risk_source = (ROOT / 'static' / 'risk_actions.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    for page, prefix in ((pmo_page, 'pmo'), (risk_page, 'risk')):
        assert f'id="{prefix}-start-filter" type="month"' in page
        assert f'id="{prefix}-end-filter" type="month"' in page
        assert 'data-range="3m"' in page and 'data-range="6m"' in page and 'data-range="all"' in page
        assert 'list="' in page and '<datalist' in page
    for source in (pmo_source, risk_source):
        assert "['start'" in source and "['end'" in source
        assert 'apply' in source and 'available_periods' in source
    assert 'def governance_available_periods()' in backend and 'def governance_time_window()' in backend
    assert "FROM jira_issues" in backend and "coalesce(nullif(project,''),'未分配项目集')" in backend


def test_given_pmo_evidence_signals_when_a_manager_opens_the_action_center_then_each_candidate_has_source_facts_and_a_verification_boundary():
    page = (ROOT / 'templates' / 'risk_actions.html').read_text()
    source = (ROOT / 'static' / 'risk_actions.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert '风险与行动中心' in page and '待验证判断' in source and '建议动作' in source
    assert '打开来源工作区' in source and '候选项由透明规则汇聚' in page
    assert "@app.get('/risk-actions')" in backend
    assert "@app.get('/api/risk-actions')" in backend
    assert "'/api/risk-actions'" in source and "{cache:'no-store'}" in source
    for source_name in ('研发效能', '会议治理', '运维工单', 'DevOps 工单', '发布治理'):
        assert source_name in backend


def test_given_a_candidate_waiting_for_triage_when_a_pmo_user_opens_the_risk_page_then_the_user_can_choose_a_governed_disposition():
    source = (ROOT / 'static' / 'risk_actions.js').read_text()

    # A candidate must be actionable before it is assigned. Starting work uses
    # the selected operator as the audited default owner; terminal decisions
    # still require the decision-note dialog.
    assert "triage:['start','accept_risk','reject']" in source
    assert "item.governance_status==='triage' ? '研判处置' : '状态操作'" in source
    assert "terminalActions.has(button.dataset.action)" in source


def test_given_a_user_selects_the_chinese_triage_label_and_a_july_range_when_filtering_governance_then_only_july_triage_items_are_returned():
    candidates = [
        {'item_id':'gai_july_triage', 'governance_status':'triage', 'last_seen_at':'2026-07-29 09:00:00', 'updated_at':'2026-07-29 09:00:00'},
        {'item_id':'gai_april_triage', 'governance_status':'triage', 'last_seen_at':'2026-04-30 09:00:00', 'updated_at':'2026-04-30 09:00:00'},
        {'item_id':'gai_july_assigned', 'governance_status':'assigned', 'last_seen_at':'2026-07-29 09:00:00', 'updated_at':'2026-07-29 09:00:00'},
    ]

    # The UI sends the displayed Chinese label, not the persisted `triage`
    # code. This is shared by /api/risk-actions and /api/pmo-command.
    with web_app.app.test_request_context('/api/risk-actions?status=待研判&start=2026-07&end=2026-07'):
        assert [item['item_id'] for item in web_app.filter_governance_items(candidates)] == ['gai_july_triage']
    with web_app.app.test_request_context('/api/pmo-command?status=triage&start=2026-07&end=2026-07'):
        assert [item['item_id'] for item in web_app.filter_governance_items(candidates)] == ['gai_july_triage']


def test_given_a_pmo_time_range_when_action_trends_are_requested_then_daily_new_and_cumulative_series_are_split_by_delivery_and_operations(monkeypatch):
    captured = []

    def fake_query(sql):
        captured.append(sql)
        return [
            {'day':'2026-07-01', 'domain':'delivery', 'new_count':'2', 'cumulative_count':'2'},
            {'day':'2026-07-01', 'domain':'operations', 'new_count':'1', 'cumulative_count':'1'},
            {'day':'2026-07-02', 'domain':'delivery', 'new_count':'0', 'cumulative_count':'2'},
            {'day':'2026-07-02', 'domain':'operations', 'new_count':'3', 'cumulative_count':'4'},
        ]

    monkeypatch.setattr(web_app, 'query', fake_query)
    with web_app.app.test_request_context('/api/pmo-command?status=待研判&team=团队甲'):
        result = web_app.governance_action_trends('2026-07', '2026-07')

    assert result['delivery'][-1] == {'day':'2026-07-02', 'new_count':0, 'cumulative_count':2}
    assert result['operations'][-1] == {'day':'2026-07-02', 'new_count':3, 'cumulative_count':4}
    assert "item.source IN ('运维工单','DevOps 工单')" in captured[0]
    assert "item.governance_status='triage'" in captured[0]
    assert "coalesce(item.delivery_team,'')='团队甲'" in captured[0]
    assert 'sum(new_count) OVER (PARTITION BY domain ORDER BY day)' in captured[0]


def test_given_jira_metrics_end_in_april_when_a_july_risk_scan_updates_governance_items_then_the_risk_time_range_includes_july(monkeypatch):
    """The governance workspace must not hide action lifecycle months.

    Jira facts can legitimately stop before a scheduled governance scan runs.
    The date picker is therefore the union of EAV fact months and persisted
    governance-item activity, rather than only the EAV data horizon.
    """
    seen_sql = []

    def fake_query(sql):
        seen_sql.append(sql)
        return [{'period': '2024-01'}, {'period': '2026-04'}, {'period': '2026-07'}]

    monkeypatch.setattr(web_app, 'query', fake_query)

    assert web_app.governance_available_periods() == ['2024-01', '2026-04', '2026-07']
    assert 'governance_action_items' in seen_sql[0]
    assert 'greatest(last_seen_at,updated_at)' in seen_sql[0]


def test_given_the_local_qwen3_profile_when_it_streams_a_chart_insight_then_the_adapter_keeps_private_reasoning_out_of_the_visible_result():
    adapter = (ROOT / 'llm_insights.py').read_text()

    # The stream still emits only final content, never the model's reasoning field.
    assert "get('delta') or {}).get('content')" in adapter
    assert "get('delta') or {}).get('reasoning')" not in adapter


def test_given_the_workforce_management_page_when_opened_then_people_team_account_and_movement_views_are_available():
    page = (ROOT / 'templates' / 'workforce.html').read_text()
    source = (ROOT / 'static' / 'workforce.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    navigation = (ROOT / 'static' / 'theme.js').read_text()

    assert '人员变化趋势' in page and '团队人员分布' in page and '人员快照' in page
    assert 'trendChart' in source and 'teamChart' in source and '/api/workforce?' in source
    assert "@app.get('/api/workforce')" in backend
    assert "['/workforce','人员与变动']" in navigation
    assert "['/workforce/teams','团队容量']" in navigation
    assert "['/workforce/accounts','账户与导入']" in navigation


def test_given_workforce_governance_when_a_user_selects_a_subworkspace_then_only_the_relevant_operational_surface_is_rendered():
    page = (ROOT / 'templates' / 'workforce.html').read_text()
    source = (ROOT / 'static' / 'workforce.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert "@app.get('/workforce/teams')" in backend and "@app.get('/workforce/accounts')" in backend
    assert "{% if view == 'people' %}" in page and "{% elif view == 'teams' %}" in page
    assert '人员快照' in page and '团队人员分布' in page and '人员与账户数据导入' in page
    assert "const trendChart = trendElement ? echarts.init(trendElement) : null" in source
    assert "if (byId('import-history-rows')) loadHistory()" in source


def test_given_monthly_delivery_signals_when_workforce_is_simulated_then_capacity_and_visible_team_metrics_share_the_same_team_period_key():
    simulator = (ROOT / 'simulate_workforce.py').read_text()
    backend = (ROOT / 'app.py').read_text()
    client = web_app.app.test_client()

    # Given actual delivery facts, the simulation only accepts team/month rows
    # with completed story points and uses flow/quality as bounded pressure.
    assert "HAVING coalesce(max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'), 0) > 0" in simulator
    assert 'TARGET_POINTS_PER_PERSON = 12' in simulator
    assert "if 0 < throughput < 25:" in simulator
    assert "if defects >= 25:" in simulator
    # The API joins staff allocation to the same requested grain and period,
    # returning the efficiency measures used to explain the allocation.
    assert "INNER JOIN delivery_metrics ON delivery_metrics.team=selected.delivery_team AND delivery_metrics.story_points > 0" in backend
    assert "time_grain={sql_lit(grain)} AND dimension_type='team' AND period_start={sql_lit(period)}" in backend
    assert "story_points_per_person" in backend
    assert "count(DISTINCT selected.employee_id)::numeric AS fte" in backend

    response = client.get('/api/workforce?grain=month')
    if response.status_code == 200:
        for team in response.get_json()['teams']:
            assert float(team['story_points']) > 0
            assert team['throughput'] is not None
            assert team['defect_rate'] is not None


def test_given_a_workforce_excel_upload_when_a_person_is_added_or_corrected_then_the_template_incremental_import_and_audit_history_are_available():
    page = (ROOT / 'templates' / 'workforce.html').read_text()
    source = (ROOT / 'static' / 'workforce.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    schema = (ROOT / 'meeting_schema.sql').read_text()

    # Given an HR/account worksheet, the page offers both template-led and
    # drag-and-drop entry points, then renders the retained audit trail.
    assert 'href="/api/workforce/template"' in page
    assert 'id="workforce-dropzone"' in page and 'id="workforce-file"' in page
    assert 'id="import-history-rows"' in page
    assert "event.dataTransfer.files[0]" in source
    assert "fetch('/api/workforce/import',{method:'POST',body})" in source
    assert "fetch('/api/workforce/import-history'" in source
    # When a row has the same employee and monthly effective date, the import
    # updates that individual snapshot and records every changed field.
    assert "assignment_key = (employee_id, str(month))" in backend
    assert "sheets.get('员工账户导入')" in backend
    assert "workforce_import_batches" in backend and "workforce_update_logs" in backend
    assert "@app.post('/api/workforce/import')" in backend
    assert "@app.get('/api/workforce/import-history')" in backend
    assert "@app.get('/api/workforce/template')" in backend
    assert 'CREATE TABLE IF NOT EXISTS workforce_import_batches' in schema
    assert 'CREATE TABLE IF NOT EXISTS workforce_update_logs' in schema
    assert 'workforce_simulated_change_history_202604' in schema


def test_given_a_multimodal_knowledge_input_when_it_is_submitted_then_original_evidence_ai_structure_and_vector_ingestion_share_one_pipeline():
    page = (ROOT / 'templates' / 'knowledge_graph.html').read_text()
    source = (ROOT / 'static' / 'knowledge_graph.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    llm = (ROOT / 'llm_insights.py').read_text()

    assert '富文本写作' in page and '语音知识' in page and '网页采集' in page and '文件解析' in page
    assert 'id="rich-content"' in page and 'id="file-drop"' in page
    assert 'data-ingest-tab' in page and 'data-ingest-panel' in page
    assert "'/api/knowledge-graph/refine'" in source
    assert 'event.dataTransfer.files' in source and 'SpeechRecognition' in source
    assert 'def structure_knowledge' in backend and 'def web_page_text' in backend
    assert "@app.post('/api/knowledge-graph/refine')" in backend
    assert "'ai_structure_mode':ai_mode" in backend
    assert "context.get('assessment_kind') == 'knowledge_ingestion'" in llm
    assert '原始内容' in llm and '可检索知识' in llm


def test_given_a_pmo_retrospective_when_a_manager_uploads_reviews_and_summarizes_it_then_the_evidence_governance_loop_is_auditable():
    page = (ROOT / 'templates' / 'retrospectives.html').read_text()
    source = (ROOT / 'static' / 'retrospectives.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    llm = (ROOT / 'llm_insights.py').read_text()

    # Given a retrospective, the PMO can scope it and send its original meeting
    # record through the same structured knowledge pipeline used by the graph.
    assert 'id="retro-upload"' in page and 'name="file"' in page
    assert 'id="retro-file-drop"' in page and 'id="retro-open-count"' in page
    assert '选择本次需要复盘的候选事项' in page and '推进状态与验证' in page and '归档纪要并形成结论' in page
    assert 'data-wizard-step="1"' in page and 'data-wizard-step="2"' in page and 'data-wizard-step="3"' in page
    assert page.count('data-wizard-next') >= 3 and 'id="wizard-selection-notice"' in page
    assert "knowledge_content_from_file(file)" in backend
    assert "structure_knowledge(title, raw, 'PMO 复盘会议纪要')" in backend
    assert "make_document('pmo_retrospective'" in backend
    assert "save_knowledge_documents([document])" in backend
    # When an action is still open, the page sends every lifecycle change back
    # through the canonical risk-action transition endpoint instead of owning a second state machine.
    assert "fetch(`/api/risk-actions/${encodeURIComponent(itemId)}/transition`" in source
    assert "submit_validation" in source and "close" in source
    assert 'syncUploadContext()' in source and "fileDrop.addEventListener('drop'" in source
    assert 'retroState.selected' in source and 'action_ids:[...retroState.selected]' in source
    # A retrospective may also be used to archive a learning record without an
    # open governance item, so navigation itself must remain non-blocking.
    assert 'function syncCandidateSelection()' in source
    assert '当前未选择候选事项；可继续补充纪要或生成不含治理事项的复盘材料。' in source
    assert 'function advanceWizard(event)' in source
    assert 'event.preventDefault()' in source
    assert "setRetrospectiveStep(Math.min(3,retroState.step+1))" in source
    # Then the organization material has its own model template, deterministic
    # fallback, range filters, and is saved as a reusable knowledge asset.
    assert "assessment_kind':'retrospective_summary'" in backend
    assert "make_document('pmo_retrospective_summary'" in backend
    assert "retrospective_documents(filters, include_content=True)" in backend
    assert "context.get('assessment_kind') == 'retrospective_summary'" in llm
    assert '阶段概览；共性主题与待验证根因；治理事项闭环' in llm
    assert '管理层行动建议：优先推动开放事项' in llm


def test_given_a_filtered_retrospective_scope_when_a_pmo_generates_a_phase_material_then_it_uses_the_specialized_contract_and_persists_the_result(monkeypatch):
    saved, captured = [], {}
    filters = {'scope':'delivery','team':'团队 A','project':'项目 P','assignee':'','status':'','start':'2026-03','end':'2026-04'}
    def fake_analyze(context):
        captured['context'] = context
        return {'mode':'fallback','text':'阶段材料','warning':'规则解读'}
    monkeypatch.setattr(web_app, 'retrospective_filters', lambda _source: filters)
    monkeypatch.setattr(web_app, 'retrospective_documents', lambda _filters, include_content: [{'title':'复盘纪要','metadata':{'scope':'delivery','period':'2026-04'}, 'content':'原始事实'}])
    monkeypatch.setattr(web_app, 'retrospective_actions', lambda _filters, open_only: [{'title':'待验证事项','governance_status':'pending_validation'}])
    monkeypatch.setattr(web_app, 'analyze', fake_analyze)
    monkeypatch.setattr(web_app, 'save_knowledge_documents', lambda documents: saved.extend(documents))

    response = web_app.app.test_client().post('/api/retrospectives/summary', json={'scope':'delivery','persist':True})

    assert response.status_code == 200
    assert captured['context']['assessment_kind'] == 'retrospective_summary'
    assert captured['context']['scope'] == filters
    assert response.get_json()['source_counts'] == {'retrospectives':1, 'governance_actions':1}
    assert response.get_json()['analysis_mode'] == 'algorithm'
    assert response.get_json()['analysis_label'] == '算法与受控事实解析'
    assert len(saved) == 1 and saved[0]['source_type'] == 'pmo_retrospective_summary'


def test_given_a_retrospective_summary_request_when_analysis_or_knowledge_persistence_fails_then_the_api_never_returns_an_html_error_page(monkeypatch):
    filters = {'scope':'organization','team':'','project':'','assignee':'','status':'','start':'','end':''}
    monkeypatch.setattr(web_app, 'retrospective_filters', lambda _source: filters)
    monkeypatch.setattr(web_app, 'retrospective_documents', lambda *_args, **_kwargs: [])
    monkeypatch.setattr(web_app, 'retrospective_actions', lambda *_args, **_kwargs: [])
    monkeypatch.setattr(web_app, 'analyze', lambda _context: {'mode':'fallback','text':'算法结论','warning':'模型不可用'})
    monkeypatch.setattr(web_app, 'save_knowledge_documents', lambda _documents: (_ for _ in ()).throw(RuntimeError('vector store unavailable')))

    response = web_app.app.test_client().post('/api/retrospectives/summary', json={'persist':True})

    assert response.status_code == 200
    assert response.is_json and response.get_json()['analysis'] == '算法结论'
    assert response.get_json()['analysis_mode'] == 'algorithm'
    assert '未能写入知识库' in response.get_json()['persistence_warning']

    monkeypatch.setattr(web_app, 'analyze', lambda _context: (_ for _ in ()).throw(RuntimeError('analysis unavailable')))
    response = web_app.app.test_client().post('/api/retrospectives/summary', json={'persist':False})

    assert response.status_code == 500
    assert response.is_json and '复盘结论生成失败' in response.get_json()['error']


def test_given_the_delivery_coupled_workforce_simulation_when_staffing_is_regenerated_then_headcount_and_monthly_rotation_follow_the_requested_organization_trajectory():
    import simulate_workforce
    from datetime import date

    assert simulate_workforce.organizational_headcount(date(2024, 1, 1)) == 300
    assert simulate_workforce.organizational_headcount(date(2024, 12, 1)) == 600
    assert simulate_workforce.organizational_headcount(date(2026, 1, 1)) == 200
    source = (ROOT / 'simulate_workforce.py').read_text()
    assert "if month.year >= 2025" in source
    assert "desired_rate = 0.10 + (month.month % 6) / 100" in source
    assert 'Preserve people in their existing team first' in source
    assert 'allocate_team_capacity(signals, organizational_headcount(month))' in source
    assert '0.70 * targets[team] + 0.30 * previous.get(team, 0)' in source


@pytest.mark.parametrize(('route', 'expectation'), PAGES.items())
def test_given_a_workspace_page_when_a_user_opens_it_then_the_full_application_shell_is_available(route, expectation):
    response = web_app.app.test_client().get(route)
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert expectation['title'] in body
    assert 'class="sidebar"' in body
    assert 'data-theme-choice="light"' in body
    assert 'data-theme-choice="dark"' in body
    assert 'href="/ai-admin"' in body
    assert expectation['script'] in body
    navigation = (ROOT / 'static' / 'theme.js').read_text()
    for navigation_route in NAVIGATION_ROUTES:
        assert f"['{navigation_route}'" in navigation


def test_given_the_delivery_dashboard_when_the_governance_api_is_missing_then_primary_metrics_remain_the_required_render_path():
    source = (ROOT / 'static' / 'dashboard.js').read_text()

    assert 'const data = await get(`/api/metrics?${params}`);' in source
    assert 'const governance = await get(`/api/dashboard-governance?${params}`);' in source
    assert 'renderGovernanceUnavailable(error);' in source
    assert '核心交付效能数据仍可正常查看' in source
    assert 'if (!element) return;' in source
    assert 'const [data, governance] = await Promise.all' not in source


def test_given_the_cross_team_ranking_page_when_rendered_then_it_has_no_time_trend_and_ranks_by_metric_direction():
    page = (ROOT / 'templates' / 'comparison.html').read_text()
    source = (ROOT / 'static' / 'comparison.js').read_text()

    assert '时间演进' not in page
    assert 'trend-chart' not in page
    assert 'ai-trend' not in page
    assert 'chartTrend' not in source
    assert 'const trend =' not in source
    assert 'meta.highIsBetter ? asNumber(right[key]) - asNumber(left[key]) : asNumber(left[key]) - asNumber(right[key])' in source
    assert 'const chartRows = [...ordered].reverse();' in source


def test_given_the_sa_ranking_when_rendered_then_personal_names_are_masked_and_portfolio_observations_are_visible():
    page = (ROOT / 'templates' / 'sa_rankings.html').read_text()
    source = (ROOT / 'static' / 'sa_rankings.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert 'architect-cards' in page and 'CMMI 量化观察' in page
    assert 'architect-detail' in page and 'architect-detail-rows' in page
    assert 'sa_rankings.css' in page
    assert "const maskName =" in source
    assert 'function showArchitectDetail' in source and 'architectDetail.showModal()' in source
    assert 'team_count' in source and 'meeting_count' in source and 'cmmi_quantitative_score' in source
    assert 'team_observations AS' in backend and "assignment.sa_name" in backend
    assert '"portfolios":portfolio_teams' in backend
    assert 'data.portfolios?.[row.entity_name]' in source
    assert 'SELECT DISTINCT assignment.sa_name, assignment.delivery_team' in backend
    assert 'seen_assignments = set()' in backend
    assert "response.headers['Cache-Control'] = 'no-store, max-age=0'" in backend
    assert "{ cache: 'no-store' }" in source


def test_given_theme_sensitive_graph_and_admin_controls_when_rendered_then_they_use_explicit_contrast_tokens():
    graph = (ROOT / 'static' / 'knowledge_graph.js').read_text()
    theme = (ROOT / 'static' / 'theme.css').read_text()
    insights = (ROOT / 'static' / 'ai_insights.css').read_text()

    assert 'borderColor: theme.surface' in graph
    assert "document.body.dataset.theme === 'dark' ? '#63777d'" in graph
    assert 'body[data-theme="light"] .model-fields select{background:var(--surface);color:var(--text)}' in theme
    assert 'body[data-theme="light"] #team-rows tr:hover{background:#e3f1ef}' in insights


def test_given_a_stale_or_incomplete_cmmi_batch_when_polled_then_the_button_is_reenabled_instead_of_polling_forever():
    source = (ROOT / 'static' / 'cmmi_assessment.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert "if (batch.status === 'failed')" in source
    assert source.count('sessionStorage.removeItem(jobStorageKey()); stopJobPolling();') >= 2
    assert "count(j.job_id) AS job_count" in backend
    assert "if jobs != total:" in backend
    assert '批次任务不完整' in backend


def test_given_an_admin_operator_when_opening_stella_control_plane_then_queue_token_workflow_and_model_controls_are_explainable_and_actionable():
    page = (ROOT / 'templates' / 'ai_admin.html').read_text()
    source = (ROOT / 'static' / 'ai_admin.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert '队列系统监视' in page and 'Token 消耗与调用审计' in page and '智能体工作流中心' in page and '大模型配置' in page
    assert 'id="queue-rows"' in page and 'id="usage-feature-chart"' in page and 'id="usage-daily-chart"' in page
    assert 'id="model-profile-dialog"' in page and 'id="workflow-dialog"' in page
    assert '/api/admin/queues' in source and 'queueAction' in source and 'window.setInterval(loadQueues,5000)' in source
    assert 'showWorkflow' in source and '/api/admin/agent-workflows/' in source
    assert "@app.get('/api/admin/queues')" in backend
    assert "@app.post('/api/admin/queues/<queue_type>/<job_id>/<action>')" in backend
    assert "@app.get('/api/admin/agent-workflows/<workflow_id>')" in backend
    assert "'knowledge_ingestion'" in backend and "'knowledge_relationship_rebuild'" in backend and "'cmmi_pa_screening'" in backend


def test_given_token_audit_records_when_an_admin_views_usage_then_they_are_grouped_by_feature_and_new_calls_are_attributed_to_the_correct_workflow():
    backend = (ROOT / 'app.py').read_text()
    insights = (ROOT / 'llm_insights.py').read_text()
    audit = (ROOT / 'ai_audit.py').read_text()

    assert 'GROUP BY 1 ORDER BY tokens DESC, feature_code' in backend
    assert "'knowledge_relationship_rebuild':'knowledge_relationship_rebuild'" in insights
    assert "'meeting_cmmi':'cmmi_pa_screening'" in insights
    assert "workflow_map" in audit and "'cmmi_pa_screening'" in audit


def test_given_a_model_profile_when_its_secret_is_saved_then_the_admin_receives_only_non_secret_profile_metadata(tmp_path, monkeypatch):
    import llm_insights
    config_path = tmp_path / 'llm_config.json'
    monkeypatch.setenv('LLM_CONFIG_PATH', str(config_path))
    monkeypatch.delenv('LLM_MODEL', raising=False)
    monkeypatch.delenv('LLM_BASE_URL', raising=False)
    monkeypatch.delenv('LLM_API_KEY', raising=False)

    settings = llm_insights.save_model_profile({'id':'gemma_prod','name':'Gemma 生产','model':'gemma4:31b-it-q8_0','base_url':'http://model/api','api_key':'super-secret','activate':True})

    assert settings['model'] == 'gemma4:31b-it-q8_0'
    assert settings['profiles'][0]['has_api_key'] is True
    assert 'api_key' not in settings['profiles'][0]
    assert 'super-secret' not in str(settings)


def test_given_a_cmmi_batch_when_created_then_all_period_jobs_are_persisted_before_the_worker_starts(monkeypatch):
    statements = []

    def fixture_query(sql):
        statements.append(sql)
        return [{'period_start': '2026-03-01'}, {'period_start': '2026-04-01'}] if 'SELECT DISTINCT period_start' in sql else []

    class Queue:
        def __init__(self): self.items = []
        def put(self, value): self.items.append(value)

    queue = Queue()
    monkeypatch.setattr(web_app, 'query', fixture_query)
    monkeypatch.setattr(web_app, 'CMMI_JOB_QUEUE', queue)
    monkeypatch.setattr(web_app, 'CMMI_WORKER_STARTED', True)

    _, total = web_app.enqueue_cmmi_batch('month', 'team')

    assert total == 2
    assert len(queue.items) == 2
    assert len(statements) == 2
    assert 'BEGIN;' in statements[1] and 'COMMIT;' in statements[1]
    assert 'INSERT INTO meeting_cmmi_assessment_jobs' in statements[1]


def test_given_a_flask_restart_when_a_cmmi_batch_has_persisted_queued_work_then_the_worker_restores_only_active_jobs(monkeypatch):
    """BDD: a queued monthly PA screening survives a process restart."""
    statements = []

    def fixture_query(sql):
        statements.append(sql)
        return [{'job_id': 'cmmi_waiting_1'}, {'job_id': 'cmmi_waiting_2'}]

    class Queue:
        def __init__(self): self.items = []
        def put(self, value): self.items.append(value)

    queue = Queue()
    monkeypatch.setattr(web_app, 'query', fixture_query)
    monkeypatch.setattr(web_app, 'CMMI_JOB_QUEUE', queue)
    monkeypatch.setattr(web_app, 'CMMI_WORKER_STARTED', True)

    recovered = web_app.recover_pending_cmmi_jobs()

    assert recovered == 2
    assert queue.items == ['cmmi_waiting_1', 'cmmi_waiting_2']
    assert "j.status='running'" in statements[0]
    assert "j.status='queued'" in statements[2]
    assert "'cancelled'" in statements[2]


def test_given_the_cross_team_ranking_when_a_user_compares_teams_then_delivery_communication_and_cmmi_observations_share_one_view():
    page = (ROOT / 'templates' / 'comparison.html').read_text()
    source = (ROOT / 'static' / 'comparison.js').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert 'data-metric="communication"' in page
    assert 'data-metric="cmmi_quantitative"' in page
    assert "communication: { key: 'meeting_count'" in source
    assert "cmmi_quantitative: { key: 'cmmi_quantitative_score'" in source
    assert "FROM meeting_records" in backend
    assert "FROM cmmi_communication_evidence" in backend
    assert '不代表 CMMI 成熟度或能力评级' in page


def test_given_the_comparison_api_when_team_records_are_loaded_then_communication_and_quantitative_observations_are_returned(monkeypatch):
    def fixture_query(sql):
        assert "meeting_metrics AS" in sql
        assert "communication_evidence AS" in sql
        return [{
            'period_start': '2026-04-01', 'period_label': '2026-04', 'team': '团队 A',
            'throughput': '12.5', 'defects': '1.2', 'meeting_count': '5', 'meeting_hours': '3.5',
            'cmmi_quantitative_score': '4.1', 'communication_evidence_count': '2',
            'communication_avg': '4', 'cmmi_quantitative_avg': '4.0',
        }]
    monkeypatch.setattr(web_app, 'query', fixture_query)

    response = web_app.app.test_client().get('/api/comparison?grain=month')
    body = response.get_json()

    assert response.status_code == 200
    assert body['records'][0]['meeting_count'] == '5'
    assert body['records'][0]['cmmi_quantitative_score'] == '4.1'
    assert body['records'][0]['communication_evidence_count'] == '2'
    assert '不代表 CMMI 成熟度或能力评级' in body['cmmi_notice']


def test_given_real_deliverable_evidence_when_the_asset_board_loads_then_distribution_and_dated_trend_data_are_available(monkeypatch):
    def fixture_query(sql):
        if 'average_completeness_score' in sql:
            return [{'asset_count': '8', 'average_completeness_score': '4.2', 'average_traceability_score': '4.1', 'reviewed_count': '6', 'current_baseline_count': '2'}]
        if 'artifact_name, artifact_type' in sql:
            return []
        if "coalesce(nullif(artifact_type,''), '未分类')" in sql:
            return [{'name': '架构设计', 'value': '4'}]
        if "coalesce(nullif(project,''), '未归属项目集')" in sql:
            return [{'name': '项目集 A', 'value': '3'}]
        if "coalesce(nullif(review_status,''), '未标记')" in sql:
            return [{'name': '已评审', 'value': '6'}]
        if "date_trunc('month', evidence_date)" in sql:
            return [{'period_start': '2026-04-01', 'period_label': '2026-04', 'added_count': '3'}]
        return []
    monkeypatch.setattr(web_app, 'query', fixture_query)

    response = web_app.app.test_client().get('/api/knowledge-assets')
    body = response.get_json()
    page = (ROOT / 'templates' / 'knowledge_assets.html').read_text()
    source = (ROOT / 'static' / 'knowledge_assets.js').read_text()

    assert response.status_code == 200
    assert body['distributions']['type'][0]['name'] == '架构设计'
    assert body['trend'][0]['period_label'] == '2026-04'
    assert 'asset-type-chart' in page and 'echarts.min.js' in page
    assert 'asset-cmmi-chart' in page and '项目集贡献分布' in page
    assert 'renderDonut' in source and 'renderTrend' in source and 'cmmi_domain' in source
    assert 'source_date_known=true' in (ROOT / 'app.py').read_text()
    assert "'MPA', '过程资产管理'" in (ROOT / 'app.py').read_text()


def test_given_completed_delivery_when_the_dashboard_loads_then_monthly_throughput_preserves_story_and_technical_mix(monkeypatch):
    monkeypatch.setattr(web_app, 'selection', lambda: ('month', 'all', '全部', []))
    def fixture_query(sql):
        assert 'resolved_at IS NOT NULL' in sql
        assert "source_type IN ('story','technical_request')" in sql
        return [{'period_start': '2026-04-01', 'period_label': '2026-04', 'story_completed': '12', 'technical_completed': '4',
                 'completed_total': '16', 'story_share_percent': '75', 'technical_share_percent': '25'}]
    monkeypatch.setattr(web_app, 'query', fixture_query)

    response = web_app.app.test_client().get('/api/dashboard-delivery-mix?grain=month&dimension=all&value=%E5%85%A8%E9%83%A8')
    page = (ROOT / 'templates' / 'dashboard.html').read_text()
    source = (ROOT / 'static' / 'dashboard.js').read_text()

    assert response.status_code == 200
    assert response.get_json()['periods'][0]['story_share_percent'] == '75'
    assert 'delivery-mix-chart' in page and 'ai-delivery-mix' in page
    assert "name: '故事'" in source and "name: '技术需求'" in source
    assert 'dashboard-plan-completion' not in source
    assert '#delivery-mix-chart{width:100%;height:100%}' in (ROOT / 'static' / 'dashboard_governance.css').read_text()


def test_given_an_older_template_when_an_optional_chart_action_is_not_present_then_shared_ai_binding_is_a_noop():
    source = (ROOT / 'static' / 'ai_insights.js').read_text()

    assert 'if (!button) return;' in source


def test_given_the_current_backend_when_the_governance_trend_is_requested_then_its_api_contract_is_available(monkeypatch):
    monkeypatch.setattr(web_app, 'selection', lambda: ('month', 'all', '全部', []))
    def fixture_query(sql):
        if 'FROM metric_eav' in sql:
            return [{'period_start': '2026-04-01', 'period_label': '2026-04', 'throughput': '12.5', 'defects': '1.2'}]
        if 'FROM meeting_metric_eav' in sql:
            return [{'period_start': '2026-04-01', 'meeting_count': '8'}]
        if 'source_date_known=true' in sql:
            return []
        if 'source_date_known=false' in sql:
            return [{'asset_count': '40'}]
        return []
    monkeypatch.setattr(web_app, 'query', fixture_query)
    response = web_app.app.test_client().get('/api/dashboard-governance?grain=month&dimension=all&value=%E5%85%A8%E9%83%A8')

    assert response.status_code == 200


def test_given_quarter_or_year_dashboard_grain_when_governance_is_requested_then_monthly_assets_are_aggregated_to_that_grain(monkeypatch):
    selected = {'grain': 'quarter'}
    monkeypatch.setattr(web_app, 'selection', lambda: (selected['grain'], 'all', '全部', []))

    def fixture_query(sql):
        if 'meeting_metric_eav' in sql:
            assert "time_grain='quarter'" in sql
            return [{'period_start': '2026-04-01', 'meeting_count': '18'}]
        if 'FROM metric_eav' in sql:
            assert "time_grain='quarter'" in sql
            return [{'period_start': '2026-04-01', 'period_label': '2026 Q2', 'throughput': '24', 'defects': '8'}]
        if 'date_trunc' in sql and 'cmmi_deliverable_evidence' in sql:
            assert "date_trunc('quarter', evidence_date)" in sql
            return [{'period_start': '2026-04-01', 'asset_count': '6'}]
        if 'source_date_known=false' in sql:
            return [{'asset_count': '40'}]
        return []

    monkeypatch.setattr(web_app, 'query', fixture_query)
    response = web_app.app.test_client().get('/api/dashboard-governance?grain=quarter&dimension=all&value=%E5%85%A8%E9%83%A8')
    payload = response.get_json()

    assert response.status_code == 200
    assert payload['grain'] == 'quarter'
    assert payload['periods'][0]['meeting_count'] == '18'
    assert payload['periods'][0]['dated_asset_cumulative'] == 6
    assert '月度数据按季度聚合' in payload['asset_note']
    body = response.get_json()
    assert {'periods', 'asset_note', 'scope_label'} <= body.keys()


@pytest.mark.parametrize(('asset', 'marker'), (
    ('static/theme.js', 'themechange'),
    ('static/dashboard.js', 'renderGovernanceUnavailable'),
    ('static/comparison.js', 'echarts'),
    ('static/sa_rankings.js', 'echarts'),
    ('static/meetings.js', 'echarts'),
    ('static/knowledge_assets.js', '/api/knowledge-assets'),
    ('static/knowledge_graph.js', '/api/knowledge-graph'),
    ('static/cmmi_assessment.js', '/api/meetings/cmmi-assessment'),
    ('static/ai_admin.js', '/api/admin/llm-usage'),
))
def test_given_a_page_module_when_built_then_its_required_client_contract_is_present(asset, marker):
    assert marker in (ROOT / asset).read_text()


def test_given_the_ops_ticket_analysis_page_when_opened_then_each_operational_chart_has_stella_interpretation():
    template = (ROOT / 'templates' / 'ops_tickets.html').read_text()
    source = (ROOT / 'static' / 'ops_tickets.js').read_text()
    styles = (ROOT / 'static' / 'ops_tickets.css').read_text()

    for chart_id in ('ai-ops-trend', 'ai-ops-category', 'ai-ops-groups', 'ai-ops-status'):
        assert chart_id in template
    assert 'bindChartInsight' in source
    assert "assessment_kind:'ops_ticket_analysis'" in source
    assert "categoryChart.on('click'" in source
    assert "groupChart.on('click'" in source
    assert 'statusChart.on(\'click\'' in source
    assert '.ops-grid' in styles and '.ops-kpis' in styles


def test_given_system_knowledge_when_relation_rebuild_is_requested_then_stella_judges_auditable_cross_source_links():
    page = (ROOT / 'templates' / 'knowledge_graph.html').read_text()
    source = (ROOT / 'static' / 'knowledge_graph.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    schema = (ROOT / 'meeting_schema.sql').read_text()
    prompt = (ROOT / 'llm_insights.py').read_text()

    assert 'AI 重组语义关系' in page
    assert '/api/knowledge-graph/relation-jobs' in source
    assert 'knowledge_relationship_rebuild' in backend and 'knowledge_relationship_rebuild' in prompt
    assert 'to_knowledge_id' in schema and 'confidence' in schema and "method='llm'" in backend
    assert "ON CONFLICT (knowledge_id) DO UPDATE" in backend


def test_given_ai_relation_rebuild_when_started_then_progress_is_persisted_and_recovered_from_a_background_job():
    backend = (ROOT / 'app.py').read_text()
    schema = (ROOT / 'meeting_schema.sql').read_text()
    source = (ROOT / 'static' / 'knowledge_graph.js').read_text()
    styles = (ROOT / 'static' / 'knowledge_graph.css').read_text()
    assert 'CREATE TABLE IF NOT EXISTS knowledge_relation_jobs' in schema
    assert 'KNOWLEDGE_RELATION_QUEUE' in backend and 'knowledge_relation_worker' in backend
    assert "@app.post('/api/knowledge-graph/relation-jobs')" in backend
    assert "@app.get('/api/knowledge-graph/relation-jobs/latest')" in backend
    assert 'relation-progress-bar' in source and 'pollRelationJob' in source
    assert '.relation-progress' in styles


def test_given_a_knowledge_document_when_viewed_then_the_user_can_open_its_full_content_or_delete_it_from_the_retrieval_workbench():
    page = (ROOT / 'templates' / 'knowledge_graph.html').read_text()
    source = (ROOT / 'static' / 'knowledge_graph.js').read_text()
    styles = (ROOT / 'static' / 'knowledge_graph.css').read_text()
    backend = (ROOT / 'app.py').read_text()

    assert 'id="knowledge-tree"' not in page and 'id="knowledge-detail"' in page
    assert 'id="knowledge-search"' in page and 'id="source-facets"' in page
    assert 'id="delete-knowledge"' in page
    assert 'function renderFacets' in source and 'function openKnowledge' in source
    assert "method:'DELETE'" in source and '/api/knowledge-graph/documents/' in source
    assert "@app.delete('/api/knowledge-graph/documents/<knowledge_id>')" in backend
    assert 'DELETE FROM knowledge_graph_edges WHERE from_knowledge_id' in backend
    assert '.knowledge-workbench' in styles and '.knowledge-detail' in styles


def test_given_a_c_or_b_endpoint_when_ops_data_is_requested_then_eav_trend_and_fact_breakdowns_share_that_endpoint_scope(monkeypatch):
    statements = []
    def fake_query(sql):
        statements.append(sql)
        if 'SELECT to_char' in sql:
            return [{'label':'2026-01'}]
        if 'metric_key, metric_value' in sql:
            return [{'metric_key':'ticket_count','metric_value':'10'}]
        if 'period_label, period_start' in sql:
            return [{'period_label':'2026-01','period_start':'2026-01-01','ticket_count':'10','resolved_count':'8','overdue_rate':'4'}]
        if 'coalesce(nullif(category_1' in sql:
            return [{'name':'告警','value':'6','overdue_count':'1'}]
        if 'coalesce(nullif(resolution_group' in sql:
            return [{'name':'平台组','ticket_count':'10','overdue_count':'1','active_count':'2'}]
        if 'coalesce(nullif(status' in sql:
            return [{'name':'已解决','value':'8','overdue_count':'0'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    response = web_app.app.test_client().get('/api/ops-tickets?endpoint=C%E7%AB%AF')
    assert response.status_code == 200
    assert response.get_json()['endpoint'] == 'C端'
    assert any("dimension_type='endpoint'" in statement and "dimension_value='C端'" in statement for statement in statements)
    assert any("endpoint='C端'" in statement for statement in statements if 'FROM ops_tickets' in statement)


def test_given_the_devops_ticket_analysis_page_when_opened_then_each_chart_has_stella_interpretation_and_real_source_contracts():
    template = (ROOT / 'templates' / 'devops_tickets.html').read_text()
    source = (ROOT / 'static' / 'devops_tickets.js').read_text()
    importer = (ROOT / 'load_devops_tickets.py').read_text()
    schema = (ROOT / 'meeting_schema.sql').read_text()

    for chart_id in ('ai-devops-trend', 'ai-devops-environment', 'ai-devops-assignee', 'ai-devops-status'):
        assert chart_id in template
    assert "assessment_kind:'devops_ticket_analysis'" in source
    assert 'environmentChart.on' in source and 'assigneeChart.on' in source and 'statusChart.on' in source
    assert "pd.read_html(path, encoding='utf-8')" in importer
    assert 'CREATE TABLE IF NOT EXISTS devops_tickets' in schema
    assert 'CREATE TABLE IF NOT EXISTS devops_ticket_eav' in schema
    assert 'refresh_devops_ticket_eav' in schema


def test_given_a_devops_issue_type_when_data_is_requested_then_eav_trend_and_fact_breakdowns_share_that_type_scope(monkeypatch):
    statements = []
    def fake_query(sql):
        statements.append(sql)
        if 'SELECT to_char' in sql:
            return [{'label':'2026-04'}]
        if 'metric_key, metric_value' in sql:
            return [{'metric_key':'ticket_count','metric_value':'12'}]
        if 'period_label, period_start' in sql:
            return [{'period_label':'2026-04','period_start':'2026-04-01','ticket_count':'12','completed_count':'10','active_count':'2','avg_resolution_hours':'16'}]
        if 'coalesce(nullif(environment' in sql:
            return [{'name':'UAT测试环境','value':'7','active_count':'1'}]
        if 'coalesce(nullif(assignee' in sql:
            return [{'name':'张三','ticket_count':'12','active_count':'2','critical_count':'1'}]
        if 'coalesce(nullif(status' in sql:
            return [{'name':'Done','value':'10','critical_count':'1'}]
        return []
    monkeypatch.setattr(web_app, 'query', fake_query)
    response = web_app.app.test_client().get('/api/devops-tickets?issue_type=DevOps%E5%8F%91%E5%B8%83%E5%B7%A5%E5%8D%95')
    assert response.status_code == 200
    assert response.get_json()['issue_type'] == 'DevOps发布工单'
    assert any("dimension_type='issue_type'" in statement and "dimension_value='DevOps发布工单'" in statement for statement in statements)
    assert any("issue_type='DevOps发布工单'" in statement for statement in statements if 'FROM devops_tickets' in statement)


def test_given_the_cab_release_governance_page_when_opened_then_each_chart_has_stella_and_cab_source_contracts():
    page = (ROOT / 'templates' / 'cab_releases.html').read_text()
    source = (ROOT / 'static' / 'cab_releases.js').read_text()
    schema = (ROOT / 'meeting_schema.sql').read_text()
    importer = (ROOT / 'load_cab_releases.py').read_text()
    for chart_id in ('ai-cab-trend', 'ai-cab-category', 'ai-cab-team', 'ai-cab-approval'):
        assert chart_id in page
    assert "assessment_kind:'cab_release_governance'" in source
    assert 'CREATE TABLE IF NOT EXISTS cab_release_tickets' in schema
    assert 'refresh_cab_release_ticket_eav' in schema
    assert "pd.read_excel(SOURCE,dtype=object)" in importer


def test_given_a_knowledge_refresh_request_when_started_then_it_is_a_persistent_background_job_with_visible_progress_on_every_source_page():
    backend = (ROOT / 'app.py').read_text()
    schema = (ROOT / 'meeting_schema.sql').read_text()
    shared = (ROOT / 'static' / 'knowledge_refresh.js').read_text()
    theme = (ROOT / 'static' / 'theme.js').read_text()
    styles = (ROOT / 'static' / 'theme.css').read_text()

    assert 'CREATE TABLE IF NOT EXISTS knowledge_refresh_jobs' in schema
    assert 'KNOWLEDGE_REFRESH_QUEUE' in backend and 'knowledge_refresh_worker' in backend
    assert "@app.post('/api/knowledge-refresh/jobs')" in backend
    assert "@app.get('/api/knowledge-refresh/jobs/latest')" in backend
    assert 'setInterval' in shared and 'knowledge-refresh-progress' in shared
    assert "'sync-system':'system'" in theme and "'sync-cab':'cab'" in theme
    assert '.knowledge-refresh-button' in styles and '.knowledge-refresh-state' in styles
    for template in ('ops_tickets.html', 'devops_tickets.html'):
        body = (ROOT / 'templates' / template).read_text()
        assert 'data-knowledge-refresh-status' in body and 'knowledge_refresh.js' in body


def test_given_an_unstructured_metric_file_when_the_data_agent_maps_and_previews_it_then_only_a_constrained_eav_plan_can_be_confirmed(monkeypatch):
    source = (ROOT / 'static' / 'ai_admin.js').read_text()
    backend = (ROOT / 'app.py').read_text()
    llm = (ROOT / 'llm_insights.py').read_text()
    calls = []

    monkeypatch.setattr(web_app, 'analyze', lambda _context: {'mode':'fallback', 'text':'规则映射', 'warning':'模型关闭'})
    monkeypatch.setattr(web_app, 'query', lambda sql: calls.append(sql) or [])
    web_app.DATA_AGENT_BATCHES.clear()

    response = web_app.app.test_client().post('/api/admin/data-agent/analyze', data={
        'file': (io.BytesIO('月份,交付团队,指标,数值\n2026-04,团队 A,release_lead_time,12.5\n无效,团队 B,release_lead_time,9\n2026-05,团队 C,release_lead_time,NaN'.encode()), 'external_metrics.csv')
    }, content_type='multipart/form-data')

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['analysis_mode'] == 'algorithm'
    assert payload['mapping']['period_column'] == '月份'
    assert payload['mapping']['metric_value_column'] == '数值'
    assert payload['summary']['valid_rows'] == 1 and payload['summary']['rejected_rows'] == 2

    preview = web_app.app.test_client().post('/api/admin/data-agent/preview', json={'batch_id':payload['batch_id'], 'mapping':{
        'period_column':'月份', 'team_column':'交付团队', 'metric_key_column':'指标', 'metric_value_column':'数值',
        'dimension_type':'team', 'time_grain':'month', 'unexpected':'window.alert(1)'
    }})
    assert preview.status_code == 200 and 'unexpected' not in preview.get_json()['mapping']

    confirmed = web_app.app.test_client().post('/api/admin/data-agent/confirm', json={'batch_id':payload['batch_id'], 'mapping':preview.get_json()['mapping']})
    assert confirmed.status_code == 200 and confirmed.get_json()['imported_count'] == 1
    assert any('metric_import_eav' in statement for statement in calls)
    assert '@app.post(\'/api/admin/data-agent/analyze\')' in backend
    assert 'DATA_AGENT_BATCH_TTL_SECONDS' in backend and '不执行模型生成的任意脚本' in source
    assert "context.get('assessment_kind') == 'data_import_mapping'" in llm and 'data_import_mapping' in llm


def test_given_a_requirement_ledger_when_stella_imports_it_then_missing_governance_scope_is_asked_and_required_before_confirmation(monkeypatch):
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    template = (ROOT / 'templates' / 'stella_research.html').read_text()
    calls = []
    monkeypatch.setattr(web_app, 'analyze', lambda _context: {'mode':'fallback', 'text':'规则映射', 'warning':'模型关闭'})
    monkeypatch.setattr(web_app, 'query', lambda sql: calls.append(sql) or [])
    web_app.DATA_AGENT_BATCHES.clear()

    response = web_app.app.test_client().post('/api/admin/data-agent/analyze', data={
        'import_instructions':'这是新项目的需求盘点，请导入需求治理补充 EAV。',
        'file': (io.BytesIO('需求ID,需求类型,计划开始时间,预估工时\nUS001,业务需求,2026-06-09,3.5'.encode()), 'requirements.csv')
    }, content_type='multipart/form-data')

    assert response.status_code == 200
    payload = response.get_json()
    required = {item['field'] for item in payload['questions'] if item['required']}
    assert {'project_constant', 'team_constant'} <= required
    assert 'metric_key_constant' not in {item['field'] for item in payload['questions']}
    assert 'planned_requirement_effort_hours' in payload['reference_options']['recommended_metric_keys']
    assert [item['id'] for item in payload['trace']] == ['parse', 'mapping', 'model', 'gaps', 'preview']
    rejected = web_app.app.test_client().post('/api/admin/data-agent/confirm', json={'batch_id':payload['batch_id'], 'mapping':payload['mapping']})
    assert rejected.status_code == 400 and '项目集' in rejected.get_json()['error']

    mapping = {**payload['mapping'], 'project_constant':'星图智研', 'team_constant':'产品与研发团队', 'status_constant':'not_started', 'metric_key_constant':'planned_requirement_effort_hours'}
    preview = web_app.app.test_client().post('/api/admin/data-agent/preview', json={'batch_id':payload['batch_id'], 'mapping':mapping})
    assert preview.status_code == 200 and not preview.get_json()['questions']
    confirmed = web_app.app.test_client().post('/api/admin/data-agent/confirm', json={'batch_id':payload['batch_id'], 'mapping':preview.get_json()['mapping']})
    assert confirmed.status_code == 200 and any('metric_import_eav' in statement for statement in calls)
    assert 'data-workspace-mode="import"' in template and 'research-import-form' in template
    assert 'research-import-picker' in template and 'openImportDialog' in source and 'research-import-questions' in source
    assert "dataTransfer?.files?.[0]" in source and "setWorkspace('import')" in source
    assert 'research-import-analyze" type="submit"' in template and '>↑</button>' in template
    assert 'importChoiceInput' in source and 'recommended_metric_keys' in source
    assert 'renderImportTrace' in source and '解析依据' in source


def test_given_multiple_numeric_columns_when_the_data_agent_plans_aggregations_then_it_builds_one_eav_fact_per_metric_rule():
    columns = ['日期', '团队', '投入工时', '满意度']
    rows = [
        {'_source_row':2, '日期':'2026-06-02', '团队':'团队 A', '投入工时':'2', '满意度':'4'},
        {'_source_row':3, '日期':'2026-06-11', '团队':'团队 A', '投入工时':'3', '满意度':'2'},
    ]
    mapping = web_app.data_agent_sanitize_mapping({
        'period_column':'日期', 'team_column':'团队', 'dimension_type':'team', 'time_grain':'month',
        'metric_mappings':[
            {'metric_key':'planned_effort_hours', 'value_column':'投入工时', 'aggregation':'sum'},
            {'metric_key':'satisfaction_score', 'value_column':'满意度', 'aggregation':'average'},
        ],
    }, columns)
    facts, rejected = web_app.data_agent_transform_rows(rows, mapping)
    values = {item['metric_key']:item['metric_value'] for item in facts}
    assert not rejected and values == {'planned_effort_hours':5.0, 'satisfaction_score':3.0}
    assert 'metric_mappings 可选' in (ROOT / 'llm_insights.py').read_text()
    assert 'filters 可选' in (ROOT / 'llm_insights.py').read_text()
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    assert '仅在以下条件全部满足时导入此字段' in source and 'metric-filter-add' in source and 'filters:[' in source
    assert 'class="metric-filter-add secondary"' not in source and 'class="metric-mapping-add"' in source
    assert 'aria-label="添加条件" title="添加条件">+</button>' in source
    assert 'metric-mapping-remove" aria-label="移除此字段映射" title="移除此字段映射" disabled' not in source


def test_given_conditional_metric_rules_when_each_rule_has_multiple_conditions_then_only_eligible_rows_are_imported():
    columns = ['日期', '类型', '状态', '用户故事点', '技术需求工时']
    rows = [
        {'_source_row':2, '日期':'2026-06-02', '类型':'用户故事', '状态':'已完成', '用户故事点':'8', '技术需求工时':''},
        {'_source_row':3, '日期':'2026-06-03', '类型':'用户故事', '状态':'进行中', '用户故事点':'13', '技术需求工时':''},
        {'_source_row':4, '日期':'2026-06-04', '类型':'技术需求', '状态':'已完成', '用户故事点':'', '技术需求工时':'5'},
        {'_source_row':5, '日期':'2026-06-05', '类型':'技术需求', '状态':'已完成', '用户故事点':'', '技术需求工时':'7'},
    ]
    mapping = web_app.data_agent_sanitize_mapping({
        'period_column':'日期', 'time_grain':'month', 'dimension_type':'all',
        'metric_mappings':[
            {'metric_key':'completed_user_story_points', 'value_column':'用户故事点', 'aggregation':'sum',
             'filters':[{'column':'类型', 'operator':'equals', 'value':'用户故事'}, {'column':'状态', 'operator':'equals', 'value':'已完成'}]},
            {'metric_key':'completed_technical_effort_hours', 'value_column':'技术需求工时', 'aggregation':'sum',
             'filters':[{'column':'类型', 'operator':'equals', 'value':'技术需求'}, {'column':'状态', 'operator':'equals', 'value':'已完成'}]},
        ],
    }, columns)
    facts, rejected = web_app.data_agent_transform_rows(rows, mapping)
    values = {item['metric_key']:item['metric_value'] for item in facts}
    assert not rejected
    assert values == {'completed_user_story_points':8.0, 'completed_technical_effort_hours':12.0}
    assert all(len(item['filters']) == 2 for item in mapping['metric_mappings'])


def test_given_a_requirement_ledger_with_statuses_when_the_import_is_mapped_then_status_is_standardized_and_persisted_without_merging_lifecycle_states():
    columns = ['需求ID', '日期', '状态', '预估工时']
    rows = [
        {'_source_row':2, '需求ID':'US-1', '日期':'2026-06-02', '状态':'已完成', '预估工时':'8'},
        {'_source_row':3, '需求ID':'US-2', '日期':'2026-06-03', '状态':'进行中', '预估工时':'5'},
    ]
    mapping = web_app.data_agent_sanitize_mapping({
        'period_column':'日期', 'status_column':'状态',
        'status_mappings':[{'source_value':'已完成', 'normalized_status':'completed'}, {'source_value':'进行中', 'normalized_status':'in_progress'}],
        'metric_mappings':[{'metric_name':'计划需求投入工时', 'value_column':'预估工时', 'aggregation':'sum'}],
    }, columns)
    facts, rejected = web_app.data_agent_transform_rows(rows, mapping)
    assert not rejected
    assert {(fact['source_status'], fact['normalized_status']) for fact in facts} == {('已完成', 'completed'), ('进行中', 'in_progress')}
    assert not [item for item in web_app.data_agent_missing_questions(mapping, requirement_ledger=True) if item['field'].startswith('status_')]
    missing = web_app.data_agent_sanitize_mapping({'period_column':'日期', 'metric_mappings':[{'metric_name':'计划需求投入工时', 'value_column':'预估工时'}]}, columns)
    assert any(item['field'] == 'status_mappings' for item in web_app.data_agent_missing_questions(missing, requirement_ledger=True))
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    assert '状态映射' in source and 'research-import-status_column' in source and 'normalized_status' in source


def test_given_a_chinese_metric_name_when_a_field_mapping_is_submitted_then_the_internal_code_stays_hidden_and_stable():
    columns = ['日期', '指标', '预估工时']
    mapping = web_app.data_agent_sanitize_mapping({
        'period_column':'日期', 'metric_key_column':'指标',
        'metric_mappings':[{'metric_name':'计划需求投入工时', 'value_column':'预估工时', 'aggregation':'sum'}],
    }, columns)
    rule = mapping['metric_mappings'][0]
    assert rule['metric_name'] == '计划需求投入工时'
    assert rule['metric_key'] == 'planned_requirement_effort_hours'
    assert rule['metric_key_column'] == ''
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    assert '字段映射与导入条件' in source and 'metric_name' in source and '查看导入规则' in (ROOT / 'templates' / 'stella_research.html').read_text()


def test_given_model_inferred_constants_without_visible_questions_when_the_import_is_confirmed_then_they_are_preserved_in_the_submission():
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    assert "const savedMapping = importState?.mapping || {};" in source
    assert "answer ? answer.value.trim() : (savedMapping[field] || '')" in source
    assert "research-import-period-constant" in source
    assert "import-fixed-dimension" in source
    assert "ownershipField('team_column', 'team_constant', '交付团队')" in source


def test_given_the_same_source_and_mapping_when_the_data_agent_confirms_again_then_the_duplicate_is_rejected(monkeypatch):
    web_app.DATA_AGENT_BATCHES.clear()
    web_app.DATA_AGENT_BATCHES['duplicate_batch'] = {
        'created_at':web_app.time.time(), 'filename':'same.csv', 'columns':['日期', '数值'],
        'rows':[{'_source_row':2, '日期':'2026-06-01', '数值':'8'}], 'analysis_mode':'algorithm',
        'requirement_ledger':False, 'mapping':{},
    }
    calls = []
    def duplicate_query(sql):
        calls.append(sql)
        if 'WHERE source_fingerprint=' in sql:
            return [{'batch_id':'previous_batch', 'imported_count':'1'}]
        return []
    monkeypatch.setattr(web_app, 'query', duplicate_query)
    response = web_app.app.test_client().post('/api/admin/data-agent/confirm', json={'batch_id':'duplicate_batch', 'mapping':{
        'period_column':'日期', 'metric_mappings':[{'metric_name':'计划需求投入工时', 'value_column':'数值', 'aggregation':'sum'}],
    }})
    assert response.status_code == 409
    assert response.get_json()['duplicate'] is True and response.get_json()['duplicate_batch_id'] == 'previous_batch'
    assert not any('INSERT INTO metric_import_batches' in sql for sql in calls)
    source = (ROOT / 'static' / 'stella_research.js').read_text()
    template = (ROOT / 'templates' / 'stella_research.html').read_text()
    assert 'showImportSuccess(payload)' in source and 'research-import-success' in template


def test_given_a_confirmed_import_for_a_new_team_and_project_when_the_delivery_dashboard_loads_then_both_members_and_supplemental_facts_are_discoverable(monkeypatch):
    calls = []
    def imported_query(sql):
        calls.append(sql)
        if 'SELECT value FROM (' in sql and "source_team" in sql:
            return [{'value':'新团队'}]
        if 'SELECT value FROM (' in sql and "source_project" in sql:
            return [{'value':'新项目'}]
        if 'FROM metric_import_eav facts' in sql:
            return [{'period_label':'2026-06', 'period_start':'2026-06-01', 'metric_key':'planned_requirement_count',
                     'metric_value':'8', 'source_project':'新项目', 'source_team':'新团队',
                     'source_batch_id':'data_agent_new', 'source_filename':'requirements.csv', 'confirmed_at':'2026-06-20'}]
        return [{'value':'全部'}] if 'dimension_type' in sql else []
    monkeypatch.setattr(web_app, 'query', imported_query)

    options = web_app.app.test_client().get('/api/options').get_json()
    response = web_app.app.test_client().get('/api/imported-metrics?grain=month&dimension=project&value=新项目')
    payload = response.get_json()

    assert '新团队' in [item['value'] for item in options['members']['team']]
    assert '新项目' in [item['value'] for item in options['members']['project']]
    assert response.status_code == 200
    assert payload['facts'][0]['metric_name'] == '计划需求数量'
    assert any('facts.source_project' in sql for sql in calls)


def test_given_supplemental_imports_when_the_dashboard_renders_then_their_panel_is_explicitly_separate_from_jira_kpis_and_import_success_has_direct_locators():
    backend = (ROOT / 'app.py').read_text()
    dashboard = (ROOT / 'static' / 'dashboard.js').read_text()
    template = (ROOT / 'templates' / 'dashboard.html').read_text()
    research = (ROOT / 'static' / 'stella_research.js').read_text()
    success_template = (ROOT / 'templates' / 'stella_research.html').read_text()

    metrics_body = backend.split('@app.get("/api/metrics")', 1)[1].split("@app.get('/api/imported-metrics')", 1)[0]
    assert 'metric_import_eav' not in metrics_body
    assert "@app.get('/api/imported-metrics')" in backend
    assert '补充导入指标' in template and 'imported-metric-rows' in template
    assert 'Jira 月度交付明细' in template and 'jira-detail-note' in template
    assert '/api/imported-metrics?${params}' in dashboard
    assert 'requestedScope' in dashboard and 'updateLocation(params)' in dashboard
    assert 'locator.project' in research and 'locator.team' in research
    assert 'research-import-success-links' in success_template


def test_given_completed_supplemental_facts_when_the_reviewer_approves_a_delivery_mapping_then_the_formal_eav_projection_is_refreshed_once_per_audited_mapping(monkeypatch):
    calls = []
    def promotion_query(sql):
        calls.append(sql)
        if 'SELECT count(*) AS count FROM metric_import_eav' in sql:
            return [{'count':'2'}]
        return []
    monkeypatch.setattr(web_app, 'query', promotion_query)
    response = web_app.app.test_client().post('/api/imported-metrics/promote', json={'promotions':[
        {'source_batch_id':'batch_1','source_metric_key':'planned_count','target_metric_key':'delivery_completed_count'}
    ]})
    assert response.status_code == 200
    assert response.get_json()['eligible_facts'] == 2
    written = '\n'.join(calls)
    assert 'metric_import_promotions' in written
    assert 'SELECT refresh_metric_eav(); SELECT apply_metric_import_promotions(); SELECT refresh_sa_metric_eav();' in written
    dashboard = (ROOT / 'static' / 'dashboard.js').read_text()
    template = (ROOT / 'templates' / 'dashboard.html').read_text()
    schema = (ROOT / 'schema.sql').read_text()
    assert 'review-imported-metrics' in template and 'promotion-dialog' in template
    assert 'openPromotionDialog' in dashboard and '/api/imported-metrics/promote' in dashboard
    assert 'metric_import_promotions' in schema and 'apply_metric_import_promotions' in schema

def test_given_an_organization_pa_coverage_row_when_clicked_then_its_evidence_detail_dialog_is_available():
    template = (ROOT / 'templates' / 'cmmi_assessment.html').read_text()
    source = (ROOT / 'static' / 'cmmi_assessment.js').read_text()
    styles = (ROOT / 'static' / 'cmmi_assessment.css').read_text()

    assert 'id="pa-assessment-detail"' in template
    assert "row.addEventListener('click', () => showPracticeAreaAssessment(domain))" in source
    assert "row.addEventListener('keydown', (event) =>" in source
    assert "row.setAttribute('role', 'button'); row.tabIndex = 0;" in source
    assert "row.setAttribute('aria-label', `查看 ${domain.code || 'PA'} ${domain.name || ''} 的评估详情`)" in source
    assert 'function showPracticeAreaAssessment(domain)' in source
    assert '目标要求与当前证据' in source
    assert '优先补证事项' in source
    assert '不构成正式 CMMI 认证、成熟度等级或过程域能力评级' in source
    assert '.energy-row:focus-visible' in styles
    assert '.pa-requirement-row' in styles


def test_given_selected_project_collections_when_cmmi_organization_assessment_loads_then_the_scope_is_sent_to_the_preview_and_kept_separate_from_global_snapshots(monkeypatch):
    captured = {}
    monkeypatch.setattr(web_app, 'meeting_cmmi_context', lambda grain, dimension, period, projects: captured.update({
        'grain':grain, 'dimension':dimension, 'period':period, 'projects':projects,
    }) or {'evaluation_level':'organization', 'scope_projects':projects})

    response = web_app.app.test_client().get('/api/meetings/cmmi-assessment/context?grain=month&dimension=organization&period=2026-04-01&project=项目甲&project=项目乙')
    assert response.status_code == 200
    assert captured == {'grain':'month', 'dimension':'organization', 'period':'2026-04-01', 'projects':['项目乙','项目甲']}
    source = (ROOT / 'static' / 'cmmi_assessment.js').read_text()
    template = (ROOT / 'templates' / 'cmmi_assessment.html').read_text()
    backend = (ROOT / 'app.py').read_text()
    assert 'id="cmmi-scope-dialog"' in template and '评估范围：全组织' in template
    assert "params.append('project', project)" in source
    assert 'projects: state.projects' in source
    assert 'scope_projects={sql_lit(cmmi_project_scope(projects))}::jsonb' in backend
