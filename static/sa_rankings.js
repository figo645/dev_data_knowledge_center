let grain = 'quarter';
let selectedPeriod = '';
let data;
let chart;
const fmt = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const strip = document.querySelector('#period-strip');
const teamRows = document.querySelector('#team-rows');

async function load() {
  const params = new URLSearchParams({ grain, period: selectedPeriod });
  data = await (await fetch(`/api/sa-rankings?${params}`)).json();
  selectedPeriod = data.period;
  renderPeriodStrip();
  render();
}

function renderPeriodStrip() {
  strip.replaceChildren(...data.periods.map(item => {
    const button = document.createElement('button');
    button.textContent = item.period_label;
    button.className = item.period_start === selectedPeriod ? 'active' : '';
    button.addEventListener('click', () => { selectedPeriod = item.period_start; load(); });
    return button;
  }));
}

function render() {
  const architects = data.rows.filter(row => row.entity_type === 'architect');
  const teams = data.rows.filter(row => row.entity_type === 'team');
  chart ??= echarts.init(document.querySelector('#sa-chart'));
  chart.setOption({
    grid: { left: 160, right: 40, top: 24, bottom: 25 },
    xAxis: { type: 'value', max: 100, axisLabel: { color: '#a0a6a9' }, splitLine: { lineStyle: { color: '#303337' } } },
    yAxis: { type: 'category', data: architects.map(row => row.entity_name).reverse(), axisLabel: { color: '#f3f4f4' } },
    tooltip: { trigger: 'axis' },
    series: [{ type: 'bar', data: architects.map(row => row.score).reverse(), itemStyle: { color: '#58d9db' }, label: { show: true, position: 'right', formatter: '{c} 分' } }]
  }, { notMerge: true });
  teamRows.innerHTML = teams.map(row => `<tr><td>${row.rank}</td><td>${row.entity_name}</td><td>${fmt.format(row.score)}</td><td>${fmt.format(row.throughput)} / 100 SP</td><td>${fmt.format(row.defects)} / 100 SP</td></tr>`).join('');
}

document.querySelectorAll('#grain button').forEach(button => button.addEventListener('click', () => {
  grain = button.dataset.v;
  selectedPeriod = '';
  document.querySelectorAll('#grain button').forEach(item => item.classList.toggle('active', item === button));
  load();
}));
window.addEventListener('resize', () => chart?.resize());
load();
