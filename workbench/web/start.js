/* 云GPU开发工作台 启动面板逻辑 — 纯原生 JS，零框架零外链
 * 契约真源：work/forge/PRODUCT-CONTRACT.md §3
 * 只读面板：GET /api/product/entry 提供非敏感信息；口令来自 app.py 的本地 HTML 注入。
 * 加载三态：正在准备(骨架) 到 成功 / 失败(重试)，不假装成功（KB#1316）。
 */
'use strict';
(function () {
  var API_BASE = window.FORGE_API_BASE || '';

  function $(id) { return document.getElementById(id); }
  function esc0(s) { return String(s == null ? '' : s); }

  /* 运行时大白话闸：接口返回的动态文本万一夹带技术词，显示前换成大白话，
   * 保证页面上用户能看到的文字在 details 之前一行术语都没有。 */
  function plain(s) {
    return esc0(s)
      .replace(/Tailscale/gi, '远程连电脑的小工具')
      .replace(/PowerShell/gi, '黑底窗口')
      .replace(/wb_bind/gi, '连接设置')
      .replace(/SSH/gi, '远程连电脑')
      .replace(/JSON/gi, '配置文件')
      .replace(/端口/g, '门牌号')
      .replace(/防火墙/g, '电脑防护')
      .replace(/命令行/g, '黑底窗口')
      .replace(/\btoken\b/gi, '口令')
      .replace(/\bconfig\b/gi, '配置');
  }

  function timeoutSignal() {
    return (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function')
      ? AbortSignal.timeout(12000)
      : undefined;
  }

  function show(which) {
    $('stLoading').hidden = (which !== 'loading');
    $('stError').hidden = (which !== 'error');
    $('stContent').hidden = (which !== 'content');
  }

  /* 一键复制：优先 navigator.clipboard，降级 document.execCommand('copy') */
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      try {
        var ok = document.execCommand('copy');
        document.body.removeChild(ta);
        if (ok) resolve(); else reject(new Error('copy failed'));
      } catch (e) {
        document.body.removeChild(ta);
        reject(e);
      }
    });
  }

  function bindCopy() {
    Array.prototype.forEach.call(document.querySelectorAll('.st-copy'), function (btn) {
      // 复制成功播报：aria-live 让读屏/小白都明确收到正反馈（HTML 侧亦已声明）
      btn.setAttribute('aria-live', 'polite');
      btn.addEventListener('click', function () {
        doCopy(btn);
      });
    });
    // 扩大热区：点整行 .st-value 也能复制（它按 id 找到同组复制按钮）
    Array.prototype.forEach.call(document.querySelectorAll('.st-value'), function (val) {
      val.addEventListener('click', function () {
        var btn = document.querySelector('.st-copy[data-copy="' + val.id + '"]');
        if (btn) doCopy(btn);
      });
      /* 无障碍：整行热区按 role=button 暴露，同样响应键盘 Enter/Space */
      val.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
          e.preventDefault();
          val.click();
        }
      });
    });
  }

  function doCopy(btn) {
    var target = $(btn.getAttribute('data-copy'));
    var text = target ? target.textContent.trim() : '';
    if (!text) return;
    copyText(text).then(function () {
      var old = btn.getAttribute('data-label') || btn.textContent;
      btn.setAttribute('data-label', old);
      btn.innerHTML = (window.CGW ? window.CGW.icon('check') : '') + ' 已复制';
      btn.classList.add('is-done');
      setTimeout(function () { btn.textContent = old; btn.classList.remove('is-done'); }, 1600);
    }).catch(function () {
      // 最后兜底：选中文本，让用户手动复制
      if (target && window.getSelection) {
        try {
          var range = document.createRange();
          range.selectNodeContents(target);
          var sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        } catch (e) {}
      }
    });
  }

  /* 「现在做什么」：读接口 steps[{n,title}]，渲染编号步骤卡 */
  function renderSteps(steps) {
    var ol = $('stSteps');
    ol.innerHTML = '';
    (Array.isArray(steps) ? steps : []).forEach(function (s) {
      var li = document.createElement('li');
      li.className = 'st-step';
      var n = document.createElement('span');
      n.className = 'st-step-n';
      n.textContent = (s && s.n != null) ? String(s.n) : '·';
      var t = document.createElement('span');
      t.className = 'st-step-title';
      t.textContent = plain(s && s.title);
      li.appendChild(n);
      li.appendChild(t);
      ol.appendChild(li);
    });
  }

  /* 「需要你亲自点一下」：读接口 human_steps[{title,desc}]，每项配固定大白话文案 */
  function renderHuman(human) {
    var ul = $('stHumanSteps');
    ul.innerHTML = '';
    (Array.isArray(human) ? human : []).forEach(function (h) {
      var li = document.createElement('li');
      li.className = 'st-human-item';
      var title = document.createElement('div');
      title.className = 'st-human-item-title';
      title.textContent = plain(h && h.title);
      var desc = document.createElement('div');
      desc.className = 'st-human-item-desc';
      desc.textContent = plain(h && h.desc);
      var cta = document.createElement('span');
      cta.className = 'st-human-item-cta';
      cta.textContent = '这一步只有你能做（涉及你的账号），照着点就行';
      li.appendChild(title);
      li.appendChild(desc);
      li.appendChild(cta);
      ul.appendChild(li);
    });
  }

  /* 高级设置：读接口 advanced{}，键值逐行显示（折叠区内，允许技术字段） */
  function renderAdvanced(adv) {
    var box = $('stAdvBody');
    box.innerHTML = '';
    if (!adv || typeof adv !== 'object') return;
    Object.keys(adv).forEach(function (k) {
      var row = document.createElement('div');
      row.className = 'st-adv-row';
      var kk = document.createElement('div');
      kk.className = 'st-adv-key';
      kk.textContent = k;
      var vv = document.createElement('div');
      vv.className = 'st-adv-val';
      vv.textContent = esc0(adv[k]);
      row.appendChild(kk);
      row.appendChild(vv);
      box.appendChild(row);
    });
  }

  function render(response) {
    // HTTP handler 返回统一 {ok,data,error} 包装；兼容旧版直接返回 payload。
    var data = response && response.data && typeof response.data === 'object'
      ? response.data : response;
    var url = data && typeof data.url === 'string' ? data.url.trim() : '';
    if (!/^https?:\/\//i.test(url)) {
      throw new Error('启动地址尚未准备好，请稍后重试。');
    }
    // 小白界面不展示完整口令：只显示末 4 位掩码，避免明文凭据进入截图/录屏/日志。
    var token = window.FORGE_TOKEN || '';
    var secret = token ? ('••••••••' + esc0(token.slice(-4))) : '—';
    $('stUrl').textContent = url;
    $('stUrl').title = '点一下这行就能复制完整地址：' + url; // 单行截断时 title 存全值
    $('stSecret').textContent = secret;
    $('stSecret').title = '口令已隐藏，请从配置文件或环境变量读取；不要在聊天或截图中发送。';
    renderSteps(Array.isArray(data.steps) ? data.steps : []);
    renderHuman(Array.isArray(data.human_steps) ? data.human_steps : []);
    var advanced = Object.assign({}, data.advanced || {});
    renderAdvanced(advanced);
    show('content');
  }

  function load() {
    show('loading');
    fetch(API_BASE + '/api/product/entry', {
      method: 'GET',
      signal: timeoutSignal(),
      headers: { 'Accept': 'application/json' }
    }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(render).catch(function () {
      show('error');
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    bindCopy();
    Array.prototype.forEach.call(document.querySelectorAll('.st-retry'), function (btn) {
      btn.addEventListener('click', load);
    });
    load();
  });
})();
