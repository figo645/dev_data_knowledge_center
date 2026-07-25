const state = { grain: 'month', metric: 'throughput', data: [], period: '' };
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const teams = echarts.init(document.querySelector('#team-chart'));
const asNumber = value => value === '' || value === null || value === undefined ? Number.NaN : Number(value);
const metricMeta = {
  throughput: { key: 'throughput', label: '百人天吞吐量', highIsBetter: true },
  defects: { key: 'defects', label: '百人天缺陷率', highIsBetter: false },
  communication: { key: 'meeting_count', label: '沟通管理记录数', highIsBetter: true },
  cmmi_quantitative: { key: 'cmmi_quantitative_score', label: 'CMMI 量化观察分', highIsBetter: true },
};

function groupByPeriod(records) { return records.reduce((result, row) => { (result[row.period_label] ??= []).push(row); return result; }, {}); }
function renderPeriods(grouped) {
  const strip = document.querySelector('#period-strip'); const labels = Object.keys(grouped);
  state.period = labels.at(-1) || '';
  strip.replaceChildren(...labels.map(label => { const button = document.createElement('button'); button.textContent = label; button.className = label === state.period ? 'active' : ''; button.onclick = () => { state.period = label; renderPeriodsActive(); renderTeams(grouped[label]); }; return button; }));
  renderTeams(grouped[state.period]);
}
function renderPeriodsActive() { document.querySelectorAll('#period-strip button').forEach(button => button.classList.toggle('active', button.textContent === state.period)); }
function renderTeams(rows) {
  if (!rows?.length) return;
  const meta = metricMeta[state.metric]; const key = meta.key;
  const avg = asNumber(rows[0][`${state.metric}_avg`]), max = asNumber(rows[0][`${state.metric}_max`]), min = asNumber(rows[0][`${state.metric}_min`]);
  document.querySelector('#period-title').textContent = `${state.period} · 团队横向排名`;
  document.querySelector('#average-label').textContent = `${meta.label}均值`;
  document.querySelector('#maximum-label').textContent = meta.highIsBetter ? '最高' : '最高（需关注）';
  document.querySelector('#minimum-label').textContent = meta.highIsBetter ? '最低' : '最低（更优）';
  document.querySelector('#average').textContent = Number.isFinite(avg) ? number.format(avg) : '--'; document.querySelector('#maximum').textContent = Number.isFinite(max) ? number.format(max) : '--'; document.querySelector('#minimum').textContent = Number.isFinite(min) ? number.format(min) : '--';
  document.querySelector('#above-label').textContent = meta.highIsBetter ? '高于均值' : '低于均值（更优）';
  document.querySelector('#below-label').textContent = meta.highIsBetter ? '低于均值' : '高于均值（需关注）';
  const ordered = [...rows].filter(row => Number.isFinite(asNumber(row[key]))).sort((left,right) => meta.highIsBetter ? asNumber(right[key]) - asNumber(left[key]) : asNumber(left[key]) - asNumber(right[key])); document.querySelector('.team-chart').style.setProperty('--teams',ordered.length);
  const chartRows = [...ordered].reverse(); const theme = getChartThemeTokens(); const tooltip = { backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text } };
  teams.setOption({animationDuration:250,tooltip:{...tooltip,trigger:'axis',axisPointer:{type:'shadow'},valueFormatter:value=>number.format(value)},grid:{left:220,right:42,top:25,bottom:22},xAxis:{type:'value',min:0,axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}},yAxis:{type:'category',data:chartRows.map(row=>row.team),axisLabel:{color:theme.text,width:190,overflow:'truncate'},axisLine:{show:false},axisTick:{show:false}},graphic:ordered.length ? [] : [{type:'text',left:'center',top:'middle',style:{text:'该周期暂无此指标的团队记录',fill:theme.muted,font:'14px sans-serif'}}],series:[{type:'bar',name:meta.label,barMaxWidth:22,data:chartRows.map(row=>{const value = asNumber(row[key]); const better = meta.highIsBetter ? value >= avg : value <= avg; return {value,itemStyle:{color:better?theme.cyan:theme.coral}};}),markLine:{symbol:'none',lineStyle:{color:theme.text,type:'dashed'},label:{formatter:'均值',color:theme.text},data:Number.isFinite(avg)?[{xAxis:avg}]:[]}}]},{notMerge:true});
}
function currentAverages() {
  const rows = state.data.filter(row => row.period_label === state.period); const sample = rows[0] || {};
  return { metric: metricMeta[state.metric].label, throughput: Number(sample.throughput_avg || 0), defects: Number(sample.defects_avg || 0), meeting_count: Number(sample.communication_avg || 0), cmmi_quantitative_score: Number(sample.cmmi_quantitative_avg || 0), team_count: rows.length };
}
async function load() {
  const response = await fetch(`/api/comparison?grain=${state.grain}`); const payload = await response.json(); state.data = payload.records;
  const grouped = groupByPeriod(state.data); document.querySelector('#scope').textContent = `${Object.keys(grouped).length} 个${payload.grain_label}期间 · ${new Set(state.data.map(row=>row.team)).size} 个交付团队`; renderPeriods(grouped);
}
document.querySelectorAll('#grain-control button').forEach(button=>button.onclick=()=>{document.querySelectorAll('#grain-control button').forEach(item=>item.classList.remove('active'));button.classList.add('active');state.grain=button.dataset.grain;load();});
document.querySelectorAll('#metric-control button').forEach(button=>button.onclick=()=>{document.querySelectorAll('#metric-control button').forEach(item=>item.classList.remove('active'));button.classList.add('active');state.metric=button.dataset.metric;renderTeams(groupByPeriod(state.data)[state.period]);});
window.addEventListener('resize',()=>teams.resize());
window.addEventListener('themechange',()=>renderTeams(groupByPeriod(state.data)[state.period]));
load();
bindChartInsight(document.querySelector('#ai-team-chart'),()=>({subject:'团队横向排名',period:state.period,metric:state.metric,...currentAverages()}));
teams.on('click',params=>{const row=state.data.find(item=>item.period_label===state.period&&item.team===params.name);if(row)requestAi({subject:row.team,period:state.period,metric:metricMeta[state.metric].label,throughput:row.throughput,defects:row.defects,meeting_count:row.meeting_count,meeting_hours:row.meeting_hours,communication_evidence_count:row.communication_evidence_count,cmmi_quantitative_score:row.cmmi_quantitative_score,action_item_count:row.action_item_count,throughput_average:row.throughput_avg,defects_average:row.defects_avg,communication_average:row.communication_avg,cmmi_quantitative_average:row.cmmi_quantitative_avg,cmmi_notice:'CMMI 量化观察分仅用于过程数据观察，不代表 CMMI 成熟度或能力评级。'});});
