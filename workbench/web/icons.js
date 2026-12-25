/* 云GPU开发工作台 · 唯一内联 SVG 符号集（ADR-001 / DESIGN.md §9.1）
 * 零外部依赖、零 CDN、离线可用；24x24 currentColor 描边，固定 22 枚。
 * 静态 HTML：<button data-icon="settings" aria-label="设置" title="设置">…</button>
 * JS 渲染：CGW.icon('trash', 'ico-sm')
 */
'use strict';

window.CGW_ICONS = {
  'menu':          'M4 7h16M4 12h16M4 17h16',
  'settings':      'M12 3v2.2M12 18.8V21M4.2 7.5l1.9 1.1M17.9 15.4l1.9 1.1M4.2 16.5l1.9-1.1M17.9 8.6l1.9-1.1M3 12h2.2M18.8 12H21M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 1 0 0-7Z',
  'sun':           'M12 5V3M12 21v-2M5 12H3M21 12h-2M6.3 6.3 4.9 4.9M19.1 19.1l-1.4-1.4M17.7 6.3l1.4-1.4M4.9 19.1l1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8Z',
  'moon':          'M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z',
  'device':        'M3 5h12v10H3zM6 18h6M7 15v3M17 8h4v11h-4zM18 16h2',
  'close':         'M6 6l12 12M18 6L6 18',
  'plus':          'M12 5v14M5 12h14',
  'edit':          'M4 20h4l10-10-4-4L4 16v4ZM13.5 6.5l4 4M14 4l2-2a1.4 1.4 0 0 1 2 0l2 2a1.4 1.4 0 0 1 0 2l-2 2',
  'move':          'M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3',
  'sort':          'M7 4v16M7 4L4 7M7 4l3 3M17 20V4M17 20l-3-3M17 20l3-3',
  'trash':         'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6',
  'restore':       'M4 11a8 8 0 1 1 2.3 5.7M4 4v7h7M12 8v4l3 2',
  'check':         'M5 12l4.5 4.5L19 7',
  'alert':         'M12 3 2.5 20h19L12 3ZM12 9v5M12 17h.01',
  'refresh':       'M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7',
  'folder':        'M3 6h6l2 2h10v11H3V6Z',
  'image':         'M3 5h18v14H3V5ZM3 16l5-5 4 4 3-3 6 6M8.5 9.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 1 0 0-3Z',
  'video':         'M3 6h13v12H3V6ZM16 10l5-3v10l-5-3',
  'chevron-left':  'M15 5l-7 7 7 7',
  'chevron-right': 'M9 5l7 7-7 7',
  'download':      'M12 3v12M12 15l-4-4M12 15l4-4M4 19h16',
  'search':        'M10.5 3.5a7 7 0 1 0 0 14 7 7 0 1 0 0-14ZM15.6 15.6 21 21'
};

window.CGW = (function () {
  var SVG_NS = 'http://www.w3.org/2000/svg';
  var SPRITE_ID = 'cgw-icon-sprite';

  function icon(name, cls) {
    var path = window.CGW_ICONS[name];
    if (!path) {
      if (typeof console !== 'undefined' && console.warn) console.warn('CGW.icon: unknown icon name "' + name + '"');
      return '';
    }
    return '<svg class="ico' + (cls ? ' ' + cls : '') + '" xmlns="' + SVG_NS + '"'
      + ' viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.8"'
      + ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
      + '<path d="' + path + '"></path></svg>';
  }

  function hydrate(root) {
    var scope = root || document;
    if (!scope || typeof scope.querySelectorAll !== 'function') return;
    var nodes = scope.querySelectorAll('[data-icon]');
    for (var i = 0; i < nodes.length; i++) {
      var node = nodes[i];
      var name = node.getAttribute('data-icon');
      var markup = icon(name, node.getAttribute('data-icon-class') || '');
      if (markup) node.innerHTML = markup;
    }
  }

  function mountSprite() {
    if (document.getElementById(SPRITE_ID)) {
      hydrate(document.body);
      return;
    }
    var sprite = document.createElementNS(SVG_NS, 'svg');
    sprite.setAttribute('id', SPRITE_ID);
    sprite.setAttribute('hidden', '');
    sprite.setAttribute('aria-hidden', 'true');
    // SVG 元素在部分浏览器不遵循 HTML [hidden] UA 规则，必须显式隐藏，避免撑开 body 顶部
    sprite.style.display = 'none';
    Object.keys(window.CGW_ICONS).forEach(function (name) {
      var symbol = document.createElementNS(SVG_NS, 'symbol');
      symbol.setAttribute('id', 'cgw-i-' + name);
      symbol.setAttribute('viewBox', '0 0 24 24');
      symbol.setAttribute('stroke', 'currentColor');
      symbol.setAttribute('fill', 'none');
      symbol.setAttribute('stroke-width', '1.8');
      symbol.setAttribute('stroke-linecap', 'round');
      symbol.setAttribute('stroke-linejoin', 'round');
      var path = document.createElementNS(SVG_NS, 'path');
      path.setAttribute('d', window.CGW_ICONS[name]);
      symbol.appendChild(path);
      sprite.appendChild(symbol);
    });
    if (document.body && document.body.firstChild) document.body.insertBefore(sprite, document.body.firstChild);
    else if (document.body) document.body.appendChild(sprite);
    hydrate(document.body);
  }

  return { mountSprite: mountSprite, icon: icon, hydrate: hydrate };
}());

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', window.CGW.mountSprite);
else window.CGW.mountSprite();
