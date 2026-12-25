/* DIY 布局（ADR-004）：服务端 data/workspace_layout.json 为真相源，
 * localStorage('cgw.layout.v1') 降级为离线缓存；layout_version 乐观锁，409 显式决策。 */
(function () {
  'use strict';
  var KEY = 'cgw.layout.v1';
  var STYLE_ID = 'cgw-user-layout-style';
  var COMPONENTS = ['gallery', 'projects', 'batches', 'portfolio_tree', 'backup', 'settings', 'search', 'toolbar', 'watermark'];
  var DEFAULTS = { projectColumns: 3, density: 'comfortable' };
  var SERVER_DEFAULTS = {
    layout_version: 1,
    components: COMPONENTS.map(function (id, i) { return { id: id, visible: id !== 'portfolio_tree', order: i * 10 }; }),
    grid: { desktop_slots: 12, mobile_slots: 9, page_size: 12, density: 'comfortable' }
  };
  var current = read();
  var server = Object.assign({}, SERVER_DEFAULTS, { grid: Object.assign({}, SERVER_DEFAULTS.grid) });
  var conflict = null;

  function read() {
    try {
      var value = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (!value || typeof value !== 'object') return Object.assign({}, DEFAULTS);
      return {
        projectColumns: [2, 3, 4, 5].indexOf(Number(value.projectColumns)) >= 0 ? Number(value.projectColumns) : 3,
        density: value.density === 'compact' ? 'compact' : 'comfortable'
      };
    } catch (_) { return Object.assign({}, DEFAULTS); }
  }
  function apply() {
    var root = document.documentElement;
    root.style.setProperty('--cgw-project-columns', String(current.projectColumns));
    root.style.setProperty('--cgw-work-min', current.density === 'compact' ? '176px' : '240px');
    root.style.setProperty('--cgw-gallery-min', current.density === 'compact' ? '112px' : '160px');
    root.style.setProperty('--cgw-layout-gap', current.density === 'compact' ? 'var(--sp-1)' : 'var(--sp-2)');
    window.__cgwLayout = server;
  }
  function save() {
    apply();
    try { localStorage.setItem(KEY, JSON.stringify(current)); } catch (_) {}
  }
  function layoutOp(cmd, args) {
    if (!window.API || typeof window.API.post !== 'function') return Promise.reject(new Error('offline'));
    return window.API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (result) {
      if (!result || result.ok !== true) {
        var err = new Error((result && result.error) || '这次没处理完，列表里的内容都还在');
        err.status = result && result.status;
        err.code = result && result.data && result.data.code;
        err.currentVersion = result && result.data && result.data.current_version;
        err.currentLayout = result && result.data && result.data.current;
        throw err;
      }
      return result.data || {};
    });
  }
  function adoptServer(data) {
    if (!data || typeof data !== 'object') return;
    server = {
      layout_version: data.layout_version != null ? data.layout_version : SERVER_DEFAULTS.layout_version,
      components: Array.isArray(data.components) ? data.components : SERVER_DEFAULTS.components,
      grid: Object.assign({}, SERVER_DEFAULTS.grid, data.grid || {})
    };
    var density = server.grid.density === 'compact' ? 'compact' : 'comfortable';
    current.density = density;
    save();
    var panel = document.getElementById('workspaceLayoutPanel');
    if (panel) { panel.remove(); mount(); }
  }
  function loadServer(statusEl) {
    return layoutOp('settings.layout.get', {}).then(function (data) {
      conflict = null;
      adoptServer(data);
      if (statusEl) statusEl.textContent = '布局已保存';
    }).catch(function (err) {
      if (statusEl) statusEl.textContent = '布局未同步，已使用本机保存的设置';
      return null;
    });
  }
  function commit(payload, statusEl, overrideVersion) {
    var body = Object.assign({ layout_version: overrideVersion != null ? overrideVersion : server.layout_version }, payload);
    // 严格只允许 components/grid/layout_version；opacity 等偏好字段绝不进入 payload
    return layoutOp('settings.layout.set', body).then(function (data) {
      conflict = null;
      adoptServer(data);
      if (statusEl) statusEl.textContent = '布局已保存';
    }).catch(function (err) {
      if (err.code === 'E_CONFLICT_VERSION' || err.status === 409) {
        conflict = { version: err.currentVersion, layout: err.currentLayout };
        if (statusEl) statusEl.textContent = '布局刚在别处更新过，先读最新再决定';
      } else {
        if (statusEl) statusEl.textContent = '布局未同步，已使用本机保存的设置';
      }
      return null;
    });
  }
  function mount() {
    var detail = document.getElementById('detailPane');
    if (!detail || document.getElementById('workspaceLayoutPanel')) return;
    var heading = detail.querySelector('h2');
    if (!heading || heading.textContent.indexOf('偏好与平台入口') < 0) return;
    var panel = document.createElement('section');
    panel.id = 'workspaceLayoutPanel';
    panel.className = 'detail-section';
    var h3 = document.createElement('h3'); h3.textContent = '自定义布局'; panel.appendChild(h3);
    var note = document.createElement('p');
    note.className = 'detail-sub';
    note.textContent = '调整项目卡片列数、作品密度与模块显隐；只影响显示，不会改变审核规则。';
    panel.appendChild(note);
    var row = document.createElement('div');
    row.className = 'preference-row';
    var colLabel = document.createElement('label');
    colLabel.textContent = '项目卡片列数';
    var columns = document.createElement('select');
    columns.setAttribute('aria-label', '项目卡片列数');
    [2, 3, 4, 5].forEach(function (n) {
      var option = document.createElement('option');
      option.value = String(n); option.textContent = n + ' 列';
      columns.appendChild(option);
    });
    columns.value = String(current.projectColumns);
    colLabel.appendChild(columns); row.appendChild(colLabel);
    var densityLabel = document.createElement('label');
    densityLabel.textContent = '作品显示密度';
    var density = document.createElement('select');
    density.setAttribute('aria-label', '作品显示密度');
    [['comfortable', '舒适'], ['compact', '紧凑']].forEach(function (pair) {
      var option = document.createElement('option');
      option.value = pair[0]; option.textContent = pair[1]; density.appendChild(option);
    });
    density.value = current.density;
    densityLabel.appendChild(density); row.appendChild(densityLabel);
    panel.appendChild(row);

    var compWrap = document.createElement('div');
    compWrap.className = 'preference-row';
    compWrap.textContent = '模块显隐';
    var compList = document.createElement('div');
    compList.className = 'backup-categories';
    server.components.forEach(function (comp) {
      var btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'tool-btn';
      btn.setAttribute('aria-pressed', comp.visible ? 'true' : 'false');
      btn.textContent = comp.id;
      btn.addEventListener('click', function () {
        comp.visible = !comp.visible;
        btn.setAttribute('aria-pressed', comp.visible ? 'true' : 'false');
        commit({ components: server.components }, status);
      });
      compList.appendChild(btn);
    });
    compWrap.appendChild(compList);
    panel.appendChild(compWrap);

    var actions = document.createElement('div');
    actions.className = 'backup-actions';
    var reset = document.createElement('button');
    reset.type = 'button'; reset.className = 'tool-btn'; reset.textContent = '恢复默认布局';
    actions.appendChild(reset);
    var reload = document.createElement('button');
    reload.type = 'button'; reload.className = 'tool-btn'; reload.textContent = '读取最新布局';
    actions.appendChild(reload);
    panel.appendChild(actions);
    var status = document.createElement('p');
    status.className = 'detail-sub'; status.setAttribute('role', 'status');
    status.textContent = '当前布局已保存'; panel.appendChild(status);
    var conflictBar = document.createElement('div');
    conflictBar.className = 'backup-actions'; conflictBar.hidden = true;
    var useLatest = document.createElement('button');
    useLatest.type = 'button'; useLatest.className = 'tool-btn'; useLatest.textContent = '读取最新布局';
    useLatest.addEventListener('click', function () {
      conflictBar.hidden = true;
      loadServer(status);
    });
    var overwrite = document.createElement('button');
    overwrite.type = 'button'; overwrite.className = 'tool-btn'; overwrite.textContent = '覆盖为新布局';
    overwrite.addEventListener('click', function () {
      conflictBar.hidden = true;
      if (!conflict) return;
      commit({ components: server.components, grid: server.grid }, status, conflict.version);
    });
    conflictBar.appendChild(useLatest); conflictBar.appendChild(overwrite);
    panel.appendChild(conflictBar);

    columns.addEventListener('change', function () {
      current.projectColumns = Number(columns.value); save(); status.textContent = '布局已保存';
    });
    density.addEventListener('change', function () {
      current.density = density.value === 'compact' ? 'compact' : 'comfortable';
      save(); status.textContent = '布局已保存';
      commit({ grid: server.grid }, status);
    });
    reset.addEventListener('click', function () {
      current = Object.assign({}, DEFAULTS);
      columns.value = String(current.projectColumns); density.value = current.density;
      save();
      if (window.API && typeof window.API.post === 'function') {
        layoutOp('settings.layout.reset', { layout_version: server.layout_version }).then(function (data) {
          conflict = null;
          adoptServer(data);
          status.textContent = '已恢复默认布局';
        }).catch(function () {
          status.textContent = '布局未同步，已使用本机保存的设置';
        });
      } else status.textContent = '已恢复默认布局';
    });
    reload.addEventListener('click', function () { loadServer(status); });
    detail.appendChild(panel);
  }
  function installStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var style = document.createElement('style');
    style.id = STYLE_ID;
    // 列数由断点锁死（>768px 4 列，<=768px 3 列）；此处只提供密度与项目列数变量
    style.textContent = '.project-grid{grid-template-columns:repeat(var(--cgw-project-columns,3),minmax(0,1fr))!important;gap:var(--cgw-layout-gap,var(--sp-2))!important}@media(max-width:600px){.project-grid{grid-template-columns:repeat(2,minmax(0,1fr))!important}}';
    document.head.appendChild(style);
  }
  function start() {
    installStyle(); apply();
    var detail = document.getElementById('detailPane');
    if (detail) {
      new MutationObserver(mount).observe(detail, { childList: true, subtree: true });
      mount();
    }
    loadServer(null);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}());
