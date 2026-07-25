const state = { grain: 'month', dimension: 'team', period: '', payload: null };
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const trend = echarts.init(document.querySelector('#trend-chart'));
const entities = echarts.init(document.querySelector('#entity-chart'));
const types = echarts.init(document.querySelector('#type-chart'));

function setText(id, value) { document.querySelector(id).textContent = value; }
function renderPeriods() {
  const strip = document.querySelector('#period-strip');
  strip.replaceChildren(...state.payload.periods.map((item) => {
    const button = document.createElement('button'); button.textContent = item.period_label;
    button.className = item.period_start === state.period ? 'active' : '';
    button.onclick = () => { state.period = item.period_start; load(); };
    return button;
  }));
}
function renderTrend() {
  const rows = state.payload.trend;
  const theme=getChartThemeTokens(); trend.setOption({ color:[theme.cyan,'#ffca58'], tooltip:{trigger:'axis',backgroundColor:theme.surface,borderColor:theme.line,textStyle:{color:theme.text}}, legend:{bottom:4,textStyle:{color:theme.muted},data:['会议数量','平均质量']}, grid:{left:52,right:40,top:28,bottom:56}, xAxis:{type:'category',data:rows.map(x=>x.period_label),axisLabel:{color:theme.muted},axisLine:{lineStyle:{color:theme.line}}}, yAxis:[{type:'value',name:'会议数',nameTextStyle:{color:theme.muted},axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}},{type:'value',name:'质量',min:0,max:5,nameTextStyle:{color:theme.muted},axisLabel:{color:theme.muted},splitLine:{show:false}}], series:[{name:'会议数量',type:'bar',data:rows.map(x=>Number(x.meeting_count)),itemStyle:{color:theme.cyan}},{name:'平均质量',type:'line',yAxisIndex:1,smooth:true,data:rows.map(x=>Number(x.quality)),itemStyle:{color:'#ffca58'}}]},{notMerge:true});
}
function renderComparison() {
  const payload = state.payload; const summary = payload.summary; const rows = [...payload.entities].sort((a,b)=>Number(a.quality)-Number(b.quality));
  setText('#period-title', `${payload.periods.find(x=>x.period_start===state.period)?.period_label || ''} · ${state.dimension === 'team' ? '团队' : '项目集'}横向比较`);
  setText('#meeting-count', number.format(summary.meeting_count || 0)); setText('#meeting-hours', `${number.format(summary.meeting_hours || 0)} h`); setText('#quality', `${number.format(summary.quality || 0)} / 5`); setText('#compliance', `${number.format(summary.compliance_rate || 0)}%`);
  document.querySelector('#scope').textContent = `${payload.periods.length} 个周期 · ${payload.entities.length} 个${state.dimension === 'team' ? '交付团队' : '项目集'} · 模拟会议数据`;
  document.querySelector('#entity-chart').style.setProperty('--teams', rows.length);
  const theme=getChartThemeTokens(); entities.setOption({ tooltip:{trigger:'axis',backgroundColor:theme.surface,borderColor:theme.line,textStyle:{color:theme.text},axisPointer:{type:'shadow'}}, grid:{left:190,right:40,top:24,bottom:24}, xAxis:{type:'value',min:0,max:5,axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}}, yAxis:{type:'category',data:rows.map(x=>x.name),axisLabel:{color:theme.text,width:165,overflow:'truncate'},axisLine:{show:false},axisTick:{show:false}}, series:[{name:'平均会议质量',type:'bar',data:rows.map(x=>({value:Number(x.quality),itemStyle:{color:Number(x.cmmi)>=4?theme.cyan:theme.coral}})),label:{show:true,position:'right',color:theme.text,formatter:'{c} / 5'}}]},{notMerge:true});
  types.setOption({ tooltip:{trigger:'item',backgroundColor:theme.surface,borderColor:theme.line,textStyle:{color:theme.text},formatter:'{b}<br/>{c} 场 ({d}%)'}, legend:{bottom:5,type:'scroll',textStyle:{color:theme.muted}}, series:[{type:'pie',radius:['42%','68%'],label:{show:false},data:payload.types.map(x=>({name:x.meeting_type,value:Number(x.meeting_count)})),itemStyle:{borderColor:theme.surface,borderWidth:2}}]},{notMerge:true});
}
async function load() {
  const params = new URLSearchParams({grain:state.grain,dimension:state.dimension,period:state.period});
  const response = await fetch(`/api/meetings?${params}`); if (!response.ok) throw new Error('会议数据加载失败');
  state.payload = await response.json(); state.period = state.payload.period; renderPeriods(); renderTrend(); renderComparison();
}
async function loadCommunicationEvidenceSummary() {
  const status = document.querySelector('#communication-status');
  const response = await fetch('/api/cmmi/evidence/summary');
  if (!response.ok) throw new Error('沟通证据覆盖范围加载失败');
  const item = (await response.json()).evidence?.communication;
  status.textContent = item ? `已导入 ${item.rows} 条补充沟通证据 · 最近上传 ${item.latest_upload}` : '尚未上传补充证据；会议治理台账仍可作为 CMMI 输入。';
}
async function uploadCommunicationEvidence(file) {
  if (!file) return;
  const status = document.querySelector('#communication-status');
  status.textContent = `正在校验并导入 ${file.name}…`;
  const body = new FormData(); body.append('file', file);
  try {
    const response = await fetch('/api/cmmi/evidence/communication', { method: 'POST', body });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '沟通证据上传失败');
    status.textContent = `${payload.filename} · 已导入 ${payload.row_count} 条沟通证据`;
    await loadCommunicationEvidenceSummary();
  } catch (error) { status.textContent = `导入失败：${error.message}`; }
}
function bindCommunicationUpload() {
  const zone = document.querySelector('.evidence-drop[data-evidence-type="communication"]');
  const input = document.querySelector('#communication-file');
  zone.querySelector('.upload-select').addEventListener('click', () => input.click());
  input.addEventListener('change', () => uploadCommunicationEvidence(input.files[0]));
  ['dragenter', 'dragover'].forEach((event) => zone.addEventListener(event, (item) => { item.preventDefault(); zone.classList.add('dragging'); }));
  ['dragleave', 'drop'].forEach((event) => zone.addEventListener(event, (item) => { item.preventDefault(); zone.classList.remove('dragging'); }));
  zone.addEventListener('drop', (event) => uploadCommunicationEvidence(event.dataTransfer.files[0]));
}
document.querySelectorAll('#grain-control button').forEach(button=>button.onclick=()=>{document.querySelectorAll('#grain-control button').forEach(x=>x.classList.toggle('active',x===button));state.grain=button.dataset.grain;state.period='';load();});
document.querySelectorAll('#dimension-control button').forEach(button=>button.onclick=()=>{document.querySelectorAll('#dimension-control button').forEach(x=>x.classList.toggle('active',x===button));state.dimension=button.dataset.dimension;load();});
window.addEventListener('resize',()=>{trend.resize();entities.resize();types.resize();});
window.addEventListener('themechange',()=>{if(state.payload){renderTrend();renderComparison();}});
bindCommunicationUpload();
Promise.all([load(), loadCommunicationEvidenceSummary()]).catch(error=>{document.querySelector('#scope').textContent=error.message;});

