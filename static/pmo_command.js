const pmoNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const pmoState = { payload: null };
const healthChart = echarts.init(document.querySelector('#project-health-chart'));
const esc = (value) => String(value ?? '--').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const n = (value) => Number(value || 0);

function renderProjectChart(rows) {
  const theme = getChartThemeTokens();
  const selected = rows.slice(0, 10).reverse();
  healthChart.setOption({
    tooltip:{ trigger:'axis', axisPointer:{type:'shadow'}, backgroundColor:theme.surface, borderColor:theme.line, textStyle:{color:theme.text} },
    legend:{bottom:0,data:['吞吐量','缺陷率'],textStyle:{color:theme.muted}}, grid:{left:170,right:48,top:18,bottom:45},
    xAxis:{type:'value',axisLabel:{color:theme.muted},splitLine:{lineStyle:{color:theme.chartGrid}}},
    yAxis:{type:'category',data:selected.map(item=>item.name),axisLabel:{color:theme.text,width:150,overflow:'truncate'},axisLine:{show:false},axisTick:{show:false}},
    series:[{name:'吞吐量',type:'bar',data:selected.map(item=>n(item.throughput)),itemStyle:{color:theme.cyan},barMaxWidth:16},{name:'缺陷率',type:'bar',data:selected.map(item=>n(item.defect_rate)),itemStyle:{color:theme.coral},barMaxWidth:16}]
  }, {notMerge:true});
}
function severityLabel(value) { return value === 'risk' ? '优先核验' : '治理关注'; }
function render(payload) {
  pmoState.payload = payload;
  const summary = payload.summary || {};
  document.querySelector('#project-count').textContent = pmoNumber.format(n(summary.project_count));
  document.querySelector('#attention-count').textContent = pmoNumber.format(n(summary.attention_count));
  document.querySelector('#risk-count').textContent = pmoNumber.format(n(summary.risk_count));
  document.querySelector('#meeting-count').textContent = pmoNumber.format(n(summary.meeting_count));
  const periods = payload.periods || {};
  const selectedRange = payload.selected_range || {}; const rangeLabel = selectedRange.start ? `${selectedRange.start} 至 ${selectedRange.end}` : '';
  document.querySelector('#pmo-periods').textContent = `${rangeLabel ? `选择范围：${rangeLabel} · ` : ''}交付 ${periods.delivery || '--'} · 会议 ${periods.meetings || '--'} · 运维 ${periods.ops || '--'} · DevOps ${periods.devops || '--'} · 发布 ${periods.releases || '--'}`;
  const projects = payload.projects || [];
  document.querySelector('#project-rows').innerHTML = projects.length ? projects.map(row => `<tr><td>${esc(row.name)}</td><td>${pmoNumber.format(n(row.throughput))}</td><td>${pmoNumber.format(n(row.defect_rate))}</td><td>${pmoNumber.format(n(row.story_points))}</td><td>${pmoNumber.format(n(row.meeting_count))}</td><td>${pmoNumber.format(n(row.deliverable_count))}</td></tr>`).join('') : '<tr><td colspan="6">尚无可用项目集交付事实。</td></tr>';
  document.querySelector('#signal-preview').innerHTML = (payload.candidate_preview || []).length ? payload.candidate_preview.map(item => `<article class="signal-card ${item.severity}"><div><span class="severity-chip">${severityLabel(item.severity)}</span><span class="source-tag">${esc(item.source)}</span></div><h3>${esc(item.title)}</h3><p>${esc(item.scope)} · ${esc(item.facts)}</p><a href="${esc(item.href)}">核对来源证据</a></article>`).join('') : '<p class="empty-state">当前没有满足规则阈值的治理候选项。</p>';
  renderProjectChart(projects);
}
function pmoParams() { const query = new URLSearchParams(); [['project','pmo-project-filter'],['team','pmo-team-filter'],['assignee','pmo-assignee-filter'],['status','pmo-status-filter'],['start','pmo-start-filter'],['end','pmo-end-filter']].forEach(([key,id]) => { const value=document.querySelector(`#${id}`).value; if(value) query.set(key,value); }); return query; }
function setPmoOptions(id, rows, valueKey='', labelKey='') { const node=document.querySelector(`#${id}`), selected=node.value; node.replaceChildren(...rows.map(row=>{const option=document.createElement('option'); option.value=row[labelKey] || row[valueKey] || row; return option;})); node.value=selected; }
function setPmoRange(payload) { const range=payload.available_periods || []; const start=document.querySelector('#pmo-start-filter'), end=document.querySelector('#pmo-end-filter'); if (!range.length) return; start.min=end.min=range[0]; start.max=end.max=range.at(-1); if (!end.value) { start.value=end.value=range.at(-1); } }
function renderPmoFilters(payload) { const filters=payload.filters || {}; setPmoOptions('pmo-project-options',filters.projects || []); setPmoOptions('pmo-team-options',filters.teams || []); setPmoOptions('pmo-assignee-options',filters.assignees || []); setPmoOptions('pmo-status-options',filters.statuses || [],'value','label'); window.applyTeamProjectLinkage?.({projectInput:'#pmo-project-filter',teamInput:'#pmo-team-filter',projectOptions:'#pmo-project-options',teamOptions:'#pmo-team-options',pairs:filters.team_project_pairs || []}); setPmoRange(payload); }
async function loadPmo() { const query=pmoParams().toString(); const res = query ? await fetch(`/api/pmo-command?${query}`) : await fetch('/api/pmo-command'); const payload = await res.json(); if (!res.ok) throw new Error(payload.error || '项目状态加载失败'); renderPmoFilters(payload); render(payload); }
window.addEventListener('resize', () => healthChart.resize());
window.addEventListener('themechange', () => { if (pmoState.payload) renderProjectChart(pmoState.payload.projects || []); });
function applyPmoPreset(range) { const end=document.querySelector('#pmo-end-filter'), start=document.querySelector('#pmo-start-filter'); const months=end.max ? end.max.split('-').map(Number) : []; if (!months.length) return; const toText=(year,month)=>`${year}-${String(month).padStart(2,'0')}`; let [year,month]=months; const count=range==='latest'?1:range==='3m'?3:range==='6m'?6:999; const endValue=toText(year,month); if (range==='all') start.value=start.min; else { month-=count-1; while(month<=0){month+=12;year-=1;} start.value=toText(year,month)<start.min?start.min:toText(year,month); } end.value=endValue; document.querySelectorAll('#pmo-period-presets button').forEach(button=>button.classList.toggle('active',button.dataset.range===range)); loadPmo().catch(error=>document.querySelector('#pmo-periods').textContent=error.message); }
['pmo-project-filter','pmo-team-filter','pmo-assignee-filter','pmo-status-filter','pmo-start-filter','pmo-end-filter'].forEach(id=>document.querySelector(`#${id}`).addEventListener('change',()=>loadPmo().catch(error=>document.querySelector('#pmo-periods').textContent=error.message)));
document.querySelectorAll('#pmo-period-presets button').forEach(button=>button.addEventListener('click',()=>applyPmoPreset(button.dataset.range)));
document.querySelector('#pmo-reset-filter').addEventListener('click',()=>{['pmo-project-filter','pmo-team-filter','pmo-assignee-filter','pmo-status-filter'].forEach(id=>document.querySelector(`#${id}`).value=''); applyPmoPreset('latest');});
loadPmo().catch(error => { document.querySelector('#pmo-periods').textContent = error.message; });
