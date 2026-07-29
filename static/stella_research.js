(() => {
  const byId = (id) => document.getElementById(id);
  const messages = byId('research-messages');
  const question = byId('research-question');
  const state = { history: [], busy: false, conversationId: '', clientId: '', conversations: [], mode: '', biCharts: [], workspaceMode: 'qa', executionMode: 'algorithm', reportType: 'monthly_project_report', taskOptions: null, activeTaskId: '', taskPoll: null };
  const clientKey = 'stella-research-client-v1';
  const escape = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
  const normalizeModelText = (value) => {
    const sectionNames = ['结论','事实依据（含周期与范围）','解读与待验证假设','建议的下一步核查','数据边界','执行摘要','治理信号','下一步行动'];
    const sections = new RegExp(`\\*\\*(${sectionNames.map((item) => item.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})\\*\\*`, 'g');
    return String(value ?? '').replace(/\$?\\(?:rightarrow|to)\$?/g, '→').replace(/\\%/g, '%').replace(/\$([^$]+)\$/g, '$1')
      .replace(sections, '\n\n## $1\n').replace(/(^|[\s。；：])\s*\*\s+(?=\*\*)/gm, '$1\n- ').replace(/(^|[\s。；：])\s*\*\s+(?=[^*\s])/gm, '$1\n- ')
      .replace(/(^|\n)\s*\d+\.\s+/gm, '$1- ').replace(/([。；])\s*\d+\.\s+/g, '$1\n- ').replace(/\n{3,}/g, '\n\n').trim();
  };
  const renderModelHtml = (value) => {
    const lines = normalizeModelText(value).split(/\r?\n/); let html = ''; let list = false;
    const inline = (text) => escape(text).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
    lines.forEach((line) => {
      const heading = line.match(/^\s{0,3}#{1,4}\s+(.+)$/); const bullet = line.match(/^\s*[-*]\s+(.+)$/);
      if (heading) { if (list) { html += '</ul>'; list = false; } html += `<h4>${inline(heading[1])}</h4>`; return; }
      if (bullet) { if (!list) { html += '<ul>'; list = true; } html += `<li>${inline(bullet[1])}</li>`; return; }
      if (list) { html += '</ul>'; list = false; }
      if (line.trim()) html += `<p>${inline(line)}</p>`;
    });
    return (list ? html + '</ul>' : html) || '<p></p>';
  };
  const status = (value) => { byId('research-status').textContent = value; };
  const conversationStatus = (value) => { byId('conversation-status').textContent = value; };
  const requestUrl = (path) => `${path}${path.includes('?') ? '&' : '?'}client_id=${encodeURIComponent(state.clientId)}`;
  const makeClientId = () => {
    const existing = localStorage.getItem(clientKey);
    if (existing && /^[a-zA-Z0-9_-]{16,80}$/.test(existing)) return existing;
    const value = `workspace_${crypto?.randomUUID?.().replaceAll('-', '') || `${Date.now()}${Math.random().toString(16).slice(2)}`}`;
    localStorage.setItem(clientKey, value);
    return value;
  };
  const dateLabel = (value) => {
    const date = value ? new Date(value) : null;
    return date && !Number.isNaN(date.valueOf()) ? date.toLocaleDateString('zh-CN', { month:'numeric', day:'numeric' }) : '';
  };
  const suggestionPrompts = {
    trend: { prompt: '请展示当前组织吞吐量和缺陷率的趋势图解读，说明最近周期变化与需要验证的事项。', topics: ['delivery', 'quality'] },
    comparison: { prompt: '请横向比较当前周期各交付团队的吞吐量和缺陷率分布，指出高低表现与需要核验的差异。', topics: ['comparison', 'delivery', 'quality'] },
    glossary: { prompt: '请解释百人天吞吐量和百人天缺陷率的定义、计算方法、适用场景与数据边界。', topics: ['glossary'] },
    assessment: { prompt: '请对当前组织进行综合评估分析，结合交付效率、质量、团队横向分布和架构师综合排名给出可验证的观察。', topics: ['delivery', 'quality', 'comparison', 'sa_ranking', 'risk_actions'] },
    people: { prompt: '请查询当前周期的人员信息，包括人员归属、角色、账户覆盖和近期变动。若要查询某个人，请在问题中直接输入姓名。', topics: ['people'] },
  };
  const welcome = () => '<article class="welcome"><p class="section-kicker">STARTER QUESTIONS</p><h2>你可以这样问</h2><p>点击任意问题立即得到图表和解读；也可以直接输入姓名、团队、项目集或时间范围继续追问。</p><div class="research-modes" aria-label="建议提问"><button type="button" class="research-mode" data-prompt-key="trend"><span class="mode-index">01</span><strong>最近的吞吐量和缺陷率趋势有什么变化？</strong><small>按连续周期展示双指标趋势与需要核验的信号。</small></button><button type="button" class="research-mode" data-prompt-key="comparison"><span class="mode-index">02</span><strong>当前周期各交付团队的表现如何分布？</strong><small>比较吞吐量、缺陷率和完成故事点。</small></button><button type="button" class="research-mode" data-prompt-key="glossary"><span class="mode-index">03</span><strong>百人天吞吐量和缺陷率分别是什么意思？</strong><small>查看定义、计算公式、使用场景和数据边界。</small></button><button type="button" class="research-mode" data-prompt-key="assessment"><span class="mode-index">04</span><strong>请对当前组织做一次综合交付效能评估。</strong><small>结合趋势、团队分布、架构师和治理信号。</small></button><button type="button" class="research-mode" data-prompt-key="people"><span class="mode-index">05</span><strong>我想查询某位人员的团队归属和近期变动。</strong><small>可将问题中的“某位人员”替换为实际姓名。</small></button><button type="button" class="research-mode" data-prompt-key="data_import"><span class="mode-index">06</span><strong>导入新的项目需求或技术需求台账</strong><small>上传文件后，智能体追问缺失的项目、团队、时间与指标口径。</small></button></div></article>';
  const bindSuggestions = () => messages.querySelectorAll('[data-prompt-key]').forEach((button) => button.addEventListener('click', () => { if (button.dataset.promptKey === 'data_import') { openImportDialog(); return; } const suggestion = suggestionPrompts[button.dataset.promptKey]; if (!suggestion) return; state.mode = button.dataset.promptKey; question.value = suggestion.prompt; submit(); }));
  const addMessage = (role, content, streaming = false) => {
    const article = document.createElement('article');
    article.className = `message ${role}${streaming ? ' streaming' : ''}`;
    article.innerHTML = `${role === 'assistant' ? '<p class="message-meta">星图智研</p>' : ''}<div class="message-body">${role === 'assistant' ? renderModelHtml(content) : `<p>${escape(content)}</p>`}</div>`;
    messages.append(article); messages.scrollTop = messages.scrollHeight;
    return article;
  };
  const addReasoning = (article) => {
    const box = document.createElement('details'); box.className = 'reasoning-trace'; box.open = true;
    box.innerHTML = '<summary>分析过程</summary><ol><li data-phase="intent">识别问题涉及的数据域</li><li data-phase="fact_collection">采集并校验受控事实</li><li data-phase="benchmark">建立周期与范围基准</li><li data-phase="model_synthesis">综合事实并生成解读</li></ol><p class="reasoning-status">正在准备分析…</p>';
    article.insertBefore(box, article.querySelector('.message-body')); return box;
  };
  const updateReasoning = (box, phase, nextState, message) => {
    if (!box) return; const item = box.querySelector(`[data-phase="${phase}"]`);
    if (item) item.dataset.state = nextState;
    const phases = ['intent','fact_collection','benchmark','model_synthesis']; const index = phases.indexOf(phase);
    if (nextState === 'completed' && index >= 0) phases.slice(0, index).forEach((id) => { const prior = box.querySelector(`[data-phase="${id}"]`); if (prior && !prior.dataset.state) prior.dataset.state = 'completed'; });
    box.querySelector('.reasoning-status').textContent = message || '';
    if (phase === 'model_synthesis' && nextState === 'completed') box.open = false;
  };
  const addEvidence = (article, data) => {
    const actions = document.createElement('div'); actions.className = 'message-actions';
    const trace = document.createElement('details'); trace.className = 'fact-trace';
    trace.innerHTML = `<summary>查看事实范围与来源</summary><p>${escape((data.labels || []).join('、') || '受控事实路由')} · ${escape(data.scope?.period_label || '当前可用周期')}</p>`;
    const save = document.createElement('button'); save.type = 'button'; save.className = 'save-knowledge'; save.textContent = '加入知识源';
    save.addEventListener('click', async () => {
      save.disabled = true; save.textContent = '存档中';
      try {
        const response = await fetch('/api/stella-research/save', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ question:data.question, analysis:data.analysis, request_id:data.requestId, scope:{}, topics:[] }) });
        const result = await response.json(); if (!response.ok) throw new Error(result.error || '存档失败'); save.textContent = '已加入知识源';
      } catch (error) { save.disabled = false; save.textContent = '重试加入知识源'; status(error.message); }
    });
    actions.append(trace, save); article.append(actions);
  };
  const chartTokens = () => window.getChartThemeTokens?.() || { text:'#18323a', muted:'#61757b', line:'#dce5e5', surface:'#fff', cyan:'#087e8b', coral:'#b32f57', chartGrid:'#e1e9e9' };
  const numeric = (value) => Number.isFinite(Number(value)) ? Number(value) : 0;
  const addBiChart = (article, title, option, summary) => {
    if (!window.echarts) return;
    const figure = document.createElement('figure'); figure.className = 'chat-bi-chart';
    figure.innerHTML = `<figcaption><strong>${escape(title)}</strong><span>${escape(summary)}</span></figcaption><div class="chat-bi-canvas" role="img" aria-label="${escape(title)}"></div>`;
    article.append(figure);
    let chart;
    try {
      chart = window.echarts.init(figure.querySelector('.chat-bi-canvas'));
      chart.setOption(option, { notMerge:true }); state.biCharts.push(chart);
    } catch (error) {
      // A visual is supplementary evidence. One malformed optional chart must
      // never discard the text answer, its facts, or any following charts.
      chart?.dispose();
      figure.remove(); console.warn(`ChatBI chart skipped: ${title}`, error);
    }
  };
  const renderBiCharts = (article, facts) => {
    if (!Array.isArray(facts) || !facts.length || !window.echarts) return;
    const t = chartTokens(); const base = { textStyle:{fontFamily:'inherit'}, animationDuration:220, tooltip:{backgroundColor:t.surface,borderColor:t.line,textStyle:{color:t.text}}, grid:{left:48,right:36,top:42,bottom:36,containLabel:true} };
    const delivery = facts.find((fact) => Array.isArray(fact.periods) && fact.periods.length);
    const comparison = facts.find((fact) => Array.isArray(fact.teams));
    const people = facts.find((fact) => fact.source === '人员与账户月度快照');
    const architects = facts.find((fact) => Array.isArray(fact.architects));
    const glossary = facts.find((fact) => fact.source === '指标小百科');
    if (delivery) {
      const rows = delivery.periods; addBiChart(article, '交付与质量趋势', { ...base, color:[t.cyan,t.coral], legend:{top:4,textStyle:{color:t.muted},data:['百人天吞吐量','百人天缺陷率']}, xAxis:{type:'category',data:rows.map((r)=>r.period_label),axisLabel:{color:t.muted},axisLine:{lineStyle:{color:t.line}}}, yAxis:[{type:'value',name:'吞吐量',axisLabel:{color:t.muted},splitLine:{lineStyle:{color:t.chartGrid}}},{type:'value',name:'缺陷率',axisLabel:{color:t.muted},splitLine:{show:false}}], series:[{name:'百人天吞吐量',type:'line',smooth:true,symbolSize:7,data:rows.map((r)=>numeric(r.throughput)),lineStyle:{width:3}},{name:'百人天缺陷率',type:'line',yAxisIndex:1,smooth:true,symbol:'diamond',symbolSize:7,data:rows.map((r)=>numeric(r.defect_rate)),lineStyle:{width:2,type:'dashed'}}] }, `按 ${delivery.scope?.grain || '当前'} 时间粒度聚合`);
    }
    if (comparison?.teams?.length) {
      const rows = [...comparison.teams].sort((a, b) => numeric(a.throughput) - numeric(b.throughput));
      addBiChart(article, '团队横向分布', { ...base, color:[t.cyan,t.coral], legend:{top:4,textStyle:{color:t.muted},data:['百人天吞吐量','百人天缺陷率']}, grid:{left:150,right:76,top:42,bottom:30,containLabel:true}, xAxis:[{type:'value',name:'吞吐量',nameTextStyle:{color:t.muted},axisLabel:{color:t.muted},splitLine:{lineStyle:{color:t.chartGrid}}},{type:'value',name:'缺陷率',position:'top',nameTextStyle:{color:t.muted},axisLabel:{color:t.muted},splitLine:{show:false}}], yAxis:{type:'category',data:rows.map((r)=>r.team),axisLabel:{color:t.text,width:130,overflow:'truncate'},axisLine:{show:false},axisTick:{show:false}}, series:[{name:'百人天吞吐量',type:'bar',barMaxWidth:16,data:rows.map((r)=>numeric(r.throughput)),itemStyle:{color:t.cyan}},{name:'百人天缺陷率',type:'bar',xAxisIndex:1,barMaxWidth:16,data:rows.map((r)=>numeric(r.defect_rate)),itemStyle:{color:t.coral}}], tooltip:{...base.tooltip,formatter:(params)=>{const row=rows[params?.[0]?.dataIndex];return row ? `${row.team}<br>吞吐量：${numeric(row.throughput).toFixed(2)}<br>缺陷率：${numeric(row.defect_rate).toFixed(2)}<br>故事点：${numeric(row.story_points).toFixed(2)}` : '暂无可用团队数据';}} }, `${comparison.period || '当前周期'} · 按吞吐量排序`);
    }
    if (people) {
      const summary = people.summary || {}; addBiChart(article, '人员与变动快照', { ...base, color:[t.cyan,'#d6a23a',t.coral], xAxis:{type:'category',data:['在岗','流入','流出'],axisLabel:{color:t.muted},axisLine:{lineStyle:{color:t.line}}}, yAxis:{type:'value',axisLabel:{color:t.muted},splitLine:{lineStyle:{color:t.chartGrid}}}, series:[{type:'bar',barMaxWidth:48,data:[numeric(summary.active_people),numeric(summary.inflow),numeric(summary.outflow)],label:{show:true,position:'top',color:t.text},itemStyle:{color:(p)=>[t.cyan,'#d6a23a',t.coral][p.dataIndex]}}] }, `${people.period || '当前周期'} 人员月度快照`);
    }
    if (!comparison?.teams?.length && architects?.architects?.length) {
      const rows = architects.architects.slice(0,10).reverse(); addBiChart(article, '架构师综合效率排名', { ...base, xAxis:{type:'value',axisLabel:{color:t.muted},splitLine:{lineStyle:{color:t.chartGrid}}}, yAxis:{type:'category',data:rows.map((r)=>r.architect),axisLabel:{color:t.text,width:110,overflow:'truncate'},axisLine:{show:false},axisTick:{show:false}}, series:[{type:'bar',data:rows.map((r)=>numeric(r.score)),itemStyle:{color:t.cyan},label:{show:true,position:'right',color:t.text}}] }, `${architects.period || '当前周期'} 前十名`);
    }
    if (glossary?.definitions?.length) {
      const entries = glossary.definitions; const nodes = entries.flatMap((item, index)=>[{id:`metric-${index}`,name:item.name,x:20,y:55+index*115,symbolSize:54,itemStyle:{color:index ? '#d6a23a' : t.cyan}},{id:`basis-${index}`,name:`完成口径 ${index+1}`,x:245,y:55+index*115,symbolSize:42,itemStyle:{color:t.muted}}]);
      const links = entries.map((item,index)=>({source:`metric-${index}`,target:`basis-${index}`,label:{show:true,formatter:'小百科公式'}}));
      addBiChart(article, '指标小百科口径关系', { ...base, tooltip:{...base.tooltip,formatter:(p)=>p.dataType === 'node' ? p.name : p.data.label?.formatter}, series:[{type:'graph',layout:'none',roam:true,label:{show:true,color:t.text,fontSize:10},lineStyle:{color:t.line,width:2},edgeSymbol:['none','arrow'],data:nodes,links}] }, '定义与计算方法来自受管指标小百科');
      entries.forEach((item) => { if (!item.trend?.length) return; addBiChart(article, `${item.name} · 组织月度基线`, { ...base, color:[item.id === 'defect_rate' ? t.coral : t.cyan], xAxis:{type:'category',data:item.trend.map((row)=>row.period_label),axisLabel:{color:t.muted,hideOverlap:true},axisLine:{lineStyle:{color:t.line}}}, yAxis:{type:'value',axisLabel:{color:t.muted},splitLine:{lineStyle:{color:t.chartGrid}}}, series:[{name:item.name,type:'line',smooth:true,showSymbol:false,data:item.trend.map((row)=>numeric(row.value)),lineStyle:{width:2.5},areaStyle:{opacity:.12}}] }, `${item.standard} · ${item.source}`); });
    }
  };
  const renderList = () => {
    const list = byId('conversation-list'); list.replaceChildren();
    if (!state.conversations.length) { list.innerHTML = '<p class="conversation-empty">还没有历史问答。</p>'; return; }
    state.conversations.forEach((conversation) => {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'conversation-item';
      if (conversation.conversation_id === state.conversationId) button.classList.add('active');
      button.innerHTML = `<strong>${escape(conversation.title || '新对话')}</strong><span>${escape(conversation.preview || '等待你的第一个问题')}</span><time>${escape(dateLabel(conversation.updated_at))}</time>`;
      button.addEventListener('click', () => loadConversation(conversation.conversation_id)); list.append(button);
    });
  };
  async function refreshConversations() {
    conversationStatus('正在读取历史问答…');
    try {
      const response = await fetch(requestUrl('/api/stella-research/conversations')); const result = await response.json();
      if (!response.ok) throw new Error(result.error || '无法读取历史问答');
      state.conversations = result.conversations || []; renderList(); conversationStatus('');
      if (!state.conversationId && state.conversations[0]) loadConversation(state.conversations[0].conversation_id);
    } catch (error) { conversationStatus(error.message); }
  }
  function renderMessages(items) {
    messages.replaceChildren();
    if (!items.length) { messages.innerHTML = welcome(); bindSuggestions(); return; }
    items.forEach((item) => {
      const article = addMessage(item.role, item.content);
      if (item.role === 'assistant') {
        let metadata = {}; try { metadata = typeof item.metadata === 'string' ? JSON.parse(item.metadata) : (item.metadata || {}); } catch (_) {}
        const previous = items.slice(0, items.indexOf(item)).reverse().find((entry) => entry.role === 'user');
        renderBiCharts(article, metadata.facts || []); addEvidence(article, { question:previous?.content || '星图智研研究', analysis:item.content, requestId:metadata.request_id || '', labels:metadata.labels || [], scope:metadata.scope || {} });
      }
    });
  }
  async function loadConversation(conversationId) {
    if (state.busy || conversationId === state.conversationId) return;
    conversationStatus('正在加载会话…');
    try {
      const response = await fetch(requestUrl(`/api/stella-research/conversations/${encodeURIComponent(conversationId)}`)); const result = await response.json();
      if (!response.ok) throw new Error(result.error || '无法加载会话');
      const conversation = result.conversation; state.conversationId = conversation.conversation_id; state.history = conversation.messages || [];
      byId('research-title').textContent = conversation.title || '直接提问，持续追问'; renderMessages(state.history); renderList(); conversationStatus('');
    } catch (error) { conversationStatus(error.message); }
  }
  async function newConversation() {
    if (state.busy) return;
    conversationStatus('正在新建对话…');
    try {
      const response = await fetch('/api/stella-research/conversations', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ client_id:state.clientId }) }); const result = await response.json();
      if (!response.ok) throw new Error(result.error || '无法新建对话');
      state.conversationId = result.conversation.conversation_id; state.history = []; byId('research-title').textContent = '直接提问，持续追问'; renderMessages([]); await refreshConversations(); conversationStatus(''); question.focus();
    } catch (error) { conversationStatus(error.message); }
  }
  async function ensureConversation() { if (!state.conversationId) await newConversation(); return state.conversationId; }
  async function submit(event) {
    event?.preventDefault(); const text = question.value.trim(); if (!text || state.busy) return;
    try { await ensureConversation(); } catch (_) { return; }
    state.busy = true; byId('research-submit').disabled = true;
    if (messages.querySelector('.welcome')) messages.replaceChildren();
    addMessage('user', text); question.value = '';
    const output = addMessage('assistant', '正在整理受控事实…', true); const body = output.querySelector('.message-body'); const reasoning = addReasoning(output);
    state.history.push({ role:'user', content:text }); let answer = ''; let complete = {};
    try {
      const selected = suggestionPrompts[state.mode];
      const response = await fetch('/api/stella-research/query/stream', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ question:text, conversation_id:state.conversationId, client_id:state.clientId, topics:selected?.topics || [], execution_mode:state.executionMode }) });
      if (!response.ok) { const result = await response.json(); throw new Error(result.error || '研究请求失败'); }
      const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = ''; status('正在分析…');
      while (true) {
        const { value, done } = await reader.read(); if (done) break; buffer += decoder.decode(value, {stream:true});
        const blocks = buffer.split('\n\n'); buffer = blocks.pop();
        blocks.forEach((block) => {
          const eventName = (block.match(/^event: (.+)$/m) || [])[1]; const raw = (block.match(/^data: (.+)$/m) || [])[1]; if (!eventName || !raw) return;
          const data = JSON.parse(raw);
          if (eventName === 'routed') { updateReasoning(reasoning, 'intent', 'completed', `已识别：${data.labels.join('、')}`); status(`已接入 ${data.labels.join('、')} 数据`); }
          if (eventName === 'progress') updateReasoning(reasoning, data.phase, data.status, data.message);
          if (eventName === 'meta') {
            const algorithmic = data.provider === 'algorithmic' || data.status === 'fallback';
            updateReasoning(reasoning, 'model_synthesis', algorithmic ? 'completed' : 'active', algorithmic ? '正在用受控规则与事实整理结果。' : '模型正在基于事实流式生成解读。');
          }
          if (eventName === 'delta') { updateReasoning(reasoning, 'model_synthesis', 'active', '正在输出可验证的分析结论。'); answer += data.text; body.innerHTML = renderModelHtml(answer); }
          if (eventName === 'complete') { complete = data; answer = data.analysis || answer; body.innerHTML = renderModelHtml(answer); }
        });
      }
      if (!answer) throw new Error('模型没有返回可展示内容');
      output.classList.remove('streaming'); const assistant = { role:'assistant', content:answer, question:text, requestId:complete.request_id || '', labels:complete.labels || [], scope:complete.scope || {}, facts:complete.facts || [] };
      state.history.push(assistant); renderBiCharts(output, assistant.facts); addEvidence(output, { ...assistant, analysis:answer }); status(complete.status === 'fallback' ? (complete.warning || '已显示事实提示') : ''); await refreshConversations();
    } catch (error) { output.classList.remove('streaming'); body.textContent = `研究未完成：${error.message}`; status('请稍后重试。'); await refreshConversations(); }
    finally { state.busy = false; state.mode = ''; byId('research-submit').disabled = false; question.focus(); }
  }
  function taskScope() {
    const kind = byId('task-scope-kind').value;
    const scope = { grain:byId('task-grain').value, period:byId('task-period').value };
    const value = byId('task-scope-value').value;
    if (kind === 'team') scope.team = value;
    if (kind === 'project') scope.project = value;
    return scope;
  }
  function taskPhase(task) {
    const phase = task.phase || 'queued';
    const order = ['queued','fact_collection','evidence_summary','generation','completed'];
    const actual = phase === 'failed' ? 'generation' : phase;
    byId('task-progress-value').style.width = `${Math.max(0, Math.min(100, Number(task.progress || 0)))}%`;
    byId('task-progress-label').textContent = task.status === 'completed' ? '报告已完成并保存快照' : task.status === 'completed_with_fallback' ? '模型未返回，已按规则化正式编制完成报告' : task.status === 'failed' ? `任务失败：${task.error_message || '请重试'}` : `${({queued:'任务已排队',fact_collection:'正在收集受控事实',evidence_summary:'正在汇总证据',generation:'正在生成报告'})[phase] || '正在执行'} · ${task.progress || 0}%`;
    byId('task-phases').querySelectorAll('li').forEach((item) => { const index = order.indexOf(item.dataset.taskPhase); item.dataset.state = task.status === 'failed' && item.dataset.taskPhase === 'generation' ? 'error' : index <= order.indexOf(actual) ? (item.dataset.taskPhase === actual && task.status !== 'completed' ? 'active' : 'completed') : ''; });
  }
  function reportResult(task) {
    const result = byId('task-result');
    if (!task.report_content) { result.innerHTML = `<p class="task-empty">${escape(task.status === 'failed' ? (task.error_message || '任务未完成') : '报告正在生成中。可以离开本页，返回后继续查看。')}</p>`; return; }
    const scope = task.scope || {}; const source = task.source_summary || {};
    const headings = ['执行摘要','年度交付质量与趋势','交付与质量','项目状态与关键风险','风险、行动和复盘闭环','协作与过程治理','沟通、产出物与过程观察','组织能力与 SA/团队观察','运行与发布影响','AI 治理与 Token 产出观察','下一年度治理重点','下月治理行动','数据边界'];
    const expression = new RegExp(`(${headings.map((item) => item.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})：`, 'g'); const text = String(task.report_content).replace(/\r?\n/g, ' ').trim(); const matches = [...text.matchAll(expression)];
    const sections = matches.length ? matches.map((match, index) => `<section class="report-section"><h4>${escape(match[1])}</h4><p>${escape(text.slice(match.index + match[0].length, index + 1 < matches.length ? matches[index + 1].index : text.length).trim())}</p></section>`).join('') : `<section class="report-section"><h4>报告正文</h4><p>${escape(text)}</p></section>`;
    const reportNo = `STELLA-${String(task.task_id || '').replace('stella_task_', '').slice(0, 10).toUpperCase()}`;
    const requestedMode = task.execution_mode === 'llm' ? '模型专家增强编制' : '规则化正式编制'; const actualMode = source.actual_mode === 'llm' ? '模型专家增强编制' : '规则化正式编制'; const fallback = task.execution_mode === 'llm' && source.actual_mode && source.actual_mode !== 'llm';
    const savedMetrics = source.report_snapshot?.metrics || {}; const inferredMetrics = [['吞吐量', /吞吐量(?:为|从)?\s*([\d.]+)/], ['缺陷率', /缺陷率(?:为|由)?\s*([\d.]+)/], ['完成故事点', /(?:Story Points|完成故事点)\s*(?:为)?\s*([\d.]+)/i], ['会议数量', /会议\s*(?:数量)?\s*(?:为|共记录)?\s*([\d.]+)\s*场/]]; inferredMetrics.forEach(([label, expression]) => { if (savedMetrics[label] === undefined) { const matched = text.match(expression); if (matched) savedMetrics[label] = matched[1]; } }); const metrics = Object.entries(savedMetrics).filter(([, value]) => value !== null && value !== undefined && value !== ''); const metricCards = metrics.map(([label, value]) => `<div class="report-metric"><span>${escape(label)}</span><strong>${escape(Number.isFinite(Number(value)) ? Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2}) : value)}</strong><small>${escape(scope.period_label || scope.period || '当前范围')}</small></div>`).join('');
    result.innerHTML = `<article class="report-output"><header class="report-cover"><div><p class="section-kicker">PMO GOVERNANCE REPORT</p><h3>${escape(task.title)}</h3><p class="report-subtitle">基于统一事实、组织知识与受控分析流程编制</p></div><dl><div><dt>报告编号</dt><dd>${escape(reportNo)}</dd></div><div><dt>编制周期</dt><dd>${escape(scope.period_label || scope.period || '当前范围')}</dd></div><div><dt>请求方式</dt><dd>${escape(requestedMode)}</dd></div><div><dt>实际方式</dt><dd>${escape(actualMode)}</dd></div></dl></header><div class="report-toolbar"><span>结构化治理报告</span><button type="button" class="report-export" data-report-export="${escape(task.task_id)}">导出 PDF</button></div>${fallback ? `<p class="report-warning">模型专家编制未获得最终响应，当前报告已明确按规则化正式编制完成。${escape(source.warning || '')}</p>` : ''}${metricCards ? `<section class="report-metrics" aria-label="核心指标摘要">${metricCards}</section>` : ''}<div class="report-evidence"><strong>受控事实来源</strong><span>${escape((source.routes || []).join('、') || '受控事实')} · ${escape(String(source.fact_count ?? 0))} 个事实适配器</span></div><div class="report-content">${sections}</div><section class="report-appendix"><h4>证据与使用边界</h4><p>本报告用于项目治理决策与管理复核。任何风险、根因或行动均须回溯至来源记录完成确认；过程观察不构成个人绩效或正式 CMMI 定级。</p></section><footer class="report-footer">Stella PMO Governance Report · ${escape(reportNo)}</footer></article>`;
    result.querySelector('[data-report-export]')?.addEventListener('click', () => exportReportPdf(result.querySelector('.report-output'), task.title, reportNo));
  }
  function exportReportPdf(report, title, reportNo) {
    if (!report) return; const printWindow = window.open('', '_blank'); if (!printWindow) { status('浏览器阻止了导出窗口，请允许弹窗后重试。'); return; }
    const style = `<style>@page{size:A4;margin:14mm}*{box-sizing:border-box}body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;color:#172126;font-size:10.5pt;line-height:1.65}.report-toolbar,.report-export{display:none!important}.report-cover{display:flex;justify-content:space-between;gap:20px;padding:0 0 14px;border-bottom:2px solid #087e8b}.section-kicker{margin:0 0 4px;color:#087e8b;font:700 8pt monospace}.report-cover h3{margin:0;font-size:21pt}.report-subtitle{margin:5px 0 0;color:#52666c}.report-cover dl{display:grid;grid-template-columns:repeat(2,1fr);gap:7px 16px;margin:0}.report-cover dt{color:#52666c;font-size:8pt}.report-cover dd{margin:0;font-weight:600;font-size:8.5pt}.report-metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:14px 0}.report-metric{padding:9px;border:1px solid #d8e2e3}.report-metric span,.report-metric small{display:block;color:#52666c;font-size:8pt}.report-metric strong{display:block;margin:3px 0;font-size:16pt}.report-evidence,.report-warning{padding:9px 0;border-top:1px solid #d8e2e3;border-bottom:1px solid #d8e2e3;font-size:8.5pt}.report-evidence span{color:#52666c}.report-content{margin-top:4px}.report-section{display:grid;grid-template-columns:150px 1fr;gap:18px;padding:13px 0;border-bottom:1px solid #d8e2e3;break-inside:avoid}.report-section h4,.report-appendix h4{margin:0;color:#087e8b;font-size:10.5pt}.report-section p,.report-appendix p{margin:0}.report-appendix{margin-top:16px;padding:12px;background:#f3f7f7;break-inside:avoid}.report-footer{margin-top:14px;color:#52666c;font-size:8pt;text-align:right}@media print{body{print-color-adjust:exact;-webkit-print-color-adjust:exact}}</style>`; printWindow.document.write(`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>${escape(title)} ${escape(reportNo)}</title>${style}</head><body>${report.outerHTML}<script>window.onload=()=>{window.print();};<\/script></body></html>`); printWindow.document.close(); }
  async function fetchTask(taskId) {
    const response = await fetch(requestUrl(`/api/stella-research/tasks/${encodeURIComponent(taskId)}`)); const data = await response.json();
    if (!response.ok) throw new Error(data.error || '无法读取任务状态'); return data.task;
  }
  async function refreshTasks() {
    try { const response = await fetch(requestUrl('/api/stella-research/tasks')); const data = await response.json(); if (!response.ok) throw new Error(data.error || '无法读取任务'); const task = state.activeTaskId ? (data.tasks || []).find((item) => item.task_id === state.activeTaskId) : (data.tasks || [])[0]; if (task) { state.activeTaskId = task.task_id; taskPhase(task); reportResult(task); if (['queued','running'].includes(task.status)) startTaskPolling(); else stopTaskPolling(); } } catch (error) { byId('task-progress-label').textContent = error.message; }
  }
  function stopTaskPolling() { if (state.taskPoll) { window.clearInterval(state.taskPoll); state.taskPoll = null; } }
  function startTaskPolling() { if (state.taskPoll) return; state.taskPoll = window.setInterval(refreshTasks, 2000); }
  function fillTaskPeriods() {
    const options = state.taskOptions; if (!options) return; const grain = byId('task-grain').value; const rows = options.periods_by_grain?.[grain] || []; const select = byId('task-period'); select.innerHTML = rows.map((row) => `<option value="${escape(row.period_start)}">${escape(row.period_label)}</option>`).join(''); if (rows.length) select.value = rows[rows.length - 1].period_start;
  }
  function fillTaskScopeValues() {
    const kind = byId('task-scope-kind').value; const wrap = byId('task-scope-value-wrap'); const select = byId('task-scope-value'); const values = kind === 'team' ? state.taskOptions?.teams || [] : kind === 'project' ? state.taskOptions?.projects || [] : []; wrap.hidden = kind === 'organization'; select.innerHTML = values.map((value) => `<option value="${escape(value)}">${escape(value)}</option>`).join('');
  }
  async function loadTaskOptions() { try { const response = await fetch('/api/stella-research/options'); const data = await response.json(); if (!response.ok) throw new Error(data.error || '无法读取范围选项'); state.taskOptions = data; fillTaskPeriods(); fillTaskScopeValues(); } catch (error) { byId('task-progress-label').textContent = error.message; } }
  function setWorkspace(mode) {
    state.workspaceMode = mode; const qa = mode === 'qa'; const task = mode === 'task'; const importing = mode === 'import'; const scheduling = mode === 'schedule'; const activeConversation = state.conversations.find((item) => item.conversation_id === state.conversationId); byId('task-workspace').hidden = !task; byId('schedule-workspace').hidden = !scheduling; byId('import-workspace').hidden = !importing; byId('research-messages').hidden = !qa; byId('research-form').hidden = !qa; byId('research-import-form').hidden = !importing; byId('workspace-kicker').textContent = task ? 'GOVERNANCE REPORT TASKS' : importing ? 'CONVERSATIONAL DATA IMPORT' : scheduling ? 'SCHEDULED PMO AUTOMATION' : 'CONVERSATIONAL RESEARCH'; byId('research-title').textContent = task ? '生成可审计的治理报告' : importing ? '数据清洗与导入' : scheduling ? '把治理提示词变成可执行计划' : (activeConversation?.title || '直接提问，持续追问'); document.querySelectorAll('[data-workspace-mode]').forEach((button) => { const active = button.dataset.workspaceMode === mode; button.classList.toggle('active', active); button.setAttribute('aria-selected', String(active)); }); if (task) { loadTaskOptions(); refreshTasks(); } else stopTaskPolling(); }
  function setExecution(mode) { state.executionMode = mode; document.querySelectorAll('[data-execution-mode]').forEach((button) => button.classList.toggle('active', button.dataset.executionMode === mode)); byId('task-mode-label').textContent = mode === 'llm' ? '模型专家增强编制' : '规则化正式编制'; byId('task-model-note').textContent = mode === 'llm' ? '采用当前管理后台的默认模型，任务完成后保留受控事实与报告快照' : '不调用大模型，按固定章节、受控事实与规则生成正式报告'; }
  async function submitTask(event) {
    event.preventDefault(); if (state.busy) return; state.busy = true; byId('task-submit').disabled = true; byId('task-submit').textContent = '已提交';
    try { const response = await fetch('/api/stella-research/tasks', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ client_id:state.clientId, report_type:state.reportType, execution_mode:state.executionMode, scope:taskScope() }) }); const data = await response.json(); if (!response.ok) throw new Error(data.error || '无法创建报告任务'); state.activeTaskId = data.task_id; taskPhase(data); reportResult({status:'queued'}); startTaskPolling(); } catch (error) { byId('task-progress-label').textContent = error.message; } finally { state.busy = false; byId('task-submit').disabled = false; byId('task-submit').textContent = '编制正式报告'; }
  }
  const importFields = [['period_column','周期/日期列'], ['team_column','交付团队列'], ['project_column','项目集列']];
  let importState = null;
  let importTraceBox = null;
  const importStatus = (value, stateName = '') => { const node = byId('research-import-status'); node.textContent = value; node.dataset.state = stateName; };
  const importOptions = (columns, selected) => `<option value="">不映射</option>${columns.map((column) => `<option value="${escape(column)}" ${column === selected ? 'selected' : ''}>${escape(column)}</option>`).join('')}`;
  const importDatalist = (id, values) => `<datalist id="${id}">${(values || []).map((value) => `<option value="${escape(value)}"></option>`).join('')}</datalist>`;
  const importChoiceInput = (id, value, listId, values, placeholder) => `<input id="${id}" list="${listId}" value="${escape(value || '')}" placeholder="${escape(placeholder)}">${importDatalist(listId, values)}`;
  const filterOperators = [['equals','等于'],['not_equals','不等于'],['contains','包含'],['not_contains','不包含'],['in','属于任一值'],['not_empty','非空'],['empty','为空']];
  const standardStatuses = [['not_started','待开始'],['in_progress','进行中'],['completed','已完成'],['closed','已关闭'],['cancelled','已取消']];
  const metricFilterRow = (filter, columns) => `<div class="metric-filter-row" data-import-filter><select data-field="column">${importOptions(columns, filter.column)}</select><select data-field="operator">${filterOperators.map(([value,label]) => `<option value="${value}" ${filter.operator === value ? 'selected' : ''}>${label}</option>`).join('')}</select><input data-field="value" value="${escape(filter.value || '')}" placeholder="条件值；多个值用逗号分隔"><button type="button" class="metric-filter-remove" aria-label="移除条件" title="移除条件">x</button></div>`;
  const metricName = (item, metricOptions) => item.metric_name || metricOptions.find((option) => option.key === item.metric_key)?.name || '自定义导入指标';
  const metricNameDatalist = (metricOptions) => `<datalist id="research-import-metric-options">${metricOptions.map((item) => `<option value="${escape(item.name)}"></option>`).join('')}</datalist>`;
  const metricMappingRow = (item, index, columns, metricOptions) => `<section class="metric-mapping-row" data-import-metric><p class="metric-mapping-index">字段映射 ${index + 1}</p><div class="metric-mapping-fields"><label>导入指标<input data-field="metric_name" list="research-import-metric-options" value="${escape(metricName(item, metricOptions))}" placeholder="例如：计划需求投入工时"></label><label>取值字段<select data-field="value_column">${importOptions(columns, item.value_column)}</select></label><label>汇总方式<select data-field="aggregation">${[['sum','求和'],['average','平均值'],['count','计数'],['min','最小值'],['max','最大值'],['latest','最新值']].map(([value,label]) => `<option value="${value}" ${item.aggregation === value ? 'selected' : ''}>${label}</option>`).join('')}</select></label><button type="button" class="metric-mapping-remove" aria-label="移除此字段映射" title="移除此字段映射">x</button></div><div class="metric-filter-plan"><div><strong>仅在以下条件全部满足时导入此字段</strong><small>未添加条件时，该字段的所有有效记录都会参与导入。</small></div><div class="metric-filter-list">${(item.filters || []).map((filter) => metricFilterRow(filter, columns)).join('')}</div><button type="button" class="metric-filter-add" aria-label="添加条件" title="添加条件">+</button></div></section>`;
  function openImportDialog() { if (state.busy) return; setWorkspace('import'); byId('research-import-instructions').focus(); }
  function addImportMessage(role, content) { const article = document.createElement('article'); article.className = `import-message ${role}`; article.innerHTML = `${role === 'assistant' ? '<p class="message-meta">星图智研 · 数据智能体</p>' : ''}<div class="message-body"><p>${escape(content)}</p></div>`; byId('research-import-thread').append(article); article.scrollIntoView({block:'nearest'}); return article; }
  function updateImportFileLabel() { const file = byId('research-import-file').files[0]; byId('research-import-file-label').textContent = file ? `已选择：${file.name}` : '拖拽 Excel 或 CSV 到这里'; }
  function renderImportTrace(trace, active = '') { if (!importTraceBox) { importTraceBox = document.createElement('article'); importTraceBox.className = 'import-trace'; byId('research-import-thread').append(importTraceBox); } importTraceBox.innerHTML = `<p class="message-meta">星图智研 · 解析依据</p><ol>${trace.map((item) => `<li data-state="${active === item.id ? 'active' : item.state || 'completed'}"><strong>${escape(item.title)}</strong><small>${escape(item.detail)}</small></li>`).join('')}</ol>`; importTraceBox.scrollIntoView({block:'nearest'}); }
  function importMapping() {
    const mapping = {};
    const savedMapping = importState?.mapping || {};
    importFields.forEach(([field]) => { const control = byId(`research-import-${field}`); mapping[field] = control ? control.value : (savedMapping[field] || ''); });
    mapping.time_grain = byId('research-import-time-grain').value;
    mapping.dimension_type = byId('research-import-dimension-type').value;
    const statusColumn = byId('research-import-status_column');
    const statusConstant = byId('research-import-status-constant');
    mapping.status_column = statusColumn ? statusColumn.value : (savedMapping.status_column || '');
    mapping.status_constant = statusConstant ? statusConstant.value : (savedMapping.status_constant || '');
    mapping.status_mappings = [...document.querySelectorAll('[data-import-status]')].map((row) => ({source_value:row.dataset.importStatus, normalized_status:row.querySelector('select').value})).filter((item) => item.source_value && item.normalized_status);
    ['project_constant','team_constant'].forEach((field) => {
      const answer = byId(`research-import-answer-${field}`); mapping[field] = answer ? answer.value.trim() : (savedMapping[field] || '');
    });
    const periodInput = byId('research-import-period-constant');
    mapping.period_constant = periodInput ? periodInput.value : (savedMapping.period_constant || '');
    const metrics = [...document.querySelectorAll('[data-import-metric]')].map((row) => ({metric_name:row.querySelector('[data-field="metric_name"]').value.trim(), value_column:row.querySelector('[data-field="value_column"]').value, aggregation:row.querySelector('[data-field="aggregation"]').value, filters:[...row.querySelectorAll('[data-import-filter]')].map((filter) => ({column:filter.querySelector('[data-field="column"]').value, operator:filter.querySelector('[data-field="operator"]').value, value:filter.querySelector('[data-field="value"]').value.trim()})).filter((filter) => filter.column)})).filter((item) => item.metric_name);
    if (metrics.length) mapping.metric_mappings = metrics;
    return mapping;
  }
  function renderImportPreview(payload) {
    importState = {...importState, mapping:payload.mapping};
    const rows = payload.preview || []; const columns = ['source_row','time_grain','period_label','dimension_type','dimension_value','metric_key','metric_value'];
    const aggregationLabels = Object.fromEntries([['sum','求和'],['average','平均值'],['count','计数'],['min','最小值'],['max','最大值'],['latest','最新值']]);
    const operatorLabels = Object.fromEntries(filterOperators);
    const rules = (payload.mapping?.metric_mappings || []).map((item) => { const conditions = (item.filters || []).map((filter) => `${filter.column} ${operatorLabels[filter.operator] || filter.operator}${filter.operator === 'empty' || filter.operator === 'not_empty' ? '' : ` ${filter.value}`}`).join('，且 '); return `<li><strong>${escape(item.metric_name || '自定义导入指标')}</strong>：取“${escape(item.value_column || '未选择字段')}”，按${escape(aggregationLabels[item.aggregation] || item.aggregation)}汇总${conditions ? `；仅当 ${escape(conditions)} 时导入。` : '；不设附加条件。'}</li>`; });
    byId('research-import-plan').innerHTML = rules.length ? `<ol>${rules.join('')}</ol>` : '<p>尚未配置可导入的字段映射。</p>';
    byId('research-import-summary').textContent = `源数据 ${payload.summary?.source_rows || 0} 行；可导入 ${payload.summary?.valid_rows || 0} 行；拒绝 ${payload.summary?.rejected_rows || 0} 行。`;
    byId('research-import-table').innerHTML = rows.length ? `<table><thead><tr>${columns.map((column) => `<th>${escape(column)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr>${columns.map((column) => `<td>${escape(row[column])}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '<p>当前映射没有生成可导入行。</p>';
    byId('research-import-confirm').disabled = !rows.length || (payload.questions || []).some((item) => item.required);
  }
  function renderImportReview(payload) {
    importState = {...importState, reference_options:payload.reference_options || importState?.reference_options || {}, status_values:payload.status_values || importState?.status_values || {}, status_labels:payload.status_labels || importState?.status_labels || {}};
    const mapping = payload.mapping || {}; const columns = payload.columns || importState?.columns || []; const references = importState.reference_options || {};
    if (payload.trace) renderImportTrace(payload.trace);
    byId('research-import-mode').textContent = [payload.analysis_label || '规则与算法映射', payload.warning].filter(Boolean).join(' · ');
    const metricOptions = references.metric_options || [];
    const metrics = mapping.metric_mappings?.length ? mapping.metric_mappings : [{metric_key:mapping.metric_key_constant, metric_name:'自定义导入指标', value_column:mapping.metric_value_column, aggregation:'sum', filters:[]}];
    const ownershipField = (columnField, constantField, label) => mapping[constantField] ? `<div class="import-fixed-dimension"><span>${label}</span><strong>${escape(mapping[constantField])}</strong><small>本批数据统一归属</small></div>` : `<label>${label}列<select id="research-import-${columnField}">${importOptions(columns, mapping[columnField])}</select></label>`;
    const statusValues = importState.status_values?.[mapping.status_column] || (mapping.status_mappings || []).map((item) => item.source_value);
    const mappedStatuses = Object.fromEntries((mapping.status_mappings || []).map((item) => [item.source_value, item.normalized_status]));
    const statusSelect = (selected) => standardStatuses.map(([value, label]) => `<option value="${value}" ${selected === value ? 'selected' : ''}>${label}</option>`).join('');
    const statusMapping = `<section class="import-status-mapping"><div><strong>状态映射</strong><small>将源状态标准化。标记为“已完成”或“已关闭”的记录符合交付完成口径；该映射会与本批事实一同保存。</small></div><label>源状态列<select id="research-import-status_column">${importOptions(columns, mapping.status_column)}</select></label>${mapping.status_column ? `<div class="status-map-list">${statusValues.length ? statusValues.map((value) => `<label data-import-status="${escape(value)}"><span>${escape(value)}</span><select>${statusSelect(mappedStatuses[value] || 'not_started')}</select></label>`).join('') : '<p>此状态列没有可识别的非空值。</p>'}</div>` : `<label>固定标准状态<select id="research-import-status-constant"><option value="">请选择</option>${statusSelect(mapping.status_constant)}</select><small>源文件没有状态列时，明确声明整批数据的状态。</small></label>`}</section>`;
    byId('research-import-mapping').innerHTML = `<label>周期/日期列<select id="research-import-period_column">${importOptions(columns, mapping.period_column)}</select></label>`
      + `<label>统一统计日期（可选）<input id="research-import-period-constant" type="date" value="${escape(mapping.period_constant || '')}"><small>清除日期列后，使用此日期归集整批数据。</small></label>`
      + ownershipField('team_column', 'team_constant', '交付团队')
      + ownershipField('project_column', 'project_constant', '项目集')
      + statusMapping
      + `<div class="import-paired-fields"><label>时间粒度<select id="research-import-time-grain">${['month','week','quarter','year','sprint'].map((value) => `<option value="${value}" ${mapping.time_grain === value ? 'selected' : ''}>${value}</option>`).join('')}</select></label><label>聚合维度<select id="research-import-dimension-type">${[['all','组织'],['team','交付团队'],['project','项目集']].map(([value,label]) => `<option value="${value}" ${mapping.dimension_type === value ? 'selected' : ''}>${label}</option>`).join('')}</select></label></div>`
      + `<section class="metric-mapping-plan"><div><strong>字段映射与导入条件</strong><small>一张卡片只对应一个源数据字段。先选择该字段要导入成什么指标，再设置仅对这一字段生效的条件；同一张卡片中的条件必须全部满足。</small></div>${metricNameDatalist(metricOptions)}<div id="research-import-metric-mappings">${metrics.map((item, index) => metricMappingRow(item, index, columns, metricOptions)).join('')}</div><button id="research-import-add-metric" type="button" class="metric-mapping-add">+ 新增字段映射</button></section>`;
    const questions = payload.questions || [];
    const choices = {project_constant:references.projects || [], team_constant:references.teams || [], metric_key_constant:[...new Set([...(references.recommended_metric_keys || []), ...(references.metric_keys || [])])], period_constant:[]};
    const recommended = new Set(references.recommended_metric_keys || []);
    const interview = payload.interview || [];
    const interviewHtml = interview.length ? `<section class="import-interview"><p class="import-question-title">智能体需要你确认</p>${interview.map((item) => `<article><strong>${escape(item.title)}</strong><p>${escape(item.detail)}</p></article>`).join('')}</section>` : '';
    byId('research-import-questions').innerHTML = `${interviewHtml}${questions.length ? `<p class="import-question-title">缺失的治理信息</p>${questions.map((item) => `<label>${escape(item.label)}${item.required ? '<b>必填</b>' : ''}<small>${escape(item.hint)}${item.field === 'metric_key_constant' && recommended.size ? ` 推荐：${[...recommended].join('、')}` : ''}</small>${item.type === 'date' ? `<input id="research-import-answer-${escape(item.field)}" type="date" value="${escape(mapping[item.field] || '')}">` : importChoiceInput(`research-import-answer-${item.field}`, mapping[item.field], `research-import-${item.field}-options`, choices[item.field], item.field === 'metric_key_constant' ? '可选择推荐值或输入新指标名称' : '可选择已有值或输入新值')}</label>`).join('')}` : '<p class="import-question-complete">已识别本次导入所需的治理口径。可继续编辑下方字段，输入新名称会作为本批次新增主数据使用。</p>'}`;
    byId('research-import-review').hidden = false; renderImportPreview(payload);
  }
  async function analyzeImport(event) {
    event?.preventDefault(); const file = byId('research-import-file').files[0]; if (!file) { importStatus('请点击 + 号选择 Excel 或 CSV，或直接拖拽文件。', 'error'); return; }
    const button = byId('research-import-analyze'); button.disabled = true; button.textContent = '…'; button.setAttribute('aria-label', '正在分析'); button.title = '正在分析'; importStatus('正在提取字段并形成受控映射建议。');
    addImportMessage('user', `上传 ${file.name}${byId('research-import-instructions').value.trim() ? '：' + byId('research-import-instructions').value.trim() : ''}`);
    renderImportTrace([
      {id:'parse', title:'解析源文件', detail:'正在读取表头、数据类型与样本记录。', state:'completed'},
      {id:'mapping', title:'推断字段与指标映射', detail:'正在匹配周期、团队、项目集与数值字段。'},
      {id:'model', title:'校验映射建议', detail:'正在按当前模型或规则模式校验建议。'},
      {id:'gaps', title:'识别缺失治理口径', detail:'待字段映射完成后识别。'},
      {id:'preview', title:'生成 EAV 预览', detail:'待映射校验完成后生成。'},
    ], 'mapping');
    window.setTimeout(() => { if (button.disabled) renderImportTrace([
      {id:'parse', title:'解析源文件', detail:'已读取表头、数据类型与样本记录。', state:'completed'},
      {id:'mapping', title:'推断字段与指标映射', detail:'已形成候选映射，正在校验。', state:'completed'},
      {id:'model', title:'校验映射建议', detail:'正在按当前模型或规则模式校验建议。'},
      {id:'gaps', title:'识别缺失治理口径', detail:'待映射校验完成后识别。'},
      {id:'preview', title:'生成 EAV 预览', detail:'待映射校验完成后生成。'},
    ], 'model'); }, 350);
    try {
      const form = new FormData(); form.append('file', file); form.append('import_instructions', byId('research-import-instructions').value.trim());
      const response = await fetch('/api/admin/data-agent/analyze', {method:'POST', body:form}); const payload = await response.json(); if (!response.ok) throw new Error(payload.error || '导入分析失败');
      importState = payload; renderImportReview(payload); addImportMessage('assistant', `已读取 ${payload.filename}。我已生成映射建议，并在下方列出需要你确认的治理信息。`); importStatus('请补全智能体提出的治理信息，再更新预览。', 'reachable');
    } catch (error) { importStatus(error.message, 'error'); }
    finally { button.disabled = false; button.textContent = '↑'; button.setAttribute('aria-label', '提交导入说明'); button.title = '提交导入说明'; }
  }
  async function previewImport() {
    if (!importState?.batch_id) return; const button = byId('research-import-preview'); button.disabled = true;
    try { const response = await fetch('/api/admin/data-agent/preview', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({batch_id:importState.batch_id, mapping:importMapping()})}); const payload = await response.json(); if (!response.ok) throw new Error(payload.error || '映射预览失败'); renderImportReview(payload); importStatus('预览已更新；请核对标准 EAV 行。', 'reachable'); }
    catch (error) { importStatus(error.message, 'error'); }
    finally { button.disabled = false; }
  }
  function showImportSuccess(payload) {
    byId('research-import-success-summary').textContent = payload.message || '补充 EAV 事实已确认写入。';
    byId('research-import-success-batch').textContent = payload.batch_id || '已确认';
    byId('research-import-success-count').textContent = `${payload.imported_count || 0} 条`;
    byId('research-import-success-rejected').textContent = `${payload.rejected_count || 0} 行`;
    const locator = payload.locator || {};
    const locatorGrain = ['month', 'week', 'quarter', 'year', 'sprint'].includes(locator.grain) ? locator.grain : 'month';
    const links = [];
    if (locator.project) links.push(`<a href="/delivery-efficiency?grain=${locatorGrain}&dimension=project&value=${encodeURIComponent(locator.project)}">按项目集「${escape(locator.project)}」查看</a>`);
    if (locator.team) links.push(`<a href="/delivery-efficiency?grain=${locatorGrain}&dimension=team&value=${encodeURIComponent(locator.team)}">按交付团队「${escape(locator.team)}」查看</a>`);
    byId('research-import-success-links').innerHTML = links.length ? links.join('') : '<span>本批数据包含多个项目集或团队，请在交付效能看板的筛选器中选择对应成员。</span>';
    byId('research-import-success').showModal();
  }
  async function confirmImport() {
    if (!importState?.batch_id || !window.confirm('确认写入补充 EAV 事实？该操作不会覆盖 Jira 自动指标。')) return;
    const button = byId('research-import-confirm'); button.disabled = true;
    try { const response = await fetch('/api/admin/data-agent/confirm', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({batch_id:importState.batch_id, mapping:importMapping()})}); const payload = await response.json(); if (!response.ok) throw new Error(payload.error || '确认导入失败'); importStatus(payload.message, 'reachable'); showImportSuccess(payload); importState = null; }
    catch (error) { importStatus(error.message, 'error'); button.disabled = false; }
  }
  byId('research-form').addEventListener('submit', submit);
  byId('schedule-composer').addEventListener('submit', (event) => { event.preventDefault(); const prompt=byId('schedule-question').value.trim(); const status=byId('schedule-composer-status'); if (prompt.length < 8) { status.textContent='请至少描述 8 个字的定期 PMO 工作。'; return; } byId('research-schedule-prompt').value=prompt; byId('research-schedule-status').textContent=''; byId('research-schedule-dialog').showModal(); });
  byId('research-schedule-cancel').addEventListener('click',()=>byId('research-schedule-dialog').close());
  byId('research-schedule-form').addEventListener('submit', async (event) => { event.preventDefault(); const button=byId('research-schedule-submit'); const status=byId('research-schedule-status'); button.disabled=true; status.textContent='正在解析提示词并建立受控 API 组合…'; try { const response=await fetch('/api/stella-schedules',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client_id:state.clientId,title:byId('research-schedule-title').value.trim(),prompt:byId('research-schedule-prompt').value.trim(),start_at:byId('research-schedule-start-at').value,cadence:byId('research-schedule-cadence').value,execution_mode:byId('research-schedule-mode').value})}); const data=await response.json(); if(!response.ok) throw new Error(data.error||'无法创建定时任务'); const rule=data.rule_config?.interpretation; status.textContent=rule ? `已创建风险规则：${rule}。命中后自动同步到风险与行动中心。` : `已创建，锁定 ${data.plan.routes.length} 个事实适配器。`; byId('schedule-composer-status').textContent=rule ? '风险规则已创建；可在任务中心立即运行并查看风险与行动中心。' : '定时任务已创建；可在任务中心查看执行报告与日志。'; window.setTimeout(()=>byId('research-schedule-dialog').close(),1000); } catch(error) { status.textContent=error.message; } finally { button.disabled=false; } });
  question.addEventListener('keydown', (event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit(); } });
  byId('new-research').addEventListener('click', newConversation);
  document.querySelectorAll('[data-workspace-mode]').forEach((button) => button.addEventListener('click', () => setWorkspace(button.dataset.workspaceMode)));
  document.querySelectorAll('[data-execution-mode]').forEach((button) => button.addEventListener('click', () => setExecution(button.dataset.executionMode)));
  document.querySelectorAll('[data-schedule-action]').forEach((button) => button.addEventListener('click', () => {
    const action = button.dataset.scheduleAction;
    document.querySelectorAll('[data-schedule-action]').forEach((item) => item.classList.toggle('active', item === button));
    const prompts = {
      compose: '项目集百人天吞吐量低于 20 视为风险，并将命中的候选事项同步到风险与行动中心。',
      run: '每周汇总全部项目集的交付、质量、风险与行动闭环，突出需要 PMO 决策的事项。',
      audit: '每日扫描研发效能、会议治理、运维、DevOps 与发布治理信号，生成候选事项并保留执行报告与日志。',
    };
    byId('schedule-question').value = prompts[action] || '';
    byId('schedule-question').focus();
    byId('schedule-composer-status').textContent = action === 'compose' ? '已填入风险规则示例；可直接发送，或按你的阈值修改。' : '已填入可执行提示词；可直接发送后设置首次执行时间和频率。';
  }));
  document.querySelectorAll('[data-report-type]').forEach((button) => button.addEventListener('click', () => { state.reportType = button.dataset.reportType; document.querySelectorAll('[data-report-type]').forEach((item) => item.classList.toggle('active', item === button)); if (state.reportType === 'annual_project_management_report') { byId('task-grain').value = 'year'; fillTaskPeriods(); } }));
  byId('task-scope-kind').addEventListener('change', fillTaskScopeValues);
  byId('task-grain').addEventListener('change', fillTaskPeriods);
  byId('report-task-form').addEventListener('submit', submitTask);
  byId('research-import-form').addEventListener('submit', analyzeImport);
  byId('research-import-picker').addEventListener('click', () => byId('research-import-file').click());
  byId('research-import-file').addEventListener('change', updateImportFileLabel);
  ['dragenter','dragover'].forEach((type) => byId('research-import-form').addEventListener(type, (event) => { event.preventDefault(); byId('research-import-form').classList.add('dragging'); }));
  ['dragleave','drop'].forEach((type) => byId('research-import-form').addEventListener(type, (event) => { event.preventDefault(); byId('research-import-form').classList.remove('dragging'); }));
  byId('research-import-form').addEventListener('drop', (event) => { const file = event.dataTransfer?.files?.[0]; if (!file) return; const transfer = new DataTransfer(); transfer.items.add(file); byId('research-import-file').files = transfer.files; updateImportFileLabel(); importStatus('文件已就绪。输入业务说明后点击发送即可开始解析。', 'reachable'); });
  byId('research-import-mapping').addEventListener('click', (event) => { const add = event.target.closest('#research-import-add-metric'); const remove = event.target.closest('.metric-mapping-remove'); const addFilter = event.target.closest('.metric-filter-add'); const removeFilter = event.target.closest('.metric-filter-remove'); const columns = importState?.columns || []; if (add) { const references = importState?.reference_options || {}; const metricOptions = references.metric_options || []; byId('research-import-metric-mappings').insertAdjacentHTML('beforeend', metricMappingRow({metric_name:metricOptions[0]?.name || '', value_column:'', aggregation:'sum', filters:[]}, document.querySelectorAll('[data-import-metric]').length, columns, metricOptions)); } if (remove) remove.closest('[data-import-metric]')?.remove(); if (addFilter) addFilter.closest('[data-import-metric]').querySelector('.metric-filter-list').insertAdjacentHTML('beforeend', metricFilterRow({column:'', operator:'equals', value:''}, columns)); if (removeFilter) removeFilter.closest('[data-import-filter]')?.remove(); });
  byId('research-import-preview').addEventListener('click', previewImport);
  byId('research-import-confirm').addEventListener('click', confirmImport);
  window.addEventListener('resize', () => state.biCharts.forEach((chart) => chart.resize()));
  state.clientId = makeClientId(); setExecution('algorithm');
  const requestedWorkspace = new URLSearchParams(window.location.search).get('workspace');
  setWorkspace(['qa','task','import','schedule'].includes(requestedWorkspace) ? requestedWorkspace : 'qa');
  renderMessages([]); refreshConversations();
})();
