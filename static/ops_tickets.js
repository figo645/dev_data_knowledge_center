const state = { endpoint: '全部', payload: null };
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const trendChart = echarts.init(document.querySelector('#trend-chart'));
const categoryChart = echarts.init(document.querySelector('#category-chart'));
const groupChart = echarts.init(document.querySelector('#group-chart'));
const statusChart = echarts.init(document.querySelector('#status-chart'));

function num(value) { return Number(value || 0); }
function text(value) { return String(value ?? '').replace(/[&<>'"]/g, (character) => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', "'":'&#39;', '"':'&quot;' })[character]); }

function chartTheme() {
  const theme = getChartThemeTokens();
  return { theme, tooltip: { backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text } } };
}

function renderKpis(payload) {
  const labels = { ticket_count:'工单总量', resolved_count:'已解决', active_count:'处理中', overdue_count:'逾期工单', overdue_rate:'逾期率', vip_count:'VIP 工单' };
  const keys = ['ticket_count', 'resolved_count', 'active_count', 'overdue_count', 'overdue_rate', 'vip_count'];
  document.querySelector('#kpis').innerHTML = keys.map((key) => `<article><span>${labels[key]}</span><strong>${number.format(num(payload.summary[key]))}${key === 'overdue_rate' ? '%' : ''}</strong></article>`).join('');
  document.querySelector('#ops-scope').textContent = `${payload.latest_period || '--'} · ${payload.endpoint} · 真实工单数据按创建时间聚合`;
}

function renderTrend(payload) {
  const rows = payload.trend || []; const { theme, tooltip } = chartTheme();
  trendChart.setOption({ color:[theme.cyan, '#6f9ff5', theme.coral], tooltip:{...tooltip, trigger:'axis'}, legend:{bottom:4,data:['工单量','已解决','逾期率'],textStyle:{color:theme.muted}}, grid:{left:54,right:52,top:28,bottom:56}, xAxis:{type:'category',data:rows.map((row) => row.period_label),axisLabel:{color:theme.muted},axisLine:{lineStyle:{color:theme.line}}}, yAxis:[{type:'value',name:'工单',nameTextStyle:{color:theme.muted},axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}},{type:'value',name:'逾期率',nameTextStyle:{color:theme.muted},axisLabel:{color:theme.muted,formatter:'{value}%'},splitLine:{show:false}}], series:[{name:'工单量',type:'bar',barMaxWidth:28,data:rows.map((row) => num(row.ticket_count))},{name:'已解决',type:'bar',barMaxWidth:28,data:rows.map((row) => num(row.resolved_count))},{name:'逾期率',type:'line',smooth:true,yAxisIndex:1,data:rows.map((row) => num(row.overdue_rate)),symbolSize:7}]}, { notMerge:true });
}

function renderCategory(payload) {
  const rows = payload.categories || []; const { theme, tooltip } = chartTheme();
  categoryChart.setOption({ tooltip:{...tooltip, trigger:'item',formatter:(item) => `${item.name}<br/>工单 ${number.format(item.value)} · 逾期 ${number.format(item.data.overdue_count || 0)}`}, legend:{bottom:2,type:'scroll',textStyle:{color:theme.muted}}, series:[{type:'pie',radius:['40%','70%'],label:{show:false},itemStyle:{borderColor:theme.surface,borderWidth:2},data:rows.map((row) => ({name:row.name,value:num(row.value),overdue_count:num(row.overdue_count)}))}]}, { notMerge:true });
}

function renderGroups(payload) {
  const rows = [...(payload.resolution_groups || [])].reverse(); const { theme, tooltip } = chartTheme();
  groupChart.setOption({ color:[theme.cyan, theme.coral], tooltip:{...tooltip, trigger:'axis',axisPointer:{type:'shadow'}}, legend:{bottom:2,data:['处理中','逾期'],textStyle:{color:theme.muted}}, grid:{left:145,right:34,top:24,bottom:48}, xAxis:{type:'value',axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}}, yAxis:{type:'category',data:rows.map((row) => row.name),axisLabel:{color:theme.text,width:130,overflow:'truncate'},axisLine:{show:false},axisTick:{show:false}}, series:[{name:'处理中',type:'bar',stack:'load',data:rows.map((row) => num(row.active_count))},{name:'逾期',type:'bar',stack:'load',data:rows.map((row) => num(row.overdue_count))}]}, { notMerge:true });
}

