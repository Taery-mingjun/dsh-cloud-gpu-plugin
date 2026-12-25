/* 云GPU开发工作台 · 关于/帮助/检查更新/退出单一入口（DESKTOP-DELIVERY-SPEC §3.5.1）
 * 单一真源：window.CGWAboutMenu.mount(anchorId) 动态注入 #aboutDialog。
 * 图标复用 window.CGW.icon('close') / CGW.hydrate，零 emoji、零新增图标。
 * 仅消费 window.pywebview.api 三个零参方法，不发任何网络请求。
 */
'use strict';

(function () {
  var DIALOG_ID = 'aboutDialog';
  var ANCHOR_ID = 'aboutBtn';
  var DEFAULT_VERSION = '0.0.1';
  var UPDATE_LINES = ['当前是内测版，暂无在线更新', '新版本请向维护者获取'];
  var HELP_LINES = [
    '从桌面或开始菜单打开，关闭窗口会缩到托盘',
    '右键托盘图标可打开、检查更新或退出'
  ];

  var state = {
    anchorId: ANCHOR_ID,
    dialog: null,
    status: null,
    signature: null,
    version: null,
    quit: null,
    close: null,
    checkUpdate: null,
    mounted: false
  };

  function hasApi() {
    return !!(window.pywebview && window.pywebview.api);
  }

  function callApi(name) {
    var api = window.pywebview && window.pywebview.api;
    if (!api || typeof api[name] !== 'function') return Promise.resolve(null);
    try {
      return Promise.resolve(api[name]());
    } catch (_) {
      return Promise.resolve(null);
    }
  }

  // 边界校验：只信任 desktopAbout()/desktopCheckUpdate() 的字段类型，不回显内部术语
  function readAbout(data) {
    var version = (data && typeof data.version === 'string' && /^\d+(?:\.\d+)*$/.test(data.version))
      ? data.version : DEFAULT_VERSION;
    var channel = data && typeof data.channel === 'string' ? data.channel : 'beta';
    var signed = data && typeof data.signed === 'boolean' ? data.signed : undefined;
    if (signed === undefined && data && typeof data.signature === 'string') {
      signed = data.signature.indexOf('SIGNED_') === 0;
    }
    return {
      version: version,
      edition: channel === 'stable' ? '正式版' : '内测版',
      signed: signed
    };
  }

  function renderAbout(data) {
    var about = readAbout(data);
    state.version.textContent = '版本 ' + about.version + ' · ' + about.edition;
    state.signature.hidden = about.signed !== false;
  }

  function renderUpdate(data) {
    var lines = UPDATE_LINES;
    if (data && typeof data.message === 'string' && data.message.indexOf(UPDATE_LINES[0]) === 0) {
      var parts = data.message.split('｜');
      if (parts.length >= 2 && parts[1].indexOf(UPDATE_LINES[1]) === 0) lines = [parts[0], parts[1]];
    }
    state.status.textContent = '';
    lines.forEach(function (line, index) {
      if (index) state.status.appendChild(document.createElement('br'));
      state.status.appendChild(document.createTextNode(line));
    });
    state.status.hidden = false;
  }

  function syncDesktop() {
    state.quit.hidden = !hasApi();
    if (!hasApi()) return;
    callApi('desktopAbout').then(renderAbout);
  }

  function focusables() {
    return Array.prototype.slice.call(
      state.dialog.querySelectorAll('button:not([hidden]), summary, a[href]')
    ).filter(function (el) { return el.offsetParent !== null || el === document.activeElement; });
  }

  function open(options) {
    if (!state.mounted) mount(state.anchorId);
    var dialog = state.dialog;
    if (!dialog) return;
    dialog.hidden = false;
    syncDesktop();
    var focusTarget = state.close;
    if (options && options.checkUpdate) {
      checkUpdate();
      focusTarget = state.checkUpdate;
    }
    if (focusTarget && typeof focusTarget.focus === 'function') focusTarget.focus();
  }

  function close() {
    if (!state.dialog) return;
    state.dialog.hidden = true;
    var anchor = document.getElementById(state.anchorId);
    if (anchor && typeof anchor.focus === 'function') anchor.focus();
  }

  function checkUpdate() {
    if (!state.dialog) return;
    if (hasApi()) callApi('desktopCheckUpdate').then(renderUpdate);
    else renderUpdate(null);
  }

  function quit() {
    if (!hasApi()) return;
    callApi('desktopQuit');
  }

  function buildDialog() {
    var dialog = document.createElement('div');
    dialog.id = DIALOG_ID;
    dialog.className = 'cgw-about-dialog';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', '关于与帮助');
    dialog.hidden = true;
    dialog.innerHTML =
      '<div class="cgw-about-card">' +
        '<div class="cgw-about-head">' +
          '<h2 class="cgw-about-title" id="aboutTitle">关于云GPU工作台</h2>' +
          '<button type="button" class="cgw-about-btn cgw-about-close" id="aboutClose" aria-label="关闭"></button>' +
        '</div>' +
        '<div class="cgw-about-body">' +
          '<p class="cgw-about-line" id="aboutVersion">版本 ' + DEFAULT_VERSION + ' · 内测版</p>' +
          '<p class="cgw-about-line" id="aboutLicense">免费软件，非商用授权</p>' +
          '<p class="cgw-about-note" id="aboutSignature" hidden>未签名内测包，Windows 可能提示未知发布者</p>' +
          '<details class="cgw-about-help">' +
            '<summary>使用帮助</summary>' +
            '<p>' + HELP_LINES[0] + '</p>' +
            '<p>' + HELP_LINES[1] + '</p>' +
          '</details>' +
          '<p class="cgw-about-status" id="aboutUpdateStatus" role="status" aria-live="polite" hidden></p>' +
        '</div>' +
        '<div class="cgw-about-actions">' +
          '<button type="button" class="cgw-about-btn cgw-about-btn-primary" id="aboutCheckUpdate">检查更新</button>' +
          '<button type="button" class="cgw-about-btn" id="aboutQuit" hidden>退出工作台</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(dialog);
    return dialog;
  }

  function mount(anchorId) {
    state.anchorId = anchorId || ANCHOR_ID;
    if (state.mounted && document.getElementById(DIALOG_ID)) return window.CGWAboutMenu;
    var dialog = document.getElementById(DIALOG_ID) || buildDialog();
    state.dialog = dialog;
    state.status = document.getElementById('aboutUpdateStatus');
    state.signature = document.getElementById('aboutSignature');
    state.version = document.getElementById('aboutVersion');
    state.quit = document.getElementById('aboutQuit');
    state.close = document.getElementById('aboutClose');
    state.checkUpdate = document.getElementById('aboutCheckUpdate');

    // 关闭按钮复用 22 枚真源中的 close，禁止新增图标或 emoji
    if (window.CGW && typeof window.CGW.icon === 'function') {
      state.close.innerHTML = window.CGW.icon('close') + '<span>关闭</span>';
    } else {
      state.close.textContent = '关闭';
    }
    if (window.CGW && typeof window.CGW.hydrate === 'function') window.CGW.hydrate(dialog);

    var anchor = document.getElementById(state.anchorId);
    if (anchor) anchor.addEventListener('click', function () { open(); });
    state.close.addEventListener('click', close);
    state.checkUpdate.addEventListener('click', checkUpdate);
    state.quit.addEventListener('click', quit);
    dialog.addEventListener('click', function (e) { if (e.target === dialog) close(); });
    if (!state.keyBound) {
      state.keyBound = true;
      document.addEventListener('keydown', function (e) {
        if (state.dialog.hidden) return;
        if (e.key === 'Escape') {
          e.preventDefault();
          close();
          return;
        }
        if (e.key === 'Tab') {
          var list = focusables();
          if (!list.length) return;
          var first = list[0];
          var last = list[list.length - 1];
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }
      });
    }

    state.mounted = true;
    window.addEventListener('pywebviewready', syncDesktop);
    syncDesktop();
    return window.CGWAboutMenu;
  }

  window.CGWAboutMenu = {
    mount: mount,
    open: open,
    close: close,
    checkUpdate: checkUpdate
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { mount(ANCHOR_ID); });
  else mount(ANCHOR_ID);
}());
