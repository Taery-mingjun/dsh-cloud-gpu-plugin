/* Signed creative capability package importer. Loaded independently from the main UI. */
(function () {
  'use strict';
  var PANEL_ID = 'capabilityPackagePanel';
  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    if (text != null) node.textContent = text;
    return node;
  }
  function status(panel, message, isError) {
    var node = panel.querySelector('[data-package-status]');
    if (!node) return;
    node.textContent = message || '';
    node.style.color = isError ? 'var(--err)' : 'var(--text-2)';
  }
  function op(cmd, args) {
    return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (result) {
      if (!result || result.ok !== true) throw new Error((result && result.error) || '操作未确认');
      return result.data || {};
    });
  }
  function renderList(panel) {
    var list = panel.querySelector('[data-package-list]');
    list.textContent = '正在读取已安装能力包…';
    return op('capability.package.list', {}).then(function (data) {
      list.replaceChildren();
      var items = Array.isArray(data.items) ? data.items : [];
      if (!items.length) {
        list.textContent = '尚无已安装能力包。';
        return;
      }
      items.forEach(function (item) {
        var row = el('div', { class: 'field' });
        row.appendChild(el('strong', {}, item.title || item.package_id || '未命名能力包'));
        row.appendChild(el('div', { class: 'field-value' },
          (item.package_id || '') + ' · ' + (item.package_version || '') +
          ' · ' + (item.signature_verified ? '签名已验证' : '签名状态未知')));
        list.appendChild(row);
      });
    }).catch(function (error) {
      list.textContent = '读取失败：' + error.message;
    });
  }
  function importPackage(panel, pkg) {
    if (!pkg || typeof pkg !== 'object' || !pkg.manifest || !pkg.capability) {
      status(panel, '文件格式不正确：需要包含 manifest 和 capability 的 JSON 能力包。', true);
      return;
    }
    var button = panel.querySelector('[data-package-import]');
    button.disabled = true;
    status(panel, '正在验证签名、内容摘要和隐私声明…');
    op('capability.package.import', { package: pkg }).then(function (result) {
      status(panel, '导入成功：' + result.package_id + ' · ' + result.package_version + '（签名已验证）');
      return renderList(panel);
    }).catch(function (error) {
      status(panel, '导入失败：' + error.message, true);
    }).finally(function () { button.disabled = false; });
  }
  function mount() {
    var detail = document.getElementById('detailPane');
    if (!detail || document.getElementById(PANEL_ID)) return;
    var heading = detail.querySelector('h2');
    if (!heading || heading.textContent.indexOf('偏好与平台入口') < 0) return;
    var panel = el('section', { id: PANEL_ID, class: 'detail-section' });
    panel.appendChild(el('h3', {}, '能力包'));
    panel.appendChild(el('p', { class: 'detail-sub' },
      '导入公开创作能力包。只接受可信发布者签名、内容摘要和隐私声明均通过验证的 JSON 包；不会导入私人提示词或用户工作流正文。'));
    var actions = el('div', { class: 'review-actions' });
    var file = el('input', { type: 'file', accept: '.json,application/json', 'aria-label': '选择能力包 JSON 文件' });
    file.style.maxWidth = '100%';
    var importButton = el('button', { type: 'button', class: 'tool-btn', 'data-package-import': '' }, '导入所选能力包');
    importButton.disabled = true;
    var sampleButton = el('button', { type: 'button', class: 'tool-btn' }, '导入已签名示例包');
    var refreshButton = el('button', { type: 'button', class: 'tool-btn' }, '刷新列表');
    actions.appendChild(file);
    actions.appendChild(importButton);
    actions.appendChild(sampleButton);
    actions.appendChild(refreshButton);
    panel.appendChild(actions);
    panel.appendChild(el('p', { 'data-package-status': '', role: 'status', 'aria-live': 'polite' },
      '请选择 JSON 能力包，或先导入随软件提供的已签名示例包。'));
    panel.appendChild(el('h3', { class: 'settings-section-title' }, '已安装能力包'));
    panel.appendChild(el('div', { 'data-package-list': '' }));
    detail.appendChild(panel);
    var selected = null;
    file.addEventListener('change', function () {
      selected = null;
      importButton.disabled = true;
      if (!file.files || !file.files[0]) return;
      if (file.files[0].size > 900 * 1024) {
        status(panel, '能力包文件过大：当前导入上限为 900 KB。', true);
        return;
      }
      var reader = new FileReader();
      reader.onload = function () {
        try {
          selected = JSON.parse(String(reader.result || ''));
          importButton.disabled = false;
          status(panel, '文件已读取。点击“导入所选能力包”后才会执行签名验证和安装。');
        } catch (_) {
          status(panel, 'JSON 文件无法解析。', true);
        }
      };
      reader.onerror = function () { status(panel, '文件读取失败。', true); };
      reader.readAsText(file.files[0], 'utf-8');
    });
    importButton.addEventListener('click', function () {
      if (selected) importPackage(panel, selected);
    });
    sampleButton.addEventListener('click', function () {
      sampleButton.disabled = true;
      status(panel, '正在读取内置示例包…');
      fetch('examples/capability-package-starter.json', { headers: { Accept: 'application/json' } })
        .then(function (response) {
          if (!response.ok) throw new Error('示例包读取失败（HTTP ' + response.status + '）');
          return response.json();
        }).then(function (pkg) { importPackage(panel, pkg); })
        .catch(function (error) { status(panel, error.message, true); })
        .finally(function () { sampleButton.disabled = false; });
    });
    refreshButton.addEventListener('click', function () { renderList(panel); });
    renderList(panel);
  }
  var observer = new MutationObserver(mount);
  function start() {
    var detail = document.getElementById('detailPane');
    if (!detail) return;
    observer.observe(detail, { childList: true, subtree: true });
    mount();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}());
