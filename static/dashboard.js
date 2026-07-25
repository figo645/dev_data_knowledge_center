const fmt = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const rate = value => value == null || value === '' ? '--' : fmt.format(value);
const grain = document.querySelector('#grain');
const dimension = document.querySelector('#dimension');
const member = document.querySelector('#member');
const memberLabel = document.querySelector('#member-label');
const chartElement = document.querySelector('#chart');
const statuses = document.querySelector('#statuses');
const dialog = document.querySelector('#dialog');
let catalog;
let chart;
let governanceChart;
let governancePayload;
let deliveryMixChart;
let deliveryMixPayload;

async function get(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
function fill(select, values, selected) {
  select.replaceChildren(...values.map(item => new Option(item.label || item.value, item.value)));
  if (selected) select.value = selected;
}
function updateMembers() {
  const values = catalog.members[dimension.value] || [];
  fill(member, values, dimension.value === 'all' ? '全部' : values[0]?.value);
  memberLabel.firstChild.textContent = dimension.options[dimension.selectedIndex].text;
}
function showChartError(message) {
  chartElement.className = 'chart-error';
  chartElement.textContent = message;
}
function renderChart(periods) {
  if (!window.echarts) return showChartError('ECharts 加载失败，无法绘制趋势图。');
  const theme = getChartThemeTokens(); const muted = theme.muted; const grid = theme.chartGrid;
  chartElement.className = '';
  chart ??= window.echarts.init(chartElement, null, { renderer: 'canvas' });
  if (!periods.length) {
    chart.clear();
    chart.setOption({ title: { text: '当前筛选条件下没有趋势数据', left: 'center', top: 'middle', textStyle: { color: muted, fontSize: 14, fontWeight: 400 } } });
    return;
  }
  const labels = periods.map(row => row.period_label);
  chart.setOption({
    animationDuration: 250, color: ['#087e8b', '#d14d72'],
    tooltip: { trigger: 'axis', backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text }, valueFormatter: value => fmt.format(value) },
    legend: { bottom: 0, data: ['百人天吞吐量', '百人天缺陷率'], textStyle: { color: muted } },
    grid: { left: 58, right: 28, top: 24, bottom: 62 },
    xAxis: { type: 'category', boundaryGap: false, data: labels, axisLabel: { color: muted, hideOverlap: true }, axisLine: { lineStyle: { color: grid } } },
    yAxis: { type: 'value', min: 0, name: '每 100 故事点', nameTextStyle: { color: muted }, axisLabel: { color: muted }, splitLine: { lineStyle: { color: grid } } },
    dataZoom: labels.length > 18 ? [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 24 }] : [],
    series: [
      { name: '百人天吞吐量', type: 'line', smooth: true, showSymbol: false, data: periods.map(row => Number(row.throughput_per_100_points) || 0), lineStyle: { width: 2.5 } },
      { name: '百人天缺陷率', type: 'line', smooth: true, showSymbol: false, data: periods.map(row => Number(row.defects_per_100_points) || 0), lineStyle: { width: 2.5 } }
    ]
  }, { notMerge: true });
}
function renderGovernanceChart(payload) {
  const element = document.querySelector('#governance-chart');
  if (!element) return;
  if (!window.echarts) { element.textContent = 'ECharts 加载失败，无法绘制治理趋势图。'; return; }
  element.className = '';
  element.setAttribute('role', 'img');
  element.textContent = '';
  const theme = getChartThemeTokens(); const muted = theme.muted; const grid = theme.chartGrid;
  const rows = payload.periods || []; const labels = rows.map(row => row.period_label);
  governanceChart ??= window.echarts.init(element, null, { renderer: 'canvas' });
  const note = document.querySelector('#governance-note');
  if (note) note.textContent = payload.asset_note || '按月份观察沟通活动与交付效能的关系，产出物以组织级证据呈现。';
  governanceChart.setOption({
    animationDuration: 250, color: ['#087e8b', '#d14d72', '#3d7bd9', '#e0a62e', '#8c6dd7'],
    tooltip: { trigger: 'axis', backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text }, valueFormatter: value => value == null ? '--' : fmt.format(value) },
    legend: { bottom: 0, type: 'scroll', data: ['百人天吞吐量', '百人天缺陷率', '会议数量', '带日期产出物累计', '当前产出物基线'], textStyle: { color: muted } },
    grid: { left: 58, right: 58, top: 24, bottom: 62 },
    xAxis: { type: 'category', data: labels, axisLabel: { color: muted, hideOverlap: true }, axisLine: { lineStyle: { color: grid } } },
    yAxis: [{ type: 'value', min: 0, name: '每 100 故事点', nameTextStyle: { color: muted }, axisLabel: { color: muted }, splitLine: { lineStyle: { color: grid } } }, { type: 'value', min: 0, name: '会议 / 资产', nameTextStyle: { color: muted }, axisLabel: { color: muted }, splitLine: { show: false } }],
    dataZoom: labels.length > 18 ? [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 24 }] : [],
    series: [
      { name: '百人天吞吐量', type: 'line', smooth: true, showSymbol: false, data: rows.map(row => Number(row.throughput) || 0), lineStyle: { width: 2.5 } },
      { name: '百人天缺陷率', type: 'line', smooth: true, showSymbol: false, data: rows.map(row => Number(row.defects) || 0), lineStyle: { width: 2.5 } },
      { name: '会议数量', type: 'bar', yAxisIndex: 1, barMaxWidth: 18, data: rows.map(row => row.meeting_count == null ? null : Number(row.meeting_count)), itemStyle: { opacity: .72 } },
      { name: '带日期产出物累计', type: 'line', yAxisIndex: 1, smooth: true, showSymbol: false, data: rows.map(row => Number(row.dated_asset_cumulative) || 0), lineStyle: { width: 2.2, type: 'dashed' } },
      { name: '当前产出物基线', type: 'scatter', yAxisIndex: 1, symbolSize: 13, data: rows.map(row => row.current_asset_baseline == null ? null : Number(row.current_asset_baseline)), itemStyle: { color: '#8c6dd7' } }
    ]
  }, { notMerge: true });
}
function renderDeliveryMixChart(payload) {
  const element = document.querySelector('#delivery-mix-chart');
  if (!element) return;
  if (!window.echarts) { element.textContent = 'ECharts 加载失败，无法绘制吞吐量构成图。'; return; }
  const theme = getChartThemeTokens(); const muted = theme.muted; const grid = theme.chartGrid;
  const rows = payload.periods || []; const labels = rows.map(row => row.period_label);
  const note = document.querySelector('#delivery-mix-note');
  if (note) note.textContent = payload.notice || '按 Resolved 月份统计已完成交付事项。';
  deliveryMixChart ??= window.echarts.init(element, null, { renderer: 'canvas' });
  deliveryMixChart.setOption({
    animationDuration: 250,
    color: ['#087e8b', '#3d7bd9'],
    tooltip: { trigger: 'axis', backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text }, axisPointer: { type: 'shadow' }, formatter: (items) => {
      const index = items[0]?.dataIndex ?? 0; const row = rows[index] || {};
      return `<strong>${row.period_label || ''}</strong><br>完成吞吐量：${fmt.format(row.completed_total || 0)}<br>故事：${fmt.format(row.story_completed || 0)}（${rate(row.story_share_percent)}%）<br>技术需求：${fmt.format(row.technical_completed || 0)}（${rate(row.technical_share_percent)}%）`;
    } },
    legend: { bottom: 0, data: ['故事', '技术需求'], textStyle: { color: muted } },
    grid: { left: 52, right: 28, top: 24, bottom: 62 },
    xAxis: { type: 'category', data: labels, axisLabel: { color: muted, hideOverlap: true }, axisLine: { lineStyle: { color: grid } } },
    yAxis: { type: 'value', min: 0, name: '完成工作项数', nameTextStyle: { color: muted }, axisLabel: { color: muted }, splitLine: { lineStyle: { color: grid } } },
    dataZoom: labels.length > 18 ? [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 24 }] : [],
    graphic: rows.length ? [] : [{ type: 'text', left: 'center', top: 'middle', style: { text: '当前范围没有已完成的故事或技术需求', fill: muted, font: '14px sans-serif' } }],
    series: [
      { name: '故事', type: 'bar', stack: 'delivery', barMaxWidth: 32, data: rows.map(row => Number(row.story_completed || 0)) },
      { name: '技术需求', type: 'bar', stack: 'delivery', barMaxWidth: 32, data: rows.map(row => Number(row.technical_completed || 0)) }
    ]
  }, { notMerge: true });
}
function renderDeliveryMixUnavailable(error) {
  const element = document.querySelector('#delivery-mix-chart');
  if (!element) return;
  deliveryMixPayload = null; deliveryMixChart?.dispose(); deliveryMixChart = null;
  element.className = 'governance-unavailable'; element.textContent = '月度吞吐量构成暂不可用，核心交付效能数据仍可正常查看。';
  const note = document.querySelector('#delivery-mix-note'); if (note) note.textContent = '吞吐量构成依赖完成状态与 Resolved 日期。';
  console.warn('Dashboard delivery mix is unavailable.', error);
}
function renderGovernanceUnavailable(error) {
  const element = document.querySelector('#governance-chart');
  const note = document.querySelector('#governance-note');
  governancePayload = null;
  governanceChart?.dispose();
  governanceChart = null;
  if (!element) {
    console.warn('Dashboard governance panel is unavailable in this page template.', error);
    return;
  }
  element.className = 'governance-unavailable';
  element.setAttribute('role', 'status');
  element.textContent = '治理趋势暂不可用：当前服务尚未部署该接口。核心交付效能数据仍可正常查看。';
  if (note) note.textContent = '治理趋势需要 /api/dashboard-governance 接口。请使用与当前前端版本匹配的服务；接口恢复后会自动重新加载。';
  // Keep diagnostics available in DevTools without exposing backend HTML in the UI.
  console.warn('Dashboard governance trend is unavailable.', error);
}
function escapeHtml(value) { const node = document.createElement('span'); node.textContent = value ?? ''; return node.innerHTML; }
async function refresh() {
  const params = new URLSearchParams({ grain: grain.value, dimension: dimension.value, value: member.value });
  // Delivery metrics are the required dashboard contract. Governance is an additive
  // capability, so an older backend must not turn its missing endpoint into a full-page failure.
  const data = await get(`/api/metrics?${params}`);
  const summary = data.summary || {};
  const label = grain.options[grain.selectedIndex].text;
  document.querySelector('#throughput').textContent = rate(summary.throughput_per_100_points);
  document.querySelector('#defects').textContent = rate(summary.defects_per_100_points);
  document.querySelector('#points').textContent = `${fmt.format(summary.delivery_points || 0)} SP`;
  document.querySelector('#issues').textContent = fmt.format(summary.completed_delivery || 0);
  document.querySelector('#trend-title').textContent = `按完成${label}`;
  document.querySelector('#table-title').textContent = `${label}明细`;
  document.querySelector('#period-heading').textContent = `完成${label}`;
  document.querySelector('#rows').innerHTML = data.periods.map(row => `<tr><td>${escapeHtml(row.period_label)}</td><td>${fmt.format(row.completed_delivery)}</td><td>${fmt.format(row.delivery_points)} SP</td><td>${fmt.format(row.completed_defects)}</td><td>${rate(row.throughput_per_100_points)}</td><td>${rate(row.defects_per_100_points)}</td></tr>`).join('') || '<tr><td colspan="6">当前筛选条件下没有可统计的已完成事项。</td></tr>';
  renderChart(data.periods);
  try {
    const deliveryMix = await get(`/api/dashboard-delivery-mix?${params}`);
    deliveryMixPayload = deliveryMix;
    renderDeliveryMixChart(deliveryMix);
  } catch (error) {
    renderDeliveryMixUnavailable(error);
  }
  try {
    const governance = await get(`/api/dashboard-governance?${params}`);
    governancePayload = governance;
    renderGovernanceChart(governance);
  } catch (error) {
    renderGovernanceUnavailable(error);
  }
}
async function initialize() {
  catalog = await get('/api/options');
  fill(grain, catalog.grains, 'month'); fill(dimension, catalog.dimensions, 'all'); updateMembers();
  statuses.value = catalog.completed_statuses.join('\n'); await refresh();
  grain.addEventListener('change', refresh);
  dimension.addEventListener('change', () => { updateMembers(); refresh(); });
  member.addEventListener('change', refresh);
  window.addEventListener('resize', () => { chart?.resize(); deliveryMixChart?.resize(); governanceChart?.resize(); });
}
document.querySelector('#settings').addEventListener('click', () => dialog.showModal());
document.querySelector('#save').addEventListener('click', async event => {
  event.preventDefault();
  await get('/api/settings/completed-statuses', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ statuses: statuses.value.split('\n') }) });
  dialog.close(); refresh();
});
initialize().catch(error => showChartError(`看板加载失败：${error.message}`));
window.addEventListener('themechange', () => refresh());
bindChartInsight(document.querySelector('#ai-dashboard'), () => ({subject: document.querySelector('#trend-title').textContent, period: grain.options[grain.selectedIndex].text, throughput: document.querySelector('#throughput').textContent, defects: document.querySelector('#defects').textContent, delivery_points: document.querySelector('#points').textContent}));
bindChartInsight(document.querySelector('#ai-delivery-mix'), () => ({subject: '月度完成吞吐量构成', time_grain: '月度', comparison_dimension: dimension.options[dimension.selectedIndex].text, delivery_mix_periods: deliveryMixPayload?.periods || [], delivery_mix_notice: deliveryMixPayload?.notice || ''}));
bindChartInsight(document.querySelector('#ai-governance'), () => ({ subject: '产出物累积与沟通节奏', time_grain: grain.options[grain.selectedIndex].text, comparison_dimension: dimension.options[dimension.selectedIndex].text, throughput: document.querySelector('#throughput').textContent, defects: document.querySelector('#defects').textContent, governance_periods: governancePayload?.periods || [], asset_note: governancePayload?.asset_note || '' }));
