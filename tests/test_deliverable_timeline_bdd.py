"""BDD contracts for the simulated deliverable timeline."""
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import simulate_deliverables as simulation


def test_given_delivery_metrics_through_a_latest_month_when_deliverables_are_simulated_then_the_query_uses_the_same_dynamic_timeline():
    script = (ROOT / 'simulate_deliverables.py').read_text()

    assert "max(period_start) AS end_month" in script
    assert "period_start BETWEEN timeline.start_month AND timeline.end_month" in script
    assert "dimension_value <> '未分配交付团队'" in script
    assert "quarter_start=date_trunc('quarter', active.period_start)::date" in script


def test_given_historical_uploaded_assets_when_the_asset_trend_loads_then_it_is_bounded_to_the_delivery_efficiency_timeline():
    backend = (ROOT / 'app.py').read_text()

    assert "WITH delivery_bounds AS" in backend
    assert "evidence_date >= delivery_bounds.start_month" in backend
    assert "evidence_date < delivery_bounds.end_month + interval '1 month'" in backend


def test_given_the_asset_analytics_page_when_it_renders_then_the_timeline_is_the_full_width_primary_view_before_distributions():
    page = (ROOT / 'templates' / 'knowledge_assets.html').read_text()
    styles = (ROOT / 'static' / 'knowledge_assets.css').read_text()

    assert page.index('asset-trend-hero') < page.index('产出物分布与趋势') < page.index('asset-chart-grid')
    assert '.asset-trend-hero .asset-chart{height:400px' in styles


def test_given_an_active_team_month_when_a_deliverable_is_generated_then_it_keeps_the_team_project_and_architect_mapping():
    rows = simulation.records([{
        'period_start': '2024-01-01', 'delivery_team': '团队 A',
        'project': '项目集 A', 'architect': 'SA A',
    }])

    assert rows
    assert all(row['evidence_date'].startswith('2024-01-') for row in rows)
    assert all(row['delivery_team'] == '团队 A' and row['project'] == '项目集 A' and row['architect'] == 'SA A' for row in rows)
    assert all(row['source_date_known'] == 'true' for row in rows)
    assert all('模拟数据' in row['temporal_note'] for row in rows)
