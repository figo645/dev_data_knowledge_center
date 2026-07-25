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
})();
