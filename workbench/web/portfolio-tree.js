/* 作品集树（ADR-003）：组织层读 portfolio.tree.get，写 portfolio.node.*，
 * 每次写成功后重新执行 tree.get 回读再渲染 DOM；项目/批次真实展示字段仍来自
 * /api/projects 与 /api/batches，空态只呈现真实记录，不注入假数据。 */
(function () {
  'use strict';
  var PANEL_ID = 'portfolioTreePanel';
  var SVG_NS = 'http://www.w3.org/2000/svg';
  var treeState = { nodes: [], projects: [], batches: [], loading: false, error: '', status: '' };

  function make(tag, attrs, value) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (value != null) n.textContent = value;
    return n;
  }
  function iconNode(name) {
    var d = window.CGW_ICONS && window.CGW_ICONS[name];
    if (!d) return null;
    var svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'ico');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke-width', '1.8');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    var path = document.createElementNS(SVG_NS, 'path');
    path.setAttribute('d', d);
    svg.appendChild(path);
    return svg;
  }
  function op(cmd, args) {
    return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (result) {
      if (!result || result.ok !== true) {
        var err = new Error((result && result.error) || '这次没处理完，列表里的内容都还在');
        err.code = result && result.data && result.data.code;
        throw err;
      }
      return result.data || {};
    });
  }
  function treeGet() {
    return op('portfolio.tree.get', { include_deleted: true }).then(function (data) {
      treeState.nodes = Array.isArray(data.nodes) ? data.nodes : [];
      return treeState.nodes;
    });
  }
  function friendlyError(err) {
    var code = err && err.code;
    if (code === 'E_CYCLE') return '不能把目录移进它自己的子目录';
    if (code === 'E_PARENT_MISMATCH' || code === 'E_INVALID_TYPE' || code === 'E_INVALID_REF') return '这个位置不能放这类内容';
    if (code === 'E_CONFLICT_VERSION') return '内容刚在别处更新过，先读最新再决定';
    return '这次没处理完，列表里的内容都还在';
  }
  function refreshTree(status) {
    treeState.status = status || '';
    return treeGet().then(function () { renderTreeBody(); }).catch(function () {
      treeState.error = '没打开成功，检查一下服务是否在运行';
      treeState.status = '';
      renderTreeBody();
    });
  }
  function buildMediaIndex() {
    var byProject = Object.create(null);
    treeState.batches.forEach(function (batch) {
      var key = String(batch.project_id || batch.project || '');
      (byProject[key] || (byProject[key] = [])).push(batch);
    });
    return byProject;
  }
  function lightboxItemsFor(batch, mediaEntries, project) {
    return mediaEntries.map(function (m) {
      return Object.assign({}, m, {
        url: m.url || m.src || m.path || m.preview_url || '',
        name: m.name || m.filename || '',
        batch: batch.name || batch.id || '',
        batchId: batch.id || '',
        mediaId: m._media_id || m.media_id || m.id || m.file_id || '',
        projectId: project ? project.id : (batch.project_id || batch.project || ''),
        reviewStatus: m.review_status || 'unreviewed',
        deletedAt: m.deleted_at || '',
        mediaKind: String(m.type || m.media_type || '').toLowerCase()
      });
    });
  }
  function actionButton(label, icon, onClick, disabled) {
    var b = make('button', { type: 'button', class: 'tool-btn' }, label);
    var ico = iconNode(icon);
    if (ico) b.insertBefore(ico, b.firstChild);
    if (disabled) b.disabled = true;
    b.addEventListener('click', onClick);
    return b;
  }
  function renderNode(node, byProject, depth) {
    var row = make('div', { class: 'preference-row', 'data-node-id': node.id, 'data-node-type': node.node_type });
    row.style.paddingLeft = (depth * 12) + 'px';
    var title = make('span', {}, (node.name || '未命名') + ' · ' + node.node_type);
    if (node.deleted_at) title.textContent += '（已删除）';
    row.appendChild(title);
    var acts = make('span', { class: 'backup-actions' });
    if (!node.deleted_at) {
      acts.appendChild(actionButton('重命名', 'edit', function () {
        var name = window.prompt('新名称', node.name || '');
        if (!name || !name.trim()) return;
        op('portfolio.node.rename', { id: node.id, name: name.trim(), version: node.version })
          .then(function () { return refreshTree('已保存'); })
          .catch(function (err) { treeState.status = friendlyError(err); renderTreeBody(); });
      }));
      if (node.node_type === 'collection' || node.node_type === 'project' || node.node_type === 'batch') {
        acts.appendChild(actionButton('移动', 'move', function () {
          var target = window.prompt('目标目录 ID（留空表示顶层）', node.parent_id || '');
          if (target == null) return;
          op('portfolio.node.move', { id: node.id, parent_id: target.trim() || null, version: node.version })
            .then(function () { return refreshTree('已保存'); })
            .catch(function (err) { treeState.status = friendlyError(err); renderTreeBody(); });
        }));
      }
      acts.appendChild(actionButton('排序', 'sort', function () {
        var order = window.prompt('排序值', String(node.sort_order || 0));
        if (order == null) return;
        op('portfolio.node.reorder', { items: [{ id: node.id, sort_order: Number(order), version: node.version }] })
          .then(function () { return refreshTree('已保存'); })
          .catch(function (err) { treeState.status = friendlyError(err); renderTreeBody(); });
      }));
      acts.appendChild(actionButton('删除', 'trash', function () {
        op('portfolio.node.soft_delete', { id: node.id, version: node.version })
          .then(function () { return refreshTree('已移到回收站'); })
          .catch(function (err) { treeState.status = friendlyError(err); renderTreeBody(); });
      }));
    } else {
      acts.appendChild(actionButton('恢复', 'restore', function () {
        op('portfolio.node.restore', { id: node.id, version: node.version })
          .then(function () { return refreshTree('已恢复'); })
          .catch(function (err) { treeState.status = friendlyError(err); renderTreeBody(); });
      }));
    }
    row.appendChild(acts);
    return row;
  }
  function renderTreeBody(body) {
    body = body || document.getElementById('portfolioTreeBody');
    if (!body) return;
    body.replaceChildren();
    var toolRow = make('div', { class: 'backup-actions' });
    toolRow.appendChild(actionButton('新建目录', 'plus', function () {
      var name = window.prompt('目录名称');
      if (!name || !name.trim()) return;
      op('portfolio.node.create', { node_type: 'collection', name: name.trim() })
        .then(function () { return refreshTree('已保存'); })
        .catch(function (err) { treeState.status = friendlyError(err); renderTreeBody(); });
    }));
    toolRow.appendChild(actionButton('读取最新', 'refresh', function () { refreshTree('已保存'); }));
    body.appendChild(toolRow);
    var status = make('p', { class: 'detail-sub', role: 'status' }, treeState.status || '');
    body.appendChild(status);
    if (treeState.error) {
      var errRow = make('p', { class: 'state state-error' }, treeState.error);
      errRow.appendChild(actionButton('再试一次', 'refresh', function () { refreshTree(''); }));
      body.appendChild(errRow);
      return;
    }
    var visible = treeState.nodes.filter(function (n) { return !n.deleted_at || treeState.showDeleted; });
    if (!visible.length) {
      body.appendChild(make('p', { class: 'detail-sub' }, '还没有目录，先建一个'));
      return;
    }
    var byProject = buildMediaIndex();
    visible.forEach(function (node) { body.appendChild(renderNode(node, byProject, 0)); });
    // 真实项目/批次引用区：继续消费 /api/projects 与 /api/batches 展示可点开的作品
    if (!treeState.projects.length) return;
    treeState.projects.forEach(function (project) {
      var pDetails = make('details', {});
      pDetails.appendChild(make('summary', {}, (project.name || project.id || '未命名项目') + ' · 项目'));
      var batches = (byProject[String(project.id)] || []);
      if (!batches.length) pDetails.appendChild(make('p', { class: 'detail-sub' }, '暂无批次'));
      batches.forEach(function (batch) {
        var bDetails = make('details', {});
        var entries = mediaItems(batch);
        bDetails.appendChild(make('summary', {}, (batch.name || batch.id || '未命名批次') + ' · ' + entries.length + ' 项作品'));
        var lbItems = lightboxItemsFor(batch, entries, project);
        entries.forEach(function (raw, index) {
          var item = typeof raw === 'string' ? { url: raw } : raw;
          if (!item || typeof item !== 'object') return;
          var url = item.url || item.src || item.path || item.preview_url || '';
          var isVideo = /video/i.test(String(item.type || item.media_type || '')) || /\.(mp4|webm|mov|m4v)(\?|$)/i.test(url);
          var label = item.name || item.filename || ('作品 ' + (index + 1));
          var button = make('button', { type: 'button', class: 'tool-btn' }, (isVideo ? '视频 · ' : '图片 · ') + label);
          if (iconNode(isVideo ? 'video' : 'image')) button.insertBefore(iconNode(isVideo ? 'video' : 'image'), button.firstChild);
          button.addEventListener('click', function () {
            var selected = lbItems.findIndex(function (m) { return m.url === url; });
            if (selected >= 0 && typeof window.openLightbox === 'function') window.openLightbox(lbItems, selected);
            else if (typeof window.openProject === 'function') window.openProject(project);
          });
          bDetails.appendChild(button);
        });
        pDetails.appendChild(bDetails);
      });
      body.appendChild(pDetails);
    });
  }
  function mediaItems(batch) {
    var raw = batch.media || batch.images || batch.thumbs || batch.shots || [];
    return Array.isArray(raw) ? raw : [];
  }
  function loadTree() {
    var list = document.getElementById('listPane');
    var title = document.getElementById('viewTitle');
    if (!list || !title || title.textContent.indexOf('项目') < 0 ||
        document.getElementById(PANEL_ID)) return;
    var panel = make('section', { id: PANEL_ID, class: 'detail-section' });
    panel.appendChild(make('h3', {}, '作品集树'));
    panel.appendChild(make('p', { class: 'detail-sub' }, '按目录、项目、批次与作品整理；点击作品可进入现有灯箱审核。'));
    var body = make('div', { id: 'portfolioTreeBody' });
    body.textContent = '正在读取项目与批次…';
    panel.appendChild(body);
    list.appendChild(panel);
    treeState.error = '';
    Promise.all([
      API.get('/api/projects'),
      API.get('/api/batches')
    ]).then(function (results) {
      treeState.projects = results[0] && results[0].items || [];
      treeState.batches = results[1] && results[1].items || [];
      return refreshTree('');
    }).catch(function (error) {
      treeState.error = '没打开成功，检查一下服务是否在运行';
      treeState.status = '';
      renderTreeBody(body);
    });
  }
  var observer = new MutationObserver(loadTree);
  function start() {
    var list = document.getElementById('listPane');
    if (!list) return;
    observer.observe(list, { childList: true, subtree: true });
    loadTree();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}());
