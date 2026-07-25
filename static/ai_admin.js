const fmt = new Intl.NumberFormat('zh-CN');
const byId = (id) => document.getElementById(id);

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
}

function renderHealth(health) {
  byId('model-name').textContent = `模型：${health.model || '--'}`;
  byId('model-endpoint').textContent = `服务：${health.base_url || '--'}`;
  const last = health.last_inference;
  byId('model-last-run').textContent = last ? `最近推理：${last.status} · ${last.latency_ms} ms` : '最近推理：暂无记录';
  const message = byId('model-health-message');
  const statusText = { reachable: '服务可达', registry_unavailable: '模型注册信息不可用', not_configured: '未配置 API Key' }[health.status] || '检查中';
  const modelText = health.model_available === true ? '，目标模型已注册' : health.model_available === false ? '，目标模型未在服务注册表中' : '';
  message.dataset.state = health.status || '';
  message.textContent = `${statusText}${modelText}${health.latency_ms ? ` · ${health.latency_ms} ms` : ''}${health.message ? ` · ${health.message}` : ''}`;
}

function renderModelConfig(config) {
  const select = byId('model-select');
  select.replaceChildren(...config.available_models.map((model) => new Option(model, model, false, model === config.model)));
  select.disabled = Boolean(config.managed_by_environment);
  byId('save-model').disabled = Boolean(config.managed_by_environment);
  byId('model-config-endpoint').textContent = `服务：${config.base_url || '--'}`;
  const message = byId('model-config-message');
  message.dataset.state = config.managed_by_environment ? 'not_configured' : '';
  message.textContent = config.managed_by_environment ? '模型由服务器环境变量管理，页面配置已锁定。' : '保存后，新的智能解读请求将使用所选模型。';
}

async function loadModelConfig() {
  const response = await fetch('/api/admin/model-config');
  if (!response.ok) throw new Error('模型配置加载失败');
  renderModelConfig(await response.json());
}

async function saveModelConfig() {
  const button = byId('save-model');
  const message = byId('model-config-message');
  button.disabled = true;
  button.textContent = '正在保存…';
  try {
    const response = await fetch('/api/admin/model-config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: byId('model-select').value }) });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '模型配置保存失败');
    renderModelConfig(payload);
    message.dataset.state = 'reachable';
    message.textContent = `已切换为 ${payload.model}。新的智能解读请求将立即使用该模型。`;
  } catch (error) {
    message.dataset.state = 'registry_unavailable';
    message.textContent = error.message;
  } finally {
    button.disabled = byId('model-select').disabled;
    button.textContent = '保存模型';
  }
}

function renderCmmiTarget(config) {
  byId('cmmi-target-level').value = String(config.target_level);
  byId('cmmi-target-summary').textContent = `组织目标：CMMI ${config.target_level} 级`;
  byId('cmmi-target-message').textContent = config.notice || '目标用于过程域要求差距映射。';
}

async function loadCmmiTarget() {
  const response = await fetch('/api/admin/cmmi-target');
  if (!response.ok) throw new Error('CMMI 目标加载失败');
  renderCmmiTarget(await response.json());
}

async function saveCmmiTarget() {
  const button = byId('save-cmmi-target');
  button.disabled = true; button.textContent = '正在保存…';
  try {
    const response = await fetch('/api/admin/cmmi-target', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target_level: Number(byId('cmmi-target-level').value) }) });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || 'CMMI 目标保存失败');
    renderCmmiTarget(payload);
    byId('cmmi-target-message').dataset.state = 'reachable';
    byId('cmmi-target-message').textContent = `已设定为 CMMI ${payload.target_level} 级目标。后续 PA 页面将显示对应要求的证据覆盖与缺口。`;
  } catch (error) {
    byId('cmmi-target-message').dataset.state = 'unreachable';
    byId('cmmi-target-message').textContent = error.message;
  } finally { button.disabled = false; button.textContent = '保存目标'; }
}

