"""BDD contracts: operational page APIs must return PostgreSQL-backed facts."""
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app as web_app


def get_json(path):
    response = web_app.app.test_client().get(path)
    assert response.status_code == 200, f"{path}: {response.get_data(as_text=True)[:300]}"
    return response.get_json()


def test_given_the_restored_postgresql_database_when_operational_pages_load_then_each_primary_data_api_returns_real_rows():
    cases = {
        '/api/options': lambda data: bool(data.get('members', {}).get('team')) and bool(data.get('members', {}).get('project')),
        '/api/metrics?grain=month&dimension=all&value=全部': lambda data: bool(data.get('periods')) and bool(data.get('summary')),
        '/api/comparison?grain=month&period=2026-04-01': lambda data: bool(data.get('records')),
        '/api/sa-rankings?grain=quarter&period=2026-04-01': lambda data: bool(data.get('rows')),
        '/api/workforce?grain=month&period=2026-04-01': lambda data: bool(data.get('teams')) and int(data['summary']['active_people']) > 0,
        '/api/meetings?grain=month&dimension=team&period=2026-04-01': lambda data: bool(data.get('trend')) and bool(data.get('entities')),
        '/api/knowledge-assets': lambda data: bool(data.get('assets')),
        '/api/knowledge-graph': lambda data: bool(data.get('documents')),
        '/api/ops-tickets': lambda data: bool(data.get('trend')) and bool(data.get('recent')),
        '/api/devops-tickets': lambda data: bool(data.get('trend')) and bool(data.get('recent')),
        '/api/cab-releases': lambda data: bool(data.get('trend')) and bool(data.get('recent')),
        '/api/pmo-command': lambda data: bool(data),
        '/api/risk-actions': lambda data: bool(data),
    }
    for endpoint, has_rows in cases.items():
        payload = get_json(endpoint)
        assert has_rows(payload), f'{endpoint} returned no database-backed facts; keys={list(payload)}'


def test_given_the_real_cmmi_meeting_ledger_when_the_meeting_page_loads_then_it_is_not_labeled_as_simulated():
    payload = get_json('/api/meetings?grain=month&dimension=team&period=2026-04-01')
    assert payload['simulation'] is False
    assert 'meeting_records' in payload['data_source']


def test_given_delivery_efficiency_history_when_cmmi_review_loads_then_periods_and_team_observations_follow_that_history():
    periods = get_json('/api/cmmi/periods?grain=month')['periods']
    assert periods[0]['period_start'] == '2024-01-01'
    assert periods[-1]['period_start'] == '2026-04-01'
    context = get_json('/api/meetings/cmmi-assessment/context?grain=month&dimension=organization&period=2026-04-01')['context']
    assert len(context['entities']) > 12
    assert all(item['name'] != '未分配交付团队' for item in context['entities'])


def test_given_the_pmo_project_table_when_it_loads_then_communication_and_deliverable_counts_are_database_backed_project_columns():
    payload = get_json('/api/pmo-command')
    assert payload['projects']
    assert {'meeting_count', 'deliverable_count'} <= set(payload['projects'][0])
    assert any(float(row['meeting_count']) > 0 for row in payload['projects'])
    page = (ROOT / 'templates' / 'pmo_command.html').read_text()
    script = (ROOT / 'static' / 'pmo_command.js').read_text()
    assert 'COLLABORATION SIGNALS' not in page and '团队协作观察' not in page
    assert '<th>沟通会议数</th><th>产出物数量</th>' in page
    assert 'row.meeting_count' in script and 'row.deliverable_count' in script


def test_given_versioned_restore_assets_when_the_repository_is_checked_then_schema_database_and_data_sql_are_present():
    required = (
        ROOT / 'database' / '00_create_database.sql',
        ROOT / 'database' / '10_core_schema.sql',
        ROOT / 'database' / '20_governance_schema.sql',
        ROOT / 'database' / '25_runtime_settings.sql',
        ROOT / 'database' / '30_verify_schema.sql',
        ROOT / 'database' / 'snapshots' / 'jira_delivery_metrics_data_20260727.sql',
        ROOT / 'schema.sql',
        ROOT / 'meeting_schema.sql',
    )
    for path in required:
        assert path.is_file() and path.stat().st_size > 0, f'missing restore asset: {path}'
    assert 'CREATE DATABASE' in (ROOT / 'database' / '00_create_database.sql').read_text()
    snapshot = (ROOT / 'database' / 'snapshots' / 'jira_delivery_metrics_data_20260727.sql').read_text(errors='ignore')
    for table in ('jira_stories', 'jira_defects', 'metric_eav', 'meeting_records', 'workforce_assignments', 'ops_tickets', 'devops_tickets', 'cab_release_tickets'):
        assert table in snapshot
