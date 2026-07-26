"""BDD acceptance checks for restored SA and workforce data visibility."""
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app as web_app


def test_given_restored_sa_metrics_when_the_rankings_api_is_requested_then_blank_meeting_observations_do_not_hide_the_ranking():
    response = web_app.app.test_client().get('/api/sa-rankings?grain=quarter&period=2026-04-01')
    payload = response.get_json()
    assert response.status_code == 200
    assert payload['period'] == '2026-04-01'
    assert any(row['entity_type'] == 'architect' for row in payload['rows'])
    assert any(row['entity_type'] == 'team' for row in payload['rows'])


def test_given_the_sa_page_when_its_database_request_fails_then_the_user_sees_an_explicit_unavailable_state():
    page = (ROOT / 'templates' / 'sa_rankings.html').read_text()
    script = (ROOT / 'static' / 'sa_rankings.js').read_text()
    assert 'id="sa-load-status"' in page
    assert "if (!response.ok) throw new Error" in script
    assert 'SA 排名数据暂不可用' in script


def test_given_real_people_teams_when_the_team_capacity_api_is_requested_then_people_remain_visible_without_an_exact_jira_team_name_match():
    response = web_app.app.test_client().get('/api/workforce?grain=month&period=2026-04-01')
    payload = response.get_json()
    assert response.status_code == 200
    assert payload['summary']['active_people'] == '827'
    assert len(payload['teams']) > 0
    assert 0 < sum(int(row['people_count']) for row in payload['teams']) <= 827


def test_given_early_jira_data_without_named_delivery_teams_when_team_capacity_is_requested_then_people_are_shown_as_unassigned_instead_of_missing():
    response = web_app.app.test_client().get('/api/workforce?grain=month&period=2024-01-01')
    payload = response.get_json()
    assert response.status_code == 200
    assert payload['summary']['active_people'] == '590'
    assert payload['summary']['delivery_active_people'] == '0'
    assert payload['summary']['unassigned_delivery_people'] == '21'
