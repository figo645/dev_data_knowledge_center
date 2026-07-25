function openAiInsight(context) {
  let modal=document.querySelector('#ai-insight-modal');
  if (!modal) { modal=document.createElement('dialog'); modal.id='ai-insight-modal'; modal.innerHTML='<form method="dialog"><div class="ai-head"><h2>AI 指标解读</h2><button aria-label="关闭">x</button></div><p id="ai-status">正在分析数据...</p><article id="ai-text"></article></form>'; document.body.append(modal); }
  modal.showModal(); modal.querySelector('#ai-status').textContent='正在基于当前筛选条件分析...'; modal.querySelector('#ai-text').textContent='';
  fetch('/api/ai/insight',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(context)}).then(r=>r.json()).then(data=>{modal.querySelector('#ai-status').textContent=data.mode==='llm'?'模型解读':'规则解读';modal.querySelector('#ai-text').textContent=data.text+(data.warning?'\n\n'+data.warning:'')}).catch(()=>{modal.querySelector('#ai-status').textContent='分析不可用';});
}
