(() => {
  window.getChartThemeTokens = () => {
    const styles = getComputedStyle(document.body);
    const token = (name, fallback) => styles.getPropertyValue(name).trim() || fallback;
    return { text: token('--text', '#18323a'), muted: token('--muted', '#61757b'), line: token('--line', '#dce5e5'), surface: token('--surface', '#ffffff'), canvas: token('--canvas', '#f7faf9'), cyan: token('--cyan', '#087e8b'), coral: token('--coral', '#b32f57'), chartGrid: token('--chart-grid', '#e1e9e9') };
  };
  const key = 'delivery-analytics-theme';
  const theme = localStorage.getItem(key) || document.body.dataset.defaultTheme || 'light';
  document.body.dataset.theme = theme;
  document.querySelectorAll('.sidebar nav').forEach((nav) => {
    if (nav.querySelector('a[href="/workforce"]')) return;
    const link = document.createElement('a');
    link.className = 'nav-item'; link.href = '/workforce'; link.textContent = '员工与账户';
    if (window.location.pathname === '/workforce') { link.classList.add('active'); link.setAttribute('aria-current', 'page'); }
    const saLink = nav.querySelector('a[href="/sa-rankings"]');
    saLink ? saLink.insertAdjacentElement('afterend', link) : nav.append(link);
  });
  document.querySelectorAll('.sidebar nav').forEach((nav) => {
    if (nav.querySelector('a[href="/ops-tickets"]')) return;
    const link = document.createElement('a');
    link.className = 'nav-item'; link.href = '/ops-tickets'; link.textContent = '运维工单';
    if (window.location.pathname === '/ops-tickets') { link.classList.add('active'); link.setAttribute('aria-current', 'page'); }
    const assetLink = nav.querySelector('a[href="/knowledge-assets"]');
    assetLink ? assetLink.insertAdjacentElement('afterend', link) : nav.append(link);
  });
  document.querySelectorAll('.sidebar nav').forEach((nav) => {
    if (nav.querySelector('a[href="/devops-tickets"]')) return;
    const link = document.createElement('a');
    link.className = 'nav-item'; link.href = '/devops-tickets'; link.textContent = 'DevOps 工单';
    if (window.location.pathname === '/devops-tickets') { link.classList.add('active'); link.setAttribute('aria-current', 'page'); }
    const opsLink = nav.querySelector('a[href="/ops-tickets"]');
    opsLink ? opsLink.insertAdjacentElement('afterend', link) : nav.append(link);
  });
  document.querySelectorAll('.sidebar nav').forEach((nav) => {
    if (nav.querySelector('a[href="/cab-releases"]')) return;
    const link = document.createElement('a');
    link.className = 'nav-item'; link.href = '/cab-releases'; link.textContent = 'DevOps 发布治理';
    if (window.location.pathname === '/cab-releases') { link.classList.add('active'); link.setAttribute('aria-current', 'page'); }
    const devopsLink = nav.querySelector('a[href="/devops-tickets"]');
    devopsLink ? devopsLink.insertAdjacentElement('afterend', link) : nav.append(link);
  });
  document.querySelectorAll('[data-theme-choice]').forEach((button) => {
    button.classList.toggle('active', button.dataset.themeChoice === theme);
    button.setAttribute('aria-pressed', String(button.dataset.themeChoice === theme));
    button.addEventListener('click', () => {
      const next = button.dataset.themeChoice;
      document.body.dataset.theme = next;
      localStorage.setItem(key, next);
      document.querySelectorAll('[data-theme-choice]').forEach((item) => {
        const active = item.dataset.themeChoice === next;
        item.classList.toggle('active', active);
        item.setAttribute('aria-pressed', String(active));
      });
      window.dispatchEvent(new Event('themechange'));
    });
  });
  const legacyKnowledgeRefresh = { 'sync-system':'system', 'sync-cab':'cab' };
  Object.entries(legacyKnowledgeRefresh).forEach(([id, jobType]) => {
    const button = document.getElementById(id);
    if (!button) return;
    button.classList.add('knowledge-refresh-button');
    const state = document.createElement('div');
    state.className = 'knowledge-refresh-state'; state.hidden = true;
    state.innerHTML = '<div class="knowledge-refresh-track"><div class="knowledge-refresh-progress"></div></div><strong class="knowledge-refresh-percent">0%</strong><span class="knowledge-refresh-message"></span>';
    button.parentElement?.append(state);
    let timer;
    const render = (job) => {
      if (!job) return;
      state.hidden=false; const progress=Math.max(0,Math.min(100,Number(job.progress||0)));
      state.querySelector('.knowledge-refresh-progress').style.width=`${progress}%`;
      state.querySelector('.knowledge-refresh-percent').textContent=`${progress}%`;
      state.querySelector('.knowledge-refresh-message').textContent=job.error_message||job.message;
      const active=['queued','running'].includes(job.status); button.disabled=active;
      button.textContent=active?`知识刷新中 ${progress}%`:(job.status==='failed'?'重新刷新知识':'刷新知识');
      if (!active && timer) { clearInterval(timer); timer=null; if (job.status==='completed' && id==='sync-system') window.loadGraph?.(); }
    };
    const latest = () => fetch(`/api/knowledge-refresh/jobs/latest?job_type=${jobType}`).then(r=>r.json()).then(data=>{render(data.job);return data.job;});
    latest().then(job=>{if(job&&['queued','running'].includes(job.status))timer=setInterval(()=>latest().catch(()=>{}),1000);}).catch(()=>{});
    window.addEventListener('click', async (event) => {
      if (event.target !== button) return;
      event.preventDefault(); event.stopImmediatePropagation();
      try { const response=await fetch('/api/knowledge-refresh/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({job_type:jobType})}); const job=await response.json(); if(!response.ok)throw new Error(job.error||'知识刷新任务创建失败'); render(job); if(!timer)timer=setInterval(()=>latest().catch(()=>{}),1000); }
      catch(error){state.hidden=false;state.querySelector('.knowledge-refresh-message').textContent=error.message;button.disabled=false;}
    }, true);
  });
})();
