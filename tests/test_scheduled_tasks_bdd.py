"""BDD contracts for governed recurring PMO task automation."""
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_given_a_pmo_prompt_when_a_recurrence_is_created_then_only_governed_fact_adapters_are_compiled_and_reports_logs_are_persisted():
    backend = (ROOT / 'app.py').read_text()
    schema = (ROOT / 'schema.sql').read_text()

    assert "@app.post('/api/stella-schedules')" in backend
    assert 'def stella_schedule_plan(prompt, context, rule_config=None):' in backend
    assert '不执行模型生成的 JavaScript、SQL 或外部写操作' in backend
    assert 'def stella_run_scheduled_task(schedule_id, run_id):' in backend
    assert 'execution_log' in backend and "report_content" in backend
    assert "CREATE TABLE IF NOT EXISTS stella_scheduled_tasks" in schema
    assert "CREATE TABLE IF NOT EXISTS stella_scheduled_task_runs" in schema


def test_given_a_user_needing_recurrence_when_navigating_then_the_task_center_and_stella_research_tab_are_both_available():
    navigation = (ROOT / 'static' / 'theme.js').read_text()
    research = (ROOT / 'templates' / 'stella_research.html').read_text()
    center = (ROOT / 'templates' / 'scheduled_tasks.html').read_text()
    script = (ROOT / 'static' / 'scheduled_tasks.js').read_text()

    assert "['/scheduled-tasks','定时任务']" in navigation
    assert 'data-workspace-mode="schedule"' in research
    assert 'id="schedule-workspace"' in research
    assert 'id="schedule-composer" class="research-composer"' in research
    assert '全部任务' in center and 'EXECUTION REPORTS &amp; LOGS' in center
    assert '/api/stella-schedules' in script and 'data-run' in script and 'data-edit' in script and 'execution_log' in script
    assert 'data-view' not in script


def test_given_a_user_in_stella_schedule_workspace_when_clicking_the_three_guidance_cards_then_each_card_has_a_real_action():
    research = (ROOT / 'templates' / 'stella_research.html').read_text()
    script = (ROOT / 'static' / 'stella_research.js').read_text()

    assert research.count('data-schedule-action=') == 3
    assert 'data-schedule-action="compose"' in research
    assert "document.querySelectorAll('[data-schedule-action]')" in script
    assert "byId('schedule-question').focus()" in script
    assert "byId('schedule-question').value = prompts[action]" in script


def test_given_the_existing_risk_center_when_the_scheduler_is_loaded_then_its_scan_is_a_persisted_system_task_with_auditable_runs():
    backend = (ROOT / 'app.py').read_text()
    schema = (ROOT / 'schema.sql').read_text()
    script = (ROOT / 'static' / 'scheduled_tasks.js').read_text()

    assert "STELLA_SYSTEM_RISK_SCAN_ID = 'system_risk_action_scan'" in backend
    assert 'def ensure_system_risk_scan_task():' in backend
    assert "task_kind='risk_scan'" in backend
    assert "schedule.client_id IN" in backend
    assert '系统任务' in script and '/risk-actions' in script
    assert "task_kind text NOT NULL DEFAULT 'report'" in schema


def test_given_a_plain_language_threshold_when_compiled_then_only_a_whitelisted_eav_risk_rule_is_created():
    import app as web_app

    rule = web_app.stella_compile_risk_rule('项目集百人天吞吐量低于 20 视为风险')
    assert rule == {
        'version': 'v1', 'metric_key': 'throughput_per_100_story_points', 'metric_label': '百人天吞吐量',
        'operator': 'lt', 'threshold': 20.0, 'dimension_type': 'project', 'time_grain': 'month',
        'interpretation': '最新月度 · 项目集 · 百人天吞吐量 低于 20',
    }
    assert web_app.stella_compile_risk_rule('运行一段 SQL 删除所有事项') is None
    team_rule = web_app.stella_compile_risk_rule('百人天吞吐量大于50的交付团队，归类为风险信号')
    assert team_rule['metric_key'] == 'throughput_per_100_story_points'
    assert team_rule['operator'] == 'gt' and team_rule['threshold'] == 50.0
    assert team_rule['dimension_type'] == 'team'
    assert '交付团队风险规则' in (ROOT / 'app.py').read_text()


def test_given_a_system_risk_scan_when_the_pmo_changes_its_timing_then_only_frequency_and_first_run_time_are_editable():
    backend = (ROOT / 'app.py').read_text()
    center = (ROOT / 'templates' / 'scheduled_tasks.html').read_text()
    script = (ROOT / 'static' / 'scheduled_tasks.js').read_text()

    assert 'def stella_schedule_start_at(value):' in backend
    assert "schedule.get('system_managed')" in backend
    assert 'schedule_config={sql_lit(json.dumps(schedule_config,ensure_ascii=False))}::jsonb,active=true,next_run_at={next_run}' in backend
    assert 'id="schedule-start-at" type="datetime-local"' in center
    assert 'id="research-schedule-start-at" type="datetime-local"' in (ROOT / 'templates' / 'stella_research.html').read_text()
    assert "${t.system_managed?'配置计划':'编辑'}" in script
    assert 'system-task .task-actions .schedule-edit-action' in (ROOT / 'static' / 'scheduled_tasks.css').read_text()
    assert "'minutely': {'label':'每分钟'" in backend
    assert 'value="hourly">每小时' in center


