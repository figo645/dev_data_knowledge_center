const state = { grain: 'month', dimension: 'organization', period: '', payload: null, batchId: '', projects: [], availableProjects: [] };
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
let jobPollTimer;

function jobStorageKey() {
  return `cmmi-assessment-batch:${state.grain}:${state.dimension}:${state.projects.join('|')}`;
}

function cmmiScopeParams(values = {}) {
  const params = new URLSearchParams(values);
  state.projects.forEach((project) => params.append('project', project));
  return params;
}

function renderScopeButton() {
  const button = document.querySelector('#cmmi-scope-button');
  if (!button) return;
  button.textContent = state.projects.length ? `评估范围：${state.projects.length} 个项目集` : '评估范围：全组织';
}

function renderScopeOptions() {
  const root = document.querySelector('#cmmi-project-options');
  const query = document.querySelector('#cmmi-project-search').value.trim().toLowerCase();
  const projects = state.availableProjects.filter((project) => project.toLowerCase().includes(query));
  root.replaceChildren(...projects.map((project) => {
    const label = document.createElement('label'); label.className = 'cmmi-project-option';
    const input = document.createElement('input'); input.type = 'checkbox'; input.value = project; input.checked = state.projects.includes(project);
    input.addEventListener('change', () => { state.projects = input.checked ? [...new Set([...state.projects, project])].sort() : state.projects.filter((item) => item !== project); });
    const text = document.createElement('span'); text.textContent = project; label.append(input, text); return label;
  }));
}

async function loadScopeProjects() {
  const response = await fetch('/api/meetings/cmmi-assessment/projects');
  if (!response.ok) throw new Error('项目集范围选项加载失败');
  state.availableProjects = (await response.json()).projects || [];
  renderScopeButton();
}

function renderJob(job) {
  const panel = document.querySelector('#cmmi-job-progress');
  const labels = { queued: '排队中', collecting_metrics: '收集指标', model_reasoning: '模型评估', saving_snapshot: '保存快照', completed: '已完成', failed: '失败', cancelled: '已停止' };
  panel.hidden = false;
  document.querySelector('#cmmi-job-phase').textContent = labels[job.phase] || job.phase;
  document.querySelector('#cmmi-job-message').textContent = job.error_message || job.message;
  document.querySelector('#cancel-cmmi').hidden = !['queued', 'collecting_metrics', 'model_reasoning', 'saving_snapshot'].includes(job.phase);
}

function stopJobPolling() {
  window.clearTimeout(jobPollTimer);
  document.querySelector('#refresh-cmmi').disabled = false;
  document.querySelector('#refresh-cmmi').textContent = '进入 PA 初筛队列';
  document.querySelector('#cancel-cmmi').hidden = true;
}

async function pollBatch(batchId) {
  try {
    const response = await fetch(`/api/meetings/cmmi-assessment/batches/${batchId}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '批量初筛状态读取失败');
    const batch = payload.batch;
    renderJob({ phase: batch.status === 'completed' ? 'completed' : batch.status === 'failed' ? 'failed' : batch.status === 'cancelled' ? 'cancelled' : batch.status === 'running' ? 'model_reasoning' : 'queued', message: batch.message });
    if (batch.status === 'completed') {
      sessionStorage.removeItem(jobStorageKey()); stopJobPolling(); await loadSnapshot(); return;
    }
    if (batch.status === 'failed') {
      sessionStorage.removeItem(jobStorageKey()); stopJobPolling();
      document.querySelector('#cmmi-status').textContent = batch.message || '评估批次未完成，请重新提交。';
      return;
    }
    if (batch.status === 'cancelled') {
      sessionStorage.removeItem(jobStorageKey()); state.batchId = ''; stopJobPolling();
      document.querySelector('#cmmi-status').textContent = batch.message || '队列已停止；已完成的周期快照会保留。';
      return;
    }
    jobPollTimer = window.setTimeout(() => pollBatch(batchId), 1200);
  } catch (error) {
    sessionStorage.removeItem(jobStorageKey()); stopJobPolling(); document.querySelector('#cmmi-status').textContent = error.message;
  }
}

async function pollJob(jobId) {
  try {
    const response = await fetch(`/api/meetings/cmmi-assessment/jobs/${jobId}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '评估任务状态读取失败');
    const job = payload.job;
    renderJob(job);
    if (job.status === 'completed') {
      sessionStorage.removeItem(jobStorageKey());
      stopJobPolling();
      await loadSnapshot();
      return;
    }
    if (job.status === 'failed') {
      sessionStorage.removeItem(jobStorageKey());
      stopJobPolling();
      document.querySelector('#cmmi-status').textContent = job.error_message || '评估任务失败，请重新提交。';
      return;
    }
    jobPollTimer = window.setTimeout(() => pollJob(jobId), 1000);
  } catch (error) {
    stopJobPolling();
    document.querySelector('#cmmi-status').textContent = error.message;
  }
}

