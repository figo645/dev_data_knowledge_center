(() => {
  const button = document.querySelector('[data-knowledge-refresh]');
  if (!button) return;
  const jobType = button.dataset.knowledgeRefresh;
  const host = document.querySelector('[data-knowledge-refresh-status]');
  const reload = button.dataset.knowledgeRefreshReload === 'graph' ? () => window.loadGraph?.() : () => {};
  let timer = null;
  const render = (job) => {
    if (!host) return;
    if (!job) { host.hidden = true; button.disabled = false; button.textContent = button.dataset.label || '刷新知识'; return; }
    host.hidden = false;
    const progress = Math.max(0, Math.min(100, Number(job.progress || 0)));
    host.querySelector('.knowledge-refresh-progress').style.width = `${progress}%`;
    host.querySelector('.knowledge-refresh-percent').textContent = `${progress}%`;
    host.querySelector('.knowledge-refresh-message').textContent = job.error_message || job.message || '正在准备知识刷新。';
    const running = ['queued','running'].includes(job.status);
    button.disabled = running;
    button.textContent = running ? `知识刷新中 ${progress}%` : (job.status === 'failed' ? '重新刷新知识' : '刷新知识');
    if (!running) { clearInterval(timer); timer = null; if (job.status === 'completed') reload(); }
  };
  const fetchLatest = async () => { const response = await fetch(`/api/knowledge-refresh/jobs/latest?job_type=${encodeURIComponent(jobType)}`); if (!response.ok) throw new Error('知识刷新状态读取失败'); const data = await response.json(); render(data.job); return data.job; };
  const startPolling = () => { if (timer) return; timer = setInterval(() => fetchLatest().catch(() => {}), 1000); };
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      const response = await fetch('/api/knowledge-refresh/jobs', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({job_type:jobType}) });
      const job = await response.json(); if (!response.ok) throw new Error(job.error || '知识刷新任务创建失败');
      render(job); startPolling();
    } catch (error) { button.disabled = false; if (host) { host.hidden=false; host.querySelector('.knowledge-refresh-message').textContent=error.message; } }
  });
  fetchLatest().then((job) => { if (job && ['queued','running'].includes(job.status)) startPolling(); }).catch(() => {});
})();
