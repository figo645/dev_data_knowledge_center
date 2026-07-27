const AI_ANALYSIS_STREAM_API = '/api/ai/analyze/stream';
let aiDialog;

function ensureAiDialog() {
  if (aiDialog) return aiDialog;
  aiDialog = document.createElement('dialog');
  aiDialog.className = 'ai-dialog';
  aiDialog.innerHTML = '<form method="dialog"><div class="ai-title"><h2>智能解读</h2><button value="cancel" aria-label="关闭">x</button></div><ol class="ai-steps"><li data-step="facts">收集当前筛选范围与指标</li><li data-step="benchmark">对比同周期基准与历史趋势</li><li data-step="model">请求所选模型生成结论</li><li data-step="result">整理可验证假设与行动建议</li></ol><p class="ai-status" aria-live="polite">准备分析…</p><article class="ai-content"></article></form>';
  document.body.append(aiDialog);
  return aiDialog;
}

function setModelStepLabel(dialog, enabled) {
  const step = dialog.querySelector('[data-step="model"]');
  step.textContent = enabled ? '请求所选模型生成结论' : '通过算法生成结论';
}

function setStep(dialog, name, state) {
  dialog.querySelector(`[data-step="${name}"]`).className = state;
}

function waitMessage(modelName, elapsedSeconds, isStreaming, receivedCharacters, modelEnabled) {
  if (!modelEnabled) return '正在通过算法与受控事实生成结论…';
  if (isStreaming) return `${modelName} 正在流式输出，已接收 ${receivedCharacters} 个字符…`;
  if (elapsedSeconds < 15) return `正在连接 ${modelName} 流式推理服务…`;
  if (elapsedSeconds < 45) return `${modelName} 正在推理，已等待 ${elapsedSeconds} 秒；请求不会因等待被取消。`;
  return `${modelName} 仍在推理，已等待 ${elapsedSeconds} 秒。模型服务响应较慢，继续等待首段输出…`;
}

function parseSseFrame(frame) {
  const event = frame.match(/^event:\s*(.+)$/m)?.[1] || 'message';
  const rawData = frame.match(/^data:\s*(.+)$/m)?.[1];
  return rawData ? { event, data: JSON.parse(rawData) } : null;
}

async function requestAi(context) {
  const dialog = ensureAiDialog();
  const status = dialog.querySelector('.ai-status');
  const content = dialog.querySelector('.ai-content');
  dialog.querySelectorAll('.ai-steps li').forEach((item) => { item.className = ''; });
  let modelEnabled = true;
  try {
    const capability = await fetch('/api/admin/ai-capability', { cache:'no-store' }).then((response) => response.ok ? response.json() : null);
    modelEnabled = capability?.enabled !== false;
  } catch (_) {}
  setModelStepLabel(dialog, modelEnabled);
  setStep(dialog, 'facts', 'done');
  setStep(dialog, 'benchmark', 'done');
  setStep(dialog, 'model', 'active');
  status.textContent = modelEnabled ? '正在连接所选模型的流式推理服务…' : '正在通过算法与受控事实生成结论…';
  content.textContent = '';
  if (!dialog.open) dialog.showModal();

  const startedAt = Date.now();
  let isStreaming = false;
  let receivedCharacters = 0;
  let requestId = '';
  let modelName = '所选模型';
  const heartbeat = window.setInterval(() => {
    const elapsedSeconds = Math.floor((Date.now() - startedAt) / 1000);
    status.textContent = waitMessage(modelName, elapsedSeconds, isStreaming, receivedCharacters, modelEnabled);
  }, 1000);

  try {
    const response = await fetch(AI_ANALYSIS_STREAM_API, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({ context }),
    });
    if (!response.ok || !response.body) throw new Error(`分析接口返回 ${response.status}`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finished = false;
    while (!finished) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      let separator;
      while ((separator = buffer.indexOf('\n\n')) >= 0) {
        const message = parseSseFrame(buffer.slice(0, separator));
        buffer = buffer.slice(separator + 2);
        if (!message) continue;
        if (message.event === 'meta') {
          requestId = message.data.request_id || requestId; modelName = message.data.model || modelName;
          modelEnabled = message.data.provider !== 'algorithmic' && message.data.status !== 'fallback';
          setModelStepLabel(dialog, modelEnabled);
          if (!modelEnabled) status.textContent = '正在通过算法与受控事实生成结论…';
        }
        if (message.event === 'delta') {
          isStreaming = true;
          receivedCharacters += message.data.text.length;
          content.textContent += message.data.text;
        }
        if (message.event === 'complete') {
          finished = true;
          requestId = message.data.request_id || requestId;
          if (!content.textContent) content.textContent = message.data.analysis || '';
          setStep(dialog, 'model', message.data.status === 'completed' || !modelEnabled ? 'done' : 'error');
          setStep(dialog, 'result', 'done');
          const requestLabel = requestId ? ` · 请求 ${requestId.slice(-8)}` : '';
          status.textContent = message.data.status === 'completed' ? `${modelName} 解读完成${requestLabel}` : !modelEnabled ? `已通过算法与受控事实生成结论${requestLabel}` : `${modelName} 未返回结果，已提供规则解读${requestLabel}`;
        }
      }
      if (done && !finished) throw new Error('流式响应在完成前中断');
    }
  } catch (error) {
    setStep(dialog, 'model', 'error');
    setStep(dialog, 'result', 'error');
    status.textContent = '浏览器与分析服务的流式连接中断；未将其判定为模型超时。';
    if (!content.textContent) content.textContent = `本次请求未获得服务端结果：${error.message}。请重试；若重复发生，请在 AI 管理中心按请求时间查看服务日志。`;
  } finally {
    window.clearInterval(heartbeat);
  }
}

