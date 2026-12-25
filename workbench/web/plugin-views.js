/* Safe declarative plugin views. Plugin manifests supply schemas, never executable UI code. */
(function () {
  'use strict';
  var PANEL_ID = 'pluginViewsPanel';
  function make(tag, attrs, value) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (value != null) n.textContent = value;
    return n;
  }
  function op(cmd, args) {
    return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (r) {
      if (!r || r.ok !== true) throw new Error((r && r.error) || '插件操作未确认');
      return r.data || {};
    });
  }
  function render(panel, addons) {
    var host = panel.querySelector('[data-plugin-view-list]');
    host.replaceChildren();
    var views = [];
    (addons || []).forEach(function (addon) {
      (addon.views || []).forEach(function (view) {
        views.push({ addon: addon, view: view });
      });
    });
    if (!views.length) {
      host.textContent = '当前没有已安装且声明了界面视图的插件。插件只能提供受限表单，不允许注入任意 HTML 或 JavaScript。';
      return;
    }
    views.forEach(function (entry) {
      var addon = entry.addon, view = entry.view;
      var card = make('section', { class: 'field' });
      card.appendChild(make('strong', {}, view.title || view.id));
      card.appendChild(make('p', { class: 'detail-sub' }, (addon.name || addon.id) + ' · ' + (view.description || '')));
      var form = make('form', {});
      var controls = {};
      (view.fields || []).forEach(function (field) {
        var label = make('label', { class: 'update-field' }, field.label || field.name);
        var input = field.type === 'textarea' ? make('textarea', { rows: '3' })
          : make('input', { type: field.type === 'number' ? 'number' : field.type === 'boolean' ? 'checkbox' : 'text' });
        input.name = field.name;
        if (field.type === 'boolean') input.checked = field.default === true;
        else if (field.default !== undefined && field.default !== null) input.value = String(field.default);
        if (field.required) input.required = true;
        label.appendChild(input); form.appendChild(label); controls[field.name] = input;
      });
      var submit = make('button', { type: 'submit', class: 'tool-btn' }, '执行插件视图');
      var output = make('pre', { class: 'field-value', role: 'status', 'aria-live': 'polite' }, '');
      output.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;max-height:320px;overflow:auto';
      form.appendChild(submit);
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        var args = {};
        Object.keys(controls).forEach(function (key) {
          var input = controls[key], type = (view.fields.find(function (f) { return f.name === key; }) || {}).type;
          args[key] = type === 'boolean' ? input.checked : type === 'number' ? Number(input.value) : input.value;
        });
        submit.disabled = true; output.textContent = '正在执行…';
        op('addon.call', { op: view.op, args: args }).then(function (data) {
          output.textContent = JSON.stringify(data, null, 2);
        }).catch(function (error) {
          output.textContent = '执行失败：' + error.message;
        }).finally(function () { submit.disabled = false; });
      });
      card.appendChild(form); card.appendChild(output); host.appendChild(card);
    });
  }
  function mount() {
    var detail = document.getElementById('detailPane');
    if (!detail || document.getElementById(PANEL_ID)) return;
    var heading = detail.querySelector('h2');
    if (!heading || heading.textContent.indexOf('偏好与平台入口') < 0) return;
    var panel = make('section', { id: PANEL_ID, class: 'detail-section' });
    panel.appendChild(make('h3', {}, '插件视图'));
    panel.appendChild(make('p', { class: 'detail-sub' },
      '插件通过 addon.json 声明表单字段与操作名称；界面只渲染受限控件，不执行插件提供的脚本或 HTML。'));
    var host = make('div', { 'data-plugin-view-list': '' });
    host.textContent = '正在读取插件视图…'; panel.appendChild(host);
    var refresh = make('button', { type: 'button', class: 'tool-btn' }, '刷新插件视图');
    refresh.addEventListener('click', load);
    panel.appendChild(refresh); detail.appendChild(panel);
    function load() {
      host.textContent = '正在读取插件视图…';
      API.get('/api/agent_spec').then(function (manifest) {
        render(panel, manifest && manifest.installed_addons || []);
      }).catch(function (error) { host.textContent = '读取失败：' + error.message; });
    }
    load();
  }
  function start() {
    var detail = document.getElementById('detailPane');
    if (!detail) return;
    new MutationObserver(mount).observe(detail, { childList: true, subtree: true });
    mount();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}());
