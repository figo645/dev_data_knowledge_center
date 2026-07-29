"""BDD contracts for the browser-only brand masking mode."""
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app as web_app


def test_given_masking_mode_when_html_or_json_contains_brand_team_or_person_terms_then_the_display_only_response_uses_stable_aliases_without_touching_source_data(monkeypatch):
    client = web_app.app.test_client()
    client.set_cookie(web_app.PRESENTATION_MASK_COOKIE, '1')
    monkeypatch.setattr(web_app, 'presentation_identity_replacements', lambda: (
        ('移动平台团队', '交付团队-A17F2C'), ('张三', '成员-40B7D1'),
    ))

    with web_app.app.test_request_context('/', headers={'Cookie': f'{web_app.PRESENTATION_MASK_COOKIE}=1'}):
        html_response = web_app.apply_presentation_masking(web_app.Response('沃尔沃 Volvo VOLVO volvo 移动平台团队 张三', mimetype='text/html'))
        json_response = web_app.apply_presentation_masking(web_app.Response('{"team":"移动平台团队","owner":"张三","name":"Volvo 沃尔沃"}', mimetype='application/json'))

    assert html_response.get_data(as_text=True) == '*** *** *** *** 交付团队-A17F2C 成员-40B7D1'
    assert json_response.get_data(as_text=True) == '{"team":"交付团队-A17F2C","owner":"成员-40B7D1","name":"*** ***"}'
    assert 'no-store' in html_response.headers['Cache-Control']
    assert 'Cookie' in html_response.headers['Vary']
    assert web_app.mask_presentation_text('Volvo') == '***'


def test_given_a_flask_jsonify_response_with_ascii_escaped_chinese_when_masking_is_enabled_then_the_browser_receives_escaped_aliases_not_original_identities(monkeypatch):
    monkeypatch.setattr(web_app, 'presentation_identity_replacements', lambda: (
        ('商城-财务开票组', '交付团队-AB12CD'), ('刘艾', '成员-12ABCD'),
    ))
    with web_app.app.test_request_context('/', headers={'Cookie': f'{web_app.PRESENTATION_MASK_COOKIE}=1'}):
        response = web_app.apply_presentation_masking(web_app.jsonify({'delivery_team': '商城-财务开票组', 'display_name': '刘艾', 'brand': '沃尔沃'}))

    payload = json.loads(response.get_data(as_text=True))
    assert payload == {'delivery_team': '交付团队-AB12CD', 'display_name': '成员-12ABCD', 'brand': '***'}


def test_given_admin_enables_masking_when_the_preference_is_saved_then_the_response_sets_a_browser_cookie_without_database_write():
    client = web_app.app.test_client()
    response = client.post('/api/admin/presentation-masking', json={'enabled': True})

    assert response.status_code == 200
    assert response.get_json()['enabled'] is True
    assert f'{web_app.PRESENTATION_MASK_COOKIE}=1' in response.headers['Set-Cookie']
    assert 'INSERT INTO metric_settings' not in (ROOT / 'app.py').read_text().split('def admin_presentation_masking', 1)[1].split('@app.get', 1)[0]


def test_given_admin_page_when_rendered_then_it_offers_the_presentation_masking_switch():
    page = (ROOT / 'templates' / 'ai_admin.html').read_text()
    script = (ROOT / 'static' / 'ai_admin.js').read_text()

    assert 'presentation-masking-toggle' in page
    assert '/api/admin/presentation-masking' in script
    assert '品牌、团队与人员名称脱敏' in page
    assert '品牌、团队与人员名称' in script