function renderStatuses(payload) {
  const rows = payload.statuses || []; const { theme, tooltip } = chartTheme();
  statusChart.setOption({ tooltip:{...tooltip, trigger:'item',formatter:(item) => `${item.name}<br/>工单 ${number.format(item.value)} · 逾期 ${number.format(item.data.overdue_count || 0)}`}, legend:{right:18,top:'center',orient:'vertical',type:'scroll',textStyle:{color:theme.muted}}, series:[{type:'pie',radius:['43%','70%'],center:['36%','50%'],label:{show:false},itemStyle:{borderColor:theme.surface,borderWidth:2},data:rows.map((row) => ({name:row.name,value:num(row.value),overdue_count:num(row.overdue_count)}))}]}, { notMerge:true });
}

function renderTickets(payload) {
  const rows = payload.recent || [];
  document.querySelector('#tickets').innerHTML = rows.length ? rows.map((row) => `<tr><td>${text(row.ticket_id)}</td><td>${text(row.endpoint)}</td><td>${text(row.priority || '--')}</td><td>${text(row.status || '--')}</td><td>${text(row.resolution_group || '--')}</td><td>${text(row.category_1 || '--')}</td><td class="ticket-summary">${text(row.summary || '--')}</td><td><span class="overdue-${row.overdue === 't' || row.overdue === true ? 'yes' : 'no'}">${row.overdue === 't' || row.overdue === true ? '逾期' : '正常'}</span></td></tr>`).join('') : '<tr><td colspan="8">当前筛选范围没有工单记录。</td></tr>';
}

function insightContext(subject, extra = {}) {
  const payload = state.payload || {}; const summary = payload.summary || {};
  return { assessment_kind:'ops_ticket_analysis', subject, endpoint:payload.endpoint || state.endpoint, period:payload.latest_period || '', ticket_count:num(summary.ticket_count), resolved_count:num(summary.resolved_count), active_count:num(summary.active_count), overdue_count:num(summary.overdue_count), overdue_rate:num(summary.overdue_rate), vip_count:num(summary.vip_count), trend:(payload.trend || []).map((row) => ({period:row.period_label,tickets:num(row.ticket_count),resolved:num(row.resolved_count),overdue_rate:num(row.overdue_rate)})), category_breakdown:(payload.categories || []).map((row) => ({name:row.name,count:num(row.value),overdue_count:num(row.overdue_count)})), resolution_group_breakdown:(payload.resolution_groups || []).map((row) => ({name:row.name,count:num(row.ticket_count),active_count:num(row.active_count),overdue_count:num(row.overdue_count)})), data_notice:'基于真实 B/C 端运维工单，按创建时间聚合；逾期状态以源工单标记为准。', ...extra };
}

async function load() {
  const response = await fetch(`/api/ops-tickets?${new URLSearchParams({ endpoint:state.endpoint })}`);
  const payload = await response.json(); if (!response.ok) throw new Error(payload.error || '运维工单数据加载失败');
  state.payload = payload; renderKpis(payload); renderTrend(payload); renderCategory(payload); renderGroups(payload); renderStatuses(payload); renderTickets(payload);
}

document.querySelectorAll('#endpoint button').forEach((button) => button.addEventListener('click', () => { state.endpoint = button.dataset.value; document.querySelectorAll('#endpoint button').forEach((item) => item.classList.toggle('active', item === button)); load().catch((error) => { document.querySelector('#status').textContent = error.message; }); }));
bindChartInsight(document.querySelector('#ai-ops-trend'), () => insightContext('运维工单运行态势'));
bindChartInsight(document.querySelector('#ai-ops-category'), () => insightContext('运维工单分类热点'));
bindChartInsight(document.querySelector('#ai-ops-groups'), () => insightContext('运维解决组负载与逾期风险'));
bindChartInsight(document.querySelector('#ai-ops-status'), () => insightContext('运维工单状态与风险结构'));
categoryChart.on('click', (item) => requestAi(insightContext(`${item.name} 分类问题观察`, { selected_category:item.name, selected_category_count:item.value, selected_category_overdue:num(item.data.overdue_count) })));
groupChart.on('click', (item) => { const row = (state.payload?.resolution_groups || []).find((group) => group.name === item.name); if (row) requestAi(insightContext(`${row.name} 解决组负载观察`, { selected_resolution_group:row.name, selected_group_ticket_count:num(row.ticket_count), selected_group_active_count:num(row.active_count), selected_group_overdue_count:num(row.overdue_count) })); });
statusChart.on('click', (item) => requestAi(insightContext(`${item.name} 状态风险观察`, { selected_status:item.name, selected_status_count:item.value, selected_status_overdue:num(item.data.overdue_count) })));
window.addEventListener('resize', () => [trendChart, categoryChart, groupChart, statusChart].forEach((chart) => chart.resize()));
window.addEventListener('themechange', () => { if (state.payload) { renderTrend(state.payload); renderCategory(state.payload); renderGroups(state.payload); renderStatuses(state.payload); } });
load().catch((error) => { document.querySelector('#status').textContent = error.message; });