function renderSnapshot(snapshot, warning = '') {
  const status = document.querySelector('#cmmi-status');
  const content = document.querySelector('#cmmi-content');
  if (!snapshot) {
    document.querySelector('#cmmi-model').textContent = '默认模型快照';
    document.querySelector('#cmmi-created').textContent = '尚无评估快照';
    status.textContent = '当前范围尚未生成 AI 评估。';
    document.querySelector('#cmmi-coverage').textContent = '尚无评估范围快照';
    content.innerHTML = '<div class="radar-empty"><span>◌</span><div><strong>正在加载 CMMI 3.0 PA 证据预览</strong><p>首次打开无需调用模型；刷新当前时间粒度后将保存全部周期的 AI 初筛快照。</p></div></div>';
    return;
  }
  document.querySelector('#cmmi-model').textContent = `模型：${snapshot.model_name || '--'}`;
  document.querySelector('#cmmi-created').textContent = snapshot.created_at || '刚刚生成';
  status.textContent = snapshot.status === 'completed' ? 'CMMI 与交付 AI 联合评估快照' : `模型未完成，当前为规则快照${warning ? '：' + warning : ''}`;
  const source = snapshot.source_metrics || {};
  const isOrganization = source.evaluation_level === 'organization';
  const scopedProjects = source.scope_projects || [];
  const flags = [scopedProjects.length ? `评估范围：${scopedProjects.length} 个项目集` : '评估范围：全组织', source.communication_management_available ? '沟通管理数据已纳入' : '沟通管理数据待补充', isOrganization ? (source.deliverable_evidence_available ? '产出物已纳入' : '产出物待补充') : '产出物：仅组织级评价', source.efficiency_data?.length ? '效能数据已纳入' : '效能数据待补充'];
  document.querySelector('#cmmi-coverage').textContent = flags.join(' · ');
  renderGovernanceVisual(source, snapshot.assessment || '评估快照为空。');
}

function numeric(value) {
  const number = Number.parseFloat(value);
  return Number.isFinite(number) ? number : null;
}

function clamp(value) { return Math.max(0, Math.min(100, Math.round(value))); }

function signalLabel(level) {
  return level === 'red' ? '需处置' : level === 'yellow' ? '待验证' : '能力信号';
}

function addCoverageBar(parent, domain) {
  const value = numeric(domain.coverage_percent);
  const level = value === null ? 'yellow' : value < 60 ? 'red' : value < 85 ? 'yellow' : 'blue';
  const row = document.createElement('div'); row.className = `energy-row is-${level}`;
  row.setAttribute('role', 'button'); row.tabIndex = 0;
  row.setAttribute('aria-label', `查看 ${domain.code || 'PA'} ${domain.name || ''} 的评估详情`);
  row.addEventListener('click', () => showPracticeAreaAssessment(domain));
  row.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault(); showPracticeAreaAssessment(domain);
  });
  const meta = document.createElement('div'); meta.className = 'energy-meta';
  const name = document.createElement('span'); name.textContent = `${domain.code} · ${domain.name}`;
  const score = document.createElement('strong'); score.textContent = value === null ? '需刷新' : `${value}%`;
  meta.append(name, score);
  const track = document.createElement('div'); track.className = 'energy-track'; track.setAttribute('role', 'img'); track.setAttribute('aria-label', `${domain.code} 目标要求覆盖：${value === null ? '需刷新快照' : value + '%'}`);
  const fill = document.createElement('i'); fill.style.setProperty('--energy', `${value || 0}%`); track.append(fill);
  const note = document.createElement('p');
  if (value === null) note.textContent = '该历史快照不包含目标要求映射。刷新该时间粒度后生成新的差距快照。';
  else if (domain.gaps?.length) note.textContent = `${domain.covered_count}/${domain.required_count} 项已具备可验证证据；待补：${domain.gaps.slice(0, 2).join('、')}${domain.gaps.length > 2 ? '等' : ''}`;
  else note.textContent = `${domain.covered_count}/${domain.required_count} 项目标要求均已找到当前范围内的可验证证据。`;
  row.append(meta, track, note);
  if (domain.requirements?.length) {
    const requirements = document.createElement('div'); requirements.className = 'requirement-chips';
    domain.requirements.forEach((requirement) => { const chip = document.createElement('span'); chip.className = requirement.met ? 'met' : 'gap'; chip.textContent = `L${requirement.tier} · ${requirement.label}`; requirements.append(chip); });
    row.append(requirements);
  }
  parent.append(row);
}

