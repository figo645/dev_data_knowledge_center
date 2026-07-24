const fmt = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const rate = value => value == null || value === '' ? '--' : `${fmt.format(value)} / 100 SP`;
const grain = document.querySelector('#grain');
const dimension = document.querySelector('#dimension');
const member = document.querySelector('#member');
const memberLabel = document.querySelector('#member-label');
const chartElement = document.querySelector('#chart');
const statuses = document.querySelector('#statuses');
const dialog = document.querySelector('#dialog');
let catalog;
let chart;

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
  chartElement.className = '';
  chart ??= window.echarts.init(chartElement, null, { renderer: 'canvas' });
  if (!periods.length) {
    chart.clear();
    chart.setOption({ title: { text: '当前筛选条件下没有趋势数据', left: 'center', top: 'middle', textStyle: { color: '#61757b', fontSize: 14, fontWeight: 400 } } });
    return;
  }
  const labels = periods.map(row => row.period_label);
  chart.setOption({
    animationDuration: 250, color: ['#087e8b', '#d14d72'],
    tooltip: { trigger: 'axis', valueFormatter: value => `${fmt.format(value)} / 100 SP` },
    legend: { bottom: 0, data: ['百人天吞吐量', '百人天缺陷率'] },
    grid: { left: 58, right: 28, top: 24, bottom: 62 },
    xAxis: { type: 'category', boundaryGap: false, data: labels, axisLabel: { color: '#61757b', hideOverlap: true } },
    yAxis: { type: 'value', min: 0, name: '每 100 故事点', nameTextStyle: { color: '#61757b' }, axisLabel: { color: '#61757b' }, splitLine: { lineStyle: { color: '#e1e9e9' } } },
    dataZoom: labels.length > 18 ? [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 24 }] : [],
    series: [
      { name: '百人天吞吐量', type: 'line', smooth: true, showSymbol: false, data: periods.map(row => Number(row.throughput_per_100_points) || 0), lineStyle: { width: 2.5 } },
      { name: '百人天缺陷率', type: 'line', smooth: true, showSymbol: false, data: periods.map(row => Number(row.defects_per_100_points) || 0), lineStyle: { width: 2.5 } }
    ]
  }, { notMerge: true });
}
function escapeHtml(value) { const node = document.createElement('span'); node.textContent = value ?? ''; return node.innerHTML; }
async function refresh() {
  const params = new URLSearchParams({ grain: grain.value, dimension: dimension.value, value: member.value });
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
}
async function initialize() {
  catalog = await get('/api/options');
  fill(grain, catalog.grains, 'month'); fill(dimension, catalog.dimensions, 'all'); updateMembers();
  statuses.value = catalog.completed_statuses.join('\n'); await refresh();
  grain.addEventListener('change', refresh);
  dimension.addEventListener('change', () => { updateMembers(); refresh(); });
  member.addEventListener('change', refresh);
  window.addEventListener('resize', () => chart?.resize());
}
document.querySelector('#settings').addEventListener('click', () => dialog.showModal());
document.querySelector('#save').addEventListener('click', async event => {
  event.preventDefault();
  await get('/api/settings/completed-statuses', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ statuses: statuses.value.split('\n') }) });
  dialog.close(); refresh();
});
initialize().catch(error => showChartError(`看板加载失败：${error.message}`));
