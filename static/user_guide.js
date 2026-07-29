(() => {
  if (window.__stellaUserGuideReady) return;
  window.__stellaUserGuideReady = true;
  const tourKey = 'stella-full-platform-tour';
  const routes = [
    { path:'/', selector:'.architecture, .overview-main', eyebrow:'01 · 全局地图', title:'从组织事实到治理闭环', body:'星图总览把交付、协作、运行、知识与行动放在同一张治理地图中。这里是理解系统边界和工作路径的起点。' },
    { path:'/delivery-efficiency', selector:'.filters, .kpis', eyebrow:'02 · 交付效能', title:'用统一口径观察交付', body:'选择时间粒度、团队或项目集后，吞吐量、缺陷率与故事点会按同一完成口径刷新；每张图右上角均可直接打开智能解读。' },
    { path:'/comparison', selector:'.period-strip, #metric-control', eyebrow:'03 · 横向比较', title:'在同一周期横向比较团队', body:'按月、周、季度或年度选择比较范围，再观察均值、高低表现和团队之间的差异。' },
    { path:'/sa-rankings', selector:'.period-strip, #sa-chart', eyebrow:'04 · 架构师效能', title:'把团队表现汇总到 SA 责任范围', body:'排名随时间范围和当前有效团队变化。打开团队详情可回到各项事实，而不是只依赖综合得分。' },
    { path:'/meetings', selector:'.meeting-grid, .metric-cards', eyebrow:'05 · 协作治理', title:'让会议成为过程证据', body:'会议节奏、质量、风险和行动项共同呈现，支持从协作活动追溯到治理闭环。' },
    { path:'/knowledge-assets', selector:'.asset-section, .asset-kpis', eyebrow:'06 · 产出物', title:'追踪可评审的组织产出', body:'产出物台账同时呈现质量、可追溯性与时间趋势；真实基线和模拟趋势会明确区分。' },
    { path:'/pmo-command', selector:'.governance-filter-bar, .governance-trends', eyebrow:'07 · PMO 指挥台', title:'从事实信号进入治理判断', body:'按项目、团队、责任人和治理状态筛选；交付与运维风险行动项的每日新增和累计趋势，帮助 PMO 判断治理压力是否正在积累。' },
    { path:'/risk-actions', selector:'.governance-filter-bar, #risk-action-rows', eyebrow:'08 · 风险与行动', title:'把候选事项沉淀为可执行闭环', body:'风险事项有明确的派发、接受、处理中、待验证和关闭状态，责任和历史记录可回溯。' },
    { path:'/retrospectives', selector:'.retro-wizard', eyebrow:'09 · 复盘与组织学习', title:'先处理事项，再补充组织证据', body:'复盘从候选事项开始：先选择需要回看的问题，再完成派发、验证或关闭；会议纪要在最后按需归档，阶段结论只汇总本次选中的事项。' },
    { path:'/metric-encyclopedia', selector:'.metric-library, .encyclopedia-overview', eyebrow:'10 · 指标治理', title:'统一指标语言和系统出处', body:'每一个指标都有标准、计算方法、来源表、历史说明和月度组织基线；星图智研的名词解释直接使用这里的受管知识。' },
    { path:'/stella-research', selector:'.research-chat', eyebrow:'11 · 星图智研', title:'从问题到图表的 ChatBI 研究', body:'可直接点击即用问题，或用自然语言追问趋势、团队分布、指标定义、综合评估和人员信息。回答只结合受控事实生成图表与固定结构解读；标题、段落、项目符号和编号会自动排版，流式输出完成后即呈现为可阅读的 HTML 内容。' },
    { path:'/scheduled-tasks', selector:'.schedule-grid', eyebrow:'12 · 定时治理', title:'让治理规则按计划执行', body:'风险扫描是系统默认任务；其他任务可由提示词编译为受控 API 组合，并支持立即运行、挂起、恢复、删除、报告和日志审计。' },
    { path:'/knowledge-graph', selector:'#knowledge-graph, .knowledge-graph', eyebrow:'13 · 知识与智能体', title:'把证据沉淀成可检索知识', body:'知识图谱连接不同来源的结构化证据，智能体只在受控事实范围内帮助归纳和研究。' },
    { path:'/ai-admin?panel=system', selector:'[data-admin-panel="system"]', eyebrow:'14 · 系统控制', title:'按策略控制智能与隐私', body:'在系统控制中管理模型调用模式、页面脱敏和 CMMI 目标；关闭模型后，图表和 ChatBI 仍基于算法、规则与受控事实生成结论。' },
  ];
  const overviewSlides = [
    { kicker:'STELLA ORGANIZATIONAL INTELLIGENCE', title:'把复杂交付变成可讨论的组织事实', copy:'从 JIRA、会议、产出物、运行和发布数据开始，以统一时间、团队和项目集维度建立可追溯的治理基线。', tag:'统一 EAV 事实层' },
    { kicker:'STELLA CHATBI', title:'让每一张图都能说明自己', copy:'点击任意图表的智能解读，系统只读取当前图表的分类轴与序列，按现状、对比、假设、动作和边界输出可核验结论。', tag:'图表即问即答' },
    { kicker:'PMO GOVERNANCE LOOP', title:'让信号走到责任、行动与验证', copy:'项目状态、风险候选事项和行动闭环不再分散在表格里；每一步都有来源、责任人和治理状态。', tag:'事实 · 判断 · 行动 · 复盘' },
    { kicker:'ORGANIZATIONAL LEARNING', title:'让每一次复盘成为下一次交付的证据', copy:'先选择候选事项并完成验证与关闭，再按需归档会议纪要；阶段材料只汇总本次复盘明确选择的治理事项。', tag:'事项 · 闭环 · 归档' },
    { kicker:'STELLA AI-NATIVE', title:'让智能解读保持边界与可验证性', copy:'模型开启时理解自然语言，关闭时由算法与规则生成结论；两种模式都只读取受控事实范围。Token、队列、工作流和隐私展示均有可见控制面。', tag:'受控智能体工作流' },
  ];
  let modal; let slideIndex = 0; let activeStep = null; let outline; let caption;
  const escape = value => String(value || '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const getStoredTour = () => { try { return JSON.parse(sessionStorage.getItem(tourKey) || 'null'); } catch (_) { return null; } };
  const storeTour = value => sessionStorage.setItem(tourKey, JSON.stringify(value));
  const clearTour = () => sessionStorage.removeItem(tourKey);
  function ensureModal() {
    modal ??= document.querySelector('.guide-chooser');
    if (modal) return modal;
    modal = document.createElement('dialog'); modal.className = 'guide-chooser'; modal.setAttribute('aria-labelledby', 'guide-chooser-title');
    modal.innerHTML = `<form method="dialog"><button class="guide-close" value="cancel" aria-label="关闭用户指引">x</button><p class="guide-kicker">STELLA START HERE</p><h2 id="guide-chooser-title">选择你的浏览方式</h2><p class="guide-intro">先快速了解平台能力，或直接进入逐步导览。两种方式都不会修改任何数据或配置。</p><div class="guide-choice-grid"><button type="button" class="guide-choice" data-guide-mode="showcase"><span class="guide-choice-index">01</span><strong>功能走马灯</strong><small>约 90 秒</small><p>沉浸式了解系统定位、组织治理闭环和智能能力边界。</p><i aria-hidden="true">→</i></button><button type="button" class="guide-choice" data-guide-mode="tour"><span class="guide-choice-index">02</span><strong>全页面导览</strong><small>约 5 分钟</small><p>跟随高亮和字幕逐页浏览关键功能，可随时跳过或退出。</p><i aria-hidden="true">→</i></button></div></form>`;
    document.body.append(modal); modal.querySelectorAll('[data-guide-mode]').forEach(button => button.addEventListener('click', () => { modal.close(); button.dataset.guideMode === 'showcase' ? openShowcase() : startTour(0); }));
    return modal;
  }
  function openChooser() { const chooser = ensureModal(); if (!chooser.open) chooser.showModal(); }
  function openShowcase() {
    document.querySelectorAll('.guide-showcase').forEach(deck => deck.remove());
    slideIndex = 0;
    const deck = document.createElement('section'); deck.className = 'guide-showcase'; deck.setAttribute('role', 'dialog'); deck.setAttribute('aria-modal', 'true'); deck.setAttribute('aria-label', 'Stella 功能走马灯');
    deck.innerHTML = `<div class="guide-showcase-shell"><button class="guide-showcase-close" aria-label="关闭功能走马灯">x</button><div class="guide-showcase-content"></div><div class="guide-showcase-footer"><div class="guide-dots" aria-label="走马灯进度"></div><div><button class="guide-text-button" data-showcase-action="skip">跳过</button><button class="guide-next-button" data-showcase-action="next">下一页</button></div></div></div>`;
    document.body.append(deck); const content = deck.querySelector('.guide-showcase-content'); const dots = deck.querySelector('.guide-dots');
    const render = () => { const item = overviewSlides[slideIndex]; content.innerHTML = `<p>${escape(item.kicker)}</p><span class="guide-showcase-rule"></span><h2>${escape(item.title)}</h2><article><strong>${escape(item.tag)}</strong><p>${escape(item.copy)}</p></article>`; dots.innerHTML = overviewSlides.map((_, index) => `<i class="${index === slideIndex ? 'active' : ''}" aria-hidden="true"></i>`).join(''); deck.querySelector('[data-showcase-action="next"]').textContent = slideIndex === overviewSlides.length - 1 ? '开始全页面导览' : '下一页'; };
    const close = () => deck.remove(); render(); deck.querySelector('.guide-showcase-close').onclick = close; deck.querySelector('[data-showcase-action="skip"]').onclick = close;
    deck.querySelector('[data-showcase-action="next"]').onclick = () => { if (slideIndex === overviewSlides.length - 1) { close(); startTour(0); } else { slideIndex += 1; render(); } };
  }
  function ensureTourSurface() {
    outline ??= document.querySelector('.guide-spotlight');
    if (!outline) { outline = document.createElement('div'); outline.className = 'guide-spotlight'; outline.setAttribute('aria-hidden', 'true'); document.body.append(outline); }
    caption ??= document.querySelector('.guide-caption');
    if (!caption) { caption = document.createElement('section'); caption.className = 'guide-caption'; caption.setAttribute('role', 'dialog'); caption.setAttribute('aria-live', 'polite'); document.body.append(caption); }
  }
  function endTour() { document.querySelectorAll('.guide-spotlight,.guide-caption').forEach(node => node.remove()); outline = null; caption = null; activeStep = null; clearTour(); }
  function locateTarget(step) { return document.querySelector(step.selector) || document.querySelector('main') || document.querySelector('.app-content'); }
  function isCurrentTourRoute(step) {
    const destination = new URL(step.path, window.location.origin);
    // Dashboard workspaces persist filters in the query string. Match those
    // routes by pathname unless a tour step intentionally declares a query.
    return window.location.pathname === destination.pathname && (!destination.search || window.location.search === destination.search);
  }
  function showStep(index) {
    const step = routes[index]; if (!step) return endTour();
    if (!isCurrentTourRoute(step)) {
      const pending = getStoredTour();
      // Do not keep navigating if a server route genuinely disagrees with a
      // requested tour path. Filter query changes are already accepted above.
      if (pending?.index === index && pending.destination === step.path) { endTour(); return; }
      storeTour({ index, destination:step.path }); window.location.assign(step.path); return;
    }
    ensureTourSurface(); activeStep = index; const target = locateTarget(step); target.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block:'center' });
    window.setTimeout(() => { const box = target.getBoundingClientRect(); outline.style.top = `${Math.max(8, box.top - 8)}px`; outline.style.left = `${Math.max(8, box.left - 8)}px`; outline.style.width = `${Math.min(window.innerWidth - 16, box.width + 16)}px`; outline.style.height = `${Math.min(window.innerHeight - 16, box.height + 16)}px`; }, 180);
    caption.innerHTML = `<div class="guide-caption-progress"><span>${escape(step.eyebrow)}</span><strong>${index + 1} / ${routes.length}</strong></div><h2>${escape(step.title)}</h2><p>${escape(step.body)}</p><div class="guide-caption-actions"><button type="button" class="guide-text-button" data-tour-action="exit">退出导览</button><button type="button" class="guide-text-button" data-tour-action="back" ${index === 0 ? 'disabled' : ''}>上一步</button><button type="button" class="guide-next-button" data-tour-action="next">${index === routes.length - 1 ? '完成导览' : '下一步'}</button></div>`;
    caption.querySelector('[data-tour-action="exit"]').onclick = endTour; caption.querySelector('[data-tour-action="back"]').onclick = () => showStep(index - 1); caption.querySelector('[data-tour-action="next"]').onclick = () => index === routes.length - 1 ? endTour() : showStep(index + 1);
  }
  function startTour(index) { slideIndex = 0; showStep(index); }
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && activeStep !== null) endTour(); });
  window.addEventListener('resize', () => { if (activeStep !== null) showStep(activeStep); });
  const trigger = document.getElementById('user-guide-trigger');
  if (trigger && !trigger.dataset.guideBound) { trigger.dataset.guideBound = 'true'; trigger.addEventListener('click', openChooser); }
  const saved = getStoredTour(); if (saved && Number.isInteger(saved.index)) window.setTimeout(() => showStep(saved.index), 280);
})();