function practiceAreaPeriodLabel() {
  const grainLabel = state.grain === 'month' ? '月度' : state.grain === 'quarter' ? '季度' : '年度';
  return `${state.period || '当前'} · ${grainLabel}组织范围`;
}

function practiceAreaRequirementRow(requirement) {
  const row = document.createElement('div'); row.className = 'pa-requirement-row';
  const label = document.createElement('span');
  label.textContent = `L${requirement.tier || '--'} · ${requirement.label || '未命名目标要求'}`;
  const status = document.createElement('strong');
  status.className = requirement.met ? 'is-met' : 'is-gap';
  status.textContent = requirement.met ? '已具备可验证证据' : '待补证';
  row.append(label, status);
  return row;
}

function showPracticeAreaAssessment(domain) {
  if (!domain) return;
  const dialog = document.querySelector('#pa-assessment-detail');
  const content = document.querySelector('#pa-assessment-content');
  const value = numeric(domain.coverage_percent);
  const requirements = Array.isArray(domain.requirements) ? domain.requirements : [];
  const gaps = Array.isArray(domain.gaps) ? domain.gaps : [];
  document.querySelector('#pa-assessment-title').textContent = `${domain.code || 'PA'} · ${domain.name || '过程域'} 评估详情`;
  document.querySelector('#pa-assessment-period').textContent = practiceAreaPeriodLabel();
  document.querySelector('#pa-assessment-meta').textContent = domain.scope || '组织级 CMMI 3.0 Practice Area 证据映射';

  const summary = document.createElement('section'); summary.className = 'team-detail-summary pa-detail-summary';
  [
    ['目标要求覆盖', value === null ? '需刷新' : `${value}%`],
    ['已具备证据', `${domain.covered_count ?? 0} 项`],
    ['目标要求总数', `${domain.required_count ?? requirements.length} 项`],
    ['待补证项', `${gaps.length} 项`],
  ].forEach(([label, metric]) => { const item = document.createElement('div'); const name = document.createElement('span'); name.textContent = label; const measure = document.createElement('strong'); measure.textContent = metric; item.append(name, measure); summary.append(item); });

  const requirementsSection = document.createElement('section'); requirementsSection.className = 'team-domain-list pa-requirement-list';
  const requirementsTitle = document.createElement('h3'); requirementsTitle.textContent = '目标要求与当前证据'; requirementsSection.append(requirementsTitle);
  if (requirements.length) requirements.forEach((requirement) => requirementsSection.append(practiceAreaRequirementRow(requirement)));
  else requirementsSection.append(teamDetailCard('要求映射待生成', '该历史快照尚未包含逐项要求映射。可刷新当前时间粒度以生成新的差距快照。', 'yellow'));

  const gapsSection = document.createElement('section'); gapsSection.className = 'team-recommendations pa-gap-list';
  const gapsTitle = document.createElement('h3'); gapsTitle.textContent = '优先补证事项'; gapsSection.append(gapsTitle);
  if (gaps.length) gaps.forEach((gap, index) => gapsSection.append(teamDetailCard(`待补证 ${index + 1}`, gap, index === 0 ? 'red' : 'yellow')));
  else gapsSection.append(teamDetailCard('当前观察', '当前目标映射要求均已找到可验证证据，仍应由过程负责人抽样核验原始记录与适用范围。'));
  const boundary = teamDetailCard('评价边界', '该视图展示的是当前周期、组织范围内的 CMMI 3.0 PA 证据映射与初筛信号，不构成正式 CMMI 认证、成熟度等级或过程域能力评级。', 'yellow');
  content.replaceChildren(summary, requirementsSection, gapsSection, boundary);
  if (!dialog.open) dialog.showModal();
}

function renderPracticeAreaMatrix(parent, domains) {
  domains.forEach((domain) => addCoverageBar(parent, domain));
}