async function checkModel() {
  const button = byId('check-model');
  button.disabled = true;
  button.textContent = '正在检查…';
  byId('model-health-message').textContent = '正在读取模型服务注册信息…';
  try {
    const response = await fetch('/api/admin/model-health', { method: 'POST' });
    if (!response.ok) throw new Error(`检查请求失败（${response.status}）`);
    renderHealth(await response.json());
  } catch (error) {
    const message = byId('model-health-message');
    message.dataset.state = 'unreachable';
    message.textContent = `模型检查失败：${error.message}`;
  } finally {
    button.disabled = false;
    button.textContent = '检查模型服务';
  }
}

function renderWorkflow(workflows) {
  const catalog = workflows.catalog.map((item) => `<article class="workflow-card"><h3>${esc(item.title)}</h3><p>${esc(item.summary)}</p><p class="workflow-nodes">${item.nodes.map(esc).join(' → ')}</p></article>`).join('');
  const runs = workflows.runs.slice(0, 8).map((item) => `<article class="workflow-card"><h3>${esc(item.workflow_id)}</h3><p>${esc(item.status)} · ${esc(item.elapsed_ms)} ms · ${esc(item.created_at)}</p></article>`).join('');
  byId('workflow').innerHTML = catalog + runs || '<p class="empty-state">尚未记录工作流运行。</p>';
}

async function loadAdmin() {
  try {
    const [usageResponse, workflowResponse] = await Promise.all([fetch('/api/admin/llm-usage'), fetch('/api/admin/agent-workflows')]);
    if (!usageResponse.ok || !workflowResponse.ok) throw new Error('管理数据加载失败');
    const [usage, workflows] = await Promise.all([usageResponse.json(), workflowResponse.json()]);
    byId('requests').textContent = fmt.format(usage.summary.requests || 0);
    byId('tokens').textContent = fmt.format(usage.summary.tokens || 0);
    byId('latency').textContent = `${fmt.format(usage.summary.latency_ms || 0)} ms`;
    const chart = echarts.init(byId('usage-chart'));
    const theme = getChartThemeTokens(); chart.setOption({ tooltip: { backgroundColor: theme.surface, borderColor: theme.line, textStyle: { color: theme.text } }, grid: { left: 46, right: 20, top: 22, bottom: 45 }, xAxis: { type: 'category', data: usage.models.map((item) => item.model_name || item.model_provider), axisLabel: { color: theme.muted } }, yAxis: { type: 'value', axisLabel: { color: theme.muted }, splitLine: { lineStyle: { color: theme.chartGrid } } }, series: [{ type: 'bar', data: usage.models.map((item) => item.tokens), itemStyle: { color: theme.cyan, borderRadius: [4, 4, 0, 0] } }] });
    window.addEventListener('resize', () => chart.resize());
    byId('logs').innerHTML = usage.recent.length ? usage.recent.map((item) => `<tr><td>${esc(item.created_at)}</td><td>${esc(item.entry_point)}</td><td>${esc(item.model_name || item.model_provider)}</td><td>${esc(item.input_tokens)}</td><td>${esc(item.output_tokens)}</td><td>${esc(item.total_tokens)}</td><td>${esc(item.latency_ms)} ms</td><td>${esc(item.status)}</td></tr>`).join('') : '<tr><td colspan="8">暂无模型调用记录</td></tr>';
    renderWorkflow(workflows);
  } catch (error) {
    byId('workflow').innerHTML = `<p class="empty-state">${esc(error.message)}</p>`;
  }
}

byId('check-model').addEventListener('click', checkModel);
byId('save-model').addEventListener('click', saveModelConfig);
byId('save-cmmi-target').addEventListener('click', saveCmmiTarget);
Promise.all([loadAdmin(), loadModelConfig(), loadCmmiTarget()]).catch((error) => { byId('model-config-message').textContent = error.message; });
