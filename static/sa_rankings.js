let grain = 'quarter';
let selectedPeriod = '';
let data;
let chart;
const fmt = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const strip = document.querySelector('#period-strip');
const teamRows = document.querySelector('#team-rows');
const architectCards = document.querySelector('#architect-cards');
const architectDetail = document.querySelector('#architect-detail');
const loadStatus = document.querySelector('#sa-load-status');
const maskName = (name) => name && name !== '未映射 SA' ? `${String(name).trim().charAt(0)}*` : '未映射';
const metricValue = (value) => value == null || value === '' ? '--' : fmt.format(value);

function showArchitectDetail(architect, teams) {
  document.querySelector('#architect-detail-period').textContent = `${data.period} · 团队组合`;
  document.querySelector('#architect-detail-title').textContent = `${maskName(architect.entity_name)} 管辖团队指标`;
  document.querySelector('#architect-detail-summary').textContent = `共 ${teams.length} 个当前有效团队 · 沟通计数 ${fmt.format(architect.meeting_count || 0)} · CMMI 量化观察 ${architect.cmmi_quantitative_score == null ? '--' : fmt.format(architect.cmmi_quantitative_score)}`;
  document.querySelector('#architect-detail-rows').innerHTML = teams.length ? teams.map(team => `<tr><td>${team.entity_name}</td><td>${metricValue(team.score)}</td><td>${metricValue(team.throughput)}</td><td>${metricValue(team.defects)}</td><td>${metricValue(team.meeting_count)}</td><td>${metricValue(team.cmmi_quantitative_score)}</td></tr>`).join('') : '<tr><td colspan="6">当前周期没有可展示的团队量化记录。</td></tr>';
  architectDetail.showModal();
}

async function load() {
  const params = new URLSearchParams({ grain, period: selectedPeriod });
  loadStatus.textContent = '正在读取数据库中的 SA 排名数据。';
  try {
    const response = await fetch(`/api/sa-rankings?${params}`, { cache: 'no-store' });
    if (!response.ok) throw new Error(`服务返回 ${response.status}`);
    data = await response.json();
    if (!data.rows?.length) throw new Error('当前周期没有 SA 排名记录');
    selectedPeriod = data.period;
    renderPeriodStrip();
    render();
    loadStatus.textContent = `已加载 ${data.rows.filter(row => row.entity_type === 'architect').length} 位架构师和 ${data.rows.filter(row => row.entity_type === 'team').length} 个团队的数据库排名。`;
  } catch (error) {
    loadStatus.textContent = `SA 排名数据暂不可用：${error.message}。请确认 Flask 服务与 PostgreSQL 已启动后刷新页面。`;
    architectCards.replaceChildren();
    teamRows.innerHTML = '<tr><td colspan="8">排名数据暂不可用。</td></tr>';
    chart?.clear();
  }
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
  const architects = data.rows.filter(row => row.entity_type === 'architect').sort((left, right) => Number(left.rank) - Number(right.rank));
  const teams = data.rows.filter(row => row.entity_type === 'team').sort((left, right) => Number(left.rank) - Number(right.rank));
  architectCards.replaceChildren(...architects.map((row, index) => { const card = document.createElement('article'); const managedTeams = data.portfolios?.[row.entity_name] || []; card.className = `architect-card${index < 3 ? ' is-top' : ''}`; card.tabIndex = 0; card.setAttribute('role', 'button'); card.setAttribute('aria-label', `查看${maskName(row.entity_name)}的${managedTeams.length}个团队指标`); card.innerHTML = `<header><h3>${maskName(row.entity_name)}</h3><span class="architect-rank">#${row.rank}</span></header><div class="architect-score"><strong>${fmt.format(row.score)}</strong><span>综合得分</span></div><div class="architect-metrics"><div><span>负责团队</span><strong>${fmt.format(row.team_count || 0)}</strong></div><div><span>沟通计数</span><strong>${fmt.format(row.meeting_count || 0)}</strong></div><div><span>CMMI 观察</span><strong>${row.cmmi_quantitative_score == null ? '--' : fmt.format(row.cmmi_quantitative_score)}</strong></div></div>`; const open = () => showArchitectDetail(row, managedTeams); card.addEventListener('click', open); card.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); } }); return card; }));
  chart ??= echarts.init(document.querySelector('#sa-chart'));
  const theme = getChartThemeTokens();
  chart.setOption({
    grid: { left: 160, right: 40, top: 24, bottom: 25 },
    xAxis: { type: 'value', max: 100, axisLabel: { color: theme.muted }, splitLine: { lineStyle: { color: theme.chartGrid } } },
    yAxis: { type: 'category', data: architects.map(row => maskName(row.entity_name)).reverse(), axisLabel: { color: theme.text } },
    tooltip: { trigger: 'axis', backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text } },
    series: [{ type: 'bar', data: architects.map(row => row.score).reverse(), itemStyle: { color: theme.cyan }, label: { show: true, position: 'right', color: theme.text, formatter: '{c} 分' } }]
  }, { notMerge: true });
  teamRows.innerHTML = teams.map(row => `<tr><td><span class="rank-pill">#${row.rank}</span></td><td>${row.entity_name}</td><td>${maskName(row.architect)}</td><td class="score-cell">${fmt.format(row.score)}</td><td><span class="metric-chip">${fmt.format(row.throughput)}</span></td><td><span class="metric-chip">${fmt.format(row.defects)}</span></td><td>${row.meeting_count == null ? '--' : fmt.format(row.meeting_count)}</td><td>${row.cmmi_quantitative_score == null ? '--' : fmt.format(row.cmmi_quantitative_score)}</td></tr>`).join('');
  teamRows.querySelectorAll('tr').forEach((element,index)=>element.addEventListener('click',()=>requestAi({subject:teams[index].entity_name,architect:maskName(teams[index].architect),period:data.period,throughput:teams[index].throughput,defects:teams[index].defects,meeting_count:teams[index].meeting_count,cmmi_quantitative_score:teams[index].cmmi_quantitative_score,rank:teams[index].rank,score:teams[index].score})));
}

document.querySelectorAll('#grain button').forEach(button => button.addEventListener('click', () => {
  grain = button.dataset.v;
  selectedPeriod = '';
  document.querySelectorAll('#grain button').forEach(item => item.classList.toggle('active', item === button));
  load();
}));
window.addEventListener('resize', () => chart?.resize());
window.addEventListener('themechange', () => { if (data) render(); });
load();
bindChartInsight(document.querySelector('#ai-sa'),()=>{const architects=(data?.rows||[]).filter(row=>row.entity_type==='architect');const average=key=>architects.length?architects.reduce((sum,row)=>sum+Number(row[key]||0),0)/architects.length:0;return {subject:'架构师综合效率排名',period:data?.period||'当前期间',ranking_scope:'SA 负责团队组合',throughput:average('throughput'),defects:average('defects'),architect_count:architects.length}});