function normalizePracticeAreas(source) {
  const existing = source.process_domains || [];
  if (existing.length && typeof existing[0] === 'object') return existing;
  return source.evaluation_level === 'organization'
    ? [{code:'GOV',name:'治理',scope:'组织治理决策、责任与监督'},{code:'MPA',name:'过程资产管理',scope:'组织级产出物与可追溯性'},{code:'PCM',name:'过程管理',scope:'过程定义、部署与改进'},{code:'MPM',name:'绩效与度量管理',scope:'效能度量与趋势'},{code:'PQA',name:'过程与产品质量保证',scope:'质量与合规证据'},{code:'MRO',name:'风险与机会管理',scope:'风险与行动项'},{code:'TS',name:'技术解决方案',scope:'架构与技术评审'},{code:'VV',name:'验证与确认',scope:'验证与反馈闭环'}]
    : [{code:'PLAN',name:'策划',scope:'工作策划与跟踪'},{code:'RDM',name:'需求开发与管理',scope:'需求沟通与追溯'},{code:'MRO',name:'风险与机会管理',scope:'风险与行动项'},{code:'MPM',name:'绩效与度量管理',scope:'效能趋势'},{code:'PQA',name:'过程与产品质量保证',scope:'质量与合规'},{code:'TS',name:'技术解决方案',scope:'技术评审'},{code:'VV',name:'验证与确认',scope:'闭环验证'}];
}

function renderGovernanceVisual(source, text) {
  const content = document.querySelector('#cmmi-content');
  const summary = source.summary || {};
  const meetingTypes = source.meeting_types || [];
  const evidence = source.evidence || {};
  const isOrganization = source.evaluation_level === 'organization';
  const practiceAreas = normalizePracticeAreas(source);
  const quality = numeric(summary.average_quality_score);
  const risk = numeric(summary.average_risk_score);
  const actionCount = numeric(summary.action_item_count);
  const technical = meetingTypes.find((item) => item.meeting_type === '技术架构会议');
  const technicalCount = numeric(technical?.meeting_count) || 0;
  const totalMeetings = numeric(summary.meeting_count) || 0;
  const communicationCoverage = source.communication_management_available ? 100 : null;
  const riskLevel = risk !== null && risk < 2 && actionCount > 0 ? 'yellow' : risk !== null && risk >= 3.5 ? 'red' : 'blue';
  const visual = document.createElement('section'); visual.className = 'governance-console'; visual.setAttribute('aria-label', 'CMMI 治理态势图');
  const header = document.createElement('div'); header.className = 'console-header';
  const title = document.createElement('div');
  const heading = document.createElement('h3'); heading.textContent = isOrganization ? 'CMMI 3.0 组织级证据指挥板' : 'CMMI 3.0 团队级 PA 证据指挥板';
  const target = source.target_maturity_level || 3;
  const scopedProjects = source.scope_projects || [];
  const scopeLabel = scopedProjects.length ? `评估范围：${scopedProjects.join('、')}。` : '评估范围：全组织。';
  const subheading = document.createElement('p'); subheading.textContent = `${scopeLabel}组织目标：CMMI ${target} 级。下方百分比表示该目标映射要求中已有可验证证据的覆盖率，不构成正式认证或成熟度评级。`;
  const domains = document.createElement('div'); domains.className = 'domain-chips';
  practiceAreas.forEach((domain) => { const chip = document.createElement('span'); chip.textContent = `${domain.code} ${domain.name}`; domains.append(chip); });
  title.append(heading, subheading, domains);
  const status = document.createElement('div'); status.className = 'console-legend';
  [['blue', '覆盖充分'], ['yellow', '部分覆盖'], ['red', '优先补齐']].forEach(([level, label]) => { const item = document.createElement('span'); item.className = `legend-${level}`; item.textContent = label; status.append(item); });
  header.append(title, status);
  const grid = document.createElement('div'); grid.className = 'governance-grid';
  const matrix = document.createElement('section'); matrix.className = 'capability-matrix';
  const matrixTitle = document.createElement('h4'); matrixTitle.textContent = isOrganization ? `目标 L${target} · 组织级 PA 要求覆盖矩阵` : `目标 L${target} · 团队级 PA 要求覆盖矩阵`; matrix.append(matrixTitle);
  renderPracticeAreaMatrix(matrix, practiceAreas);
  const signals = document.createElement('section'); signals.className = 'signal-stack';
  const signalsTitle = document.createElement('h4'); signalsTitle.textContent = '验证与风险信号'; signals.append(signalsTitle);
  const createSignal = (level, label, main, note) => { const card = document.createElement('article'); card.className = `signal-card is-${level}`; const labelNode = document.createElement('span'); labelNode.textContent = label; const strong = document.createElement('strong'); strong.textContent = main; const paragraph = document.createElement('p'); paragraph.textContent = note; card.append(labelNode, strong, paragraph); return card; };
  signals.append(createSignal(riskLevel, riskLevel === 'yellow' ? '风险记录完整性' : '风险态势', risk === null ? '待补证' : '已观察', risk === null ? '当前范围缺少风险记录证据。' : risk < 2 && actionCount > 0 ? '行动项存在但风险暴露记录偏少，应抽样复核风险登记。' : '已纳入风险与行动项记录，仍需结合原始证据验证。'));
  if (isOrganization) signals.append(createSignal(communicationCoverage === null ? 'yellow' : 'blue', '沟通证据覆盖', communicationCoverage === null ? '未纳入' : '已纳入', communicationCoverage === null ? '当前仅能依据会议治理指标判断协同。' : `${evidence.communication?.evidence_count || 0} 条人工沟通证据进入本次快照。`));
  else signals.append(createSignal('yellow', '产出物边界', '组织级', '产出物证据不进入团队评分；请在组织级页面查看产出物治理评价。'));
  signals.append(createSignal(quality === null ? 'yellow' : 'blue', '过程记录状态', quality === null ? '待补证' : '已观察', quality !== null ? '会议记录质量仅用于定位需要复核的记录，不作为 CMMI 过程域能力分数。' : '缺少足够的过程记录。'));
  grid.append(matrix, signals); visual.append(header, grid);
  const teamMatrix = renderTeamMatrix(source.entities || [], isOrganization); if (teamMatrix) visual.append(teamMatrix);
  content.replaceChildren(visual, renderAssessment(text));
}

