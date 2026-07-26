(() => {
  const byId = (id) => document.getElementById(id);
  const state = { history: [], busy: false };
  const messages = byId('research-messages');
  const question = byId('research-question');
  const sessionKey = 'stella-research-history-v2';
  const escape = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
  const status = (value) => { byId('research-status').textContent = value; };
  const saveHistory = () => localStorage.setItem(sessionKey, JSON.stringify(state.history.slice(-12)));
  const addMessage = (role, content, streaming = false) => {
    const article = document.createElement('article');
    article.className = `message ${role}${streaming ? ' streaming' : ''}`;
    article.innerHTML = `${role === 'assistant' ? '<p class="message-meta">星图智研</p>' : ''}<p class="message-body">${escape(content)}</p>`;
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
  async function submit(event) {
    event?.preventDefault(); const text = question.value.trim(); if (!text || state.busy) return;
    state.busy = true; byId('research-submit').disabled = true;
    if (messages.querySelector('.welcome')) messages.replaceChildren();
    addMessage('user', text); question.value = '';
    const output = addMessage('assistant', '正在整理受控事实…', true); const body = output.querySelector('.message-body'); const reasoning = addReasoning(output);
    state.history.push({ role:'user', content:text }); let answer = ''; let complete = {};
    try {
      const response = await fetch('/api/stella-research/query/stream', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ question:text, history:state.history.slice(-7) }) });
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
          if (eventName === 'meta') updateReasoning(reasoning, 'model_synthesis', 'active', '模型正在基于事实流式生成解读。');
          if (eventName === 'delta') { updateReasoning(reasoning, 'model_synthesis', 'active', '正在输出可验证的分析结论。'); answer += data.text; body.textContent = answer; }
          if (eventName === 'complete') { complete = data; answer = data.analysis || answer; body.textContent = answer; }
        });
      }
      if (!answer) throw new Error('模型没有返回可展示内容');
      output.classList.remove('streaming'); const assistant = { role:'assistant', content:answer, question:text, requestId:complete.request_id || '', labels:complete.labels || [], scope:complete.scope || {} };
      state.history.push(assistant); saveHistory(); addEvidence(output, { ...assistant, analysis:answer }); status(complete.status === 'fallback' ? (complete.warning || '已显示事实提示') : '');
    } catch (error) { output.classList.remove('streaming'); body.textContent = `研究未完成：${error.message}`; status('请稍后重试。'); }
    finally { state.busy = false; byId('research-submit').disabled = false; question.focus(); }
  }
  const welcome = () => '<article class="welcome"><h2>今天想研究什么？</h2><p>我会将问题路由到受控的组织事实数据，再给出可验证的分析。</p><div class="suggestions" aria-label="建议提问"><button type="button" data-prompt="本月哪些团队的交付效率和质量需要优先关注？">团队效能</button><button type="button" data-prompt="比较本月各团队的吞吐量和缺陷率，并说明需要验证的原因。">横向比较</button><button type="button" data-prompt="架构师负责团队的综合效率排名有什么变化？">SA 效能</button><button type="button" data-prompt="本月 DevOps、发布和运维工单有哪些治理信号？">运行治理</button></div></article>';
  const bindSuggestions = () => messages.querySelectorAll('[data-prompt]').forEach((button) => button.addEventListener('click', () => { question.value = button.dataset.prompt; question.focus(); }));
  const restore = () => { try { const old = JSON.parse(localStorage.getItem(sessionKey) || '[]'); if (!Array.isArray(old) || !old.length) return; messages.replaceChildren(); old.forEach((item) => { const article = addMessage(item.role, item.content); if (item.role === 'assistant' && item.question) addEvidence(article, { ...item, analysis:item.content }); }); state.history = old.slice(-12); } catch (_) {} };
  byId('research-form').addEventListener('submit', submit);
  question.addEventListener('keydown', (event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit(); } });
  byId('clear-research').addEventListener('click', () => { state.history = []; localStorage.removeItem(sessionKey); messages.innerHTML = welcome(); bindSuggestions(); status(''); question.focus(); });
  bindSuggestions(); restore();
})();