function meetingInsightContext(subject) {
  const payload = state.payload || {}; const summary = payload.summary || {};
  return {
    subject,
    period: payload.period || state.period,
    time_grain: state.grain,
    comparison_dimension: state.dimension === 'team' ? '交付团队' : '项目集',
    meeting_count: Number(summary.meeting_count || 0),
    meeting_hours: Number(summary.meeting_hours || 0),
    average_quality_score: Number(summary.quality || 0),
    average_cmmi_score: Number(summary.cmmi || 0),
    compliance_rate: Number(summary.compliance_rate || 0),
    entity_count: (payload.entities || []).length,
    meeting_type_breakdown: (payload.types || []).map(item => ({ type: item.meeting_type, count: Number(item.meeting_count || 0), hours: Number(item.meeting_hours || 0) })),
    data_note: '基于会议纪要评审台账与有效团队、SA 映射生成的模拟会议数据',
  };
}

bindChartInsight(document.querySelector('#ai-meeting-trend'), () => meetingInsightContext('交付团队沟通治理节奏趋势'));
bindChartInsight(document.querySelector('#ai-meeting-entities'), () => meetingInsightContext(`${state.dimension === 'team' ? '交付团队' : '项目集'}沟通治理横向比较`));
bindChartInsight(document.querySelector('#ai-meeting-types'), () => meetingInsightContext('沟通活动类型构成'));
