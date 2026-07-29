const fmt = new Intl.NumberFormat('zh-CN');
const byId = (id) => document.getElementById(id);
const charts = {};
let queueTimer;
let modelProfiles = [];
const adminPanel = new URLSearchParams(window.location.search).get('panel') || 'models';
const panelCopy = {
  models: ['模型配置', '管理模型连接、活动配置与服务连通性。'],
  system: ['系统控制', '管理智能分析策略、页面隐私展示与组织过程目标。'],
  queues: ['队列监视', '查看并处理持续运行的 CMMI、知识刷新与知识关系任务。'],
  tokens: ['Token 监视', '聚合模型调用消耗、耗时与异常，支持日常容量观察。'],
  workflows: ['智能体工作流', '检查每个 AI 工作流的节点边界、运行记录与配置。'],
};

function renderAiCapability(config) {
  const enabled = Boolean(config.enabled);
  byId('ai-capability-toggle').checked = enabled;
  byId('ai-capability-title').textContent = enabled ? '模型增强模式已启用' : '算法与检索模式已启用';
  byId('ai-capability-description').textContent = enabled
    ? '允许受控工作流调用活动模型；模型不可用时仍会自动使用算法降级。'
    : '图表解读、星图智研、CMMI 初筛和知识处理仅使用算法、规则、固定事实路由与向量检索。';
  byId('ai-capability-toggle-label').textContent = enabled ? '模型增强' : '算法与检索';
  setMessage('ai-capability-message', config.notice || '', enabled ? 'reachable' : 'disabled');
}
async function loadAiCapability() { const response = await fetch('/api/admin/ai-capability'); if (!response.ok) throw new Error('智能分析运行模式加载失败'); renderAiCapability(await response.json()); }
async function saveAiCapability(event) {
  const toggle = event.currentTarget; const wanted = toggle.checked; toggle.disabled = true;
  try { const response = await fetch('/api/admin/ai-capability', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:wanted})}); const data = await response.json(); if (!response.ok) throw new Error(data.error || '智能分析运行模式保存失败'); renderAiCapability(data); }
  catch (error) { toggle.checked = !wanted; setMessage('ai-capability-message', error.message, 'error'); }
  finally { toggle.disabled = false; }
}

function renderPresentationMasking(config) {
  const enabled = Boolean(config.enabled); byId('presentation-masking-toggle').checked = enabled;
  byId('presentation-masking-title').textContent = enabled ? '页面脱敏模式已开启' : '页面脱敏模式已关闭';
  byId('presentation-masking-description').textContent = enabled ? '当前浏览器的 HTML 与图表 API 数据会隐藏品牌、团队与人员名称。' : '当前浏览器显示原始页面文本。';
  byId('presentation-masking-toggle-label').textContent = enabled ? '脱敏展示' : '原始展示';
  setMessage('presentation-masking-message', config.notice || '', enabled ? 'reachable' : '');
}
async function loadPresentationMasking() { const response = await fetch('/api/admin/presentation-masking'); if (!response.ok) throw new Error('页面脱敏模式加载失败'); renderPresentationMasking(await response.json()); }
async function savePresentationMasking(event) {
  const toggle = event.currentTarget; const wanted = toggle.checked; toggle.disabled = true;
  try { const response = await fetch('/api/admin/presentation-masking', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:wanted})}); const data = await response.json(); if (!response.ok) throw new Error(data.error || '页面脱敏模式保存失败'); renderPresentationMasking(data); window.setTimeout(() => window.location.reload(), 120); }
  catch (error) { toggle.checked = !wanted; setMessage('presentation-masking-message', error.message, 'error'); }
  finally { toggle.disabled = false; }
}

