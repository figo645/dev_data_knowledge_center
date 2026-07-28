(() => {
  window.getChartThemeTokens = () => {
    const styles = getComputedStyle(document.body);
    const token = (name, fallback) => styles.getPropertyValue(name).trim() || fallback;
    return { text: token('--text', '#18323a'), muted: token('--muted', '#61757b'), line: token('--line', '#dce5e5'), surface: token('--surface', '#ffffff'), canvas: token('--canvas', '#f7faf9'), cyan: token('--cyan', '#087e8b'), coral: token('--coral', '#b32f57'), chartGrid: token('--chart-grid', '#e1e9e9') };
  };
  window.applyTeamProjectLinkage = ({ projectInput, teamInput, projectOptions, teamOptions, pairs = [] }) => {
    const project = typeof projectInput === 'string' ? document.querySelector(projectInput) : projectInput;
    const team = typeof teamInput === 'string' ? document.querySelector(teamInput) : teamInput;
    const projectList = typeof projectOptions === 'string' ? document.querySelector(projectOptions) : projectOptions;
    const teamList = typeof teamOptions === 'string' ? document.querySelector(teamOptions) : teamOptions;
    if (!project || !team || !projectList || !teamList) return;
    project._teamProjectLinkage = { team, projectList, teamList, relations:pairs.filter(item => item && item.project && item.team) };
    const sync = (changed = '') => {
      const linkage = project._teamProjectLinkage, relations = linkage.relations;
      const selectedProject = project.value.trim(), selectedTeam = linkage.team.value.trim();
      const validProjects = selectedTeam ? relations.filter(item => item.team === selectedTeam).map(item => item.project) : relations.map(item => item.project);
      const validTeams = selectedProject ? relations.filter(item => item.project === selectedProject).map(item => item.team) : relations.map(item => item.team);
      if (selectedProject && selectedTeam && !relations.some(item => item.project === selectedProject && item.team === selectedTeam)) {
        (changed === 'team' ? project : team).value = '';
      }
      const setOptions = (node, values) => node.replaceChildren(...[...new Set(values)].sort().map(value => new Option(value, value)));
      setOptions(linkage.projectList, validProjects); setOptions(linkage.teamList, validTeams);
    };
    if (!project.dataset.teamProjectLinkageBound) {
      project.dataset.teamProjectLinkageBound = 'true';
      project.addEventListener('change', () => sync('project'), true);
      team.addEventListener('change', () => sync('team'), true);
    }
    sync();
  };
  const key = 'delivery-analytics-theme';
  const theme = localStorage.getItem(key) || document.body.dataset.defaultTheme || 'light';
  document.body.dataset.theme = theme;
  const navGroups = [
    { id:'overview', label:'平台总览', items:[['/','星图总览']] },
    { id:'pmo', label:'PMO 指挥台', items:[['/pmo-command','项目状态'],['/risk-actions','风险与行动'],['/retrospectives','复盘']] },
    { id:'process', label:'协作与过程治理', items:[['/meetings','沟通管理'],['/knowledge-assets','产出物质量'],['/cmmi-assessment','CMMI 过程观察']] },
    { id:'delivery', label:'研发效能洞察', items:[['/delivery-efficiency','交付效能'],['/comparison','横向排名'],['/sa-rankings','SA 效能'],['/workforce/teams','团队容量']] },
    { id:'operations', label:'运行与发布治理', items:[['/ops-tickets','运维工单'],['/devops-tickets','DevOps 工单'],['/cab-releases','发布治理']] },
    { id:'knowledge', label:'知识与智能体', items:[['/stella-research','星图智研'],['/knowledge-graph','知识图谱'],['/metric-encyclopedia','指标小百科'],['/ai-admin?panel=workflows','智能体工作流']] },
    { id:'organization', label:'组织与账户基线', items:[['/workforce','人员与变动'],['/workforce/accounts','账户与导入']] },
    { id:'control', label:'系统控制', items:[['/ai-admin?panel=models','模型配置'],['/ai-admin?panel=system','系统控制'],['/ai-admin?panel=queues','队列监视'],['/ai-admin?panel=tokens','Token 监视']] },
  ];
  document.querySelectorAll('.app-content').forEach((content) => {
    if (content.querySelector(':scope > .topbar')) return;
    const pageHeader = content.querySelector(':scope > header');
    const pageTitle = pageHeader?.querySelector('h1')?.textContent?.trim() || document.title.split('|')[0].trim() || '星图';
    const topbar = document.createElement('header'); topbar.className = 'topbar';
    const title = document.createElement('span'); title.textContent = pageTitle;
    const actions = document.createElement('div'); actions.className = 'topbar-actions';
    pageHeader?.querySelectorAll('.theme-switch, .admin-link').forEach((item) => actions.append(item));
    topbar.append(title, actions); content.insertBefore(topbar, pageHeader || content.firstChild);
  });
  const current = window.location.pathname + window.location.search;
  const isCurrentRoute = (href) => {
    const target = new URL(href, window.location.origin);
    if (target.pathname !== window.location.pathname) return false;
    // Dashboard filters are persisted in the query string. They must not make
    // the active workspace disappear from the grouped navigation. Admin panels
    // are the exception because their query string selects a distinct panel.
    if (target.pathname !== '/ai-admin' || !target.search) return true;
    return target.search === window.location.search || !window.location.search && target.search === '?panel=models';
  };
  // Keep the default Admin route explicit for existing deep links and navigation
  // contracts; regular workspaces intentionally ignore their filter query string.
  const isDefaultAdmin = (href) => href === '/ai-admin?panel=models' && window.location.pathname === '/ai-admin' && !window.location.search;
  const navStateKey = 'stella-navigation-groups';
  let collapsed = {};
  try { collapsed = JSON.parse(localStorage.getItem(navStateKey) || '{}'); } catch (_) { collapsed = {}; }
  document.querySelectorAll('.sidebar nav').forEach((nav) => {
    nav.classList.add('grouped-navigation');
    nav.replaceChildren(...navGroups.map((group) => {
      const active = group.items.some(([href]) => isCurrentRoute(href) || isDefaultAdmin(href));
      const section = document.createElement('section'); section.className = 'nav-group'; section.dataset.group = group.id;
      const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'nav-group-toggle'; toggle.textContent = group.label;
      const initiallyOpen = active || collapsed[group.id] === false;
      toggle.setAttribute('aria-expanded', String(initiallyOpen));
      const links = document.createElement('div'); links.className = 'nav-subitems';
      const render = (open) => { section.classList.toggle('is-collapsed', !open); toggle.setAttribute('aria-expanded', String(open)); };
      render(initiallyOpen);
      toggle.addEventListener('click', () => { const open = section.classList.contains('is-collapsed'); collapsed[group.id] = !open; localStorage.setItem(navStateKey, JSON.stringify(collapsed)); render(open); });
      group.items.forEach(([href, label]) => {
        const link = document.createElement('a'); link.className = 'nav-item'; link.href = href; link.textContent = label;
        const isCurrent = isCurrentRoute(href) || isDefaultAdmin(href);
        if (isCurrent) { link.classList.add('active'); link.setAttribute('aria-current', 'page'); }
        links.append(link);
      });
      section.append(toggle, links); return section;
    }));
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
  const guideTarget = document.querySelector('.topbar-actions, .header-actions, .stella-topbar .header-actions');
  if (guideTarget && !document.getElementById('user-guide-trigger')) {
    const guideButton = document.createElement('button');
    guideButton.id = 'user-guide-trigger'; guideButton.type = 'button'; guideButton.className = 'user-guide-trigger';
    guideButton.textContent = '用户指引'; guideButton.setAttribute('aria-haspopup', 'dialog');
    guideButton.setAttribute('aria-label', '打开用户指引'); guideTarget.prepend(guideButton);
  }
  if (!document.querySelector('link[data-user-guide-style]')) {
    const guideStyle = document.createElement('link'); guideStyle.rel = 'stylesheet'; guideStyle.href = '/static/user_guide.css'; guideStyle.dataset.userGuideStyle = 'true'; document.head.append(guideStyle);
  }
  if (!document.querySelector('script[data-user-guide-script]')) {
    const guideScript = document.createElement('script'); guideScript.src = '/static/user_guide.js'; guideScript.defer = true; guideScript.dataset.userGuideScript = 'true'; document.body.append(guideScript);
  }
  window.addEventListener('load', () => {
    if (!document.querySelector('link[href*="ai_insights.css"]')) {
      const aiStyle = document.createElement('link'); aiStyle.rel = 'stylesheet'; aiStyle.href = '/static/ai_insights.css'; aiStyle.dataset.aiInsightsStyle = 'true'; document.head.append(aiStyle);
    }
    if (!document.querySelector('script[src*="ai_insights.js"]')) {
      const aiScript = document.createElement('script'); aiScript.src = '/static/ai_insights.js'; aiScript.dataset.aiInsightsScript = 'true'; document.body.append(aiScript);
    }
  }, { once:true });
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