function bindChartInsight(button, contextFactory) {
  if (!button) return;
  button.addEventListener('click', () => {
    const element = button.closest('.chart-wrap')?.querySelector('[id$="-chart"], #chart, .chart');
    const chartContext = element ? chartContextFromElement(element) : {};
    const supplied = contextFactory() || {};
    requestAi({ ...chartContext, ...supplied, series:chartContext.series || supplied.series || [], categories:chartContext.categories || supplied.categories || [] });
  });
}

function chartContextFromElement(element) {
  const instance = window.echarts?.getInstanceByDom(element);
  const option = instance?.getOption?.() || {};
  const series = (option.series || []).slice(0, 6).map((item) => ({ name:item.name || '未命名序列', type:item.type || 'line', data:(item.data || []).slice(0, 40) }));
  const axis = Array.isArray(option.xAxis) ? option.xAxis[0] : option.xAxis || {};
  const title = element.getAttribute('aria-label') || element.closest('section')?.querySelector('h2')?.textContent?.trim() || '当前图表';
  return { subject:title, title, chart_type:series.map((item) => item.type).join(' / '), categories:(axis.data || []).slice(0, 40), series, data_boundary:'图表数据来自当前页面已加载的筛选范围和 ECharts 配置；请仅根据这些值解读。' };
}

function enablePageChartInsights() {
  document.querySelectorAll('[id$="-chart"], #chart').forEach((element) => {
    let wrap = element.closest('.chart-wrap');
    if (!wrap) {
      wrap = document.createElement('div'); wrap.className = 'chart-wrap chart-insight-wrap';
      element.parentNode?.insertBefore(wrap, element); wrap.append(element);
    }
    if (wrap.querySelector('.chart-action')) return;
    const button = document.createElement('button'); button.type = 'button'; button.className = 'chart-action';
    button.title = '智能解读'; button.setAttribute('aria-label', `智能解读${element.getAttribute('aria-label') || '当前图表'}`); button.textContent = '✦';
    wrap.prepend(button); bindChartInsight(button, () => chartContextFromElement(element));
  });
}

window.enablePageChartInsights = enablePageChartInsights;
if (document.readyState === 'complete') window.setTimeout(enablePageChartInsights, 0);
else window.addEventListener('load', () => window.setTimeout(enablePageChartInsights, 0));