function renderTeamMatrix(entities, isOrganization) {
  if (!entities.length) return null;
  const section = document.createElement('section'); section.className = 'team-matrix';
  const title = document.createElement('h4'); title.textContent = isOrganization ? '团队过程协同成熟度观察' : '团队 / 项目集过程协同观察';
  const note = document.createElement('p'); note.textContent = isOrganization ? '覆盖当期所有有交付故事点的团队。通过沟通会议记录、过程证据与闭环情况形成观察，用于定位待补证团队；不推断 CMMI 等级。' : '显示当前范围的过程证据状态与沟通闭环观察，不显示或推断 CMMI 等级、成熟度级别或过程域分数。';
  const table = document.createElement('div'); table.className = 'matrix-table';
  const head = document.createElement('div'); head.className = 'matrix-head'; ['团队 / 项目集', '沟通会议', '协同证据', '过程观察'].forEach((label) => { const cell = document.createElement('span'); cell.textContent = label; head.append(cell); }); table.append(head);
  entities.forEach((entity) => {
    const evidenceCount = numeric(entity.meeting_count); const quality = numeric(entity.quality);
    const status = evidenceCount === null || evidenceCount === 0 ? 'red' : evidenceCount < 3 || (quality !== null && quality < 3) ? 'yellow' : 'blue';
    const row = document.createElement('button'); row.type = 'button'; row.className = `matrix-row is-${status}`;
    row.setAttribute('aria-label', `查看${entity.name || '未命名范围'}的团队级过程观察`);
    row.addEventListener('click', () => showTeamAssessment(entity.name));
    const name = document.createElement('strong'); name.textContent = entity.name || '未命名范围';
    const countCell = document.createElement('span'); countCell.textContent = evidenceCount === null ? '--' : `${evidenceCount} 条`;
    const evidenceCell = document.createElement('span'); evidenceCell.textContent = status === 'red' ? '待补证' : status === 'yellow' ? '待验证' : '证据充分';
    const statusCell = document.createElement('span'); statusCell.textContent = status === 'red' ? '优先补齐记录' : status === 'yellow' ? '复核闭环' : '持续观察';
    row.append(name, countCell, evidenceCell, statusCell); table.append(row);
  });
  section.append(title, note, table); return section;
}

function renderAssessment(text) {
  const titles = ['执行摘要', 'PA 证据矩阵', '证据链与覆盖范围', '过程风险与机会', '管理层验证动作', '证据缺口与评价边界', '总体成熟度判断', '沟通与干系人协同', '产出物与可追溯性', '项目管理与风险闭环', '架构技术治理'];
  const normalized = String(text).replace(/\*\*/g, '').replace(/平均\s*CMMI[^。；;\n]*[。；;]?/gi, '').replace(/(?:CMMI\s*)?合规率\s*[^。；;\n]*[。；;]?/gi, '').replace(/\n+/g, '\n').trim();
  const positions = titles.map((title) => ({ title, index: normalized.indexOf(title) })).filter((item) => item.index >= 0).sort((a, b) => a.index - b.index);
  const sections = positions.map((item, index) => ({ title: item.title, body: normalized.slice(item.index + item.title.length, positions[index + 1]?.index || normalized.length).replace(/^[：:\s]+/, '').trim() }));
  if (!sections.length) sections.push({ title: '专家初筛信号', body: normalized });
  const details = document.createElement('details'); details.className = 'assessment-details';
  const summary = document.createElement('summary'); summary.textContent = '展开专家判断与可验证依据'; details.append(summary);
  const body = document.createElement('div'); body.className = 'assessment-detail-grid';
  body.replaceChildren(...sections.map((section, index) => {
    const card = document.createElement('section'); card.className = `radar-card radar-card-${index % 4}`;
    const heading = document.createElement('h3'); heading.textContent = section.title;
    const body = document.createElement('p'); body.textContent = section.body || '当前快照未形成该维度的可验证结论。';
    card.append(heading, body); return card;
  }));
  details.append(body); return details;
}

