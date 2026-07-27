const encyclopediaState = { metrics: [], category: '全部', query: '', chart: null, activeMetric: null };
const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));

function filteredMetrics() {
  const search = encyclopediaState.query.trim().toLowerCase();
  return encyclopediaState.metrics.filter(metric => {
    const inCategory = encyclopediaState.category === '全部' || metric.category === encyclopediaState.category;
    const text = [metric.name, metric.category, metric.standard, metric.source, metric.definition].join(' ').toLowerCase();
    return inCategory && (!search || text.includes(search));
  });
}

function renderCategories() {
  const categories = ['全部', ...new Set(encyclopediaState.metrics.map(metric => metric.category))];
  const root = byId('metric-categories'); root.replaceChildren(...categories.map(category => {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = category;
    button.classList.toggle('active', category === encyclopediaState.category); button.setAttribute('aria-pressed', String(category === encyclopediaState.category));
    button.onclick = () => { encyclopediaState.category = category; renderCategories(); renderMetrics(); };
    return button;
  }));
}

function renderMetrics() {
  const visible = filteredMetrics();
  byId('metric-result-count').textContent = `显示 ${visible.length} 个受管指标`;
  const root = byId('metric-grid');
  root.replaceChildren(...visible.map(metric => {
    const card = document.createElement('article'); card.className = 'metric-card';
    card.innerHTML = `<div class="metric-card-head"><span>${esc(metric.category)}</span><b>${esc(metric.unit)}</b></div><h3>${esc(metric.name)}</h3><p>${esc(metric.definition)}</p><dl><div><dt>标准</dt><dd>${esc(metric.standard)}</dd></div><div><dt>系统出处</dt><dd>${esc(metric.source)}</dd></div></dl><footer><a href="${esc(metric.page)}">${esc(metric.page_label)}</a><button type="button" aria-label="查看${esc(metric.name)}百科详情">阅读百科 <span aria-hidden="true">→</span></button></footer>`;
    card.querySelector('button').onclick = () => openMetric(metric.id); return card;
  }));
  if (!visible.length) root.innerHTML = '<p class="library-empty">没有匹配的指标。请尝试名称、来源表或标准关键词。</p>';
}

function displayValue(value, unit) { if (value == null || value === '') return '--'; return `${number.format(Number(value))}${unit === '%' ? '%' : unit === 'SP' ? ' SP' : unit === '小时' ? ' h' : unit === '场' ? ' 场' : unit === '项' ? ' 项' : unit === '次' ? ' 次' : unit === '分' ? ' 分' : unit === '名次' ? ' 名' : ''}`; }
function renderTrend(payload) {
  const metric = payload.metric; const trend = payload.trend || []; const summary = payload.summary || {}; const tokens = getChartThemeTokens();
  byId('metric-average').textContent = displayValue(summary.average, metric.unit); byId('metric-minimum').textContent = displayValue(summary.minimum, metric.unit); byId('metric-maximum').textContent = displayValue(summary.maximum, metric.unit);
  byId('metric-trend-unit').textContent = metric.unit; byId('metric-trend-note').textContent = payload.notice || '';
  encyclopediaState.chart?.dispose(); encyclopediaState.chart = echarts.init(byId('metric-trend-chart'));
  encyclopediaState.chart.setOption({ color:[tokens.cyan], tooltip:{trigger:'axis',backgroundColor:tokens.surface,borderColor:tokens.line,textStyle:{color:tokens.text},valueFormatter:value=>displayValue(value, metric.unit)}, grid:{left:48,right:18,top:26,bottom:42}, xAxis:{type:'category',data:trend.map(row=>row.period_label),axisLabel:{color:tokens.muted,hideOverlap:true},axisLine:{lineStyle:{color:tokens.line}}}, yAxis:{type:'value',axisLabel:{color:tokens.muted},splitLine:{lineStyle:{color:tokens.chartGrid}}}, graphic:trend.length ? [] : [{type:'text',left:'center',top:'middle',style:{text:'暂无组织级月度事实',fill:tokens.muted,font:'14px sans-serif'}}], series:[{name:metric.name,type:'line',smooth:true,showSymbol:false,data:trend.map(row=>Number(row.value)),lineStyle:{width:2.5},areaStyle:{color:'rgba(8,126,139,.12)'}}] }, {notMerge:true});
}

async function openMetric(id) {
  const dialog = byId('metric-dialog'); const metric = encyclopediaState.metrics.find(item => item.id === id); if (!metric) return;
  encyclopediaState.activeMetric = id; byId('metric-dialog-category').textContent = metric.category; byId('metric-dialog-title').textContent = metric.name;
  byId('metric-standard').textContent = metric.standard; byId('metric-source').textContent = metric.source; byId('metric-formula').textContent = metric.formula; byId('metric-definition').textContent = metric.definition; byId('metric-history').textContent = metric.history; byId('metric-page-link').href = metric.page; byId('metric-page-link').firstChild.textContent = `打开 ${metric.page_label} 页面 `;
  dialog.showModal(); byId('metric-trend-note').textContent = '正在读取组织月度事实…';
  try { const response = await fetch(`/api/metric-encyclopedia?metric=${encodeURIComponent(id)}`); if (!response.ok) throw new Error('指标月度事实加载失败'); renderTrend(await response.json()); }
  catch (error) { byId('metric-trend-note').textContent = error.message; }
}

async function initialise() {
  const response = await fetch('/api/metric-encyclopedia'); if (!response.ok) throw new Error('指标目录加载失败');
  const payload = await response.json(); encyclopediaState.metrics = payload.metrics || []; byId('metric-count').textContent = number.format(encyclopediaState.metrics.length); renderCategories(); renderMetrics();
}
byId('metric-search').addEventListener('input', event => { encyclopediaState.query = event.target.value; renderMetrics(); });
byId('metric-dialog').addEventListener('close', () => { encyclopediaState.chart?.dispose(); encyclopediaState.chart = null; });
window.addEventListener('resize', () => encyclopediaState.chart?.resize());
window.addEventListener('themechange', () => { if (encyclopediaState.activeMetric && byId('metric-dialog').open) openMetric(encyclopediaState.activeMetric); });
initialise().catch(error => { byId('metric-result-count').textContent = error.message; });