function esc(value) { return String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[character])); }
function setMessage(id, text, state = '') { const node = byId(id); node.textContent = text; node.dataset.state = state; }
function chart(id) { if (charts[id]) charts[id].dispose(); charts[id] = echarts.init(byId(id)); return charts[id]; }
function theme() { return getChartThemeTokens(); }
function queuePercent(item) { if (Number.isFinite(Number(item.progress))) return Number(item.progress); const total = Number(item.total_count || 0); return total ? Math.round(Number(item.completed_count || 0) / total * 100) : 0; }
function statusText(status) { return ({queued:'排队中',running:'运行中',completed:'已完成',failed:'失败',cancelled:'已停止'})[status] || status; }
function featureLabel(name) { return ({chart_insight:'图表智能解读',cmmi_pa_screening:'CMMI PA 初筛',knowledge_ingestion:'知识入库',knowledge_relationship_rebuild:'知识关系重组'})[name] || name; }
function duration(value) { const ms = Number(value || 0); if (ms < 1000) return `${fmt.format(ms)} ms`; if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`; return `${Math.floor(ms / 60000)}m ${((ms % 60000) / 1000).toFixed(1)}s`; }
function dateTime(value) { const text = String(value || ''); const [day, rest] = text.split(' '); return `<time datetime="${esc(text)}"><strong>${esc(day || '--')}</strong><span>${esc((rest || '').slice(0, 8))}</span></time>`; }
function featureChip(name) { return `<span class="feature-chip">${esc(featureLabel(name))}</span>`; }
function statusPill(status) { const kind = status === 'success' ? 'success' : status === 'fallback' ? 'fallback' : 'failed'; const label = status === 'success' ? '成功' : status === 'fallback' ? '降级' : status; return `<span class="audit-status ${kind}">${esc(label)}</span>`; }

function renderHealth(health) {
  byId('model-name').textContent = `模型：${health.model || '--'}`;
  byId('model-endpoint').textContent = `服务：${health.base_url || '--'}`;
  const last = health.last_inference;
  byId('model-last-run').textContent = last ? `最近推理：${last.status} · ${last.latency_ms} ms` : '最近推理：暂无记录';
  const labels = { reachable:'服务可达',registry_unavailable:'模型注册不可用',not_configured:'未配置 API Key' };
  setMessage('model-health-message', `${labels[health.status] || '检查中'}${health.model_available === true ? ' · 目标模型已注册' : health.model_available === false ? ' · 目标模型未注册' : ''}${health.latency_ms ? ` · ${health.latency_ms} ms` : ''}${health.message ? ` · ${health.message}` : ''}`, health.status === 'reachable' ? 'reachable' : health.status === 'registry_unavailable' ? 'unreachable' : '');
}

function renderModelConfig(config) {
  const root = byId('model-profiles');
  modelProfiles = config.profiles || [];
  if (config.managed_by_environment) setMessage('model-config-message', '模型连接由服务器环境变量管理，页面配置仅可查看。', '');
  else setMessage('model-config-message', '选择活动配置后，后续智能解读会立即使用其模型与服务地址。', '');
  root.replaceChildren(...(config.profiles || []).map((profile) => {
    const card = document.createElement('article'); card.className = `model-profile${profile.active ? ' active' : ''}`;
    card.innerHTML = `<h3>${esc(profile.name)}</h3><p>${esc(profile.model)}</p><p>${esc(profile.base_url)}</p><span class="profile-status">${profile.active ? '当前活动配置' : profile.local_ollama ? '本地 Ollama' : profile.has_api_key ? '密钥已配置' : '未配置 API Key'}</span>`;
    const actions = document.createElement('div'); actions.className = 'profile-actions';
    const edit = document.createElement('button'); edit.type = 'button'; edit.textContent = '编辑'; edit.disabled = Boolean(config.managed_by_environment); edit.onclick = () => openProfileDialog(profile); actions.append(edit);
    if (!profile.active) { const activate = document.createElement('button'); activate.type = 'button'; activate.textContent = '设为活动'; activate.disabled = Boolean(config.managed_by_environment); activate.onclick = () => updateProfile('activate_profile', profile.id); actions.append(activate); }
    const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '删除'; remove.className = 'delete'; remove.disabled = Boolean(config.managed_by_environment) || (config.profiles || []).length < 2; remove.onclick = () => { if (window.confirm(`删除模型配置“${profile.name}”？此操作不会删除既有 Token 审计。`)) updateProfile('delete_profile', profile.id); }; actions.append(remove);
    card.append(actions); return card;
  }));
  byId('open-model-profile').disabled = Boolean(config.managed_by_environment);
}

async function loadModelConfig() { const response = await fetch('/api/admin/model-config'); if (!response.ok) throw new Error('模型配置加载失败'); renderModelConfig(await response.json()); }
async function updateProfile(action, id) {
  try { const response = await fetch('/api/admin/model-config', { method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,id}) }); const payload = await response.json(); if (!response.ok) throw new Error(payload.error || '模型配置更新失败'); renderModelConfig(payload); setMessage('model-config-message', action === 'delete_profile' ? '模型配置已删除。' : '活动模型已切换，后续请求将使用新配置。', 'reachable'); }
  catch (error) { setMessage('model-config-message', error.message, 'error'); }
}

async function saveModelProfile(event) {
  event.preventDefault(); const button = byId('save-model-profile'); button.disabled = true; button.textContent = '正在保存…';
  const payload = { action:'save_profile', id:byId('profile-id').value.trim(), name:byId('profile-name').value.trim(), model:byId('profile-model').value.trim(), base_url:byId('profile-base-url').value.trim(), api_key:byId('profile-api-key').value, activate:byId('profile-activate').checked };
  try { const response = await fetch('/api/admin/model-config', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}); const data = await response.json(); if (!response.ok) throw new Error(data.error || '模型配置保存失败'); renderModelConfig(data); byId('model-profile-dialog').close(); event.target.reset(); setMessage('model-config-message', '模型配置已保存。', 'reachable'); }
  catch (error) { setMessage('model-dialog-message', error.message, 'error'); }
  finally { button.disabled = false; button.textContent = '保存模型配置'; }
}

function openProfileDialog(profile = null) {
  const editing = Boolean(profile);
  byId('model-dialog-title').textContent = editing ? `编辑模型配置 · ${profile.name}` : '新增模型配置';
  byId('profile-id').value = profile?.id || ''; byId('profile-id').readOnly = editing;
  byId('profile-name').value = profile?.name || ''; byId('profile-model').value = profile?.model || ''; byId('profile-base-url').value = profile?.base_url || '';
  byId('profile-api-key').value = ''; byId('profile-activate').checked = profile?.active ?? true; byId('model-dialog-message').textContent = editing ? 'API Key 留空会保留原有密钥。' : '';
  byId('model-profile-dialog').showModal();
}

function renderCmmiTarget(config) { byId('cmmi-target-level').value = String(config.target_level); setMessage('cmmi-target-message', config.notice || '目标用于过程域要求差距映射。'); }
async function loadCmmiTarget() { const response = await fetch('/api/admin/cmmi-target'); if (!response.ok) throw new Error('CMMI 目标加载失败'); renderCmmiTarget(await response.json()); }
async function saveCmmiTarget() { const button = byId('save-cmmi-target'); button.disabled = true; try { const response = await fetch('/api/admin/cmmi-target',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({target_level:Number(byId('cmmi-target-level').value)})}); const data = await response.json(); if (!response.ok) throw new Error(data.error || 'CMMI 目标保存失败'); renderCmmiTarget(data); setMessage('cmmi-target-message', `已设定为 CMMI ${data.target_level} 级目标。`, 'reachable'); } catch (error) { setMessage('cmmi-target-message', error.message, 'error'); } finally { button.disabled = false; } }
async function checkModel() { const button=byId('check-model'); button.disabled=true; button.textContent='正在检查…'; try { const response=await fetch('/api/admin/model-health',{method:'POST'}); if(!response.ok) throw new Error(`检查请求失败（${response.status}）`); renderHealth(await response.json()); } catch(error) { setMessage('model-health-message', `模型检查失败：${error.message}`,'unreachable'); } finally { button.disabled=false; button.textContent='检查模型服务'; } }

function renderQueues(payload) {
  byId('queue-active').textContent = fmt.format(payload.summary.active || 0); byId('queue-failed').textContent = fmt.format(payload.summary.failed || 0); byId('queue-items').textContent = fmt.format(payload.summary.items || 0);
  const root = byId('queue-rows'); const items = payload.items || [];
  root.innerHTML = items.length ? items.map((item) => { const percent = queuePercent(item); const canRestart = !['queued','running'].includes(item.status); const canDelete = item.queue_type === 'cmmi_batch' || item.status !== 'running'; return `<tr><td><strong>${esc(item.queue_name)}</strong></td><td>${esc(item.scope || '--')}</td><td><span class="queue-status ${esc(item.status)}">${statusText(item.status)}</span></td><td><span class="queue-progress"><i class="queue-track"><i style="width:${percent}%"></i></i>${percent}%</span></td><td>${esc(item.error_message || item.message || '--')}</td><td>${esc(item.created_at || '--')}</td><td><div class="queue-actions"><button type="button" data-queue-action="restart" data-type="${esc(item.queue_type)}" data-id="${esc(item.job_id)}" ${canRestart ? '' : 'disabled'}>重启</button><button type="button" class="delete" data-queue-action="delete" data-type="${esc(item.queue_type)}" data-id="${esc(item.job_id)}" ${canDelete ? '' : 'disabled'}>删除</button></div></td></tr>`; }).join('') : '<tr><td colspan="7">当前没有可监视的持久化队列节点。</td></tr>';
}
async function loadQueues() { try { const response=await fetch('/api/admin/queues'); if(!response.ok) throw new Error('队列状态读取失败'); renderQueues(await response.json()); } catch(error) { setMessage('queue-message', error.message,'error'); } }
async function queueAction(button) { const action=button.dataset.queueAction, type=button.dataset.type, id=button.dataset.id; if(action === 'delete' && !window.confirm('确定删除或停止该队列节点？正在运行的知识任务不可删除。')) return; button.disabled=true; try { const response=await fetch(`/api/admin/queues/${encodeURIComponent(type)}/${encodeURIComponent(id)}/${action}`,{method:'POST'}); const payload=await response.json(); if(!response.ok) throw new Error(payload.error || '队列操作失败'); setMessage('queue-message',payload.message,'reachable'); await loadQueues(); } catch(error) { setMessage('queue-message',error.message,'error'); button.disabled=false; } }

function renderUsage(usage) {
  byId('feature-rows').closest('.table-wrap').classList.add('token-summary-table');
  byId('logs').closest('.table-wrap').classList.add('token-audit-table');
  byId('requests').textContent = fmt.format(usage.summary.requests || 0); byId('tokens').textContent = fmt.format(usage.summary.tokens || 0); byId('latency').textContent = `${fmt.format(usage.summary.latency_ms || 0)} ms`;
  const colors=theme(); const featureData=usage.features || []; const featureChart=chart('usage-feature-chart'); featureChart.setOption({tooltip:{trigger:'axis',backgroundColor:colors.surface,borderColor:colors.line,textStyle:{color:colors.text}},grid:{left:50,right:18,top:18,bottom:50},xAxis:{type:'category',data:featureData.map((item)=>featureLabel(item.feature_code)),axisLabel:{color:colors.muted,interval:0,rotate:18}},yAxis:{type:'value',axisLabel:{color:colors.muted},splitLine:{lineStyle:{color:colors.chartGrid}}},series:[{type:'bar',data:featureData.map((item)=>Number(item.tokens)),itemStyle:{color:colors.cyan}}]});
  const daily=usage.daily || []; const dailyChart=chart('usage-daily-chart'); dailyChart.setOption({tooltip:{trigger:'axis',backgroundColor:colors.surface,borderColor:colors.line,textStyle:{color:colors.text}},grid:{left:50,right:18,top:18,bottom:34},xAxis:{type:'category',data:daily.map((item)=>item.day),axisLabel:{color:colors.muted}},yAxis:{type:'value',axisLabel:{color:colors.muted},splitLine:{lineStyle:{color:colors.chartGrid}}},series:[{type:'line',smooth:true,symbol:'circle',symbolSize:6,data:daily.map((item)=>Number(item.tokens)),lineStyle:{color:colors.cyan},itemStyle:{color:colors.cyan},areaStyle:{color:'rgba(88,217,219,.12)'}}]});
  byId('feature-rows').innerHTML = featureData.length ? featureData.map((item)=>`<tr><td>${featureChip(item.feature_code)}</td><td class="numeric">${fmt.format(item.requests)}</td><td class="numeric">${fmt.format(item.input_tokens)}</td><td class="numeric">${fmt.format(item.output_tokens)}</td><td class="numeric total-token">${fmt.format(item.tokens)}</td><td class="numeric" title="${fmt.format(item.avg_latency_ms || 0)} ms">${duration(item.avg_latency_ms)}</td><td class="numeric ${Number(item.non_success_count) ? 'non-success' : ''}">${fmt.format(item.non_success_count || 0)}</td></tr>`).join('') : '<tr><td colspan="7" class="table-empty">暂无 Token 调用记录</td></tr>';
  byId('logs').innerHTML = usage.recent?.length ? usage.recent.map((item)=>`<tr><td class="audit-time">${dateTime(item.created_at)}</td><td>${featureChip(item.feature_code)}</td><td><span class="entry-code">${esc(item.entry_point)}</span></td><td><span class="model-chip">${esc(item.model_name || item.model_provider)}</span></td><td class="numeric">${fmt.format(item.input_tokens)}</td><td class="numeric">${fmt.format(item.output_tokens)}</td><td class="numeric total-token">${fmt.format(item.total_tokens)}</td><td class="numeric" title="${fmt.format(item.latency_ms)} ms">${duration(item.latency_ms)}</td><td>${statusPill(item.status)}</td></tr>`).join('') : '<tr><td colspan="9" class="table-empty">暂无模型调用记录</td></tr>';
}

function renderWorkflow(workflows) { byId('workflow').innerHTML = (workflows.catalog || []).map((item)=>`<button type="button" class="workflow-card" data-workflow="${esc(item.id)}"><h3>${esc(item.title)}</h3><p>${esc(item.summary)}</p><p class="workflow-nodes">${item.nodes.map((node)=>esc(node.title)).join(' → ')}</p></button>`).join('') || '<p class="empty-state">尚未声明工作流。</p>'; }
async function showWorkflow(id) { const response=await fetch(`/api/admin/agent-workflows/${encodeURIComponent(id)}`); const payload=await response.json(); if(!response.ok) throw new Error(payload.error || '工作流详情读取失败'); const item=payload.workflow; byId('workflow-dialog-title').textContent=item.title; const nodes=item.nodes.map((node,index)=>`<article class="workflow-node"><h3>${index+1}. ${esc(node.title)}</h3><p>${esc(node.settings)}</p></article>`).join(''); const runs=payload.runs?.length ? `<section class="workflow-runs"><h3>最近运行</h3><ul>${payload.runs.slice(0,8).map((run)=>`<li>${esc(run.created_at)} · ${esc(run.status)} · ${esc(run.elapsed_ms)} ms</li>`).join('')}</ul></section>` : '<section class="workflow-runs"><h3>最近运行</h3><p>暂未记录运行。</p></section>'; byId('workflow-dialog-content').innerHTML=`<p class="workflow-detail-summary">触发方式：${esc(item.trigger)}。${esc(item.summary)}</p><div class="workflow-node-list">${nodes}</div>${runs}`; byId('workflow-dialog').showModal(); }

async function loadAdmin() { const [usageResponse,workflowResponse]=await Promise.all([fetch('/api/admin/llm-usage'),fetch('/api/admin/agent-workflows')]); if(!usageResponse.ok || !workflowResponse.ok) throw new Error('Token 或工作流数据加载失败'); renderUsage(await usageResponse.json()); renderWorkflow(await workflowResponse.json()); }

function configurePanel() {
  const selected = panelCopy[adminPanel] ? adminPanel : 'overview';
  document.querySelectorAll('.admin-section[data-admin-panel]').forEach((section) => {
    section.hidden = selected !== 'overview' && section.dataset.adminPanel !== selected;
  });
  if (selected === 'overview') return selected;
  const [title, intro] = panelCopy[selected];
  document.querySelector('.hero h1').textContent = title;
  document.querySelector('.admin-intro').textContent = intro;
  document.querySelector('.hero > p').textContent = 'STELLA CONTROL PLANE';
  return selected;
}

byId('check-model').addEventListener('click',checkModel); byId('save-cmmi-target').addEventListener('click',saveCmmiTarget); byId('refresh-queues').addEventListener('click',loadQueues); byId('open-model-profile').addEventListener('click',()=>openProfileDialog()); byId('model-profile-form').addEventListener('submit',saveModelProfile); byId('ai-capability-toggle').addEventListener('change',saveAiCapability); byId('presentation-masking-toggle').addEventListener('change',savePresentationMasking);
byId('queue-rows').addEventListener('click',(event)=>{const button=event.target.closest('[data-queue-action]'); if(button) queueAction(button);}); byId('workflow').addEventListener('click',(event)=>{const card=event.target.closest('[data-workflow]'); if(card) showWorkflow(card.dataset.workflow).catch((error)=>window.alert(error.message));});
window.addEventListener('resize',()=>Object.values(charts).forEach((instance)=>instance.resize()));
window.addEventListener('themechange',()=>{
  if (adminPanel === 'overview' || adminPanel === 'tokens') loadUsage().catch((error)=>setMessage('model-config-message',error.message,'error'));
});

async function loadUsage() { const response = await fetch('/api/admin/llm-usage'); if (!response.ok) throw new Error('Token 数据加载失败'); renderUsage(await response.json()); }
async function loadWorkflows() { const response = await fetch('/api/admin/agent-workflows'); if (!response.ok) throw new Error('工作流数据加载失败'); renderWorkflow(await response.json()); }

const selectedPanel = configurePanel();
const initialLoaders = selectedPanel === 'overview'
  ? [loadUsage(), loadWorkflows(), loadModelConfig(), loadAiCapability(), loadPresentationMasking(), loadCmmiTarget(), loadQueues()]
  : selectedPanel === 'models'
    ? [loadModelConfig()]
    : selectedPanel === 'system'
      ? [loadAiCapability(), loadPresentationMasking(), loadCmmiTarget()]
    : selectedPanel === 'queues'
      ? [loadQueues()]
      : selectedPanel === 'tokens'
        ? [loadUsage()]
        : [loadWorkflows()];
Promise.all(initialLoaders).catch((error)=>setMessage('model-config-message',error.message,'error'));
if (selectedPanel === 'overview' || selectedPanel === 'queues') queueTimer=window.setInterval(loadQueues,5000);
window.addEventListener('beforeunload',()=>window.clearInterval(queueTimer));

const dataAgentFields = [
  ['period_column','周期/日期列'], ['team_column','交付团队列'], ['project_column','项目集列'],
  ['metric_key_column','指标名称列'], ['metric_value_column','指标值列']
];
let dataAgentState = null;

function dataAgentJson(response, fallback) { return response.json().then((payload) => { if (!response.ok) throw new Error(payload.error || fallback); return payload; }); }
function dataAgentOptions(columns, selected) { return `<option value="">不映射</option>${columns.map((column)=>`<option value="${esc(column)}" ${column === selected ? 'selected' : ''}>${esc(column)}</option>`).join('')}`; }
function dataAgentMappingValue() {
  const mapping = {};
  dataAgentFields.forEach(([key])=>{ mapping[key] = byId(`data-agent-${key}`).value; });
  mapping.time_grain = byId('data-agent-time-grain').value;
  mapping.dimension_type = byId('data-agent-dimension-type').value;
  mapping.metric_key_constant = byId('data-agent-metric-key-constant').value.trim();
  return mapping;
}
function renderDataAgentPreview(payload) {
  dataAgentState = {...dataAgentState, mapping:payload.mapping};
  const rows = payload.preview || [];
  byId('data-agent-plan').textContent = JSON.stringify(payload.mapping, null, 2);
  byId('data-agent-preview-summary').textContent = `源数据 ${payload.summary?.source_rows || 0} 行；可导入 ${payload.summary?.valid_rows || 0} 行；拒绝 ${payload.summary?.rejected_rows || 0} 行。`;
  const columns = ['source_row','time_grain','period_label','dimension_type','dimension_value','metric_key','metric_value'];
  byId('data-agent-preview').innerHTML = rows.length ? `<table><thead><tr>${columns.map((column)=>`<th>${esc(column)}</th>`).join('')}</tr></thead><tbody>${rows.map((row)=>`<tr>${columns.map((column)=>`<td>${esc(row[column])}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '<p class="health-message">当前映射没有生成可导入行。</p>';
  byId('data-agent-confirm').disabled = !rows.length;
}
function renderDataAgentMapping(payload) {
  const mapping = payload.mapping || {}, columns = payload.columns || [];
  byId('data-agent-analysis').textContent = [payload.analysis_label || '规则与算法映射', payload.warning].filter(Boolean).join(' · ');
  byId('data-agent-mapping-fields').innerHTML = dataAgentFields.map(([key,label])=>`<label>${label}<select id="data-agent-${key}">${dataAgentOptions(columns, mapping[key])}</select></label>`).join('')
    + `<label>时间粒度<select id="data-agent-time-grain">${['month','week','quarter','year','sprint'].map((value)=>`<option value="${value}" ${mapping.time_grain === value ? 'selected' : ''}>${value}</option>`).join('')}</select></label>`
    + `<label>聚合维度<select id="data-agent-dimension-type">${[['all','组织'],['team','交付团队'],['project','项目集']].map(([value,label])=>`<option value="${value}" ${mapping.dimension_type === value ? 'selected' : ''}>${label}</option>`).join('')}</select></label>`
    + `<label class="full">固定指标名称（未映射指标名称列时使用）<input id="data-agent-metric-key-constant" value="${esc(mapping.metric_key_constant || '')}" placeholder="例如：release_lead_time"></label>`;
  byId('data-agent-mapping-stage').hidden = false;
  renderDataAgentPreview(payload);
}
async function analyzeDataAgentFile() {
  const file = byId('data-agent-file').files[0]; if (!file) { setMessage('data-agent-message','请选择 Excel 或 CSV 文件。','error'); return; }
  const button = byId('data-agent-analyze'); button.disabled = true; button.textContent = '正在分析…'; setMessage('data-agent-message','仅发送列名和前 12 行样本给当前所选模型；模型关闭时使用规则映射。');
  try { const body = new FormData(); body.append('file', file); const response = await fetch('/api/admin/data-agent/analyze',{method:'POST',body}); const payload = await dataAgentJson(response,'数据智能体分析失败'); dataAgentState = payload; renderDataAgentMapping(payload); setMessage('data-agent-message',`已生成映射建议：${payload.filename}`,'reachable'); }
  catch (error) { setMessage('data-agent-message',error.message,'error'); }
  finally { button.disabled = false; button.textContent = '分析并生成映射'; }
}
async function previewDataAgentMapping() {
  if (!dataAgentState?.batch_id) return; const button = byId('data-agent-preview-button'); button.disabled = true;
  try { const response = await fetch('/api/admin/data-agent/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batch_id:dataAgentState.batch_id,mapping:dataAgentMappingValue()})}); renderDataAgentPreview(await dataAgentJson(response,'映射预览失败')); setMessage('data-agent-message','映射预览已更新；请核对后确认导入。','reachable'); }
  catch (error) { setMessage('data-agent-message',error.message,'error'); }
  finally { button.disabled = false; }
}
async function confirmDataAgentImport() {
  if (!dataAgentState?.batch_id || !window.confirm('确认写入补充 EAV 事实？此操作不会覆盖 Jira 自动指标。')) return;
  const button = byId('data-agent-confirm'); button.disabled = true;
  try { const response = await fetch('/api/admin/data-agent/confirm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batch_id:dataAgentState.batch_id,mapping:dataAgentMappingValue()})}); const payload = await dataAgentJson(response,'确认导入失败'); setMessage('data-agent-message',payload.message,'reachable'); byId('data-agent-confirm').disabled = true; }
  catch (error) { setMessage('data-agent-message',error.message,'error'); button.disabled = false; }
}
function mountDataAgent() {
  const root = document.querySelector('[data-admin-panel="system"] .admin-split'); if (!root || byId('data-agent-open')) return;
  const card = document.createElement('article'); card.className = 'control-card';
  card.innerHTML = '<h3>数据智能体</h3><p class="health-message">上传 Excel 或 CSV，生成受控字段映射并预览补充 EAV 事实。原始文件仅在服务内存保留 30 分钟，确认前不会写入数据库。</p><button id="data-agent-open" class="secondary-action" type="button">打开数据导入智能体</button>';
  root.append(card);
  const dialog = document.createElement('dialog'); dialog.id = 'data-agent-dialog'; dialog.className = 'admin-dialog';
  dialog.innerHTML = '<form method="dialog"><div class="dialog-title"><div><p class="section-kicker">DATA AGENT</p><h2>数据导入智能体</h2></div><button value="cancel" aria-label="关闭">x</button></div><p class="workflow-detail-summary">模型只提出字段映射建议；系统只执行固定、可审计的转换计划，不执行模型生成的任意脚本。</p><label class="full">源文件<input id="data-agent-file" type="file" accept=".xlsx,.xls,.csv"></label><div class="model-fields"><button id="data-agent-analyze" class="health-button" type="button">分析并生成映射</button><p id="data-agent-message" class="health-message" aria-live="polite"></p></div><section id="data-agent-mapping-stage" hidden><p id="data-agent-analysis" class="health-message"></p><div id="data-agent-mapping-fields" class="form-grid"></div><div class="model-fields"><button id="data-agent-preview-button" class="secondary-action" type="button">更新映射预览</button><button id="data-agent-confirm" class="health-button" type="button" disabled>确认导入补充 EAV</button></div><p id="data-agent-preview-summary" class="health-message"></p><details><summary>受控转换计划（非可执行脚本）</summary><pre id="data-agent-plan"></pre></details><div id="data-agent-preview" class="table-wrap"></div></section></form>';
  document.body.append(dialog); byId('data-agent-open').addEventListener('click',()=>dialog.showModal()); byId('data-agent-analyze').addEventListener('click',analyzeDataAgentFile); byId('data-agent-preview-button').addEventListener('click',previewDataAgentMapping); byId('data-agent-confirm').addEventListener('click',confirmDataAgentImport);
}
mountDataAgent();
