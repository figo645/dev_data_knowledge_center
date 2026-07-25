const assetNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const assetCharts = {
  type: echarts.init(document.querySelector('#asset-type-chart')),
  project: echarts.init(document.querySelector('#asset-project-chart')),
  review: echarts.init(document.querySelector('#asset-review-chart')),
  cmmi: echarts.init(document.querySelector('#asset-cmmi-chart')),
  trend: echarts.init(document.querySelector('#asset-trend-chart')),
};
const chartPalette = ['#58d9db', '#ffbf69', '#ff795e', '#7bd389', '#9f86c0', '#6ca0dc', '#d6a2e8', '#d8dcde'];

function setAssetText(selector, value) { document.querySelector(selector).textContent = value; }

function renderDonut(chart, rows, emptyText) {
  const theme = getChartThemeTokens();
  const data = (rows || []).map((row) => ({ name: row.name, value: Number(row.value || 0) }));
  chart.setOption({
    color: chartPalette,
    tooltip: { trigger: 'item', backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text }, valueFormatter: (value) => `${assetNumber.format(value)} 条` },
    legend: { type: 'scroll', bottom: 0, textStyle: { color: theme.muted } },
    graphic: data.length ? [] : [{ type: 'text', left: 'center', top: 'middle', style: { text: emptyText, fill: theme.muted, font: '14px sans-serif' } }],
    series: [{ type: 'pie', radius: ['48%', '70%'], center: ['50%', '44%'], minAngle: 5, avoidLabelOverlap: true,
      label: { color: theme.text, formatter: '{b}\n{c} 条' }, labelLine: { lineStyle: { color: theme.muted } }, data }],
  }, { notMerge: true });
}

function renderTrend(rows) {
  const theme = getChartThemeTokens();
  const periods = (rows || []).map((row) => row.period_label);
  let cumulative = 0;
  const added = (rows || []).map((row) => Number(row.added_count || 0));
  const totals = added.map((value) => (cumulative += value));
  assetCharts.trend.setOption({
    color: ['#ffbf69', theme.cyan], tooltip: { trigger: 'axis', backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text } }, legend: { bottom: 0, textStyle: { color: theme.muted }, data: ['新增产出物', '累计产出物'] },
    grid: { left: 44, right: 30, top: 24, bottom: 52 },
    xAxis: { type: 'category', data: periods, axisLabel: { color: theme.muted, hideOverlap: true }, axisLine: { lineStyle: { color: theme.line } } },
    yAxis: { type: 'value', minInterval: 1, axisLabel: { color: theme.muted }, splitLine: { lineStyle: { color: theme.chartGrid } } },
    graphic: periods.length ? [] : [{ type: 'text', left: 'center', top: 'middle', style: { text: '暂无带日期的产出物记录', fill: theme.muted, font: '14px sans-serif' } }],
    series: [{ name: '新增产出物', type: 'bar', barMaxWidth: 28, data: added }, { name: '累计产出物', type: 'line', smooth: true, showSymbol: false, data: totals }],
  }, { notMerge: true });
}

function renderAssetCharts(payload) {
  const distributions = payload.distributions || {};
  renderDonut(assetCharts.type, distributions.type, '暂无类型数据');
  renderDonut(assetCharts.project, distributions.project, '暂无项目集数据');
  renderDonut(assetCharts.review, distributions.review, '暂无评审数据');
  renderDonut(assetCharts.cmmi, (distributions.cmmi_domain || []).map((row) => ({ ...row, name: `${row.code} · ${row.name}` })), '暂无可映射过程域');
  renderTrend(payload.trend);
  document.querySelector('#trend-note').textContent = `${payload.trend_notice || '基于真实产出物台账聚合。'} ${payload.cmmi_domain_notice || ''}`;
}

