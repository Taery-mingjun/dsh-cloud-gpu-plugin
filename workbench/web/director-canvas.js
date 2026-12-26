/* Director graph canvas UI backed by studio canvas.nodes/canvas.edit. */
(function () {
  'use strict';
  var PANEL_ID = 'directorCanvasPanel';
  var NS = 'http://www.w3.org/2000/svg';
  function node(tag, attrs, value) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (value != null) n.textContent = value;
    return n;
  }
  function op(cmd, args) {
    return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (r) {
      if (!r || r.ok !== true) throw new Error((r && r.error) || '操作未确认');
      return r.data || {};
    });
  }
  function mount() {
    var title = document.getElementById('viewTitle');
    var list = document.getElementById('listPane');
    if (!title || !list ||
        (title.textContent.indexOf('导演生产') < 0 &&
         title.textContent.indexOf('Production') < 0) ||
        document.getElementById(PANEL_ID)) return;
    var panel = node('section', { id: PANEL_ID, class: 'detail-section' });
    panel.style.marginTop = '28px';
    panel.appendChild(node('h3', {}, '导演画布'));
    panel.appendChild(node('p', { class: 'detail-sub' },
      '可视化管理导演节点与执行关系。节点和连线保存在本机；拖动节点后自动保存。'));
    var controls = node('div', {});
    controls.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0';
    var titleInput = node('input', { type: 'text', maxlength: '80', placeholder: '新节点名称', 'aria-label': '新节点名称' });
    titleInput.style.cssText = 'min-height:40px;min-width:180px;padding:0 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg-0);color:var(--text-0)';
    var add = node('button', { type: 'button', class: 'tool-btn' }, '添加节点');
    var from = node('select', { 'aria-label': '连线起点' });
    var to = node('select', { 'aria-label': '连线终点' });
    [from, to].forEach(function (s) {
      s.style.cssText = 'min-height:40px;max-width:180px;padding:0 8px;border:1px solid var(--line);border-radius:8px;background:var(--bg-0);color:var(--text-0)';
    });
    var connect = node('button', { type: 'button', class: 'tool-btn' }, '连接节点');
    var refresh = node('button', { type: 'button', class: 'tool-btn' }, '刷新画布');
    controls.appendChild(titleInput); controls.appendChild(add);
    controls.appendChild(from); controls.appendChild(to);
    controls.appendChild(connect); controls.appendChild(refresh);
    panel.appendChild(controls);
    var message = node('p', { role: 'status', 'aria-live': 'polite' }, '');
    message.style.color = 'var(--text-2)';
    panel.appendChild(message);
    var viewport = node('div', {});
    viewport.style.cssText = 'overflow:auto;border:1px solid var(--line);border-radius:12px;background:var(--bg-0);max-width:100%';
    var board = node('div', {});
    board.style.cssText = 'position:relative;width:1000px;height:520px;background-image:linear-gradient(var(--line-soft) 1px,transparent 1px),linear-gradient(90deg,var(--line-soft) 1px,transparent 1px);background-size:24px 24px';
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 1000 520');
    svg.setAttribute('width', '1000'); svg.setAttribute('height', '520');
    svg.style.cssText = 'position:absolute;inset:0;pointer-events:none;overflow:visible';
    var defs = document.createElementNS(NS, 'defs');
    var marker = document.createElementNS(NS, 'marker');
    marker.setAttribute('id', 'directorCanvasArrow'); marker.setAttribute('markerWidth', '8');
    marker.setAttribute('markerHeight', '8'); marker.setAttribute('refX', '6');
    marker.setAttribute('refY', '3'); marker.setAttribute('orient', 'auto');
    var arrow = document.createElementNS(NS, 'path');
    arrow.setAttribute('d', 'M0,0 L0,6 L7,3 z'); arrow.setAttribute('fill', 'currentColor');
    marker.appendChild(arrow); defs.appendChild(marker); svg.appendChild(defs);
    board.appendChild(svg); viewport.appendChild(board); panel.appendChild(viewport);
    var edgeList = node('div', { class: 'field' });
    panel.appendChild(edgeList);
    list.appendChild(panel);
    var state = { nodes: [], edges: [], busy: false };
    function say(text, error) { message.textContent = text || ''; message.style.color = error ? 'var(--err)' : 'var(--text-2)'; }
    function option(select, value, label) { select.appendChild(node('option', { value: value }, label)); }
    function draw() {
      Array.prototype.slice.call(board.querySelectorAll('.canvas-node')).forEach(function (n) { n.remove(); });
      Array.prototype.slice.call(svg.querySelectorAll('line')).forEach(function (n) { n.remove(); });
      [from, to].forEach(function (s) { s.replaceChildren(); option(s, '', '选择节点'); });
      state.nodes.forEach(function (n) {
        option(from, n.id, n.title || n.id); option(to, n.id, n.title || n.id);
      });
      state.edges.forEach(function (edge) {
        var a = state.nodes.find(function (n) { return n.id === edge.from; });
        var b = state.nodes.find(function (n) { return n.id === edge.to; });
        if (!a || !b) return;
        var line = document.createElementNS(NS, 'line');
        line.setAttribute('x1', Number(a.x || 0) + 82); line.setAttribute('y1', Number(a.y || 0) + 36);
        line.setAttribute('x2', Number(b.x || 0) + 82); line.setAttribute('y2', Number(b.y || 0) + 36);
        line.setAttribute('stroke', 'currentColor'); line.setAttribute('stroke-width', '2');
        line.setAttribute('marker-end', 'url(#directorCanvasArrow)'); svg.appendChild(line);
      });
      state.nodes.forEach(function (item) {
        var card = node('div', { class: 'canvas-node', tabindex: '0', role: 'group', 'aria-label': item.title || item.id });
        card.style.cssText = 'position:absolute;left:' + Math.max(0, Number(item.x) || 0) + 'px;top:' + Math.max(0, Number(item.y) || 0) + 'px;width:164px;min-height:72px;padding:10px;border:1px solid var(--accent);border-radius:10px;background:var(--panel);color:var(--text-0);box-shadow:0 5px 16px rgba(0,0,0,.14);cursor:grab;z-index:2;touch-action:none';
        card.appendChild(node('strong', {}, item.title || item.id));
        card.appendChild(node('div', { class: 'detail-sub' }, (item.kind || item.type || '节点') + ' · ' + item.id));
        var remove = node('button', { type: 'button', class: 'tool-btn', 'aria-label': '删除节点 ' + (item.title || item.id) }, '删除');
        remove.style.cssText = 'min-height:28px;margin-top:6px;padding:0 8px;font-size:12px';
        remove.addEventListener('click', function (event) {
          event.stopPropagation();
          if (!window.confirm('删除该节点及关联连线？')) return;
          op('canvas.edit', { op: 'delete', node_id: item.id }).then(load).catch(function (e) { say(e.message, true); });
        });
        card.appendChild(remove);
        var drag = null;
        card.addEventListener('pointerdown', function (event) {
          if (event.target === remove) return;
          drag = { x: event.clientX, y: event.clientY, left: Number(item.x) || 0, top: Number(item.y) || 0 };
          card.setPointerCapture(event.pointerId);
        });
        card.addEventListener('pointermove', function (event) {
          if (!drag) return;
          card.style.left = Math.max(0, Math.min(820, drag.left + event.clientX - drag.x)) + 'px';
          card.style.top = Math.max(0, Math.min(440, drag.top + event.clientY - drag.y)) + 'px';
        });
        card.addEventListener('pointerup', function () {
          if (!drag) return;
          var x = parseInt(card.style.left, 10), y = parseInt(card.style.top, 10);
          drag = null;
          if (x === Number(item.x || 0) && y === Number(item.y || 0)) return;
          op('canvas.edit', { op: 'update', node_id: item.id, x: x, y: y })
            .then(load).catch(function (e) { say('节点位置保存失败：' + e.message, true); });
        });
        board.appendChild(card);
      });
      edgeList.replaceChildren(node('strong', {}, '连线'));
      if (!state.edges.length) edgeList.appendChild(node('p', {}, '暂无连线。'));
      state.edges.forEach(function (edge) {
        var a = state.nodes.find(function (n) { return n.id === edge.from; });
        var b = state.nodes.find(function (n) { return n.id === edge.to; });
        var row = node('div', {}, (a && a.title || edge.from) + ' → ' + (b && b.title || edge.to));
        var remove = node('button', { type: 'button', class: 'tool-btn' }, '断开');
        remove.style.cssText = 'min-height:28px;margin-left:10px;padding:0 8px;font-size:12px';
        remove.addEventListener('click', function () {
          op('canvas.edit', { op: 'disconnect', edge_id: edge.id }).then(load).catch(function (e) { say(e.message, true); });
        });
        row.appendChild(remove); edgeList.appendChild(row);
      });
    }
    function load() {
      say('正在读取画布…');
      return op('canvas.nodes', {}).then(function (data) {
        state.nodes = Array.isArray(data.nodes) ? data.nodes : [];
        state.edges = Array.isArray(data.edges) ? data.edges : [];
        draw(); say(state.nodes.length + ' 个节点 · ' + state.edges.length + ' 条连线 · 已从本机状态读取');
      }).catch(function (e) { say('画布读取失败：' + e.message, true); });
    }
    add.addEventListener('click', function () {
      var title = titleInput.value.trim();
      if (!title) { say('请先填写节点名称。', true); titleInput.focus(); return; }
      var index = state.nodes.length;
      op('canvas.edit', { op: 'add', type: 'workflow', kind: 'director', x: 30 + (index % 4) * 220,
        y: 30 + Math.floor(index / 4) * 120, node: { title: title, data: {} } })
        .then(function () { titleInput.value = ''; return load(); })
        .catch(function (e) { say('添加节点失败：' + e.message, true); });
    });
    connect.addEventListener('click', function () {
      if (!from.value || !to.value || from.value === to.value) { say('请选择两个不同的节点。', true); return; }
      op('canvas.edit', { op: 'connect', from: from.value, to: to.value })
        .then(load).catch(function (e) { say('连线失败：' + e.message, true); });
    });
    refresh.addEventListener('click', load);
    load();
  }
  var observer = new MutationObserver(mount);
  function start() {
    var list = document.getElementById('listPane');
    if (!list) return;
    observer.observe(list, { childList: true, subtree: true });
    mount();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}());
