const pmoNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const pmoState = { payload: null };
const deliveryQueueChart = echarts.init(document.querySelector('#delivery-queue-chart'));
const operationsQueueChart = echarts.init(document.querySelector('#operations-queue-chart'));
const deliveryActionTrendChart = echarts.init(document.querySelector('#delivery-action-trend-chart'));
const operationsActionTrendChart = echarts.init(document.querySelector('#operations-action-trend-chart'));
const esc = (value) => String(value ?? '--').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const n = (value) => Number(value || 0);

function queueDrill(type, row) {
  const target = document.querySelector(`#${type}-queue-drill`);
  if (!row) { target.innerHTML = '<p>当前范围没有可下钻的治理队列数据。</p>'; return; }
  const delivery = type === 'delivery';
  const facts = delivery
    ? [['吞吐量', pmoNumber.format(n(row.throughput))], ['缺陷率', pmoNumber.format(n(row.defect_rate))], ['完成故事点', pmoNumber.format(n(row.story_points))]]
    : [['工单数量', pmoNumber.format(n(row.ticket_count))], ['处理中', pmoNumber.format(n(row.active_count))], ['逾期', pmoNumber.format(n(row.overdue_count))]];
  const items = row.queue_items || [];
  const queueItems = items.length ? items.map(item => `<article class="queue-item ${esc(item.severity)}"><div><span>${item.severity === 'risk' ? '优先核验' : '治理关注'}</span><small>${esc(item.status_label)}</small></div><strong>${esc(item.title)}</strong><p>${esc(item.facts)}</p><em>${esc(item.next_step)}</em></article>`).join('') : '<p class="queue-empty">当前没有进入治理队列的候选项；该范围仍保留为可下钻事实。</p>';
  target.innerHTML = `<header><div><p class="section-kicker">${delivery ? 'DELIVERY DRILLDOWN' : 'OPERATIONS DRILLDOWN'}</p><h4>${esc(row.name)}</h4></div><span>柱状图点击直达行动中心</span></header><dl>${facts.map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join('')}<div><dt>治理候选</dt><dd>${pmoNumber.format(n(row.queue_count))}</dd></div><div><dt>优先核验</dt><dd>${pmoNumber.format(n(row.risk_count))}</dd></div></dl><div class="queue-item-list">${queueItems}</div>`;
}

function queueDestination(type, row) {
  const query = new URLSearchParams({ source:type === 'delivery' ? '研发效能' : '运维工单', scope:row.name });
  if (type === 'delivery') query.set('project', row.name);
  const start = document.querySelector('#pmo-start-filter')?.value;
  const end = document.querySelector('#pmo-end-filter')?.value;
  if (start) query.set('start', start);
  if (end) query.set('end', end);
  const itemIds = (row.queue_items || []).map(item => item.item_id).filter(Boolean);
  if (itemIds.length) query.set('item_ids', itemIds.join(','));
  return `/risk-actions?${query.toString()}`;
}

function renderQueueChart(chart, type, rows, labels) {
  const theme = getChartThemeTokens();
  const selected = rows || [];
  chart.off('click');
  chart.setOption({
    tooltip:{ trigger:'axis', axisPointer:{type:'shadow'}, backgroundColor:theme.surface, borderColor:theme.line, textStyle:{color:theme.text},
      formatter: params => { const row = selected[params[0]?.dataIndex]; return row ? `<strong>${esc(row.name)}</strong><br>治理候选：${pmoNumber.format(n(row.queue_count))}<br>优先核验：${pmoNumber.format(n(row.risk_count))}<br><span style="color:${theme.muted}">点击柱状图进入风险与行动中心</span>` : ''; } },
    legend:{ bottom:0, data:labels, textStyle:{color:theme.muted} },
    grid:{ left:148, right:30, top:18, bottom:54, containLabel:false },
    xAxis:{ type:'value', minInterval:1, axisLabel:{color:theme.muted}, splitLine:{lineStyle:{color:theme.chartGrid}} },
    yAxis:{ type:'category', inverse:true, data:selected.map(item => item.name), axisLabel:{color:theme.text,width:130,overflow:'truncate'}, axisLine:{show:false}, axisTick:{show:false} },
    dataZoom:selected.length > 8 ? [{type:'inside', yAxisIndex:0, start:0, end:Math.max(18, 1000 / selected.length)}, {type:'slider', yAxisIndex:0, right:3, width:12, start:0, end:Math.max(18, 1000 / selected.length), borderColor:theme.line, fillerColor:'rgba(8,126,139,.16)'}] : [],
    series:[
      {name:labels[0], type:'bar', stack:'queue', data:selected.map(item => n(item.queue_count)), barMaxWidth:18, itemStyle:{color:theme.cyan, borderRadius:[0,3,3,0]}, showBackground:true, backgroundStyle:{color:theme.chartGrid}},
      {name:labels[1], type:'bar', stack:'queue', data:selected.map(item => n(item.risk_count)), barMaxWidth:18, itemStyle:{color:theme.coral, borderRadius:[0,3,3,0]}}
    ]
  }, {notMerge:true});
  chart.on('click', params => { const row = selected[params.dataIndex]; if (row) window.location.assign(queueDestination(type, row)); });
}