def test_given_the_risk_and_workforce_workspaces_when_masking_is_enabled_then_json_and_streaming_display_channels_mask_team_and_person_values(monkeypatch):
    monkeypatch.setattr(web_app, 'presentation_identity_replacements', lambda: (
        ('移动平台团队', '交付团队-A17F2C'), ('张三', '成员-40B7D1'),
    ))
    with web_app.app.test_request_context('/api/risk-actions', headers={'Cookie': f'{web_app.PRESENTATION_MASK_COOKIE}=1'}):
        risk_response = web_app.apply_presentation_masking(web_app.Response('{"delivery_team":"新项目团队","assignee_name":"李四"}', mimetype='application/json'))
    with web_app.app.test_request_context('/api/workforce', headers={'Cookie': f'{web_app.PRESENTATION_MASK_COOKIE}=1'}):
        workforce_response = web_app.apply_presentation_masking(web_app.Response(iter(['data: 移动平台', '团队 张三\n\n']), mimetype='text/event-stream'))

    assert '新项目团队' not in risk_response.get_data(as_text=True)
    assert '李四' not in risk_response.get_data(as_text=True)
    assert '交付团队-' in risk_response.get_data(as_text=True) and '成员-' in risk_response.get_data(as_text=True)
    assert ''.join(workforce_response.response) == 'data: 交付团队-A17F2C 成员-40B7D1\n\n'
    assert '/api/risk-actions' in (ROOT / 'static' / 'risk_actions.js').read_text()
    assert "{cache:'no-store'}" in (ROOT / 'static' / 'risk_actions.js').read_text()
    assert '/api/workforce?' in (ROOT / 'static' / 'workforce.js').read_text()


def test_given_a_non_delivery_capacity_team_when_masking_is_enabled_then_it_is_still_a_team_identity_not_a_system_placeholder():
    # This is a real organisation/team name shown in the workforce screen,
    # despite not participating in capacity calculations.
    alias = web_app.presentation_identity_alias('team', '组织支持（未纳入交付容量）')

    assert alias.startswith('交付团队-')
    assert alias != '组织支持（未纳入交付容量）'


def test_given_presentation_masking_when_identity_aliases_are_built_then_team_and_person_sources_are_read_only_and_the_alias_is_stable():
    backend = (ROOT / 'app.py').read_text()

    assert 'def presentation_identity_replacements()' in backend
    assert "SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team'" in backend
    assert 'SELECT DISTINCT display_name AS value FROM workforce_people' in backend
    assert "hashlib.sha256(f'{kind}:{normalized}'.encode('utf-8')).hexdigest()[:6].upper()" in backend
    assert 'for original, alias in aliases:' in backend
    assert 'def presentation_payload_replacements(payload)' in backend
    assert "if lowered in PRESENTATION_TEAM_KEYS: add('team', item)" in backend
    assert "if lowered in PRESENTATION_PERSON_KEYS: add('person', item)" in backend
    assert "if response.mimetype != 'text/event-stream'" in backend
    assert 'response.response = stream_with_context(masked_stream())' in backend


def test_given_a_masked_chart_or_filter_value_when_it_is_sent_back_to_the_server_then_the_original_identity_is_used_for_time_range_queries(monkeypatch):
    """A browser only knows the alias after masking; drill-down must still work."""
    monkeypatch.setattr(web_app, 'presentation_identity_replacements', lambda: (
        ('移动平台团队', '交付团队-A17F2C'), ('张三', '成员-40B7D1'),
    ))

    with web_app.app.test_request_context(
        '/api/risk-actions?team=%E4%BA%A4%E4%BB%98%E5%9B%A2%E9%98%9F-A17F2C&assignee=%E6%88%90%E5%91%98-40B7D1&start=2026-04-01',
        headers={'Cookie': f'{web_app.PRESENTATION_MASK_COOKIE}=1'},
    ):
        web_app.resolve_presentation_aliases_in_query_string()

        assert web_app.request.args['team'] == '移动平台团队'
        assert web_app.request.args['assignee'] == '张三'
        assert web_app.request.args['start'] == '2026-04-01'
        assert web_app.presentation_identity_original('交付团队-A17F2C') == '移动平台团队'