function renderPeriods() {
  const strip = document.querySelector('#period-strip');
  strip.replaceChildren(...state.payload.periods.map((item) => {
    const button = document.createElement('button');
    button.textContent = item.period_label;
    button.className = item.period_start === state.period ? 'active' : '';
    button.onclick = () => { state.period = item.period_start; loadSnapshot(); };
    return button;
  }));
}

function renderMetricSummary() {
  const summary = state.payload.summary || {};
  const values = [
    number.format(summary.meeting_count || 0),
    number.format(summary.meeting_hours || 0) + ' h',
    summary.meeting_count ? '已接入' : '待补证',
    number.format(summary.action_item_count || 0),
  ];
  document.querySelectorAll('#metric-summary strong').forEach((node, index) => { node.textContent = values[index]; });
  document.querySelector('#scope').textContent = `${state.payload.periods.length} 个${state.grain === 'month' ? '月度' : state.grain === 'quarter' ? '季度' : '年度'}交付效能周期 · 组织级 PA 证据归纳；全部交付团队的过程协同成熟度观察在下方展开。`;
}

function applyContextSummary(source) {
  state.payload.summary = source.summary || {};
  renderMetricSummary();
}

function teamDetailValue(value, suffix = '') {
  const parsed = numeric(value);
  return parsed === null ? '--' : `${number.format(parsed)}${suffix}`;
}

function teamDetailCard(title, text, tone = 'blue') {
  const card = document.createElement('article'); card.className = `team-detail-card is-${tone}`;
  const heading = document.createElement('h3'); heading.textContent = title;
  const body = document.createElement('p'); body.textContent = text;
  card.append(heading, body); return card;
}

