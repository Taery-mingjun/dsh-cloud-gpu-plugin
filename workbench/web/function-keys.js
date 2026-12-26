/* 功能键注册表：只显示已接通且面向普通用户的入口。
 * AI/内部能力不作为普通用户导航项；未接通的能力不得展示为可用。 */
'use strict';
window.FUNCTION_KEYS = [
  { id: 'gallery', label: '作品', enabled: true, order: 10 },
  { id: 'projects', label: '项目', enabled: true, order: 20 },
  { id: 'platforms', label: '平台入口', enabled: false, order: 30 },
  { id: 'batches', label: '批次', enabled: true, order: 40 },
  { id: 'backup', label: '本地备份', enabled: true, order: 45 },
  { id: 'experience', label: '经验', enabled: false, order: 50 },
  { id: 'recipes', label: '配方', enabled: false, order: 60 },
  { id: 'reproduction', label: '复现工作流', enabled: false, order: 70 },
  { id: 'production', label: '导演生产', enabled: false, order: 80 },
  { id: 'workflows', label: '工作流', enabled: false, order: 90 },
  { id: 'flywheel', label: '复利', enabled: false, order: 100 }
];
window.renderFunctionKeys = function (nav, activeView) {
  if (!nav) return;
  nav.innerHTML = '';
  window.FUNCTION_KEYS.filter(function (k) { return k.enabled; })
    .sort(function (a, b) { return a.order - b.order; })
    .forEach(function (k) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'nav-item' + (k.id === activeView ? ' is-active' : '');
      b.setAttribute('data-view', k.id);
      b.setAttribute('aria-label', k.label);
      if (k.id === activeView) b.setAttribute('aria-current', 'page');
      var s = document.createElement('span'); s.textContent = k.label;
      b.appendChild(s); nav.appendChild(b);
    });
};