function renderActionTrend(chart, rows) {
  const theme = getChartThemeTokens(), points = rows || [];
  chart.setOption({
    tooltip:{trigger:'axis', backgroundColor:theme.surface, borderColor:theme.line, textStyle:{color:theme.text},
      formatter:items=>{const point=points[items[0]?.dataIndex]||{};return `<strong>${esc(point.day||'--')}</strong><br>每日新增：${pmoNumber.format(n(point.new_count))}<br>累计事项：${pmoNumber.format(n(point.cumulative_count))}`;}},
    legend:{bottom:0,data:['每日新增','累计事项'],textStyle:{color:theme.muted}},
    grid:{left:42,right:45,top:18,bottom:48},
    xAxis:{type:'category',boundaryGap:true,data:points.map(point=>point.day?.slice(5)||''),axisLabel:{color:theme.muted,fontSize:10,hideOverlap:true},axisLine:{lineStyle:{color:theme.line}},axisTick:{show:false}},
    yAxis:[{type:'value',minInterval:1,axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}},{type:'value',minInterval:1,axisLabel:{color:theme.muted},splitLine:{show:false}}],
    series:[{name:'每日新增',type:'bar',data:points.map(point=>n(point.new_count)),barMaxWidth:18,itemStyle:{color:theme.cyan,borderRadius:[3,3,0,0]}},{name:'累计事项',type:'line',yAxisIndex:1,data:points.map(point=>n(point.cumulative_count)),smooth:true,symbol:'none',lineStyle:{width:2,color:theme.coral},itemStyle:{color:theme.coral}}]
  }, {notMerge:true});
}

function render(payload) {
  pmoState.payload = payload;
  const summary = payload.summary || {};
  document.querySelector('#project-count').textContent = pmoNumber.format(n(summary.project_count));
  document.querySelector('#operations-team-count').textContent = pmoNumber.format(n(summary.operations_team_count));
  document.querySelector('#attention-count').textContent = pmoNumber.format(n(summary.attention_count));
  document.querySelector('#risk-count').textContent = pmoNumber.format(n(summary.risk_count));
  const periods = payload.periods || {}, selectedRange = payload.selected_range || {};
  const rangeLabel = selectedRange.start ? `${selectedRange.start} 至 ${selectedRange.end}` : '';
  document.querySelector('#pmo-periods').textContent = `${rangeLabel ? `选择范围：${rangeLabel} · ` : ''}交付 ${periods.delivery || '--'} · 沟通 ${periods.meetings || '--'} · 运维 ${periods.ops || '--'} · DevOps ${periods.devops || '--'} · 发布 ${periods.releases || '--'}`;
  const delivery = payload.delivery_queue || [], operations = payload.operations_queue || [];
  const trends = payload.governance_trends || {};
  renderActionTrend(deliveryActionTrendChart, trends.delivery);
  renderActionTrend(operationsActionTrendChart, trends.operations);
  renderQueueChart(deliveryQueueChart, 'delivery', delivery, ['治理候选','优先核验']);
  renderQueueChart(operationsQueueChart, 'operations', operations, ['治理候选','优先核验']);
  queueDrill('delivery', delivery.find(row => n(row.queue_count) > 0) || delivery[0]);
  queueDrill('operations', operations.find(row => n(row.queue_count) > 0) || operations[0]);
}

