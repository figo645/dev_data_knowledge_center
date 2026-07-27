"""BDD contracts for the browser-only brand masking mode."""
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app as web_app


def test_given_masking_mode_when_html_or_json_contains_volvo_brand_terms_then_all_case_forms_are_replaced_without_touching_source_data():
    client = web_app.app.test_client()
    client.set_cookie(web_app.PRESENTATION_MASK_COOKIE, '1')

    with web_app.app.test_request_context('/', headers={'Cookie': f'{web_app.PRESENTATION_MASK_COOKIE}=1'}):
        html_response = web_app.apply_presentation_masking(web_app.Response('沃尔沃 Volvo VOLVO volvo', mimetype='text/html'))
        json_response = web_app.apply_presentation_masking(web_app.Response('{"name":"Volvo 沃尔沃"}', mimetype='application/json'))

    assert html_response.get_data(as_text=True) == '*** *** *** ***'
    assert json_response.get_data(as_text=True) == '{"name":"*** ***"}'
    assert web_app.mask_presentation_text('Volvo') == '***'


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