async function showTeamAssessment(team) {
  if (!team) return;
  const dialog = document.querySelector('#team-assessment-detail');
  const content = document.querySelector('#team-assessment-content');
  document.querySelector('#team-assessment-title').textContent = `${team} · 团队级过程观察`;
  document.querySelector('#team-assessment-period').textContent = `${state.period} · ${state.grain === 'month' ? '月度' : state.grain === 'quarter' ? '季度' : '年度'}范围`;
  document.querySelector('#team-assessment-meta').textContent = '正在读取该团队的会议治理证据与过程域差距…';
  content.replaceChildren(teamDetailCard('过程证据读取中', '正在整合会议记录、沟通闭环与效能观察；产出物不作为团队级证据。', 'yellow'));
  if (!dialog.open) dialog.showModal();
  try {
    const params = new URLSearchParams({ grain: state.grain, period: state.period, team });
    const response = await fetch(`/api/meetings/cmmi-assessment/team-detail?${params}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '团队过程观察读取失败');
    const detail = payload.detail;
    document.querySelector('#team-assessment-meta').textContent = `${detail.period} · ${detail.team} · 仅使用团队会议治理与交付效能证据`;
    const summary = detail.summary || {};
    const header = document.createElement('section'); header.className = 'team-detail-summary';
    [['沟通记录', teamDetailValue(summary.meeting_count, ' 条')], ['沟通投入', teamDetailValue(summary.meeting_hours, ' h')], ['行动项', teamDetailValue(summary.action_item_count, ' 项')], ['效能观察', `吞吐 ${teamDetailValue(detail.efficiency?.throughput)} · 缺陷 ${teamDetailValue(detail.efficiency?.defect_rate)}`]].forEach(([label, value]) => { const item = document.createElement('div'); const name = document.createElement('span'); name.textContent = label; const metric = document.createElement('strong'); metric.textContent = value; item.append(name, metric); header.append(item); });
    const domainSection = document.createElement('section'); domainSection.className = 'team-domain-list';
    const domainTitle = document.createElement('h3'); domainTitle.textContent = '团队级 PA 证据覆盖'; domainSection.append(domainTitle);
    (detail.process_domains || []).forEach((domain) => { const row = document.createElement('div'); row.className = 'team-domain-row'; const label = document.createElement('span'); label.textContent = `${domain.code} · ${domain.name}`; const measure = document.createElement('strong'); measure.textContent = `${domain.coverage_percent}%`; const note = document.createElement('p'); note.textContent = domain.gaps?.length ? `待验证：${domain.gaps.join('、')}` : '当前目标映射要求已找到可验证证据。'; row.append(label, measure, note); domainSection.append(row); });
    const recommendationSection = document.createElement('section'); recommendationSection.className = 'team-recommendations';
    const recommendationTitle = document.createElement('h3'); recommendationTitle.textContent = '改进建议'; recommendationSection.append(recommendationTitle);
    (detail.recommendations || []).forEach((recommendation, index) => recommendationSection.append(teamDetailCard(`行动 ${index + 1}`, recommendation, index === 0 ? 'yellow' : 'blue')));
    const boundary = teamDetailCard('评价边界', detail.notice || '团队级过程观察只使用团队会议治理和交付效能数据，不构成 CMMI 过程域评级或认证结论。', 'yellow');
    content.replaceChildren(header, domainSection, recommendationSection, boundary);
  } catch (error) {
    document.querySelector('#team-assessment-meta').textContent = '团队过程观察暂不可用';
    content.replaceChildren(teamDetailCard('读取失败', error.message, 'red'));
  }
}

async function loadSnapshot() {
  const scope = { grain: state.grain, dimension: state.dimension, period: state.period };
  document.querySelector('#cmmi-status').textContent = '正在读取当前范围的最近评估快照…';
  const [response, targetResponse] = await Promise.all([
    fetch(`/api/meetings/cmmi-assessment?${cmmiScopeParams(scope)}`),
    fetch('/api/admin/cmmi-target'),
  ]);
  if (!response.ok || !targetResponse.ok) throw new Error('CMMI 评估快照或目标配置加载失败');
  if (scope.grain !== state.grain || scope.dimension !== state.dimension || scope.period !== state.period) return;
  const target = await targetResponse.json();
  const snapshot = (await response.json()).snapshot;
  const snapshotTarget = Number(snapshot?.source_metrics?.target_maturity_level);
  if (snapshot && snapshotTarget === Number(target.target_level)) { applyContextSummary(snapshot.source_metrics || {}); renderSnapshot(snapshot); return; }
  const preview = await fetch(`/api/meetings/cmmi-assessment/context?${cmmiScopeParams(scope)}`);
  if (!preview.ok) throw new Error('CMMI PA 证据预览加载失败');
  const source = (await preview.json()).context;
  applyContextSummary(source);
  document.querySelector('#cmmi-model').textContent = '未调用模型 · 实时 PA 证据预览';
  document.querySelector('#cmmi-created').textContent = snapshot ? `旧快照基于目标 L${snapshotTarget || '--'}` : '等待批量初筛快照';
  document.querySelector('#cmmi-coverage').textContent = `当前目标 L${target.target_level} · 实时要求预览`;
  document.querySelector('#cmmi-status').textContent = snapshot ? `Admin 目标已更新为 L${target.target_level}；当前展示新的 PA 要求预览。刷新当前时间粒度后会生成与该目标一致的全部周期快照。` : '当前展示 CMMI 3.0 Practice Area 证据预览；刷新当前时间粒度后可查看每个周期的 AI 专家快照。';
  renderGovernanceVisual(source, '尚未生成 AI 专家快照。此处先呈现当前范围的 CMMI 3.0 PA 证据映射、评价边界与待补证信号。');
}

async function load() {
  const response = await fetch(`/api/cmmi/periods?${new URLSearchParams({ grain: state.grain })}`);
  if (!response.ok) throw new Error('评估范围加载失败');
  state.payload = await response.json();
  const availablePeriods = new Set(state.payload.periods.map((item) => item.period_start));
  state.period = availablePeriods.has(state.period) ? state.period : state.payload.periods.at(-1)?.period_start || '';
  if (!state.period) throw new Error('当前时间粒度没有交付效能周期。');
  renderPeriods(); await Promise.all([loadSnapshot(), loadInputStatus()]);
  await restoreBatch();
}

async function restoreBatch() {
  const response = await fetch(`/api/meetings/cmmi-assessment/batches/latest?${cmmiScopeParams({ grain: state.grain, dimension: state.dimension })}`);
  if (!response.ok) return;
  const batch = (await response.json()).batch;
  if (!batch) return;
  const phase = batch.status === 'completed' ? 'completed' : batch.status === 'failed' ? 'failed' : batch.status === 'cancelled' ? 'cancelled' : batch.status === 'running' ? 'model_reasoning' : 'queued';
  renderJob({ phase, message: batch.message });
  if (!['queued', 'running'].includes(batch.status)) return;
  state.batchId = batch.batch_id;
  sessionStorage.setItem(jobStorageKey(), batch.batch_id);
  document.querySelector('#refresh-cmmi').disabled = true;
  document.querySelector('#refresh-cmmi').textContent = `${state.grain === 'month' ? '月度' : state.grain === 'quarter' ? '季度' : '年度'}初筛进行中…`;
  pollBatch(batch.batch_id);
}

async function loadInputStatus() {
  const response = await fetch('/api/cmmi/evidence/summary');
  if (!response.ok) throw new Error('证据覆盖范围加载失败');
  const evidence = (await response.json()).evidence || {};
  const communication = evidence.communication;
  const deliverable = evidence.deliverable;
  document.querySelector('#communication-input-status').textContent = communication ? `已导入 ${communication.rows} 条补充证据` : '使用会议治理台账；尚未上传补充证据';
  document.querySelector('#deliverable-input-status').textContent = deliverable ? `已导入 ${deliverable.rows} 条资产证据` : '尚未上传资产证据';
}

async function refresh() {
  const button = document.querySelector('#refresh-cmmi');
  const grainLabel = state.grain === 'month' ? '月度' : state.grain === 'quarter' ? '季度' : '年度';
  button.disabled = true; button.textContent = '正在建立全周期队列…';
  document.querySelector('#cmmi-status').textContent = `正在提交全部${grainLabel}周期的 CMMI 3.0 PA 初筛任务。完成后可直接切换任意${grainLabel}周期查看快照。`;
  try {
    const response = await fetch('/api/meetings/cmmi-assessment/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grain: state.grain, dimension: state.dimension, period: state.period, projects: state.projects, refresh_scope: 'grain' }) });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || 'CMMI 评估任务提交失败');
    state.batchId = payload.batch_id;
    sessionStorage.setItem(jobStorageKey(), payload.batch_id);
    renderJob({ phase: 'queued', message: payload.message });
    button.textContent = `${grainLabel}初筛进行中…`;
    pollBatch(payload.batch_id);
  } catch (error) {
    document.querySelector('#cmmi-status').textContent = error.message;
    button.disabled = false; button.textContent = '进入 PA 初筛队列';
  }
}

async function cancelBatch() {
  const batchId = state.batchId || sessionStorage.getItem(jobStorageKey());
  if (!batchId) return;
  const button = document.querySelector('#cancel-cmmi');
  button.disabled = true; button.textContent = '正在停止…';
  try {
    const response = await fetch(`/api/meetings/cmmi-assessment/batches/${batchId}/cancel`, { method: 'POST' });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '停止队列失败');
    renderJob({ phase: 'cancelled', message: payload.message });
    sessionStorage.removeItem(jobStorageKey()); state.batchId = ''; stopJobPolling();
    document.querySelector('#cmmi-status').textContent = payload.message;
  } catch (error) {
    document.querySelector('#cmmi-status').textContent = error.message;
  } finally {
    button.disabled = false; button.textContent = '停止队列';
  }
}

document.querySelectorAll('#grain-control button').forEach((button) => button.addEventListener('click', () => { document.querySelectorAll('#grain-control button').forEach((item) => item.classList.toggle('active', item === button)); state.grain = button.dataset.grain; state.period = ''; load().catch((error) => { document.querySelector('#cmmi-status').textContent = error.message; }); }));
document.querySelector('#refresh-cmmi').addEventListener('click', refresh);
document.querySelector('#cancel-cmmi').addEventListener('click', cancelBatch);
document.querySelector('#cmmi-scope-button').addEventListener('click', () => { renderScopeOptions(); document.querySelector('#cmmi-scope-dialog').showModal(); });
document.querySelector('#cmmi-project-search').addEventListener('input', renderScopeOptions);
document.querySelector('#cmmi-scope-clear').addEventListener('click', () => { state.projects = []; renderScopeOptions(); });
document.querySelector('#cmmi-scope-apply').addEventListener('click', () => { renderScopeButton(); document.querySelector('#cmmi-scope-dialog').close(); loadSnapshot().then(restoreBatch).catch((error) => { document.querySelector('#cmmi-status').textContent = error.message; }); });
Promise.all([loadScopeProjects(), load()]).catch((error) => { document.querySelector('#cmmi-status').textContent = error.message; });