function pmoParams() { const query = new URLSearchParams(); [['project','pmo-project-filter'],['team','pmo-team-filter'],['assignee','pmo-assignee-filter'],['status','pmo-status-filter'],['start','pmo-start-filter'],['end','pmo-end-filter']].forEach(([key,id]) => { const value=document.querySelector(`#${id}`).value; if(value) query.set(key,value); }); return query; }
function setPmoOptions(id, rows, valueKey='', labelKey='') { const node=document.querySelector(`#${id}`), selected=node.value; node.replaceChildren(...rows.map(row=>{const option=document.createElement('option'); option.value=row[labelKey] || row[valueKey] || row; return option;})); node.value=selected; }
function setPmoRange(payload) { const range=payload.available_periods || []; const start=document.querySelector('#pmo-start-filter'), end=document.querySelector('#pmo-end-filter'); if (!range.length) return; start.min=end.min=range[0]; start.max=end.max=range.at(-1); if (!end.value) { start.value=end.value=range.at(-1); } }
function renderPmoFilters(payload) { const filters=payload.filters || {}; setPmoOptions('pmo-project-options',filters.projects || []); setPmoOptions('pmo-team-options',filters.teams || []); setPmoOptions('pmo-assignee-options',filters.assignees || []); setPmoOptions('pmo-status-options',filters.statuses || [],'value','label'); window.applyTeamProjectLinkage?.({projectInput:'#pmo-project-filter',teamInput:'#pmo-team-filter',projectOptions:'#pmo-project-options',teamOptions:'#pmo-team-options',pairs:filters.team_project_pairs || []}); setPmoRange(payload); }
async function loadPmo() { const query=pmoParams().toString(); const res = query ? await fetch(`/api/pmo-command?${query}`) : await fetch('/api/pmo-command'); const payload = await res.json(); if (!res.ok) throw new Error(payload.error || '项目状态加载失败'); renderPmoFilters(payload); render(payload); }
window.addEventListener('resize', () => { deliveryQueueChart.resize(); operationsQueueChart.resize(); deliveryActionTrendChart.resize(); operationsActionTrendChart.resize(); });
window.addEventListener('themechange', () => { if (pmoState.payload) render(pmoState.payload); });
function applyPmoPreset(range) { const end=document.querySelector('#pmo-end-filter'), start=document.querySelector('#pmo-start-filter'); const months=end.max ? end.max.split('-').map(Number) : []; if (!months.length) return; const toText=(year,month)=>`${year}-${String(month).padStart(2,'0')}`; let [year,month]=months; const count=range==='latest'?1:range==='3m'?3:range==='6m'?6:999; const endValue=toText(year,month); if (range==='all') start.value=start.min; else { month-=count-1; while(month<=0){month+=12;year-=1;} start.value=toText(year,month)<start.min?start.min:toText(year,month); } end.value=endValue; document.querySelectorAll('#pmo-period-presets button').forEach(button=>button.classList.toggle('active',button.dataset.range===range)); loadPmo().catch(error=>document.querySelector('#pmo-periods').textContent=error.message); }
['pmo-project-filter','pmo-team-filter','pmo-assignee-filter','pmo-status-filter','pmo-start-filter','pmo-end-filter'].forEach(id=>document.querySelector(`#${id}`).addEventListener('change',()=>loadPmo().catch(error=>document.querySelector('#pmo-periods').textContent=error.message)));
document.querySelectorAll('#pmo-period-presets button').forEach(button=>button.addEventListener('click',()=>applyPmoPreset(button.dataset.range)));
document.querySelector('#pmo-reset-filter').addEventListener('click',()=>{['pmo-project-filter','pmo-team-filter','pmo-assignee-filter','pmo-status-filter'].forEach(id=>document.querySelector(`#${id}`).value=''); applyPmoPreset('latest');});
loadPmo().catch(error => { document.querySelector('#pmo-periods').textContent = error.message; });