def test_given_a_user_owned_schedule_when_the_task_board_is_opened_then_it_can_be_suspended_or_deleted_but_the_system_risk_scan_cannot():
    backend = (ROOT / 'app.py').read_text()
    script = (ROOT / 'static' / 'scheduled_tasks.js').read_text()

    assert "@app.patch('/api/stella-schedules/<schedule_id>/activation')" in backend
    assert "@app.delete('/api/stella-schedules/<schedule_id>')" in backend
    assert '系统默认风险扫描不可挂起' in backend and '系统默认风险扫描不可删除' in backend
    assert 'data-toggle="${esc(t.schedule_id)}"' in script
    assert 'data-delete="${esc(t.schedule_id)}"' in script
    assert "/activation`,{method:'PATCH'" in script
    assert "method:'DELETE'" in script


def test_given_a_user_owned_schedule_when_it_is_suspended_or_deleted_then_its_plan_is_not_recompiled_and_running_work_is_protected(monkeypatch):
    import app as web_app

    schedule = {
        'schedule_id':'stella_schedule_test', 'client_id':'workspace_0123456789', 'title':'周报', 'prompt':'每周汇总交付质量与风险行动。',
        'execution_mode':'algorithm', 'cadence':'weekly', 'scope':'{}', 'api_plan':'{}', 'task_kind':'report',
        'system_managed':False, 'rule_config':'{}', 'schedule_config':'{"mode":"weekly","days":[0],"time":"09:00"}', 'active':True,
    }
    calls = []

    def fake_query(sql):
        calls.append(sql)
        if sql.startswith('SELECT * FROM stella_scheduled_tasks'):
            return [schedule]
        if sql.startswith('SELECT 1 FROM stella_scheduled_task_runs'):
            return []
        return []

    monkeypatch.setattr(web_app, 'ensure_stella_memory_storage', lambda: None)
    monkeypatch.setattr(web_app, 'query', fake_query)
    client = web_app.app.test_client()

    suspended = client.patch('/api/stella-schedules/stella_schedule_test/activation', json={'client_id':'workspace_0123456789', 'active':False})
    assert suspended.status_code == 200 and suspended.get_json()['active'] is False
    assert any("SET active=false" in sql for sql in calls)
    assert not any('api_plan=' in sql or 'rule_config=' in sql for sql in calls)

    deleted = client.delete('/api/stella-schedules/stella_schedule_test', json={'client_id':'workspace_0123456789'})
    assert deleted.status_code == 200
    assert any(sql.startswith('DELETE FROM stella_scheduled_tasks') for sql in calls)


def test_given_a_risk_schedule_when_the_task_board_loads_then_its_effective_rules_are_visible_not_implicit():
    backend = (ROOT / 'app.py').read_text()
    script = (ROOT / 'static' / 'scheduled_tasks.js').read_text()

    assert "'交付质量偏离'" in backend
    assert "'会议治理覆盖缺口'" in backend
    assert "'发布审批阻塞'" in backend
    assert 'rule_config=EXCLUDED.rule_config' in backend
    assert 'const taskRules=' in script and '生效规则' in script
    assert '受控执行脚本（审计预览）' in (ROOT / 'templates' / 'scheduled_tasks.html').read_text()
    assert "$('schedule-script').value=script" in script


def test_given_either_task_entry_when_a_schedule_is_created_then_both_clients_use_the_single_canonical_api():
    board = (ROOT / 'static' / 'scheduled_tasks.js').read_text()
    research = (ROOT / 'static' / 'stella_research.js').read_text()
    assert "api('/api/stella-schedules',{method:'POST'" in board
    assert "fetch('/api/stella-schedules',{method:'POST'" in research
    assert '/api/stella-research/schedules' not in board
    assert '/api/stella-research/schedules' not in research


def test_given_delivery_team_risks_when_pmo_signals_are_loaded_then_the_team_period_query_has_no_ambiguous_columns():
    backend = (ROOT / 'app.py').read_text()
    assert "FROM metric_eav delivery CROSS JOIN latest WHERE delivery.time_grain='month'" in backend
    assert 'delivery.period_start=latest.period_start' in backend
    assert "A governance item remains relevant until the PMO closes it" in backend


def test_given_outlook_style_recurrence_when_compiled_then_custom_daily_weekly_and_monthly_schedules_have_deterministic_next_runs():
    import app as web_app
    from datetime import datetime

    assert web_app.stella_schedule_config({'schedule_config':{'mode':'custom','every':2,'unit':'minutes'}}) == {'mode':'interval','unit':'minutes','every':2}
    assert web_app.stella_schedule_config({'schedule_config':{'mode':'weekly','days':[0,2],'time':'09:30'}})['days'] == [0,2]
    assert web_app.stella_next_run({'mode':'interval','unit':'minutes','every':2}, datetime(2026, 7, 29, 9, 0)) == datetime(2026, 7, 29, 9, 2)
    assert web_app.stella_next_run({'mode':'monthly','day':18,'time':'09:00'}, datetime(2026, 7, 29, 10, 0)) == datetime(2026, 8, 18, 9, 0)