function renderAssets(payload) {
  const summary = payload.summary || {};
  setAssetText('#asset-count', assetNumber.format(summary.asset_count || 0));
  setAssetText('#completeness-score', `${assetNumber.format(summary.average_completeness_score || 0)} / 5`);
  setAssetText('#traceability-score', `${assetNumber.format(summary.average_traceability_score || 0)} / 5`);
  setAssetText('#reviewed-count', assetNumber.format(summary.reviewed_count || 0));
  setAssetText('#baseline-note', Number(summary.current_baseline_count || 0) ? `当前真实组织产出物基线：${summary.current_baseline_count} 条。源台账未提供日期，当前状态不用于推断历史月份。` : '当前为带日期的产出物证据，可用于相应组织级时间范围。');
  renderAssetCharts(payload);
  const body = document.querySelector('#asset-rows');
  const rows = payload.assets || [];
  if (!rows.length) { body.innerHTML = '<tr><td colspan="9">暂无资产证据。上传产出物评价表后将在这里展示。</td></tr>'; return; }
  body.replaceChildren(...rows.map((asset) => {
    const row = document.createElement('tr');
    const sourceDateKnown = asset.source_date_known === true || asset.source_date_known === 'true' || asset.source_date_known === 't';
    const simulated = asset.upload_id === 'simulation_deliverable_timeline_2024_2026';
    const timing = simulated ? '模拟趋势数据' : sourceDateKnown ? '已提供日期' : '当前真实基线';
    const values = [asset.artifact_name || '--', asset.artifact_type || '--', asset.project || '--', asset.owner_name || '--', asset.version || '--', asset.review_status || '--', asset.completeness_score == null ? '--' : `${asset.completeness_score} / 5`, asset.traceability_score == null ? '--' : `${asset.traceability_score} / 5`, timing];
    values.forEach((value, index) => { const cell = document.createElement('td'); cell.textContent = value; if (index === 8 && !sourceDateKnown) cell.className = 'baseline-cell'; if (index === 8 && simulated) cell.className = 'simulated-cell'; row.append(cell); });
    return row;
  }));
}

async function loadAssets() {
  const response = await fetch('/api/knowledge-assets');
  if (!response.ok) throw new Error('产出物数据加载失败');
  renderAssets(await response.json());
}

async function loadDeliverableSummary() {
  const response = await fetch('/api/cmmi/evidence/summary');
  if (!response.ok) throw new Error('产出物证据覆盖范围加载失败');
  const item = (await response.json()).evidence?.deliverable;
  document.querySelector('#deliverable-status').textContent = item ? `已导入 ${item.rows} 条产出物证据 · 最近上传 ${item.latest_upload}` : '可拖入产出物评价表；当前真实产出物基线会保留并显示在下方。';
}

async function uploadDeliverableEvidence(file) {
  if (!file) return;
  const status = document.querySelector('#deliverable-status');
  status.textContent = `正在校验并导入 ${file.name}…`;
  const body = new FormData(); body.append('file', file);
  try {
    const response = await fetch('/api/cmmi/evidence/deliverable', { method: 'POST', body });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '产出物证据上传失败');
    status.textContent = `${payload.filename} · 已导入 ${payload.row_count} 条产出物证据`;
    await Promise.all([loadDeliverableSummary(), loadAssets()]);
  } catch (error) { status.textContent = `导入失败：${error.message}`; }
}

function bindDeliverableUpload() {
  const zone = document.querySelector('.evidence-drop[data-evidence-type="deliverable"]');
  const input = document.querySelector('#deliverable-file');
  zone.querySelector('.upload-select').addEventListener('click', () => input.click());
  input.addEventListener('change', () => uploadDeliverableEvidence(input.files[0]));
  ['dragenter', 'dragover'].forEach((event) => zone.addEventListener(event, (item) => { item.preventDefault(); zone.classList.add('dragging'); }));
  ['dragleave', 'drop'].forEach((event) => zone.addEventListener(event, (item) => { item.preventDefault(); zone.classList.remove('dragging'); }));
  zone.addEventListener('drop', (event) => uploadDeliverableEvidence(event.dataTransfer.files[0]));
}

bindDeliverableUpload();
Promise.all([loadAssets(), loadDeliverableSummary()]).catch((error) => { document.querySelector('#baseline-note').textContent = error.message; });
window.addEventListener('resize', () => Object.values(assetCharts).forEach((chart) => chart.resize()));
window.addEventListener('themechange', () => loadAssets().catch(() => {}));
